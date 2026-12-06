#!/usr/bin/env python3
"""Index and extract the SGA files from two local Sega CD 32X BIN/CUE dumps."""

import argparse
import hashlib
import json
import mmap
from pathlib import Path
import re
import struct
import tempfile

BLOCK = 2048
RAW = 2352
SYNC = b'\0' + b'\xff' * 10 + b'\0'


def sector_number(text):
    minutes, seconds, frames = map(int, text.split(':'))
    if not (0 <= seconds < 60 and 0 <= frames < 75 and minutes >= 0):
        raise ValueError(f'Invalid CUE position: {text}')
    return (minutes * 60 + seconds) * 75 + frames


def first_track(cue):
    """Resolve the data track, excluding stored pregaps and any later audio."""
    tracks = []
    current_file = None
    for line in cue.read_text(encoding='utf-8-sig').splitlines():
        words = line.split()
        if not words:
            continue
        command = words[0].upper()
        if command == 'FILE':
            match = re.fullmatch(r'\s*FILE\s+(?:"([^"]+)"|(\S+))\s+BINARY\s*', line, re.I)
            if not match:
                raise ValueError(f'{cue.name}: unsupported FILE record')
            current_file = (cue.parent / (match[1] or match[2])).resolve()
            if not current_file.is_relative_to(cue.resolve().parent) or not current_file.is_file():
                raise ValueError(f'{cue.name}: missing or external track file {current_file.name}')
        elif command == 'TRACK':
            if current_file is None or int(words[1]) != len(tracks) + 1:
                raise ValueError(f'{cue.name}: invalid track order')
            tracks.append((current_file, words[2].upper(), {}))
        elif command == 'INDEX':
            if not tracks or tracks[-1][0] != current_file:
                raise ValueError(f'{cue.name}: INDEX without a track')
            tracks[-1][2][int(words[1])] = sector_number(words[2])
    if not tracks or tracks[0][1] not in ('MODE1/2352', 'MODE1/2048'):
        raise ValueError(f'{cue.name}: expected Mode 1 data track')
    binary, mode, indexes = tracks[0]
    stride = int(mode.split('/')[1])
    size = binary.stat().st_size
    if size % stride or 1 not in indexes:
        raise ValueError(f'{cue.name}: incomplete track 1')
    end = size // stride
    if len(tracks) > 1 and tracks[1][0] == binary:
        end = min(tracks[1][2].values())
    if not 0 <= indexes[1] < end <= size // stride:
        raise ValueError(f'{cue.name}: invalid data track boundaries')
    return binary, stride, indexes[1], end


class Disc:
    def __init__(self, image, stride, first, end):
        self.image = image
        self.stride = stride
        self.first = first
        self.sectors = end - first

    def read(self, lba, size):
        count = (size + BLOCK - 1) // BLOCK
        if lba < 0 or lba + count > self.sectors:
            raise ValueError(f'Extent outside track 1: LBA {lba}, {size} bytes')
        offset = (self.first + lba) * self.stride
        if self.stride == BLOCK:
            return self.image[offset:offset + size]
        blocks = []
        for sector in range(count):
            if self.image[offset:offset + 12] != SYNC or self.image[offset + 15] != 1:
                raise ValueError(f'Invalid Mode 1 sector at LBA {lba + sector}')
            blocks.append(self.image[offset + 16:offset + 16 + BLOCK])
            offset += RAW
        return b''.join(blocks)[:size]

    def files(self):
        # Walk the PVD root and its children in recorded ISO directory order.
        pvd = self.read(16, BLOCK)
        if pvd[:7] != b'\x01CD001\x01' or struct.unpack_from('<H', pvd, 128)[0] != BLOCK:
            raise ValueError('Track does not contain a 2048-byte ISO 9660 filesystem')
        pending = [('', *extent(pvd[156:]))]
        visited = set()
        while pending:
            prefix, start, size = pending.pop()
            if start in visited:
                raise ValueError(f'Repeated ISO directory extent at LBA {start}')
            visited.add(start)
            directory = self.read(start, size)
            i = 0
            while i < len(directory):
                length = directory[i]
                if not length:
                    i = (i // BLOCK + 1) * BLOCK
                    continue
                record = directory[i:i + length]
                if length < 34 or i + length > size or (i % BLOCK) + length > BLOCK:
                    raise ValueError(f'Malformed record at directory LBA {start} byte {i}')
                i += length
                name = record[33:33 + record[32]]
                if name in (b'\0', b'\1'):
                    continue
                name = name.decode('ascii').split(';', 1)[0]
                if not name or name in ('.', '..') or '/' in name or '\\' in name:
                    raise ValueError(f'Unsafe ISO filename at LBA {start}')
                if record[1] or record[26:28] != b'\0\0' or record[25] & 0x80:
                    raise ValueError(f'Unsupported ISO extent layout for {name}')
                item = (prefix + name, *extent(record))
                if record[25] & 2:
                    pending.append((item[0] + '/', *item[1:]))
                else:
                    yield item


def extent(record):
    return struct.unpack_from('<I', record, 2)[0], struct.unpack_from('<I', record, 10)[0]


def index(cue, dest):
    binary, stride, start, end = first_track(cue)
    with binary.open('rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as image:
        disc = Disc(image, stride, start, end)
        files = sorted(disc.files())
        clips = []
        for name, lba, size in files:
            if not name.upper().endswith('.SGA'):
                continue
            data = disc.read(lba, size)
            out = dest / name
            out.parent.mkdir(exist_ok=True, parents=True)
            with out.open('xb') as clip:
                clip.write(data)
            clips.append(dict(path=name, lba=lba, bytes=size, sha256=hashlib.sha256(data).hexdigest()))
        if not clips:
            raise ValueError(f'{cue.name}: no SGA files found in {len(files)} files')
        with memoryview(image)[start*stride:end*stride] as raw:
            digest = hashlib.sha256(raw).hexdigest()
    return dict(cue=cue.name, track=binary.name, track_sha256=digest,
                first_sector=start, sector_count=end-start, sector_size=stride,
                iso_files=len(files), clip_bytes=sum(c['bytes'] for c in clips), clips=clips)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('disc1', type=Path, help='Disc 1 cue sheet')
    parser.add_argument('disc2', type=Path, help='Disc 2 cue sheet')
    parser.add_argument('--output', type=Path, default=Path('build/m0/index'),
                        help='New directory for private clips and index')
    args = parser.parse_args()
    if args.output.exists():
        parser.error(f'Output already exists: {args.output}. Choose a new directory.')
    args.output.parent.mkdir(exist_ok=True, parents=True)
    try:
        with tempfile.TemporaryDirectory(dir=args.output.parent) as tmp:
            dest = Path(tmp) / 'index'
            discs = [index(cue, dest / f'disc{i}') for i, cue in enumerate((args.disc1, args.disc2), 1)]
            if discs[0]['track_sha256'] == discs[1]['track_sha256']:
                raise ValueError('The inputs identify the same data track')
            (dest / 'index.json').write_text(json.dumps({'discs': discs}, indent=2) + '\n')
            dest.rename(args.output)
    except (OSError, ValueError, struct.error) as error:
        parser.exit(1, f'FAIL: SGA index: {error}\n')
    count = sum(len(disc['clips']) for disc in discs)
    size = sum(disc['clip_bytes'] for disc in discs)
    print(f'PASS: indexed {count} SGA files on two discs ({size} bytes)')


if __name__ == '__main__':
    main()
