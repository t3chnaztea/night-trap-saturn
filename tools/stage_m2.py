"""Stage the SCAT-tested clip for the private M2 image."""
from pathlib import Path
import sys

from owned_disc import open_disc

if __name__ == '__main__':
    try:
        with open_disc(1) as (disc, files):
            Path(sys.argv[1]).write_bytes(disc.read(*files['08471610.SGA']))
    except (ValueError, OSError, KeyError) as exc:
        sys.exit(f'FAIL: staging M2: {exc}')
