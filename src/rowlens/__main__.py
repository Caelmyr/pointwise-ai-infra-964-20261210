"""Bench control, native/flat publishing and independent index inspection."""
import argparse
import sys

from .httpread import ReaderServer
from .search import Search, retrieve
from .segments import MAX_SEGMENT, verify
from .vectors import ShapeError, json_bytes, number
from .workspace import Desk, ingest_lines, read_bytes, read_object


def options():
    program = argparse.ArgumentParser(prog="rowlens")
    program.add_argument("--state", default="rowlens-state")
    sub = program.add_subparsers(dest="action", required=True)
    for verb in ("source", "bench", "plan"):
        sub.add_parser(verb).add_argument("file")
    for verb in ("ingest", "freeze", "report", "trace"):
        command = sub.add_parser(verb)
        command.add_argument("bench")
        if verb == "ingest":
            command.add_argument("shard")
        if verb == "trace":
            command.add_argument("--anchor")
            command.add_argument("--rig")
            command.add_argument("--after", type=int)
            command.add_argument("--limit", default=80, type=int)
    compare = sub.add_parser("compare")
    compare.add_argument("first")
    compare.add_argument("second")
    diagnose = sub.add_parser("diagnose")
    diagnose.add_argument("bench")
    diagnose.add_argument("--threshold", type=int, default=2)
    diagnose.add_argument("--min-groups", type=int, default=3)
    handoff = sub.add_parser("handoff")
    handoff.add_argument("manifest")
    handoff.add_argument("--name", required=True)
    handoff.add_argument("--sequence", type=int, required=True)
    handoff.add_argument("--layout", choices=("native", "flat"), default="native")
    sub.add_parser("publish").add_argument("plan")
    exporting = sub.add_parser("export")
    exporting.add_argument("segment")
    exporting.add_argument("file")
    sub.add_parser("active")
    compare_sources = sub.add_parser("source-diff")
    compare_sources.add_argument("first")
    compare_sources.add_argument("second")
    tolerance = sub.add_parser("tolerance")
    tolerance.add_argument("bench")
    tolerance.add_argument("bound", type=int)
    sub.add_parser("audit").add_argument("segment")
    blocks = sub.add_parser("block")
    blocks.add_argument("segment")
    blocks.add_argument("position", type=int)
    source_stats = sub.add_parser("source-info")
    source_stats.add_argument("source")
    source_stats.add_argument("--key")
    coverage = sub.add_parser("coverage")
    coverage.add_argument("bench")
    coverage.add_argument("--anchor", action="append", default=[])
    projection = sub.add_parser("projection")
    projection.add_argument("bench")
    projection.add_argument("request")
    index_diff = sub.add_parser("index-diff")
    index_diff.add_argument("first")
    index_diff.add_argument("second")
    index_diff.add_argument("request")
    for verb in ("query", "query-file", "score", "batch-query"):
        query = sub.add_parser(verb)
        query.add_argument("reader", choices=("legacy", "native"))
        query.add_argument("request")
        if verb == "query-file":
            query.add_argument("segment")
        if verb == "score":
            query.add_argument("key")
    serve = sub.add_parser("serve")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", default=20520, type=int)
    return program


def operate(desk, args):
    match args.action:
        case "source": return desk.register(read_object(args.file))
        case "bench": return desk.register_bench(read_object(args.file))
        case "ingest": return desk.receive(args.bench, ingest_lines(args.shard))
        case "freeze": return desk.freeze(args.bench)
        case "report": return desk.dashboard(args.bench)
        case "compare": return desk.compare(args.first, args.second)
        case "diagnose": return desk.diagnose(args.bench, args.threshold, args.min_groups)
        case "handoff": return desk.handoff(read_object(args.manifest), args.name, args.sequence, args.layout)
        case "trace": return desk.trace(args.bench, anchor=args.anchor, rig=args.rig, after=args.after, limit=args.limit)
        case "plan": return desk.schedule(read_object(args.file))
        case "publish": return desk.publish(args.plan)
        case "export": return desk.export(args.segment, args.file)
        case "active": return desk.readers()
        case "source-diff": return desk.compare_sources(args.first, args.second)
        case "tolerance": return desk.tolerance(args.bench, args.bound)
        case "audit": return desk.audit(args.segment)
        case "block": return desk.block(args.segment, args.position)
        case "source-info": return desk.inspect_source(args.source, args.key)
        case "coverage": return desk.coverage(args.bench, args.anchor)
        case "projection": return desk.project_report(args.bench, read_object(args.request))
        case "index-diff": return desk.compare_indexes(args.first, args.second, read_object(args.request))
        case "batch-query": return desk.batch_query(args.reader, read_object(args.request))
        case "query": return desk.query(args.reader, read_object(args.request))
        case "score": return desk.score(args.reader, read_object(args.request), args.key)
    raise ShapeError("unknown desk command")


def main(argv=None, stdout=None, stderr=None):
    output = sys.stdout if stdout is None else stdout
    errors = sys.stderr if stderr is None else stderr
    args = options().parse_args(argv)
    try:
        if args.action == "serve":
            port = number(args.port, "HTTP port", 1, 65_535)
            with ReaderServer((args.host, port), args.state) as server:
                server.serve_forever()
            return 0
        if args.action == "query-file":
            artifact = verify(read_bytes(args.segment, MAX_SEGMENT))
            value = retrieve(args.reader, artifact, Search.decode(read_object(args.request)))
        else:
            value = operate(Desk(args.state), args)
        print(json_bytes(value).decode("ascii"), file=output)
        return 0
    except (ShapeError, OSError) as error:
        print(f"rowlens: {error}", file=errors)
        return 2
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
