"""Self-describing immutable index segments with verified offered rows."""
from dataclasses import dataclass
import json
import struct

from .plan import Plan
from ..blocks import describe, pack, unpack
from ..vectors import IndexedRow, ShapeError, content_id, digest, json_bytes, shape

TAG = b"RLS1"
LENGTH = struct.Struct(">I")
MAX_SEGMENT = 256_000


def flat_rows(payload):
    values = read_document(payload)
    if not isinstance(values, list) or not 1 <= len(values) <= 512:
        raise ShapeError("malformed flat segment rows")
    return tuple(IndexedRow.decode(row) for row in values)


def read_document(payload):
    try:
        raw = json.loads(payload)
    except (ValueError, UnicodeError, RecursionError) as err:
        raise ShapeError("invalid index document") from err
    if json_bytes(raw) != payload:
        raise ShapeError("index document is not canonical JSON")
    return raw


@dataclass(frozen=True)
class Segment:
    plan: Plan
    payload: bytes
    rows: tuple[IndexedRow, ...]

    @property
    def id(self):
        return content_id(self.bytes())

    @property
    def layout(self):
        return self.plan.layout

    def bytes(self):
        metadata = json_bytes({"plan": self.plan.json(), "payload": content_id(self.payload)})
        return TAG + LENGTH.pack(len(metadata)) + metadata + self.payload

    def report(self):
        return {"segment": self.id, "sequence": self.plan.sequence, "model": self.plan.model,
                "layout": self.layout, "rows": [row.name for row in self.rows], "payload_bytes": len(self.payload),
                "blocks": describe(self.payload)["blocks"] if self.layout == "native" else []}


def build(plan, source):
    groups = plan.prepare(source)
    table = tuple(row for group in groups for row in group)
    payload = json_bytes([row.json() for row in table]) if plan.layout == "flat" else pack(groups)
    return Segment(plan, payload, table)


def verify(raw):
    if len(raw) > MAX_SEGMENT or len(raw) < 8 or raw[:4] != TAG:
        raise ShapeError("invalid index segment header or byte limit")
    stop = 8 + LENGTH.unpack_from(raw, 4)[0]
    if not 8 < stop < len(raw):
        raise ShapeError("invalid index segment metadata length")
    header = read_document(raw[8:stop])
    shape(header, ("plan", "payload"))
    plan = Plan.decode(header["plan"])
    payload = raw[stop:]
    if digest(header["payload"]) != content_id(payload):
        raise ShapeError("segment payload checksum differs")
    if plan.layout == "flat":
        rows = flat_rows(payload)
    else:
        rows, directory = unpack(payload)
        if tuple(block.members for block in directory) != tuple(map(len, plan.groups)):
            raise ShapeError("native block directory disagrees with declared groups")
    if plan.order != tuple(row.name for row in rows):
        raise ShapeError("segment rows disagree with declaration")
    complete = Segment(plan, payload, rows)
    if complete.bytes() != raw:
        raise ShapeError("segment is not in its canonical exported representation")
    return complete


def audit(segment, registry):
    staged = segment.plan.prepare(registry)
    intended = tuple(row for group in staged for row in group)
    observed = segment.rows
    if len(observed) != len(intended):
        raise ShapeError("index row count differs from registered source selection")
    errors = [reference.name for reference, indexed in zip(intended, observed) if indexed != reference]
    if errors:
        raise ShapeError("artifact differs from source vectors: " + ",".join(errors))
    return {"segment": segment.id, "checked_source": registry.signature, "stable_rows": len(observed),
            "layout": segment.layout, "row_order": list(segment.plan.order)}


def read_native_block(segment, position):
    from ..blocks import query_handoff
    if segment.layout != "native":
        raise ShapeError("flat segment does not contain native blocks")
    return {"segment": segment.id, **query_handoff(segment.payload, position)}


def placements(segment):
    from ..blocks import placement_map
    if segment.layout == "native":
        return placement_map(segment.payload)
    return {row.name: {"block": None, "slot": index, "tier": row.tier}
            for index,row in enumerate(segment.rows)}


def footprint(segment):
    from ..blocks import packing_budget
    value = {"transfer_bytes": len(segment.bytes()), "payload_bytes": len(segment.payload),
             "metadata_bytes": len(segment.bytes())-len(segment.payload), "rows": len(segment.rows)}
    if segment.layout == "native":
        value["packing"] = packing_budget(segment.payload)
    return value


def preview_from_bytes(payload, registry):
    segment = verify(payload)
    checked = audit(segment, registry)
    return {"audit": checked, "footprint": footprint(segment), "placements": placements(segment)}
