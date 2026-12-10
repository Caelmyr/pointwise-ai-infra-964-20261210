from unittest import TestCase

from rowlens.segments import Plan, Segment, audit, build, footprint, outline, placements, preview_from_bytes, read_native_block, verify
from rowlens.vectors import IndexedRow, ShapeError, json_bytes
from tests.fixtures import catalog, release


class TestSegments(TestCase):
    def setUp(self):
        self.book=catalog()

    def test_plan_outline_exposes_native_candidate_set_and_order(self):
        plan=Plan.decode(release(self.book,layout="native", groups=[["z"],["b","a"]]))
        glance=outline(plan,self.book)
        self.assertEqual(glance["rows"],["z","b","a"])
        self.assertEqual(glance["fits_readers"],["native"])
        self.assertEqual(glance["blocks"][1]["tiers"],[0])
        self.assertEqual(glance["fingerprint"],Plan.decode(plan.json()).signature)

    def test_invalid_plan_does_not_claim_duplicate_or_heterogeneous_block(self):
        with self.assertRaisesRegex(ShapeError,"one placement"):
            Plan.decode(release(self.book,layout="native",groups=[["a"],["a"]]))
        mixed = Plan.decode(release(self.book,layout="native",groups=[["a","z"]]))
        with self.assertRaisesRegex(ShapeError,"mixes"):
            mixed.prepare(self.book)

    def test_native_and_flat_store_equal_embeddings_and_different_footprints(self):
        native=build(Plan.decode(release(self.book,layout="native",groups=[["a","b"],["z"]])),self.book)
        flat=build(Plan.decode(release(self.book,groups=[["a","b","z"]])),self.book)
        self.assertEqual(verify(native.bytes()).rows,verify(flat.bytes()).rows)
        self.assertLess(footprint(native)["payload_bytes"],footprint(flat)["payload_bytes"])
        self.assertEqual(placements(native)["z"]["block"],1)
        self.assertIsNone(placements(flat)["z"]["block"])
        self.assertEqual(read_native_block(native,1)["rows"][0]["key"],"z")

    def test_checksum_and_complete_header_are_checked_before_embedding_load(self):
        item=build(Plan.decode(release(self.book)),self.book)
        with self.assertRaisesRegex(ShapeError,"checksum differs"):
            verify(item.bytes()[:-1]+b"y")
        with self.assertRaisesRegex(ShapeError,"header"):
            verify(item.bytes()[:7])

    def test_semantic_audit_rejects_rehashed_wrong_vector(self):
        item=build(Plan.decode(release(self.book)),self.book)
        forged=IndexedRow("a",0,(61,19,20,0))
        moved=Segment(item.plan,json_bytes([forged.json(),item.rows[1].json()]),(forged,item.rows[1]))
        loaded=verify(moved.bytes())
        self.assertEqual(loaded.rows[0],forged)
        with self.assertRaisesRegex(ShapeError,"artifact differs from source vectors: a"):
            audit(loaded,self.book)
        self.assertEqual(preview_from_bytes(item.bytes(),self.book)["audit"]["stable_rows"],2)

    def test_artifact_rejects_checksums_with_a_different_ordered_roi(self):
        item=build(Plan.decode(release(self.book,groups=[["a","b"]])),self.book)
        bad=Segment(item.plan,json_bytes([row.json() for row in item.rows[::-1]]),item.rows[::-1])
        with self.assertRaisesRegex(ShapeError,"rows disagree"):
            verify(bad.bytes())
