"""Operator-supplied export plans and the current stable job list."""
from dataclasses import dataclass

from ..vectors import ShapeError, content_id, digest, key, number, select, shape


@dataclass(frozen=True)
class Plan:
    name: str
    model: str
    source: str
    layout: str
    groups: tuple[tuple[str, ...], ...]
    sequence: int

    @classmethod
    def decode(cls, raw):
        shape(raw, ("name", "model", "source", "layout", "groups", "sequence"))
        layout = raw["layout"]
        if layout not in ("flat", "native"):
            raise ShapeError("unknown deployment segment layout")
        groups = raw["groups"]
        if not isinstance(groups, list) or not 1 <= len(groups) <= 32:
            raise ShapeError("export needs explicit row groups")
        if layout == "flat" and len(groups) != 1:
            raise ShapeError("flat export uses one ordered row group")
        approved = []
        names = set()
        for group in groups:
            cap = 64 if layout == "native" else 512
            if not isinstance(group, list) or not 1 <= len(group) <= cap:
                raise ShapeError("group row count exceeds format capacity")
            actual = tuple(key(item, "export row") for item in group)
            if len(set(actual)) != len(actual) or names.intersection(actual):
                raise ShapeError("an index row can only appear in one placement")
            names.update(actual)
            approved.append(actual)
        return cls(key(raw["name"], "segment plan"), key(raw["model"], "model"), digest(raw["source"]), layout,
                   tuple(approved), number(raw["sequence"], "publish sequence", 1))

    @property
    def order(self):
        return tuple(row for group in self.groups for row in group)

    @property
    def signature(self):
        return content_id(self.json())

    def json(self):
        return {"name": self.name, "model": self.model, "source": self.source, "layout": self.layout,
                "sequence": self.sequence, "groups": [list(group) for group in self.groups]}

    def prepare(self, source):
        if source.model != self.model or source.signature != self.source:
            raise ShapeError("export plan and source differ")
        placements = tuple(select(source, group) for group in self.groups)
        if self.layout == "native" and any(len({row.tier for row in group}) != 1 for group in placements):
            raise ShapeError("manually selected native block mixes scale tiers")
        return placements


def outline(plan, source):
    placements = plan.prepare(source)
    return {"plan": plan.name, "fingerprint": plan.signature, "source": source.signature, "layout": plan.layout,
            "rows": list(plan.order), "blocks": [
                {"position": index, "tiers": sorted({row.tier for row in group}), "rows": [row.name for row in group]}
                for index, group in enumerate(placements)],
            "fits_readers": ["legacy", "native"] if plan.layout == "flat" else ["native"]}
