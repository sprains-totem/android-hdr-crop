"""Package native release builds, then test the exact archive before upload."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from smoke import smoke_test


APP = "localsend-easytier"
TARGETS = {
    "linux-x86_64": ("x86_64-unknown-linux-musl",),
    "macos-universal": ("aarch64-apple-darwin", "x86_64-apple-darwin"),
    "windows-x86_64": ("x86_64-pc-windows-msvc",),
}


def stage_binary(platform, target_dir, dest):
    inputs = [target_dir / triple / "release" / dest.name for triple in TARGETS[platform]]
    if platform == "macos-universal":
        subprocess.run(["lipo", "-create", *inputs, "-output", dest], check=True)
        archs = subprocess.check_output(["lipo", "-archs", dest], text=True).split()
        if set(archs) != {"x86_64", "arm64"}:
            raise RuntimeError("expected a universal Mach-O with Intel and ARM slices")
    else:
        shutil.copyfile(inputs[0], dest)
    dest.chmod(0o755)


def package(platform):
    metadata = json.loads(subprocess.check_output(
        ["cargo", "metadata", "--locked", "--format-version", "1", "--no-deps"]
    ))
    version = metadata["packages"][0]["version"]
    stem = f"{APP}-{version}-{platform}"
    windows = platform == "windows-x86_64"
    executable = APP + (".exe" if windows else "")
    archive_format = "zip" if windows else "gztar"
    dist = Path("dist").resolve()
    dist.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        stage = work / stem
        stage.mkdir()
        stage_binary(platform, Path(metadata["target_directory"]), stage / executable)
        for name in ("README.md", "LICENSE"):
            shutil.copyfile(name, stage / name)
        archive = Path(shutil.make_archive(str(dist / stem), archive_format, work, stem))
        extracted = work / "unpacked"
        shutil.unpack_archive(archive, extracted)
        binary = extracted / stem / executable
        smoke_test(binary, version)
        binary_size = binary.stat().st_size

    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    line = f"{digest}  {archive.name}"
    Path(str(archive) + ".sha256").write_bytes((line + "\n").encode("ascii"))
    print(f"{archive.stat().st_size} bytes, SHA-256: {line}")
    if "GITHUB_STEP_SUMMARY" in os.environ:
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            print(f"### {archive.name}\n\nVerified `{executable}` ({binary_size} bytes). "
                  f"Archive size is {archive.stat().st_size} bytes.\n\nSHA-256 `{digest}`", file=summary)
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            print(f"archive={archive.name}", file=output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("platform", choices=TARGETS)
    package(parser.parse_args().platform)
