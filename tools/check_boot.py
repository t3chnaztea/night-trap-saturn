"""Verify the first ISO directory file is the linked Saturn boot program."""
import mmap
from pathlib import Path
import sys
from index_discs import Disc

iso, binary, name = sys.argv[1:]
with Path(iso).open('rb') as src, mmap.mmap(src.fileno(), 0, access=mmap.ACCESS_READ) as image:
    d = Disc(image, 2048, 0, len(image) // 2048)
    filename, lba, size = next(d.files())
    if filename != name or d.read(lba, size) != Path(binary).read_bytes():
        sys.exit(f'FAIL: first ISO file {filename} does not match the linked boot program {name}')
    print(f'PASS: first ISO file {filename} matches the linked Saturn program')
