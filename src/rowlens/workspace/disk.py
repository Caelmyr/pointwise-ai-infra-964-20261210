"""Durable content files and atomic reader pointer replacement."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from ..vectors import ShapeError, content_id, json_bytes

MAX_DOCUMENT = 2_000_000


def no_repeat(pairs):
    result = {}
    for field, item in pairs:
        if field in result:
            raise ShapeError(f"repeated input field {field}")
        result[field] = item
    return result


def reject_number(token):
    raise ShapeError(f"unrecognized numeric value: {token}")


def document(raw):
    try:
        return json.loads(raw, object_pairs_hook=no_repeat, parse_constant=reject_number)
    except (json.JSONDecodeError, UnicodeError, RecursionError) as problem:
        raise ShapeError("invalid JSON input") from problem


def read_bytes(path, maximum=MAX_DOCUMENT):
    with Path(path).open("rb") as stream:
        raw = stream.read(maximum + 1)
    if len(raw) > maximum:
        raise ShapeError("file is larger than the input budget")
    return raw


def read_object(path):
    return document(read_bytes(path))


def ingest_lines(path):
    with Path(path).open("rb") as stream:
        for line in range(1,4098):
            raw = stream.readline(16_385)
            if not raw:
                break
            if line > 4096 or len(raw) > 16_384:
                raise ShapeError("probe shard exceeds transport budget")
            if not raw.strip():
                continue
            try:
                yield document(raw)
            except ShapeError as error:
                raise ShapeError(f"probe line {line}: {error}") from error


def replace_file(path, data):
    temp = None
    parent = path.parent
    try:
        with NamedTemporaryFile(dir=parent, prefix=f".{path.name}-", delete=False) as writer:
            temp = Path(writer.name)
            writer.write(data)
            writer.flush()
            os.fsync(writer.fileno())
        os.replace(temp, path)
        parent_fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(parent_fd)
        finally:
            os.close(parent_fd)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def put_object(path, raw):
    replace_file(path, json_bytes(raw))


def content_file(path, raw):
    if path.exists():
        if read_bytes(path) != raw:
            raise ShapeError("content-addressed file has conflicting bytes")
    else:
        replace_file(path, raw)


def verified_file(path, checksum):
    data = read_bytes(path)
    if content_id(data) != checksum:
        raise ShapeError("stored file differs from content address")
    return data


@contextmanager
def exclusive(lockfile):
    with lockfile.open("ab") as anchor:
        fcntl.flock(anchor, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(anchor, fcntl.LOCK_UN)
