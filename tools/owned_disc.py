"""Open a verified Sega CD 32X RE-1 data track for private image builds."""
from contextlib import contextmanager
import hashlib
import json
import mmap
from pathlib import Path

from index_discs import Disc, first_track

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def open_disc(number):
    cues = list((ROOT / f'assets/private/32x/disc{number}').glob('*.cue'))
    if len(cues) != 1:
        raise ValueError(f'expected one US RE-1 disc {number} CUE')
    path, stride, first, end = first_track(cues[0])
    expected = json.loads((ROOT / 'tools/routes/m0.json').read_text())['discs'][number-1]['track_sha256']
    with path.open('rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as image:
        with memoryview(image)[stride * first:stride * end] as raw:
            if hashlib.sha256(raw).hexdigest() != expected:
                raise ValueError(f'expected the US Sega CD 32X RE-1 disc {number} data track')
        disc = Disc(image, stride, first, end)
        yield disc, {name: (lba, size) for name, lba, size in disc.files()}
