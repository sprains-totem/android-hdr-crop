"""Exercise the MCP wire contract without a physical device or a running adb daemon."""
import io
from ipaddress import IPv4Network
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from mcp.easytier_adb_mcp.executor import MockExecutor
from mcp.easytier_adb_mcp.policy import DEFAULT_CIDR
from mcp.easytier_adb_mcp.server import MAX_LINE, RpcServer
from mcp.easytier_adb_mcp.service import Service, Settings


ROOT = Path(__file__).resolve().parents[2]
MOCK_IP = str(IPv4Network(DEFAULT_CIDR)[1])
CLIENT = {"protocolVersion": "2025-06-18", "capabilities": {},
          "clientInfo": {"name": "stdio-test", "version": "1"}}
INITIALIZED = {"jsonrpc": "2.0", "method": "notifications/initialized"}


def request(rid, method, **params):
    return {"jsonrpc": "2.0", "id": rid, "method": method, "params": params}


def call(rid, name, **arguments):
    return request(rid, "tools/call", name=name, arguments=arguments)


HANDSHAKE = (request(1, "initialize", **CLIENT), INITIALIZED)


def encode(*messages):
    return b"".join((m if isinstance(m, bytes) else json.dumps(m).encode()) + b"\n" for m in messages)


class StdioTests(unittest.TestCase):
    def setUp(self):
        self.adb = MockExecutor()
        self.log = io.StringIO()
        self.server = RpcServer(Service(self.adb), log=self.log)

    def exchange(self, *messages):
        output = io.BytesIO()
        self.server.serve(io.BytesIO(encode(*messages)), output)
        return [json.loads(line) for line in output.getvalue().splitlines()]

    def ready(self):
        init, = self.exchange(*HANDSHAKE)
        self.assertIn("result", init)

    def assert_error(self, response, rid, code):
        self.assertEqual(set(response), {"jsonrpc", "id", "error"})
        self.assertEqual(response["jsonrpc"], "2.0")
        self.assertEqual(response["id"], rid)
        self.assertEqual(response["error"]["code"], code)
        self.assertTrue(response["error"]["message"])

    def payload(self, response, rid, *, failed=False):
        self.assertEqual(set(response), {"jsonrpc", "id", "result"})
        self.assertEqual(response["jsonrpc"], "2.0")
        self.assertEqual(response["id"], rid)
        result = response["result"]
        self.assertIs(result["isError"], failed)
        part, = result["content"]
        self.assertEqual(part["type"], "text")
        data = json.loads(part["text"])
        self.assertIs(data["mock"], True)
        return data

    def test_handshake_gates_tools_and_preserves_request_ids(self):
        early, init, pending, ping, duplicate = self.exchange(
            INITIALIZED, request(0, "tools/list"), HANDSHAKE[0], call(2, "health_check"),
            INITIALIZED, request("alive", "ping"), request(3, "initialize", **CLIENT),
        )
        self.assert_error(early, 0, -32002)
        self.assertEqual(init["id"], 1)
        self.assertEqual(init["result"]["protocolVersion"], CLIENT["protocolVersion"])
        self.assertEqual(init["result"]["serverInfo"]["name"], "easytier-adb")
        self.assertEqual(init["result"]["capabilities"], {"tools": {"listChanged": False}})
        self.assert_error(pending, 2, -32002)
        self.assertEqual(ping, {"jsonrpc": "2.0", "id": "alive", "result": {}})
        self.assert_error(duplicate, 3, -32600)
        self.assertFalse(self.adb.calls)

    def test_bad_initialize_can_be_retried_and_version_is_negotiated(self):
        client = dict(CLIENT, protocolVersion="unsupported")
        bad, retry = self.exchange(request(1, "initialize", capabilities={}),
                                   request(2, "initialize", **client))
        self.assert_error(bad, 1, -32602)
        self.assertEqual(retry["result"]["protocolVersion"], "2025-11-25")

    def test_list_advertises_ten_closed_input_schemas(self):
        self.ready()
        response, = self.exchange(request(2, "tools/list"))
        tools = response["result"]["tools"]
        # Independent expectations keep discovery regressions visible even if validation changes too.
        expected = {
            "health_check": (set(), set()),
            "easytier_status": (set(), set()),
            "adb_devices": (set(), set()),
            "adb_disconnect": (set(), set()),
            "adb_connect": ({"ip"}, {"port"}),
            "adb_shell": ({"command"}, {"confirmed"}),
            "adb_screenshot": ({"path"}, set()),
            "adb_install_apk": ({"path"}, {"confirmed"}),
            "adb_push": ({"local_path", "remote_path"}, {"confirmed"}),
            "adb_pull": ({"local_path", "remote_path"}, {"confirmed"}),
        }
        self.assertEqual(len(tools), 10)
        self.assertEqual({tool["name"] for tool in tools}, set(expected))
        for tool in tools:
            with self.subTest(tool=tool["name"]):
                required, optional = expected[tool["name"]]
                schema = tool["inputSchema"]
                self.assertTrue(tool["description"])
                self.assertEqual(schema["type"], "object")
                self.assertIs(schema["additionalProperties"], False)
                self.assertCountEqual(schema["required"], required)
                self.assertEqual(set(schema["properties"]), required | optional)
                for name, field in schema["properties"].items():
                    if name == "port":
                        self.assertEqual(field["type"], "integer")
                        self.assertEqual((field["minimum"], field["maximum"], field["default"]),
                                         (1024, 65535, 5555))
                    elif name == "confirmed":
                        self.assertEqual(field["type"], "boolean")
                        self.assertIs(field["default"], False)
                    else:
                        self.assertEqual(field["type"], "string")
                        self.assertEqual(field["minLength"], 1)
                        self.assertEqual(field["maxLength"], {"ip": 15, "command": 4096}.get(name, 1024))

    def test_connect_inspect_and_disconnect(self):
        self.ready()
        connect, read, disconnect, offline = self.exchange(
            call(2, "adb_connect", ip=MOCK_IP), call(3, "adb_shell", command="dumpsys battery"),
            call(4, "adb_disconnect"), call(5, "adb_shell", command="id"),
        )
        self.assertEqual(self.payload(connect, 2)["target"], MOCK_IP + ":5555")
        info = self.payload(read, 3)
        self.assertEqual((info["decision"], info["rule_id"], info["output"]),
                         ("READ_ONLY", "read.battery", "mock diagnostic"))
        self.assertFalse(self.payload(disconnect, 4)["connected"])
        self.assertEqual(self.payload(offline, 5, failed=True)["error"], "device.not_connected")

    def test_policy_rejections_are_tool_results_without_execution(self):
        self.ready()
        denied = self.exchange(
            call(2, "adb_connect", ip="0.0.0.0"),
            call(3, "adb_shell", command="id && uname", confirmed=True),
            call(4, "adb_install_apk", path="demo.apk", confirmed=True),
        )
        for rid, code in enumerate(("deny.cidr", "deny.syntax", "deny.read_only"), start=2):
            data = self.payload(denied[rid - 2], rid, failed=True)
            self.assertEqual(data["error"], code)
            self.assertIs(data["requiresConfirmation"], False)
        self.assertFalse(self.adb.calls)
        self.assertIn("rejected=deny.syntax", self.log.getvalue())
        self.assertNotIn("id && uname", self.log.getvalue())

    def test_writable_session_still_requires_confirmation(self):
        self.server = RpcServer(Service(self.adb, Settings(readonly=False)), log=self.log)
        self.ready()
        response, = self.exchange(call(2, "adb_pull", remote_path="/sdcard/demo", local_path="demo"))
        data = self.payload(response, 2, failed=True)
        self.assertEqual(data["error"], "deny.confirmation")
        self.assertIs(data["requiresConfirmation"], True)
        self.assertFalse(self.adb.calls)

    def test_notifications_are_silent_and_cannot_invoke_tools(self):
        self.ready()
        notification = call(2, "adb_connect", ip=MOCK_IP)
        del notification["id"]
        self.assertEqual(self.exchange(notification, INITIALIZED, {"jsonrpc": "2.0", "method": "unknown"}), [])
        self.assertFalse(self.adb.calls)
        self.assertEqual(self.log.getvalue(), "")

    def test_invalid_requests_and_unknown_method(self):
        for message in ([], None, dict(request(1, "ping"), jsonrpc="1.0"), request(True, "ping"),
                        request(1, ""), request(1, 42), {"jsonrpc": "2.0", "id": 1}):
            with self.subTest(message=message):
                response, = self.exchange(message)
                self.assert_error(response, None, -32600)
        unknown, = self.exchange(request("missing", "tools/unknown"))
        self.assert_error(unknown, "missing", -32601)

    def test_unknown_tool_and_invalid_params_do_not_reach_adb(self):
        self.ready()
        for invalid in (
            call(2, "unknown"), request(2, "tools/call"), request(2, "tools/call", name="adb_shell", arguments=[]),
            call(2, "adb_shell"), call(2, "adb_shell", command=""), call(2, "adb_shell", command="x" * 4097),
            call(2, "adb_connect", ip=MOCK_IP, port=True), call(2, "adb_connect", ip=MOCK_IP, port=1023),
            call(2, "adb_install_apk", path="demo.apk", confirmed=1), call(2, "health_check", extra=True),
            request(2, "tools/list", _meta=[]), request(2, "ping", extra=True),
        ):
            with self.subTest(method=invalid["method"], name=invalid["params"].get("name")):
                response, = self.exchange(invalid)
                self.assert_error(response, 2, -32602)
        self.assertFalse(self.adb.calls)

    def test_malformed_frames_are_isolated_and_stream_recovers(self):
        bad = (b"{", b"\xff", b'{"id":1,"id":2}', b"NaN", b"1e999", b"x" * (MAX_LINE + 10))
        responses = self.exchange(*bad, request("after", "ping"))
        self.assertEqual(len(responses), len(bad) + 1)
        for response in responses[:-1]:
            self.assert_error(response, None, -32700)
        self.assertEqual(responses[-1], {"jsonrpc": "2.0", "id": "after", "result": {}})

    def test_internal_failure_does_not_disclose_exception_details(self):
        self.ready()
        with patch.object(self.server.service, "call", side_effect=RuntimeError("private detail")):
            failure, ping = self.exchange(call(2, "health_check"), request(3, "ping"))
        self.assert_error(failure, 2, -32603)
        self.assertNotIn("private detail", json.dumps(failure) + self.log.getvalue())
        self.assertEqual(ping["result"], {})

    def test_both_cli_entrypoints_keep_stdout_strictly_json_rpc(self):
        wire = encode(*HANDSHAKE, request(2, "ping"), request(3, "tools/list"),
                      call(4, "health_check"), call(5, "adb_connect", ip="0.0.0.0"))
        for entry in (("-m", "mcp"), ("mcp/server.py",)):
            with self.subTest(entry=entry):
                proc = subprocess.run([sys.executable, *entry, "--mock"], cwd=ROOT, input=wire,
                                      capture_output=True, timeout=10, check=True)
                self.assertTrue(proc.stdout.endswith(b"\n"))
                responses = [json.loads(line) for line in proc.stdout.splitlines()]
                self.assertEqual([row["id"] for row in responses], [1, 2, 3, 4, 5])
                self.assertTrue(all(row["jsonrpc"] == "2.0" for row in responses))
                self.assertEqual(responses[1]["result"], {})
                self.assertEqual(len(responses[2]["result"]["tools"]), 10)
                self.assertTrue(self.payload(responses[3], 4)["readonly"])
                self.assertEqual(self.payload(responses[4], 5, failed=True)["error"], "deny.cidr")
                self.assertIn(b"tool=health_check ok", proc.stderr)
                self.assertIn(b"tool=adb_connect rejected=deny.cidr", proc.stderr)


if __name__ == "__main__":
    unittest.main()
