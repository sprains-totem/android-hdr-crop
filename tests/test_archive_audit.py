import contextlib
import hashlib
import io
import json
from pathlib import Path
import tarfile
from unittest.mock import patch

from pirten_autopilot.archive import archive, verify_archive
from pirten_autopilot.audit import audit, matches, safe_text
from pirten_autopilot.cli import main
from support import Case, PYTHON


class AuditTests(Case):
    def test_detection(self):
        samples = [
            ("private-key", "-" * 5 + "BEGIN " + "RSA PRIVATE KEY" + "-" * 5),
            ("api-token", "s" + "k-" + "b" * 24),
            ("api-token", "github" + "_pat_" + "z" * 30),
            ("api-token", "gh" + "p_" + "x" * 36),
            ("email", "person" + chr(64) + "synthetic.test"),
            ("phone", "1" + "38" + "0" * 8),
            ("secret-assignment", "pass" + "word" + chr(61) + "synthetic"),
            ("secret-assignment", "API" + "_KEY" + chr(61) + repr("stub")),
            ("private-network", ".".join(map(str, (192, 168, 2, 9)))),
            ("private-path", "/" + "home" + "/fixture/project"),
        ]
        for prefix in ("", "A", "L"):
            samples.append(("copyleft", "SPDX-License-Identifier: " + prefix + "G" + "PL-3.0"))
        for i, (rule, sample) in enumerate(samples):
            with self.subTest(index=i):
                self.assertTrue(rule in set(matches(sample)))
                self.assertEqual(safe_text(sample), "[redacted]")

    def test_safe_placeholders(self):
        for domain in ("example.org", "example.com", "placeholder.invalid"):
            self.assertFalse(list(matches("sample" + chr(64) + domain)))
        self.assertFalse(list(matches("MIT and Apache-2.0")))

    def test_rollout_scan_and_cli_privacy(self):
        file = self.work / "log"
        sample = "gh" + "p_" + "y" * 36
        file.write_text("safe\n" + "!" * 65530 + sample, encoding="utf-8")
        self.assertEqual(audit([file]), [{"file": 1, "line": 2, "rule": "api-token"}])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(["audit", str(self.work)]), 1)
        self.assertTrue(sample not in out.getvalue() and str(file) not in out.getvalue())


class ArchiveTests(Case):
    def setUp(self):
        super().setUp()
        self.state.mkdir()
        self.logs = self.root / "logs"
        self.logs.mkdir()
        self.out = self.root / "archives"
        self.snapshot = self.state / "rollout.jsonl"
        self.snapshot.write_text("{}")
        self.events = self.logs / "turns.jsonl"
        self.events.write_text("turn")
        for d in ("tmp", ".tmp"):
            (self.state / d).mkdir()
            (self.state / d / "scratch").write_text("excluded")
        (self.logs / "task.lock").touch()
        (self.state / "lock").touch()
        self.upload = [PYTHON, "-c",
                       "import hashlib,json,sys; from pathlib import Path; "
                       "blob=Path(sys.argv[1]).read_bytes(); "
                       "print(json.dumps(dict(sha256=hashlib.sha256(blob).hexdigest())))",
                       "{archive}"]

    def pack(self, **kwargs):
        return archive(self.state, self.logs, self.out, **kwargs)

    def test_archive_content_and_indices(self):
        first = self.pack()
        second = self.pack()
        data = json.loads((self.out / "MANIFEST.json").read_text())
        self.assertEqual(data, [first, second])
        self.assertIn(first["sha256"], (self.out / "INDEX.md").read_text())
        target = self.out / first["archive"]
        self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest(), first["sha256"])
        with tarfile.open(target, "r:gz") as tar:
            self.assertEqual(set(tar.getnames()), {"state/rollout.jsonl", "logs/turns.jsonl"})
            self.assertEqual(tar.extractfile("logs/turns.jsonl").read(), b"turn")
        self.assertTrue(self.snapshot.exists() and self.events.exists())

    def test_writer_lock_directory_survives_pruning(self):
        lock = self.state / "nested" / "thread-writer-locks" / "owner"
        lock.parent.mkdir(parents=True)
        lock.write_text("active")
        entry = self.pack(upload=self.upload, prune=True)
        self.assertEqual(lock.read_text(), "active")
        with tarfile.open(self.out / entry["archive"], "r:gz") as tar:
            self.assertFalse(any("thread-writer-locks" in name for name in tar.getnames()))

    def test_verified_upload_then_prune_cli(self):
        with contextlib.redirect_stdout(io.StringIO()) as captured:
            result = main(["archive", str(self.state), "--logs", str(self.logs), "--output",
                           str(self.out), "--upload-argv", json.dumps(self.upload), "--prune"])
        self.assertEqual(result, 0)
        entry = json.loads(captured.getvalue())
        self.assertTrue(entry["verified"])
        self.assertTrue((self.out / entry["archive"]).exists())
        self.assertFalse(self.snapshot.exists() or self.events.exists())
        self.assertTrue((self.state / "tmp" / "scratch").exists())
        self.assertTrue((self.logs / "task.lock").exists())

    def test_failed_or_unconfirmed_upload_never_prunes(self):
        for upload in (None, "upload {archive}", [PYTHON, "-c", "raise SystemExit(1)", "{archive}"],
                       [PYTHON, "-c", "print('{}')", "{archive}"],
                       [PYTHON, "-c", "print('invalid')", "{archive}"]):
            with self.assertRaises(ValueError):
                self.pack(upload=upload, prune=True)
            self.assertTrue(self.snapshot.exists() and self.events.exists())

    def test_detects_changed_source_before_prune(self):
        def mutate(args, *unused):
            self.events.write_text("changed")
            return 0, json.dumps({"sha256": hashlib.sha256(Path(args[-1]).read_bytes()).hexdigest()}), ""
        with patch("pirten_autopilot.archive.launch", side_effect=mutate), self.assertRaises(ValueError):
            self.pack(upload=self.upload, prune=True)
        self.assertTrue(self.snapshot.exists() and self.events.exists())

    def test_detects_corruption_before_prune(self):
        def corrupt(args, *unused):
            target = Path(args[-1])
            sha = hashlib.sha256(target.read_bytes()).hexdigest()
            target.write_bytes(b"broken")
            return 0, json.dumps({"sha256": sha}), ""
        with patch("pirten_autopilot.archive.launch", side_effect=corrupt), self.assertRaises(ValueError):
            self.pack(upload=self.upload, prune=True)
        self.assertTrue(self.snapshot.exists() and self.events.exists())

    def test_detects_invalid_tar(self):
        target = self.out / self.pack()["archive"]
        with self.assertRaises(ValueError):
            verify_archive(target, {}, hashlib.sha256(target.read_bytes()).hexdigest())
        target.write_bytes(target.read_bytes()[:-4])
        with self.assertRaises(EOFError):
            verify_archive(target, {}, hashlib.sha256(target.read_bytes()).hexdigest())

    def test_forbidden_content_prevents_upload(self):
        self.snapshot.write_text("github" + "_pat_" + "x" * 24)
        with patch("pirten_autopilot.archive.launch") as upload, self.assertRaises(ValueError):
            self.pack(upload=self.upload, prune=True)
        upload.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_rejects_nested_output(self):
        with self.assertRaises(ValueError):
            archive(self.state, self.logs, self.state / "nested")
