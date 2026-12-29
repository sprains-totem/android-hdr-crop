"""Standalone offline runner implementing the JSONL test protocol."""

import json
from pathlib import Path
import sys
import time


if sys.argv[-2] == "--exec":
    flags, action, resume = sys.argv[1:-2], "--exec", None
elif sys.argv[-3] == "--resume":
    flags, action, resume = sys.argv[1:-3], "--resume", sys.argv[-2]
else:
    sys.exit(2)


def option(flag):
    return flags[flags.index(flag) + 1] if flag in flags else None


state = Path(option("--state-dir"))
work = Path(option("--workspace"))
readonly = "--readonly-workspace" in flags
thread = "review-thread" if readonly else "coder-thread"
if resume is not None and resume != thread:
    sys.exit(2)
mode = (work / "mode").read_text() if (work / "mode").exists() else ""
log = state / "events.jsonl"
index = len(log.read_text().splitlines()) if log.exists() else 0
with log.open("a") as stream:
    stream.write(json.dumps({"goal": sys.argv[-1], "resume": resume, "action": action,
                             "effort": option("--effort"), "easytier": "--easytier" in flags,
                             "container": option("--container-id"), "readonly": readonly,
                             "ci": "--with-gha-mcp" in flags}) + "\n")
print(json.dumps({"type": "thread.started", "thread_id": thread}))
if mode == "wait":
    time.sleep(30)
if mode == "retry" and index < 2:
    print(json.dumps({"type": "error", "message": ["502", "429"][index]}))
    sys.exit(1)
if mode == "fail":
    sys.exit(1)
if readonly:
    passed = index > 0 and mode != "reject"
    reply = {"verdict": "approve" if passed else "revise", "security_ok": True,
             "license_ok": True, "warnings": [], "blockers": [] if passed else ["Add an edge case."]}
else:
    reply = {"accepted": mode != "incomplete", "more_work": mode == "queue"}
print(json.dumps({"type": "item.completed",
                  "item": {"type": "agent_message", "text": json.dumps(reply)}}))
print(json.dumps({"type": "turn.completed"}))
