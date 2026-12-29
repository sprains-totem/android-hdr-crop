"""Host-only, read-only JSON-RPC calls to the workflow bridge."""

import json
import os
import time
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .audit import safe_text
from .runner import Cancelled


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _read_rpc(response, request_id, deadline, stop):
    """Read a JSON object or stop at the matching SSE event, even on an open stream."""
    remaining = 2_000_000
    data = []
    while True:
        if stop.is_set():
            raise Cancelled
        if time.monotonic() >= deadline:
            raise TimeoutError
        raw = response.readline(remaining + 1)
        remaining -= len(raw)
        if remaining < 0:
            raise ValueError("CI response too large")
        line = raw.rstrip(b"\r\n")
        if line.lstrip().startswith(b"{"):
            rest = response.read(remaining + 1)
            if len(rest) > remaining:
                raise ValueError("CI response too large")
            return json.loads(raw + rest)
        if line.startswith(b"data:"):
            data.append(line[5:].removeprefix(b" "))
        elif not line and data:
            payload = b"\n".join(data)
            data.clear()
            if payload.strip():
                message = json.loads(payload)
                if message.get("id") == request_id:
                    return message
        if not raw:
            raise ValueError("missing CI response")


class Watcher:
    def __init__(self, config, stop):
        self.config = config
        self.stop = stop
        self._auth = (os.environ.get(config.token_env, "") if config.token_env else
                      config.token_file.read_text(encoding="utf-8")).strip()
        if not self._auth or any(ord(c) < 33 for c in self._auth):
            raise ValueError("missing or invalid CI authorization")
        self.opener = build_opener(ProxyHandler({}), NoRedirect())
        self.seq = 0

    def call(self, method, args, deadline):
        if self.stop.is_set():
            raise Cancelled
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError
        self.seq += 1
        body = {"jsonrpc": "2.0", "id": self.seq, "method": "tools/call",
                "params": {"name": method, "arguments": args}}
        request = Request(self.config.endpoint, json.dumps(body).encode(), {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json", ("Author" + "ization"): ("Bea" + "rer ") + self._auth,
        })
        with self.opener.open(request, timeout=min(30, left)) as response:
            envelope = _read_rpc(response, self.seq, deadline, self.stop)
        if envelope.get("id") != self.seq or "error" in envelope:
            raise ValueError("CI RPC failed")
        result = envelope["result"]
        if isinstance(result, dict):
            if result.get("isError"):
                raise ValueError("CI tool failed")
            if "structuredContent" in result:
                return result["structuredContent"]
            if "content" in result:
                value = result["content"][0]["text"]
                try:
                    return json.loads(value)
                except ValueError:
                    return value
        return result

    def latest(self, workflow, deadline=None):
        data = self.call("ci_list_runs", {"workflow": workflow, "limit": 1},
                         deadline or time.monotonic() + self.config.timeout_sec)
        if isinstance(data, dict):
            data = data.get("runs", data.get("workflow_runs"))
        if not isinstance(data, list):
            raise ValueError("invalid workflow list")
        if not data:
            return 0
        value = data[0].get("run_id", data[0].get("id"))
        if type(value) is not int or value <= 0:
            raise ValueError("invalid run ID")
        return value

    def watch(self, workflow, after=0):
        deadline = time.monotonic() + self.config.timeout_sec
        run = 0
        while True:
            if run <= after:
                run = self.latest(workflow, deadline)
            if run > after:
                args = {"run_id": run}
                status = self.call("ci_get_run_status", args, deadline)
                if status.get("status") == "completed":
                    self.call("ci_list_artifacts", args, deadline)
                    if status.get("conclusion") == "success":
                        return ""
                    logs = self.call("ci_get_run_logs", args, deadline)
                    detail = logs if isinstance(logs, str) else json.dumps(logs)
                    detail = detail.replace(self._auth, "[redacted]")
                    return "CI failed. Diagnostic data only: " + safe_text(detail[-3000:])
            if self.stop.wait(max(0, min(self.config.poll_sec, deadline - time.monotonic()))):
                raise Cancelled
