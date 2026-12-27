"""Run isolated CLI nodes through discovery, text, file, and digest checks."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def read_line(process):
    line = process.stdout.readline()
    if not line:
        raise RuntimeError("node exited before reporting readiness")
    return line.decode("utf-8").strip()


def port(line, prefix):
    if not line.startswith(prefix):
        raise RuntimeError("unexpected readiness output")
    return int(line.removeprefix(prefix))


def run(binary, *args, env, data=None):
    result = subprocess.run([binary, *args], input=data, env=env, capture_output=True, timeout=20)
    if result.returncode:
        raise RuntimeError(f"command failed: {args[0]}")
    return result.stdout.decode("utf-8")


def main(binary):
    binary = str(Path(binary).resolve())
    with tempfile.TemporaryDirectory(prefix="lset-integration-") as root:
        root = Path(root)
        node_a = root / "node-a"
        node_b = root / "node-b"
        node_a.mkdir()
        node_b.mkdir()
        secret = os.urandom(24).hex()
        env_a = os.environ.copy()
        env_b = os.environ.copy()
        env_a.update(HOME=str(node_a), LSET_SESSION_CODE=secret)
        env_b.update(HOME=str(node_b), LSET_SESSION_CODE=secret)

        discovery = subprocess.Popen(
            [binary, "discover", "localhost:0"], stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env=env_b,
        )
        receiver = None
        try:
            discovery_port = port(read_line(discovery), "Discovery listening on port ")
            output = node_b / "file.bin"
            receiver = subprocess.Popen(
                [binary, "receive", "localhost:0", "node-a", str(output)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env_b,
            )
            tcp_port = port(read_line(receiver), "Listening on port ")
            run(binary, "announce", f"localhost:{discovery_port}", "node-a", str(tcp_port), env=env_a)
            discovered = read_line(discovery)
            if not discovered.startswith("Discovered node-a at ") or not discovered.endswith(f":{tcp_port}"):
                raise RuntimeError("discovery did not return node-a endpoint")
            discovery.wait(timeout=5)

            source = node_a / "payload.bin"
            payload = bytes(range(256)) * 4097
            source.write_bytes(payload)
            run(binary, "send-file", f"localhost:{tcp_port}", "node-a", str(source), env=env_a)
            if receiver.wait(timeout=20) != 0 or output.read_bytes() != payload:
                raise RuntimeError("file transfer or byte comparison failed")
            if hashlib.sha256(source.read_bytes()).digest() != hashlib.sha256(output.read_bytes()).digest():
                raise RuntimeError("file SHA-256 comparison failed")

            text_output = node_b / "message.txt"
            receiver = subprocess.Popen(
                [binary, "receive", "localhost:0", "node-a", str(text_output)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env_b,
            )
            tcp_port = port(read_line(receiver), "Listening on port ")
            message = "isolated node text ✓\n".encode()
            run(binary, "send-text", f"localhost:{tcp_port}", "node-a", env=env_a, data=message)
            if receiver.wait(timeout=20) != 0 or text_output.read_bytes() != message:
                raise RuntimeError("text transfer failed")
            if hashlib.sha256(message).digest() != hashlib.sha256(text_output.read_bytes()).digest():
                raise RuntimeError("text SHA-256 comparison failed")
        finally:
            for process in (receiver, discovery):
                if process is not None and process.poll() is None:
                    process.kill()
                if process is not None:
                    process.wait()
        print("Passed isolated two-node discovery, file/text transfer, and SHA-256 checks")


if __name__ == "__main__":
    main(sys.argv[1])
