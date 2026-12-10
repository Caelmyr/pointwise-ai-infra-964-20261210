from unittest import TestCase

from rowlens.probes import Bench, coverage, fold_runs, ingest, reopen, rig_intervals, sample_estimate, seal
from rowlens.vectors import ShapeError
from tests.fixtures import catalog, prereg, probe, samples


class TestProbes(TestCase):
    def setUp(self):
        self.source = catalog()
        self.frame = Bench.decode(prereg(self.source))

    def test_replay_shards_and_duplicate_events_have_same_sealed_digest(self):
        raw = samples(self.source)
        whole = seal(self.frame,raw,self.source)
        left,right = ingest(raw[1::2]),ingest(raw[::2])
        merged = fold_runs(left,right)
        self.assertEqual(whole, seal(self.frame,[row.json() for row in merged[::-1]],self.source))
        self.assertEqual(whole,seal(self.frame,raw[-1:]+raw[::-1],self.source))

    def test_new_coordinates_cannot_overwrite_existing_probe_identity(self):
        a = probe(self.source)
        b = probe(self.source,direction=-1)
        for events in ((a,b),(b,a)):
            with self.assertRaisesRegex(ShapeError,"conflicting probe"):
                ingest(events)
        with self.assertRaisesRegex(ShapeError,"conflicting retry"):
            fold_runs(ingest([a]),ingest([b]))

    def test_bench_binds_referent_rig_width_and_peer(self):
        for changes in ({"width":3}, {"peer":"z"}, {"rig":"alien"}, {"model":"older"}):
            with self.subTest(changes=changes), self.assertRaises(ShapeError):
                seal(self.frame,[probe(self.source,**changes)],self.source)

    def test_valid_shape_wrong_reference_cannot_pass_calibration(self):
        bad = probe(self.source, reference=[59,21,20,0])
        with self.assertRaisesRegex(ShapeError,"differs from registry"):
            seal(self.frame, [bad], self.source)
        zero = probe(self.source, observed=[0,0,0,0])
        with self.assertRaisesRegex(ShapeError,"normalization total"):
            seal(self.frame,[zero],self.source)

    def test_reopen_reconciles_final_log_with_evidence_digest(self):
        pinned = seal(self.frame,samples(self.source),self.source)
        frame, rows = reopen(pinned,self.source)
        self.assertEqual(frame,self.frame)
        self.assertEqual(len(rows),24)
        with self.assertRaisesRegex(ShapeError,"sealed replay evidence changed"):
            reopen(dict(pinned,trials=pinned["trials"][:-1]),self.source)

    def test_replay_coverage_preserves_empty_rig_and_group_gap(self):
        frame = Bench.decode(prereg(self.source,rigs=["g0","spare"]))
        rows = ingest([probe(self.source,run=i) for i in (2,3,5)])
        self.assertEqual(coverage(frame,rows)["rigs"]["spare"]["count"],0)
        self.assertEqual(rig_intervals(frame,rows)["g0"],{"runs":3,"spans":[[2,3],[5,5]]})
        self.assertEqual(sample_estimate(frame,rows,["a","z"])["unobserved_peers"],{"a":["d"],"z":["c","d"]})
