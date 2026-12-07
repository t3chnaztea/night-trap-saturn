#!/usr/bin/env python3
"""Run all current emulator gates. Each invocation writes fresh evidence."""
import argparse
import array
import fcntl
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
QA = ROOT / "build/qa"
DEPS = ROOT / ".deps/beetle-saturn"
ROUTE = ROOT / "tools/routes/m1.json"
HOST = ROOT / "tools/emulator_test.c"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_picture(ppm):
    header, dimensions, maximum, pixels = ppm.read_bytes().split(b"\n", 3)
    width, height = map(int, dimensions.split())
    # Beetle pads 320 active pixels to 330 clocks (352 for the 28 MHz clock).
    if (header, maximum, height) != (b"P6", b"255", 224) or width not in (330, 352):
        raise ValueError(f"unexpected PPM format or geometry: {dimensions!r}")
    # Beetle expands RGB555 to XRGB8888 with the low three bits cleared.
    colors = (7, 6, 3, 2, 5, 4, 1, 7)
    bars = b"".join(bytes(248 if c & bit else 0 for bit in (4, 2, 1)) * 36 for c in colors)
    side = bytes(3 * ((width - 288) // 2))
    top = bytes(width * 3 * 32)
    expected = top + (side + bars + side) * 160 + top
    if pixels != expected:
        pos = next((i for i, (a, b) in enumerate(zip(pixels, expected)) if a != b),
                   min(len(pixels), len(expected)))
        raise ValueError(f"PPM mismatch at pixel ({pos // 3 % width}, {pos // 3 // width})")
    return {"width": width, "height": height, "sha256": sha(ppm)}


def check_sound(raw):
    data = array.array("h")
    data.frombytes(raw.read_bytes())
    if not data or len(data) % 2:
        raise ValueError("expected interleaved stereo PCM")
    mono = data[::2]
    # Allow low-level channel differences in the emulated output mix.
    channel_delta = max(abs(l - r) for l, r in zip(mono, data[1::2]))
    if channel_delta > 8:
        raise ValueError(f"stereo channels differ by {channel_delta} PCM counts")
    if not 124000 <= len(mono) <= 140000:
        raise ValueError(f"expected about 3 seconds of PCM, got {len(mono)} samples")
    chunk_size = 2205  # 50 ms
    states = []
    tones = 0
    for pos in range(0, len(mono) - chunk_size + 1, chunk_size):
        chunk = mono[pos:pos + chunk_size]
        peak = max(map(abs, chunk))
        states.append(peak > 64)
        if peak <= 64:
            continue
        # A complete tone window has one rising zero crossing per 100 samples.
        crossings = [i for i in range(1, len(chunk)) if chunk[i - 1] <= 0 < chunk[i]]
        if len(crossings) < 20:
            continue  # partial window at a tone boundary
        period = (crossings[-1] - crossings[0]) / (len(crossings) - 1)
        rms = math.sqrt(sum(s * s for s in chunk) / chunk_size)
        if not (99 <= period <= 101 and 1.60 <= peak / rms <= 1.90):
            raise ValueError(f"unexpected tone period {period:.2f} or peak/RMS {peak / rms:.2f}")
        tones += 1
    runs = [(state, len(list(group))) for state, group in itertools.groupby(states)]
    if tones < 20 or len(runs) < 6 or any(n not in (9, 10, 11) for _, n in runs[1:-1]):
        raise ValueError(f"expected alternating half-second tone and silence, got {runs}")
    return {"sample_pairs": len(mono), "tone_windows": tones, "max_channel_delta": channel_delta, "sha256": sha(raw)}


def run(mode, cue, folder, receipt):
    if cue is None:
        cue = ROOT / "dist/Night-Trap-M1-v001/night-trap.cue"
    cue = cue.resolve()
    entries = re.findall(r'^\s*FILE\s+"([^"]+)"\s+BINARY\s*$', cue.read_text(),
                         flags=re.MULTILINE | re.IGNORECASE)
    if len(entries) != 1:
        raise ValueError("expected one binary track file in M1 CUE")
    core = DEPS / "mednafen_saturn_libretro.dylib"
    header = DEPS / "libretro-common/include/libretro.h"
    bios = ROOT / "assets/private/mpr-17933.bin"
    track = cue.parent / entries[0]
    receipt["inputs"] = {p.name: sha(p) for p in (cue, track, core, header, bios, HOST, ROUTE, Path(__file__))}
    receipt["mode"] = mode
    receipt["evidence"] = "emulator"
    route = json.loads(ROUTE.read_text())
    host = folder / "emulator_test"
    subprocess.run(["nice", "cc", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror",
                    "-I", header.parent, HOST, "-o", host], check=True, env={**os.environ, "TMPDIR": str(folder)})
    args = [str(route[k]) for k in ("frames", "capture_from", "pad_mask")]
    with (folder / "core.log").open("w") as log:
        subprocess.run(["nice", host, core, cue, bios.parent, folder, *args], cwd=folder,
                       stdout=log, stderr=subprocess.STDOUT, check=True, timeout=180)
    receipt["video"] = check_picture(folder / "still.ppm")
    receipt["audio"] = check_sound(folder / "audio.raw")
    receipt["route"] = route


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("fast", "full"))
    parser.add_argument("--cue", type=Path)
    args = parser.parse_args()
    checks = ["sga_test.py", "test_backup.py", "test_gameplay.py"]
    if args.mode == "full":
        checks.append("check_m0.py")
    for script in checks:
        result = subprocess.run(["nice", sys.executable, ROOT / "tools" / script])
        if result.returncode:
            return result.returncode
    QA.mkdir(parents=True, exist_ok=True)
    with (QA / "emulator.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("FAIL: M1 emulator already running", file=sys.stderr)
            return 1
        folder = Path(tempfile.mkdtemp(prefix="m1-", dir=QA))
        receipt = {}
        try:
            run(args.mode, args.cue, folder, receipt)
        except (ValueError, OSError, subprocess.SubprocessError) as err:
            receipt["result"] = f"FAIL: M1 emulator: {err}"
        else:
            receipt["result"] = "PASS: M1 emulator picture and PCM match"
        path = folder / "receipt.json"
        path.write_text(json.dumps(receipt, indent=2) + "\n")
        print(path.relative_to(ROOT))
        print(receipt["result"])
        if receipt["result"].startswith("FAIL:"):
            return 1
    cue = ROOT / "dist/Night-Trap-M2-v002/night-trap.cue"
    routes = [("qa_m2.py", ["--cue", cue]),
              ("qa_rooms.py", ["--cue", ROOT / "dist/Night-Trap-M3-v003/night-trap.cue"])]
    if args.mode == "full":
        disc = ROOT / "dist/Night-Trap-M4-v004"
        routes.append(("qa_rooms.py", ["--cue", disc / "Disc 1/night-trap.cue",
                                       "--disc2", disc / "Disc 2/night-trap.cue"]))
    full_game = ROOT / "dist/Night-Trap-M6-v006"
    game_discs = ["--cue", full_game / "Disc 1/night-trap.cue",
                  "--disc2", full_game / "Disc 2/night-trap.cue"]
    for profile in (("opening", "sounds", "miss", "perfect") if args.mode == "full" else ("smoke",)):
        routes.append(("qa_game.py", [profile, *game_discs]))
    for script, arguments in routes:
        result = subprocess.call(["nice", sys.executable, ROOT / "tools" / script, *arguments])
        if result:
            return result
    return 0


if __name__ == "__main__":
    sys.exit(main())
