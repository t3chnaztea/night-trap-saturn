#!/usr/bin/env python3
"""Check the native decoder's RGB24 output against a SCAT per-frame receipt."""
import argparse
import ctypes
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile

from sga import iter_chunks

ROOT = Path(__file__).resolve().parent.parent


def check(clip, reference, library):
    native = ctypes.CDLL(str(library))
    word = ctypes.c_uint16
    native.sga_decode_video.argtypes = [ctypes.POINTER(word), ctypes.POINTER(word),
                                        ctypes.c_uint, ctypes.c_uint, ctypes.c_uint,
                                        ctypes.c_char_p, ctypes.c_size_t]
    native.sga_decode_video.restype = ctypes.c_bool
    native.sga_decode_pcm.argtypes = [ctypes.POINTER(ctypes.c_int8), ctypes.c_char_p, ctypes.c_size_t]
    native.sga_decode_pcm.restype = None
    converted = (ctypes.c_int8 * 256)()
    native.sga_decode_pcm(converted, bytes(range(256)), 256)
    expected_pcm = list(range(0, -128, -1)) + list(range(128))
    if list(converted) != expected_pcm:
        raise ValueError("incorrect RF5C164 sign/magnitude conversion")

    expected = reference.read_text().splitlines()
    palette = (word * 256)(*([0x8000] * 256))
    rgb = [bytes(((v >> shift & 31) << 3) | (v >> shift & 31) >> 2 for shift in (0, 5, 10))
           for v in range(32768)]
    size = (0, 0)
    frames = 0
    for chunk in iter_chunks(clip.read_bytes()):
        if chunk.kind != 0x81:
            continue
        width = chunk.data[6] * 8
        height = chunk.data[7] * 8
        stride = width + 8
        if size != (width, height):
            pixels = (word * (stride * height))()
            for y in range(height):
                pixels[y*stride:y*stride+width] = [0x8000] * width
            size = (width, height)
        if not native.sga_decode_video(palette, pixels, stride, width, height,
                                       chunk.data, len(chunk.data)):
            raise ValueError(f"decoder rejected frame {frames}")
        digest = hashlib.sha256()
        for y in range(height):
            row = pixels[y*stride:(y+1)*stride]
            if any(row[width:]) or any(v < 0x8000 for v in row[:width]):
                raise ValueError(f"invalid RGB1555 or write outside frame {frames}")
            digest.update(b"".join(rgb[v & 32767] for v in row[:width]))
        line = f"{frames} {chunk.data[:4].hex().upper()} {width} {height} {digest.hexdigest()}"
        if frames >= len(expected) or line != expected[frames]:
            raise ValueError(f"SCAT mismatch on frame {frames}")
        frames += 1
    if not frames or frames != len(expected):
        raise ValueError(f"expected {len(expected)} frames, decoded {frames}")
    return frames


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("clip", type=Path)
    parser.add_argument("scat_hashes", type=Path)
    args = parser.parse_args()
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=build) as temp:
        library = Path(temp) / "native.so"
        subprocess.run(["cc", "-O2", "-std=c11", "-Wall", "-Wextra", "-Werror", "-shared",
                        "-fPIC", ROOT / "src/sga.c", "-o", library], check=True,
                       env=dict(os.environ, TMPDIR=temp))
        try:
            frames = check(args.clip, args.scat_hashes, library)
        except ValueError as exc:
            raise SystemExit(f"FAIL: native SGA: {exc}") from exc
    print(f"PASS: native SGA matches SCAT on {frames} RGB frames and converts all 256 PCM codes")


if __name__ == "__main__":
    main()
