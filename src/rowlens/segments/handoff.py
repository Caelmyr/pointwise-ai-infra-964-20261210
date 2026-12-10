"""Queue handoff: publishable segments built from the rows that actually arrived.

The scheduling manifest records ``planned`` rows (what the pre-arranged block
layout was built for) and ``actual`` rows (what the second work position really
delivered before the segment file is handed over).  The planned placement must
never be reused by name: every actual row is re-projected from the current
content-addressed source library and the actual rows are regrouped into native
blocks that are homogeneous in their normalization scale tier, preserving
arrival order inside each tier.

The chosen production capability is the compact same-tier native segment: the
native reader adopts the new range immediately, while the legacy reader keeps
querying its previous compatible flat segment until a flat delivery is issued.
If the manifest cannot be honoured (unknown row, source mismatch, empty or
duplicate arrival), the caller must suspend and leave the adopted pointers
untouched.
"""
from ..vectors import ShapeError, digest, key, project, shape
from .plan import Plan

HANDOFF_FIELDS = ("source", "planned", "actual")
NATIVE_STRATEGY = "actual-arrival same-tier native blocks"
FLAT_STRATEGY = "independent source rows recomputed into one flat group"


def decode_handoff(raw):
    shape(raw, HANDOFF_FIELDS)
    source = digest(raw["source"])

    def names(value, label):
        if not isinstance(value, list) or not value:
            raise ShapeError(f"handoff {label} must be a nonempty row list")
        result = tuple(key(item, f"handoff {label} row") for item in value)
        if len(set(result)) != len(result):
            raise ShapeError(f"handoff {label} repeats a row")
        return result

    return {"source": source,
            "planned": names(raw["planned"], "planned"),
            "actual": names(raw["actual"], "actual")}


def tier_blocks(source, actual):
    """Stable tier-homogeneous groups in first-seen tier / arrival order."""
    groups = {}
    tier_order = []
    for name in actual:
        row = project(source.lookup(name))
        if row.tier not in groups:
            groups[row.tier] = []
            tier_order.append(row.tier)
        groups[row.tier].append(name)
    blocks = tuple(tuple(groups[tier]) for tier in tier_order)
    report = [{"position": position, "tier": tier, "rows": list(groups[tier])}
              for position, tier in enumerate(tier_order)]
    return blocks, report


def build_handoff_plan(source, handoff, name, sequence, layout="native"):
    """Build and validate a Plan for a decoded handoff manifest."""
    if source.signature != handoff["source"]:
        raise ShapeError("handoff source fingerprint does not match the current source library")
    if layout not in ("native", "flat"):
        raise ShapeError("unknown handoff layout")
    actual = handoff["actual"]

    if layout == "native":
        groups, block_report = tier_blocks(source, actual)
    else:
        groups = (actual,)
        tiers = sorted({project(source.lookup(n)).tier for n in actual})
        block_report = [{"position": 0, "tier": tiers, "rows": list(actual)}]

    plan_raw = {"name": name, "model": source.model, "source": source.signature,
                "layout": layout, "groups": [list(group) for group in groups],
                "sequence": sequence}
    plan = Plan.decode(plan_raw)
    plan.prepare(source)  # re-checks source identity and native tier homogeneity
    planned = set(handoff["planned"])
    arrived = set(actual)
    accounting = {
        "strategy": NATIVE_STRATEGY if layout == "native" else FLAT_STRATEGY,
        "source": source.signature,
        "model": source.model,
        "planned": list(handoff["planned"]),
        "actual": list(actual),
        "kept": [name for name in handoff["planned"] if name in arrived],
        "dropped": [name for name in handoff["planned"] if name not in arrived],
        "added": [name for name in actual if name not in planned],
        "blocks": block_report,
        "suspended": False,
    }
    return plan, accounting
