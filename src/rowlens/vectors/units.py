"""Hardware-independent integer normalization for exported embeddings."""
from dataclasses import dataclass

from .source import DIMENSIONS, ShapeError, coordinates, key, number, shape

TOTAL = 100
TIER_EDGES = (16, 64, 256, 1024, 4096)


def mass(values):
    return sum(abs(part) for part in values)


def scale_tier(values):
    observed = mass(values)
    if not observed:
        raise ShapeError("zero mass has no scale band")
    for tier, edge in enumerate(TIER_EDGES):
        if observed <= edge:
            return tier
    return len(TIER_EDGES)


def normalize(values):
    values = coordinates(values)
    total = mass(values)
    if not total:
        raise ShapeError("zero mass cannot be normalized")
    assigned = [divmod(abs(x) * TOTAL, total) for x in values]
    ordinary = [share for share, _ in assigned]
    order = sorted(range(DIMENSIONS), key=lambda i: (-assigned[i][1], i))
    for i in order[:TOTAL - sum(ordinary)]:
        ordinary[i] += 1
    return tuple(-share if value < 0 else share for share, value in zip(ordinary, values))


@dataclass(frozen=True)
class IndexedRow:
    name: str
    tier: int
    coefficients: tuple[int, ...]

    def __post_init__(self):
        key(self.name, "index row")
        number(self.tier, "scale tier", 0, len(TIER_EDGES))
        unit = coordinates(self.coefficients, TOTAL)
        if mass(unit) != TOTAL:
            raise ShapeError("indexed vector has incorrect L1 total")

    @classmethod
    def decode(cls, raw):
        shape(raw, ("key", "tier", "coefficients"))
        return cls(raw["key"], raw["tier"], coordinates(raw["coefficients"], TOTAL))

    def json(self):
        return {"key": self.name, "tier": self.tier, "coefficients": list(self.coefficients)}


def project(source):
    return IndexedRow(source.name, scale_tier(source.values), normalize(source.values))


def select(source, names):
    if not isinstance(names, (tuple, list)) or not names:
        raise ShapeError("expected a nonempty selection")
    rows = []
    found = set()
    for name in names:
        row = source.lookup(name)
        if name in found:
            raise ShapeError(f"row selected twice: {name}")
        found.add(name)
        rows.append(project(row))
    return tuple(rows)


def inspect_source(source, name=None):
    candidates = source.rows() if name is None else (source.lookup(name),)
    records = []
    scale_histogram = {}
    coverage = [0] * DIMENSIONS
    for row in candidates:
        indexed = project(row)
        weight = mass(row.values)
        discrepancy = [observed * weight - original * TOTAL for observed, original in zip(indexed.coefficients, row.values)]
        for axis, original in enumerate(row.values):
            coverage[axis] += original != 0
        scale_histogram[indexed.tier] = scale_histogram.get(indexed.tier, 0) + 1
        records.append({"key": row.name, "mass": weight, "index": indexed.json(),
                        "quantization_residual_numerators": discrepancy, "residual_denominator": weight})
    return {"source": source.signature, "model": source.model, "rows": records, "support_per_axis": coverage,
            "tiers": {str(tier): size for tier,size in sorted(scale_histogram.items())}}


def same_index_point(first, second):
    return project(first).coefficients == project(second).coefficients


def compare_source_sets(before, after):
    old = {row.name: row for row in before.rows()}
    new = {row.name: row for row in after.rows()}
    changed = []
    for name in sorted(old.keys() & new.keys()):
        first, second = old[name], new[name]
        if first.values != second.values:
            changed.append({"key": name, "same_index_point": same_index_point(first, second),
                            "old_tier": scale_tier(first.values), "new_tier": scale_tier(second.values)})
    return {"from": before.signature, "to": after.signature, "added": sorted(new.keys()-old.keys()),
            "removed": sorted(old.keys()-new.keys()), "revised": changed}
