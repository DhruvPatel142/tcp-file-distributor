#!/usr/bin/env python3
"""Local integration matrix for Case 2 Enhanced using original files from dataset.zip."""
import csv
import hashlib
import os
import pathlib
import re
import shutil
import socket
import subprocess
import tempfile
import time

PROJECT = pathlib.Path(__file__).resolve().parent.parent
SERVER = PROJECT / "Part2_Case2_Enhanced" / "server"
CLIENT = PROJECT / "Part2_Case2_Enhanced" / "client"
DATASET = PROJECT / "raw-img"
RESULTS = PROJECT / "tests"
PROBABILITIES = ("0.0", "0.05", "0.10", "0.20")
CONNECTIONS = (1, 2, 4, 8)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def verify(source, target):
    expected = {p.name: (p.stat().st_size, digest(p)) for p in source.iterdir() if p.is_file()}
    actual = {p.name: (p.stat().st_size, digest(p)) for p in target.iterdir() if p.is_file()}
    return expected == actual


def run_case(root, topic, probability, connections, log_path):
    port = free_port()
    with log_path.open("w", encoding="utf-8") as log:
        server = subprocess.Popen(
            [str(SERVER), str(port), str(root), probability],
            cwd=PROJECT, stdout=log, stderr=subprocess.STDOUT, text=True
        )
        try:
            time.sleep(0.08)
            with tempfile.TemporaryDirectory(prefix="c2e-output-") as out:
                started = time.monotonic()
                result = subprocess.run(
                    [str(CLIENT), "127.0.0.1", str(port), topic, out, str(connections)],
                    cwd=PROJECT, capture_output=True, text=True, timeout=300
                )
                elapsed = time.monotonic() - started
                target = pathlib.Path(out) / topic
                verified = result.returncode == 0 and verify(root / topic, target)
                if result.returncode:
                    print(result.stdout[-1500:])
                    print(result.stderr[-1500:])
                if not verified:
                    source_names = {p.name for p in (root / topic).iterdir() if p.is_file()}
                    target_names = {p.name for p in target.iterdir() if p.is_file()} if target.exists() else set()
                    bad = [n for n in sorted(source_names & target_names) if digest(root / topic / n) != digest(target / n)]
                    details=[]
                    for n in bad[:5]:
                        x=(root/topic/n).read_bytes(); y=(target/n).read_bytes(); off=next((i for i,(a,b) in enumerate(zip(x,y)) if a!=b),min(len(x),len(y)))
                        details.append((n,len(x),len(y),off,x[off:off+16].hex(),y[off:off+16].hex()))
                    print(f"VERIFY DEBUG: rc={result.returncode} missing={sorted(source_names-target_names)[:5]} extra={sorted(target_names-source_names)[:5]} details={details}")
                    raise RuntimeError(f"integrity/transfer failed: p={probability} connections={connections}")
                match = re.search(r"RESULT .*?total_file_bytes_received=(\d+) useful_bytes=(\d+) redundant_bytes=(\d+) checkpoints=(\d+) checkpoint_overhead_bytes=(\d+) retries=(\d+) reconnects=(\d+)", result.stdout)
                if not match:
                    raise RuntimeError("client result metrics missing")
                received, useful, redundant, checkpoints, checkpoint_overhead, retries, reconnects = map(int, match.groups())
                if received < useful or redundant != received-useful or checkpoint_overhead != checkpoints*44:
                    raise RuntimeError("client byte/checkpoint accounting is inconsistent")
                log.flush()
                content = log_path.read_text(encoding="utf-8", errors="replace")
                failures = len(re.findall(r"^FAULT_INJECTED ", content, re.M))
                cfg = re.search(r"failure_probability=([0-9.]+) check_interval_bytes=(\d+)", content)
                if not cfg or abs(float(cfg.group(1)) - float(probability)) > 1e-9 or int(cfg.group(2)) != 65536:
                    raise RuntimeError("server config did not match requested probability/interval")
                return {
                    "probability": probability, "connections": connections,
                    "actual_injected_failures": failures, "client_retries": retries,
                    "client_reconnects": reconnects, "total_file_bytes_received": received,
                    "useful_bytes": useful, "redundant_bytes": redundant,
                    "checkpoints": checkpoints, "checkpoint_overhead_bytes": checkpoint_overhead,
                    "elapsed_seconds": f"{elapsed:.6f}", "byte_for_byte_verified": "yes",
                    "server_log": str(log_path.relative_to(PROJECT)),
                }
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)



def recv_exact(sock, n):
    chunks = bytearray()
    while len(chunks) < n:
        block = sock.recv(n - len(chunks))
        if not block:
            raise RuntimeError("unexpected TCP close during protocol validation")
        chunks.extend(block)
    return bytes(chunks)


def send_frame(sock, kind, tx, payload=b""):
    sock.sendall(kind.encode("ascii").ljust(16, b"\0") + tx.to_bytes(8, "big") + len(payload).to_bytes(4, "big") + payload)


def recv_frame(sock):
    header = recv_exact(sock, 28)
    kind = header[:16].split(b"\0", 1)[0].decode("ascii")
    tx = int.from_bytes(header[16:24], "big")
    length = int.from_bytes(header[24:28], "big")
    return kind, tx, recv_exact(sock, length)


def protocol_validation(root, logs):
    port = free_port()
    log_path = logs / "protocol_validation.log"
    log_handle = log_path.open("w", encoding="utf-8")
    server = subprocess.Popen([str(SERVER), str(port), str(root), "0.0"], cwd=PROJECT,
                              stdout=log_handle, stderr=subprocess.STDOUT)
    try:
        time.sleep(0.08)
        control = socket.create_connection(("127.0.0.1", port), timeout=5)
        control.settimeout(5)
        send_frame(control, "GET", 41, b"probe")
        kind, tx, payload = recv_frame(control)
        if kind != "SESSION" or tx != 41 or len(payload) != 8:
            raise RuntimeError("bad SESSION response")
        sid, count = int.from_bytes(payload[:4], "big"), int.from_bytes(payload[4:], "big")
        for i in range(count):
            kind, tx, payload = recv_frame(control)
            if kind != "FILELIST_ENTRY" or int.from_bytes(payload[:4], "big") != i:
                raise RuntimeError("bad FILELIST_ENTRY order")
        if recv_frame(control)[:2] != ("FILELIST_END", 41):
            raise RuntimeError("missing FILELIST_END")
        control.close()

        def request(payload, tx):
            worker = socket.create_connection(("127.0.0.1", port), timeout=5)
            worker.settimeout(5)
            send_frame(worker, "FILE_REQUEST", tx, payload)
            response = recv_frame(worker)
            return worker, response

        worker, response = request((sid + 1).to_bytes(4, "big") + bytes(12), 42)
        if response[0] != "ERROR": raise RuntimeError("invalid session was accepted")
        worker.close()
        worker, response = request(sid.to_bytes(4, "big") + (0).to_bytes(4, "big") + (1).to_bytes(8, "big"), 43)
        if response[0] != "ERROR": raise RuntimeError("invalid offset was accepted")
        worker.close()
        worker1, response = request(sid.to_bytes(4, "big") + bytes(4) + bytes(8), 44)
        if response[0] != "FILE": raise RuntimeError("valid first assignment was refused")
        worker2, duplicate = request(sid.to_bytes(4, "big") + bytes(4) + bytes(8), 45)
        if duplicate[0] != "ERROR": raise RuntimeError("duplicate in-progress assignment was accepted")
        worker2.close(); worker1.close(); time.sleep(0.15)
        done = socket.create_connection(("127.0.0.1", port), timeout=5)
        send_frame(done, "SESSION_DONE", 46, sid.to_bytes(4, "big")); done.close()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            log_handle.flush()
            if f"SESSION_DONE session={sid}" in log_path.read_text(encoding="utf-8", errors="replace"):
                break
            time.sleep(0.03)
        else:
            raise RuntimeError("server did not clean the completed session")
        print("protocol validation: invalid session/offset and duplicate assignment rejected; session cleaned")
    finally:
        server.terminate()
        try: server.wait(timeout=5)
        except subprocess.TimeoutExpired: server.kill(); server.wait(timeout=5)
        log_handle.close()


def validate_arguments(root):
    for p in ("nan", "inf", "-0.01", "1.01", "oops"):
        r = subprocess.run([str(SERVER), "41000", str(root), p], cwd=PROJECT, capture_output=True, text=True)
        if r.returncode == 0 or "Usage:" not in r.stderr:
            raise RuntimeError(f"invalid server probability accepted: {p}")
    for count in ("0", "65", "oops"):
        r = subprocess.run([str(CLIENT), "127.0.0.1", "1", "topic", "out", count], cwd=PROJECT, capture_output=True, text=True)
        if r.returncode == 0:
            raise RuntimeError(f"invalid client worker count accepted: {count}")
    print("argument validation: malformed/out-of-range probabilities and worker counts rejected")

def main():
    logs = RESULTS / "case2_enhanced_server_logs"
    logs.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="c2e-source-") as stage:
        staged = pathlib.Path(stage)
        topic_dir = staged / "probe"
        topic_dir.mkdir()
        # A small reproducible sample of the provided dataset, retaining original binary contents.
        originals = sorted(p for p in (DATASET / "ragno").iterdir() if p.is_file())
        chosen = originals[::max(1, len(originals) // 32)][:32]
        chosen += sorted(originals, key=lambda p: p.stat().st_size, reverse=True)[:8]
        selected = {p.name: p for p in chosen}
        for src in selected.values():
            shutil.copy2(src, topic_dir / src.name)
        (staged / "empty").mkdir()
        rows = []
        for probability in PROBABILITIES:
            for connections in CONNECTIONS:
                log = logs / f"p{float(probability):.2f}_n{connections}.log"
                row = run_case(staged, "probe", probability, connections, log)
                rows.append(row)
                print(f"p={probability:>4} workers={connections} faults={row['actual_injected_failures']} retries={row['client_retries']} verified=yes")
        # Force repeated 64 KiB interruptions to exercise retry/resume deterministically.
        forced_log = logs / "p1.00_forced_resume.log"
        forced = run_case(staged, "probe", "1.0", 2, forced_log)
        if forced["actual_injected_failures"] == 0 or forced["client_retries"] == 0:
            raise RuntimeError("probability-1 recovery test did not inject/recover from a fault")
        with (RESULTS / "Part2_Case2_Enhanced_forced_recovery.csv").open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(forced))
            writer.writeheader(); writer.writerow(forced)
        print(f"forced p=1.0 workers=2 faults={forced['actual_injected_failures']} retries={forced['client_retries']} verified=yes")
        protocol_validation(staged, logs)
        validate_arguments(staged)
        # Explicit zero-file and invalid-topic control protocol checks.
        for topic, expected_success in (("empty", True), ("missing_topic", False)):
            port = free_port()
            with (logs / f"control_{topic}.log").open("w", encoding="utf-8") as log:
                srv = subprocess.Popen([str(SERVER), str(port), str(staged), "0.0"], cwd=PROJECT, stdout=log, stderr=subprocess.STDOUT)
                try:
                    time.sleep(0.08)
                    with tempfile.TemporaryDirectory(prefix="c2e-control-") as out:
                        client_args = [str(CLIENT), "127.0.0.1", str(port), topic, out]
                        if topic != "empty": client_args.append("2")
                        res = subprocess.run(client_args, cwd=PROJECT, capture_output=True, text=True, timeout=30)
                        success = res.returncode == 0
                        if topic == "empty" and "workers=4" not in res.stdout:
                            raise RuntimeError("client's default worker count is not four")
                        if success != expected_success:
                            raise RuntimeError(f"unexpected {topic} control result: {res.stdout} {res.stderr}")
                        if topic == "empty" and not (pathlib.Path(out) / topic).is_dir():
                            raise RuntimeError("empty topic output directory missing")
                        print(f"control topic={topic} expected={'success' if expected_success else 'error'} verified=yes")
                finally:
                    srv.terminate()
                    try: srv.wait(timeout=5)
                    except subprocess.TimeoutExpired: srv.kill(); srv.wait(timeout=5)
        # Full-topic no-fault transfer from the supplied dataset.
        full_log = logs / "full_dataset_eleFante_p0_n4.log"
        full = run_case(DATASET, "elefante", "0.0", 4, full_log)
        with (RESULTS / "Part2_Case2_Enhanced_full_dataset.csv").open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(full))
            writer.writeheader(); writer.writerow(full)
        print(f"full dataset topic=elefante files={len(list((DATASET / 'elefante').iterdir()))} bytes={full['useful_bytes']} verified=yes")
        csv_path = RESULTS / "Part2_Case2_Enhanced_tests.csv"
        with csv_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        print(f"CSV: {csv_path}")


if __name__ == "__main__":
    main()
