#!/usr/bin/env python3
"""Drive START and the D-pad through Beetle. Check scanout against the owned disc."""
import argparse
from contextlib import ExitStack
from dataclasses import dataclass
import fcntl
import hashlib
import json
import mmap
import os
from pathlib import Path
import re
import statistics
import struct
import subprocess
import sys
import tempfile

from index_discs import Disc, first_track
from qa_m2 import sha
from sga import iter_chunks
from sga_video import Decoder

ROOT = Path(__file__).resolve().parents[1]
START_FIELD = 900
PRESS_FIELDS = 6
BUTTON = {"start": 1 << 3, "left": 1 << 6, "right": 1 << 7}
# Verified against opening still-bank camera views and scene filenames.
STILL_INDEX = {2: 36, 3: 24, 4: 14, 5: 30, 6: 18, 7: 38, 8: 0, 9: 8}
M3 = {
    "seconds": 90,
    "rooms": [8, 2, 4],
    "switches": [(8, "right"), (12, "left"), (25, "left"), (31, "left"),
                 (35, "right"), (40, "right"), (51, "right"), (56, "left"),
                 (64, "left"), (76, "right"), (82, "right")],
}
COLOR555 = bytes(value & 248 for value in range(256))


@dataclass
class Scene:
    name: str
    tick: int
    frames: list
    still: bool = False

    def raster(self, tick):
        i = 0 if self.still else min(len(self.frames) - 1, max(0, (tick - self.tick) // 4))
        return self.frames[i]


def raster(rgb, size):
    width, height = size
    if width > 320 or height > 224 or width % 2 or height % 2:
        raise ValueError(f"unexpected room image dimensions: {size}")
    row = width * 3
    rgb = rgb.translate(COLOR555)
    margin = bytes((320 - width) // 2 * 3)
    border = bytes((224 - height) // 2 * 320 * 3)
    pixels = [margin + rgb[i:i + row] + margin for i in range(0, len(rgb), row)]
    return hashlib.sha256(border + b"".join(pixels) + border).hexdigest()


def frame_hashes(data, limit):
    decoder = Decoder()
    result = []
    for chunk in iter_chunks(data):
        if chunk.kind == 0x81:
            picture = decoder.decode(chunk)
            result.append(raster(picture, decoder.size))
            if len(result) == limit:
                break
    if not result:
        raise ValueError("no $81 frames in selected scene")
    return result


def source_oracle(owned_cue, rooms, ticks):
    binary, stride, first, end = first_track(owned_cue)
    wanted = json.loads((Path(__file__).parent / "routes/m0.json").read_text())["discs"][0]["track_sha256"]
    with binary.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as image:
        with memoryview(image)[stride * first:stride * end] as raw:
            if hashlib.sha256(raw).hexdigest() != wanted:
                raise ValueError("expected the original USA RE-1 disc 1 data track")
        disc = Disc(image, stride, first, end)
        files = {name: (lba, size) for name, lba, size in disc.files()}
        stills = frame_hashes(disc.read(*files["NTSTILLA.SGA"]), max(STILL_INDEX[r] for r in rooms) + 1)
        table = {r: [Scene(f"still-{r}", 0, [stills[STILL_INDEX[r]]], True)] * ticks for r in rooms}
        # MMSSFF is the scheduled moment (FF uses 30 Hz). The SMPTE header
        # measures source tape time. Read each branch-1 movie from its start.
        for name in sorted(files):
            match = re.fullmatch(r"(\d\d)(\d\d)(\d\d)(\d)1\.SGA", name)
            if not match:
                continue
            minute, second, subframe, room = map(int, match.groups())
            start = minute * 3600 + second * 60 + subframe * 2
            if room not in rooms or start >= ticks:
                continue
            hashes = frame_hashes(disc.read(*files[name]), (ticks - start + 3) // 4)
            stop = min(ticks, start + len(hashes) * 4)
            scene = Scene(name, start, hashes)
            table[room][start:stop] = [scene] * (stop - start)
    return table, wanted


def route_events(route):
    rooms = route["rooms"]
    if (len(rooms) < 2 or len(set(rooms)) != len(rooms) or set(rooms) - STILL_INDEX.keys()
            or not isinstance(route["seconds"], int) or route["seconds"] <= 0):
        raise ValueError("invalid room cycle or route duration")
    events = [(0, "start", rooms[0])]
    i = 0
    for second, direction in route["switches"]:
        if (not isinstance(second, int) or direction not in ("left", "right")
                or not events[-1][0] + PRESS_FIELDS < second * 60 < route["seconds"] * 60):
            raise ValueError("invalid room-switch event")
        i = (i + (1 if direction == "right" else -1)) % len(rooms)
        events.append((second * 60, direction, rooms[i]))
    if len({room for _, _, room in events}) != len(rooms):
        raise ValueError("route must visit each requested room")
    return events


def field_trace(path, total):
    fields = []
    for field, line in enumerate(path.read_text().splitlines()):
        idx, pts, width, height, digest = line.split()
        if int(idx) != field or (field and int(pts) <= fields[-1][0]):
            raise ValueError(f"invalid render timestamp at field {field}")
        fields.append((int(pts), digest))
    if len(fields) != total:
        raise ValueError(f"expected {total} fields; got {len(fields)}")
    return fields


def estimate_origin(fields, opening):
    # Each uniquely identifiable frame boundary observed after the opening
    # seek estimates tick zero, independently of any game-side clock report.
    if opening.still:
        raise ValueError("the route must start in a live room")
    by_raster = {im: i for i, im in enumerate(opening.frames[:90])}
    estimates = []
    for f in range(START_FIELD + 1, min(len(fields), START_FIELD + 180)):
        digest = fields[f][1]
        if digest != fields[f-1][1] and digest in by_raster:
            estimates.append(f - by_raster[digest] * 4)
    if len(estimates) < 12:
        raise ValueError("opening room did not show 12 identifiable source frames")
    epoch = round(statistics.median(estimates))
    if not START_FIELD - 1 <= epoch <= START_FIELD + PRESS_FIELDS + 4:
        raise ValueError(f"opening scene clock differs from START press by {epoch - START_FIELD} fields")
    return epoch


def verify(folder, route, events, table, total):
    fields = field_trace(folder / "fields.txt", total)
    log = (folder / "core.log").read_text(errors="replace")
    observed = [(int(f), int(m, 16)) for f, m in re.findall(r"^route field=(\d+) mask=([0-9a-f]+)$", log, re.M)]
    expected = [(START_FIELD+t+i, BUTTON[b]) for t,b,_ in events for i in range(PRESS_FIELDS)]
    if observed != expected:
        raise ValueError("scripted button queries differ from the requested fields")
    ticks = route["seconds"] * 60
    epoch = estimate_origin(fields, table[events[0][2]][0])
    boundaries = {START_FIELD + tick: (button, room) for tick, button, room in events}
    room = events[0][2]
    sections = []
    matched = 0
    previous = None
    active = None
    for f in range(START_FIELD, epoch + ticks):
        tick = max(0, f - epoch)
        press = boundaries.get(f)
        if press:
            button, room = press
        scene = table[room][tick]
        if press or scene is not previous:
            active = {"input": press[0] if press else None, "room": room,
                      "scene": scene.name, "start_field": f, "matched_fields": 0}
            sections.append(active)
        previous = scene
        # A displayed field may lead or trail by one 15 Hz source picture.
        digest = fields[f][1]
        hit = any(digest == scene.raster(tick + d) for d in (-4, 0, 4))
        if hit:
            if not active["matched_fields"]:
                active["landed_field"] = f
                active["latency_ms"] = round((fields[f][0] - fields[active["start_field"]][0]) / 44.1, 2)
            active["matched_fields"] += 1
            matched += 1
        elif active["matched_fields"]:
            raise ValueError(f"wrong visible source at field {f}, room {room}, {scene.name}, tick {tick}")
        elif not scene.still and digest in scene.frames:
            raise ValueError(f"switch displayed a stale frame at field {f}, room {room}, {scene.name}, tick {tick}")
    for i, segment in enumerate(sections):
        end = sections[i+1]["start_field"] if i+1 < len(sections) else epoch + ticks
        # A short natural blank between adjacent movies can be shorter than
        # the CD seek. Every commanded switch must still reach a valid image.
        if not segment["matched_fields"] and (segment["input"] or end-segment["start_field"] >= 60):
            raise ValueError(f"no timed image reached room {segment['room']} for {segment['scene']} starting at field {segment['start_field']}")
    return {"clock_origin": epoch, "duration_fields": ticks, "matched_fields": matched,
            "sections": sections, "start_and_switches": len(events), "fields_sha256": sha(folder / "fields.txt")}


def run(cue, owned, folder, receipt, route):
    events = route_events(route)
    ticks = route["seconds"] * 60
    total = START_FIELD + ticks + 30
    table, track_digest = source_oracle(owned, route["rooms"], ticks)
    receipt["source_track_sha256"] = track_digest
    script = folder / "pad.txt"
    script.write_text("".join(f"{START_FIELD+t} {PRESS_FIELDS} {BUTTON[b]:x}\n" for t,b,_ in events))
    launch(cue.resolve(), [cue.resolve()], folder, receipt, total)
    receipt.update(verify(folder, route, events, table, total))


def track_file(cue):
    names = re.findall(r'^\s*FILE\s+"([^"]+)"\s+BINARY\s*$', cue.read_text(), re.M | re.I)
    if len(names) != 1:
        raise ValueError("expected one BINARY file in the Saturn CUE")
    return cue.parent / names[0]


def launch(content, cues, folder, receipt, total, eject=None):
    script = folder / "pad.txt"
    core_dir = ROOT / ".deps/beetle-saturn"
    core = core_dir / "mednafen_saturn_libretro.dylib"
    header = core_dir / "libretro-common/include/libretro.h"
    bios = ROOT / "assets/private/mpr-17933.bin"
    host_src = ROOT / "tools/emulator_test.c"
    inputs = [core, header, bios, host_src, script, Path(__file__),
              ROOT/"tools/sga_video.py", ROOT/"tools/sga.py", ROOT/"tools/index_discs.py"]
    receipt["inputs"] = {p.name: sha(p) for p in inputs}
    receipt["media"] = [{"cue": sha(cue), "bin": sha(track_file(cue))} for cue in cues]
    host = folder / "emulator_test"
    subprocess.run(["nice", "cc", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror",
                    "-I", header.parent, host_src, "-o", host], check=True, env={**os.environ, "TMPDIR": str(folder)})
    args = [str(total), "0", "0", "rooms", str(script)]
    if eject is not None:
        args.append(str(eject))
    with (folder/"core.log").open("w") as log:
        subprocess.run(["nice", host, core, content, bios.parent, folder, *args], cwd=folder, stdout=log,
                       stderr=subprocess.STDOUT, check=True, timeout=total // 8 + 120)


DISC_BREAK = 48360
SWAP_PAUSE = 360
SWAP_PROMPT = "ffd32d5f124b9111cd2925fffa5c70f2443793bdbb798b4f0063239db22c2739"
# RE-1 NT.BIN script observations: (60 Hz tick, room, still-bank frame).
STILL_CHANGES = [(7200,5,32), (14432,6,20), (19200,3,26), (22232,6,22),
                 (30600,7,40), (33180,7,38), (33234,6,18), (37200,5,34),
                 (37200,8,2), (37200,9,10), (43200,3,28), (43200,5,32),
                 (43200,8,4), (51000,8,6), (54600,8,2), (54600,9,12),
                 (69600,8,4), (72600,5,30), (76800,4,16), (88200,8,6)]


def m4_schedule(probe):
    begin = DISC_BREAK - 240 if probe else 0
    end = DISC_BREAK + 600 if probe else 25 * 3600
    split_field = START_FIELD + DISC_BREAK - begin
    confirm = split_field + SWAP_PAUSE
    # Six right switches modulo eight put the player in the entryway across
    # the production boundary. This live scene continues on the second disc.
    steps = [(begin + 60, "left"), (begin + 120, "left")] if probe else [
        (t, "right") for t in range(36 * 60, end, 36 * 60)]
    room = 8
    events = [(START_FIELD, "start", room)]
    for tick, button in steps:
        room = 2 + (room - 2 + (1 if button == "right" else -1)) % 8
        f = START_FIELD + tick - begin + (SWAP_PAUSE if tick >= DISC_BREAK else 0)
        events.append((f, button, room))
    room_at_break = [r for f,b,r in events if f < split_field][-1]
    if room_at_break != 6:
        raise ValueError("the boundary route needs the entryway scene")
    events.append((confirm, "start", room_at_break))
    return begin, end, split_field, confirm, sorted(events)


def original_m4(stack, owned):
    spans = {}
    hashes = json.loads((Path(__file__).parent / "routes/m0.json").read_text())["discs"]
    for cue, expected in zip(owned, hashes):
        binpath, stride, start, end = first_track(cue)
        stream = stack.enter_context(binpath.open("rb"))
        image = stack.enter_context(mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ))
        with memoryview(image)[stride * start:stride * end] as data:
            if hashlib.sha256(data).hexdigest() != expected["track_sha256"]:
                raise ValueError(f"incorrect RE-1 input: {cue.name}")
        disc = Disc(image, stride, start, end)
        for name, lba, size in disc.files():
            spans.setdefault(name, (disc, lba, size))
    return spans, [h["track_sha256"] for h in hashes]


class PassiveOracle:
    """Resolve a camera against original lane transitions. Decode visited assets on demand."""
    def __init__(self, spans):
        self.spans = spans
        self.cache = {}
        self.movies = {r: [] for r in STILL_INDEX}
        # Look up the lane selected by the original 60 Hz table at each event.
        data = self.read("NTTS.BIN")
        previous = [None] * 4
        active = [None] * 4
        for p in range(0, len(data) - 3, 32):
            tick = struct.unpack_from(">i", data, p)[0]
            if tick == 144000:
                break
            words = struct.unpack_from(">4H", data, p + 4)
            for lane, word in enumerate(words):
                if previous[lane] == word:
                    continue
                previous[lane] = word
                if active[lane]:
                    active[lane][1] = min(tick, active[lane][1])
                    active[lane] = None
                room = word >> 8
                if tick < 0 or room not in self.movies or word >> 4 & 15 != 1:
                    continue
                minutes, within = divmod(tick, 3600)
                seconds, sub = divmod(within, 60)
                name = f"{minutes:02}{seconds:02}{sub//2:02}{room}1.SGA"
                if name not in spans:
                    raise ValueError(f"missing normal camera movie {name}")
                n = spans[name][2] // 10240
                active[lane] = [tick, tick + 4*n, name]
                self.movies[room].append(active[lane])
        else:
            raise ValueError("missing source timeline terminator")
        self.stills = frame_hashes(self.read("NTSTILLA.SGA"), 42)

    def read(self, name):
        disc, lba, size = self.spans[name]
        return disc.read(lba, size)

    def at(self, room, tick):
        for t, stop, name in reversed(self.movies[room]):
            if t <= tick < stop:
                if name not in self.cache:
                    self.cache[name] = frame_hashes(self.read(name), self.spans[name][2] // 10240)
                return Scene(name, t, self.cache[name])
        still = STILL_INDEX[room]
        changed = 0
        for t, r, index in STILL_CHANGES:
            if t <= tick and r == room:
                still, changed = index, t
        return Scene(f"still-{room}-{still}", changed, [self.stills[still]], True)


def find_clock(fields, start, stop, scene, tick):
    indexes = {h: i for i,h in enumerate(scene.frames)}
    estimates = [n - (scene.tick + 4*indexes[fields[n][1]] - tick)
                 for n in range(start + 1, stop) if fields[n][1] in indexes
                 and fields[n][1] != fields[n-1][1]]
    if len(estimates) < 12:
        raise ValueError(f"insufficient moving {scene.name} pictures to establish clock at {tick}")
    return round(statistics.median(estimates))


def verify_m4(folder, oracle, probe, total):
    begin, end, split, confirm, events = m4_schedule(probe)
    fields = field_trace(folder/"fields.txt", total)
    log = (folder/"core.log").read_text(errors="replace")
    expected = [(f+i, BUTTON[b]) for f,b,_ in events for i in range(PRESS_FIELDS)]
    observed = [(int(f), int(m,16)) for f,m in re.findall(r"^route field=(\d+) mask=([0-9a-f]+)$",log,re.M)]
    if expected != observed:
        raise ValueError("scripted M4 controller queries differ from route")
    if f"tray opened field={split+60}\n" not in log or f"tray closed field={split+120} disc=2\n" not in log:
        raise ValueError("missing libretro tray and disc-index readback")
    if any(h != SWAP_PROMPT for _,h in fields[split+50:confirm]):
        raise ValueError("INSERT DISC 2 prompt did not persist until START confirmation")
    first = (find_clock(fields, START_FIELD+140, split-2, oracle.at(6, begin+160), begin)
             if probe else estimate_origin(fields, oracle.at(8,0)))
    resume = find_clock(fields, confirm, confirm+360, oracle.at(6,DISC_BREAK), DISC_BREAK)
    if not START_FIELD-1 <= first <= START_FIELD+10 or not confirm-1 <= resume <= confirm+300:
        raise ValueError(f"game clock disagrees with controller starts: fields {first} and {resume}")
    # The prompt remains while the first real Disc 2 read completes. Measure
    # that read separately and validate the first displayed frame itself.
    continued = oracle.at(6, DISC_BREAK)
    try:
        landing = next(f for f in range(confirm, confirm+360) if fields[f][1] != SWAP_PROMPT)
    except StopIteration as err:
        raise ValueError("disc 2 never left the swap prompt") from err
    landed_tick = DISC_BREAK + landing - resume
    if fields[landing][1] not in [continued.raster(landed_tick+d) for d in (-4,0,4)]:
        raise ValueError(f"disc 2 first scanout at field {landing} differs from the running scene")
    # Sample the full scanout trace at one-second intervals. After each input
    # or original scene boundary allow the CD read to finish. The M3 gate
    # separately measures every switch on a field-by-field basis.
    checks = []
    previous = None
    late_reads = []
    for tick in range(begin+45,end,60):
        f = first + tick-begin if tick < DISC_BREAK else resume + tick-DISC_BREAK
        if tick >= DISC_BREAK and f < landing:
            continue
        last_input, _, room = next(e for e in reversed(events) if e[0] <= f)
        scene = oracle.at(room,tick)
        if f-last_input < 30 or tick-scene.tick < 30:
            continue
        possible = [scene.raster(tick+d) for d in (-4,0,4)]
        # A transition out of a movie can also begin a CD read for its still.
        before = oracle.at(room,tick-30)
        if before.name != scene.name:
            continue
        key = (last_input, room, scene.name, scene.tick)
        if fields[f][1] not in possible:
            # The full disc can need longer than 45 fields for a new read.
            # Measure a late first scanout; a later mismatch in an already
            # playing scene is a failure. Check against the advancing clock.
            if previous == key:
                raise ValueError(f"field {f}, game tick {tick}: wrong running image for room {room}, {scene.name}")
            next_press = next((n for n, _, _ in events if n > f), total)
            for delay in range(1, min(180, next_press-f, end-tick)):
                nxt = oracle.at(room,tick+delay)
                if (nxt.name,nxt.tick)!=(scene.name,scene.tick):
                    break
                if fields[f+delay][1] in [scene.raster(tick+delay+d) for d in (-4,0,4)]:
                    late_reads.append({"room":room,"scene":scene.name,"scheduled_probe":f,"matched_field":f+delay})
                    break
            else:
                raise ValueError(f"no current picture after seek at field {f} for {scene.name} in room {room}")
            if not late_reads or late_reads[-1]["scheduled_probe"] != f:
                raise ValueError(f"movie changed before first source-timed picture at {f}, room {room}")
        previous = key
        checks.append((tick,room,scene.name))
    covered = sorted({r for _,r,_ in checks})
    if (not probe and len(covered) != 8) or not all(any(t < DISC_BREAK if side==1 else t >= DISC_BREAK
            for t,r,n in checks if r==6 and not n.startswith("still")) for side in (1,2)):
        raise ValueError("route missed a room or the moving scene on either side of the swap")
    if len(checks) < (5 if probe else 1300):
        raise ValueError(f"insufficient source-timed probes: {len(checks)}")
    return {"first_game_tick": begin, "last_game_tick_exclusive":end, "rooms_sampled":covered,
            "scanout_checks":len(checks), "late_first_reads":late_reads, "start_field":first, "resume_field":resume,
            "swap_tick":DISC_BREAK, "disc2_first_picture_field":landing,
            "disc2_first_picture_ms_after_start":round((fields[landing][0]-fields[confirm][0])/44.1,2),
            "switches":len(events)-2, "fields_sha256":sha(folder/"fields.txt"),
            "moving_checks":sum(not n.startswith("still") for _,_,n in checks),
            "still_checks":sum(n.startswith("still") for _,_,n in checks)}


def run_m4(cues, owned, folder, receipt, probe):
    begin, end, split, confirm, events = m4_schedule(probe)
    total = START_FIELD + end - begin + SWAP_PAUSE + 360
    playlist = folder/"rooms.m3u"
    playlist.write_text("".join(f"{p.resolve()}\n" for p in cues))
    (folder/"pad.txt").write_text("".join(f"{f} {PRESS_FIELDS} {BUTTON[b]:x}\n" for f,b,_ in events))
    with ExitStack() as stack:
        spans, receipt["source_tracks_sha256"] = original_m4(stack, owned)
        oracle = PassiveOracle(spans)
        launch(playlist, cues, folder, receipt, total, split+60)
        receipt.update(verify_m4(folder, oracle, probe, total))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cue", required=True, type=Path)
    parser.add_argument("--source-cue", type=Path)
    parser.add_argument("--disc2", type=Path, help="run the 25-minute M4 two-disc route")
    parser.add_argument("--source-cue2", type=Path)
    parser.add_argument("--swap-probe", action="store_true", help="use the short M4 disc-1 fixture")
    args = parser.parse_args()
    if args.swap_probe and not args.disc2:
        parser.error("--swap-probe needs the disc-1 fixture and --disc2")
    mode = "M4 swap fixture" if args.swap_probe else ("M4" if args.disc2 else "M3")
    qa = ROOT / "build/qa"
    qa.mkdir(parents=True, exist_ok=True)
    with (qa / "emulator.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit(f"FAIL: {mode} emulator already running")
        folder = Path(tempfile.mkdtemp(prefix=mode.lower().replace(" ", "-") + "-", dir=qa))
        receipt = {"evidence": "emulator", "route": mode if args.disc2 else M3}
        try:
            owned = args.source_cue
            if owned is None:
                cues = sorted((ROOT/"assets/private/32x/disc1").glob("*.cue"))
                if len(cues) != 1:
                    raise ValueError("specify --source-cue for the original RE-1 disc 1")
                owned = cues[0]
            if args.disc2:
                owned2 = args.source_cue2
                if owned2 is None:
                    cues = sorted((ROOT/"assets/private/32x/disc2").glob("*.cue"))
                    if len(cues) != 1:
                        raise ValueError("specify --source-cue2 for the original RE-1 disc 2")
                    owned2 = cues[0]
                run_m4([args.cue.resolve(),args.disc2.resolve()],[owned,owned2],folder,receipt,args.swap_probe)
            else:
                run(args.cue, owned, folder, receipt, M3)
        except (ValueError, OSError, KeyError, subprocess.SubprocessError) as err:
            receipt["result"] = f"FAIL: {mode} emulator: {err}"
        else:
            if args.disc2:
                receipt["result"] = ("PASS: M4 emulator swap fixture resumed the timed scene on disc 2" if args.swap_probe
                                     else "PASS: M4 emulator matched the 25-minute two-disc route across eight rooms")
            else:
                receipt["result"] = "PASS: M3 emulator matched the 90-second camera route across three rooms"
        path = folder / "receipt.json"
        path.write_text(json.dumps(receipt, indent=2) + "\n")
        print(path.relative_to(ROOT))
        print(receipt["result"])
        return int(receipt["result"].startswith("FAIL:"))


if __name__ == "__main__":
    sys.exit(main())
