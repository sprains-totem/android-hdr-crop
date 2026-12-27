"""Line-delimited JSON-RPC 2.0 / MCP over stdin and stdout."""
import argparse
import json
import math
import sys
from pathlib import Path

from .executor import AdbExecutor, MockExecutor, ToolError
from .policy import redact
from .service import Service, Settings
from .tools import InvalidParams, TOOLS

PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
MAX_LINE = 1024 * 1024
ERRORS = {-32700: "Parse error", -32600: "Invalid Request", -32601: "Method not found",
          -32602: "Invalid params", -32603: "Internal error", -32002: "Server not initialized"}


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate field")
        result[key] = value
    return result


def _number(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("invalid number")
    return number


def parse(data):
    return json.loads(data, object_pairs_hook=_unique, parse_constant=_number, parse_float=_number)


def error(code, request_id=None):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": ERRORS[code]}}


def content(data, failed=False):
    return {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=True)}], "isError": failed}


class RpcServer:
    def __init__(self, service, log=None):
        self.service = service
        self.log = sys.stderr if log is None else log
        self.phase = "new"

    def handle(self, request):
        if (not isinstance(request, dict) or request.get("jsonrpc") != "2.0"
                or not isinstance(request.get("method"), str) or not request["method"]
                or request.keys() - {"jsonrpc", "method", "id", "params"}):
            return error(-32600)
        method = request["method"]
        notification = "id" not in request
        rid = request.get("id")
        if not notification and (type(rid) not in (str, int) or isinstance(rid, str) and redact(rid) != rid):
            return error(-32600)
        params = request.get("params", {})
        if not isinstance(params, dict) or not isinstance(params.get("_meta", {}), dict):
            return None if notification else error(-32602, rid)
        params = {k: v for k, v in params.items() if k != "_meta"}
        if notification:
            if method == "notifications/initialized" and self.phase == "starting" and not params:
                self.phase = "ready"
            # A notification must never trigger a tool invocation.
            return None
        try:
            if method == "initialize":
                if self.phase != "new":
                    return error(-32600, rid)
                result = self._initialize(params)
                self.phase = "starting"
            elif method == "ping":
                if params:
                    raise InvalidParams()
                result = {}
            elif method not in ("tools/list", "tools/call"):
                return error(-32601, rid)
            elif self.phase != "ready":
                return error(-32002, rid)
            elif method == "tools/list":
                if params:
                    raise InvalidParams()
                result = {"tools": list(TOOLS.values())}
            else:
                if "name" not in params or params.keys() - {"name", "arguments"}:
                    raise InvalidParams()
                result = self._call(params["name"], params.get("arguments", {}))
        except InvalidParams:
            return error(-32602, rid)
        except Exception:
            print("MCP internal error", file=self.log)
            return error(-32603, rid)
        return {"jsonrpc": "2.0", "id": rid, "result": result}

    @staticmethod
    def _initialize(params):
        info = params.get("clientInfo")
        if (set(params) != {"protocolVersion", "capabilities", "clientInfo"}
                or not isinstance(params["protocolVersion"], str) or not params["protocolVersion"]
                or not isinstance(params["capabilities"], dict) or not isinstance(info, dict)
                or any(not isinstance(info.get(k), str) or not info[k] for k in ("name", "version"))):
            raise InvalidParams()
        version = params["protocolVersion"]
        return {"protocolVersion": version if version in PROTOCOLS else PROTOCOLS[0],
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "easytier-adb", "version": "1.0.0"}}

    def _call(self, name, args):
        try:
            data = self.service.call(name, args)
        except ToolError as exc:
            code = redact(str(exc))
            print(redact(f"tool={name} rejected={code}"), file=self.log)
            return content({"error": code, "requiresConfirmation": code == "deny.confirmation",
                            "mock": self.service.mock}, failed=True)
        print(redact(f"tool={name} ok"), file=self.log)
        return content(data)

    def serve(self, source, destination):
        while line := source.readline(MAX_LINE + 1):
            if len(line) > MAX_LINE:
                while line and not line.endswith(b"\n"):
                    line = source.readline(MAX_LINE + 1)
                response = error(-32700)
            else:
                try:
                    request = parse(line.decode("utf-8"))
                except (ValueError, RecursionError):
                    response = error(-32700)
                else:
                    response = self.handle(request)
            if response is not None:
                destination.write(json.dumps(response, ensure_ascii=True).encode("ascii") + b"\n")
                destination.flush()


def confirm_on_terminal(serial, argv):
    """An MCP field alone cannot authorize real transfers. Never read a prompt from MCP stdin."""
    prompt = " ".join((serial, *argv))
    if redact(prompt) != prompt:
        return False
    try:
        with open("/dev/tty", "w", encoding="utf-8") as terminal:
            terminal.write("Approve " + prompt + " [type YES] ")
            terminal.flush()
        with open("/dev/tty", "r", encoding="utf-8") as terminal:
            return terminal.readline(16) == "YES\n"
    except (OSError, UnicodeError):
        return False


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Invalid MCP options\n")


def main(argv=None):
    parser = Parser(description="EasyTier ADB stdio MCP server", allow_abbrev=False)
    parser.add_argument("--mock", action="store_true", help="simulate ADB and approvals")
    parser.add_argument("--config")
    parser.add_argument("--cidr", action="append", dest="cidrs")
    parser.add_argument("--input-root")
    parser.add_argument("--output-root")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--readonly", action="store_true", default=None)
    mode.add_argument("--allow-write", action="store_false", dest="readonly", default=None)
    options = vars(parser.parse_args(argv))
    mock = options.pop("mock")
    config = options.pop("config")
    try:
        values = parse(Path(config).read_text(encoding="utf-8")) if config else {}
        if not isinstance(values, dict):
            raise ValueError()
        values.update({k: v for k, v in options.items() if v is not None})
        settings = Settings(**values)
    except (OSError, TypeError, ValueError, RecursionError):
        parser.error("configuration")
    executor = MockExecutor() if mock else AdbExecutor()
    approve = (lambda serial, args: True) if mock else confirm_on_terminal
    try:
        RpcServer(Service(executor, settings, approve)).serve(sys.stdin.buffer, sys.stdout.buffer)
    except (BrokenPipeError, KeyboardInterrupt):
        return 1
    return 0
