"""Command line entry points. Never echo child arguments or exception messages."""

import argparse
import json
import sys

from .archive import archive
from .audit import audit
from .config import ConfigError, load_config, path
from .scheduler import run, status
from .state import inspect_state


def parser():
    root = argparse.ArgumentParser(prog="pirten-autopilot")
    commands = root.add_subparsers(dest="action", required=True)
    for action in ("validate", "run", "status"):
        command = commands.add_parser(action)
        command.add_argument("config")
        command.add_argument("--json", action="store_true")
    inspect = commands.add_parser("inspect-state")
    inspect.add_argument("state_dir")
    inspect.add_argument("--thread-id")
    scan = commands.add_parser("audit")
    scan.add_argument("roots", nargs="+")
    pack = commands.add_parser("archive")
    pack.add_argument("state_dir")
    pack.add_argument("--logs", required=True)
    pack.add_argument("--output", required=True)
    pack.add_argument("--upload-argv", help="JSON array with an {archive} placeholder")
    pack.add_argument("--prune", action="store_true")
    return root


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.action == "inspect-state":
            print(json.dumps(inspect_state(args.state_dir, args.thread_id)))
        elif args.action == "audit":
            findings = audit([path(r) for r in args.roots])
            print(json.dumps({"findings": findings}))
            return int(bool(findings))
        elif args.action == "archive":
            cmd = json.loads(args.upload_argv) if args.upload_argv else None
            print(json.dumps(archive(args.state_dir, args.logs, args.output, cmd, args.prune)))
        else:
            config = load_config(args.config)
            if args.action == "validate":
                data = {"valid": True, "tasks": len(config.tasks)}
            else:
                data = (run if args.action == "run" else status)(config)
            if args.json:
                print(json.dumps(data))
            else:
                for label, value in data.items():
                    print(label, value)
            if args.action == "run" and any(v != "completed" for v in data.values()):
                return 1
    except Exception as exc:
        detail = type(exc).__name__
        if args.action == "validate" and isinstance(exc, ConfigError):
            detail = str(exc)
        print(args.action, "failed", detail, file=sys.stderr)
        return 2
    return 0
