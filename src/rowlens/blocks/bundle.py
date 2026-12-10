"""A native segment carries several separately validated scale blocks."""
import struct
from dataclasses import dataclass

from .binary import ByteScan, COMPONENTS, HEADER, MAX_ROWS, emit_block, read_block
from ..vectors import ShapeError, content_id, number

CONTAINER = b"RNP1"
COUNT = struct.Struct(">H")
DIRECTORY = struct.Struct(">IH")
MAX_BLOCKS = 64
MAX_BYTES = 90_000


@dataclass(frozen=True)
class DirectoryRecord:
    index: int
    bytes_used: int
    members: int
    tier: int
    content_mark: str
    data_offset: int

    def json(self):
        return {"block": self.index, "bytes": self.bytes_used, "members": self.members,
                "tier": self.tier, "hash": self.content_mark, "offset": self.data_offset}


def pack(groups):
    number(len(groups), "block count", 1, MAX_BLOCKS)
    binary = bytearray(CONTAINER + COUNT.pack(len(groups)))
    tracked = set()
    for rows in groups:
        materialized = emit_block(rows)
        for row in rows:
            if row.name in tracked:
                raise ShapeError("index key appears in multiple blocks")
            tracked.add(row.name)
        if len(binary) + len(materialized) + DIRECTORY.size > MAX_BYTES:
            raise ShapeError("native segment exceeds deployment byte budget")
        binary.extend(DIRECTORY.pack(len(materialized), len(rows)))
        binary.extend(materialized)
    return bytes(binary)


def unpack(raw):
    if len(raw) > MAX_BYTES:
        raise ShapeError("native segment exceeds deployment byte budget")
    scan = ByteScan(raw)
    if bytes(scan.grab(len(CONTAINER))) != CONTAINER:
        raise ShapeError("invalid native segment magic")
    count, = COUNT.unpack(scan.grab(COUNT.size))
    number(count, "native block count", 1, MAX_BLOCKS)
    records = []
    names = set()
    table = []
    for index in range(count):
        length, size = DIRECTORY.unpack(scan.grab(DIRECTORY.size))
        number(size, "block rows", 1, MAX_ROWS)
        minimum = HEADER.size + size * (2 + COMPONENTS.size)
        maximum = HEADER.size + size * (49 + COMPONENTS.size)
        if not minimum <= length <= maximum:
            raise ShapeError("native block byte range disagrees with directory")
        offset = scan.offset
        packed = bytes(scan.grab(length))
        block = read_block(packed)
        if len(block) != size:
            raise ShapeError("native block member count differs from directory")
        for row in block:
            if row.name in names:
                raise ShapeError("index key appears in multiple blocks")
            names.add(row.name)
        records.append(DirectoryRecord(index, length, size, block[0].tier, content_id(packed), offset))
        table.extend(block)
    scan.done()
    return tuple(table), tuple(records)


def describe(payload):
    rows, directory = unpack(payload)
    return {"block_count": len(directory), "rows": len(rows), "bytes": len(payload),
            "blocks": [record.json() for record in directory]}


def extract_block(payload, index):
    _, directory = unpack(payload)
    number(index, "block position", 0, len(directory)-1)
    record = directory[index]
    section = payload[record.data_offset:record.data_offset+record.bytes_used]
    if content_id(section) != record.content_mark:
        raise ShapeError("block content differs from its directory mark")
    return section, record


def query_handoff(payload, ask):
    number(ask, "block position", 0, MAX_BLOCKS-1)
    section, directory = extract_block(payload, ask)
    members = read_block(section)
    return {"directory": directory.json(), "rows": [row.json() for row in members]}


def placement_map(payload):
    table, records = unpack(payload)
    offsets = {}
    ordinal = 0
    for directory in records:
        for slot in range(directory.members):
            row = table[ordinal]
            offsets[row.name] = {"block": directory.index, "slot": slot, "tier": directory.tier}
            ordinal += 1
    return offsets


def packing_budget(payload):
    rows, directory = unpack(payload)
    block_bytes = sum(block.bytes_used for block in directory)
    component_bytes = len(rows) * COMPONENTS.size
    return {"container_bytes": len(payload)-block_bytes, "block_bytes": block_bytes,
            "component_bytes": component_bytes, "identity_bytes": block_bytes-component_bytes,
            "free_block_slots": MAX_BLOCKS-len(directory), "free_bytes": MAX_BYTES-len(payload)}
