#!/usr/bin/env python3
"""Build Saturn BIN/CUE images from both US Sega CD 32X RE-1 discs."""
import argparse
import base64
from contextlib import ExitStack
from functools import lru_cache
import hashlib
import json
import mmap
from pathlib import Path
import tempfile
import zlib

from index_discs import first_track

RAW = 2352


def tables():
    crc, forward, inverse = [], [], [0] * 256
    for i in range(256):
        value = i
        for _ in range(8):
            value = (value >> 1) ^ (0xd8018001 if value & 1 else 0)
        crc.append(value)
        step = (i << 1) ^ (0x11d if i & 128 else 0)
        forward.append(step)
        inverse[i ^ step] = i
    return crc, forward, inverse


CRC, FORWARD, INVERSE = tables()


def parity(block, major, minor, step, increment, dest):
    for m in range(major):
        i = (m >> 1) * step + (m & 1)
        a = b = 0
        for _ in range(minor):
            value = block[12+i]
            a = FORWARD[a ^ value]
            b ^= value
            i = (i + increment) % (major * minor)
        p = INVERSE[FORWARD[a] ^ b]
        block[dest+m] = p
        block[dest+major+m] = p ^ b


@lru_cache(maxsize=768)
def contribution(index, value):
    # Mode 1 EDC and ECC are linear. A change to one address byte has the
    # same effect on the parity bytes for every possible sector payload.
    if not value:
        return 0
    block = bytearray(RAW)
    block[12+index] = value
    crc = 0
    for v in block[:2064]:
        crc = (crc >> 8) ^ CRC[(crc ^ v) & 255]
    block[2064:2068] = crc.to_bytes(4, 'little')
    parity(block, 86, 24, 2, 86, 2076)
    parity(block, 52, 43, 86, 88, 2248)
    return int.from_bytes(block[2064:], 'little')


def bcd(value):
    return (value // 10) * 16 + value % 10


def copy_sectors(source, first, count, dest, write):
    for pos in range(0, count, 256):
        n = min(256, count-pos)
        buf = bytearray(source[(first+pos)*RAW:(first+pos+n)*RAW])
        if len(buf) != n * RAW:
            raise ValueError('Source extent exceeds track length')
        for i in range(n):
            k = i*RAW
            minute, rem = divmod(dest + pos + i + 150, 4500)
            sec, frame = divmod(rem, 75)
            msf = bytes((bcd(minute), bcd(sec), bcd(frame)))
            change = 0
            for j in range(3):
                change ^= contribution(j, msf[j] ^ buf[k+12+j])
            buf[k+12:k+15] = msf
            tail = int.from_bytes(buf[k+2064:k+RAW], 'little') ^ change
            buf[k+2064:k+RAW] = tail.to_bytes(288, 'little')
        write(buf)


def patch(manifest, cues, target):
    if manifest['version'] != 1:
        raise ValueError('Unsupported patch format')
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and not target.is_dir():
        raise ValueError(f'{target} is not a directory')
    with ExitStack() as stack:
        sources = []
        for number, cue in enumerate(cues, 1):
            binary, stride, start, end = first_track(cue)
            stream = stack.enter_context(binary.open('rb'))
            raw = stack.enter_context(mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ))
            with memoryview(raw)[start*stride:end*stride] as data:
                if stride != RAW or hashlib.sha256(data).hexdigest() != manifest['inputs'][number-1]:
                    raise ValueError(f'Expected Night Trap (USA) (Disc {number}) (Sega CD 32X) (RE-1)')
            sources.append((raw, start))
        scratch = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=target.parent)))
        temp = scratch / 'verified'
        temp.mkdir()
        for number, spec in enumerate(manifest['outputs'], 1):
            folder = temp / f'Disc {number}'
            if (target / folder.name).exists():
                raise ValueError(f'{target / folder.name} already exists')
            folder.mkdir()
            digest = hashlib.sha256()
            with (folder / 'night-trap.bin').open('wb') as output:
                def write(data):
                    digest.update(data)
                    output.write(data)
                pos = 0
                for chunk in spec['segments']:
                    n = chunk['sectors']
                    if 'literal' in chunk:
                        block = zlib.decompress(base64.b64decode(chunk['literal'], validate=True))
                        if len(block) != n * RAW:
                            raise ValueError('Invalid metadata segment length')
                        write(block)
                    else:
                        src, offset = sources[chunk['disc']-1]
                        copy_sectors(src, offset+chunk['source'], n, pos, write)
                    pos += n
            if pos != spec['sectors'] or digest.hexdigest() != spec['sha256']:
                raise ValueError(f'Disc {number} output hash mismatch')
            (folder / 'night-trap.cue').write_bytes(manifest['cue'].encode('ascii'))
        if not target.exists():
            temp.rename(target)
            return
        # Existing output folders can contain other files. If either install
        # fails, put the first verified pair back before cleaning the staging area.
        installed = []
        try:
            for folder in sorted(temp.iterdir()):
                destination = target / folder.name
                if destination.exists():
                    raise ValueError(f'{destination} already exists')
                folder.rename(destination)
                installed.append(destination)
        except (OSError, ValueError):
            for destination in reversed(installed):
                destination.rename(temp / destination.name)
            raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('disc1', type=Path)
    parser.add_argument('disc2', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--manifest', type=Path, default=Path(__file__).resolve().parents[1]/'docs/release.json')
    args = parser.parse_args()
    try:
        patch(json.loads(args.manifest.read_text()), (args.disc1, args.disc2), args.output)
    except (ValueError, OSError) as error:
        parser.exit(1, str(error)+'\n')
