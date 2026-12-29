"""Read thread history without creating or migrating the worker database."""

from collections import Counter
from contextlib import closing
import json
import sqlite3

from .config import path

HISTORY = "thread_history_1.sqlite"
KINDS = ("userMessage", "agentMessage", "commandExecution", "fileChange", "mcpToolCall")
WRAP = ("Wrap up now. Record checks and outstanding failures in VALIDATION.md, "
        "write HANDOFF.md, then use ci_release_branch for any held managed lease. "
        "Do not start new work or push.")


def _column(columns, *candidates):
    return next((c for c in candidates if c in columns), None)


def _payload(value):
    if isinstance(value, (str, bytes)):
        return json.loads(value)
    return value


def _count(counts, item):
    if isinstance(item, dict):
        item = item.get("type", item.get("kind"))
    if isinstance(item, str):
        for kind in KINDS:
            if item.replace("_", "").casefold() == kind.casefold():
                counts[kind] += 1


def inspect_state(directory, thread_id=None):
    db = path(path(directory) / HISTORY)
    counts = dict.fromkeys(KINDS, 0)
    statuses = Counter()
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("PRAGMA query_only = ON")
        conn.execute("BEGIN")
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        turns = _column(tables, "turns", "thread_turns")
        items = _column(tables, "turn_items", "items", "thread_items", "thread_turn_items")
        if not turns:
            raise ValueError("missing turns table")

        def columns(table):
            return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}

        tc = columns(turns)
        key = _column(tc, "turn_id", "id")
        status = _column(tc, "status", "turn_status")
        blob = _column(tc, "turn_json", "payload_json", "items_json", "data_json", "json")
        if not (status or blob) or not (items or blob):
            raise ValueError("unsupported turn history")
        if thread_id is not None and "thread_id" not in tc:
            raise ValueError("cannot filter turns by thread")
        where = " WHERE thread_id=?" if thread_id is not None else ""
        params = (thread_id,) if where else ()
        query = f"SELECT {status or 'NULL'}, {blob if blob and (not items or not status) else 'NULL'} FROM {turns}"
        for state, raw in conn.execute(query + where, params):
            entry = _payload(raw) if raw is not None else {}
            if not state and isinstance(entry, dict):
                state = entry.get("status")
            statuses[state if state in {"completed", "inProgress", "failed", "interrupted",
                                         "in_progress", "cancelled", "pending", "running"} else "unknown"] += 1
            if not items:
                for item in entry if isinstance(entry, list) else entry["items"]:
                    _count(counts, item)
        if items:
            ic = columns(items)
            kind = _column(ic, "item_type", "type", "kind", "item_kind")
            col = kind or _column(ic, "item_json", "payload_json", "data_json", "json", "item")
            if not col:
                raise ValueError("unsupported item history")
            if where and "thread_id" not in ic:
                if not key or "turn_id" not in ic:
                    raise ValueError("cannot filter items by thread")
                where = f" WHERE turn_id IN (SELECT {key} FROM {turns} WHERE thread_id=?)"
            for (value,) in conn.execute(f"SELECT {col} FROM {items}" + where, params):
                _count(counts, value if kind else _payload(value))
    return {"counts": counts, "combined_total": sum(counts.values()),
            "turns": sum(statuses.values()), "statuses": dict(statuses)}


def decision(task, used, accepted, queued=False):
    if used >= task.hard_cap_turns:
        return "stop"
    if used >= task.wrap_up_turns or (accepted and (not queued or used >= task.min_turns)):
        return "wrap"
    return "resume"
