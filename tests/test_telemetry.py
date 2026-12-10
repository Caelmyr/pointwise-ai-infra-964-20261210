from unittest import TestCase

from rowlens.probes import ingest
from rowlens.telemetry import compare_reports, dashboard, histogram_reconciles, inspect_tolerance, query_projection, triage_page
from rowlens.telemetry.stats import Series
from rowlens.vectors import ShapeError
from tests.fixtures import catalog, probe, samples


class TestTelemetry(TestCase):
    def test_population_variance_and_deviation_are_exact(self):
        series = Series()
        for value in (-1,1,2):
            series.add(value)
        rendered = series.render()
        self.assertEqual((rendered["mean"], rendered["variance"], rendered["mae"]),("2/3","14/9","4/3"))
        self.assertEqual((rendered["p50"],rendered["p95"]),(1,2))

    def test_empty_stats_dont_fabricate_no_error_or_confidence(self):
        result = dashboard([])
        self.assertEqual(result["control_status"],"insufficient")
        empty = result["totals"]["error_l1"]
        for key in ("max_abs","mean","variance","mae","p50","p95"):
            self.assertIsNone(empty[key])
        self.assertEqual(histogram_reconciles(result),0)

    def test_a_strong_dashboard_equal_despite_distinct_raw_records(self):
        book = catalog()
        first = ingest(samples(book))
        second = ingest(samples(book, alternate=True))
        self.assertNotEqual(first,second)
        result = compare_reports(dashboard(first),dashboard(second))
        self.assertEqual(result,{"same_totals":True,"same_counts":True,"changed_views":[],
                                 "before_status":"within-control-band","after_status":"within-control-band"})

    def test_projection_retains_signed_score_changes(self):
        book = catalog()
        series = ingest([probe(book,direction=-1),probe(book,side=1,direction=1)])
        value = query_projection(series,[3,0,0,0])
        self.assertEqual(value["directions"],{"above":1,"below":1})
        self.assertEqual(value["error"]["histogram"],{"-3":1,"3":1})
        self.assertEqual(value["anchors"]["a"]["max_abs"],3)

    def test_pagination_reports_when_matching_evidence_is_omitted(self):
        rows = ingest(samples(catalog()))
        page = triage_page(rows,anchor="a",after=1,limit=3)
        self.assertEqual((page["seen"],page["returned"],page["complete"]),(8,3,False))
        self.assertTrue(all(row["run"]>1 and row["anchor"]=="a" for row in page["rows"]))
        with self.assertRaises(ShapeError):
            triage_page(rows,limit=0)

    def test_committed_histograms_reconcile_and_tolerance_does_not_round_a_sign(self):
        book = catalog()
        rows = ingest(samples(book))
        report = dashboard(rows)
        self.assertEqual(histogram_reconciles(report),24)
        self.assertEqual(inspect_tolerance(rows,0)["axes"][0]["above_tolerance"],12)
        self.assertEqual(inspect_tolerance(rows,1)["axes"][0]["below_tolerance"],0)
        report["views"].pop("anchor/a")
        with self.assertRaisesRegex(ShapeError,"does not reconcile"):
            histogram_reconciles(report)
