#!/usr/bin/env python3
"""Build the portable MCP bundle and collect an existing Release APK. Python 3.10+."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile
from xml.etree import ElementTree
import zipfile


ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
RELEASE_DIR = ROOT / "app/build/outputs/apk/release"
RELEASE_APK = RELEASE_DIR / "app-release.apk"
UNSIGNED_APK = RELEASE_DIR / "app-release-unsigned.apk"
STRINGS = ROOT / "app/src/main/res/values/strings.xml"
PLATFORMS = {"universal", "arm64-v8a", "armeabi-v7a", "armeabi", "x86", "x86_64", "riscv64"}
BUNDLE = "easytier-adb-mcp-skill.zip"
SUMS = "SHA256SUMS.txt"
SOURCE_DIRS = ("mcp", "skill", "docs/security")
SKIP_NAMES = {
    "__pycache__", "cache", "caches", "venv", "node_modules", "build", "dist",
    "tmp", "temp", "tests", "test_tmp", "test-temp", "test_temp", "test-tmp",
    "credentials.json", "secrets", "secrets.json",
}
SKIP_SUFFIXES = (".pyc", ".pyo", ".tmp", ".temp", ".env", ".log", ".pem", ".key",
                 ".jks", ".keystore", ".p12", ".pfx", "~")


def excluded(name: str) -> bool:
    name = name.lower()
    return (name.startswith((".", "tmp-", "tmp_", "pytest-", "test-tmp-", "test_tmp_"))
            or name in SKIP_NAMES or name.endswith(SKIP_SUFFIXES))


def checked(path: Path) -> os.stat_result:
    """Reject links in the leaf or any parent, including the docs/ ancestor."""
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or path.resolve(strict=True) != path:
        raise ValueError("symbolic links are not allowed in release paths")
    if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
        raise ValueError("release inputs must be regular files or directories")
    return info


def walk(directory: Path, *, sources: bool):
    if not stat.S_ISDIR(checked(directory).st_mode):
        raise ValueError("expected a release directory")
    for path in directory.iterdir():
        if sources and excluded(path.name):
            continue
        if "\\" in path.name or any(ord(c) < 32 for c in path.name):
            raise ValueError("unsafe release filename")
        if stat.S_ISDIR(checked(path).st_mode):
            yield from walk(path, sources=sources)
        else:
            yield path


def open_input(path: Path):
    before = checked(path)
    if not stat.S_ISREG(before.st_mode):
        raise ValueError("expected a regular file")
    stream = path.open("rb")
    if not os.path.samestat(before, os.fstat(stream.fileno())):
        stream.close()
        raise ValueError("release file changed while opening")
    return stream


def source_snapshot() -> dict[str, bytes]:
    # Validate and snapshot all small source files before creating any ZIP entries.
    paths = [ROOT / "README.md"]
    for directory in SOURCE_DIRS:
        paths.extend(walk(ROOT / directory, sources=True))
    files = {}
    for path in sorted(paths, key=lambda p: p.relative_to(ROOT).as_posix()):
        with open_input(path) as stream:
            files[path.relative_to(ROOT).as_posix()] = stream.read()
    if "mcp/config.example.json" not in files:
        raise ValueError("missing mcp/config.example.json")
    return files


def write_bundle(destination: Path, files: dict[str, bytes]) -> None:
    with zipfile.ZipFile(destination, "w") as archive:
        for name, data in files.items():
            entry = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3  # Unix
            entry.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def digest(path: Path) -> str:
    sha = hashlib.sha256()
    with open_input(path) as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(block)
    return sha.hexdigest()


def application_name() -> str:
    with open_input(STRINGS) as stream:
        label = ElementTree.parse(stream).findtext("string[@name='app_name']", "")
    name = "".join(label.split())
    if not re.fullmatch(r"\w[\w.-]*", name):
        raise ValueError("missing or unsafe app_name")
    return name


def apk_filename(apk: Path, name: str, staged: Path) -> str:
    # Split builds can have several entries with different ABIs in the same directory.
    metadata = apk.with_name("output-metadata.json")
    entry = {}
    if metadata.exists():
        with open_input(metadata) as stream:
            elements = json.load(stream).get("elements", [])
        entry = next((e for e in elements if e.get("outputFile") == apk.name), {})

    version = entry.get("versionName")
    if not version:
        with open_input(ROOT / "app/build.gradle.kts") as stream:
            match = re.search(r'^\s*versionName\s*=\s*"([^"]+)"', stream.read().decode(), re.M)
        version = match[1] if match else ""
    if not isinstance(version, str) or not re.fullmatch(r"\w[\w.+-]*", version):
        raise ValueError("missing or unsafe versionName")

    abi = next((f.get("value") for f in entry.get("filters", []) if f.get("filterType") == "ABI"), None)
    if not abi:
        # A standalone --apk may have no AGP metadata. Inspect its packaged native libraries.
        with zipfile.ZipFile(staged) as archive:
            abis = {path.split("/")[1] for path in archive.namelist()
                    if re.fullmatch(r"lib/[^/]+/[^/]+\.so", path)}
        abi = abis.pop() if len(abis) == 1 else "universal"
    if abi not in PLATFORMS:
        raise ValueError("unsupported ABI")
    return f"{name}-{version}-{abi}.apk"


def find_release_apk(since_ns: int = 0) -> Path | None:
    # A previous signed output can remain after an unsigned rebuild.
    for apk in (RELEASE_APK, UNSIGNED_APK):
        if apk.is_file() and apk.stat().st_mtime_ns >= since_ns:
            return apk
    return None


def package(apk: Path | None) -> None:
    files = source_snapshot()
    DIST.mkdir(exist_ok=True)
    # Include additional artifacts in the manifest, but never follow output links.
    artifacts = set(walk(DIST, sources=False)) - {DIST / SUMS}
    name = application_name() if STRINGS.exists() else None
    previous = {DIST / raw for raw in ("app-debug.apk", RELEASE_APK.name, UNSIGNED_APK.name)} & artifacts
    if name:
        previous.update(
            p for p in artifacts
            if p.parent == DIST and any(p.match(f"{name}-*-{abi}.apk") for abi in PLATFORMS)
        )
    with tempfile.TemporaryDirectory(dir=DIST) as staging:
        stage = Path(staging)
        write_bundle(stage / BUNDLE, files)
        outputs = {DIST / BUNDLE: stage / BUNDLE}
        filename = None
        try:
            source = open_input(apk) if apk is not None else None
        except FileNotFoundError:
            source = None
        if apk is not None and source is not None:
            staged = stage / "input.apk"
            with source, staged.open("wb") as target:
                shutil.copyfileobj(source, target)
            if not name:
                raise ValueError("missing Android application name resource")
            filename = apk_filename(apk, name, staged)
            outputs[DIST / filename] = staged
        lines = []
        for path in sorted((artifacts - previous) | outputs.keys(), key=lambda p: p.as_posix()):
            content = outputs.get(path, path)
            lines.append(f"{digest(content)}  {path.relative_to(ROOT).as_posix()}\n")
        (stage / SUMS).write_text("".join(lines), encoding="utf-8", newline="\n")

        for destination, temporary in outputs.items():
            temporary.replace(destination)
        for obsolete in previous - outputs.keys():
            obsolete.unlink()
        (stage / SUMS).replace(DIST / SUMS)
    print(f"APK: collected as {filename}" if filename else "APK: missing, skipped (ZIP-only release)")
    if filename and apk is not None and apk.name == UNSIGNED_APK.name:
        print("unsigned Release APK requires host signing and verification before installation")
    print(f"dist/{SUMS} ({len(files)} files in ZIP)")
    print("".join(lines), end="")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apk", type=Path,
                        help="override automatic Release APK selection with an existing APK")
    args = parser.parse_args()
    try:
        package(Path(os.path.abspath(args.apk.expanduser())) if args.apk else find_release_apk())
    except (OSError, ValueError, RuntimeError, ElementTree.ParseError, zipfile.BadZipFile) as error:
        print(f"Release failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
