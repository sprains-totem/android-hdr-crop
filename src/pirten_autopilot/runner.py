"""Worker transport. Raw child output is transient and never logged."""

from dataclasses import dataclass
import json
import os
import random
import re
import signal
import subprocess
import time

from .config import name


class Cancelled(Exception):
    pass


class WorkerError(Exception):
    pass


def _terminate(child):
    def send(force):
        try:
            if os.name == "posix":
                os.killpg(child.pid, signal.SIGKILL if force else signal.SIGTERM)
            elif force:
                child.kill()
            else:
                child.terminate()
        except ProcessLookupError:
            pass

    send(False)
    try:
        child.communicate(timeout=2)
    except subprocess.TimeoutExpired:
        send(True)
        child.communicate()


def launch(args, cwd, timeout, stop, omit_env=None):
    if not isinstance(args, (list, tuple)) or not args:
        raise ValueError("missing command arguments")
    if stop.is_set():
        raise Cancelled
    env = os.environ.copy()
    if omit_env:
        env.pop(omit_env, None)
    end = time.monotonic() + timeout
    with subprocess.Popen(list(args), cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          start_new_session=os.name == "posix") as child:
        try:
            while not stop.is_set():
                left = end - time.monotonic()
                if left <= 0:
                    raise TimeoutError
                try:
                    out, err = child.communicate(timeout=min(left, 0.25))
                except subprocess.TimeoutExpired:
                    continue
                return child.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")
            raise Cancelled
        except BaseException:
            _terminate(child)
            raise


TRANSIENT = re.compile(r"\b(?:502|503|429)\b|stream.{0,40}(?:disconnect|closed|ended|reset)|connection reset", re.I)


@dataclass
class Events:
    thread_id: str | None = None
    message: str = ""
    failed: bool = False
    transient: bool = False


def parse_events(stdout, stderr=""):
    events = Events(transient=bool(TRANSIENT.search(stderr)))
    for line in stdout.splitlines():
        try:
            obj = json.loads(line)
        except ValueError:
            events.transient |= bool(TRANSIENT.search(line))
            continue
        if not isinstance(obj, dict):
            continue
        if obj.get("thread_id"):
            events.thread_id = name(obj["thread_id"])
        kind = obj.get("type")
        if kind in {"error", "turn.failed", "thread.failed"} or obj.get("error"):
            events.failed = True
            events.transient |= bool(TRANSIENT.search(line))
        elif kind == "turn.completed":
            events.failed = events.transient = False
        elif "verdict" in obj:
            events.message = line
        elif kind in {"agentMessage", "agent_message", "item.completed"}:
            item = obj.get("item", obj)
            if isinstance(item, dict) and item.get("type") in {"agent_message", "agentMessage"}:
                events.message = item.get("text", "")
        elif kind in {None, "warning", "stream.error"}:
            events.transient |= bool(TRANSIENT.search(line))
    return events


def worker(config, task, goal, stop, before, record, thread=None, reviewer=False):
    state = task.review_state if reviewer else task.state_dir
    container = task.review_container if reviewer else task.container_id
    flags = [f for f in config.default_flags if not (reviewer and f == "--with-gha-mcp")]
    if reviewer:
        flags.append("--readonly-workspace")
    state.mkdir(parents=True, exist_ok=True)
    base = [*config.runner, *flags, "--workspace", str(task.workspace),
            "--state-dir", str(state), "--container-id", container, "--json"]
    if task.effort is not None:
        base.extend(["--effort", task.effort])
    for attempt in range(task.max_retries + 1):
        before()
        args = base + (["--exec", goal] if thread is None else ["--resume", thread, goal])
        code, out, err = launch(args, task.workspace, task.turn_timeout_sec, stop,
                                config.ci.token_env if config.ci else None)
        events = parse_events(out, err)
        thread = events.thread_id or thread
        record("review" if reviewer else "coder", code, attempt)
        if not code and not events.failed and not events.transient:
            if not thread:
                raise WorkerError("missing thread ID")
            return thread, events.message
        if not events.transient or attempt == task.max_retries:
            raise WorkerError("worker failed")
        if stop.wait(min(60, 2 ** attempt) + random.uniform(0, 0.5)):
            raise Cancelled
    raise AssertionError("invalid retry count")


REVIEW = ('Review the workspace read-only. Never push or modify files. Return only JSON '
          'with verdict ("approve" or "revise"), blockers and warnings (lists of strings), '
          'security_ok and license_ok (booleans). List concrete blockers for revision.')


def review_result(message):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("duplicate review field")
        return obj

    result = json.loads(message, object_pairs_hook=unique)
    keys = {"verdict", "blockers", "warnings", "security_ok", "license_ok"}
    if (not isinstance(result, dict) or set(result) != keys
            or result["verdict"] not in ("approve", "revise")
            or any(type(result[k]) is not bool for k in ("security_ok", "license_ok"))
            or any(not isinstance(result[k], list) or any(
                not isinstance(s, str) or not s.strip() for s in result[k]
            ) for k in ("blockers", "warnings"))):
        raise ValueError("invalid reviewer response")
    blockers = result["blockers"].copy()
    if not result["security_ok"]:
        blockers.append("Security check failed.")
    if not result["license_ok"]:
        blockers.append("License check failed.")
    if result["verdict"] == "revise" and not blockers:
        raise ValueError("revision requires blockers")
    return blockers
