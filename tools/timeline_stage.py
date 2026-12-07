"""Serialize the RE-1 gameplay clock and media references for the Saturn."""
import struct

from timeline import game_events, movie_segments, trap_rows

HEADER = struct.Struct(">4s6H")
TRAP = struct.Struct(">5I4B")
SEGMENT = struct.Struct(">IIHBB12s")
EVENT = struct.Struct(">IBBBB")
KINDS = ("normal", "mandatory", "detrimental", "optional", "conditional")
COLORS = ("GREEN", "RED", "YELLOW", "PURPLE", "ORANGE", "BLUE")


def clock_events(program):
    events = []
    for e in game_events(program):
        kind = e["kind"]
        values = []
        if kind == "draw_code":
            values = [1, int(e["slot"] == "next"), e["choices"]]
        elif kind == "apply_code":
            values = [2, int(e["slot"] == "next")]
        elif kind == "score_check":
            values = [3, e["quarters"]]
        elif kind == "trap_branches":
            a, b, c, d = [v if v is not None else 15 for v in e["values"]]
            values = [4, a * 16 + b, c * 16 + d]
        elif kind == "set_branch":
            values = [5, e["room"], e["branch"]]
        elif kind in ("lock_room", "unlock_room"):
            values = [6 if kind == "lock_room" else 7, e["room"]]
        elif kind == "encounter_weight":
            values = [8, e["count"]]
        elif kind == "suppress_possible":
            values = [10, e["count"], e["test_room"], e["lock_room"]]
        elif kind == "aux_room_lock":
            values = [11, e["room"], e["locked"]]
        elif kind == "conditional_room_lock":
            values = [12, e["room"], e["branch"], e["lock_room"]]
        if values:
            events.append((e["tick"], *values, *([0] * (4 - len(values)))))
    # Each voice cue uses the original presented clock. The decoder plays
    # the chosen color's audio-only SGA on the specified camera.
    for i, off in enumerate((0x4C60, 0x4C84, 0x4CA8, 0x4CCC)):
        frame = struct.unpack_from(">H", program, off + 2)[0]
        events.append((2 * frame, 9, int(i != 0), 2 + i, (6, 4)[i % 2]))
    return sorted(events, key=lambda row: row[0])


def compile_game(ntts, program, index, number, start, stop):
    traps = trap_rows(ntts, program)
    trap_data = bytearray()
    for t in traps:
        trap_data += TRAP.pack(t["open_tick"], t["close_tick"], t["cut_tick"], t["end_tick"],
                              t["failure_tick"] or 0, t["room"], t["branch"], t["count"],
                              KINDS.index(t["kind"]))
    # Audio-only files hold the actual dialogue spoken for the chosen code.
    files = {f"{cue}{color}.SGA" for cue in range(2, 6) for color in COLORS}
    files.update(("CHANGE.SGA", "MISS.SGA", "DENIED.SGA"))
    if number == 1:
        files.add("DPWORLDD.SGA")
    rows = []
    for s in movie_segments(ntts, index):
        begin, end = s["start_tick"], s["end_tick"]
        # Early losses lead to the same closing reel on disc one.
        closing_reel = number == 1 and s["room"] == 1 and s["branch"] == 0 and begin >= 93600
        if end <= start or (begin >= stop and not closing_reel):
            continue
        filename = s["filename"]
        files.add(filename)
        # A failed rescue before the disc break finishes on disc one.
        # Keep its complete movie available after the normal swap tick.
        segment_stop = end if s["room"] == 1 else min(end, stop)
        rows.append((max(begin, start), segment_stop, max(0, start - begin) // 4,
                     s["room"], s["branch"], filename.encode("ascii")))
    events = clock_events(program)
    header = HEADER.pack(b"NTG1", len(traps), len(rows), len(events), number, 5, 0)
    return (header + trap_data + b"".join(SEGMENT.pack(*row) for row in rows)
            + b"".join(EVENT.pack(*e) for e in events)), files
