"""Session-bound ADB tools. Only explicitly selected network transports can be used."""
from dataclasses import dataclass
import re
import stat
from typing import Callable

from .executor import CommandExecutor, MockExecutor, ToolError
from .policy import DEFAULT_CIDR, CidrAllowlist, CommandPolicy, Decision, normalize_path, redact
from .storage import save_output, staged_input
from .tools import validate


@dataclass(frozen=True)
class Settings:
    cidrs: tuple[str, ...] = (DEFAULT_CIDR,)
    readonly: bool = True
    input_root: str = "adb-input"
    output_root: str = "adb-output"
    max_file_bytes: int = 32 * 1024 * 1024
    max_output_bytes: int = 16384

    def __post_init__(self):
        if type(self.readonly) is not bool or type(self.cidrs) not in (list, tuple):
            raise ValueError("invalid policy")
        object.__setattr__(self, "cidrs", tuple(self.cidrs))
        CidrAllowlist(self.cidrs)
        for root in (self.input_root, self.output_root):
            if not isinstance(root, str) or not root or "\0" in root:
                raise ValueError("invalid root")
        for value, cap in ((self.max_file_bytes, 64 * 1024 * 1024), (self.max_output_bytes, 65536)):
            if type(value) is not int or not 1 <= value <= cap:
                raise ValueError("invalid limit")


class Service:
    def __init__(self, executor: CommandExecutor, settings=Settings(),
                 approve: Callable[[str, tuple[str, ...]], bool] | None = None):
        self.executor = executor
        self.settings = settings
        self.allowed = CidrAllowlist(settings.cidrs)
        self.approve = approve
        self.mock = isinstance(executor, MockExecutor)
        self.target = None

    def _run(self, *args, limit=65536):
        result = self.executor.run(args, limit=limit)
        if len(result) > limit:
            raise ToolError("output.too_large")
        return result

    def _devices(self):
        devices = {}
        for row in self._run("devices").decode("ascii", "replace").splitlines():
            fields = row.split()
            if len(fields) < 2 or fields[1] not in ("device", "offline", "unauthorized"):
                continue
            ip, _, port = fields[0].partition(":")
            if self.allowed.allows(ip) and re.fullmatch(r"[1-9][0-9]{3,4}", port) and 1024 <= int(port) <= 65535:
                devices[fields[0]] = fields[1]
        return devices

    def _online(self):
        if self.target is None or self._devices().get(self.target) != "device":
            raise ToolError("device.not_connected")
        return self.target

    def _summary(self):
        return dict(mock=self.mock, readonly=self.settings.readonly, cidrs=list(self.settings.cidrs))

    def call(self, name, args):
        validate(name, args)
        try:
            data = self._dispatch(name, args)
        except OSError:
            raise ToolError("file.unavailable") from None
        return dict(data, mock=self.mock)

    def _dispatch(self, name, args):
        if name == "health_check":
            try:
                available = bool(self._run("version"))
            except ToolError:
                available = False
            return dict(self._summary(), adb_available=available, max_file_bytes=self.settings.max_file_bytes,
                        max_output_bytes=self.settings.max_output_bytes)
        if name == "easytier_status":
            online = self.target is not None and self._devices().get(self.target) == "device"
            return dict(self._summary(), target=self.target, adb_connected=online, tunnel_verified=False)
        if name == "adb_devices":
            return {"devices": self._devices()}
        if name == "adb_connect":
            if not self.allowed.allows(args["ip"]):
                raise ToolError("deny.cidr")
            serial = args["ip"] + ":" + str(args.get("port", 5555))
            if self.target and serial != self.target:
                raise ToolError("device.disconnect_first")
            self._run("connect", serial)
            self.target = serial
            return {"target": self._online(), "connected": True}
        if name == "adb_disconnect":
            if self.target:
                self._run("disconnect", self.target)
                if self.target in self._devices():
                    raise ToolError("device.disconnect_failed")
                self.target = None
            return {"connected": False}
        if name == "adb_shell":
            return self._shell(args["command"])
        if name == "adb_screenshot":
            path = normalize_path(args["path"], suffix=".png")
            if not path:
                raise ToolError("deny.path")
            limit = self.settings.max_file_bytes
            png = self._run("-s", self._online(), "exec-out", "screencap", "-p", limit=limit)
            if not png.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ToolError("screenshot.invalid")
            save_output(self.settings.output_root, path, png, limit)
            return {"path": redact(path), "bytes": len(png)}
        return self._transfer(name, args)

    def _shell(self, command):
        result = CommandPolicy.evaluate_shell(command)
        if result.decision is Decision.DENIED:
            raise ToolError(result.rule_id)
        args = result.arguments
        limit = self.settings.max_output_bytes
        # Extra lookahead avoids cutting a credential marker at the display boundary.
        raw = self.executor.run(("-s", self._online(), "shell", *args), limit=limit + 128)
        if args[0] == "screencap":
            output = "[binary output omitted; use adb_screenshot]"
        elif any(redact(arg) != arg for arg in args if not arg.startswith("-")):
            output = "[REDACTED]"
        else:
            decoded = raw[:limit + 128].decode("utf-8", "replace").replace("\r\n", "\n")
            output = redact(decoded, audit=False)
        clipped = output.encode()[:limit].decode("utf-8", "ignore")
        return dict(rule_id=result.rule_id, decision=result.decision.value, output=clipped,
                    truncated=len(raw) > limit or clipped != output)

    def _transfer(self, name, args):
        if name == "adb_install_apk":
            argv = ("install", args["path"])
        elif name == "adb_push":
            argv = ("push", args["local_path"], args["remote_path"])
        else:
            argv = ("pull", args["remote_path"], args["local_path"])
        result = CommandPolicy.evaluate_transfer(argv, self.settings.readonly, args.get("confirmed", False))
        if result.decision is Decision.DENIED:
            raise ToolError(result.rule_id)
        serial = self._online()
        if self.approve is None or self.approve(serial, result.arguments) is not True:
            raise ToolError("deny.confirmation")
        if serial != self._online():
            raise ToolError("device.changed")
        verb, src, *dest = result.arguments
        limit = self.settings.max_file_bytes
        if verb == "pull":
            self._check_remote(serial, src)
            metadata = self._run("-s", serial, "shell", "stat", "-c", "%f:%s", src, limit=64).strip()
            match = re.fullmatch(rb"([a-fA-F0-9]{1,8}):([0-9]{1,20})", metadata)
            if not match or not stat.S_ISREG(int(match[1], 16)):
                raise ToolError("remote.not_regular")
            size = int(match[2])
            if size > limit:
                raise ToolError("file.too_large")
            # A bounded stream avoids adb pull's recursive directory handling.
            data = self._run("-s", serial, "exec-out", "cat", src, limit=size)
            if len(data) != size:
                raise ToolError("file.changed")
            save_output(self.settings.output_root, dest[0], data, limit)
        else:
            with staged_input(self.settings.input_root, src, limit) as (snapshot, size):
                if verb == "install":
                    status = self._run("-s", serial, "install", snapshot)
                    if b"Success" not in status.splitlines():
                        raise ToolError("install.failed")
                else:
                    remote = dest[0]
                    self._check_remote(serial, remote.rsplit("/", 1)[0])
                    for flag in ("-e", "-L"):
                        self._run("-s", serial, "shell", "test", "!", flag, remote)
                    self._run("-s", serial, "push", snapshot, remote)
        return dict(rule_id=result.rule_id, decision=result.decision.value, bytes=size)

    def _check_remote(self, serial, path):
        resolved = self._run("-s", serial, "shell", "realpath", path, limit=2048).rstrip(b"\r\n")
        accepted = {path.encode()}
        if path == "/sdcard" or path.startswith("/sdcard/"):
            accepted.add(("/storage/emulated/0" + path[len("/sdcard"):]).encode())
        if resolved not in accepted:
            raise ToolError("remote.escape")
