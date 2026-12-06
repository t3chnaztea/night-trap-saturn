"""Write timing facts and their source locations from the two owned discs."""
import argparse
from contextlib import ExitStack
import csv
import json
from pathlib import Path

from owned_disc import open_disc
from sga import iter_chunks
from timeline import ROOM_NAMES, STATE, game_events, movie_segments, trap_rows
from timeline_stage import clock_events

GUIDE = "https://gamefaqs.gamespot.com/segacd/920185-night-trap/faqs/53217"


def guide_rows(path):
    with path.open(newline="") as stream:
        yield from csv.reader(stream, delimiter="\t")


def guide_tick(clock):
    hours, minutes, seconds = map(int, clock.split(":"))
    return 60 * (hours*3600 + minutes*60 + seconds)


def room_number(label):
    return {v: k for k, v in ROOM_NAMES.items()}[label.strip().replace("Entry Way", "Entryway")]


def collect(discs):
    original, files = discs[0]
    program = original.read(*files["NT.BIN"])
    ntts = original.read(*files["NTTS.BIN"])
    index = {"discs": [{"clips": [{"path": name, "lba": lba, "bytes": size}
                      for name, (lba, size) in files.items() if name.endswith(".SGA")]}
                      for _, files in discs]}
    scenes = movie_segments(ntts, index)
    for row in scenes:
        disc, directory = discs[row["disc"]-1]
        name = row["filename"]
        lba, size = directory[name]
        data = disc.read(lba, min(size, 10240))
        chunk = next(c for c in iter_chunks(data) if c.kind in (0x81, 0xC1))
        row["provenance"] = [f"NTTS.BIN+0x{row['source_row']*STATE.size:04X}",
                             f"disc {row['disc']} {name}+0x{chunk.offset:X}"]
        row["file_first_smpte"] = list(chunk.timecode)
    events = game_events(program)
    for row in events:
        row["provenance"] = [f"NT.BIN+0x{row['source_offset']:04X}"]
    traps = trap_rows(ntts, program)
    for trap in traps:
        scene = next(s for s in scenes if s["start_tick"] == trap["cut_tick"]
                     and s["room"] == trap["room"] and s["branch"] == trap["branch"])
        weight = [e for e in events if e["kind"] == "encounter_weight" and e["tick"] <= trap["cut_tick"]]
        trap["provenance"] = [*scene["provenance"], *(weight[-1]["provenance"] if weight else [])]
        trap["window_basis"] = "source cut tick, 15 Hz meter lookahead, 54 observations"
    cues = [dict(tick=t, room=r, count=0, kind="spoken_code", provenance=[f"NT.BIN+0x{off+2:04X}"])
            for (t, _, slot, bank, r), off in zip(
                (e for e in clock_events(program) if e[1] == 9), range(0x4C60, 0x4CF0, 0x24), strict=True)]
    return dict(movies=scenes, traps=traps, script=events, code_announcements=cues)


def compare_guide(result, scene_path, move_path):
    movies = result["movies"]
    if scene_path:
        records = []
        for ident, begin, stop, kind, label in guide_rows(scene_path):
            room = room_number(label)
            start, end = guide_tick(begin), guide_tick(stop)
            overlap = [s for s in movies if s["room"] == room and
                       s["start_tick"] < end+60 and start-60 < s["end_tick"]]
            total = 0
            cursor = start
            for s in sorted((s for s in overlap if s["branch"] == 1), key=lambda x:x["start_tick"]):
                left, right = max(cursor,s["start_tick"]), min(end,s["end_tick"])
                if left < right:
                    total += right - left
                    cursor = right
            records.append(dict(entry=int(ident), start_tick=start, end_tick=end, room=room,
                                kind=kind, default_uncovered_ticks=end-start-total,
                                nearest_start_ticks=min((abs(s["start_tick"]-start) for s in overlap), default=None),
                                nearest_end_ticks=min((abs(s["end_tick"]-end) for s in overlap), default=None),
                                provenance=[GUIDE, *[s["filename"] for s in overlap]]))
        result["faq_scenes"] = records
    if move_path:
        route = [(t["cut_tick"], t) for t in result["traps"] if t["perfect"]]
        route.extend((c["tick"], c) for c in result["code_announcements"])
        records = []
        for i, ((clock, count, label), (tick,row)) in enumerate(
                zip(guide_rows(move_path), sorted(route, key=lambda x:x[0]), strict=True), 1):
            if (room_number(label), int(count)) != (row["room"], row["count"]):
                raise ValueError(f"Independent FAQ room or count differs at move {i}")
            records.append(dict(move=i, guide_tick=guide_tick(clock), source_tick=tick,
                                room=row["room"], count=row["count"], provenance=[GUIDE,*row["provenance"]]))
        result["faq_moves"] = records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--faq-scenes", type=Path, help="TSV: scene, start, stop, type, room")
    parser.add_argument("--faq-moves", type=Path, help="TSV: clock, capture count, room")
    args = parser.parse_args()
    with ExitStack() as stack:
        result = collect([stack.enter_context(open_disc(n)) for n in (1, 2)])
    compare_guide(result, args.faq_scenes, args.faq_moves)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
