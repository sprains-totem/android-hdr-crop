"""Verify and package the arm64-v8a Android release built by Gradle."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import zipfile


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "android/app"
RELEASE = APP / "build/outputs/apk/release"
LIBRARY = "lib/arm64-v8a/liblocalsend_easytier_core.so"
ARCHIVE = "localsend-easytier-0.1.0-android-arm64-v8a.apk"


def build_tool(name):
    home = os.environ.get("ANDROID_HOME")
    if home:
        tool = shutil.which(name, path=str(Path(home) / "build-tools/35.0.0"))
        if tool:
            return tool
    return shutil.which(name)


def verify(apk):
    with zipfile.ZipFile(apk) as package:
        if package.testzip() is not None:
            raise ValueError("APK failed ZIP integrity check")
        if package.namelist().count(LIBRARY) != 1 or not package.getinfo(LIBRARY).file_size:
            raise ValueError(f"Expected one non-empty {LIBRARY}")
        staged = APP / "src/main/jniLibs" / LIBRARY.removeprefix("lib/")
        if staged.is_file() and package.read(LIBRARY) != staged.read_bytes():
            raise ValueError("Packaged Rust library differs from the staged build")

    for name, args in (("zipalign", ["-c", "4"]), ("aapt2", ["dump", "badging"])):
        tool = build_tool(name)
        if tool:
            subprocess.run([tool, *args, str(apk)], check=True, stdout=subprocess.DEVNULL)
            print(f"{name} passed")
        else:
            print(f"{name} unavailable, skipped")


def package():
    apk = RELEASE / "app-release.apk"
    if not apk.is_file():
        apk = RELEASE / "app-release-unsigned.apk"
    if not apk.is_file():
        raise FileNotFoundError("No release APK found. Run :app:assembleRelease first.")
    verify(apk)

    dest = ROOT / "dist" / ARCHIVE
    dest.parent.mkdir(exist_ok=True)
    shutil.copyfile(apk, dest)
    digest = hashlib.sha256(dest.read_bytes()).hexdigest()
    dest.with_suffix(".apk.sha256").write_bytes(f"{digest}  {ARCHIVE}\n".encode("ascii"))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            print(f"archive={ARCHIVE}", file=output)
    print(f"{apk.name} -> dist/{ARCHIVE}")


if __name__ == "__main__":
    try:
        package()
    except (OSError, ValueError, zipfile.BadZipFile, subprocess.CalledProcessError) as error:
        raise SystemExit(f"Android packaging failed: {error}") from None
