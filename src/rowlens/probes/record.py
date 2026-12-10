"""Typed observations from a batch embedding replay rig."""
from dataclasses import dataclass

from ..vectors import ShapeError, TOTAL, coordinates, key, mass, number, shape

SCHEMA = ("bench", "model", "rig", "run", "anchor", "peer", "side", "width", "slot", "reference", "observed")


@dataclass(frozen=True)
class Trial:
    bench: str
    model: str
    rig: str
    run: int
    anchor: str
    peer: str
    side: int
    width: int
    slot: int
    reference: tuple[int, ...]
    observed: tuple[int, ...]

    @classmethod
    def decode(cls, raw):
        shape(raw, SCHEMA)
        width = number(raw["width"], "batch width", 2, 64)
        vectors = [coordinates(raw[field], TOTAL) for field in ("reference", "observed")]
        if any(mass(vec) != TOTAL for vec in vectors):
            raise ShapeError("replay vector does not have the declared normalization total")
        return cls(key(raw["bench"], "bench"), key(raw["model"], "model"), key(raw["rig"], "rig"),
                   number(raw["run"], "replay group"), key(raw["anchor"], "anchor"), key(raw["peer"], "peer"),
                   number(raw["side"], "side", 0, 1), width, number(raw["slot"], "anchor slot", 0, width-1), *vectors)

    @property
    def identity(self):
        return self.rig, self.run, self.anchor, self.side

    @property
    def error(self):
        return tuple(seen-base for seen, base in zip(self.observed, self.reference))

    def json(self):
        return {name: list(getattr(self, name)) if name in {"reference", "observed"} else getattr(self, name) for name in SCHEMA}


def ingest(events, limit=4096):
    ledger = {}
    for index, raw in enumerate(events):
        if index >= limit:
            raise ShapeError("too many probe records in one import")
        row = Trial.decode(raw)
        old = ledger.setdefault(row.identity, row)
        if old != row:
            raise ShapeError(f"conflicting probe {row.identity}")
    return tuple(ledger[token] for token in sorted(ledger))


def fold_runs(left, right):
    joint = {row.identity: row for row in left}
    for row in right:
        if joint.setdefault(row.identity, row) != row:
            raise ShapeError(f"conflicting retry of probe {row.identity}")
    if len(joint) > 4096:
        raise ShapeError("too many stored probes in one bench")
    return tuple(joint[token] for token in sorted(joint))
