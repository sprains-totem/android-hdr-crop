import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

from pirten_autopilot.config import load_config
from pirten_autopilot.state import HISTORY, KINDS

PYTHON = str(Path(sys.executable).resolve())


def database(directory, count=5):
    directory.mkdir(exist_ok=True)
    db = sqlite3.connect(directory / HISTORY)
    try:
        with db:
            db.execute("CREATE TABLE turns (id TEXT PRIMARY KEY, thread_id TEXT, status TEXT)")
            db.execute("CREATE TABLE turn_items (turn_id TEXT, item_type TEXT, item_json TEXT)")
            db.executemany("INSERT INTO turns VALUES(?,?,?)",
                           [("first", "one", "completed"), ("second", "two", "failed")])
            db.executemany("INSERT INTO turn_items VALUES(?,?,?)",
                           [("first" if i == 0 else "second", KINDS[i % len(KINDS)], "{}")
                            for i in range(count)])
    finally:
        db.close()


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.work = self.root / "project"
        self.work.mkdir()
        self.state = self.root / "state"
        self.cfg = self.root / "config.json"
        self.task = dict(id="test", workspace="project", state_dir="state",
                         container_id="worker", goal="Check the synthetic project.")
        self.data = {"runner": [PYTHON, str(Path(__file__).with_name("worker_fixture.py").resolve())],
                     "default_flags": ["--no-ws", "--with-gha-mcp"], "tasks": [self.task]}

    def config(self):
        self.cfg.write_text(json.dumps(self.data), encoding="utf-8")
        return load_config(self.cfg)
