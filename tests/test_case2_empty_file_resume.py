#!/usr/bin/env python3
"""Check that Case 2 resumes across empty files that were not yet materialized."""

import csv
import os
import pathlib
import re
import socket
import subprocess
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
SERVER = pathlib.Path(os.environ.get("IT305_CASE2_SERVER", ROOT / "Part2_Case2" / "server"))
CLIENT = pathlib.Path(os.environ.get("IT305_CASE2_CLIENT", ROOT / "Part2_Case2" / "client"))
RUNS = 30
PROBABILITY = float(os.environ.get("IT305_CASE2_FAILURE_PROBABILITY", "1.0"))
CSV_PATH = ROOT / "tests" / "Part2_Case2_empty_file_resume.csv"


def unused_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def main():
    if not 0.0 <= PROBABILITY <= 1.0:
        raise ValueError("IT305_CASE2_FAILURE_PROBABILITY must be between 0.0 and 1.0")

    with tempfile.TemporaryDirectory(prefix="it305-case2-empty-resume-") as temp:
        work = pathlib.Path(temp)
        topic = work / "topics" / "topic"
        topic.mkdir(parents=True)

        # The first 64 KiB block triggers a fault at p=1 before the empty file is visited.
        expected = {
            "a_prefix.bin": bytes(i % 251 for i in range(65_536)),
            "b_empty.bin": b"",
            "c_tail.bin": b"tail",
        }
        for name, content in expected.items():
            (topic / name).write_bytes(content)

        port = unused_port()
        server_log = work / "server.log"
        with server_log.open("w+", encoding="utf-8") as log:
            server = subprocess.Popen(
                [str(SERVER), str(port), str(work / "topics"), f"{PROBABILITY:.2f}"],
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            try:
                time.sleep(0.2)
                if server.poll() is not None:
                    raise RuntimeError("Case 2 server exited during startup")

                for run in range(RUNS):
                    output = work / f"out_{run}"
                    result = subprocess.run(
                        [str(CLIENT), "127.0.0.1", str(port), "topic", str(output)],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        timeout=15,
                    )
                    if result.returncode != 0:
                        raise RuntimeError(
                            f"Case 2 transfer {run + 1} failed:\n{result.stdout}"
                        )
                    received = output / "topic"
                    actual_names = {path.name for path in received.iterdir()}
                    if actual_names != set(expected):
                        raise RuntimeError(
                            f"Case 2 transfer {run + 1} has files {sorted(actual_names)}; "
                            f"expected {sorted(expected)}\n{result.stdout}"
                        )
                    for name, content in expected.items():
                        if (received / name).read_bytes() != content:
                            raise RuntimeError(f"Case 2 transfer {run + 1} corrupted {name}")
                    if PROBABILITY == 1.0 and "CASE2_RETRY" not in result.stdout:
                        raise RuntimeError(
                            f"Case 2 transfer {run + 1} did not exercise reconnect/resume"
                        )
            finally:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)

        fault_count = len(re.findall(r"FAULT_INJECTED", server_log.read_text(encoding="utf-8")))
        if PROBABILITY == 1.0 and fault_count != RUNS:
            raise RuntimeError(f"Expected {RUNS} forced faults, observed {fault_count}")
        fields = [
            "configured_probability",
            "transfers",
            "actual_injected_failures",
            "byte_for_byte_verified",
        ]
        rows = {}
        if CSV_PATH.exists():
            with CSV_PATH.open(newline="", encoding="utf-8") as stream:
                rows = {row["configured_probability"]: row for row in csv.DictReader(stream)}
        key = f"{PROBABILITY:.2f}"
        rows[key] = {
            "configured_probability": key,
            "transfers": str(RUNS),
            "actual_injected_failures": str(fault_count),
            "byte_for_byte_verified": "yes",
        }
        with CSV_PATH.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows[key] for key in sorted(rows))
        print(
            f"Case 2 empty-file resume regression at p={PROBABILITY:.2f}: "
            f"{RUNS}/{RUNS} transfers verified; {fault_count} injected faults observed; "
            f"all files matched byte-for-byte. Results: {CSV_PATH}"
        )


if __name__ == "__main__":
    main()
