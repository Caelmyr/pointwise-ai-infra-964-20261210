"""Read-only HTTP boundary for deployed search clients."""
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from .search import kind
from .vectors import ShapeError, json_bytes, key
from .workspace import Desk, document


class ReaderServer(ThreadingHTTPServer):
    def __init__(self, address, workspace):
        self.desk = Desk(workspace)
        super().__init__(address, ReaderHandler)


class ReaderHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def reply(self, status, body):
        data = json_bytes(body)
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def route(self):
        uri = urlsplit(self.path)
        if uri.scheme or uri.netloc or uri.query or uri.fragment or not uri.path.startswith("/"):
            raise ShapeError("malformed local index route")
        return tuple(key(part, "route component") for part in uri.path[1:].split("/"))

    def body(self):
        length = self.headers.get("content-length", "")
        if not length.isascii() or not length.isdecimal() or len(length) > 5:
            raise ShapeError("invalid search content length")
        size = int(length)
        if not 1 <= size <= 16384:
            raise ShapeError("search request outside body size limits")
        self.connection.settimeout(1.0)
        raw = self.rfile.read(size)
        if len(raw) != size:
            raise ShapeError("incomplete search request body")
        return document(raw)

    def dispatch(self, verb):
        try:
            desk = self.server.desk
            match verb, self.route():
                case "GET", ("health",):
                    output = {"service": "rowlens", "status": "ready"}
                case "GET", ("index", reader):
                    output = desk.reader(kind(reader)).report()
                case "POST", ("query", reader):
                    output = desk.query(kind(reader), self.body())
                case "POST", ("score", reader, name):
                    output = desk.score(kind(reader), self.body(), name)
                case _:
                    self.reply(HTTPStatus.NOT_FOUND, {"error": "unrecognized index route"})
                    return
            self.reply(HTTPStatus.OK, output)
        except (ValueError, FileNotFoundError, TimeoutError) as error:
            self.reply(HTTPStatus.BAD_REQUEST, {"error": str(error)})

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")
