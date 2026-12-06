#!/usr/bin/env python3
"""Recheck both owned discs and the three SCAT frame-hash streams."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from index_discs import index
from sga_scan import scan_file

ROOT = Path(__file__).resolve().parents[1]
EXPECT = ROOT / 'tools/routes/m0.json'


def run():
    expected = json.loads(EXPECT.read_text())
    base = ROOT / 'build/m0'
    base.mkdir(parents=True, exist_ok=True)
    total = frames = 0
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        for number, disc in enumerate(expected['discs'], 1):
            cues = list((ROOT / f'assets/private/32x/disc{number}').glob('*.cue'))
            if len(cues) != 1:
                raise ValueError(f'disc {number} needs exactly one CUE')
            dest = Path(tmp) / f'disc{number}'
            inventory = index(cues[0], dest)
            if inventory['track_sha256'] != disc['track_sha256']:
                raise ValueError(f'disc {number} differs from USA Sega CD 32X RE-1')
            if len(inventory['clips']) != disc['files'] or inventory['clip_bytes'] != disc['bytes']:
                raise ValueError(f'disc {number} inventory mismatch')
            analyses = {}
            for clip in inventory['clips']:
                analyses[clip['path']] = scan_file(dest / clip['path'])
            data = json.dumps(analyses, sort_keys=True, separators=(',', ':')).encode()
            if hashlib.sha256(data).hexdigest() != disc['analysis_sha256']:
                raise ValueError(f'disc {number} frame index or access points differ')
            total += len(analyses)
        for clip in expected['scat']:
            output = subprocess.check_output([sys.executable, ROOT / 'tools/sga_video.py',
                                              '--hashes', Path(tmp) / clip['path']])
            if (len(output.splitlines()) != clip['frames']
                    or hashlib.sha256(output).hexdigest() != clip['stream_sha256']):
                raise ValueError(f"SCAT frame stream mismatch for {clip['path']}")
            frames += clip['frames']
    print(f'PASS: M0 indexed {total} SGA files and matched {frames} frames across 3 clips against SCAT')


if __name__ == '__main__':
    try:
        run()
    except (OSError, ValueError, subprocess.CalledProcessError) as err:
        sys.exit(f'FAIL: M0 host: {err}')
