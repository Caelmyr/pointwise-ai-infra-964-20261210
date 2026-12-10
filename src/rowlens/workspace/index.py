"""Release desk: source catalog, sealed benches, and adopted search artifacts."""
from pathlib import Path

from .disk import content_file, document, exclusive, put_object, read_bytes, read_object, replace_file, verified_file
from ..probes import Bench, coverage, diagnose_companions, fold_runs, ingest, reopen, rig_intervals, sample_estimate, seal
from ..search import Search, batch_retrieve, bind, compare_indexes, current, decode_pointers, describe_switch, explain, occupancy, promote, protected_blobs, request_set, retrieve, wire_pointers
from ..segments import Plan, build, build_handoff_plan, decode_handoff, outline, preview_from_bytes, read_native_block, verify
from ..telemetry import compare_reports, dashboard, histogram_reconciles, inspect_tolerance, query_projection, triage_page
from ..vectors import ShapeError, SourceSet, compare_source_sets, digest, inspect_source, json_bytes, key


class Desk:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.cabinet = self.root / "blobs"
        self.cabinet.mkdir(exist_ok=True)
        self.plans = self.root / "plans"
        self.plans.mkdir(exist_ok=True)
        self.evidence_home = self.root / "benches"
        self.evidence_home.mkdir(exist_ok=True)
        self.pointers_file = self.root / "active.json"

    def gate(self):
        return exclusive(self.root / "placement.lock")

    def register(self, raw):
        record = SourceSet.decode(raw)
        with self.gate():
            content_file(self.cabinet / (record.signature + ".source"), json_bytes(record.json()))
        return {"source": record.signature, "model": record.model, "rows": len(record.rows())}

    def source(self, identity):
        digest(identity)
        return SourceSet.decode(document(verified_file(self.cabinet / (identity + ".source"), identity)))

    def bench_file(self, name):
        return self.evidence_home / (key(name, "bench") + ".json")

    def register_bench(self, raw):
        bench = Bench.decode(raw)
        bench.confirm(self.source(bench.source))
        path = self.bench_file(bench.name)
        with self.gate():
            if path.exists():
                if read_object(path)["bench"] != bench.json():
                    raise ShapeError("bench identity already registered with different conditions")
            else:
                put_object(path, {"bench": bench.json(), "trials": [], "digest": None})
        return bench.json()

    def receive(self, name, raw):
        incoming = ingest(raw)
        with self.gate():
            path = self.bench_file(name)
            current_value = read_object(path)
            bench = Bench.decode(current_value["bench"])
            source = self.source(bench.source)
            for row in incoming:
                bench.admit(row, source)
            prior = ingest(current_value["trials"])
            updated = fold_runs(prior, incoming)
            if updated != prior:
                if current_value["digest"] is not None:
                    raise ShapeError("sealed bench rejects new observations")
                current_value["trials"] = [row.json() for row in updated]
                put_object(path, current_value)
        return {"bench": name, "added": len(updated)-len(prior), "rows": len(updated)}

    def freeze(self, name):
        with self.gate():
            path = self.bench_file(name)
            raw = read_object(path)
            bench = Bench.decode(raw["bench"])
            final = seal(bench, raw["trials"], self.source(bench.source))
            if raw["digest"] is None:
                put_object(path, final)
            elif final != raw:
                raise ShapeError("sealed bench contents differ")
        return {"bench": name, "digest": final["digest"], "rows": len(final["trials"])}

    def evidence(self, name):
        raw = read_object(self.bench_file(name))
        if raw["digest"] is None:
            raise ShapeError("freeze bench before reading evidence")
        bench, rows = reopen(raw, self.source(raw["bench"]["source"]))
        return bench, rows, raw["digest"]

    def coverage(self, name, anchors=()):
        bench, rows, proof = self.evidence(name)
        return {"proof": proof, "coverage": coverage(bench, rows), "rig_intervals": rig_intervals(bench, rows), "requested": sample_estimate(bench, rows, anchors)}

    def project_report(self, name, raw):
        _, rows, proof = self.evidence(name)
        return {"proof": proof, **query_projection(rows, Search.decode(raw).vector)}

    def inspect_source(self, identity, name=None):
        return inspect_source(self.source(identity), name)

    def tolerance(self, name, bound):
        _, rows, proof = self.evidence(name)
        return {"proof": proof, **inspect_tolerance(rows, bound)}

    def compare_sources(self, first, second):
        return compare_source_sets(self.source(first), self.source(second))

    def dashboard(self, name):
        bench, rows, proof = self.evidence(name)
        summary = dashboard(rows)
        histogram_reconciles(summary)
        return {"bench": bench.name, "proof": proof, "summary": summary}

    def compare(self, first, second):
        older = self.dashboard(first)
        newer = self.dashboard(second)
        return compare_reports(older["summary"], newer["summary"])

    def diagnose(self, name, threshold=2, min_groups=3):
        bench, rows, proof = self.evidence(name)
        report = diagnose_companions(bench, rows, threshold, min_groups)
        report["proof"] = proof
        return report

    def handoff(self, raw, name, sequence, layout="native"):
        manifest = decode_handoff(raw)
        source = self.source(manifest["source"])
        plan, accounting = build_handoff_plan(source, manifest, name, sequence, layout)
        self.schedule(plan.json())
        receipt = self.publish(name)
        return {"handoff": accounting, **receipt}

    def trace(self, name, **filters):
        bench, rows, proof = self.evidence(name)
        return {"proof": proof, "source": bench.source, **triage_page(rows, **filters)}

    def schedule(self, raw):
        order = Plan.decode(raw)
        preview = outline(order, self.source(order.source))
        with self.gate():
            content_file(self.plans / (order.name + ".json"), json_bytes(order.json()))
        return preview

    def order(self, plan):
        return Plan.decode(read_object(self.plans / (key(plan, "plan") + ".json")))

    def active(self):
        if not self.pointers_file.exists():
            return {}
        return decode_pointers(read_object(self.pointers_file))

    def publish(self, plan):
        order = self.order(plan)
        segment = build(order, self.source(order.source))
        with self.gate():
            before = self.active()
            after = promote(before, segment)
            content_file(self.cabinet / (segment.id + ".seg"), segment.bytes())
            if before != after:
                put_object(self.pointers_file, wire_pointers(after))
        return {**segment.report(), **occupancy(after, segment.id), "switch": describe_switch(before, after)}

    def load(self, fingerprint):
        digest(fingerprint)
        return verify(verified_file(self.cabinet / (fingerprint + ".seg"), fingerprint))

    def export(self, fingerprint, path):
        segment = self.load(fingerprint)
        replace_file(Path(path), segment.bytes())
        return segment.report()

    def reader(self, which):
        pointer = current(self.active(), which)
        return bind(pointer, self.load(pointer.segment))

    def query(self, which, raw):
        return retrieve(which, self.reader(which), Search.decode(raw))

    def score(self, which, raw, name):
        return explain(which, self.reader(which), Search.decode(raw), name)

    def compare_indexes(self, first, second, raw):
        return compare_indexes(self.load(first), self.load(second), Search.decode(raw))

    def block(self, fingerprint, position):
        return read_native_block(self.load(fingerprint), position)

    def audit(self, fingerprint):
        segment = self.load(fingerprint)
        return preview_from_bytes(segment.bytes(), self.source(segment.plan.source))

    def readers(self):
        active = self.active()
        return {"active": wire_pointers(active), "protection": protected_blobs(active)}

    def batch_query(self, which, raw):
        return batch_retrieve(which, self.reader(which), request_set(raw))
