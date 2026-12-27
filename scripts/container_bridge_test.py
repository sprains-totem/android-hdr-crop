"""Run a small real-IP LSET smoke matrix in an internal Docker bridge."""
import hashlib
import os
from pathlib import Path
import secrets
import select
import subprocess
import tempfile
import time

IMAGE = "alpine:3.20"


def docker(*args, input_data=None, check=True, timeout=30):
    result = subprocess.run(["docker", *map(str, args)], input=input_data,
                            text=True, capture_output=True,
                            timeout=timeout)
    if check and result.returncode:
        raise RuntimeError("docker operation failed")
    return result


def ready(process, prefix):
    poller = select.poll()
    poller.register(process.stdout, select.POLLIN)
    if not poller.poll(10000):
        raise RuntimeError("container process did not report readiness")
    line = process.stdout.readline().decode().strip()
    if not line.startswith(prefix):
        raise RuntimeError("unexpected container readiness")
    return int(line[len(prefix):])


def exec_receiver(container, address, sender, path):
    process = subprocess.Popen(
        ["docker", "exec", container, "/app/lset", "receive",
         f"{address}:0", sender, path], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    return process, ready(process, "Listening on port ")


def wait_log(container, prefix):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        output = docker("logs", container, check=False).stdout
        for line in output.splitlines():
            if line.startswith(prefix):
                return int(line[len(prefix):])
        time.sleep(0.1)
    raise RuntimeError("container did not report readiness")


def main(binary):
    binary = str(Path(binary).resolve())
    code = secrets.token_hex(24)
    octet = secrets.randbelow(200) + 20
    subnet = f"172.30.{octet}.0/24"
    ip_a, ip_b = f"172.30.{octet}.2", f"172.30.{octet}.3"
    suffix = secrets.token_hex(6)
    network = f"lset-bridge-{suffix}"
    name_a, name_b = f"lset-a-{suffix}", f"lset-b-{suffix}"
    processes = []
    with tempfile.TemporaryDirectory(prefix="lset-bridge-") as directory:
        source = Path(directory) / "bridge-source.bin"
        existing_source = Path(directory) / "existing.txt"
        payload = bytes((index * 29) & 255 for index in range(128 * 1024))
        source.write_bytes(payload)
        existing_source.write_text("keep", encoding="utf-8")
        try:
            docker("network", "create", "--internal", "--subnet", subnet, network)
            for name, address, home in ((name_a, ip_a, "/tmp/home-a"), (name_b, ip_b, "/tmp/home-b")):
                docker("run", "-d", "--name", name, "--network", network, "--ip", address,
                       "-v", f"{binary}:/app/lset:ro", "-e", f"LSET_SESSION_CODE={code}",
                       "-e", f"HOME={home}", IMAGE, "sleep", "300")
            docker("cp", source, f"{name_a}:/tmp/source.bin")

            receiver, tcp_port = exec_receiver(name_b, ip_b, "sender-a", "/tmp/output.bin")
            processes.append(receiver)
            discovery = subprocess.Popen(
                ["docker", "exec", name_b, "/app/lset", "discover", f"{ip_b}:0"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            )
            processes.append(discovery)
            discovery_port = ready(discovery, "Discovery listening on port ")
            docker("exec", name_a, "/app/lset", "announce", f"{ip_b}:{discovery_port}",
                   "node-a", tcp_port, ip_a)
            discovered = discovery.stdout.readline().decode().strip()
            if discovered != f"Discovered node-a on port {tcp_port}":
                raise RuntimeError("cross-container discovery failed")
            docker("exec", name_a, "/app/lset", "send-file", f"{ip_b}:{tcp_port}",
                   "sender-a", "/tmp/source.bin")
            if receiver.wait(timeout=10) != 0:
                raise RuntimeError("cross-container file receive failed")
            digest = docker("exec", name_b, "sha256sum", "/tmp/output.bin").stdout.split()[0]
            if digest != hashlib.sha256(payload).hexdigest():
                raise RuntimeError("cross-container digest mismatch")

            reverse, reverse_port = exec_receiver(name_a, ip_a, "sender-b", "/tmp/reverse.txt")
            processes.append(reverse)
            docker("exec", "-i", name_b, "/app/lset", "send-text", f"{ip_a}:{reverse_port}",
                   "sender-b", input_data="容器文本 😀\n")
            if reverse.wait(timeout=10) != 0:
                raise RuntimeError("cross-container reverse text failed")
            text = docker("exec", name_a, "cat", "/tmp/reverse.txt").stdout
            if text != "容器文本 😀\n":
                raise RuntimeError("cross-container text mismatch")

            denied, denied_port = exec_receiver(name_b, ip_b, "sender-a", "/tmp/denied.bin")
            processes.append(denied)
            docker("exec", "-i", name_a, "/app/lset", "send-text", f"{ip_b}:{denied_port}",
                   "other-sender", input_data="x", check=False)
            if denied.wait(timeout=10) == 0:
                raise RuntimeError("unauthorized container sender accepted")
            if docker("exec", name_b, "test", "!", "-e", "/tmp/denied.bin", check=False).returncode != 0:
                raise RuntimeError("unauthorized transfer left an output file")
            wrong, wrong_port = exec_receiver(name_b, ip_b, "sender-a", "/tmp/wrong.bin")
            processes.append(wrong)
            docker("exec", "-i", "-e", f"LSET_SESSION_CODE={secrets.token_hex(24)}", name_a,
                   "/app/lset", "send-text", f"{ip_b}:{wrong_port}", "sender-a",
                   input_data="x", check=False)
            if wrong.wait(timeout=10) == 0:
                raise RuntimeError("wrong container session accepted")
            if docker("exec", name_b, "test", "!", "-e", "/tmp/wrong.bin", check=False).returncode != 0:
                raise RuntimeError("wrong session left an output file")
            docker("cp", existing_source, f"{name_b}:/tmp/existing.txt")
            existing = docker("exec", name_b, "/app/lset", "receive", f"{ip_b}:0",
                              "sender-a", "/tmp/existing.txt", check=False)
            if existing.returncode == 0:
                raise RuntimeError("container receiver overwrote an existing file")
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                process.wait()
            docker("rm", "-f", name_a, name_b, check=False)
            docker("network", "rm", network, check=False)
    print("Passed isolated internal bridge discovery, bidirectional transfer, digest, and policy checks")


if __name__ == "__main__":
    import sys
    main(sys.argv[1])
