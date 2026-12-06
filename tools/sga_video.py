"""Decoder for the 32X Digital Pictures $81 format.

Opcode and mask definitions come from TascoDLX's Night Trap 32X codebook
(2013-11-12, https://gendev.spritesmind.net/forum/viewtopic.php?t=1597).
RGB expansion and preserved RGB pixels follow the SCAT 1.1 renderer.
"""
from dataclasses import dataclass
import struct


# Bit 0 paints the leftmost pixel. Opcodes $40..$57 select these masks.
FIXED_ROWS = tuple(bytes.fromhex(s) for s in (
    "ffffaa55aa550000", "faf5ead5a854a050", "e8d4e8d4e8d4e8d4", "a054aa54aad5eaf5",
    "0000aa55aa55ffff", "0a052a15ab57af5f", "2b172b172b172b17", "af57ab552a552a05",
    "aa55aa5500000000", "aa54a850a0408000", "a050a050a050a050", "8000a040a850aa54",
    "0000000055aa55aa", "000102050a152a55", "0a050a050a050a05", "2a550a1502050001",
    "ffffffffaa55aa55", "fefffafdeaf5aad5", "faf5faf5faf5faf5", "aad5eaf5fafdfeff",
    "aa55aa55ffffffff", "ab55af57bf5fff7f", "af5faf5faf5faf5f", "ff7fbf5faf57ab55",
))
CHECKER = bytes.fromhex("aa55aa55aa55aa55")

# Each digit selects a color pair for a 2x1 cell (4x4 blocks) or 2x2
# cell (8x4 blocks). Each layout is in raster order.
SMALL_LAYOUTS = {
    0x08: (8, "00000000"), 0x09: (4, "01213333"),
    0x0A: (4, "01023333"), 0x0B: (4, "01234444"),
    0x10: (8, "00110011"), 0x11: (8, "00110022"),
    0x12: (4, "01012222"), 0x13: (4, "00001232"),
    0x14: (4, "00001213"), 0x15: (8, "01223422"),
    0x16: (4, "00001234"), 0x17: (8, "01223322"),
    0x18: (4, "00001212"), 0x19: (4, "00001111"),
    0x1A: (8, "00120034"), 0x1B: (8, "00120033"),
    0x1C: (4, "00000000"), 0x1D: (8, "00112311"),
    0x1E: (8, "00110023"), 0x1F: (8, "00112211"),
}


@dataclass(frozen=True)
class Block:
    width: int
    height: int
    colors: int
    masks: int
    cells: bytes
    fixed: bytes = b""

    @property
    def size(self):
        return self.colors + self.masks


def codebook():
    ops = {}
    for op in range(1, 0x5B):
        if 0x20 <= op <= 0x3F:
            # Each flag joins two adjacent cells. In an 8x4 block the join
            # runs horizontally. In a 4x4 block it runs vertically.
            width = 8 if op < 0x30 else 4
            layout = []
            new_pair = 0
            for i in range(8):
                if width == 8:
                    join = i % 2 == 1 and op & (8 >> (i // 2))
                    neighbor = i - 1
                else:
                    join = i % 4 >= 2 and op & (8 >> (2 * (i // 4) + i % 2))
                    neighbor = i - 2
                if join:
                    layout.append(layout[neighbor])
                else:
                    layout.append(new_pair)
                    new_pair += 1
        elif op in SMALL_LAYOUTS:
            width, digits = SMALL_LAYOUTS[op]
            layout = list(map(int, digits))
        else:
            fixed = b""
            if op == 3 or op >= 0x58:
                fixed = CHECKER
            elif 4 <= op <= 7:
                fixed = FIXED_ROWS[op - 4]
            elif 0x0C <= op <= 0x0F:
                fixed = FIXED_ROWS[op - 8]
            elif 0x40 <= op <= 0x57:
                fixed = FIXED_ROWS[op - 0x40]
            ops[op] = Block(8, 8, 2, 0 if fixed else 8, bytes(64), fixed)
            continue
        cells = bytes(2 * layout[(y // (width // 4)) * (width // 2) + x // 2]
                      for y in range(4) for x in range(width))
        ops[op] = Block(width, 4, 2 * (1 + max(layout)), width // 2, cells)
    for op, width, height in ((0x5B, 8, 8), (0x5C, 8, 4), (0x5D, 4, 4)):
        ops[op] = Block(width, height, 0, 0, b"")
    return ops


OPS = codebook()


def header(data):
    if len(data) < 8:
        raise ValueError("truncated video header")
    count, cols, rows = data[5:8]
    if not cols or not rows or 8 + 2 * count > len(data):
        raise ValueError("invalid video geometry or palette")
    words = struct.unpack_from(f">{count}H", data, 8)
    return cols, rows, words, 8 + 2 * count


def render_indices(data, cols, rows, pos):
    """Return a row-major image and a byte mask for retained RGB pixels."""
    width = cols * 8
    pixels = bytearray(width * rows * 8)
    retain = bytearray(len(pixels))
    tile = bytearray(64)
    keep = bytearray(64)
    completed = 0
    x = y = 0
    repeat = 1
    while pos < len(data):
        op = data[pos]
        pos += 1
        if op == 0:
            break
        if op >= 128:
            if repeat != 1 or x or y:
                raise ValueError("repeat inside a tile")
            repeat = op - 128 + 2
            continue
        desc = OPS.get(op)
        if desc is None or pos + desc.size > len(data):
            raise ValueError(f"invalid or truncated video opcode {op:#x} at {pos-1:#x}")
        w, h = desc.width, desc.height
        if x + w > 8 or y + h > 8:
            raise ValueError("block exceeds tile")
        if desc.colors:
            colors = data[pos:pos + desc.colors]
            mask = desc.fixed or data[pos + desc.colors:pos + desc.size]
            for j, cell in enumerate(desc.cells):
                idx = (y + j // w) * 8 + x + j % w
                tile[idx] = colors[cell + 1 - ((mask[j // 8] >> (j % 8)) & 1)]
                keep[idx] = 0
        else:
            # SCAT clears the current tile template on a transparent block.
            # Later subblocks in the same tile can still overwrite these marks.
            keep[:] = b"\x01" * 64
        pos += desc.size
        x += w
        if x == 8:
            x = 0
            y += h
        if y == 8:
            if completed + repeat > cols * rows:
                raise ValueError("tile run exceeds picture")
            for n in range(completed, completed + repeat):
                start = (n // cols) * 8 * width + (n % cols) * 8
                for line in range(8):
                    out = start + line * width
                    pixels[out:out+8] = tile[line*8:line*8+8]
                    retain[out:out+8] = keep[line*8:line*8+8]
            completed += repeat
            repeat = 1
            y = 0
    if x or y or repeat != 1:
        raise ValueError("incomplete tile")
    return pixels, retain


def expand5(v):
    return (v << 3) | (v >> 2)


class Decoder:
    def __init__(self):
        self.palette = [0] * 256
        self.rgb = b""
        self.size = (0, 0)

    def decode(self, chunk):
        """Decode a video chunk to packed RGB24 in display order."""
        cols, rows, words, pos = header(chunk.data)
        self.palette[:len(words)] = words
        pixels, retain = render_indices(chunk.data, cols, rows, pos)
        image = bytearray(len(pixels) * 3)
        for channel, shift in enumerate((10, 5, 0)):
            lut = bytes(expand5((p >> shift) & 31) for p in self.palette)
            image[channel::3] = pixels.translate(lut)
        if self.size != (cols*8, rows*8):
            self.size = (cols*8, rows*8)
            self.rgb = bytes(len(image))
        if 1 in retain:
            p = retain.find(b"\x01")
            while p >= 0:
                end = retain.find(b"\x00", p)
                if end < 0:
                    end = len(retain)
                image[p*3:end*3] = self.rgb[p*3:end*3]
                p = retain.find(b"\x01", end)
        self.rgb = bytes(image)
        return self.rgb


def print_hashes(path):
    from hashlib import sha256
    from sga import iter_chunks

    decoder = Decoder()
    n = 0
    for chunk in iter_chunks(path.read_bytes()):
        if chunk.kind == 0x81:
            rgb = decoder.decode(chunk)
            print(n, chunk.data[:4].hex().upper(), *decoder.size, sha256(rgb).hexdigest())
            n += 1
    if not n:
        raise ValueError(f"no $81 video in {path}")


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description="Print $81 RGB24 frame hashes")
    parser.add_argument("clip", type=Path)
    parser.add_argument("--hashes", action="store_true", required=True)
    print_hashes(parser.parse_args().clip)
