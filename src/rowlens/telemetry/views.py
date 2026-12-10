"""The operator dashboard and trace exports for existing replay benches."""
from collections import Counter, defaultdict

from .stats import Measurements, check_band
from ..vectors import ShapeError, key, number


def categories(row):
    return (f"anchor/{row.anchor}", f"peer/{row.peer}", f"anchor-peer/{row.anchor}/{row.peer}",
            f"rig/{row.rig}", f"run/{row.rig}/{row.run}", f"run-peer/{row.rig}/{row.run}/{row.peer}",
            f"slot/{row.slot}", f"width/{row.width}", f"side/{row.side}")


def dashboard(trials, caution=2):
    number(caution, "absolute vector error control band", 0, 200)
    total = Measurements()
    by_category = defaultdict(Measurements)
    layout = defaultdict(Counter)
    for trial in trials:
        total.add(trial)
        for group in categories(trial):
            by_category[group].add(trial)
        layout[f"{trial.rig}/{trial.run}"][str(trial.side)] += 1
    global_value = total.render()
    views = {name: groups.render() for name, groups in sorted(by_category.items())}
    return {"totals": global_value, "views": views,
            "runs": {block: dict(sorted(sides.items())) for block, sides in sorted(layout.items())},
            "control_status": check_band(global_value, caution)}


def filter_rows(rows, anchor=None, rig=None, after=None):
    if anchor is not None:
        key(anchor, "anchor")
    if rig is not None:
        key(rig, "rig")
    if after is not None:
        number(after, "replay group")
    for row in rows:
        if anchor and row.anchor != anchor:
            continue
        if rig and row.rig != rig:
            continue
        if after is not None and row.run <= after:
            continue
        yield row


def triage_page(rows, anchor=None, rig=None, after=None, limit=80):
    number(limit, "page size", 1, 512)
    sources = list(filter_rows(rows, anchor, rig, after))
    clipped = sources[:limit]
    return {"rows": [row.json() for row in clipped], "complete": len(sources) == len(clipped),
            "seen": len(sources), "returned": len(clipped),
            "rig_counts": dict(sorted(Counter(row.rig for row in clipped).items()))}


def compare_reports(before, after):
    if set(before) != set(after):
        raise ShapeError("reports use different layouts")
    a = before["views"]
    b = after["views"]
    return {"same_totals": before["totals"] == after["totals"],
            "same_counts": before["runs"] == after["runs"],
            "changed_views": [name for name in sorted(a.keys() | b.keys()) if a.get(name) != b.get(name)],
            "before_status": before["control_status"], "after_status": after["control_status"]}


def dot_channels(features, candidates):
    return sum(left * right for left, right in zip(features, candidates))


def query_projection(trials, features):
    from .stats import Series
    from ..vectors import coordinates
    ray = coordinates(features)
    subsets = defaultdict(Series)
    aggregate = Series()
    outcomes = Counter()
    for trial in trials:
        difference = dot_channels(ray, trial.observed) - dot_channels(ray, trial.reference)
        outcomes["below" if difference < 0 else "above" if difference > 0 else "unchanged"] += 1
        aggregate.add(difference)
        subsets[trial.anchor].add(difference)
    return {"query": list(ray), "error": aggregate.render(), "directions": dict(sorted(outcomes.items())),
            "anchors": {name: summary.render() for name,summary in sorted(subsets.items())}}


def histogram_reconciles(summary):
    total = summary["totals"]["rows"]
    for group in ("anchor/", "peer/", "rig/", "side/", "slot/"):
        size = sum(value["rows"] for name,value in summary["views"].items() if name.startswith(group))
        if size != total:
            raise ShapeError(f"view does not reconcile: {group}")
    return total


def inspect_tolerance(rows, bound):
    from .stats import support_counts
    number(bound, "coordinate inspection bound", 0, 200)
    summary = dashboard(rows)
    return {"bound": bound, "observations": summary["totals"]["rows"],
            "axes": [support_counts(axis["histogram"], bound) for axis in summary["totals"]["axes"]]}
