# TCP File Distributor

Share a folder over TCP and watch what happens when a connection breaks. This C project implements four transfer strategies, from a sequential server to parallel downloads with independent recovery. It began as a team project for IT305 Computer Networks.

**C11 · TCP sockets · POSIX threads · Binary file transfer · Fault injection**

## Share your first folder

On Linux, install a C compiler and GNU Make. Python 3.10+ runs the integration tests. Run the following from the repository root in two terminals.

**Terminal 1 — build and serve**. Each immediate subdirectory of the shared directory is a topic. This example shares a copy of the README under the topic `demo`.

```bash
make -j4
mkdir -p shared/demo
cp README.md shared/demo/
./Part2_Case2_Enhanced/server 5000 ./shared 0.0
```

**Terminal 2 — download and compare**. Leave the server running.

```bash
./Part2_Case2_Enhanced/client 127.0.0.1 5000 demo ./downloads 4
cmp shared/demo/README.md downloads/demo/README.md
```

A successful `cmp` prints nothing. Add more files directly inside `shared/demo/` to see workers download different files. The client uses up to four workers by default, limited by the number of files. Use Ctrl+C to stop the server.

### Transfer between computers

Build on both machines. Run the server on the computer holding the files. On Linux, use `ip -4 addr` to find its Wi-Fi or Ethernet IPv4 address. Replace `127.0.0.1` in the client command with that address. Both machines must be able to reach each other on the same TCP port. If connection fails, check the listener with `ss -ltn` on the server and try `nc -vz SERVER_IP 5000` on the client.

Use a trusted lab network and a dedicated output directory. The server listens on all IPv4 interfaces. Transfers are unauthenticated and unencrypted, and existing output files can be replaced. Keep source files unchanged during a session.

## Choose a transfer strategy

Run the matching client and server from the same row. All commands below assume the sample folder above. Stop the previous server before reusing its port.

| Implementation | Server | Client | On disconnect |
|---|---|---|---|
| [Part 1](Part1/) | `./Part1/server 5000 shared` | `./Part1/client 127.0.0.1 5000 demo downloads` | Exits with an error |
| [Restart](Part2_Case1/) | `./Part2_Case1/server 5000 shared 0.05` | `./Part2_Case1/client 127.0.0.1 5000 demo downloads` | Discards staged files and retries the topic |
| [Resume](Part2_Case2/) | `./Part2_Case2/server 5000 shared 0.05` | `./Part2_Case2/client 127.0.0.1 5000 demo downloads` | Reconnects using a session ID, file index and byte offset |
| [Parallel resume](Part2_Case2_Enhanced/) | `./Part2_Case2_Enhanced/server 5000 shared 0.05` | `./Part2_Case2_Enhanced/client 127.0.0.1 5000 demo downloads 4` | The affected worker retries its file |

Part 1 starts a thread per client by default. Append `--single` to the server command for sequential service. Enhanced accepts 1–64 workers. One worker owns a whole file at a time, so extra workers cannot speed up a single large file.

## How parallel recovery works

```mermaid
sequenceDiagram
    participant C as Client
    participant W as Worker
    participant S as Server
    C->>S: GET topic
    S-->>C: SESSION, FILELIST_ENTRY records, FILELIST_END
    C->>W: Claim next index under mutex
    W->>S: FILE_REQUEST (session, index, 0)
    S-->>W: FILE metadata and 65536 bytes
    W->>S: CHECKPOINT (session, index, 65536)
    Note over W,S: Server saves offset and drops this connection
    W->>S: Reconnect and FILE_REQUEST at 65536
    S-->>W: FILE and remaining bytes
    W->>S: CHECKPOINT at end of file
    W->>S: FILE_DONE
    S-->>W: FILE_DONE
    Note over C,S: After all workers finish
    C->>S: SESSION_DONE
```

The control connection closes after file discovery. Each worker reuses its own blocking socket across files. The client locks the queue only while assigning work. The server tracks ownership, offsets and completion separately for each file. The final control message uses a new connection.

Control messages use a 28-byte header with a 16-byte type, 64-bit transaction ID and 32-bit payload length in network byte order. Enhanced streams raw bytes after FILE metadata. Exact-length I/O loops handle partial TCP reads and writes. Workers flush temporary files before reporting checkpoints and rename them after completion.

## Try a forced failure

Create a file large enough to cross a checkpoint, then use a second port. Run the client in a separate terminal.

```bash
mkdir -p shared/recovery
dd if=/dev/urandom of=shared/recovery/example.bin bs=1024 count=96
./Part2_Case2_Enhanced/server 5001 shared 1.0
```

```bash
./Part2_Case2_Enhanced/client 127.0.0.1 5001 recovery downloads 1
cmp shared/recovery/example.bin downloads/recovery/example.bin
```

Look for `FAULT_INJECTED` at offset 65536. The worker reconnects for the remaining 32 KiB. The final short chunk gets a checkpoint without another fault draw. Enhanced counts intervals per file request. The other Part 2 servers accumulate acknowledged bytes across files on a connection.

The server probability is per full 64 KiB interval. With independent checks, a restart-only attempt survives N checks with probability (1 − p)ᴺ. At 5% and 100 checks that is about 0.59%. Use small fixtures for Case 1. Session state lives in memory and recovery assumes running processes. An unexpected network outage can also lose a checkpoint in transit because there is no separate checkpoint acknowledgement.

## Performance and verification

Run these commands from the root. No external dataset or Python packages are needed for these targets.

```bash
make clean
make -j4 CFLAGS="-O2 -std=c11 -Wall -Wextra -Wpedantic -Werror"
make check
make benchmark
```

### Linux loopback measurements

GCC 16.2.1, one client process, no injected faults. Each row uses five fresh downloads of 32 × 512 KiB binary files plus an empty file. The [benchmark](tests/benchmark.py) measures client launch through exit, then checks filenames and every byte outside the timer. Throughput is 16 MiB divided by median elapsed time.

| Mode | Median time | Useful MiB/s |
|---|---:|---:|
| Sequential | 34.0 ms | 471.15 |
| Thread per client | 36.1 ms | 442.64 |
| Restart | 30.5 ms | 524.82 |
| Resume | 33.0 ms | 484.22 |
| Enhanced · 1 worker | 35.0 ms | 456.54 |
| Enhanced · 2 workers | 24.8 ms | 644.95 |
| Enhanced · 4 workers | 19.6 ms | 815.27 |
| Enhanced · 8 workers | 13.9 ms | 1154.37 |

Eight workers delivered **2.53×** the single-worker throughput in this run. All 40 transfers matched byte-for-byte. These short local runs include process startup and filesystem caching. LAN bandwidth, latency, disk speed and file sizes can change the ranking. Multiple client processes are tested separately for correctness.

### Recovery checks

- Part 1 passed with three clients in sequential mode and four in threaded mode.
- The [probability matrix](tests/run_part2_failure_tests.py) passed for restart and resume at 0%, 5%, 10% and 20%. It records observed faults, retries and redundant bytes in a local CSV.
- The [empty-file regression](tests/test_case2_empty_file_resume.py) passed 30/30 forced interruptions.
- Enhanced passed the same four probabilities with 1, 2, 4 and 8 workers. At 100% the forced test injected eight disconnects per configuration and verified all output, including an empty file. Basic resume also passed this test without falling back to a fresh session.

The optional [image dataset suite](tests/test_case2_enhanced.py) requires local raw-img/ragno and raw-img/elefante directories. This benchmark used generated data. Windows, macOS and physical LAN performance were not tested in this run.
