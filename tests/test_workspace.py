from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import TestCase

from rowlens.vectors import ShapeError
from rowlens.workspace import Desk
from tests.fixtures import catalog, prereg, probe, ready, release, request, samples


class TestWorkspace(TestCase):
    def test_journal_reopens_across_separate_instances_and_shard_replay(self):
        with TemporaryDirectory() as tmp:
            book=catalog(); raw=samples(book)
            writer=Desk(tmp)
            writer.register(book.json()); writer.register_bench(prereg(book))
            writer.receive("normal",raw[1::2])
            reader=Desk(tmp)
            reader.receive("normal",raw[::2]); seal=reader.freeze("normal")
            archival=Desk(tmp)
            self.assertEqual(archival.receive("normal",raw[::-1])["added"],0)
            self.assertEqual(archival.freeze("normal"),seal)
            self.assertEqual(archival.trace("normal",anchor="a")["proof"],seal["digest"])
            self.assertEqual(archival.coverage("normal")["rig_intervals"]["g0"]["runs"],6)
            with self.assertRaisesRegex(ShapeError,"sealed bench"):
                archival.receive("normal",[probe(book,run=88)])

    def test_bad_shard_does_not_publish_partial_evidence(self):
        with TemporaryDirectory() as tmp:
            desk=Desk(tmp); source=catalog()
            desk.register(source.json()); desk.register_bench(prereg(source))
            desk.receive("normal",[probe(source)])
            with self.assertRaisesRegex(ShapeError,"conflicting retry"):
                desk.receive("normal",[probe(source,run=1),probe(source,direction=-1)])
            self.assertEqual(desk.receive("normal",[probe(source,run=1)])["added"],1)
            self.assertEqual(desk.freeze("normal")["rows"],2)

    def test_adoption_reopens_and_never_updates_incompatible_legacy(self):
        with TemporaryDirectory() as tmp:
            desk=Desk(tmp); book, initial=ready(desk)
            desk.schedule(release(book,name="native",layout="native",sequence=2,groups=[["a"],["z"]]))
            later=desk.publish("native")
            read=Desk(tmp)
            self.assertEqual(read.query("legacy",request())["segment"],initial["segment"])
            self.assertEqual(read.query("native",request())["hits"][0],{"key":"z","score":300})
            self.assertEqual(read.audit(later["segment"])["placements"]["z"]["tier"],1)
            self.assertEqual(read.block(later["segment"],0)["rows"][0]["key"],"a")

    def test_two_competing_recipes_cannot_activate_same_sequence_differently(self):
        with TemporaryDirectory() as tmp:
            desk=Desk(tmp); book,_=ready(desk)
            for name,rows in (("first",["a"]),("second",["b"])):
                desk.schedule(release(book,name=name,sequence=2,groups=[rows]))
            barrier=Barrier(2)

            def attempt(name):
                local=Desk(tmp)
                barrier.wait(timeout=1)
                try:
                    return local.publish(name)["segment"]
                except ShapeError as reason:
                    return str(reason)

            with ThreadPoolExecutor(max_workers=2) as pool:
                result=list(pool.map(attempt,("first","second")))
            self.assertEqual(sum("nonmonotonic" in step for step in result),1)
            current=Desk(tmp).readers()["active"]
            self.assertEqual(current["native"]["segment"],current["legacy"]["segment"])
            self.assertIn(current["native"]["segment"],result)

    def test_bad_content_address_does_not_load_relabelled_segment(self):
        with TemporaryDirectory() as tmp:
            desk=Desk(tmp); _, initial=ready(desk)
            path=desk.cabinet/(initial["segment"]+".seg")
            path.write_bytes(path.read_bytes()+b"changed")
            with self.assertRaisesRegex(ShapeError,"differs from content address"):
                Desk(tmp).reader("legacy")

    def test_immutable_plan_is_idempotent_without_accepting_other_rows(self):
        with TemporaryDirectory() as tmp:
            desk=Desk(tmp); source, published=ready(desk)
            desk.schedule(release(source))
            self.assertEqual(desk.publish("old")["segment"],published["segment"])
            with self.assertRaisesRegex(ShapeError,"conflicting bytes"):
                desk.schedule(release(source,groups=[["z"]]))
            self.assertEqual(desk.order("old").order,("a","b"))
