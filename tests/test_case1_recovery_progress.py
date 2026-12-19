#!/usr/bin/env python3
"""Exercise Case 1 restart recovery and compare server/client byte counters."""

import csv
import os
import pathlib
import re
import socket
import subprocess
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
RESULTS = pathlib.Path(__file__).resolve().parent
SERVER = pathlib.Path(os.environ.get("IT305_CASE1_SERVER", ROOT / "Part2_Case1" / "server"))
CLIENT = pathlib.Path(os.environ.get("IT305_CASE1_CLIENT", ROOT / "Part2_Case1" / "client"))
PROBABILITY = 0.05
SIZE = 2 * 1024 * 1024


def unused_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def main():
    log_path = RESULTS / "case1_retry_progress_server.log"
    summary_path = RESULTS / "Part2_Case1_retry_progress.csv"
    with tempfile.TemporaryDirectory(prefix="it305-case1-retry-progress-") as temp:
        base = pathlib.Path(temp)
        topics = base / "topics"
        expected = bytes((i * 37 + 11) & 0xFF for i in range(SIZE))
        for trial in range(8):
            topic_dir = topics / f"topic{trial}"
            topic_dir.mkdir(parents=True)
            (topic_dir / "payload.bin").write_bytes(expected)

        port = unused_port()
        with log_path.open("w+", encoding="utf-8") as server_log:
            server = subprocess.Popen(
                [str(SERVER), str(port), str(topics), f"{PROBABILITY:.2f}"],
                stdout=server_log,
                stderr=subprocess.STDOUT,
            )
            try:
                time.sleep(0.2)
                if server.poll() is not None:
                    raise RuntimeError("Case 1 server exited during startup")

                result = None
                selected_topic = None
                for trial in range(8):
                    selected_topic = f"topic{trial}"
                    output = base / f"out{trial}"
                    result = subprocess.run(
                        [str(CLIENT), "127.0.0.1", str(port), selected_topic, str(output)],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        timeout=30,
                    )
                    if result.returncode != 0:
                        raise RuntimeError(f"Case 1 client failed:\n{result.stdout}")
                    if (output / selected_topic / "payload.bin").read_bytes() != expected:
                        raise RuntimeError("completed output differs from the fixture")
                    if "CASE1_RETRY" in result.stdout:
                        break
                else:
                    raise RuntimeError("no injected failure/restart observed in eight runs")
            finally:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)

        server_text = log_path.read_text(encoding="utf-8")
        topic_marker = f"topic={selected_topic}"
        topic_lines = [line for line in server_text.splitlines() if topic_marker in line]
        injected = sum("FAULT_INJECTED" in line for line in topic_lines)
        server_bytes = sum(
            int(value)
            for value in re.findall(
                rf"TRANSFER_BYTES case=1 topic={re.escape(selected_topic)} data_bytes=(\d+)",
                server_text,
            )
        )
        received_values = re.findall(r"cumulative_received_bytes=(\d+)", result.stdout)
        if not injected or "TRANSFER_PROGRESS" not in "\n".join(topic_lines):
            raise RuntimeError("server did not log the injected fault and byte progress")
        if "CASE1_PROGRESS" not in result.stdout or not received_values:
            raise RuntimeError("client did not log received-byte progress")
        client_bytes = int(received_values[-1])
        if server_bytes != client_bytes:
            raise RuntimeError(
                f"server/client confirmed-byte totals differ: {server_bytes} != {client_bytes}"
            )
        fields = [
            "configured_probability",
            "fixture_bytes",
            "injected_failures",
            "attempts",
            "server_confirmed_bytes",
            "client_confirmed_received_bytes",
            "redundant_bytes",
            "byte_for_byte_verified",
        ]
        attempts = int(re.search(r"CASE1 completed attempts=(\d+)", result.stdout).group(1))
        with summary_path.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerow(
                {
                    "configured_probability": f"{PROBABILITY:.2f}",
                    "fixture_bytes": SIZE,
                    "injected_failures": injected,
                    "attempts": attempts,
                    "server_confirmed_bytes": server_bytes,
                    "client_confirmed_received_bytes": client_bytes,
                    "redundant_bytes": server_bytes - SIZE,
                    "byte_for_byte_verified": "yes",
                }
            )
        print(result.stdout, end="")
        print(
            f"PASS: p={PROBABILITY:.2f}; {attempts} attempts; {injected} injected failure(s); "
            f"server/client confirmed bytes={server_bytes}; binary output matched."
        )
        print(f"Summary: {summary_path}")


if __name__ == "__main__":
    main()
