"""Read Night Trap 32X SGA chunks. File offsets refer to the original SGA."""
from dataclasses import dataclass
import struct


@dataclass(frozen=True)
class Chunk:
    offset: int
    kind: int
    stream: int
    data: bytes

    @property
    def timecode(self):
        """Return the four SMPTE fields as recorded, before rate conversion."""
        return tuple(self.data[:4])


def iter_chunks(data):
    """Remove continuation headers while preserving physical chunk offsets."""
    # Headerless audio-only clips have an ordinary chunk boundary on either
    # side of a CD sector edge. Follow their chunk lengths directly.
    if data[:1] == b"\xa1":
        pos = 0
        audio = []
        while pos + 4 <= len(data) and data[pos] == 0xA1:
            kind, stream, size = struct.unpack_from(">BBH", data, pos)
            end = pos + 4 + size
            if size < 8 or end > len(data):
                break
            audio.append(Chunk(pos, kind, stream, data[pos + 4:end]))
            pos = end
        if audio and not any(data[pos:]):
            yield from audio
            return

    pos = 0
    while pos < len(data):
        sector_end = min((pos // 2048 + 1) * 2048, len(data))
        if data[pos] == 0:
            # Between chunks, zero words pad the rest of this sector.
            if any(data[pos:sector_end]):
                raise ValueError(f"unexpected bytes in sector padding at {pos:#x}")
            pos = sector_end
            continue
        if pos + 4 > sector_end:
            raise ValueError(f"incomplete chunk header at {pos:#x}")
        start = pos
        kind, stream, size = struct.unpack_from(">BBH", data, pos)
        if size < 4:
            raise ValueError(f"invalid chunk size {size} at {pos:#x}")
        pos += 4
        count = min(size, sector_end - pos)
        payload = bytearray(data[pos:pos + count])
        pos += count
        while len(payload) < size:
            if pos + 2 > len(data):
                raise ValueError(f"truncated chunk at {start:#x}")
            remaining = size - len(payload)
            count = min(2046, remaining)
            marker = int.from_bytes(data[pos:pos + 2], "big")
            if marker != count:
                raise ValueError(f"continuation at {pos:#x}: expected {count}, got {marker}")
            pos += 2
            if pos + count > len(data):
                raise ValueError(f"truncated continuation at {pos:#x}")
            payload.extend(data[pos:pos + count])
            pos += count
        yield Chunk(start, kind, stream, bytes(payload))
        pos += pos % 2
