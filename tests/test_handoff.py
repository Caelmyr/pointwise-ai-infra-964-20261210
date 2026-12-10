"""Regression tests for actual-arrival queue handoff publishing."""
import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from rowlens.__main__ import main
from rowlens.search import Search, retrieve
from rowlens.segments import build_handoff_plan, decode_handoff, verify
from rowlens.vectors import ShapeError, content_id
from rowlens.workspace import Desk
from tests.fixtures import catalog, ready, request


def manifest(source, planned=("a", "b"), actual=("a", "z")):
    return {"source": source.signature, "planned": list(planned), "actual": list(actual)}


class TestHandoffRelease(TestCase):
    def test_actual_az_regroups_into_tier_blocks_native_adopts_legacy_keeps_flat(self):
        with TemporaryDirectory() as tmp:
            desk = Desk(tmp)
            book, old = ready(desk)  # flat "old" sequence 1, rows [a, b]
            receipt = desk.handoff(manifest(book), name="queue-az", sequence=2)

            self.assertEqual(receipt["layout"], "native")
            self.assertEqual(receipt["rows"], ["a", "z"])
            accounting = receipt["handoff"]
            self.assertEqual(accounting["strategy"],
                             "actual-arrival same-tier native blocks")
            self.assertEqual([block["rows"] for block in accounting["blocks"]],
                             [["a"], ["z"]])
            self.assertEqual([block["tier"] for block in accounting["blocks"]], [0, 1])
            self.assertEqual(accounting["planned"], ["a", "b"])
            self.assertEqual(accounting["actual"], ["a", "z"])
            self.assertEqual(accounting["kept"], ["a"])
            self.assertEqual(accounting["dropped"], ["b"])
            self.assertEqual(accounting["added"], ["z"])
            # The native segment directory really carries two homogeneous blocks.
            directory = receipt["blocks"]
            self.assertEqual([(block["tier"], block["members"]) for block in directory],
                             [(0, 1), (1, 1)])

            active = desk.readers()["active"]
            self.assertEqual(active["legacy"]["segment"], old["segment"])
            self.assertEqual(active["legacy"]["sequence"], 1)
            self.assertEqual(active["native"]["segment"], receipt["segment"])
            self.assertEqual(active["native"]["sequence"], 2)
            changed = {item["reader"]: item for item in receipt["switch"]["changed"]}
            self.assertEqual(set(changed), {"native"})
            self.assertIn("legacy", receipt["switch"]["retained"])

            # A brand-new Desk instance reopens the same durable pointers.
            reopened = Desk(tmp)
            legacy = reopened.query("legacy", request())
            native = reopened.query("native", request())
            self.assertEqual(legacy["segment"], old["segment"])
            self.assertEqual([(hit["key"], hit["score"]) for hit in legacy["hits"]],
                             [("a", 100), ("b", 0)])
            self.assertEqual(native["segment"], receipt["segment"])
            self.assertEqual([(hit["key"], hit["score"]) for hit in native["hits"]],
                             [("z", 300), ("a", 100)])

            # Exported file is self-checking and searchable in another process.
            segment_file = Path(tmp) / "queue-az.seg"
            desk.export(receipt["segment"], segment_file)
            raw = segment_file.read_bytes()
            self.assertEqual(content_id(raw), receipt["segment"])
            artifact = verify(raw)
            standalone = retrieve("native", artifact, Search.decode(request()))
            self.assertEqual([hit["key"] for hit in standalone["hits"]], ["z", "a"])
            with self.assertRaisesRegex(ShapeError, "legacy reader can only adopt flat"):
                retrieve("legacy", artifact, Search.decode(request()))

    def test_healthy_actual_ab_forms_one_tier_zero_native_block(self):
        with TemporaryDirectory() as tmp:
            desk = Desk(tmp)
            book, old = ready(desk)
            receipt = desk.handoff(manifest(book, planned=("a", "b"), actual=("a", "b")),
                                   name="healthy-ab", sequence=2)
            self.assertEqual(receipt["rows"], ["a", "b"])
            self.assertEqual([(b["tier"], b["rows"]) for b in receipt["handoff"]["blocks"]],
                             [(0, ["a", "b"])])
            reply = desk.query("native", request())
            self.assertEqual(reply["segment"], receipt["segment"])
            self.assertEqual([(h["key"], h["score"]) for h in reply["hits"]],
                             [("a", 100), ("b", 0)])
            self.assertEqual(desk.query("legacy", request())["segment"], old["segment"])

    def test_unknown_actual_row_suspends_without_touching_pointers_or_plan(self):
        with TemporaryDirectory() as tmp:
            desk = Desk(tmp)
            book, old = ready(desk)
            before = desk.readers()
            with self.assertRaisesRegex(ShapeError, "unknown vector q"):
                desk.handoff(manifest(book, actual=("a", "q")), name="bad", sequence=2)
            self.assertEqual(desk.readers(), before)
            self.assertFalse((desk.plans / "bad.json").exists())
            self.assertEqual(desk.query("native", request())["segment"], old["segment"])

    def test_source_fingerprint_mismatch_is_rejected_before_plan(self):
        book = catalog()
        handoff = decode_handoff({"source": "a" * 64, "planned": ["a"], "actual": ["a"]})
        with self.assertRaisesRegex(ShapeError, "source fingerprint"):
            build_handoff_plan(book, handoff, "x", 2)

    def test_duplicate_or_empty_actual_rows_are_invalid_manifests(self):
        book = catalog()
        signature = book.signature
        with self.assertRaisesRegex(ShapeError, "repeats a row"):
            decode_handoff({"source": signature, "planned": ["a", "b"], "actual": ["a", "a"]})
        with self.assertRaisesRegex(ShapeError, "nonempty row list"):
            decode_handoff({"source": signature, "planned": ["a"], "actual": []})

    def test_stale_sequence_cannot_replace_adopted_segment(self):
        with TemporaryDirectory() as tmp:
            desk = Desk(tmp)
            book, _ = ready(desk)
            first = desk.handoff(manifest(book), name="queue-one", sequence=2)
            with self.assertRaisesRegex(ShapeError, "nonmonotonic adoption for native"):
                desk.handoff(manifest(book), name="queue-two", sequence=2)
            active = desk.readers()["active"]
            self.assertEqual(active["native"]["segment"], first["segment"])

    def test_cli_handoff_and_query_round_trip(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / "desk"
            desk = Desk(state)
            book, _ = ready(desk)
            ticket = root / "waiting.json"
            ticket.write_text(json.dumps(manifest(book)), encoding="ascii")
            stdout = StringIO()
            code = main(["--state", str(state), "handoff", str(ticket),
                         "--name", "cli-queue", "--sequence", "2"], stdout)
            self.assertEqual(code, 0)
            receipt = json.loads(stdout.getvalue())
            self.assertEqual(receipt["rows"], ["a", "z"])
            query = root / "query.json"
            query.write_text(json.dumps(request()), encoding="ascii")
            answer = StringIO()
            self.assertEqual(main(["--state", str(state), "query", "native", str(query)], answer), 0)
            hits = json.loads(answer.getvalue())["hits"]
            self.assertEqual([hit["key"] for hit in hits], ["z", "a"])
