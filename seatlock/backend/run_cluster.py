"""Start the whole SeatLock cluster (3 booking servers + dispatcher) with one command.

    python run_cluster.py                 # start everything; Ctrl+C stops everything
    python run_cluster.py --fresh         # delete old SQLite files and logs first
    python run_cluster.py --servers 1 2   # only start some servers

Each process's output goes to logs/<name>.out and is also echoed here with a prefix.
"""
from __future__ import annotations

import argparse
import shutil
import signal
import subprocess
import sys
import threading
import time

from common import config

COLORS = ["\033[36m", "\033[33m", "\033[35m", "\033[32m", "\033[34m"]
RESET = "\033[0m"


def _pump(name: str, color: str, proc: subprocess.Popen, logfile) -> None:
    assert proc.stdout is not None
    for line in iter(proc.stdout.readline, ""):
        logfile.write(line)
        logfile.flush()
        sys.stdout.write(f"{color}{name:<10}{RESET} {line}")
    logfile.close()


def main() -> None:
    p = argparse.ArgumentParser(description="Run the SeatLock cluster")
    p.add_argument("--servers", type=int, nargs="*", default=sorted(config.SERVERS))
    p.add_argument("--no-dispatcher", action="store_true")
    p.add_argument("--fresh", action="store_true", help="wipe data/ and logs/ before starting")
    a = p.parse_args()

    if a.fresh:
        shutil.rmtree(config.DATA_DIR, ignore_errors=True)
        shutil.rmtree(config.LOG_DIR, ignore_errors=True)
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)

    cmds: list[tuple[str, list[str]]] = []
    if not a.no_dispatcher:
        cmds.append(("dispatcher", [sys.executable, "-u", "-m", "dispatcher.main"]))
    for sid in a.servers:
        cmds.append((f"S{sid}", [sys.executable, "-u", "-m", "server.main", "--id", str(sid)]))

    procs: list[subprocess.Popen] = []
    for i, (name, cmd) in enumerate(cmds):
        logfile = open(config.LOG_DIR / f"{name.lower()}.out", "a", encoding="utf-8")
        proc = subprocess.Popen(cmd, cwd=str(config.BACKEND_DIR), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace", bufsize=1)
        procs.append(proc)
        threading.Thread(target=_pump, args=(name, COLORS[i % len(COLORS)], proc, logfile), daemon=True).start()
        time.sleep(0.2)

    print(f"\nSeatLock running: dispatcher {config.DISPATCHER_URL}  servers "
          + ", ".join(f"S{s}={config.SERVERS[s]}" for s in a.servers) + "\nPress Ctrl+C to stop.\n")

    def stop(*_):
        print("\nStopping…")
        for proc in procs:
            if proc.poll() is None:
                proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        sys.exit(0)

    signal.signal(signal.SIGINT, stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, stop)
    # Servers may exit on purpose (/crash); keep running until Ctrl+C.
    while True:
        time.sleep(1)


if __name__ == "__main__":
    main()
