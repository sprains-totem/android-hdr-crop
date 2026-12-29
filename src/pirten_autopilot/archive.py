"""Create and verify portable snapshots, optionally pruning receipted files."""

import gzip
import hashlib
import json
import os
import tarfile
import tempfile
import threading
from uuid import uuid4

from .audit import audit, matches
from .config import argv, disjoint, path
from .runner import launch
from .scheduler import atomic_write


def digest(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def checksum(file):
    with file.open("rb") as stream:
        return digest(stream)


def snapshot(root):
    def walk(folder):
        for item in sorted(folder.iterdir()):
            if (item.name in {".tmp", "tmp", "lock", ".lock", "thread-writer-locks"}
                    or item.name.endswith((".lock", ".lck"))):
                continue
            if item.is_symlink() or not (item.is_dir() or item.is_file()):
                raise ValueError("nonregular archive source")
            if item.is_dir():
                yield from walk(item)
            else:
                yield item
    return walk(root)


def verify_archive(file, expected, sha):
    if checksum(file) != sha:
        raise ValueError("archive checksum mismatch")
    # Consume the trailer too. Tar readers may stop before the gzip CRC.
    with gzip.open(file) as stream:
        while stream.read(1024 * 1024):
            pass
    seen = {}
    with tarfile.open(file, "r:gz") as tar:
        for item in tar:
            if not item.isfile() or item.name in seen or item.name not in expected:
                raise ValueError("unexpected archive entry")
            with tar.extractfile(item) as stream:
                seen[item.name] = digest(stream)
    if expected != seen:
        raise ValueError("snapshot content mismatch")


def _index(output, entry):
    lock = path(output / ".index.lock")
    with lock.open("x"):
        pass
    try:
        manifest = path(output / "MANIFEST.json")
        data = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else []
        data.append(entry)
        text = "# Snapshots\n\n" + "".join(
            f"- {e['archive']}  {e['sha256']}  verified upload = {e['verified']}\n"
            for e in data)
        atomic_write(manifest, json.dumps(data, indent=2) + "\n")
        atomic_write(output / "INDEX.md", text)
    finally:
        lock.unlink()


def archive(state_dir, logs, output, upload=None, prune=False, timeout=1800):
    state_dir, logs, output = map(path, (state_dir, logs, output))
    disjoint(state_dir, logs, output)
    if prune and not upload:
        raise ValueError("pruning requires verified upload")
    if upload is not None:
        upload = argv(upload)
        if not any("{archive}" in s for s in upload):
            raise ValueError("missing archive argument")
    sources = {prefix + "/" + file.relative_to(root).as_posix(): file
               for prefix, root in (("state", state_dir), ("logs", logs))
               for file in snapshot(root)}
    expected = {key: checksum(path(file)) for key, file in sources.items()}
    if not sources or any(any(matches(key)) for key in sources) or audit(sources.values()):
        raise ValueError("empty or unsafe snapshot")
    output.mkdir(parents=True, exist_ok=True)
    target = output / ("snapshot-" + uuid4().hex + ".tar.gz")
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        file = path(tmp) / "snapshot.tar.gz"
        with tarfile.open(file, "w:gz", dereference=True) as tar:
            for key, source in sources.items():
                info = tar.gettarinfo(str(source), key)
                info.uid = info.gid = 0
                info.uname = info.gname = ""
                with source.open("rb") as stream:
                    tar.addfile(info, stream)
        sha = checksum(file)
        verify_archive(file, expected, sha)
        os.replace(file, target)
    verified = False
    if upload:
        args = [arg.replace("{archive}", str(target)).replace("{sha256}", sha) for arg in upload]
        code, out, _ = launch(args, output, timeout, threading.Event())
        if code:
            raise ValueError("upload failed")
        receipt = json.loads(out)
        if not isinstance(receipt, dict) or receipt.get("sha256") != sha:
            raise ValueError("upload receipt mismatch")
        verify_archive(path(target), expected, sha)
        verified = True
    entry = {"archive": target.name, "sha256": sha, "verified": verified}
    _index(output, entry)
    if prune and verified:
        if any(checksum(path(file)) != expected[key] for key, file in sources.items()):
            raise ValueError("snapshot changed during upload")
        for file in sources.values():
            path(file).unlink()
    return entry
