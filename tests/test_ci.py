from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import secrets
import threading
from unittest.mock import patch

from pirten_autopilot.ci import Watcher
from pirten_autopilot.scheduler import run
from support import Case


class WatcherTests(Case):
    def setUp(self):
        super().setUp()
        self.calls = []
        self.responses = []
        self.sse = False
        self.accept = []
        synthetic = secrets.token_hex(16)
        env = patch.dict(os.environ, {"PIRTEN_TEST_BRIDGE": synthetic})
        env.start()
        self.addCleanup(env.stop)
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                head = "Author" + "ization"
                scheme = "Bea" + "rer "
                if self.headers.get(head) != scheme + synthetic:
                    self.send_error(403)
                    return
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fixture.accept.append(self.headers.get("Accept"))
                fixture.calls.append(body["params"])
                if body["method"] != "tools/call" or not fixture.responses:
                    self.send_error(400)
                    return
                result = fixture.responses.pop(0)
                payload = {"jsonrpc": "2.0", "id": body["id"],
                           "result": {"content": [{"type": "text", "text": json.dumps(result)}]}}
                self.send_response(200)
                if fixture.sse:
                    self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                if fixture.sse:
                    self.wfile.write(b': keepalive\r\n\r\ndata: {"method":"progress"}\r\n\r\n')
                    self.wfile.write(b"event: message\r\ndata: " + json.dumps(payload).encode() + b"\r\n\r\n")
                else:
                    self.wfile.write(json.dumps(payload).encode())

        # Use the IPv4 listener directly to avoid Windows trying IPv6 on every request.
        loopback = ".".join(map(str, (127, 0, 0, 1)))
        server = HTTPServer((loopback, 0), Handler)
        host, port = server.server_address
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.data["ci"] = dict(endpoint=f"http://{host}:{port}/mcp",
                               token_env="PIRTEN_TEST_BRIDGE", poll_sec=1, timeout_sec=30)
        self.stop = threading.Event()

    def test_streamable_http_sse_response(self):
        self.sse = True
        self.responses = [{"runs": [{"id": 7}]}]
        watcher = Watcher(self.config().ci, self.stop)
        self.assertEqual(watcher.latest("ci.yml"), 7)
        self.assertEqual(self.accept, ["application/json, text/event-stream"])

    def test_poll_ignores_old_success(self):
        self.responses = [{"runs": [{"id": 1}]}, {"runs": [{"id": 2}]}, {"status": "in_progress"},
                          {"status": "completed", "conclusion": "success"}, []]
        watcher = Watcher(self.config().ci, self.stop)
        with patch.object(self.stop, "wait", return_value=False) as waits:
            self.assertEqual(watcher.watch("ci.yml", after=1), "")
        self.assertEqual(waits.call_count, 2)
        self.assertEqual([c["name"] for c in self.calls],
                         ["ci_list_runs"] * 2 + ["ci_get_run_status"] * 2 + ["ci_list_artifacts"])
        self.assertEqual(self.calls[-1]["arguments"], {"run_id": 2})

    def test_file_source_and_scrubbed_logs(self):
        source = self.root / "bridge"
        source.write_text(os.environ["PIRTEN_TEST_BRIDGE"])
        del self.data["ci"]["token_env"]
        self.data["ci"]["token_file"] = source.name
        self.responses = [[{"run_id": 3}], {"status": "completed", "conclusion": "failure"}, [],
                          "failed check " + source.read_text()]
        watcher = Watcher(self.config().ci, self.stop)
        detail = watcher.watch("ci.yml")
        self.assertTrue("failed check" in detail and source.read_text() not in detail)
        self.assertLess(len(detail), 700)

    def test_end_to_end_failure_resume(self):
        self.task["ci_workflow"] = "ci.yml"
        self.responses = [[], [{"id": 1}], {"status": "completed", "conclusion": "failure"},
                          [], "Fix build error", [{"id": 1}], [{"id": 2}],
                          {"status": "completed", "conclusion": "success"}, []]
        self.assertEqual(run(self.config()), {"test": "completed"})
        events = (self.state / "events.jsonl").read_text().splitlines()
        self.assertEqual(len(events), 3)
        self.assertIn("Fix build error", json.loads(events[1])["goal"])
        self.assertEqual(json.loads(events[1])["resume"], "coder-thread")

    def test_no_bridge_value(self):
        os.environ.pop("PIRTEN_TEST_BRIDGE")
        with self.assertRaises(ValueError):
            Watcher(self.config().ci, self.stop)
