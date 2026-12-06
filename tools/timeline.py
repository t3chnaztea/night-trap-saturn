"""Read the US Sega CD 32X RE-1 game clock from an owner's NTTS.BIN."""
import struct


# The first four lanes carry moving clips. The remaining ten entries describe
# additional room streams. NTTS timestamps are signed 60 Hz game-clock ticks.
STATE = struct.Struct(">i14H")
END_TICK = 144000
ROOM_NAMES = {
    2: "Downstairs Hallway", 3: "Kitchen", 4: "Living Room", 5: "Driveway",
    6: "Entryway", 7: "Upstairs Hallway", 8: "Guest Bedroom", 9: "Bathroom",
}
# Zero-based frame in the NTSTILLA.SGA bank at game start, verified against
# the first moving clip in each room.
OPENING_STILLS = {2: 36, 3: 24, 4: 14, 5: 30, 6: 18, 7: 38, 8: 0, 9: 8}


def _states(data):
    last = None
    for pos in range(0, len(data) - 3, STATE.size):
        tick = struct.unpack_from(">i", data, pos)[0]
        if tick == END_TICK:
            if last is None or last < 0:
                raise ValueError("empty NTTS scene table")
            return
        if pos + STATE.size > len(data) or (last is not None and tick <= last):
            raise ValueError(f"invalid NTTS scene transition at {pos:#x}")
        yield STATE.unpack_from(data, pos)
        last = tick
    raise ValueError("missing NTTS scene-table terminator")


def scene_rows(ntts: bytes) -> list[dict]:
    """Return movie lane intervals. end_tick is exclusive.

    Filenames encode game time as decimal MMSSFF (30 Hz), then a hexadecimal
    room and branch. Some endgame lane records select dynamically named
    alternatives. Their nominal filenames need not exist on the disc.
    """
    active = [None] * 6
    previous = [None] * 6
    rows = []
    for row_index, (tick, *words) in enumerate(_states(ntts)):
        # Six movie lanes replace four in the final hallway scene. The
        # room streams shift right by two positions at that transition.
        six_lanes = words[6] & 15 == 6
        lanes = words[:6] if six_lanes else (*words[:4], 0, 0)
        for lane, word in enumerate(lanes):
            if previous[lane] == word:
                continue
            previous[lane] = word
            if active[lane] is not None:
                active[lane]["end_tick"] = tick
                active[lane] = None
            room = word >> 8
            branch = word >> 4 & 15
            if tick < 0 or not room:
                continue
            minute, within_minute = divmod(tick, 3600)
            second, field = divmod(within_minute, 60)
            if field % 2:
                raise ValueError(f"unaligned movie tick {tick}")
            filename = f"{minute:02}{second:02}{field//2:02}{room:X}{branch:X}.SGA"
            entry = dict(start_tick=tick, end_tick=END_TICK, room=room, branch=branch,
                         filename=filename, lane=lane, source_row=row_index)
            active[lane] = entry
            rows.append(entry)
    return rows


# The RE-1 main program loads at FF0800. Its timed dispatch table points to
# native handlers. Read the arguments from the owner's binary at build time.
_PROGRAM_BASE = 0xFF0800
_SCRIPT_START = 0x0FCE
_LAST_GAME_WAIT = 0x1856
_WORD = struct.Struct(">I")


def game_events(program: bytes) -> list[dict]:
    """Read gameplay controls up to the scripted end, in source order.

    scope='presentation' waits use the displayed clock. Other waits use the
    scheduler clock. Multiple controls at one tick retain their order.
    """
    if len(program) < 0x3B5C:
        raise ValueError("truncated RE-1 NT.BIN")
    pos = _SCRIPT_START
    tick = None
    scope = None
    events = []
    while pos <= _LAST_GAME_WAIT:
        offset = pos
        handler = _WORD.unpack_from(program, pos)[0] - _PROGRAM_BASE
        pos += 4
        if handler in (0x1A5A, 0x1A7E):
            tick = 2 * _WORD.unpack_from(program, pos)[0]
            pos += 4
            scope = "scheduler" if handler == 0x1A5A else "presentation"
            continue
        if tick is None or handler < 0 or handler >= len(program):
            raise ValueError(f"unrecognized RE-1 gameplay script at {offset:#x}")
        event = dict(tick=tick, scope=scope, source_offset=offset)
        if handler in (0x19C4, 0x1A0A):
            values = struct.unpack_from(">4i", program, pos)
            pos += 16
            event.update(kind="trap_branches" if handler == 0x19C4 else "branch_masks",
                         values=[v // 16 if v >= 0 else None for v in values])
        elif handler in (0x1BB6, 0x1BC2, 0x1BC8):
            event.update(kind="encounter_weight", count={0x1BB6: 1, 0x1BC2: 2, 0x1BC8: 0}[handler])
        elif handler in (0x1BCE, 0x1BF4, 0x1C1A):
            def room_at(offset, base):
                return (struct.unpack_from(">H", program, handler + offset)[0] - base) // 2
            event.update(kind="suppress_possible", count=program[handler+3],
                         test_room=room_at(10, 0xA25A), lock_room=room_at(32, 0xA270))
        elif handler in (0x1EA6, 0x1EB0):
            event.update(kind="suppress_possible", count=program[handler+3],
                         test_room=0, lock_room=0)
        elif handler in (0x1E92, 0x1E9C):
            event.update(kind="aux_room_lock", room=4, locked=program[handler+3])
        elif handler == 0x1C40:
            event.update(kind="conditional_room_lock", room=9, branch=3, lock_room=8)
        elif handler in (0x1FD4, 0x1FFE):
            event.update(kind="draw_code", slot="first" if handler == 0x1FD4 else "next",
                         choices=program[handler+3])
        elif handler in (0x202E, 0x203E):
            event.update(kind="apply_code", slot="first" if handler == 0x202E else "next")
        elif 0x3A54 <= handler <= 0x3B12 and (handler - 0x3A54) % 10 == 0:
            bank_entry = _WORD.unpack_from(program, handler + 2)[0]
            dest = handler + 8 + struct.unpack_from(">h", program, handler + 8)[0]
            room = 2 + (dest - 0x3B1C) // 8
            if dest % 8 != 4 or room not in ROOM_NAMES or bank_entry % 5:
                raise ValueError(f"invalid still handler at {handler:#x}")
            event.update(kind="still", room=room, frame=bank_entry // 5)
        elif handler in (0x1DB2, 0x1DBC, 0x1DC6, 0x1DD0, 0x1DDA, 0x1DE4, 0x1DEE):
            address = _WORD.unpack_from(program, handler + 2)[0]
            event.update(kind="set_branch", room=(address - 0xFFA25A) // 2, branch=1)
        elif handler in (0x1E12, 0x1E1C, 0x1E26, 0x1E36, 0x1E40,
                         0x1E4A, 0x1E54, 0x1E5E, 0x1E68):
            address = _WORD.unpack_from(program, handler + 2)[0]
            event.update(kind="lock_room" if handler < 0x1E36 else "unlock_room",
                         room=(address - 0xFFA270) // 2)
        elif handler in (0x1EBA, 0x1EFA, 0x1F40):
            event.update(kind="score_check", quarters={0x1EBA: 1, 0x1EFA: 2, 0x1F40: 3}[handler])
        elif handler in (0x1C58, 0x1CB4):
            event.update(kind="check_room_branch", room=9 if handler == 0x1C58 else 8,
                         failed_branch=1)
        else:
            # Other state and ending handlers need the current route state.
            continue
        events.append(event)
    return events


# At one simultaneous transition the four files carry A-D suffixes.
_HALLWAY_FILES = {4: "2511027A.SGA", 3: "2511027B.SGA",
                  6: "2511027C.SGA", 7: "2511027D.SGA"}


def movie_segments(ntts: bytes, index: dict) -> list[dict]:
    """Resolve physical files in each movie lane, including split endings.

    index is the M0 disc inventory. Movie sectors contain one 15 Hz video
    frame per five 2048-byte sectors. NTTS can keep one branch active across
    several adjacent files, or switch away before one file ends.
    """
    discs = [disc["clips"] for disc in index["discs"]]
    segments = []
    for row in scene_rows(ntts):
        name = row["filename"]
        if row["start_tick"] == 90664 and row["room"] == 7:
            name = _HALLWAY_FILES[row["branch"]]
        for number, clips in enumerate(discs, 1):
            clip = next((c for c in clips if c["path"] == name), None)
            if clip:
                break
        else:
            raise ValueError(f"missing {name}")
        by_sector = {c["lba"]: c for c in clips}
        start = row["start_tick"]
        while start < row["end_tick"]:
            frames, remainder = divmod(clip["bytes"], 5 * 2048)
            if not frames or remainder:
                raise ValueError(f"unexpected movie extent for {clip['path']}")
            end = min(start + 4 * frames, row["end_tick"])
            segments.append(dict(row, start_tick=start, end_tick=end,
                                 disc=number, filename=clip["path"]))
            if end < row["end_tick"]:
                next_lba = clip["lba"] + 5 * frames
                if next_lba not in by_sector:
                    raise ValueError(f"missing continuation after {clip['path']}")
                clip = by_sector[next_lba]
            start = end
    return sorted(segments, key=lambda r: (r["start_tick"], r["lane"]))


# These branch decisions distinguish the published 95-capture route from
# alternate chances to catch escaped Augers. Times and weights are read from
# the original disc. Named decisions are identified from Hopkins's walkthrough.
_MANDATORY = {
    "12380892": ("Lisa", 47392), "17132682": ("Ashley", 64228),
    "18342842": ("Cindy", 84480), "19090623": ("Megan", 69876),
    "19570862": ("Tony", 76740), "24310282": ("Sheila", None),
    "24542894": ("Victor", None), "25110274": ("Sarah", 91980),
}
_DETRIMENTAL = {"15310422": "Eddie", "19071222": "Megan",
                "21032472": "Charlie", "23341843": "Swanson"}
_OFF_ROUTE = frozenset((
    "00542272", "01502452", "04270493", "0430249B", "04481472",
    "06340432", "06391622", "09192843", "12180282", "17401673",
    "20170222", "22452642", "23250443", "24182442", "24450292",
    "24502893", "24591872", "25110273", "25110276", "25110277",
))


def trap_rows(ntts: bytes, program: bytes) -> list[dict]:
    """Enumerate branch opportunities and nominal red-meter windows.

    open_tick is on the original 15 Hz update grid. Acceptance in the
    original also depends on the current meter, code, room state and lockout.
    failure_tick identifies a scripted outcome, when it has one fixed time.
    """
    weights = [e for e in game_events(program) if e["kind"] == "encounter_weight"]
    rows = []
    for scene in scene_rows(ntts):
        cut = scene["start_tick"]
        name = scene["filename"][:-4]
        room = scene["room"]
        branch = scene["branch"]
        if room not in ROOM_NAMES or (branch < 2 and name != "25381671"):
            continue
        count = next((e["count"] for e in reversed(weights) if e["tick"] <= cut), 0)
        kind, subject, failure = "normal", None, None
        if name in _MANDATORY:
            subject, failure = _MANDATORY[name]
            kind = "mandatory"
        elif name in _DETRIMENTAL:
            kind, subject = "detrimental", _DETRIMENTAL[name]
        elif name in _OFF_ROUTE:
            kind = "conditional"
        elif name in ("23361442", "25381671"):
            kind, subject = "optional", "Jeff" if room == 4 else "Kelly"
        lane = scene["lane"]
        # Four scans advance four game ticks. The lookahead waits for a
        # second matching observation. Six-lane mode halves the scan count.
        first = cut - 4
        lanes = 6 if cut >= 90456 else 4
        while True:
            earlier = first - 4
            observations = (cut - earlier) // 4 * lanes + lane
            distance = observations if lanes == 4 else (observations >> 1) + 1
            if distance >= 54:
                break
            first = earlier
        file = _HALLWAY_FILES[branch] if cut == 90664 else scene["filename"]
        rows.append(dict(room=room, branch=branch, open_tick=first,
                         close_tick=cut, cut_tick=cut, end_tick=scene["end_tick"],
                         filename=file, kind=kind, count=count, subject=subject,
                         failure_tick=failure, perfect=kind not in ("conditional", "detrimental")))
    return rows
