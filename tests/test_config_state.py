import contextlib
import io
import json
import sqlite3

from pirten_autopilot.cli import main
from pirten_autopilot.state import decision, HISTORY, inspect_state, KINDS
from support import Case, database


class ConfigTests(Case):
    def test_defaults(self):
        task = self.config().tasks[0]
        self.assertEqual(task.workspace, self.work)
        self.assertEqual((task.min_turns, task.wrap_up_turns, task.hard_cap_turns,
                          task.turn_timeout_sec, task.max_retries), (25, 72, 100, 1800, 4))

    def test_goal_file(self):
        (self.root / "goal").write_text("multi\nline")
        self.task["goal_file"] = "goal"
        with self.assertRaises(ValueError):
            self.config()
        del self.task["goal"]
        self.assertEqual(self.config().tasks[0].goal, "multi\nline")

    def test_argv_and_worker_bounds(self):
        for key, val in [("runner", "python script"), ("runner", []), ("runner", ["x", "../bad"]),
                         ("default_flags", ["--bad"]), ("max_concurrent_workers", True),
                         ("max_concurrent_workers", 0), ("max_concurrent_workers", 33)]:
            old = self.data.copy()
            self.data[key] = val
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.config()
            self.data = old
        self.data["max_concurrent_workers"] = 32
        self.assertEqual(self.config().max_concurrent_workers, 32)

    def test_rejects_worker_flag_overrides_and_inline_shell(self):
        for command in (["runner", "--with-gha-mcp"], ["runner", "--state-dir=other"],
                        ["runner", "--exec"], ["runner", "--effort=low"],
                        ["runner", "--output=../bad"], ["sh", "-c", "true"]):
            self.data["runner"] = command
            with self.assertRaises(ValueError):
                self.config()

    def test_optional_effort(self):
        self.assertIsNone(self.config().tasks[0].effort)
        for level in ("low", "medium", "high"):
            self.task["effort"] = level
            self.assertEqual(self.config().tasks[0].effort, level)
        for value in (None, "max", True, []):
            self.task["effort"] = value
            with self.assertRaises(ValueError):
                self.config()

    def test_invalid_tasks(self):
        for key, value in [("local_verify_cmds", ["python foo"]), ("local_verify_cmds", [[]]),
                           ("state_dir", "../escape"), ("state_dir", r"x\..\escape"),
                           ("state_dir", "project/state"), ("workspace", "/"), ("id", ".."),
                           ("container_id", "-flag"), ("turn_timeout_sec", 0), ("goal", ""),
                           ("wrap_up_turns", 100), ("max_retries", -1), ("enable_reviewer", 1),
                           ("ci_workflow", "ci.yml")]:
            self.data["tasks"] = [dict(self.task, **{key: value})]
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.config()

    def test_duplicate_and_review_collisions(self):
        self.task["enable_reviewer"] = True
        second = dict(self.task, id="two", workspace="next", state_dir="b", container_id="c")
        for key, value in [("state_dir", "state"), ("state_dir", "state-review"),
                           ("container_id", "worker"), ("container_id", "worker-review"),
                           ("id", "Test"), ("workspace", "project")]:
            self.data["tasks"] = [self.task, dict(second, **{key: value})]
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.config()

    def test_symlink_parent(self):
        try:
            self.state.symlink_to(self.work, target_is_directory=True)
        except OSError:
            self.skipTest("symlink permissions unavailable")
        self.task["state_dir"] = "state/child"
        with self.assertRaises(ValueError):
            self.config()

    def test_private_http_bridge(self):
        private = ".".join(map(str, (172, 18, 0, 2)))
        for host in (private, "localhost", "[::1]"):
            endpoint = f"http://{host}:8080/mcp"
            self.data["ci"] = dict(endpoint=endpoint, token_env="PIRTEN_TEST_BRIDGE")
            self.assertTrue(self.config().ci.endpoint == endpoint)

    def test_reject_public_http_and_unsafe_endpoints(self):
        public = ".".join(["8"] * 4)
        for endpoint in (f"http://{public}/mcp", "http://bridge.invalid/mcp",
                         "https://localhost/mcp?x=1", "http://localhost/mcp#fragment",
                         "https://fixture" + chr(64) + "localhost/mcp"):
            self.data["ci"] = dict(endpoint=endpoint, token_env="PIRTEN_TEST_BRIDGE")
            with self.assertRaises(ValueError):
                self.config()

    def test_ci_configuration(self):
        for ci in ({}, {"endpoint": "https://bridge.invalid"}, {"endpoint": "http://bridge.invalid",
                   "token_env": "MOCK_BRIDGE"}, {"endpoint": "https://bridge.invalid",
                   "token_file": "project/access"}):
            self.data["ci"] = ci
            with self.assertRaises(ValueError):
                self.config()


class StateTests(Case):
    def test_read_only_thread_filter_and_status(self):
        database(self.state)
        file = self.state / HISTORY
        original = file.read_bytes()
        data = inspect_state(self.state)
        self.assertEqual(data["counts"], dict.fromkeys(KINDS, 1))
        self.assertEqual(data["combined_total"], 5)
        self.assertEqual(data["statuses"], {"completed": 1, "failed": 1})
        self.assertEqual(inspect_state(self.state, "one")["combined_total"], 1)
        self.assertEqual(file.read_bytes(), original)
        self.assertEqual(list(self.state.iterdir()), [file])

    def test_no_database_created(self):
        self.state.mkdir()
        with self.assertRaises(sqlite3.OperationalError):
            inspect_state(self.state)
        self.assertFalse((self.state / HISTORY).exists())

    def test_json_turn_and_cli(self):
        self.state.mkdir()
        with contextlib.closing(sqlite3.connect(self.state / HISTORY)) as db:
            db.execute("CREATE TABLE thread_turns(turn_json TEXT)")
            db.execute("INSERT INTO thread_turns VALUES(?)", (json.dumps({
                "status": "completed", "items": [{"type": "mcpToolCall"}]}),))
            db.commit()
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["inspect-state", str(self.state)]), 0)
        self.assertEqual(json.loads(output.getvalue())["combined_total"], 1)

    def test_normalized_json_items(self):
        self.state.mkdir()
        with contextlib.closing(sqlite3.connect(self.state / HISTORY)) as db:
            db.execute("CREATE TABLE thread_turns(turn_id TEXT, thread_id TEXT, status TEXT)")
            db.execute("CREATE TABLE thread_turn_items(thread_id TEXT, turn_id TEXT, item_json TEXT)")
            db.execute("INSERT INTO thread_turns VALUES('t', 'worker', 'inProgress')")
            db.execute("INSERT INTO thread_turn_items VALUES('worker', 't', ?)",
                       (json.dumps({"type": "fileChange"}),))
            db.commit()
        data = inspect_state(self.state, "worker")
        self.assertEqual(data["counts"]["fileChange"], 1)
        self.assertEqual(data["statuses"], {"inProgress": 1})

    def test_turn_decisions(self):
        task = self.config().tasks[0]
        for used, passed, queued, action in [
            (1, True, False, "wrap"), (24, True, True, "resume"), (25, True, True, "wrap"),
            (71, False, False, "resume"), (72, False, True, "wrap"), (100, True, False, "stop")
        ]:
            self.assertEqual(decision(task, used, passed, queued), action)
