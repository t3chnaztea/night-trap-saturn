"""Stage original SGA streams and camera intervals for the Saturn player."""
import argparse
from contextlib import ExitStack
from pathlib import Path
import struct

from owned_disc import open_disc
from timeline_stage import compile_game
from timeline import OPENING_STILLS, ROOM_NAMES, game_events, scene_rows

ROW = struct.Struct('>IIHBB12s')


def stage(directory, milestone, number, swap_probe=False, game=False):
    rooms = (2, 4, 8) if milestone == 'm3' else tuple(ROOM_NAMES)
    start, stop = 0, 90 * 60
    if milestone == 'm4':
        split = (13 * 60 + 26) * 60
        start, stop = (0, split) if number == 1 else (split, 26 * 3600)
    if game and milestone != 'm4':
        raise ValueError('game staging uses the full M4 room timeline')
    if swap_probe:
        if milestone != 'm4' or number != 1:
            raise ValueError('the swap fixture requires M4 disc 1')
        start = stop - 240
    with ExitStack() as stack:
        discs = [stack.enter_context(open_disc(n)) for n in range(1, (2 if milestone == 'm4' else 1) + 1)]
        spans = {}
        for disc, files in discs:
            for name, extent in files.items():
                spans.setdefault(name, (disc, extent))

        def read(name):
            if name not in spans:
                raise ValueError(f'missing required source file {name}')
            disc, extent = spans[name]
            return disc.read(*extent)

        # Keep intervals in the original 60 Hz game clock on both discs.
        idle = 'NTSTILLA.SGA'
        entries = []
        events = game_events(read('NT.BIN'))
        for room in rooms:
            changes = [(0, OPENING_STILLS[room])]
            changes.extend((e['tick'], e['frame']) for e in events
                           if e['kind'] == 'still' and e['room'] == room and e['tick'] < stop)
            for (begin, frame), (end, _) in zip(changes, changes[1:] + [(stop, None)]):
                if end > start:
                    entries.append((max(start, begin), end, frame, room, 1, idle))
        for event in scene_rows(read('NTTS.BIN')):
            if event['room'] not in rooms or event['branch'] != 1:
                continue
            begin, end = event['start_tick'], event['end_tick']
            if end <= start or begin >= stop:
                continue
            first = max(0, start - begin) // 4
            name = event['filename']
            length = spans[name][1][1]
            if length % 10240:
                raise ValueError(f'{name}: expected five-sector SGA packets')
            # A later state may leave the same lane selected after its clip ends.
            end = min(end, begin + 4 * (length // 10240))
            if max(start, begin) < min(stop, end):
                entries.append((max(start, begin), min(stop, end), first, event['room'], 0, name))
        entries.sort(key=lambda row: row[0])
        header = struct.pack('>4sHH', b'NTR1', len(entries), sum(1 << room for room in rooms))
        table = b''.join(ROW.pack(*r[:-1], r[-1].encode('ascii')) for r in entries)
        names = set(r[-1] for r in entries)
        if game:
            index = {"discs": [{"clips": [
                {"path": name, "lba": lba, "bytes": size}
                for name, (lba, size) in files.items() if name.endswith('.SGA')
            ]} for _, files in discs]}
            # The credits extend past the last playable camera interval.
            game_stop = 108948 if number == 2 else stop
            rules, extra = compile_game(read('NTTS.BIN'), read('NT.BIN'), index,
                                        number, start, game_stop)
            (directory / 'GAME.TBL').write_bytes(rules)
            names.update(extra)
            names.update(('FLORPLAN.BIN', 'CTLPANEL.BIN', 'CRICK2.SGA', 'FROG2.SGA'))
            if number == 1:
                names.add('59392800.SGA')
            (directory / 'UIDATA.BIN').write_bytes(read('NT.BIN')[0x7800:0xA000])
        for name in sorted(names):
            (directory / name).write_bytes(read(name))
        (directory / 'ROOMS.TBL').write_bytes(header + table)
        print(f'{milestone.upper()} disc {number}: {len(rooms)} rooms, {len(entries)} camera intervals')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('milestone', choices=('m3', 'm4'))
    parser.add_argument('disc', type=int, choices=(1, 2))
    parser.add_argument('--swap-probe', action='store_true')
    parser.add_argument('--game', action='store_true')
    args = parser.parse_args()
    stage(args.directory, args.milestone, args.disc, args.swap_probe, args.game)
