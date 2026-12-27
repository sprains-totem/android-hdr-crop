"""Bounded, argument-vector ADB execution. No shell or inherited MCP streams."""
import base64
from pathlib import Path
import subprocess
from threading import Timer
from typing import Protocol


class ToolError(Exception):
    """Only fixed, application-authored error codes may cross the RPC boundary."""


class CommandExecutor(Protocol):
    def run(self, args: tuple[str, ...], *, limit: int) -> bytes:
        """Return up to limit + 1 bytes. Raise ToolError on failure."""
        ...


class AdbExecutor:
    def __init__(self, timeout=30):
        self.timeout = timeout

    def run(self, args, *, limit):
        try:
            with subprocess.Popen(
                ["adb", *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, shell=False,
            ) as process:
                timer = Timer(self.timeout, process.kill)
                timer.start()
                try:
                    data = process.stdout.read(limit + 1)
                    if len(data) > limit:
                        process.kill()
                    code = process.wait()
                finally:
                    timer.cancel()
                if code and len(data) <= limit:
                    raise ToolError("adb.failed")
                return data
        except OSError:
            raise ToolError("adb.unavailable") from None


class MockExecutor:
    """No process or network. The synthetic PNG is only a one-pixel test fixture."""
    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
        "+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )

    def __init__(self):
        self.calls = []
        self.devices = {}
        self.files = {}
        self.outputs = {}
        self.available = True

    def run(self, args, *, limit):
        self.calls.append(args)
        if not self.available:
            raise ToolError("adb.unavailable")
        return self._run(args)[:limit + 1]

    def _run(self, args):
        if args in self.outputs:
            return self.outputs[args]
        if args == ("version",):
            return b"mock adb"
        if args == ("devices",):
            rows = "".join(f"{serial}\t{status}\n" for serial, status in self.devices.items())
            return ("List of devices attached\n" + rows).encode()
        if args[0] == "connect":
            self.devices[args[1]] = "device"
            return b"connected"
        if args[0] == "disconnect":
            self.devices.pop(args[1], None)
            return b"disconnected"
        if args[0] != "-s" or self.devices.get(args[1]) != "device":
            raise ToolError("adb.offline")
        command = args[2:]
        if command in self.outputs:
            return self.outputs[command]
        if command == ("exec-out", "screencap", "-p"):
            return self.png
        if command[:2] == ("shell", "realpath"):
            return (command[2] + "\n").encode()
        if command[:2] == ("shell", "test"):
            if command[-1] in self.files:
                raise ToolError("remote.exists")
            return b""
        if command[:2] in (("shell", "stat"), ("exec-out", "cat")):
            data = self.files.get(command[-1])
            if data is None:
                raise ToolError("remote.missing")
            if command[0] == "shell":
                return f"81a4:{len(data)}\n".encode()
            return data
        if command[0] == "shell":
            return b"mock diagnostic"
        if command[0] == "install":
            return b"Success\n"
        if command[0] == "push":
            self.files[command[2]] = Path(command[1]).read_bytes()
            return b""
        raise ToolError("mock.unknown")
