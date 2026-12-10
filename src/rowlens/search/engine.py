"""Deterministic exact retrieval over an adopted segment."""
from dataclasses import dataclass
import heapq

from ..vectors import ShapeError, coordinates, key, number, shape


def kind(raw):
    if raw not in ("legacy", "native"):
        raise ShapeError("unknown index reader")
    return raw


@dataclass(frozen=True)
class Search:
    model: str
    vector: tuple[int, ...]
    limit: int
    allow: frozenset[str]

    @classmethod
    def decode(cls, raw):
        shape(raw, ("model", "vector", "limit", "allow"))
        limit = number(raw["limit"], "top k", 1, 100)
        vector = coordinates(raw["vector"])
        if not any(vector):
            raise ShapeError("query must contain a nonzero coordinate")
        values = raw["allow"]
        if not isinstance(values, list) or len(values) > 512:
            raise ShapeError("invalid retrieval allow list")
        keys = frozenset(key(value, "allowed row") for value in values)
        if len(keys) != len(values):
            raise ShapeError("repeated allowed row")
        return cls(key(raw["model"], "model"), vector, limit, keys)


def suitability(reader, segment):
    kind(reader)
    if segment.layout == "native" and reader == "legacy":
        raise ShapeError("legacy reader can only adopt flat segments")


def dot(a, b):
    return sum(x*y for x,y in zip(a,b))


def candidates(segment, request):
    if segment.plan.model != request.model:
        raise ShapeError("query model differs from loaded segment")
    for row in segment.rows:
        if request.allow and row.name not in request.allow:
            continue
        yield row.name, dot(row.coefficients, request.vector)


def retrieve(reader, segment, request):
    suitability(reader, segment)
    matched = list(candidates(segment, request))
    ranked = heapq.nsmallest(request.limit, matched, key=lambda match: (-match[1], match[0]))
    return {"reader": reader, "segment": segment.id, "model": request.model, "layout": segment.layout,
            "matched": len(matched), "hits": [{"key": name, "score": score} for name, score in ranked]}


def explain(reader, segment, request, name):
    suitability(reader, segment)
    if request.model != segment.plan.model:
        raise ShapeError("query model differs from loaded segment")
    key(name, "index key")
    if request.allow and name not in request.allow:
        raise ShapeError("requested key excluded by search filter")
    for row in segment.rows:
        if row.name == name:
            products = [a*b for a,b in zip(row.coefficients, request.vector)]
            return {"key": row.name, "components": products, "score": sum(products),
                    "tier": row.tier, "segment": segment.id}
    raise ShapeError(f"key {name} is not indexed")


def compare_indexes(before, after, request):
    a = retrieve("native", before, request)
    b = retrieve("native", after, request)
    first = {hit["key"]: (pos,hit["score"]) for pos,hit in enumerate(a["hits"],1)}
    second = {hit["key"]: (pos,hit["score"]) for pos,hit in enumerate(b["hits"],1)}
    kept = []
    for name in sorted(first.keys() & second.keys()):
        old_rank, old_score = first[name]
        new_rank, new_score = second[name]
        kept.append({"key": name, "rank_change": new_rank-old_rank, "score_change": new_score-old_score})
    return {"from": a["segment"], "to": b["segment"], "entered": sorted(second.keys()-first.keys()),
            "left": sorted(first.keys()-second.keys()), "both": kept}


def request_set(raw):
    if not isinstance(raw, list) or not 1 <= len(raw) <= 64:
        raise ShapeError("query batch must contain 1 to 64 requests")
    return tuple(Search.decode(entry) for entry in raw)


def batch_retrieve(reader, segment, requests):
    suitability(reader, segment)
    if not 1 <= len(requests) <= 64:
        raise ShapeError("query batch must contain 1 to 64 requests")
    if any(req.model != segment.plan.model for req in requests):
        raise ShapeError("batch contains a different index model")
    answers = [retrieve(reader, segment, req) for req in requests]
    return {"reader": reader, "segment": segment.id, "responses": answers}
