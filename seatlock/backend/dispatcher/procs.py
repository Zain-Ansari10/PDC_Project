"""Start booking-server processes (used by "Restart S2" on the admin dashboard).

Only works when the dispatcher runs on the same machine as the servers.
"""
from __future__ import annotations

import subprocess
import sys

from common import config


def start_server(server_id: int) -> int:
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    out = open(config.LOG_DIR / f"server_{server_id}.out", "a", encoding="utf-8")
    kwargs: dict = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(
        [sys.executable, "-m", "server.main", "--id", str(server_id)],
        cwd=str(config.BACKEND_DIR), stdout=out, stderr=subprocess.STDOUT, **kwargs,
    )
    return proc.pid
