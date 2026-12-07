"""Create a sector layout from tested Saturn images and verified original discs."""
import argparse
import base64
from contextlib import ExitStack
import hashlib
import json
import mmap
from pathlib import Path
import zlib

from index_discs import Disc
from owned_disc import ROOT, open_disc

RAW = 2352
CUE = 'FILE "night-trap.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n'


def layout(path, sources):
    with path.open('rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as track:
        sectors, remainder = divmod(len(track), RAW)
        if remainder or sectors > 298000:
            raise ValueError('Invalid Saturn track length')
        target = Disc(track, RAW, 0, sectors)
        media = []
        for name, lba, size in target.files():
            if name in {'ABS.TXT', 'BIB.TXT', 'CPY.TXT'} and size == 6 and target.read(lba, size) == b'empty\n':
                continue
            if name in {'0.BIN', 'ROOMS.TBL', 'RULES.TBL', 'GAME.TBL'}:
                continue
            if name == 'UIDATA.BIN':
                number, disc, (source, length) = sources['NT.BIN']
                if length != 0xA000:
                    raise ValueError('Unexpected UI data bank')
                source += 0x7800 // 2048
                length -= 0x7800
            elif (not name.endswith('.SGA') and name not in ('FLORPLAN.BIN', 'CTLPANEL.BIN')) or name not in sources:
                raise ValueError(f'Unclassified output file {name}')
            else:
                number, disc, (source, length) = sources[name]
            count = (size + 2047) // 2048
            if length != size or target.read(lba, count * 2048) != disc.read(source, count * 2048):
                raise ValueError(f'Original clip mismatch for {name}')
            media.append((lba, count, number, source, name))
        if not media:
            raise ValueError('No original media found')
        segments = []
        cursor = 0
        for lba, size, number, source, name in sorted(media) + [(sectors, 0, 0, 0, '')]:
            if cursor > lba:
                raise ValueError('Overlapping clip extents')
            if lba > cursor:
                data = track[cursor * RAW:lba * RAW]
                if len(data) > 2 * 1024**2:
                    raise ValueError('Unexpected volume of non-clip sectors')
                segments.append(dict(literal=base64.b64encode(zlib.compress(data, 9)).decode(),
                                     sectors=lba-cursor))
            if size:
                segments.append(dict(disc=number, source=source, sectors=size, file=name))
            cursor = lba + size
        return dict(sha256=hashlib.sha256(track).hexdigest(), sectors=sectors, segments=segments)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('tracks', type=Path, nargs=2)
    args = parser.parse_args()
    originals = json.loads((ROOT / 'tools/routes/m0.json').read_text())['discs']
    with ExitStack() as stack:
        sources = {}
        for number in (1, 2):
            disc, files = stack.enter_context(open_disc(number))
            for name, extent in files.items():
                sources.setdefault(name, (number, disc, extent))
        result = dict(version=1, inputs=[d['track_sha256'] for d in originals],
                      cue=CUE, outputs=[layout(p, sources) for p in args.tracks])
    args.output.write_text(json.dumps(result, separators=(',', ':'))+'\n')


if __name__ == '__main__':
    main()
