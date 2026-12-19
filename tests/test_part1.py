#!/usr/bin/env python3
"""Part 1 end-to-end checks for both server scheduling modes."""

import concurrent.futures
import pathlib
import socket
import subprocess
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
SERVER = ROOT / "Part1" / "server"
CLIENT = ROOT / "Part1" / "client"


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def check_mode(single):
    with tempfile.TemporaryDirectory(prefix="it305-part1-") as temp:
        root = pathlib.Path(temp)
        topics = root / "topics"
        topic = topics / "binary-topic"
        topic.mkdir(parents=True)
        expected = {
            "empty.bin": b"",
            "tiny.bin": bytes(range(256)),
            "large.bin": bytes((i * 73 + 19) & 0xFF for i in range(900_123)),
        }
        for name, data in expected.items():
            (topic / name).write_bytes(data)
        (topic / "nested").mkdir()
        (topic / "nested" / "not-listed.bin").write_bytes(b"nested")

        port = free_port()
        args = [str(SERVER), str(port), str(topics)]
        if single:
            args.append("--single")
        log = root / "server.log"
        with log.open("w", encoding="utf-8") as stream:
            server = subprocess.Popen(args, stdout=stream, stderr=subprocess.STDOUT)
            try:
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    if server.poll() is not None:
                        raise RuntimeError(f"Part1 server exited; see {log}")
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                            break
                    except OSError:
                        time.sleep(0.025)
                else:
                    raise RuntimeError("Part1 server did not start listening")

                def transfer(index):
                    output = root / f"new-output-dir-{index}"
                    if index == 0:
                        (output / "binary-topic").mkdir(parents=True)
                        (output / "binary-topic" / "large.bin").write_bytes(b"stale")
                    return subprocess.run(
                        [str(CLIENT), "127.0.0.1", str(port), "binary-topic", str(output)],
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )

                count = 3 if single else 4
                with concurrent.futures.ThreadPoolExecutor(max_workers=count) as pool:
                    results = list(pool.map(transfer, range(count)))
                for result in results:
                    if result.returncode != 0:
                        raise RuntimeError(f"Part1 client failed: {result.stdout}\n{result.stderr}")
                for index in range(count):
                    actual_dir = root / f"new-output-dir-{index}" / "binary-topic"
                    actual = {p.name: p.read_bytes() for p in actual_dir.iterdir() if p.is_file()}
                    if actual != expected:
                        raise RuntimeError(f"Part1 {('single' if single else 'multi')} file list/content mismatch")
                print(f"Part1 mode={'single' if single else 'multi'} clients={count} byte-for-byte verified")
            finally:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)


def main():
    check_mode(single=True)
    check_mode(single=False)


if __name__ == "__main__":
    main()
