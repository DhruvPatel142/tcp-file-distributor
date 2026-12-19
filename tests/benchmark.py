"""Run verified loopback transfers using temporary, reproducible binary data."""
import random
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENHANCED = "Part2_Case2_Enhanced"
MODES = [("Part1", "single"), ("Part1", "default"), ("Part2_Case1", ""),
         ("Part2_Case2", "")] + [(ENHANCED, str(n)) for n in (1, 2, 4, 8)]


def run(folder, mode, root, probability, repeats):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    args = [ROOT / folder / "server", port, root]
    if folder != "Part1":
        args.append(str(probability))
    elif mode == "single":
        args.append("--single")
    timings = []
    with tempfile.TemporaryFile() as log:
        server = subprocess.Popen(args, stdout=log, stderr=log)
        try:
            for _ in range(100):
                if server.poll() is not None:
                    raise RuntimeError("Server exited during startup")
                try:
                    socket.create_connection(("127.0.0.1", int(port)), timeout=1).close()
                    break
                except OSError:
                    time.sleep(.02)
            for _ in range(repeats):
                with tempfile.TemporaryDirectory() as out:
                    cmd = [ROOT / folder / "client", "127.0.0.1", port, "sample", out]
                    if folder == ENHANCED:
                        cmd.append(mode)
                    start = time.perf_counter()
                    client = subprocess.run(cmd, capture_output=True, timeout=60)
                    timings.append(time.perf_counter() - start)
                    if client.returncode or b"INVALID_CHECKPOINT" in client.stderr:
                        raise RuntimeError(client.stderr[-1000:])
                    received = Path(out) / "sample"
                    source = root / "sample"
                    if sorted(p.name for p in received.iterdir()) != sorted(p.name for p in source.iterdir()):
                        raise RuntimeError("File list mismatch")
                    for f in source.iterdir():
                        if f.read_bytes() != (received / f.name).read_bytes():
                            raise RuntimeError(f"Content mismatch in {f.name}")
        finally:
            server.terminate()
            server.wait(timeout=5)
        log.seek(0)
        failures = log.read().count(b"FAULT_INJECTED")
    size = sum(f.stat().st_size for f in source.iterdir())
    if probability == 1 and failures != size // 65536:
        raise RuntimeError(f"Unexpected number of forced faults: {failures}")
    median = statistics.median(timings)
    print(f"{folder} {mode} p={probability} faults={failures} "
          f"median={median:.4f}s {size / (2**20 * median):.2f} MiB/s verified", flush=True)


def main():
    check = "--check" in sys.argv
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        topic = root / "sample"
        topic.mkdir()
        rng = random.Random(305)
        for i in range(8 if check else 32):
            (topic / f"file {i:02}.bin").write_bytes(rng.randbytes(65536 if check else 524288))
        (topic / "file 00a.empty").touch()
        for folder, mode in MODES:
            run(folder, mode, root, 0, 1 if check else 5)
            if check and folder in ("Part2_Case2", ENHANCED):
                run(folder, mode, root, 1, 1)
        if check:
            for _, mode in MODES[-4:]:
                for probability in (.05, .10, .20):
                    run(ENHANCED, mode, root, probability, 1)


if __name__ == "__main__":
    main()
