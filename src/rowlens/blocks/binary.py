"""The native loader's homogeneous signed-byte block format."""
import struct

from ..vectors import DIMENSIONS, IndexedRow, ShapeError, key, number

MAGIC = b"RNB1"
HEADER = struct.Struct(">4sBH")
COMPONENTS = struct.Struct(">" + "b"*DIMENSIONS)
MAX_ROWS = 64


class ByteScan:
    def __init__(self, raw):
        self.raw = memoryview(raw)
        self.offset = 0

    def grab(self, n):
        edge = self.offset + n
        if edge > len(self.raw):
            raise ShapeError("truncated packed index data")
        result = self.raw[self.offset:edge]
        self.offset = edge
        return result

    def done(self):
        if self.offset != len(self.raw):
            raise ShapeError("trailing packed index data")


def emit_block(rows):
    number(len(rows), "native row count", 1, MAX_ROWS)
    tier = rows[0].tier
    keys = set()
    data = bytearray(HEADER.pack(MAGIC, tier, len(rows)))
    for row in rows:
        if row.tier != tier:
            raise ShapeError("native block mixes different scale tiers")
        if row.name in keys:
            raise ShapeError("native block repeats an index key")
        keys.add(row.name)
        name = row.name.encode("ascii")
        data.append(len(name))
        data.extend(name)
        data.extend(COMPONENTS.pack(*row.coefficients))
    return bytes(data)


def read_block(raw):
    scan = ByteScan(raw)
    magic, tier, count = HEADER.unpack(scan.grab(HEADER.size))
    if magic != MAGIC:
        raise ShapeError("invalid native block header")
    number(count, "native row count", 1, MAX_ROWS)
    received = []
    keys = set()
    for _ in range(count):
        width = scan.grab(1)[0]
        if not 1 <= width <= 48:
            raise ShapeError("invalid packed index key size")
        try:
            name = key(bytes(scan.grab(width)).decode("ascii"), "index key")
        except UnicodeDecodeError as error:
            raise ShapeError("index key is not ASCII") from error
        if name in keys:
            raise ShapeError("native block repeats an index key")
        keys.add(name)
        fields = COMPONENTS.unpack(scan.grab(COMPONENTS.size))
        received.append(IndexedRow(name, tier, fields))
    scan.done()
    return tuple(received)
