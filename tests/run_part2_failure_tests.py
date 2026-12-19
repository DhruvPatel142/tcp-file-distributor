#!/usr/bin/env python3
"""Run the Case 1/Case 2 probability matrix against a small deterministic fixture."""

import csv
import filecmp
import os
import random
import re
import socket
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = Path(__file__).resolve().parent
PROBABILITIES = (0.0, 0.05, 0.10, 0.20)


def unused_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def identical_directories(left, right):
    result = filecmp.dircmp(left, right)
    if result.left_only or result.right_only or result.funny_files:
        return False
    if any(not filecmp.cmp(Path(left) / name, Path(right) / name, shallow=False) for name in result.common_files):
        return False
    return all(identical_directories(Path(left) / name, Path(right) / name)
               for name in result.common_dirs)


def one_transfer(case_name, probability, topic_root, output_dir, server_log):
    server_path = ROOT / f"Part2_{case_name}" / "server"
    client_path = ROOT / f"Part2_{case_name}" / "client"
    port = unused_port()
    with server_log.open("a", encoding="utf-8") as log:
        server = subprocess.Popen(
            [str(server_path), str(port), str(topic_root), f"{probability:.2f}"],
            stdout=log, stderr=subprocess.STDOUT,
        )
        try:
            time.sleep(0.15)
            if server.poll() is not None:
                raise RuntimeError(f"{case_name} server exited during startup; see {server_log}")
            client = subprocess.run(
                [str(client_path), "127.0.0.1", str(port), "topic", str(output_dir)],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90,
            )
            if client.returncode != 0:
                raise RuntimeError(f"{case_name} client failed (p={probability}):\n{client.stdout}\nSee {server_log}")
            if not identical_directories(topic_root / "topic", output_dir / "topic"):
                raise RuntimeError(f"{case_name} output differs from fixture (p={probability})")
            return client.stdout
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)


def validate_probability_cli(topic_root):
    for case_name in ("Case1", "Case2"):
        server = ROOT / f"Part2_{case_name}" / "server"
        for bad_value in ("abc", "-0.01", "1.01", "nan", "inf"):
            result = subprocess.run([str(server), "5000", ".", bad_value],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            if result.returncode != 2 or "failure_probability" not in result.stdout:
                raise RuntimeError(f"{case_name} accepted or poorly reported invalid value {bad_value!r}")
        for arguments in (("5000", str(topic_root)), ("5000", str(topic_root), "0.0", "extra")):
            result = subprocess.run([str(server), *arguments], stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True)
            if result.returncode != 2 or "Usage:" not in result.stdout:
                raise RuntimeError(f"{case_name} did not reject a malformed server CLI")
        for probability in ("0.0", "1.0"):
            port = unused_port()
            with tempfile.TemporaryFile(mode="w+") as log:
                process = subprocess.Popen([str(server), str(port), str(topic_root), probability],
                                           stdout=log, stderr=subprocess.STDOUT)
                try:
                    time.sleep(0.15)
                    if process.poll() is not None:
                        raise RuntimeError(f"{case_name} rejected valid endpoint probability {probability}")
                finally:
                    process.terminate()
                    process.wait(timeout=5)
                log.seek(0)
                if f"failure_probability={float(probability):.6f}" not in log.read():
                    raise RuntimeError(f"{case_name} did not report endpoint probability {probability}")


def main():
    logs_dir = RESULTS / "part2_server_logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="it305-part2-matrix-") as temp:
        temp_root = Path(temp)
        topic_root = temp_root / "topics"
        topic_dir = topic_root / "topic"
        topic_dir.mkdir(parents=True)
        random.seed(305)
        (topic_dir / "payload.bin").write_bytes(random.randbytes(8 * 65536))
        (topic_dir / "zero.bin").write_bytes(b"")

        rows = []
        for case_name in ("Case1", "Case2"):
            for probability in PROBABILITIES:
                log_path = logs_dir / f"{case_name.lower()}_p{probability:.2f}.log"
                log_path.write_text("", encoding="utf-8")
                retries = 0
                trials = 0
                client_output = ""
                experiment_start = time.monotonic()
                while trials < (1 if probability == 0.0 else 20):
                    output_dir = temp_root / f"out_{case_name}_{probability:.2f}_{trials}"
                    client_output = one_transfer(case_name, probability, topic_root, output_dir, log_path)
                    retries += len(re.findall(r"CASE[12]_RETRY", client_output))
                    trials += 1
                    current_log = log_path.read_text(encoding="utf-8")
                    actual_failures = len(re.findall(r"FAULT_INJECTED", current_log))
                    if probability == 0.0 or actual_failures > 0:
                        break
                metrics = re.search(
                    r"useful_bytes=(\d+).* time_seconds=([0-9.]+) throughput_bytes_per_second=([0-9.]+)",
                    client_output,
                )
                if not metrics:
                    raise RuntimeError(f"{case_name} client did not report completion measurements")
                server_output = log_path.read_text(encoding="utf-8")
                actual_failures = len(re.findall(r"FAULT_INJECTED", server_output))
                total_data_bytes = sum(int(n) for n in re.findall(r"TRANSFER_BYTES .*? data_bytes=(\d+)", server_output))
                useful_bytes = int(metrics.group(1)) * trials
                elapsed = time.monotonic() - experiment_start
                if f"failure_probability={probability:.6f}" not in server_output or "check_interval_bytes=65536" not in server_output:
                    raise RuntimeError(f"{case_name} server did not log the requested probability and interval")
                if probability == 0.0 and actual_failures != 0:
                    raise RuntimeError(f"{case_name} injected a failure at probability 0.0")
                rows.append({
                    "case": case_name,
                    "configured_probability": f"{probability:.2f}",
                    "check_interval_bytes": 65536,
                    "trials": trials,
                    "actual_injected_failures": actual_failures,
                    "client_reconnects_or_restarts": retries,
                    "total_data_bytes_sent": total_data_bytes,
                    "useful_bytes": useful_bytes,
                    "redundant_data_bytes": max(0, total_data_bytes - useful_bytes),
                    "completion_seconds": f"{elapsed:.6f}",
                    "useful_throughput_bytes_per_second": f"{useful_bytes / elapsed:.2f}" if elapsed else "0",
                    "byte_for_byte_verified": "yes",
                    "server_log": str(log_path.relative_to(ROOT)),
                })
        validate_probability_cli(topic_root)

    csv_path = RESULTS / "Part2_failure_probability_tests.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    for row in rows:
        print(",".join(str(value) for value in row.values()))
    print(f"Results written to {csv_path}")


if __name__ == "__main__":
    main()
