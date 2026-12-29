"""Task dispatch, cooperative shutdown and atomic public status snapshots."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
import signal
import tempfile
import threading

from .config import path
from .review import BudgetExhausted, run_loop
from .runner import Cancelled

STATES = {"pending", "running", "failed", "incomplete", "completed", "timed_out",
          "cancelled", "capped", "review_limit"}


def atomic_write(target, text):
    target = path(target)
    with tempfile.NamedTemporaryFile("w", dir=target.parent, delete=False, encoding="utf-8") as f:
        try:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            os.unlink(f.name)
            raise
    try:
        os.replace(f.name, target)
    except BaseException:
        os.unlink(f.name)
        raise


def status(config):
    result = {}
    for task in config.tasks:
        file = path(config.log_dir / task.id / "status.json")
        state = json.loads(file.read_text(encoding="utf-8"))["status"] if file.exists() else "pending"
        if state not in STATES:
            raise ValueError("invalid saved status")
        result[task.id] = state
    return result


def _dispatch(config, task, stop):
    directory = path(config.log_dir / task.id)
    directory.mkdir(parents=True, exist_ok=True)

    def record(role, code, attempt):
        entry = {"role": role, "exit": code, "attempt": attempt}
        with path(directory / "turns.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")

    def save(state):
        atomic_write(directory / "status.json", json.dumps({"status": state}) + "\n")

    save("running")
    try:
        state = "cancelled" if stop.is_set() else run_loop(config, task, stop, record)
    except Cancelled:
        state = "cancelled"
    except BudgetExhausted:
        state = "capped"
    except TimeoutError:
        state = "timed_out"
    except Exception as exc:
        # Exception messages may contain process arguments or remote diagnostics.
        category = type(exc).__name__ if type(exc).__module__ in {
            "builtins", "sqlite3", "pirten_autopilot.runner", "json.decoder", "urllib.error"
        } else "TaskError"
        with path(directory / "turns.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"error": category}) + "\n")
        state = "failed"
    save(state)
    return task.id, state


def run(config, stop=None):
    stop = stop or threading.Event()
    old = {}
    try:
        if threading.current_thread() is threading.main_thread():
            for sig in (signal.SIGINT, signal.SIGTERM):
                old[sig] = signal.signal(sig, lambda *_: stop.set())
        with ThreadPoolExecutor(max_workers=config.max_concurrent_workers) as pool:
            futures = [pool.submit(_dispatch, config, task, stop) for task in config.tasks]
            return dict(f.result() for f in futures)
    finally:
        for sig, handler in old.items():
            signal.signal(sig, handler)
