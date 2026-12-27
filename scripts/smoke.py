"""Black-box tests for the unpacked release executable."""

import os
from pathlib import Path
import subprocess
import tempfile


def run(binary, *args, env, data=b"", success=True):
    proc = subprocess.run([binary, *args], env=env, input=data, capture_output=True, timeout=20)
    if (proc.returncode == 0) != success:
        raise RuntimeError(f"unexpected exit status for {args[0]}: {proc.returncode}")
    return proc.stdout


def transfer(binary, env, destination, contents, *, text=False, denied=False):
    receiver = subprocess.Popen(
        [binary, "receive", "localhost:0", "sender", destination],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL if denied else None, env=env,
    )
    try:
        ready = receiver.stdout.readline()
        if not ready.startswith(b"Listening on port "):
            raise RuntimeError("receiver did not report its port")
        endpoint = f"localhost:{int(ready.split()[-1])}"
        if text:
            sender_env = env.copy()
            if denied:
                sender_env["LSET_SESSION_CODE"] = os.urandom(16).hex()
            run(binary, "send-text", endpoint, "sender", env=sender_env, data=contents,
                success=not denied)
        else:
            source = destination.with_name("multi chunk.bin")
            source.write_bytes(contents)
            run(binary, "send-file", endpoint, "sender", source, env=env)
        status = receiver.wait(timeout=20)
        if denied:
            if status == 0 or destination.exists():
                raise RuntimeError("receiver accepted a mismatched session")
        elif status != 0 or destination.read_bytes() != contents:
            raise RuntimeError("received bytes differ")
    finally:
        if receiver.poll() is None:
            receiver.kill()
        receiver.wait()
        receiver.stdout.close()


def smoke_test(binary: Path, version: str):
    env = os.environ.copy()
    env.pop("LSET_SESSION_CODE", None)
    if run(binary, "--version", env=env).strip() != f"localsend-easytier {version}".encode():
        raise RuntimeError("unexpected binary version")
    run(binary, "--help", env=env)
    run(binary, "self-test", env=env)
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory)
        run(binary, "receive", "localhost:0", "sender", path / "missing", env=env, success=False)
        env["LSET_SESSION_CODE"] = os.urandom(16).hex()
        contents = bytes(range(256)) * 600
        output = path / "received.bin"
        transfer(binary, env, output, contents)
        run(binary, "receive", "localhost:0", "sender", output, env=env, success=False)
        if output.read_bytes() != contents:
            raise RuntimeError("overwrote existing output")
        transfer(binary, env, path / "received.txt", "跨进程传输\n".encode(), text=True)
        transfer(binary, env, path / "denied", b"", text=True, denied=True)
    print(f"Passed unpacked CLI checks ({binary.stat().st_size} bytes): version, help, "
          "self-test, file, text, no overwrite, missing and mismatched sessions.")
