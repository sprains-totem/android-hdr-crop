"""Exercise packaging in a clean tree, independent of existing Android builds."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from scripts import package_release, verify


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
        debug = self.root / "app/build/outputs/apk/debug/app-debug.apk"
        debug.parent.mkdir(parents=True)
        debug.touch()  # Debug output must never be selected automatically.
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

    def test_release_selection_names_and_checksums(self):
        for name in ("app/build.gradle.kts", "app/src/main/res/values/strings.xml"):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, self.root / name)
        release = self.root / "app/build/outputs/apk/release"
        release.mkdir(parents=True)
        # Temporary ZIP fixtures exercise the collector only, never Android validation.
        for filename, abi in (("app-release-unsigned.apk", "universal"), ("app-release.apk", "x86")):
            with self.subTest(filename=filename):
                source = release / filename
                with zipfile.ZipFile(source, "w") as archive:
                    if abi == "x86":
                        archive.writestr("lib/x86/fixture.so", b"")
                bundle = self.package()
                apk = f"dist/EasyTierADB-0.1.0-{abi}.apk"
                self.assertEqual(list((self.root / "dist").glob("*.apk")), [self.root / apk])
                self.assertEqual((self.root / apk).read_bytes(), source.read_bytes())
                sums = (self.root / "dist/SHA256SUMS.txt").read_text(encoding="utf-8")
                self.assertEqual(sums, f"{hashlib.sha256(source.read_bytes()).hexdigest()}  {apk}\n"
                                       f"{hashlib.sha256(bundle).hexdigest()}  {BUNDLE}\n")

    def test_release_freshness_and_unsigned_report(self):
        signed = self.root / "app-release.apk"
        unsigned = self.root / "app-release-unsigned.apk"
        signed.touch()
        os.utime(signed, (1, 1))
        started = signed.stat().st_mtime_ns + 1
        with (patch.object(package_release, "RELEASE_APK", signed),
              patch.object(package_release, "UNSIGNED_APK", unsigned),
              patch.object(verify.subprocess, "run") as run,
              patch.object(verify, "check_release", return_value="artifacts")):
            with self.assertRaisesRegex(ValueError, "stale Release APK"):
                verify.package(started)
            run.assert_not_called()
            unsigned.touch()
            self.assertIn("unsigned", verify.package(started))
            self.assertEqual(run.call_args.args[0][-1], str(unsigned))
            self.assertIn("separate unsigned output", verify.package(0))
            self.assertEqual(run.call_args.args[0][-1], str(signed))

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
