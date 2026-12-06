#!/usr/bin/env python3
"""Verify each M2 emulator field against SCAT and each audio block against the disc."""
import argparse
import array
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from sga import iter_chunks
from sga_video import Decoder

ROOT = Path(__file__).resolve().parents[1]
ROUTE = ROOT / "tools/routes/m2.json"
M0 = ROOT / "tools/routes/m0.json"
# Nearest SCSP pitch to the A1 header's frequency word 0x04A4 (18882.75 Hz).
STEP = 1754
DEN = 4096
RATE = 44100
SAMPLES_PER_FRAME = 1261


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def reference(clip, route):
    if sha(clip) != route["clip_sha256"]:
        raise ValueError(f"expected RE-1 {route['clip']}")
    verified = next(r for r in json.loads(M0.read_text())["scat"] if r["path"] == route["clip"])
    decoder = Decoder()
    scat = hashlib.sha256()
    images = []
    samples = array.array("b")
    color555 = bytes(i & 248 for i in range(256))
    for chunk in iter_chunks(clip.read_bytes()):
        if chunk.kind == 0x81:
            rgb = decoder.decode(chunk)
            if decoder.size != (288, 160):
                raise ValueError("unexpected M2 source dimensions")
            digest = hashlib.sha256(rgb).hexdigest()
            stamp = chunk.data[:4].hex().upper()
            scat.update(f"{len(images)} {stamp} 288 160 {digest}\n".encode())
            rgb = rgb.translate(color555)
            raster = hashlib.sha256(bytes(320 * 3 * 32))
            for pos in range(0, len(rgb), 288 * 3):
                raster.update(bytes(16 * 3) + rgb[pos:pos + 288 * 3] + bytes(16 * 3))
            raster.update(bytes(320 * 3 * 32))
            images.append(raster.hexdigest())
        elif chunk.kind == 0xA1:
            if (len(chunk.data) != 8 + SAMPLES_PER_FRAME + 1 or chunk.data[-1] != 0
                    or chunk.data[4:6] != b"\x04\xa4"):
                raise ValueError("unexpected M2 A1 timing or padding")
            samples.extend((v & 127) if v & 128 else -v for v in chunk.data[8:-1])
    if scat.hexdigest() != verified["stream_sha256"] or len(images) != verified["frames"]:
        raise ValueError("source reference differs from the independent SCAT stream")
    if len(samples) != len(images) * SAMPLES_PER_FRAME or len(set(images)) != len(images):
        raise ValueError("M2 needs one audio block and a distinct image per presentation")
    return images, samples


def read_fields(path, expected, frames):
    fields = []
    for field, line in enumerate(path.read_text().splitlines()):
        idx, pts, width, height, digest = line.split()
        if int(idx) != field:
            raise ValueError(f"nonconsecutive capture at field {field}")
        fields.append((int(pts), digest))
    if len(fields) != frames:
        raise ValueError(f"expected {frames} fields, got {len(fields)}")
    try:
        first = next(n for n, (_, digest) in enumerate(fields) if digest == expected[0])
    except StopIteration as err:
        raise ValueError("first SCAT picture never appeared") from err
    starts = [first]
    for n in range(first + 1, len(fields)):
        digest = fields[n][1]
        source = len(starts) - 1
        if digest == expected[source]:
            continue
        if source + 1 >= len(expected) or digest != expected[source + 1]:
            raise ValueError(f"field {n} after source frame {source}: unexpected raster {digest}")
        starts.append(n)
    if len(starts) != len(expected) or len(fields) - starts[-1] < 4:
        raise ValueError(f"only {len(starts)} complete source pictures reached scanout")
    holds = [b - a for a, b in zip(starts, starts[1:])]
    if min(holds) < 3 or max(holds) > 5:
        raise ValueError(f"source picture duration ranged from {min(holds)} to {max(holds)} fields")
    return starts, [fields[n][0] for n in starts]


def mix_reference(samples):
    # The chip linearly interpolates with six fractional bits, then mixes.
    # Keep units in 16-bit PCM counts; fit the common output gain below.
    samples = array.array("b", samples)
    samples.append(0)
    wave = array.array("h")
    for phase in range(0, (len(samples) - 1) * DEN, STEP):
        index, frac = divmod(phase, DEN)
        frac >>= 6
        wave.append((samples[index] * (64 - frac) + samples[index + 1] * frac) * 4)
    return wave


def check_audio(path, samples, pts):
    stereo = array.array("h")
    stereo.frombytes(path.read_bytes())
    if len(stereo) % 2:
        raise ValueError("truncated stereo PCM")
    mono = stereo[::2]
    wave = mix_reference(samples)
    # Anchor to waveform content, independently of video timing. Use a loud
    # 50-ms window after startup and a quarter-second search in either direction.
    probe = round(30 * SAMPLES_PER_FRAME * DEN / STEP)
    points = list(range(probe, probe + RATE // 20, 13))
    def error(origin):
        return sum((mono[origin + i] - 0.84 * wave[i]) ** 2 for i in points)
    low = max(0, pts[0] - RATE // 4)
    high = min(len(mono) - len(wave), pts[0] + RATE // 4)
    if high < low:
        raise ValueError("incomplete audio capture")
    origin = min(range(low, high + 1), key=error)
    size = len(wave)
    left = mono[origin:origin + size]
    right = stereo[2 * origin + 1:2 * (origin + size):2]
    gain = sum(a * b for a, b in zip(wave, left)) / sum(a * a for a in wave)
    if not 0.70 <= gain <= 1.05:
        raise ValueError(f"PCM wave polarity, gain or timeline mismatch (gain {gain:.4f})")
    worst = 0
    for i in range(len(pts)):
        start = math.ceil(i * SAMPLES_PER_FRAME * DEN / STEP)
        stop = min(size, math.ceil((i + 1) * SAMPLES_PER_FRAME * DEN / STEP))
        model = wave[start:stop]
        signal = math.sqrt(sum(x*x for x in model) / len(model)) * gain
        for channel in (left, right):
            err = math.sqrt(sum((a * gain - b)**2 for a, b in zip(model, channel[start:stop])) / len(model))
            worst = max(worst, err)
            if err > max(24, 0.05 * signal):
                raise ValueError(f"A1 block {i}: PCM RMS error {err:.2f} at signal RMS {signal:.2f}")
    return origin, {"pcm_pairs_verified": size, "output_gain": gain,
                    "max_block_error_counts_rms": worst, "audio_origin": origin}


def verify(folder, images, samples, frames):
    starts, pts = read_fields(folder / "fields.txt", images, frames)
    origin, info = check_audio(folder / "audio.raw", samples, pts)
    # Scanout and audio are sampled once per field. Allow 1.5 fields of
    # absolute skew and bound the total change in skew over the whole clip.
    errors = [t - origin - i * SAMPLES_PER_FRAME * DEN / STEP for i, t in enumerate(pts)]
    tolerance = RATE / 60 * 1.5
    if max(map(abs, errors)) > tolerance or max(errors) - min(errors) > tolerance:
        raise ValueError(f"scanout minus source audio ranged from {min(errors):.1f} to {max(errors):.1f} samples")
    return {**info, "matched_frames": len(starts), "dropped_frames": 0,
            "first_field": starts[0], "last_source_frame_field": starts[-1],
            "measured_fps": (len(starts) - 1) * RATE / (pts[-1] - pts[0]),
            "min_av_skew_ms": min(errors) * 1000 / RATE, "max_av_skew_ms": max(errors) * 1000 / RATE,
            "fields_sha256": sha(folder / "fields.txt"), "pcm_sha256": sha(folder / "audio.raw")}


def run(cue, clip, folder, receipt):
    route = json.loads(ROUTE.read_text())
    clip = clip or ROOT / "build/m0/index" / route["clip"]
    cue = cue.resolve()
    names = re.findall(r'^\s*FILE\s+"([^"]+)"\s+BINARY\s*$', cue.read_text(), re.M | re.I)
    if len(names) != 1:
        raise ValueError("expected one binary track file in M2 CUE")
    core_dir = ROOT / ".deps/beetle-saturn"
    core = core_dir / "mednafen_saturn_libretro.dylib"
    header = core_dir / "libretro-common/include/libretro.h"
    bios = ROOT / "assets/private/mpr-17933.bin"
    host_src = ROOT / "tools/emulator_test.c"
    inputs = [cue, cue.parent / names[0], clip, core, header, bios, host_src, ROUTE, M0,
              Path(__file__), ROOT/"tools/sga_video.py", ROOT/"tools/sga.py"]
    receipt["inputs"] = {p.name: sha(p) for p in inputs}
    images, samples = reference(clip, route)
    host = folder / "emulator_test"
    subprocess.run(["nice", "cc", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror",
                    "-I", header.parent, host_src, "-o", host], check=True, env={**os.environ, "TMPDIR": str(folder)})
    args = [str(route[k]) for k in ("frames", "capture_from", "pad_mask")]
    with (folder / "core.log").open("w") as log:
        subprocess.run(["nice", host, core, cue, bios.parent, folder, *args, "m2"], cwd=folder,
                       stdout=log, stderr=subprocess.STDOUT, check=True, timeout=300)
    receipt.update(verify(folder, images, samples, route["frames"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cue", required=True, type=Path)
    parser.add_argument("--clip", type=Path)
    args = parser.parse_args()
    qa = ROOT / "build/qa"
    qa.mkdir(parents=True, exist_ok=True)
    with (qa / "emulator.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit("FAIL: M2 emulator already running")
        folder = Path(tempfile.mkdtemp(prefix="m2-", dir=qa))
        receipt = {"evidence": "emulator"}
        try:
            run(args.cue, args.clip, folder, receipt)
        except (ValueError, OSError, subprocess.SubprocessError) as err:
            receipt["result"] = f"FAIL: M2 emulator: {err}"
        else:
            receipt["result"] = "PASS: M2 emulator matched 250 SCAT pictures and 250 PCM blocks with zero dropped frames"
        path = folder / "receipt.json"
        path.write_text(json.dumps(receipt, indent=2) + "\n")
        print(path.relative_to(ROOT))
        print(receipt["result"])
        return int(receipt["result"].startswith("FAIL:"))


if __name__ == "__main__":
    sys.exit(main())
