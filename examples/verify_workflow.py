#!/usr/bin/env python3.11
"""End-to-end Rowlens verification for the companion-swap investigation.

Runs the exact operational sequence from the work order against fixtures
produced by ``examples/prepare.py``:

  1. healthy ``routine`` window: seal/freeze, diagnose, manual flat + native
     publishes, real CLI queries and a separate-process file reload;
  2. ``east`` vs ``west``: the old aggregate report is identical, while the
     new valid companion-control diagnosis clears east and flags every west
     lane0 replay group (movement 4 > band 2); shard split / reverse order /
     duplicate send do not change the verdict;
  3. ``waiting.json`` queue replacement (planned a,b -> actual a,z with z on
     another scale tier): the chosen strategy regroups the ACTUAL rows into
     same-tier native blocks [[a],[z]] and promotes only the native reader;
     the legacy reader keeps the previous compatible flat segment; negative
     guards and a fresh-process reopen are checked.

Stdlib only for orchestration; the Rowlens package is imported from this
repository's ``src`` tree.  Usage: python3.11 examples/verify_workflow.py WORKDIR
(WORKDIR/input must contain prepare.py output; it is generated if missing).
"""
import hashlib
import json
import os
import subprocess
import sys
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))

from rowlens.vectors import SourceSet  # noqa: E402

ENV = {**os.environ, "PYTHONPATH": str(SRC), "PYTHONDONTWRITEBYTECODE": "1"}
PY = sys.executable
QUERY_FILE = "query.json"


class Verification:
    def __init__(self, work):
        self.work = Path(work)
        self.input = self.work / "input"
        self.desk = self.work / "desk"
        self.alt = self.work / "desk-alt"
        self.checks = []
        self.evidence = {}
        self.failures = []

    def check(self, cid, condition, detail=""):
        ok = bool(condition)
        self.checks.append({"id": cid, "ok": ok, "detail": str(detail)})
        print(f"[{'PASS' if ok else 'FAIL'}] {cid} {detail}")
        if not ok:
            self.failures.append(cid)
        return ok

    def rl(self, state, *args, expect=0):
        proc = subprocess.run(
            [PY, "-B", "-m", "rowlens", "--state", str(state), *args],
            capture_output=True, text=True, env=ENV, timeout=120)
        if proc.returncode != expect:
            raise AssertionError(
                f"rowlens {args} rc={proc.returncode} (expected {expect})\n"
                f"stdout: {proc.stdout}\nstderr: {proc.stderr}")
        if proc.stdout.strip():
            return json.loads(proc.stdout)
        return None

    def rl_file_query(self, reader, query_path, segment_path):
        proc = subprocess.run(
            [PY, "-B", "-m", "rowlens", "query-file", reader,
             str(query_path), str(segment_path)],
            capture_output=True, text=True, env=ENV, timeout=120)
        return proc

    def file_sha(self, path):
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()

    def run(self):
        self.ensure_inputs()
        registry_raw = json.loads((self.input / "registry.json").read_text(encoding="ascii"))
        source_sig = SourceSet.decode(registry_raw).signature
        model = registry_raw["model"]
        query_raw = json.loads((self.input / QUERY_FILE).read_text(encoding="ascii"))
        self.evidence["source"] = {"signature": source_sig, "model": model}

        self.phase_healthy(source_sig, model, query_raw)
        self.phase_east_west(source_sig)
        self.phase_waiting(source_sig, query_raw)
        self.phase_http(source_sig)

        report = {"source": self.evidence["source"], "checks": self.checks,
                  "evidence": self.evidence, "failures": self.failures}
        (self.work / "verification-report.json").write_text(
            json.dumps(report, ensure_ascii=True, indent=2, sort_keys=True) + "\n",
            encoding="ascii")
        print(f"\nVerification report written to {self.work / 'verification-report.json'}")
        print(f"Checks: {len(self.checks) - len(self.failures)}/{len(self.checks)} passed")
        if self.failures:
            print("FAILED CHECKS: " + ", ".join(self.failures))
            return 1
        print("ALL WORKFLOW CHECKS PASSED")
        return 0

    def ensure_inputs(self):
        if not (self.input / "registry.json").exists():
            self.input.mkdir(parents=True, exist_ok=True)
            proc = subprocess.run([PY, str(ROOT / "examples" / "prepare.py"), str(self.input)],
                                  capture_output=True, text=True, env=ENV, timeout=120)
            if proc.returncode != 0:
                raise AssertionError(f"prepare.py failed: {proc.stderr}")
        print(f"Inputs: {self.input}")

    # ------------------------------------------------------------------ phase 1
    def phase_healthy(self, source_sig, model, query_raw):
        print("\n=== Phase 1: healthy routine freeze, publish, query, file reload ===")
        reg = self.rl(self.desk, "source", self.input / "registry.json")
        self.check("B1-source-registered", reg["source"] == source_sig and reg["rows"] == 5, reg)

        for bench in ("routine", "east", "west"):
            info = self.rl(self.desk, "bench", self.input / f"{bench}.json")
            self.check(f"B2-bench-{bench}", info["source"] == source_sig and info["model"] == model,
                      f"rigs={info['rigs']} peers={info['peers']} width={info['width']}")

        ing0 = self.rl(self.desk, "ingest", "routine", self.input / "routine-0.ndjson")
        ing1 = self.rl(self.desk, "ingest", "routine", self.input / "routine-1.ndjson")
        self.check("B3-routine-shards-merged",
                   ing0 == {"bench": "routine", "added": 4, "rows": 4}
                   and ing1 == {"bench": "routine", "added": 4, "rows": 8}, (ing0, ing1))

        frozen = self.rl(self.desk, "freeze", "routine")
        d_routine = frozen["digest"]
        self.check("B4-routine-frozen", frozen["rows"] == 8 and len(d_routine) == 64, frozen)
        self.evidence["routine_proof"] = d_routine

        report = self.rl(self.desk, "report", "routine")
        self.check("B5-routine-report-band",
                   report["summary"]["totals"]["rows"] == 8
                   and report["summary"]["control_status"] == "within-control-band",
                   report["summary"]["control_status"])
        self.evidence["routine_report"] = report["summary"]

        diag_default = self.rl(self.desk, "diagnose", "routine")
        self.check("B6-routine-default-needs-3-groups",
                   diag_default["verdict"] == "inconclusive"
                   and diag_default["summary"]["valid_groups"] == 2
                   and diag_default["summary"]["exceeding_controls"] == 0,
                   diag_default["verdict"])
        diag_healthy = self.rl(self.desk, "diagnose", "routine", "--min-groups", "2")
        self.check("B7-routine-healthy-controls-zero-movement",
                   diag_healthy["verdict"] == "verified"
                   and diag_healthy["summary"]["max_movement"] == 0
                   and diag_healthy["summary"]["valid_controls"] == 4,
                   diag_healthy["summary"])
        self.evidence["diagnose_routine"] = diag_healthy

        preview_initial = self.rl(self.desk, "plan", self.input / "initial.json")
        self.check("B8-initial-flat-plan",
                   preview_initial["layout"] == "flat" and preview_initial["rows"] == ["a", "b"]
                   and preview_initial["fits_readers"] == ["legacy", "native"], preview_initial)
        pub_initial = self.rl(self.desk, "publish", "initial")
        s_init = pub_initial["segment"]
        self.check("B9-publish-initial-flat-both-readers",
                   pub_initial["layout"] == "flat" and pub_initial["rows"] == ["a", "b"]
                   and pub_initial["sequence"] == 1
                   and pub_initial["active_readers"] == ["legacy", "native"],
                   {"segment": s_init, "switch": pub_initial["switch"]})
        self.evidence["segments"] = {"initial_flat": s_init}

        preview_ordinary = self.rl(self.desk, "plan", self.input / "ordinary.json")
        self.check("B10-ordinary-native-plan",
                   preview_ordinary["layout"] == "native"
                   and [b["rows"] for b in preview_ordinary["blocks"]] == [["a", "b"]],
                   preview_ordinary["blocks"])
        pub_ordinary = self.rl(self.desk, "publish", "ordinary")
        s_ord = pub_ordinary["segment"]
        changed_ordinary = {c["reader"]: c for c in pub_ordinary["switch"]["changed"]}
        self.check("B11-publish-ordinary-native-only-native-moves",
                   pub_ordinary["layout"] == "native" and pub_ordinary["rows"] == ["a", "b"]
                   and pub_ordinary["active_readers"] == ["native"]
                   and changed_ordinary["native"]["old"] == s_init
                   and changed_ordinary["native"]["new"] == s_ord
                   and pub_ordinary["switch"]["retained"] == ["legacy"],
                   pub_ordinary["switch"])
        self.evidence["segments"]["ordinary_native"] = s_ord

        active = self.rl(self.desk, "active")
        self.check("B12-active-baseline",
                   active["active"]["legacy"]["segment"] == s_init
                   and active["active"]["native"]["segment"] == s_ord
                   and active["active"]["legacy"]["sequence"] == 1
                   and active["active"]["native"]["sequence"] == 2, active["active"])

        q_legacy = self.rl(self.desk, "query", "legacy", self.input / QUERY_FILE)
        q_native = self.rl(self.desk, "query", "native", self.input / QUERY_FILE)
        expected_hits = [{"key": "a", "score": 100}, {"key": "b", "score": 0}]
        self.check("B13-cli-queries-baseline",
                   q_legacy["segment"] == s_init and q_legacy["hits"] == expected_hits
                   and q_native["segment"] == s_ord and q_native["hits"] == expected_hits,
                   {"legacy": q_legacy["hits"], "native": q_native["hits"]})
        self.evidence["baseline_queries"] = {"legacy": q_legacy, "native": q_native}

        ord_file = self.work / "ordinary.seg"
        self.rl(self.desk, "export", s_ord, ord_file)
        self.check("B14-exported-native-bytes-are-content-addressed",
                   self.file_sha(ord_file) == s_ord)
        reloaded = self.rl_file_query("native", self.input / QUERY_FILE, ord_file)
        self.check("B15-other-process-loads-native-file",
                   reloaded.returncode == 0
                   and json.loads(reloaded.stdout)["segment"] == s_ord
                   and json.loads(reloaded.stdout)["hits"] == expected_hits,
                   reloaded.stdout or reloaded.stderr)

        init_file = self.work / "initial.seg"
        self.rl(self.desk, "export", s_init, init_file)
        self.check("B16-exported-flat-bytes-are-content-addressed",
                   self.file_sha(init_file) == s_init)
        reloaded_flat = self.rl_file_query("legacy", self.input / QUERY_FILE, init_file)
        self.check("B17-other-process-loads-flat-file-with-legacy",
                   reloaded_flat.returncode == 0
                   and json.loads(reloaded_flat.stdout)["hits"] == expected_hits,
                   reloaded_flat.stdout or reloaded_flat.stderr)

        rejected = self.rl_file_query("legacy", self.input / QUERY_FILE, ord_file)
        self.check("B18-legacy-rejects-native-file-in-other-process",
                   rejected.returncode == 2
                   and "legacy reader can only adopt flat segments" in rejected.stderr,
                   rejected.stderr.strip())

        healthy_ticket = self.work / "healthy-handoff.json"
        healthy_ticket.write_text(json.dumps(
            {"source": source_sig, "planned": ["a", "b"], "actual": ["a", "b"]},
            sort_keys=True) + "\n", encoding="ascii")
        pub_hab = self.rl(self.desk, "handoff", healthy_ticket,
                          "--name", "healthy-ab", "--sequence", "3")
        s_hab = pub_hab["segment"]
        self.check("B19-healthy-handoff-uses-chosen-native-strategy",
                   pub_hab["layout"] == "native" and pub_hab["rows"] == ["a", "b"]
                   and [b["rows"] for b in pub_hab["handoff"]["blocks"]] == [["a", "b"]]
                   and [b["tier"] for b in pub_hab["handoff"]["blocks"]] == [0]
                   and pub_hab["switch"]["retained"] == ["legacy"],
                   pub_hab["handoff"])
        self.evidence["segments"]["healthy_handoff_native"] = s_hab
        active = self.rl(self.desk, "active")
        self.check("B20-active-after-healthy-handoff",
                   active["active"]["legacy"]["segment"] == s_init
                   and active["active"]["native"]["segment"] == s_hab
                   and active["active"]["native"]["sequence"] == 3, active["active"])
        q_hab = self.rl(self.desk, "query", "native", self.input / QUERY_FILE)
        hab_file = self.work / "healthy-ab.seg"
        self.rl(self.desk, "export", s_hab, hab_file)
        q_hab_file = self.rl_file_query("native", self.input / QUERY_FILE, hab_file)
        self.check("B21-healthy-handoff-query-and-file-reload",
                   q_hab["segment"] == s_hab and q_hab["hits"] == expected_hits
                   and q_hab_file.returncode == 0
                   and json.loads(q_hab_file.stdout)["hits"] == expected_hits,
                   q_hab["hits"])

    # ------------------------------------------------------------------ phase 2
    def phase_east_west(self, source_sig):
        print("\n=== Phase 2: east vs west - identical old reports, new diagnosis ===")
        for bench, shards in (("east", ("east-0.ndjson", "east-1.ndjson")),
                              ("west", ("west-0.ndjson", "west-1.ndjson"))):
            self.rl(self.desk, "ingest", bench, self.input / shards[0])
            ing = self.rl(self.desk, "ingest", bench, self.input / shards[1])
            frozen = self.rl(self.desk, "freeze", bench)
            self.check(f"C1-freeze-{bench}", frozen["rows"] == 24 and ing["rows"] == 24, frozen)
            self.evidence[f"{bench}_proof"] = frozen["digest"]

        compare = self.rl(self.desk, "compare", "east", "west")
        self.check("C2-old-reports-identical",
                   compare["same_totals"] is True and compare["same_counts"] is True
                   and compare["changed_views"] == []
                   and compare["before_status"] == "within-control-band"
                   and compare["after_status"] == "within-control-band", compare)
        self.evidence["compare_east_west"] = compare

        diag_east = self.rl(self.desk, "diagnose", "east")
        self.check("C3-east-verified-clean",
                   diag_east["verdict"] == "verified"
                   and diag_east["summary"]["valid_groups"] == 6
                   and diag_east["summary"]["valid_controls"] == 12
                   and diag_east["summary"]["exceeding_controls"] == 0
                   and diag_east["summary"]["max_movement"] == 0
                   and diag_east["devices"][0]["rig"] == "lane0"
                   and diag_east["devices"][0]["exceeded_runs"] == [],
                   diag_east["summary"])
        self.evidence["diagnose_east"] = diag_east

        diag_west = self.rl(self.desk, "diagnose", "west")
        summary = diag_west["summary"]
        device = diag_west["devices"][0]
        self.check("C4-west-violation-lane0-runs-0-5",
                   diag_west["verdict"] == "violation"
                   and (summary["valid_groups"], summary["exceeding_groups"],
                        summary["exceeding_controls"], summary["max_movement"]) == (6, 6, 12, 4)
                   and device["rig"] == "lane0"
                   and device["exceeded_runs"] == [0, 1, 2, 3, 4, 5],
                   {"verdict": diag_west["verdict"], "summary": summary,
                    "exceeded_runs": device["exceeded_runs"]})
        run0 = {f["anchor"]: f for f in diag_west["findings"] if f["run"] == 0}
        self.check("C5-west-direction-and-reviewable-observations",
                   run0["a"]["delta"] == [-2, 2, 0, 0]
                   and run0["a"]["peer_from"] == "peer-c" and run0["a"]["peer_to"] == "peer-d"
                   and run0["a"]["movement"] == 4
                   and run0["b"]["delta"] == [2, -2, 0, 0]
                   and diag_west["proof"] == self.evidence["west_proof"]
                   and all(f["side_0"]["observed"] and f["side_1"]["observed"]
                           and f["reference"] for f in diag_west["findings"]),
                   {"run0_a": run0["a"], "run0_b": run0["b"]})
        self.evidence["diagnose_west"] = diag_west

        # Invariance: different shard order, reverse arrival and duplicate send.
        self.rl(self.alt, "source", self.input / "registry.json")
        self.rl(self.alt, "bench", self.input / "west.json")
        self.rl(self.alt, "ingest", "west", self.input / "west-1.ndjson")
        self.rl(self.alt, "ingest", "west", self.input / "west-0.ndjson")
        dup = self.rl(self.alt, "ingest", "west", self.input / "west-0.ndjson")
        alt_frozen = self.rl(self.alt, "freeze", "west")
        alt_diag = self.rl(self.alt, "diagnose", "west")
        self.check("C6-shard-order-duplicate-invariance",
                   dup["added"] == 0
                   and alt_frozen["digest"] == self.evidence["west_proof"]
                   and alt_diag == diag_west,
                   {"dup": dup, "alt_proof": alt_frozen["digest"],
                    "main_proof": self.evidence["west_proof"]})

    # ------------------------------------------------------------------ phase 3
    def phase_waiting(self, source_sig, query_raw):
        print("\n=== Phase 3: waiting.json queue replacement a,b -> a,z ===")
        waiting = json.loads((self.input / "waiting.json").read_text(encoding="ascii"))
        self.check("D1-waiting-manifest",
                   waiting == {"source": source_sig, "planned": ["a", "b"], "actual": ["a", "z"]},
                   waiting)
        before = self.rl(self.desk, "active")["active"]
        s_init = self.evidence["segments"]["initial_flat"]
        s_hab = self.evidence["segments"]["healthy_handoff_native"]
        self.check("D2-state-before-queue-replacement",
                   before["legacy"]["segment"] == s_init and before["native"]["segment"] == s_hab
                   and before["legacy"]["sequence"] == 1 and before["native"]["sequence"] == 3,
                   before)

        mixed = self.work / "mixed-az.json"
        mixed.write_text(json.dumps({
            "name": "mixed-az", "model": self.evidence["source"]["model"], "source": source_sig,
            "layout": "native", "groups": [["a", "z"]], "sequence": 4}, sort_keys=True) + "\n",
            encoding="ascii")
        mixed_proc = subprocess.run(
            [PY, "-B", "-m", "rowlens", "--state", str(self.desk), "plan", str(mixed)],
            capture_output=True, text=True, env=ENV)
        after_mixed = self.rl(self.desk, "active")["active"]
        self.check("D3-mixed-tier-block-rejected-and-pointer-unchanged",
                   mixed_proc.returncode == 2
                   and "mixes scale tiers" in mixed_proc.stderr
                   and after_mixed == before
                   and not (self.desk / "plans" / "mixed-az.json").exists(),
                   mixed_proc.stderr.strip())

        bad_ticket = self.work / "waiting-bad-row.json"
        bad_ticket.write_text(json.dumps(
            {"source": source_sig, "planned": ["a", "b"], "actual": ["a", "q"]},
            sort_keys=True) + "\n", encoding="ascii")
        bad_proc = subprocess.run([PY, "-B", "-m", "rowlens", "--state", str(self.desk),
                                   "handoff", str(bad_ticket), "--name", "queue-bad",
                                   "--sequence", "5"], capture_output=True, text=True, env=ENV)
        after_bad = self.rl(self.desk, "active")["active"]
        self.check("D4-unknown-actual-row-suspends",
                   bad_proc.returncode == 2 and "unknown vector q" in bad_proc.stderr
                   and after_bad == before
                   and not (self.desk / "plans" / "queue-bad.json").exists(),
                   bad_proc.stderr.strip())

        receipt = self.rl(self.desk, "handoff", self.input / "waiting.json",
                          "--name", "queue-actual-az", "--sequence", "4")
        s_q = receipt["segment"]
        self.evidence["segments"]["queue_az_native"] = s_q
        self.check("D5-handoff-delivers-actual-az-native-blocks",
                   receipt["layout"] == "native" and receipt["rows"] == ["a", "z"]
                   and [b["rows"] for b in receipt["handoff"]["blocks"]] == [["a"], ["z"]]
                   and [b["tier"] for b in receipt["handoff"]["blocks"]] == [0, 1]
                   and receipt["handoff"]["dropped"] == ["b"]
                   and receipt["handoff"]["added"] == ["z"]
                   and receipt["handoff"]["kept"] == ["a"]
                   and receipt["active_readers"] == ["native"],
                   {"segment": s_q, "handoff": receipt["handoff"], "switch": receipt["switch"]})
        changed = {c["reader"]: c for c in receipt["switch"]["changed"]}
        self.check("D6-switch-moves-only-native-reader",
                   set(changed) == {"native"}
                   and changed["native"]["old"] == s_hab
                   and changed["native"]["new"] == s_q
                   and changed["native"]["old_sequence"] == 3
                   and changed["native"]["new_sequence"] == 4
                   and receipt["switch"]["retained"] == ["legacy"],
                   receipt["switch"])

        after = self.rl(self.desk, "active")["active"]
        self.check("D7-readers-adopt-different-segments",
                   after["legacy"]["segment"] == s_init
                   and after["legacy"]["sequence"] == 1
                   and after["native"]["segment"] == s_q
                   and after["native"]["sequence"] == 4
                   and s_init != s_q, after)
        self.evidence["active_after_waiting"] = after

        q_native = self.rl(self.desk, "query", "native", self.input / QUERY_FILE)
        q_legacy = self.rl(self.desk, "query", "legacy", self.input / QUERY_FILE)
        self.check("D8-native-sees-z-from-new-segment",
                   q_native["segment"] == s_q and q_native["layout"] == "native"
                   and q_native["hits"] == [{"key": "z", "score": 300},
                                            {"key": "a", "score": 100}], q_native["hits"])
        self.check("D9-legacy-still-queries-previous-compatible-ab-segment",
                   q_legacy["segment"] == s_init
                   and q_legacy["hits"] == [{"key": "a", "score": 100},
                                            {"key": "b", "score": 0}]
                   and all(h["key"] != "z" for h in q_legacy["hits"]), q_legacy["hits"])
        self.evidence["waiting_queries"] = {"native": q_native, "legacy": q_legacy}

        score_z = self.rl(self.desk, "score", "native", self.input / QUERY_FILE, "z")
        score_a = self.rl(self.desk, "score", "native", self.input / QUERY_FILE, "a")
        score_b = self.rl(self.desk, "score", "legacy", self.input / QUERY_FILE, "b")
        self.check("D10-score-rechecks-vectors-tiers-and-segments",
                   score_z["score"] == 300 and score_z["tier"] == 1 and score_z["segment"] == s_q
                   and score_a["score"] == 100 and score_a["tier"] == 0 and score_a["segment"] == s_q
                   and score_b["score"] == 0 and score_b["segment"] == s_init,
                   {"z": score_z, "a": score_a, "b": score_b})

        audit = self.rl(self.desk, "audit", s_q)
        block0 = self.rl(self.desk, "block", s_q, "0")
        block1 = self.rl(self.desk, "block", s_q, "1")
        self.check("D11-published-file-audits-to-current-source",
                   audit["audit"]["checked_source"] == source_sig
                   and audit["audit"]["row_order"] == ["a", "z"]
                   and audit["audit"]["stable_rows"] == 2
                   and [r["key"] for r in block0["rows"]] == ["a"]
                   and block0["directory"]["tier"] == 0
                   and [r["key"] for r in block1["rows"]] == ["z"]
                   and block1["directory"]["tier"] == 1,
                   {"audit": audit["audit"], "block0": block0["directory"],
                    "block1": block1["directory"]})
        self.evidence["queue_audit"] = audit

        q_file = self.work / "queue-az.seg"
        self.rl(self.desk, "export", s_q, q_file)
        file_query = self.rl_file_query("native", self.input / QUERY_FILE, q_file)
        legacy_on_native = self.rl_file_query("legacy", self.input / QUERY_FILE, q_file)
        self.check("D12-exported-queue-segment-reloads-in-another-process",
                   self.file_sha(q_file) == s_q and file_query.returncode == 0
                   and json.loads(file_query.stdout)["hits"]
                   == [{"key": "z", "score": 300}, {"key": "a", "score": 100}],
                   file_query.stdout or file_query.stderr)
        self.check("D13-legacy-process-refuses-native-queue-file",
                   legacy_on_native.returncode == 2
                   and "legacy reader can only adopt flat segments" in legacy_on_native.stderr,
                   legacy_on_native.stderr.strip())

        reopen_code = (
            "import json,sys; from rowlens.workspace import Desk; "
            "desk=Desk(sys.argv[1]); req=json.load(open(sys.argv[2])); "
            "print(json.dumps({'active':desk.readers()['active'], "
            "'native':desk.query('native',req), 'legacy':desk.query('legacy',req)}, "
            "sort_keys=True))"
        )
        reopen = subprocess.run([PY, "-B", "-c", reopen_code, str(self.desk),
                                str(self.input / QUERY_FILE)],
                               capture_output=True, text=True, env=ENV, timeout=120)
        self.check("D14-fresh-process-reopen-matches-delivery",
                   reopen.returncode == 0, reopen.stderr)
        if reopen.returncode == 0:
            reopened = json.loads(reopen.stdout)
            rn = reopened["native"]
            rl = reopened["legacy"]
            self.check("D14b-reopened-pointers-and-hits",
                       reopened["active"]["native"]["segment"] == s_q
                       and reopened["active"]["legacy"]["segment"] == s_init
                       and rn["hits"] == [{"key": "z", "score": 300}, {"key": "a", "score": 100}]
                       and rl["hits"] == [{"key": "a", "score": 100}, {"key": "b", "score": 0}],
                       {"native": rn["hits"], "legacy": rl["hits"]})
            self.evidence["reopen"] = reopened

    # ------------------------------------------------------------------ phase 4
    def phase_http(self, source_sig):
        print("\n=== Phase 4: read-only HTTP entry serves adopted pointers ===")
        from rowlens.httpread import ReaderServer
        s_q = self.evidence["segments"]["queue_az_native"]
        s_init = self.evidence["segments"]["initial_flat"]
        server = ReaderServer(("127.0.0.1", 0), self.desk)
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            conn = HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/index/native")
            native_index = json.loads(conn.getresponse().read())
            conn.close()
            conn = HTTPConnection("127.0.0.1", port, timeout=5)
            body = (self.input / QUERY_FILE).read_bytes()
            conn.request("POST", "/query/native", body=body,
                        headers={"Content-Type": "application/json"})
            native_query = json.loads(conn.getresponse().read())
            conn.close()
            conn = HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/index/legacy")
            legacy_index = json.loads(conn.getresponse().read())
            conn.close()
            self.check("E1-http-native-serves-queue-segment",
                       native_index["segment"] == s_q
                       and native_query["hits"] == [{"key": "z", "score": 300},
                                                    {"key": "a", "score": 100}],
                       {"index": native_index.get("segment"), "hits": native_query.get("hits")})
            self.check("E2-http-legacy-keeps-flat-segment",
                       legacy_index["segment"] == s_init, legacy_index.get("segment"))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


def main(argv):
    work = Path(argv[0]) if argv else Path(os.environ.get("ROWLENS_VERIFY_WORK", "/tmp/rowlens-verify"))
    verifier = Verification(work)
    try:
        return verifier.run()
    except Exception as error:  # noqa: BLE001 - verification driver reports any failure
        print(f"\nVERIFICATION DRIVER ERROR: {type(error).__name__}: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
