import contextlib
from io import StringIO
import json
import signal
import threading
from unittest.mock import patch

from pirten_autopilot import runner
from pirten_autopilot.cli import main
from pirten_autopilot.runner import Cancelled, launch, parse_events, review_result
from pirten_autopilot.scheduler import run, status
from pirten_autopilot.state import WRAP
from support import Case, database, PYTHON


class TransportTests(Case):
    def test_events(self):
        for failure in ("502", "503", "429", "stream disconnected", "stream closed"):
            event = parse_events('{"type":"thread.started","thread_id":"alpha"}\n' +
                                 json.dumps({"type": "turn.failed", "error": failure}))
            self.assertTrue(event.transient and event.failed)
            self.assertEqual(event.thread_id, "alpha")
        self.assertFalse(parse_events('{"type":"agent_message","text":"502 tests"}').transient)
        self.assertFalse(parse_events('{"type":"error","message":"bad request"}').transient)
        self.assertTrue(parse_events("", "HTTP 503").transient)

    def test_timeout_and_cleanup(self):
        with patch("pirten_autopilot.runner._terminate",
                   wraps=runner._terminate) as kill:
            with self.assertRaises(TimeoutError):
                launch([PYTHON, "-c", "import time; time.sleep(30)"], self.work, 0.2, threading.Event())
            self.assertIsNotNone(kill.call_args.args[0].poll())

    def test_active_worker_shutdown(self):
        event = threading.Event()
        timer = threading.Timer(0.15, event.set)
        timer.start()
        try:
            with self.assertRaises(Cancelled):
                launch([PYTHON, "-c", "import time; time.sleep(10)"], self.work, 4, event)
        finally:
            timer.cancel()
            timer.join()

    def test_cancelled(self):
        event = threading.Event()
        event.set()
        with self.assertRaises(Cancelled):
            launch([PYTHON, "-V"], self.work, 5, event)

    def test_reviewer_schema_and_policy(self):
        valid = dict(verdict="approve", warnings=[], blockers=[], security_ok=True, license_ok=True)
        self.assertEqual(review_result(json.dumps(valid)), [])
        for key in ("security_ok", "license_ok"):
            self.assertTrue(review_result(json.dumps(dict(valid, **{key: False}))))
        for data in [dict(valid, extra=True), dict(valid, verdict="revise"), dict(valid, security_ok=1),
                     dict(valid, verdict="skip"), dict(valid, blockers=[""]), {}, []]:
            with self.assertRaises(ValueError):
                review_result(json.dumps(data))
        with self.assertRaises(ValueError):
            review_result(json.dumps(valid)[:-1] + ',"verdict":"approve"}')


class LoopTests(Case):
    def mode(self, name):
        (self.work / "mode").write_text(name)

    def events(self, review=False):
        directory = self.root / "state-review" if review else self.state
        return [json.loads(row) for row in (directory / "events.jsonl").read_text().splitlines()]

    def test_native_runner_arguments(self):
        self.data["default_flags"].append("--easytier")
        self.task.update(effort="high", goal="Check spaces and\nline breaks.")
        self.assertEqual(run(self.config()), {"test": "completed"})
        first, second = self.events()
        self.assertEqual((first["action"], first["goal"]), ("--exec", self.task["goal"]))
        self.assertEqual((second["action"], second["resume"], second["goal"]),
                         ("--resume", "coder-thread", WRAP))
        for event in (first, second):
            self.assertEqual(event["effort"], "high")
            self.assertTrue(event["easytier"])

    def test_converges_and_resumes_each_thread(self):
        self.task["enable_reviewer"] = True
        config = self.config()
        self.assertEqual(run(config), {"test": "completed"})
        coder, reviewer = self.events(), self.events(True)
        self.assertEqual([v["action"] for v in reviewer], ["--exec", "--resume"])
        self.assertTrue(all(v["effort"] is None for v in coder + reviewer))
        self.assertEqual([v["resume"] for v in coder], [None, "coder-thread", "coder-thread"])
        self.assertIn("Add an edge case", coder[1]["goal"])
        self.assertEqual(coder[-1]["goal"], WRAP)
        self.assertEqual([v["resume"] for v in reviewer], [None, "review-thread"])
        self.assertTrue(all(v["readonly"] and not v["ci"] for v in reviewer))
        self.assertTrue(all(not v["readonly"] and v["ci"] for v in coder))
        self.assertNotEqual(coder[0]["container"], reviewer[0]["container"])
        entries = (config.log_dir / "test" / "turns.jsonl").read_text()
        self.assertEqual(len(entries.splitlines()), 5)
        self.assertNotIn("edge case", entries)

    def test_revision_limit(self):
        self.mode("reject")
        self.task.update(enable_reviewer=True, max_review_cycles=2)
        self.assertEqual(run(self.config())["test"], "review_limit")
        self.assertEqual(len(self.events(True)), 2)

    def test_retry_502_then_429(self):
        self.mode("retry")
        stop = threading.Event()
        with patch.object(stop, "wait", return_value=False) as waits:
            self.assertEqual(run(self.config(), stop)["test"], "completed")
        delays = [call.args[0] for call in waits.call_args_list]
        self.assertEqual(len(delays), 2)
        self.assertTrue(1 <= delays[0] <= 1.5 and 2 <= delays[1] <= 2.5)
        self.assertEqual([v["resume"] for v in self.events()[1:]], ["coder-thread"] * 3)

    def test_no_retry_on_permanent_failure(self):
        self.mode("fail")
        self.assertEqual(run(self.config())["test"], "failed")
        self.assertEqual(len(self.events()), 1)

    def test_retry_reserves_budget_before_launch(self):
        self.mode("retry")
        self.task.update(min_turns=0, wrap_up_turns=1, hard_cap_turns=2)
        event = threading.Event()
        with patch.object(event, "wait", return_value=False):
            self.assertEqual(run(self.config(), event)["test"], "capped")
        self.assertEqual(len(self.events()), 2)

    def test_retry_bound(self):
        self.mode("retry")
        self.task.update(max_retries=0)
        self.assertEqual(run(self.config())["test"], "failed")
        self.assertEqual(len(self.events()), 1)

    def test_hard_cap_reads_existing_history(self):
        database(self.state, 100)
        self.assertEqual(run(self.config())["test"], "capped")
        self.assertFalse((self.state / "events.jsonl").exists())

    def test_wrap_threshold_for_incomplete_work(self):
        self.mode("incomplete")
        self.task.update(min_turns=1, wrap_up_turns=2, hard_cap_turns=3)
        self.assertEqual(run(self.config())["test"], "incomplete")
        self.assertEqual(len(self.events()), 3)
        self.assertEqual(self.events()[-1]["goal"], WRAP)

    def test_minimum_with_queue(self):
        self.mode("queue")
        self.task.update(min_turns=2)
        self.assertEqual(run(self.config())["test"], "completed")
        self.assertEqual(len(self.events()), 3)

    def test_local_checks_feed_failure_back(self):
        self.task.update(min_turns=0, wrap_up_turns=2, local_verify_cmds=[
            [PYTHON, "-c", "print('broken test'); raise SystemExit(1)"]])
        self.assertEqual(run(self.config())["test"], "incomplete")
        self.assertIn("broken test", self.events()[1]["goal"])

    def test_hygiene_blocks_acceptance(self):
        (self.work / "invalid").write_text("gh" + "p_" + "z" * 24)
        self.task.update(min_turns=0, wrap_up_turns=1)
        self.assertEqual(run(self.config())["test"], "incomplete")

    def test_status_cli_and_logs(self):
        config = self.config()
        self.assertEqual(status(config), {"test": "pending"})
        for action in ["validate", "run", "status"]:
            with contextlib.redirect_stdout(StringIO()) as output:
                self.assertEqual(main([action, str(self.cfg), "--json"]), 0)
            if action != "validate":
                self.assertEqual(json.loads(output.getvalue()), {"test": "completed"})

    def test_cancellation_and_restoration(self):
        stop = threading.Event()
        stop.set()
        previous = signal.getsignal(signal.SIGTERM)
        self.assertEqual(run(self.config(), stop)["test"], "cancelled")
        self.assertIs(previous, signal.getsignal(signal.SIGTERM))

    def test_concurrency_is_bounded(self):
        self.data["max_concurrent_workers"] = 2
        self.data["tasks"] = [dict(self.task, id=f"t{i}", state_dir=f"s{i}",
                                   workspace=f"w{i}", container_id=f"c{i}") for i in range(6)]
        lock = threading.Lock()
        active = peak = 0
        barrier = threading.Barrier(2, timeout=4)

        def simulate(config, task, stop, record):
            nonlocal peak, active
            with lock:
                active += 1
                peak = max(peak, active)
            barrier.wait()
            record("coder", 0, 0)
            with lock:
                active -= 1
            return "completed"

        config = self.config()
        with patch("pirten_autopilot.scheduler.run_loop", side_effect=simulate):
            result = run(config)
        self.assertEqual(peak, 2)
        self.assertEqual(set(result.values()), {"completed"})
        self.assertEqual(len(list(config.log_dir.glob("*/turns.jsonl"))), 6)
