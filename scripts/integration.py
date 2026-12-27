"""Cross-platform black-box coverage for the LSET v1 CLI.

All names, ports, codes, and paths are generated at runtime.  ``--bind-host``
and ``--peer-host`` let the same test run on loopback or on two addresses in an
isolated bridge network.
"""
import argparse
import concurrent.futures
import hashlib
import os
from pathlib import Path
import socket
import struct
import subprocess
import threading
import time
import tempfile

MAGIC = b"LSET"
DISCOVERY = b"LSET-DISCOVERY-V1\0"
MAX_BYTES = 64 * 1024 * 1024
HELLO, CHALLENGE, OFFER, DATA, COMPLETE = 1, 2, 3, 4, 5


def endpoint(host, port):
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def runtime_env(home, code=None):
    names = ("PATH", "SystemRoot", "TEMP", "TMP", "TMPDIR")
    env = {name: os.environ[name] for name in names if name in os.environ}
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)
    if code is not None:
        env["LSET_SESSION_CODE"] = code
    return env


def run(binary, *args, env, data=None, success=True, timeout=12):
    result = subprocess.run([binary, *map(str, args)], input=data, env=env,
                            capture_output=True, timeout=timeout)
    if (result.returncode == 0) != success:
        detail = result.stderr.decode("utf-8", "replace").strip().replace("\n", " ")[:240]
        raise RuntimeError(f"unexpected status for {args[0]}: {detail}")
    return result.stdout


def line(process, prefix):
    value = process.stdout.readline().decode("utf-8").strip()
    if not value.startswith(prefix):
        raise RuntimeError("process did not report readiness")
    return int(value[len(prefix):])


def stop(process):
    if process and process.poll() is None:
        process.kill()
    if process:
        process.wait()
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream:
                stream.close()


def receiver(binary, host, sender, destination, env):
    process = subprocess.Popen(
        [binary, "receive", endpoint(host, 0), sender, str(destination)],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env,
    )
    try:
        return process, line(process, "Listening on port ")
    except Exception:
        stop(process)
        raise


def transfer(binary, listen_host, target_host, sender, destination, payload, receiver_env,
             sender_env=None, text=False):
    sender_env = sender_env or receiver_env
    process, port = receiver(binary, listen_host, sender, destination, receiver_env)
    try:
        if text:
            run(binary, "send-text", endpoint(target_host, port), sender, env=sender_env, data=payload)
        else:
            source = Path(sender_env["HOME"]) / f"source {destination.name} 文件😀.bin"
            source.write_bytes(payload)
            run(binary, "send-file", endpoint(target_host, port), sender, source, env=sender_env)
        if process.wait(timeout=20) != 0 or destination.read_bytes() != payload:
            raise RuntimeError("transfer bytes differ")
    finally:
        stop(process)


def frame(kind, payload):
    return MAGIC + bytes((1, kind)) + struct.pack(">I", len(payload)) + payload


def read_frame(sock):
    header = read_exact(sock, 10)
    if header[:4] != MAGIC or header[4] != 1:
        raise RuntimeError("bad frame fixture")
    size = struct.unpack(">I", header[6:])[0]
    return header[5], read_exact(sock, size)


def read_exact(sock, size):
    data = bytearray()
    while len(data) < size:
        part = sock.recv(size - len(data))
        if not part:
            raise RuntimeError("truncated frame")
        data.extend(part)
    return bytes(data)


def field(value):
    value = value if isinstance(value, bytes) else value.encode()
    return struct.pack(">H", len(value)) + value


def auth(code, sender, client, server=None):
    values = [value.encode() if isinstance(value, str) else value
              for value in (code, sender, client)]
    if server is not None:
        values.append(server.encode() if isinstance(server, str) else server)
    body = b"LSET-AUTH-v1" + b"".join(
        struct.pack(">I", len(value)) + value for value in values
    )
    return hashlib.sha256(body).digest()


def raw_handshake(host, port, code, sender):
    sock = socket.create_connection((host, port), timeout=4)
    client = os.urandom(32)
    hello = field(sender) + client + auth(code, sender, client)
    sock.sendall(frame(HELLO, hello))
    kind, challenge = read_frame(sock)
    if kind != CHALLENGE or len(challenge) != 64:
        raise RuntimeError("authentication challenge failed")
    server = challenge[:32]
    if challenge[32:] != auth(code, sender, client, server):
        raise RuntimeError("authentication golden check failed")
    return sock


def offer(name, size, digest):
    return bytes((2,)) + field(name) + field("application/octet-stream") + struct.pack(">Q", size) + digest


def raw_failure(binary, listen_host, target_host, sender, code, destination, kind):
    process, port = receiver(binary, listen_host, sender, destination, runtime_env(destination.parent, code))
    try:
        sock = raw_handshake(target_host, port, code, sender)
        if kind == "limit":
            sock.sendall(frame(OFFER, offer("x", MAX_BYTES + 1, bytes(32))))
        elif kind == "truncate":
            sock.sendall(frame(OFFER, offer("x", 8, hashlib.sha256(b"original").digest())))
            sock.sendall(frame(DATA, b"short"))
        elif kind == "flip":
            original = b"payload integrity fixture"
            changed = bytes((original[0] ^ 1,)) + original[1:]
            sock.sendall(frame(OFFER, offer("x", len(original), hashlib.sha256(original).digest())))
            sock.sendall(frame(DATA, changed) + frame(COMPLETE, b""))
        elif kind == "unsafe":
            sock.sendall(frame(OFFER, offer("../escape", 1, hashlib.sha256(b"x").digest())))
        else:
            raise RuntimeError("unknown failure fixture")
        sock.close()
        if process.wait(timeout=8) == 0 or destination.exists():
            raise RuntimeError(f"failure fixture accepted: {kind}")
    finally:
        stop(process)


def discovery(binary, bind_host, peer_host, env):
    process = subprocess.Popen(
        [binary, "discover", endpoint(bind_host, 0)], stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, env=env,
    )
    try:
        port = line(process, "Discovery listening on port ")
        target = (peer_host, port)
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        for packet in (b"wrong", DISCOVERY + b"broken", DISCOVERY + b"node:0", b"x" * 2048):
            udp.sendto(packet, target)
        tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        tcp.bind((peer_host, 0))
        tcp_port = tcp.getsockname()[1]
        tcp.close()
        node = "synthetic-node"
        announce_args = ["announce", endpoint(peer_host, port), node, tcp_port]
        try:
            socket.inet_pton(socket.AF_INET, peer_host)
            announce_args.append(peer_host)
        except OSError:
            pass
        run(binary, *announce_args, env=env)
        if process.stdout.readline().decode().strip() != f"Discovered {node} on port {tcp_port}":
            raise RuntimeError("discovery did not ignore malformed packets")
        udp.close()
    finally:
        stop(process)


def golden_vectors():
    assert frame(OFFER, b"\xaa\0") == b"LSET\1\3\0\0\0\2\xaa\0"
    code, sender = b"fixture-code", "fixture-sender"
    client, server = bytes(range(32)), bytes(range(32, 64))
    assert auth(code, sender, client, server).hex() == (
        "823954c545bb70bbf2967f079f6f74c001c19c012e96a2be7e23be095233606c"
    )


def timeout_probe(binary, host, env):
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind((host, 0)); listener.listen(1)
    port = listener.getsockname()[1]
    def blackhole():
        try:
            peer, _ = listener.accept(); time.sleep(4); peer.close()
        except OSError:
            pass
    thread = threading.Thread(target=blackhole, daemon=True); thread.start()
    process = subprocess.Popen([binary, "send-text", endpoint(host, port), "sender-a"],
                               stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, env=env)
    try:
        try:
            process.communicate(b"timeout fixture", timeout=2)
        except subprocess.TimeoutExpired:
            process.kill(); process.wait()
        else:
            raise RuntimeError("blackhole connection did not exercise timeout")
    finally:
        stop(process)
        listener.close()
        thread.join(timeout=1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("binary")
    parser.add_argument("--bind-host", default="localhost")
    parser.add_argument("--peer-host")
    parser.add_argument("--mode", choices=("loopback", "bridge"), default="loopback")
    args = parser.parse_args()
    bind_host = "127.0.0.1" if args.bind_host == "localhost" else args.bind_host
    peer = args.peer_host or bind_host
    if peer == "localhost":
        peer = "127.0.0.1"
    if args.mode == "bridge" and not args.peer_host:
        raise SystemExit("bridge mode requires --peer-host")
    binary = str(Path(args.binary).resolve())
    golden_vectors()
    progress = lambda label: print(f"[integration] {label}", flush=True)
    with tempfile.TemporaryDirectory(prefix="lset-suite-") as root_name:
        root = Path(root_name)
        a, b = root / "node-a", root / "node-b"
        a.mkdir(); b.mkdir()
        code = os.urandom(24).hex()
        env_a, env_b = runtime_env(a, code), runtime_env(b, code)
        progress("discovery and malformed UDP packets")
        discovery(binary, bind_host, peer, env_b)
        progress("empty file")
        transfer(binary, bind_host, peer, "sender-a", b / "empty 空😀.bin", b"", env_b, env_a)
        progress("UTF-8 text")
        transfer(binary, bind_host, peer, "sender-a", b / "text.txt", "中文 emoji 😀\n".encode(), env_b, env_a, text=True)
        payload = bytes((index * 17) & 255 for index in range(2 * 1024 * 1024))
        progress("multi-chunk binary")
        transfer(binary, bind_host, peer, "sender-a", b / "multi chunk 文件.bin", payload, env_b, env_a)
        progress("reverse direction")
        transfer(binary, peer, bind_host, "sender-b", a / "back 空😀.bin", payload[:8193], env_a, env_b)
        progress("continuous rounds")
        for index in range(3):
            transfer(binary, bind_host, peer, "sender-a", b / f"round-{index}.txt", f"轮次 {index} 😀".encode(), env_b, env_a, text=True)
        progress("concurrent connections")
        jobs = []
        for index in range(3):
            jobs.append((b / f"parallel-{index}.bin", bytes([index]) * 70000))
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            futures = [pool.submit(transfer, binary, bind_host, peer, "sender-a", path, data, env_b, env_a)
                       for path, data in jobs]
            for future in futures:
                future.result()
        progress("path and listener policy")
        existing = b / "existing.bin"; existing.write_bytes(b"keep")
        run(binary, "receive", endpoint(bind_host, 0), "sender-a", existing, env=env_b, success=False)
        run(binary, "receive", "0.0.0.0:0", "sender-a", b / "wildcard", env=env_b, success=False)
        progress("session code bounds")
        for bad in (None, "x" * 7, "x" * 257):
            bad_env = runtime_env(a, bad)
            if bad is None:
                bad_env.pop("LSET_SESSION_CODE", None)
            run(binary, "send-text", endpoint(peer, 1), "sender-a", env=bad_env, data=b"x", success=False)
        progress("connection timeout")
        timeout_probe(binary, peer, env_a)
        progress("sender authorization")
        transfer_dest = b / "denied.bin"
        for sender, sender_code in (("other-sender", code), ("sender-a", os.urandom(24).hex())):
            process, port = receiver(binary, bind_host, "sender-a", transfer_dest, env_b)
            try:
                run(binary, "send-text", endpoint(peer, port), sender, env=runtime_env(a, sender_code), data=b"x", success=False)
                if process.wait(timeout=8) == 0 or transfer_dest.exists():
                    raise RuntimeError("unauthorized transfer accepted")
            finally:
                stop(process)
        progress("fault injection")
        raw_failure(binary, bind_host, peer, "sender-a", code, b / "limit.bin", "limit")
        raw_failure(binary, bind_host, peer, "sender-a", code, b / "truncate.bin", "truncate")
        raw_failure(binary, bind_host, peer, "sender-a", code, b / "flip.bin", "flip")
        raw_failure(binary, bind_host, peer, "sender-a", code, b / "unsafe.bin", "unsafe")
    print("Passed LSET cross-platform discovery, matrix, concurrency, bounds, and fault checks")


if __name__ == "__main__":
    main()
