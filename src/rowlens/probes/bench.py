"""Bench protocol pins a registry, a permitted rig set and companion sources."""
from dataclasses import dataclass

from .record import ingest
from ..vectors import ShapeError, content_id, digest, key, number, project, shape


@dataclass(frozen=True)
class Bench:
    name: str
    model: str
    source: str
    rigs: tuple[str, ...]
    peers: tuple[str, ...]
    width: int

    @classmethod
    def decode(cls, value):
        shape(value, ("name", "model", "source", "rigs", "peers", "width"))
        groups = []
        for tag in ("rigs", "peers"):
            candidates = value[tag]
            if not isinstance(candidates, list) or not 1 <= len(candidates) <= 8:
                raise ShapeError(f"bench needs a short {tag} list")
            names = tuple(sorted(key(x, tag) for x in candidates))
            if len(set(names)) != len(names):
                raise ShapeError(f"duplicate {tag} in bench")
            groups.append(names)
        if len(groups[1]) < 2:
            raise ShapeError("bench needs two independent companion choices")
        return cls(key(value["name"], "bench"), key(value["model"], "model"), digest(value["source"]),
                   *groups, number(value["width"], "bench width", 2, 64))

    def json(self):
        return {"name": self.name, "model": self.model, "source": self.source, "rigs": list(self.rigs),
                "peers": list(self.peers), "width": self.width}

    def confirm(self, source):
        if self.source != source.signature or self.model != source.model:
            raise ShapeError("bench does not use this model source")
        for peer in self.peers:
            source.lookup(peer)

    def admit(self, row, source):
        if row.model != self.model or row.bench != self.name or row.rig not in self.rigs:
            raise ShapeError("unregistered probe bench, build or rig")
        if row.width != self.width or row.peer not in self.peers or row.anchor == row.peer:
            raise ShapeError("probe differs from declared replay conditions")
        canonical = project(source.lookup(row.anchor)).coefficients
        if row.reference != canonical:
            raise ShapeError("probe reference differs from registry normalization")


def seal(bench, events, source):
    bench.confirm(source)
    rows = ingest(events)
    if not rows:
        raise ShapeError("cannot seal an empty replay bench")
    for row in rows:
        bench.admit(row, source)
    persisted = {"bench": bench.json(), "trials": [row.json() for row in rows]}
    return {"digest": content_id(persisted), **persisted}


def reopen(raw, source):
    shape(raw, ("digest", "bench", "trials"))
    bench = Bench.decode(raw["bench"])
    checked = seal(bench, raw["trials"], source)
    if checked != raw:
        raise ShapeError("sealed replay evidence changed")
    return bench, ingest(checked["trials"])


def coverage(bench, rows):
    counters = {rig: {"count": 0, "first": None, "last": None, "anchor_slots": {}, "peers": {}}
                for rig in bench.rigs}
    width = bench.width
    volumes = {}
    for row in rows:
        rig = counters[row.rig]
        rig["count"] += 1
        rig["first"] = row.run if rig["first"] is None else min(rig["first"], row.run)
        rig["last"] = row.run if rig["last"] is None else max(rig["last"], row.run)
        slots = rig["anchor_slots"]
        slots[str(row.slot)] = slots.get(str(row.slot), 0) + 1
        choices = rig["peers"]
        choices[row.peer] = choices.get(row.peer, 0) + 1
        ticket = (row.rig, row.run)
        volumes[ticket] = volumes.get(ticket, 0) + 1
    entries = []
    for (rig, run), count in sorted(volumes.items()):
        entries.append({"rig": rig, "run": run, "readings": count, "batch_width": width})
    return {"rigs": counters, "replays": entries, "observations": sum(rig["count"] for rig in counters.values())}


def sample_estimate(bench, rows, anchors):
    request = {key(anchor, "anchor") for anchor in anchors}
    tally = {anchor: 0 for anchor in sorted(request)}
    gaps = {anchor: set(bench.peers) for anchor in tally}
    for row in rows:
        if row.anchor in request:
            tally[row.anchor] += 1
            gaps[row.anchor].discard(row.peer)
    return {"anchors": tally, "unobserved_peers": {anchor: sorted(missing) for anchor,missing in gaps.items()}}


def rig_intervals(bench, rows):
    observed = {rig: set() for rig in bench.rigs}
    for row in rows:
        observed[row.rig].add(row.run)
    result = {}
    for rig, values in observed.items():
        ordered = sorted(values)
        intervals = []
        if ordered:
            start = end = ordered[0]
            for run in ordered[1:]:
                if run == end+1:
                    end = run
                else:
                    intervals.append([start, end])
                    start = end = run
            intervals.append([start,end])
        result[rig] = {"runs": len(ordered), "spans": intervals}
    return result
