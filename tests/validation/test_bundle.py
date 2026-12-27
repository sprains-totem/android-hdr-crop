"""Exercise ZIP-only packaging in a clean tree, independent of existing APKs."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[2]
BUNDLE = "dist/easytier-adb-mcp-skill.zip"


class BundleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        for name in ("mcp", "skill", "docs/security"):
            shutil.copytree(ROOT / name, self.root / name, symlinks=True)
        for name in ("README.md", "scripts/package_release.py"):
            (self.root / name).parent.mkdir(exist_ok=True)
            shutil.copyfile(ROOT / name, self.root / name)

    def package(self):
        subprocess.run([sys.executable, "scripts/package_release.py"], cwd=self.root,
                       check=True, stdout=subprocess.DEVNULL, timeout=30)
        return (self.root / BUNDLE).read_bytes()

    def test_reproducible_zip_and_manifest(self):
        data = self.package()
        (self.root / "mcp/unused.pyc").write_bytes(b"ignored")
        self.assertEqual(self.package(), data)
        sums = (self.root / "dist/SHA256SUMS.txt").read_text(encoding="utf-8")
        self.assertEqual(sums, f"{hashlib.sha256(data).hexdigest()}  {BUNDLE}\n")
        with zipfile.ZipFile(self.root / BUNDLE) as archive:
            self.assertIsNone(archive.testzip())
            names = archive.namelist()
            self.assertEqual(names, sorted(set(names)))
            self.assertIn("skill/easytier-wireless-adb/SKILL.md", names)
            self.assertIn("docs/security/security-model.md", names)
            self.assertIn("README.md", names)
            self.assertNotIn("mcp/unused.pyc", names)

    def test_bundled_stdio_without_source_tree(self):
        self.package()
        extracted = self.root / "extracted"
        with zipfile.ZipFile(self.root / BUNDLE) as archive:
            archive.extractall(extracted)
        messages = [
            {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18",
             "capabilities": {}, "clientInfo": {"name": "bundle-test", "version": "1"}}},
            {"method": "notifications/initialized"},
            {"id": 2, "method": "tools/list"},
            {"id": 3, "method": "tools/call", "params": {"name": "health_check", "arguments": {}}},
        ]
        wire = "".join(json.dumps({"jsonrpc": "2.0", **message}) + "\n" for message in messages)
        proc = subprocess.run([sys.executable, "-ES", "-m", "mcp", "--mock",
                               "--config", "mcp/config.example.json"],
                              cwd=extracted, input=wire, text=True, capture_output=True,
                              check=True, timeout=10)
        replies = [json.loads(line) for line in proc.stdout.splitlines()]
        self.assertEqual([reply["id"] for reply in replies], [1, 2, 3])
        self.assertEqual(len(replies[1]["result"]["tools"]), 10)
        result = replies[2]["result"]
        self.assertFalse(result["isError"])
        health = json.loads(result["content"][0]["text"])
        self.assertTrue(health["mock"])
        self.assertTrue(health["readonly"])
