"""Android project contracts that can also be checked without an SDK."""
from pathlib import Path
import re
import unittest
from xml.etree import ElementTree


ROOT = Path(__file__).resolve().parents[2]
MAIN = ROOT / "app/src/main"
ANDROID = "{http://schemas.android.com/apk/res/android}"


class AndroidProjectTests(unittest.TestCase):
    def test_sdk_and_compose(self):
        build = (ROOT / "app/build.gradle.kts").read_text(encoding="utf-8")
        for key, value in (("minSdk", 26), ("targetSdk", 35), ("compileSdk", 35), ("compose", "true")):
            self.assertRegex(build, rf"(?m)^\s*{key}\s*=\s*{value}\s*$")

    def test_manifest_security_and_launcher(self):
        manifest = ElementTree.parse(MAIN / "AndroidManifest.xml")
        app = manifest.find("application")
        self.assertEqual(app.get(ANDROID + "allowBackup"), "false")
        self.assertEqual(app.get(ANDROID + "usesCleartextTraffic"), "false")
        activity = app.find(f"activity[@{ANDROID}name='.MainActivity']")
        self.assertEqual(activity.get(ANDROID + "exported"), "true")
        filters = activity.findall("intent-filter")
        self.assertTrue(any(
            f.find(f"action[@{ANDROID}name='android.intent.action.MAIN']") is not None and
            f.find(f"category[@{ANDROID}name='android.intent.category.LAUNCHER']") is not None
            for f in filters
        ))

    def test_shizuku_provider_protection(self):
        manifest = ElementTree.parse(MAIN / "AndroidManifest.xml")
        permissions = {p.get(ANDROID + "name") for p in manifest.findall("uses-permission")}
        self.assertIn("moe.shizuku.manager.permission.API_V23", permissions)
        provider = manifest.find(f"application/provider[@{ANDROID}name='rikka.shizuku.ShizukuProvider']")
        self.assertEqual(provider.get(ANDROID + "authorities"), "${applicationId}.shizuku")
        self.assertEqual(provider.get(ANDROID + "permission"), "android.permission.INTERACT_ACROSS_USERS_FULL")

    def test_default_resources_resolve(self):
        defined, used = set(), set()
        for path in MAIN.rglob("*.xml"):
            root = ElementTree.parse(path).getroot()
            if path.parent.name == "values":
                defined.update((item.tag, item.get("name")) for item in root)
            elif path.parent.parent.name == "res" and "-" not in path.parent.name:
                defined.add((path.parent.name, path.stem))
            used.update(re.findall(r"@(string|style|color|drawable)/([\w.]+)", path.read_text(encoding="utf-8")))
        for path in (MAIN / "kotlin").rglob("*.kt"):
            used.update(re.findall(r"(?<![.\w])R\.(string|color|drawable)\.(\w+)", path.read_text(encoding="utf-8")))
        self.assertIn(("string", "app_name"), used)
        self.assertFalse(used - defined, used - defined)
