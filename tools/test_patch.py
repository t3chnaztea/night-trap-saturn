"""Rebuild and verify both player images using patcher files from a clean checkout."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path)
    parser.add_argument('--source', type=Path, default=ROOT)
    parser.add_argument('cues', type=Path, nargs=2)
    args = parser.parse_args()
    base = ROOT / 'build/qa'
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        folder = Path(tmp)
        checkout = folder / 'checkout'
        subprocess.run(['git', 'clone', '--quiet', '--no-hardlinks', str(args.source.resolve()), checkout], check=True)
        patcher = checkout / 'tools/patcher.py'
        manifest = args.manifest.resolve() if args.manifest else checkout / 'docs/release.json'
        spec = json.loads(manifest.read_text())
        cues = [str(p.resolve()) for p in args.cues]
        output = folder / 'built'
        command = [sys.executable, patcher, '--manifest', manifest]
        wrong = subprocess.run([*command, *reversed(cues), output], capture_output=True, text=True)
        if wrong.returncode == 0 or '(Disc 1)' not in wrong.stderr or list(output.glob('*')):
            raise ValueError('The command-line patcher accepted or wrote output for an incorrect original')
        print('PASS: command-line patcher rejected an incorrect original before writing images')
        subprocess.run([*command, *cues, output], check=True)
        for i, disc in enumerate(spec['outputs'], 1):
            files = output / f'Disc {i}'
            if (files/'night-trap.cue').read_text() != spec['cue']:
                raise ValueError(f'Disc {i} CUE mismatch')
            with (files/'night-trap.bin').open('rb') as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != disc['sha256']:
                    raise ValueError(f'Disc {i} BIN mismatch')
        print('PASS: clean-checkout command-line patcher reproduced both BIN/CUE pairs')


if __name__ == '__main__':
    main()
