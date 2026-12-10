from unittest import TestCase

from rowlens.search import Search, batch_retrieve, bind, compare_indexes, decode_pointers, explain, promote, request_set, retrieve
from rowlens.search.consumers import Pointer, describe_switch, protected_blobs, wire_pointers
from rowlens.segments import Plan, build
from rowlens.vectors import ShapeError
from tests.fixtures import catalog, release, request


class TestSearch(TestCase):
    def setUp(self):
        self.book=catalog()
        self.flat=build(Plan.decode(release(self.book)),self.book)
        self.native=build(Plan.decode(release(self.book,name="packed",layout="native",sequence=2,
                                              groups=[["b","a"],["z"]])),self.book)

    def test_reader_capability_allows_native_hits_but_old_keeps_previous_segment(self):
        old=promote({},self.flat)
        live=promote(old,self.native)
        self.assertEqual(old["legacy"],live["legacy"])
        self.assertEqual(live["native"].segment,self.native.id)
        self.assertEqual(describe_switch(old,live)["retained"],["legacy"])
        self.assertEqual(protected_blobs(live)["unique_segments"],2)
        with self.assertRaisesRegex(ShapeError,"only adopt flat"):
            retrieve("legacy",self.native,Search.decode(request()))

    def test_search_ties_have_stable_name_order_and_capped_results(self):
        query=Search.decode(request(limit=2,vector=[1,1,1,1]))
        actual=retrieve("native",self.native,query)
        self.assertEqual(actual["hits"],[{"key":"a","score":100},{"key":"b","score":100}])
        self.assertEqual(actual["matched"],3)

    def test_allowlist_controls_query_and_exact_contribution(self):
        query=Search.decode(request(allow=["z","nonresident"]))
        actual=retrieve("native",self.native,query)
        self.assertEqual(actual["hits"],[{"key":"z","score":300}])
        self.assertEqual(explain("native",self.native,query,"z")["components"],[0,0,300,0])
        with self.assertRaisesRegex(ShapeError,"excluded"):
            explain("native",self.native,query,"a")

    def test_index_difference_is_measured_using_actual_reader_scores(self):
        comparison=compare_indexes(self.flat,self.native,Search.decode(request()))
        self.assertEqual(comparison["entered"],["z"])
        self.assertEqual(comparison["left"],[])
        self.assertEqual(comparison["both"][0],{"key":"a","rank_change":1,"score_change":0})

    def test_repeated_release_passes_but_one_reader_rejects_lower_sequence(self):
        old=promote({},self.flat)
        self.assertEqual(old,promote(old,self.flat))
        deployed=promote(old,self.native)
        with self.assertRaisesRegex(ShapeError,"nonmonotonic adoption for native"):
            promote(deployed,self.flat)
        restored=decode_pointers(wire_pointers(deployed))
        with self.assertRaisesRegex(ShapeError,"does not refer"):
            bind(restored["legacy"],self.native)

    def test_batch_requests_remain_individual_and_reject_wrong_models(self):
        q=request_set([request(limit=1),request(allow=["b"]),request(allow=["outside"])])
        value=batch_retrieve("native",self.native,q)
        self.assertEqual([entry["matched"] for entry in value["responses"]],[3,1,0])
        invalid=request_set([request(),request(model="other")])
        with self.assertRaisesRegex(ShapeError,"different index model"):
            batch_retrieve("native",self.native,invalid)
