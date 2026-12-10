"""Regression tests for the valid companion-swap diagnosis.

The rule under test: only observations sharing rig/run/anchor (and fixed
model/reference/slot/width) but differing in companion entry are comparable;
the exceedance metric is the L1 movement between the two side vectors; more
than two cells is a real exceedance and confirmation needs >= 3 valid groups.
"""
import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from rowlens.__main__ import main
from rowlens.probes import Bench, diagnose_companions, ingest
from rowlens.vectors import ShapeError
from rowlens.workspace import Desk
from tests.fixtures import catalog, prereg, probe, samples


def diagnose_events(source, events, name="normal", **kwargs):
    frame = Bench.decode(prereg(source, name=name))
    rows = ingest(events)
    return diagnose_companions(frame, rows, **kwargs)


class TestCompanionDiagnosis(TestCase):
    def setUp(self):
        self.source = catalog()
        self.frame = Bench.decode(prereg(self.source))

    def test_healthy_peer_insensitive_window_is_verified_with_zero_movement(self):
        report = diagnose_companions(self.frame, ingest(samples(self.source)))
        self.assertEqual(report["verdict"], "verified")
        self.assertEqual(report["summary"]["valid_groups"], 6)
        self.assertEqual(report["summary"]["valid_controls"], 12)
        self.assertEqual(report["summary"]["exceeding_controls"], 0)
        self.assertEqual(report["summary"]["max_movement"], 0)
        self.assertEqual(report["devices"][0]["exceeded_runs"], [])
        self.assertTrue(all(record["movement"] == 0
                            for group in report["devices"][0]["groups"]
                            for record in group["records"] if record["valid"]))

    def test_within_group_companion_swap_movement_four_is_violation_on_all_runs(self):
        report = diagnose_events(self.source, samples(self.source, alternate=True))
        self.assertEqual(report["verdict"], "violation")
        summary = report["summary"]
        self.assertEqual((summary["valid_groups"], summary["exceeding_groups"],
                          summary["exceeding_controls"], summary["max_movement"]),
                         (6, 6, 12, 4))
        device = report["devices"][0]
        self.assertEqual(device["rig"], "g0")
        self.assertEqual(device["exceeded_runs"], [0, 1, 2, 3, 4, 5])
        first_run = next(group for group in device["groups"] if group["run"] == 0)
        by_anchor = {record["anchor"]: record for record in first_run["records"]}
        # Direction is preserved as side1 - side0 with labelled peers.
        self.assertEqual(by_anchor["a"]["peer_from"], "c")
        self.assertEqual(by_anchor["a"]["peer_to"], "d")
        self.assertEqual(by_anchor["a"]["delta"], [-2, 2, 0, 0])
        self.assertEqual(by_anchor["a"]["movement_by_axis"], [2, 2, 0, 0])
        self.assertEqual(by_anchor["b"]["delta"], [2, -2, 0, 0])
        self.assertTrue(all(finding["exceeds"] for finding in report["findings"]))
        # Every finding keeps the reviewable raw observations and reference.
        for finding in report["findings"]:
            self.assertEqual(sum(abs(x) for x in finding["side_0"]["observed"]), 100)
            self.assertEqual(sum(abs(x) for x in finding["side_1"]["observed"]), 100)
            self.assertEqual(finding["reference"], finding["side_0"]["reference"])

    def test_movement_exactly_two_is_not_an_exceedance(self):
        events = [probe(self.source, anchor="a", run=0, side=0, direction=1),
                  probe(self.source, anchor="a", run=0, side=1, direction=0)]
        report = diagnose_events(self.source, events, min_groups=1)
        control = report["devices"][0]["groups"][0]["records"][0]
        self.assertEqual(control["movement"], 2)
        self.assertFalse(control["exceeds"])
        self.assertEqual(report["verdict"], "verified")

    def test_single_exceeding_group_below_three_groups_is_inconclusive_but_kept(self):
        events = [event for event in samples(self.source, alternate=True) if event["run"] == 0]
        report = diagnose_events(self.source, events)
        self.assertEqual(report["verdict"], "inconclusive")
        self.assertEqual(report["summary"]["valid_groups"], 1)
        self.assertEqual(len(report["findings"]), 2)
        self.assertTrue(all(finding["movement"] == 4 for finding in report["findings"]))
        self.assertEqual(report["devices"][0]["verdict"], "inconclusive")

    def test_missing_side_is_excluded_and_does_not_poison_three_clean_groups(self):
        events = samples(self.source) + [probe(self.source, run=9, anchor="a", side=0)]
        report = diagnose_events(self.source, events)
        self.assertEqual(report["verdict"], "verified")
        self.assertEqual(report["summary"]["excluded_controls"], 1)
        excluded = report["excluded"][0]
        self.assertEqual(excluded["reason"], "missing_side")
        self.assertEqual(excluded["missing_sides"], [1])
        self.assertEqual(excluded["present"][0]["peer"], "c")

    def test_same_peer_both_sides_is_not_a_companion_control(self):
        events = [probe(self.source, run=0, anchor="a", side=0),
                  probe(self.source, run=0, anchor="a", side=1, peer="c")]
        report = diagnose_events(self.source, events, min_groups=1)
        self.assertEqual(report["verdict"], "inconclusive")
        self.assertEqual(report["excluded"][0]["reason"], "companion_not_changed")
        self.assertEqual(report["summary"]["valid_controls"], 0)

    def test_shifted_slot_reference_width_and_model_are_rejected_as_controls(self):
        cases = [
            ({"slot": 1}, "anchor_position_shift"),
            ({"reference": [59, 21, 20, 0]}, "reference_mismatch"),
            ({"width": 3}, "width_mismatch"),
            ({"model": "other-model"}, "model_mismatch"),
        ]
        for changes, reason in cases:
            with self.subTest(reason=reason):
                events = [probe(self.source, run=0, anchor="a", side=0),
                          probe(self.source, run=0, anchor="a", side=1, **changes)]
                report = diagnose_events(self.source, events, min_groups=1)
                self.assertEqual(report["excluded"][0]["reason"], reason)
                self.assertEqual(report["summary"]["valid_controls"], 0)

    def test_verdict_does_not_depend_on_window_name(self):
        events = ingest(samples(self.source, alternate=True))
        alpha = diagnose_companions(Bench.decode(prereg(self.source, name="alpha")), events)
        beta = diagnose_companions(Bench.decode(prereg(self.source, name="beta")), events)
        self.assertEqual(alpha["verdict"], beta["verdict"])
        self.assertEqual(alpha["summary"], beta["summary"])
        self.assertEqual([(f["rig"], f["run"], f["movement"]) for f in alpha["findings"]],
                         [(f["rig"], f["run"], f["movement"]) for f in beta["findings"]])
        self.assertNotEqual(alpha["bench"], beta["bench"])

    def test_shard_split_reverse_order_and_duplicate_send_give_same_verdict_and_proof(self):
        raw = samples(self.source, alternate=True)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            primary = Desk(root / "primary")
            primary.register(self.source.json())
            primary.register_bench(prereg(self.source))
            primary.receive("normal", raw[::2])
            primary.receive("normal", raw[1::2])
            sealed = primary.freeze("normal")

            replay = Desk(root / "replay")
            replay.register(self.source.json())
            replay.register_bench(prereg(self.source))
            replay.receive("normal", raw[1::2])          # second shard first
            replay.receive("normal", raw[::2])           # first shard
            duplicate = replay.receive("normal", raw[::2])  # duplicate send
            self.assertEqual(duplicate["added"], 0)
            resealed = replay.freeze("normal")
            self.assertEqual(resealed["digest"], sealed["digest"])
            self.assertEqual(replay.diagnose("normal"), primary.diagnose("normal"))

    def test_cli_diagnose_prints_three_state_report(self):
        with TemporaryDirectory() as tmp:
            desk = Desk(tmp)
            desk.register(self.source.json())
            desk.register_bench(prereg(self.source))
            desk.receive("normal", samples(self.source, alternate=True))
            desk.freeze("normal")
            output = StringIO()
            code = main(["--state", str(tmp), "diagnose", "normal"], output)
            self.assertEqual(code, 0)
            report = json.loads(output.getvalue())
            self.assertEqual(report["verdict"], "violation")
            self.assertEqual(report["proof"], desk.dashboard("normal")["proof"])
            self.assertEqual(report["summary"]["exceeding_groups"], 6)
