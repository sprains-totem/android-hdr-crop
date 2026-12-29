"""Parse a trusted local configuration before running any commands."""

from dataclasses import dataclass
import ipaddress
import json
from pathlib import Path, PureWindowsPath
import re
from urllib.parse import urlsplit

from .audit import matches

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}")
FLAGS = {"--no-ws", "--mount-toolchains", "--with-gha-mcp", "--easytier"}
CONTROL = FLAGS | {"--workspace", "--state-dir", "--container-id", "--exec", "--effort",
                   "--readonly-workspace", "--resume", "--json"}


class ConfigError(ValueError):
    """A configuration diagnostic safe to display without its input value."""


def string(value):
    if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 for c in value):
        raise ConfigError("expected a nonempty single-line string")
    return value


def reserved(part):
    stem = part.partition(".")[0].rstrip()
    return re.fullmatch(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]", stem, re.I)


def name(value):
    if not NAME.fullmatch(string(value)) or value.endswith(".") or reserved(value) or any(matches(value)):
        raise ConfigError("invalid identifier")
    return value


def path(value, base=None):
    value = string(str(value) if isinstance(value, Path) else value)
    p = Path(value)
    win = PureWindowsPath(value)
    if (".." in win.parts or ".." in p.parts or (win.anchor and not p.is_absolute())
            or ("\\" in value and Path("/").anchor == "/") or value.startswith(("//", "\\\\"))
            or any(re.search(r'[<>:"|?*]', part) or part.endswith((" ", ".")) or reserved(part)
                   for part in p.parts if part != p.anchor)):
        raise ConfigError("unsafe path")
    p = (base or Path.cwd()) / p
    if p == p.parent or any(q.is_symlink() for q in (p, *p.parents)):
        raise ConfigError("unsafe root or symbolic link")
    return p.resolve()


def disjoint(*paths):
    for i, left in enumerate(paths):
        for right in paths[:i]:
            a, b = (Path(str(p).casefold()) for p in (left, right))
            if a.is_relative_to(b) or b.is_relative_to(a):
                raise ConfigError("duplicate or overlapping directories")


def argv(value):
    if not isinstance(value, list) or not value:
        raise ConfigError("command must be a nonempty argv list")
    args = tuple(string(v) for v in value)
    if any(".." in PureWindowsPath(v.split("=", 1)[-1]).parts
           or ".." in PureWindowsPath(v).parts for v in args):
        raise ConfigError("command path traversal")
    program = PureWindowsPath(args[0])
    if program.suffix.lower() in {".cmd", ".bat"}:
        raise ConfigError("batch commands are unsupported")
    if program.stem.lower() in {"sh", "bash", "zsh", "ksh", "dash", "cmd", "powershell", "pwsh"}:
        if any(v.lower() in {"-c", "/c", "/k", "-command", "-encodedcommand"} for v in args[1:]):
            raise ConfigError("inline shell commands are unsupported")
    return args


def integer(data, key, default, lo=1, hi=1_000_000):
    n = data.get(key, default)
    if type(n) is not int or not lo <= n <= hi:
        raise ConfigError(f"invalid {key}")
    return n


@dataclass(frozen=True)
class CI:
    endpoint: str
    token_env: str | None
    token_file: Path | None
    poll_sec: int
    timeout_sec: int


@dataclass(frozen=True)
class Task:
    id: str
    workspace: Path
    state_dir: Path
    container_id: str
    goal: str
    local_verify_cmds: tuple
    ci_workflow: str | None
    enable_reviewer: bool
    min_turns: int
    wrap_up_turns: int
    hard_cap_turns: int
    turn_timeout_sec: int
    max_retries: int
    max_review_cycles: int
    effort: str | None = None

    @property
    def review_state(self):
        return self.state_dir.with_name(self.state_dir.name + "-review")

    @property
    def review_container(self):
        return self.container_id + "-review"


@dataclass(frozen=True)
class Config:
    runner: tuple
    default_flags: tuple
    tasks: tuple
    max_concurrent_workers: int
    log_dir: Path
    ci: CI | None


def _local_http_host(host):
    if host == "localhost":
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or address.is_private


def parse_ci(data, base):
    if data is None:
        return None
    if not isinstance(data, dict) or data.keys() - {
        "endpoint", "token_env", "token_file", "poll_sec", "timeout_sec"
    }:
        raise ConfigError("invalid CI options")
    endpoint = string(data.get("endpoint"))
    url = urlsplit(endpoint)
    if (not url.hostname or url.username is not None or "?" in endpoint or "#" in endpoint
            or url.scheme not in ("https", "http")
            or (url.scheme == "http" and not _local_http_host(url.hostname))):
        raise ConfigError("CI requires HTTPS or HTTP on loopback or a private IP")
    env, file = data.get("token_env"), data.get("token_file")
    if (env is None) == (file is None) or (
        env is not None and not re.fullmatch("[A-Za-z_][A-Za-z0-9_]*", string(env))
    ):
        raise ConfigError("choose one CI token source")
    return CI(endpoint, env, path(file, base) if file is not None else None,
              integer(data, "poll_sec", 10), integer(data, "timeout_sec", 1800))


def parse_task(data, base):
    if not isinstance(data, dict) or data.keys() - (set(Task.__annotations__) | {"goal_file"}):
        raise ConfigError("invalid task options")
    if ("goal" in data) == ("goal_file" in data):
        raise ConfigError("choose goal or goal_file")
    goal = (path(data["goal_file"], base).read_text(encoding="utf-8")
            if "goal_file" in data else data["goal"])
    if not isinstance(goal, str) or not goal.strip() or "\0" in goal:
        raise ConfigError("invalid goal")
    commands = data.get("local_verify_cmds", [])
    reviewer = data.get("enable_reviewer", False)
    if "effort" in data and data["effort"] not in ("low", "medium", "high"):
        raise ConfigError("effort must be low, medium or high")
    if not isinstance(commands, list) or type(reviewer) is not bool:
        raise ConfigError("invalid task checks")
    minimum = integer(data, "min_turns", 25, 0)
    wrap = integer(data, "wrap_up_turns", 72)
    cap = integer(data, "hard_cap_turns", 100)
    if not minimum <= wrap < cap:
        raise ConfigError("require min_turns <= wrap_up_turns < hard_cap_turns")
    work, state = (path(data.get(k), base) for k in ("workspace", "state_dir"))
    if any(p.exists() and not p.is_dir() for p in (work, state)):
        raise ConfigError("expected directories")
    return Task(name(data.get("id")), work, state, name(data.get("container_id")), goal,
                tuple(argv(cmd) for cmd in commands),
                name(data["ci_workflow"]) if "ci_workflow" in data else None, reviewer,
                minimum, wrap, cap, integer(data, "turn_timeout_sec", 1800),
                integer(data, "max_retries", 4, 0, 32), integer(data, "max_review_cycles", 4),
                effort=data.get("effort"))


def load_config(filename):
    file = path(filename)
    data = json.loads(file.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.keys() - set(Config.__annotations__):
        raise ConfigError("invalid config options")
    base = file.parent
    runner = data.get("runner")
    if isinstance(runner, str):
        runner = [str(path(runner, base)) if "/" in runner or "\\" in runner else name(runner)]
    runner = argv(runner)
    if any(s.partition("=")[0] in CONTROL for s in runner[1:]):
        raise ConfigError("set worker options through the configuration")
    if "/" in runner[0] or "\\" in runner[0]:
        runner = (str(path(runner[0], base)), *runner[1:])
    flags = data.get("default_flags", [])
    if not isinstance(flags, list) or any(string(f) not in FLAGS for f in flags):
        raise ConfigError("unsupported runner flags")
    if not isinstance(data.get("tasks"), list) or not data["tasks"]:
        raise ConfigError("tasks must be a nonempty list")
    tasks = tuple(parse_task(t, base) for t in data["tasks"])
    ci = parse_ci(data.get("ci"), base)
    logs = path(data.get("log_dir", ".pirten-logs"), base)
    roots = [logs]
    if ci and ci.token_file:
        roots.append(ci.token_file)
    containers = []
    for t in tasks:
        if t.ci_workflow and not ci:
            raise ConfigError("CI configuration required")
        roots.extend([t.state_dir, t.workspace])
        containers.append(t.container_id)
        if t.enable_reviewer:
            roots.append(path(t.review_state))
            containers.append(name(t.review_container))
    for values in ([t.id for t in tasks], containers):
        if len(set(v.casefold() for v in values)) != len(values):
            raise ConfigError("duplicate task or container identifier")
    disjoint(*roots)
    return Config(runner, tuple(flags), tasks,
                  integer(data, "max_concurrent_workers", 1, 1, 32), logs, ci)
