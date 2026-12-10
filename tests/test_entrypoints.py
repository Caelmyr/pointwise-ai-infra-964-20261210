from http.client import HTTPConnection
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase

from rowlens.__main__ import main
from rowlens.httpread import ReaderServer
from rowlens.workspace import Desk
from tests.fixtures import catalog, prereg, ready, release, request


def send(addr, method, path, body=None):
    conn=HTTPConnection(*addr,timeout=1)
    try:
        conn.request(method,path,body=None if body is None else json.dumps(body))
        response=conn.getresponse()
        return response.status,json.loads(response.read())
    finally:
        conn.close()


class TestEntrypoints(TestCase):
    def test_cli_file_only_subprocess_queries_actual_native_segment(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp); state=root/"desk"
            desk=Desk(state); source,_=ready(desk)
            desk.schedule(release(source,name="native",layout="native",sequence=2,groups=[["a"],["z"]]))
            item=desk.publish("native")
            copy=root/"published.seg"; query=root/"query.json"; query.write_text(json.dumps(request()))
            self.assertEqual(main(["--state",str(state),"export",item["segment"],str(copy)],StringIO()),0)
            result=subprocess.run([sys.executable,"-B","-m","rowlens","query-file","native",str(query),str(copy)],
                                  check=True,capture_output=True,text=True,timeout=2)
            self.assertEqual(json.loads(result.stdout)["hits"][0],{"key":"z","score":300})

    def test_http_reads_independent_adopted_pointer_and_serves_actual_hits(self):
        with TemporaryDirectory() as tmp:
            desk=Desk(tmp); book, old=ready(desk)
            desk.schedule(release(book,name="later",sequence=2,layout="native",groups=[["a"],["z"]]))
            with ReaderServer(("127.0.0.1",0),tmp) as server:
                runner=Thread(target=server.serve_forever,kwargs={"poll_interval":0.01})
                runner.start()
                try:
                    self.assertEqual(send(server.server_address,"GET","/index/legacy")[1]["segment"],old["segment"])
                    desk.publish("later")
                    code,new=send(server.server_address,"POST","/query/native",request())
                    self.assertEqual((code,new["hits"][0]["key"]),(200,"z"))
                    code,legacy=send(server.server_address,"POST","/query/legacy",request())
                    self.assertEqual((code,legacy["hits"][0]["key"]),(200,"a"))
                    self.assertEqual(send(server.server_address,"GET","/route/absent")[0],404)
                finally:
                    server.shutdown(); runner.join(timeout=1)

    def test_input_error_mentions_ndjson_line_and_no_partial_shard(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp); desk=Desk(root); source=catalog()
            desk.register(source.json()); desk.register_bench(prereg(source))
            shard=root/"remote.ndjson"; shard.write_bytes(b'\n{"rig": 1, "rig": 2}\n')
            errors=StringIO()
            self.assertEqual(main(["--state",str(root),"ingest","normal",str(shard)],StringIO(),errors),2)
            self.assertIn("probe line 2",errors.getvalue())
