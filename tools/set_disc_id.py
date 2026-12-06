"""Set the homebrew product ID and disc number in a freshly staged Yaul ISO."""
from pathlib import Path
import sys


def set_disc_id(iso, number):
    with iso.open('r+b') as image:
        header = image.read(64)
        if (header[:16] != b'SEGA SEGASATURN ' or header[32:42] != b'T-99901G  ' or
                header[56:62] != b'CD-1/1' or number not in (1, 2)):
            raise ValueError('Unexpected Saturn header or disc number')
        image.seek(32)
        image.write(b'HB-NTRAP  ')
        image.seek(56)
        image.write(f'CD-{number}/2'.encode('ascii'))


if __name__ == '__main__':
    set_disc_id(Path(sys.argv[1]), int(sys.argv[2]))
