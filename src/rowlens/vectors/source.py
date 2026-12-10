"""Fixed width source vectors and reproducible registry identities."""
from dataclasses import dataclass
from hashlib import sha256
import json
import re

DIMENSIONS = 4
LIMIT = 4096
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,47}\Z")


class ShapeError(ValueError):
    """An input fell outside the local replay contract."""


def key(raw, label):
    if not isinstance(raw, str) or not IDENTIFIER.fullmatch(raw):
        raise ShapeError(f"invalid {label}")
    return raw


def number(raw, label, low=0, high=1_000_000):
    if type(raw) is not int or not low <= raw <= high:
        raise ShapeError(f"{label} must be an integer in [{low}, {high}]")
    return raw


def shape(raw, fields):
    if not isinstance(raw, dict):
        raise ShapeError("expected a JSON object")
    delta = set(raw) ^ set(fields)
    if delta:
        raise ShapeError("unexpected or missing fields: " + ",".join(sorted(delta)))


def coordinates(raw, bound=LIMIT):
    if not isinstance(raw, (list, tuple)) or len(raw) != DIMENSIONS:
        raise ShapeError(f"expected {DIMENSIONS} vector coordinates")
    return tuple(number(x, "coordinate", -bound, bound) for x in raw)


def json_bytes(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True, sort_keys=True, allow_nan=False).encode("ascii")


def content_id(payload):
    if not isinstance(payload, bytes):
        payload = json_bytes(payload)
    return sha256(payload).hexdigest()


def digest(value):
    if not isinstance(value, str) or len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
        raise ShapeError("invalid SHA-256 content address")
    return value


@dataclass(frozen=True)
class SourceRow:
    name: str
    values: tuple[int, ...]

    @classmethod
    def decode(cls, raw):
        shape(raw, ("key", "features"))
        values = coordinates(raw["features"])
        if not any(values):
            raise ShapeError("a source embedding cannot be all zero")
        return cls(key(raw["key"], "vector name"), values)

    def json(self):
        return {"key": self.name, "features": list(self.values)}


class SourceSet:
    def __init__(self, model, rows):
        self.model = key(model, "model")
        self._rows = {}
        for row in rows:
            if row.name in self._rows:
                raise ShapeError(f"duplicate vector {row.name}")
            self._rows[row.name] = row
        if not 1 <= len(self._rows) <= 512:
            raise ShapeError("registry size outside supported range")

    @classmethod
    def decode(cls, raw):
        shape(raw, ("model", "rows"))
        if not isinstance(raw["rows"], list) or not 1 <= len(raw["rows"]) <= 512:
            raise ShapeError("registry requires a bounded vector list")
        return cls(raw["model"], (SourceRow.decode(row) for row in raw["rows"]))

    def json(self):
        return {"model": self.model, "rows": [row.json() for row in self.rows()]}

    def rows(self):
        return tuple(self._rows[name] for name in sorted(self._rows))

    def lookup(self, name):
        key(name, "vector name")
        try:
            return self._rows[name]
        except KeyError as error:
            raise ShapeError(f"unknown vector {name}") from error

    @property
    def signature(self):
        return content_id(self.json())
