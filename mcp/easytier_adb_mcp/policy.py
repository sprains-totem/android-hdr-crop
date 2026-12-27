"""Pure policy shared by the protocol layer and the ADB adapter."""
from dataclasses import dataclass
from enum import Enum
from ipaddress import IPv4Address, IPv4Network
import re

DEFAULT_CIDR = "10.144.144.0/24"
_VIRTUAL = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10")))


class CidrAllowlist:
    def __init__(self, cidrs=(DEFAULT_CIDR,)):
        nets = []
        for value in cidrs:
            if not isinstance(value, str) or not re.fullmatch(r"[0-9.]{7,15}/[1-9][0-9]?", value):
                raise ValueError("invalid CIDR")
            net = IPv4Network(value, strict=True)
            if str(net) != value or not any(net.subnet_of(block) for block in _VIRTUAL):
                raise ValueError("not a virtual network")
            nets.append(net)
        if not nets:
            raise ValueError("empty CIDR list")
        self.networks = tuple(nets)

    def allows(self, ip):
        if not isinstance(ip, str) or not re.fullmatch(r"[0-9.]{7,15}", ip):
            return False
        try:
            addr = IPv4Address(ip)
        except ValueError:
            return False
        return str(addr) == ip and any(
            addr in net and (net.prefixlen >= 31 or addr not in (net.network_address, net.broadcast_address))
            for net in self.networks
        )


_SENSITIVE = re.compile(
    r"et_[a-z0-9_-]{43}|bearer|authorization|(?:access|refresh|auth|id)?[-_ ]?token|"
    r"api[-_ ]*key|(?:network[-_ ]?)?secret|pass|pwd|(?:^|\s)-p|\bkey\s*[:=]|://|[?&#]|"
    r"[\x00-\x09\x0b-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2060-\u206f]",
    re.IGNORECASE,
)


def redact(text, *, audit=True):
    """Never try to find the end of an untrusted quoted or multiline secret."""
    if "@" in text or (audit and len(text) > 512):
        return "[REDACTED]"
    marker = _SENSITIVE.search(text)
    cut = marker.start() if marker else len(text)
    if audit and "\n" in text:
        cut = min(cut, text.index("\n"))
    return text[:cut] + "[REDACTED]" if cut < len(text) else text


_REMOTE = ("/sdcard/", "/storage/emulated/0/", "/data/local/tmp/")


def normalize_path(path, *, remote=False, suffix=""):
    if (not isinstance(path, str) or not 1 <= len(path) <= 1024 or ".." in path
            or path.startswith("/") != remote or path.startswith("//") or path.endswith(("/", "/."))):
        return None
    parts = [s for s in path.split("/") if s and s != "."]
    if not parts or any(not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,254}", p) for p in parts):
        return None
    normalized = ("/" if remote else "") + "/".join(parts)
    if remote and not normalized.startswith(_REMOTE):
        return None
    return normalized if normalized.lower().endswith(suffix) else None


class Decision(str, Enum):
    READ_ONLY = "READ_ONLY"
    CONTROLLED_WRITE = "CONTROLLED_WRITE"
    DENIED = "DENIED"


@dataclass(frozen=True)
class Result:
    decision: Decision
    rule_id: str
    reason: str
    summary: str
    requires_confirmation: bool = False
    arguments: tuple[str, ...] = ()

    def __repr__(self):
        return f"Result({self.decision.value}, {self.rule_id})"


def _deny(rule, reason, summary="[blocked]"):
    return Result(Decision.DENIED, "deny." + rule, reason, summary, rule == "confirmation")


_KEY = r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,126}"
_READ = {
    "getprop": rf"getprop(?: {_KEY})?",
    "pm_list": r"pm list(?: (?:packages(?: -[3sf])?|features|libraries|users|permissions))?",
    "battery": "dumpsys battery",
    "deviceidle": "dumpsys deviceidle",
    "meminfo": r"dumpsys meminfo(?: (?:[a-zA-Z][a-zA-Z0-9_.]{0,126}|[1-9][0-9]{0,6}))?",
    "logcat": r"logcat -d(?: -t (?:[1-9][0-9]{0,2}|1000))?",
    "screencap": r"screencap(?: -p)?",
    "wm_size": "wm size",
    "wm_density": "wm density",
    "settings_get": rf"settings get (?:system|secure|global) {_KEY}",
    "id": "id",
    "uname": r"uname(?: -a)?",
}
_DANGEROUS = {"rm", "dd", "reboot", "recovery", "wipe", "factory_reset", "su", "mount", "umount", "setprop"}
_TRANSFERS = {"push", "pull", "install"}


class CommandPolicy:
    @classmethod
    def evaluate_shell(cls, command):
        return cls.evaluate(command, shell_only=True)

    @classmethod
    def evaluate(cls, command, readonly=True, confirmed=False, *, shell_only=False):
        if (not isinstance(command, str) or not re.fullmatch(r"[a-zA-Z0-9_./ -]{1,4096}", command)
                or not command.strip(" ")):
            return _deny("syntax", "Invalid shell syntax")
        args = tuple(command.split())
        verb = args[0]
        if verb in _DANGEROUS or args[:2] in (("pm", "clear"), ("pm", "uninstall")):
            return _deny("dangerous", "Blocked system operation")
        if verb in _TRANSFERS:
            if shell_only:
                return _deny("shell", "Use the dedicated file tool")
            return cls.evaluate_transfer(args, readonly, confirmed)
        line = " ".join(args)
        for rule, pattern in _READ.items():
            if re.fullmatch(pattern, line):
                return Result(Decision.READ_ONLY, "read." + rule, "Allowed diagnostic", rule, arguments=args)
        return _deny("unknown", "Command or arguments outside allowlist")

    @staticmethod
    def evaluate_transfer(args, readonly=True, confirmed=False):
        if not args or args[0] not in _TRANSFERS:
            return _deny("unknown", "Unknown file operation")
        verb = args[0]
        paths = ()
        if verb == "install" and len(args) == 2:
            paths = (normalize_path(args[1], suffix=".apk"),)
        elif verb in ("push", "pull") and len(args) == 3:
            paths = (normalize_path(args[1], remote=verb == "pull"),
                     normalize_path(args[2], remote=verb == "push"))
        if not paths or not all(paths):
            return _deny("path", "Invalid file arguments")
        if readonly is not False:
            return _deny("read_only", "Read-only mode blocks file operations", verb)
        if confirmed is not True:
            return _deny("confirmation", "Explicit confirmation required", verb)
        return Result(Decision.CONTROLLED_WRITE, "write." + verb, "Confirmed file operation", verb,
                      arguments=(verb, *paths))
