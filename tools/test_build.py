"""Compile both Saturn images from a clean checkout and compare their release hashes."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def compile_release(source, manifest):
    base = ROOT / 'build/qa'
    base.mkdir(parents=True, exist_ok=True)
    spec = json.loads(manifest.read_text())
    with tempfile.TemporaryDirectory(prefix='rebuild-', dir=base) as tmp:
        checkout = Path(tmp) / 'source'
        subprocess.run(['git','clone','--quiet','--no-hardlinks',str(source.resolve()),checkout],check=True)
        # Reuse installed dependencies. All build products and staged game data
        # are written inside this checkout; the two original dumps stay read-only.
        (checkout / 'assets').mkdir(exist_ok=True)
        (checkout / 'assets/private').symlink_to(ROOT/'assets/private',target_is_directory=True)
        (checkout / '.deps').mkdir()
        for name in ('beetle-saturn','libyaul'):
            (checkout/'.deps'/name).symlink_to(ROOT/'.deps'/name,target_is_directory=True)
        (checkout/'.toolchain').symlink_to(ROOT/'.toolchain',target_is_directory=True)
        for number, item in enumerate(spec['outputs'],1):
            subprocess.run(['bash','tools/build.sh','m6',str(number)],cwd=checkout,check=True)
            output = checkout / 'dist/Night-Trap-M6-v006' / f'Disc {number}'
            with (output/'night-trap.bin').open('rb') as stream:
                if hashlib.file_digest(stream,'sha256').hexdigest() != item['sha256']:
                    raise ValueError(f'Disc {number} rebuilt hash mismatch')
            if (output/'night-trap.cue').read_text() != spec['cue']:
                raise ValueError(f'Disc {number} rebuilt CUE mismatch')
        print('PASS: clean-checkout SH-2 build reproduced both tested Saturn discs')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,default=ROOT)
    parser.add_argument('--manifest',type=Path,default=ROOT/'docs/release.json')
    args = parser.parse_args()
    compile_release(args.source, args.manifest)
