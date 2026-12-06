"""Index video frame times and $81 access points in extracted Night Trap SGAs.

Cold entry starts with a black palette and framebuffer. A full pixel write
can resume the clip when every nonblack palette value used from that frame on
is supplied before first use. Prefix palette updates allow the look-ahead to
track only the highest entry whose color must be carried in. Frame zero always
uses the clip's defined reset state.
"""
import argparse
import json
from pathlib import Path
import tempfile

from sga import iter_chunks
from sga_video import OPS, header


# A tile holds four 4x4 units. Scan compressed operands without rendering
# each pixel. RLE applies to the assembled tile (including any skip blocks).
OP_SIZES = {op: (d.size, d.width * d.height // 16) for op, d in OPS.items()}


def pair_masks(desc):
    """For each color pair, mark the pixel positions which can select it."""
    return [sum(1 << i for i, c in enumerate(desc.cells) if c == pair)
            for pair in range(0, desc.colors, 2)]


PAIR_MASKS = {op: pair_masks(d) for op, d in OPS.items()}


def frame_dependencies(data, start, tile_count, inherited):
    """Return full pixel coverage and the highest inherited palette read + 1."""
    highest = tile_highest = 0
    ceiling = max(inherited)
    pos = start
    retained = False
    tiles = units = 0
    repeat = 1
    while pos < len(data):
        op = data[pos]
        pos += 1
        if op == 0:
            break
        if op >= 128:
            if repeat != 1 or units:
                raise ValueError("repeat inside tile")
            repeat = op - 126
            continue
        if op not in OP_SIZES:
            raise ValueError(f"unrecognized opcode {op:#x} at byte {pos-1:#x}")
        length, area = OP_SIZES[op]
        operand = pos
        pos += length
        units += area
        if pos > len(data) or units > 4 or (units == 3 and area == 2):
            raise ValueError("truncated or misplaced subblock")
        if op >= 0x5B:
            retained = True
            tile_highest = 0
        elif max(highest, tile_highest) < ceiling:
            desc = OPS[op]
            color_end = operand + desc.colors
            ranks = data[operand:color_end].translate(inherited)
            if max(ranks) > max(highest, tile_highest):
                mask = int.from_bytes(desc.fixed or data[color_end:pos], "little")
                for i, rank in enumerate(ranks):
                    if rank <= max(highest, tile_highest):
                        continue
                    choices = mask if i % 2 == 0 else ~mask
                    if choices & PAIR_MASKS[op][i // 2]:
                        tile_highest = rank
        if units == 4:
            highest = max(highest, tile_highest)
            tile_highest = 0
            tiles += repeat
            units = 0
            repeat = 1
    if units or repeat != 1 or tiles > tile_count:
        raise ValueError(f"invalid tile count {tiles} for {tile_count}-tile picture")
    # Short pictures are zero-filled by SCAT. Do not count them as full writes.
    if tiles < tile_count:
        highest = max(highest, inherited[0])
    return tiles == tile_count and not retained, highest


def scan_file(path):
    palette = [0] * 256
    first = last = audio_first = audio_last = None
    pixels_only = []
    dependencies = []
    geometry = set()
    video = c1 = audio = 0
    kinds = set()
    audio_bytes = 0
    for chunk in iter_chunks(path.read_bytes()):
        kinds.add(chunk.kind)
        if chunk.kind == 0xA1:
            if audio_first is None:
                audio_first = chunk.data[:4].hex().upper()
            audio_last = chunk.data[:4].hex().upper()
            audio += 1
            audio_bytes += len(chunk.data) - 8
        if chunk.kind not in (0x81, 0xC1):
            if chunk.kind != 0xA1:
                raise ValueError(f"unexpected chunk type {chunk.kind:#x}")
            continue
        stamp = chunk.data[:4].hex().upper()
        if first is None:
            first = stamp
        last = stamp
        if chunk.kind == 0xC1:
            if len(chunk.data) < 8:
                raise ValueError("truncated $C1 video header")
            geometry.add((chunk.data[6] * 8, chunk.data[7] * 8))
            c1 += 1
            continue
        cols, rows, words, pos = header(chunk.data)
        geometry.add((cols * 8, rows * 8))
        palette[:len(words)] = words
        try:
            # Entry 255 stays black. The one-byte palette count reaches 255
            # entries at most. Black entries agree with a freshly reset decoder.
            inherited = bytes(i + 1 if i >= len(words) and (p & 0x7fff) else 0
                              for i, p in enumerate(palette))
            independent, highest = frame_dependencies(chunk.data, pos, cols * rows, inherited)
        except ValueError as exc:
            raise ValueError(f"{path} frame {video}, offset {chunk.offset:#x}: {exc}") from exc
        if independent:
            pixels_only.append(video)
        dependencies.append((len(words), highest, independent))
        video += 1
    cold = []
    required = 0
    for i in reversed(range(video)):
        count, current, independent = dependencies[i]
        required = max(current, required if required > count else 0)
        if (independent and required == 0) or i == 0:
            cold.append(i)
    cold.reverse()
    return dict(video_frames=video + c1, video_81_frames=video, video_c1_frames=c1,
                audio_chunks=audio, audio_payload_bytes=audio_bytes,
                first_audio_timecode=audio_first, last_audio_timecode=audio_last,
                first_video_timecode=first, last_video_timecode=last,
                dimensions=sorted(geometry), chunk_types=sorted(kinds),
                full_pixel_writes=pixels_only, cold_entry_frames=cold,
                entry_analysis="0x81" if video else ("unsupported 0xC1" if c1 else "audio only"),
                max_cold_entry_gap=max((b-a for a,b in zip(cold, cold[1:])), default=None),
                tail_after_last_cold=(video - 1 - cold[-1]) if cold else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    paths = sorted(p for p in args.directory.rglob("*") if p.suffix.upper() == ".SGA")
    if not paths:
        parser.error("no extracted SGA files")
    result = {}
    for p in paths:
        try:
            result[p.relative_to(args.directory).as_posix()] = scan_file(p)
        except ValueError as exc:
            raise SystemExit(f"FAIL: {p}: {exc}") from exc
    with tempfile.NamedTemporaryFile(mode="w", dir=args.output.parent, delete=False) as out:
        json.dump(result, out, separators=(",", ":"))
        out.write("\n")
    Path(out.name).replace(args.output)
    print(f"PASS: scanned {len(result)} SGA files")


if __name__ == "__main__":
    main()
