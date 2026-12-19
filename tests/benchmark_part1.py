#!/usr/bin/env python3
"""Measure Part 1 aggregate loopback throughput for 1, 2, 4, and 8 clients."""

import concurrent.futures
import csv
import pathlib
import socket
import subprocess
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
SERVER = ROOT / "Part1" / "server"
CLIENT = ROOT / "Part1" / "client"
COUNTS = (1, 2, 4, 8)
DATA_SIZE = 4 * 1024 * 1024


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def run_trial(mode, count, topics, source_bytes, temp):
    port = free_port()
    args = [str(SERVER), str(port), str(topics)]
    if mode == "single":
        args.append("--single")
    log_path = temp / f"{mode}_{count}.log"
    with log_path.open("w", encoding="utf-8") as log:
        server = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if server.poll() is not None:
                    raise RuntimeError(f"server exited; see {log_path}")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                        break
                except OSError:
                    time.sleep(0.02)
            else:
                raise RuntimeError("server did not start listening")

            def client(index):
                out = temp / f"{mode}_{count}_{index}"
                result = subprocess.run(
                    [str(CLIENT), "127.0.0.1", str(port), "topic", str(out)],
                    capture_output=True, text=True, timeout=120,
                )
                return result, out

            started = time.monotonic()
            with concurrent.futures.ThreadPoolExecutor(max_workers=count) as pool:
                results = list(pool.map(client, range(count)))
            elapsed = time.monotonic() - started
            for result, out in results:
                if result.returncode != 0 or (out / "topic" / "payload.bin").read_bytes() != source_bytes:
                    raise RuntimeError(f"client failed or output mismatch: {result.stdout}\n{result.stderr}")
            transferred = DATA_SIZE * count
            return {
                "environment": "local_loopback",
                "mode": mode,
                "clients": count,
                "total_useful_bytes": transferred,
                "elapsed_seconds": f"{elapsed:.6f}",
                "aggregate_throughput_bytes_per_second": f"{transferred / elapsed:.2f}",
                "byte_for_byte_verified": "yes",
            }
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)


def main():
    rows = []
    with tempfile.TemporaryDirectory(prefix="it305-part1-benchmark-") as directory:
        temp = pathlib.Path(directory)
        topic = temp / "topics" / "topic"
        topic.mkdir(parents=True)
        source = bytes((i * 131 + 17) & 0xFF for i in range(DATA_SIZE))
        (topic / "payload.bin").write_bytes(source)
        for mode in ("single", "multi"):
            for count in COUNTS:
                row = run_trial(mode, count, topic.parent, source, temp)
                rows.append(row)
                print(f"{mode} clients={count} aggregate_Bps={row['aggregate_throughput_bytes_per_second']} verified=yes")
    path = ROOT / "tests" / "Part1_throughput.csv"
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    print(f"CSV: {path}")


if __name__ == "__main__":
    main()
