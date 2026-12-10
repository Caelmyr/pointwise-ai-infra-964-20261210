"""Reader-specific adoption pointers and deployment compatibility."""
from dataclasses import dataclass

from .engine import kind, suitability
from ..vectors import ShapeError, digest, key, number, shape


@dataclass(frozen=True)
class Pointer:
    reader: str
    sequence: int
    segment: str
    model: str

    @classmethod
    def decode(cls, raw):
        shape(raw, ("reader", "sequence", "segment", "model"))
        return cls(kind(raw["reader"]), number(raw["sequence"], "sequence", 1), digest(raw["segment"]),
                   key(raw["model"], "model"))

    def json(self):
        return {"reader": self.reader, "sequence": self.sequence, "segment": self.segment, "model": self.model}


def current(pointers, reader):
    kind(reader)
    pointer = pointers.get(reader)
    if pointer is None:
        raise ShapeError(f"{reader} reader has no active segment")
    return pointer


def decode_pointers(raw):
    if not isinstance(raw, dict):
        raise ShapeError("pointer file must be an object")
    pointers = {}
    for name, value in raw.items():
        pointer = Pointer.decode(value)
        if name != pointer.reader:
            raise ShapeError("reader lane and pointer do not agree")
        pointers[name] = pointer
    return pointers


def demanded_readers(segment):
    return ("legacy", "native") if segment.layout == "flat" else ("native",)


def promote(pointers, segment):
    result = dict(pointers)
    for reader in demanded_readers(segment):
        suitability(reader, segment)
        next_pointer = Pointer(reader, segment.plan.sequence, segment.id, segment.plan.model)
        prior = pointers.get(reader)
        if prior and prior != next_pointer and prior.sequence >= next_pointer.sequence:
            raise ShapeError(f"nonmonotonic adoption for {reader}")
        result[reader] = next_pointer
    return result


def bind(pointer, segment):
    if pointer.segment != segment.id or pointer.model != segment.plan.model or pointer.sequence != segment.plan.sequence:
        raise ShapeError("active pointer does not refer to this segment")
    suitability(pointer.reader, segment)
    return segment


def wire_pointers(pointers):
    return {name: pointer.json() for name, pointer in sorted(pointers.items())}


def occupancy(pointers, chosen_hash):
    active = [reader for reader,pointer in sorted(pointers.items()) if pointer.segment == chosen_hash]
    prior = {reader: pointer.segment for reader,pointer in sorted(pointers.items()) if reader not in active}
    return {"active_readers": active, "other_segments": prior}


def describe_switch(before, after):
    changed = []
    retained = []
    for reader in sorted(before.keys() | after.keys()):
        previous = before.get(reader)
        current = after.get(reader)
        if previous == current:
            retained.append(reader)
        else:
            changed.append({"reader": reader, "old": None if previous is None else previous.segment,
                            "new": None if current is None else current.segment,
                            "old_model": None if previous is None else previous.model,
                            "new_model": None if current is None else current.model,
                            "old_sequence": None if previous is None else previous.sequence,
                            "new_sequence": None if current is None else current.sequence})
    return {"changed": changed, "retained": retained}


def protected_blobs(pointers):
    by_segment = {}
    for reader, pointer in sorted(pointers.items()):
        by_segment.setdefault(pointer.segment, []).append(reader)
    return {"readers": len(pointers), "segments": by_segment, "unique_segments": len(by_segment)}
