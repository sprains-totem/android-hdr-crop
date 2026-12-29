#!/usr/bin/env python3
"""Run the host checks, or also build and verify the Android release files."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import re
import subprocess
import sys
import time
import unittest
from xml.etree import ElementTree
import zipfile


ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "build/verification"
BUNDLE = "easytier-adb-mcp-skill.zip"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def python_tests(directory):
    suite = unittest.TestLoader().discover(str(ROOT / "tests" / directory))
    result = unittest.TextTestRunner().run(suite)
    require(result.testsRun and result.wasSuccessful() and not result.skipped,
            f"{result.testsRun} run, {len(result.failures)} failures, "
            f"{len(result.errors)} errors, {len(result.skipped)} skipped")
    return f"{result.testsRun} passed"


def gradle(release, offline):
    executable = shutil.which("gradle")
    cached = ROOT / "core/build/verification/gradle-8.10.2/bin/gradle"
    if not executable and cached.is_file():
        executable = str(cached)
    require(executable, "Gradle 8.10.2 is required")
    environment = os.environ.copy()
    cached_jdk = ROOT / "core/build/verification/jdk"
    if "JAVA_HOME" not in environment and cached_jdk.is_dir():
        environment["JAVA_HOME"] = str(cached_jdk)
    cached_home = ROOT / "app/build/verification/gradle-home"
    if "GRADLE_USER_HOME" not in environment and cached_home.is_dir():
        environment["GRADLE_USER_HOME"] = str(cached_home)
    command = [executable, "--console=plain", "--rerun-tasks", "--no-build-cache", ":core:test"]
    if offline:
        command.append("--offline")
    command.append(":verification:test")
    if release:
        command.extend([":app:testDebugUnitTest", ":app:testReleaseUnitTest", ":app:assembleRelease"])
    else:
        command.extend([":app:tasks", "--all"])
    print("gradle", *command[1:], flush=True)
    proc = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, errors="replace", timeout=1500, env=environment)
    if proc.returncode:
        # Signing failures can include private paths and aliases in Gradle's output.
        failed = re.findall(r"^> Task (:[\w:]+) FAILED$", proc.stdout, re.M)
        raise ValueError(" ".join([f"Gradle exited with {proc.returncode}", *failed]))
    if not release:
        for task in ("testDebugUnitTest", "testReleaseUnitTest", "assembleRelease"):
            require(re.search(rf"^{task}\s", proc.stdout, re.M), f"Missing Android task {task}")
    return " ".join(command[1:])


def junit_results(module, task, started):
    folder = ROOT / module / "build/test-results" / task
    reports = list(folder.glob("TEST-*.xml"))
    require(reports, f"No reports for :{module}:{task}")
    count = 0
    for path in reports:
        require(path.stat().st_mtime_ns >= started, f"Stale report {path.name}")
        suite = ElementTree.parse(path).getroot()
        size = int(suite.attrib["tests"])
        require(size > 0 and size == len(suite.findall("testcase")), f"Incomplete {path.name}")
        for key in ("errors", "failures", "skipped"):
            require(int(suite.attrib[key]) == 0, f"{key} in {path.name}")
        count += size
    return f"{count} passed in {len(reports)} suites"


def check_release(dist, source):
    apks = list(dist.glob("*.apk"))
    require(len(apks) == 1 and apks[0].match("*-*-*.apk"), "Expected one versioned APK")
    apk = apks[0]
    require(apk.read_bytes() == source.read_bytes(), "Packaged APK differs from Gradle output")
    with zipfile.ZipFile(apk) as archive:
        require({"AndroidManifest.xml", "classes.dex", "resources.arsc"} <= set(archive.namelist()),
                "Incomplete APK")
        require(archive.testzip() is None, "APK CRC mismatch")
    bundle = dist / BUNDLE
    with zipfile.ZipFile(bundle) as archive:
        require(archive.testzip() is None, "Bundle CRC mismatch")
        for name in ("mcp/server.py", "mcp/config.example.json", "skill/easytier-wireless-adb/SKILL.md"):
            require(archive.read(name) == (ROOT / name).read_bytes(), f"Bundle mismatch for {name}")
    lines = [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  dist/{p.name}"
             for p in sorted([apk, bundle])]
    require((dist / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines() == lines,
            "SHA256SUMS.txt must match this APK and ZIP exactly")
    return f"{apk.name}, {bundle.name}, SHA256SUMS.txt"


def package(started):
    from scripts import package_release

    apk = package_release.find_release_apk(started)
    require(apk is not None, "Missing or stale Release APK")
    subprocess.run([sys.executable, "scripts/package_release.py", "--apk", str(apk)],
                   cwd=ROOT, check=True, timeout=120)
    artifacts = check_release(ROOT / "dist", apk)
    if apk == package_release.UNSIGNED_APK:
        status = "unsigned, requires host signing and verification"
    else:
        status = "signature not verified"
        if package_release.UNSIGNED_APK.is_file():
            status += ", separate unsigned output not packaged"
    return f"{apk.name} ({status}) → {artifacts}"


def write_report(mode, rows):
    status = "PASS" if all(row["status"] == "PASS" for row in rows) else "FAIL"
    title = f"{mode} · {platform.system()} · Python {platform.python_version()}"
    summary = [f"## {status} — {title}", "", "| Check | Result | Details |", "|---|---|---|"]
    summary.extend(f"| {row['check']} | {row['status']} | {row['detail']} |" for row in rows)
    if mode == "host":
        summary.append("\nSDK-free JVM checks only. No Android APK built.")
    summary.append("\nMock ADB only. No device or live VPN tested.\n")
    markdown = "\n".join(summary)
    data = {"status": status, "mode": mode, "os": platform.system(), "python": platform.python_version(),
            "finished": datetime.now(timezone.utc).isoformat(), "checks": rows}
    (REPORT / "report.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    (REPORT / "report.md").write_text(markdown, encoding="utf-8")
    print(markdown)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as output:
            output.write(markdown)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Use cached Gradle dependencies only")
    parser.add_argument("--release", action="store_true", help="Require Android SDK, assemble and package Release APK")
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT))
    REPORT.mkdir(parents=True, exist_ok=True)
    rows = []

    def step(name, function, *params):
        print(f"Running {name}", flush=True)
        try:
            detail = function(*params)
        except Exception as error:
            rows.append({"check": name, "status": "FAIL", "detail": str(error)})
            raise
        rows.append({"check": name, "status": "PASS", "detail": detail})

    try:
        step("MCP", python_tests, "mcp")
        step("Android project and bundle", python_tests, "validation")
        started = time.time_ns()
        step("Gradle", gradle, args.release, args.offline)
        step("Core", junit_results, "core", "test", started)
        step("App JVM tests", junit_results, "verification", "test", started)
        if args.release:
            step("Android Debug unit tests", junit_results, "app", "testDebugUnitTest", started)
            step("Android Release unit tests", junit_results, "app", "testReleaseUnitTest", started)
            step("Release package", package, started)
    except Exception:
        return 1
    finally:
        write_report("release" if args.release else "host", rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
