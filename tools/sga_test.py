"""Synthetic regressions for the 32X decoder. Run with python3 tools/sga_test.py."""
import struct
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from sga import Chunk, iter_chunks
from sga_video import Decoder
from sga_scan import frame_dependencies, scan_file


def frame(palette, program, columns=1):
    data = struct.pack(">IBBBB", 0, 1, len(palette), columns, 1)
    data += b"".join(struct.pack(">H", p) for p in palette)
    return Chunk(0, 0x81, 1, data + program + b"\0")


class DecoderTest(unittest.TestCase):
    def test_checker_lsb_sense(self):
        rgb = Decoder().decode(frame([0x7C00, 0x001F], bytes([3, 0, 1])))
        red, blue = bytes.fromhex("ff0000"), bytes.fromhex("0000ff")
        self.assertEqual(rgb, ((blue + red) * 4 + (red + blue) * 4) * 4)

    def test_vertical_pair_join_in_quadrant(self):
        # 0x3F has two independent pairs per half, each spanning two rows.
        palette = [0x7c00, 0x03e0, 0x001f, 0x7fff]
        part = bytes([0x3f, 0, 0, 1, 1, 2, 2, 3, 3, 0, 0])
        rgb = Decoder().decode(frame(palette, part * 4))
        top = bytes.fromhex("ff0000")*2 + bytes.fromhex("00ff00")*2
        bottom = bytes.fromhex("0000ff")*2 + bytes.fromhex("ffffff")*2
        self.assertEqual(rgb, ((top*2)*2 + (bottom*2)*2)*2)

    def test_repeat_and_history(self):
        d = Decoder()
        red = d.decode(frame([0x7c00], bytes([0x80, 3, 0, 0]), columns=2))
        self.assertEqual(red, bytes.fromhex("ff0000") * 128)
        # Update palette 0 to green but retain previous RGB on the right.
        rgb = d.decode(frame([0x03e0], bytes([3, 0, 0, 0x5b]), columns=2))
        expected = (bytes.fromhex("00ff00")*8 + bytes.fromhex("ff0000")*8)*8
        self.assertEqual(rgb, expected)
        self.assertEqual(frame_dependencies(bytes([3, 0, 0, 0x5b]), 0, 2, bytes(256)), (False, 0))

    def test_future_palette_dependency(self):
        # At frame 1, entry 1 is unused but read at frame 2. Frame 3
        # overwrites it before any later use. Compare to actual cold replay.
        frames = [frame([0, 0x7c00], bytes([3, 1, 1])),
                  frame([0], bytes([3, 0, 0])),
                  frame([], bytes([3, 1, 1])),
                  frame([0, 0x03e0], bytes([3, 1, 1]))]
        stream = bytearray()
        for c in frames:
            stream.extend(struct.pack(">BBH", c.kind, c.stream, len(c.data)))
            stream.extend(c.data)
            if len(stream) % 2:
                stream.append(0)
        scratch = Path(__file__).resolve().parents[1] / "build/tmp"
        scratch.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=scratch) as temp:
            path = Path(temp) / "sample.sga"
            path.write_bytes(stream)
            safe = scan_file(path)["cold_entry_frames"]
        sequential = Decoder()
        expected = [sequential.decode(c) for c in frames]
        for i in range(len(frames)):
            fresh = Decoder()
            self.assertEqual(i in safe, [fresh.decode(c) for c in frames[i:]] == expected[i:])
        self.assertEqual(safe, [0, 3])

    def test_continuation_and_structural_failures(self):
        data = bytes((i % 255 for i in range(2510)))
        first = struct.pack(">BBH", 0x81, 2, len(data))
        sectors = first + data[:2044] + struct.pack(">H", 466) + data[2044:]
        self.assertEqual(next(iter_chunks(sectors)), Chunk(0, 0x81, 2, data))
        with self.assertRaises(ValueError):
            list(iter_chunks(sectors[:-2]))
        with self.assertRaises(ValueError):
            Decoder().decode(frame([0], bytes([0x80, 3, 0, 0])))


if __name__ == "__main__":
    unittest.main()
