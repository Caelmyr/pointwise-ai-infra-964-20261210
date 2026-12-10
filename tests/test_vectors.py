from unittest import TestCase

from rowlens.vectors import ShapeError, SourceSet, compare_source_sets, inspect_source, mass, project, select
from rowlens.vectors.units import normalize, scale_tier
from tests.fixtures import catalog


class TestVectors(TestCase):
    def test_normalization_retains_sign_and_exact_mass(self):
        self.assertEqual(normalize((2,-2,2,2)), (25,-25,25,25))
        result = normalize((1,1,1,0))
        self.assertEqual(result,(34,33,33,0))
        self.assertEqual(mass(result),100)

    def test_positive_coordinate_scaling_preserves_point_but_can_change_native_tier(self):
        self.assertEqual(normalize((6,2,2,0)),normalize((60,20,20,0)))
        self.assertEqual(scale_tier((6,2,2,0)),0)
        self.assertEqual(scale_tier((60,20,20,0)),2)
        self.assertEqual(scale_tier((16,0,0,0)),0)
        self.assertEqual(scale_tier((17,0,0,0)),1)

    def test_canonical_catalog_reorders_input_without_changing_identity(self):
        raw = catalog().json()
        reordered = dict(raw, rows=raw["rows"][::-1])
        first,second = SourceSet.decode(raw),SourceSet.decode(reordered)
        self.assertEqual(first.signature,second.signature)
        self.assertEqual(first.json(),second.json())
        self.assertEqual(first.lookup("a").values,(6,2,2,0))

    def test_bounded_integer_shapes_reject_zero_nonfinite_and_bools(self):
        for bad in ([0]*4, [4097,0,0,0],[True,0,0,0],[1.0,0,0,0],[1,2,3]):
            with self.subTest(bad=bad),self.assertRaises(ShapeError):
                catalog(a=bad)

    def test_canonical_rows_are_sign_safe_and_explicitly_selected(self):
        book = catalog()
        rows = select(book, ["d","a","z"])
        self.assertEqual([row.name for row in rows],["d","a","z"])
        self.assertLess(rows[0].coefficients[0],0)
        with self.assertRaisesRegex(ShapeError,"twice"):
            select(book,["a","a"])
        with self.assertRaisesRegex(ShapeError,"unknown vector"):
            select(book,["gone"])

    def test_source_inspection_reconciles_coordinate_truncation_exactly(self):
        book = catalog(a=[1,1,1,0])
        row = inspect_source(book,"a")["rows"][0]
        self.assertEqual(row["quantization_residual_numerators"],[2,-1,-1,0])
        self.assertEqual(row["residual_denominator"],3)
        changes = compare_source_sets(book,catalog(a=[20,20,20,0], q=[1,0,0,0]))
        self.assertEqual(changes["added"],["q"])
        self.assertEqual(changes["revised"],[{"key":"a","same_index_point":True,"old_tier":0,"new_tier":1}])
