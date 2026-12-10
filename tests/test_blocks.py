import struct
from unittest import TestCase

from rowlens.blocks import describe, pack, packing_budget, placement_map, query_handoff, unpack
from rowlens.blocks.binary import emit_block, read_block
from rowlens.vectors import ShapeError, select
from tests.fixtures import catalog


class TestBlocks(TestCase):
    def setUp(self):
        self.catalog = catalog()

    def test_native_blocks_keep_tier_members_offsets_and_raw_signed_values(self):
        first=select(self.catalog,["a","b"])
        second=select(self.catalog,["z","d"])
        artifact=pack([first,second])
        rows, directory=unpack(artifact)
        self.assertEqual(rows,first+second)
        self.assertLess(rows[-1].coefficients[0],0)
        self.assertEqual([entry.tier for entry in directory],[0,1])
        self.assertEqual(query_handoff(artifact,1)["rows"],[row.json() for row in second])
        self.assertEqual(placement_map(artifact)["d"],{"block":1,"slot":1,"tier":1})

    def test_mix_of_raw_tiers_is_refused_even_when_normalized_shapes_equal(self):
        same=catalog(z=[60,20,20,0]); rows=select(same,["a","z"])
        self.assertEqual(rows[0].coefficients,rows[1].coefficients)
        with self.assertRaisesRegex(ShapeError,"mixes"):
            emit_block(rows)

    def test_duplicate_native_members_rejected_within_and_across_blocks(self):
        match=select(self.catalog,["a"])
        with self.assertRaisesRegex(ShapeError,"repeats"):
            emit_block(match+match)
        with self.assertRaisesRegex(ShapeError,"multiple blocks"):
            pack([match,match])

    def test_truncation_and_appended_bytes_are_independent_errors(self):
        raw=emit_block(select(self.catalog,["a","b"]))
        for drop in range(len(raw)):
            with self.subTest(drop=drop),self.assertRaisesRegex(ShapeError,"truncated"):
                read_block(raw[:drop])
        with self.assertRaisesRegex(ShapeError,"trailing"):
            read_block(raw+b"x")

    def test_declared_block_row_count_must_agree_with_measured_payload(self):
        raw=bytearray(pack([select(self.catalog,["a","b"])]))
        struct.pack_into(">H",raw,10,1)
        with self.assertRaisesRegex(ShapeError,"member count differs"):
            unpack(raw)

    def test_native_transfer_budget_accounts_for_exact_bytes(self):
        raw=pack([select(self.catalog,["a"]),select(self.catalog,["z"])])
        profile=packing_budget(raw)
        self.assertEqual(profile["component_bytes"],8)
        self.assertEqual(profile["block_bytes"]+profile["container_bytes"],len(raw))
        self.assertEqual(describe(raw)["bytes"],len(raw))
        with self.assertRaises(ShapeError):
            query_handoff(raw,2)
