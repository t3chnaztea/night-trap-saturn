#!/usr/bin/env python3
"""Gate: the disc image ends before the Saturn CD block's security-ring reads.

The CD block firmware (SH-1 1.05 and 1.06; MiSTer-devel/Saturn_MiSTer
rtl/cdb105.mif word 0x2288, cdb106.mif word 0x228C: 0x49124 next to the step
0x5BE) checks the ring at FAD 299,300 + 0-12 x 1,470. Drives that answer ring
data only past the image's end (Main_MiSTer support/saturn/saturncdd.cpp
`lba >= toc.end`) fail that check for an image that runs past FAD 299,300, and
the BIOS then shows the CD player (GitHub issue #2: V0.083 ended at FAD 322,881).
The image must end before LBA 298,000, about 1,150 sectors short of the first
ring read.
    python3 tools/check_ring_cap.py [BIN]   (default dist/Night-Trap-M1-v001/night-trap.bin)
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
RAW = 2352
RING_FAD = 299300
CAP_LBA = 298000


def check(path):
    size = path.stat().st_size
    if size == 0 or size % RAW:
        sys.exit(f'FAIL: {path} is not whole {RAW}-byte sectors ({size} bytes)')
    sectors = size // RAW
    end_fad = sectors + 150
    if sectors >= CAP_LBA:
        sys.exit(f'FAIL: ring cap: {path.name} ends at LBA {sectors} (FAD {end_fad}); the cap is LBA {CAP_LBA}, '
                 f'the first ring read FAD {RING_FAD}')
    print(f'PASS: ring cap: {path.name} ends at LBA {sectors} (FAD {end_fad}, '
          f'{sectors // 4500:02d}:{sectors // 75 % 60:02d}.{sectors % 75:02d}), {CAP_LBA - sectors} sectors under the cap')
    return 0


if __name__ == '__main__':
    sys.exit(check(pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'dist/Night-Trap-M1-v001/night-trap.bin'))
