from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from rowlens.search import Search, retrieve
from rowlens.segments import verify
from rowlens.vectors import ShapeError, content_id
from rowlens.workspace import Desk
from tests.fixtures import ready, release, request


class TestDeployment(TestCase):
    def test_independent_reader_loads_exact_flat_and_native_content(self):
        with TemporaryDirectory() as tmp:
            location = Path(tmp)
            desk = Desk(location / "publisher")
            book, old = ready(desk)
            flat = release(book, name="portable", sequence=2, groups=[["a", "z"]])
            native = release(book, name="packed", sequence=3, layout="native", groups=[["a"], ["z"]])
            for item in (flat, native):
                desk.schedule(item)
                announced = desk.publish(item["name"])
                exported = location / f'{item["name"]}.seg'
                desk.export(announced["segment"], exported)
                with exported.open("rb") as standalone:
                    raw = standalone.read()
                self.assertEqual(announced["segment"], content_id(raw))
                report = retrieve("native", verify(raw), Search.decode(request()))
                self.assertEqual(report["hits"], [{"key":"z","score":300}, {"key":"a","score":100}])
                self.assertNotEqual(report["segment"], old["segment"])

    def test_publishing_flat_after_native_moves_both_compatible_readers(self):
        with TemporaryDirectory() as tmp:
            desk = Desk(tmp)
            book, _ = ready(desk)
            desk.schedule(release(book, name="packed", sequence=2, layout="native", groups=[["z"]]))
            desk.schedule(release(book, name="portable", sequence=3, groups=[["z", "a"]]))
            desk.publish("packed")
            earlier = desk.readers()
            self.assertEqual(earlier["protection"]["unique_segments"], 2)
            receipt = desk.publish("portable")
            self.assertEqual(receipt["active_readers"], ["legacy", "native"])
            self.assertEqual([transition["old_sequence"] for transition in receipt["switch"]["changed"]], [1, 2])
            self.assertEqual([transition["new_sequence"] for transition in receipt["switch"]["changed"]], [3, 3])
            self.assertEqual(Desk(tmp).readers()["protection"]["unique_segments"], 1)

    def test_plan_for_other_source_fails_before_affecting_active_index(self):
        with TemporaryDirectory() as tmp:
            desk = Desk(tmp)
            book, active = ready(desk)
            newer = book.json()
            newer["model"] = "production-newer"
            change = desk.register(newer)["source"]
            self.assertNotEqual(change, book.signature)
            plan = release(book, name="wrong", sequence=2)
            plan["source"] = change
            with self.assertRaisesRegex(ShapeError,"plan and source differ"):
                desk.schedule(plan)
            self.assertEqual(desk.query("native", request())["segment"], active["segment"])
            self.assertFalse((desk.plans / "wrong.json").exists())

    def test_same_sequence_conflict_only_protects_valid_prior_adoption(self):
        with TemporaryDirectory() as tmp:
            desk = Desk(tmp)
            source, initial = ready(desk)
            desk.schedule(release(source, name="native", sequence=1, layout="native", groups=[["z"]]))
            with self.assertRaisesRegex(ShapeError,"nonmonotonic adoption for native"):
                desk.publish("native")
            for reader in ("legacy","native"):
                self.assertEqual(desk.query(reader, request())["segment"], initial["segment"])
            self.assertEqual(len(list(desk.cabinet.glob("*.seg"))), 1)

    def test_corrupted_pointer_does_not_fall_back_to_unrelated_layout(self):
        with TemporaryDirectory() as tmp:
            desk = Desk(tmp)
            ready(desk)
            current = desk.pointers_file.read_bytes()
            desk.pointers_file.write_bytes(current.replace(b'"sequence":1',b'"sequence":2'))
            with self.assertRaisesRegex(ShapeError,"does not refer"):
                Desk(tmp).query("native", request())

    def test_failed_native_plan_keeps_flat_reader_applied_and_searchable(self):
        with TemporaryDirectory() as tmp:
            desk = Desk(tmp)
            source, old = ready(desk)
            copied = desk.readers()
            mixed_group = release(source,name="mixed",layout="native",sequence=2,groups=[["a","z"]])
            with self.assertRaisesRegex(ShapeError,"mixes scale tiers"):
                desk.schedule(mixed_group)
            self.assertEqual(desk.readers(),copied)
            query = request(allow=["a","z"])
            self.assertEqual(desk.query("legacy",query)["hits"],[{"key":"a","score":100}])
            self.assertEqual(desk.query("native",query)["segment"],old["segment"])

    def test_streamed_place_report_and_real_query_use_one_preserved_segment(self):
        with TemporaryDirectory() as tmp:
            desk = Desk(tmp)
            source,_ = ready(desk)
            desk.schedule(release(source,name="two",layout="native",sequence=2,groups=[["b","a"],["z"]]))
            release_record = desk.publish("two")
            box = desk.audit(release_record["segment"])
            self.assertEqual(box["audit"]["row_order"],["b","a","z"])
            self.assertEqual(box["placements"]["a"],{"block":0,"slot":1,"tier":0})
            self.assertEqual(box["placements"]["z"],{"block":1,"slot":0,"tier":1})
            comparison = desk.batch_query("native", [request(allow=["a"]),request(allow=["z"])])
            by_query = comparison["responses"]
            self.assertEqual([reply["hits"][0]["score"] for reply in by_query],[100,300])
            self.assertTrue(all(reply["segment"]==release_record["segment"] for reply in by_query))

    def test_evidence_digest_is_independent_of_deployed_reader_state(self):
        with TemporaryDirectory() as tmp:
            desk = Desk(tmp)
            source,_ = ready(desk)
            old = desk.dashboard("normal")
            selection = release(source,name="fresh",sequence=2,groups=[["z"]])
            desk.schedule(selection)
            desk.publish("fresh")
            restored = Desk(tmp)
            self.assertEqual(restored.dashboard("normal"),old)
            self.assertEqual(restored.query("legacy",request())["hits"][0]["key"],"z")
