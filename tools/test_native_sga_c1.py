"""Compare each unpacked C1 packet with FFmpeg's independent SGA decoder."""
import argparse
from pathlib import Path
import shlex
import struct
import subprocess
import tempfile

from sga import Chunk, iter_chunks

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("clips", type=Path, nargs="+")
args = parser.parse_args()
scratch = ROOT / 'build/tmp'
scratch.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory(dir=scratch) as work:
    oracle = Path(work) / "check-c1"
    flags = subprocess.check_output(
        ["pkg-config", "--cflags", "--libs", "libavcodec", "libavutil"], text=True)
    subprocess.run(["cc", "-O2", ROOT / "tools/test_native_sga_c1.c",
                    ROOT / "src/sga.c", "-o", oracle, *shlex.split(flags)], check=True)
    total = 0
    for clip in args.clips:
        raw = clip.read_bytes()
        if clip.name.upper() in ("FLORPLAN.BIN", "CTLPANEL.BIN"):
            kind, stream, size = struct.unpack_from(">BBH", raw)
            frames = [Chunk(0, kind, stream, raw[4:4+size])]
        else:
            frames = [c for c in iter_chunks(raw) if c.kind == 0xc1]
        if not frames:
            parser.error(f"No credit frames in {clip}")
        packets = b"".join(struct.pack(">BBH", c.kind, c.stream, len(c.data)) + c.data
                           for c in frames)
        width, height = frames[0].data[6:8]
        subprocess.run([oracle, str(8*width), str(8*height)], input=packets, check=True)
        total += len(frames)
    print(f"PASS: native C1 decoder matches FFmpeg on {total} pictures")
