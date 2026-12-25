"""Serve the project's ONE FastAPI app on 127.0.0.1 for the full-stack browser run.

This is a launcher, not an application: it imports ``app.main.create_app`` unchanged and adds no routes, no model
adapter and no contract. The host is a constant (loopback only): there is no parameter that could expose it, and
nothing here opens a tunnel. It runs uvicorn in a thread of the calling process so that the orchestrator can read
``torch.cuda.max_memory_allocated`` for the models the server actually loaded.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from phase2 import kaggle_adapter as ka

LOCAL_HOST = "127.0.0.1"  # constant on purpose
UNAVAILABLE_ID = "phase2-unavailable/{component}-model-does-not-exist"


def configure(mode: str, data_dir: str | Path, revisions: dict[str, Any] | None = None) -> dict[str, str]:
    """Environment for the app. ``real`` uses the adapter's pinned real setup; ``unavailable`` keeps the real
    backend kinds but points every model at an id that cannot load (nothing may be substituted);
    ``mock_dryrun`` is the labelled test-double setup used only to check this orchestration locally."""
    if mode in ("real", "mock_dryrun"):
        return ka.configure_env(data_dir, mode=mode, revisions=revisions)
    if mode == "unavailable":
        env = ka.configure_env(data_dir, mode="real", revisions=None)
        for comp, key in ka._ID_ENV.items():  # noqa: SLF001 - same adapter, same variables
            os.environ[key] = UNAVAILABLE_ID.format(component=comp)
            os.environ.pop(ka._REV_ENV[comp], None)  # noqa: SLF001
        ka.reset_singletons()
        return {**env, **{k: os.environ[k] for k in ka._ID_ENV.values()}}  # noqa: SLF001
    raise ValueError(f"unknown mode {mode!r}")


class LocalServer:
    def __init__(self, port: int = 8000, log_path: Path | None = None):
        self.port = port
        self.log_path = log_path
        self._server = None
        self._thread: threading.Thread | None = None
        self._handler: logging.Handler | None = None

    @property
    def base_url(self) -> str:
        return f"http://{LOCAL_HOST}:{self.port}"

    def start(self, timeout: float = 90.0) -> None:
        ka.setup_paths()
        import uvicorn
        from app.main import create_app

        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            self._handler = logging.FileHandler(self.log_path, encoding="utf-8")
            self._handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
            for name in ("uvicorn", "uvicorn.error", "uvicorn.access", "app"):
                lg = logging.getLogger(name)
                lg.addHandler(self._handler)
                lg.setLevel(logging.INFO)
        cfg = uvicorn.Config(create_app(), host=LOCAL_HOST, port=self.port, log_level="info", access_log=True)
        self._server = uvicorn.Server(cfg)
        self._thread = threading.Thread(target=self._server.run, name="phase2-uvicorn", daemon=True)
        self._thread.start()
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self._thread and not self._thread.is_alive():
                raise RuntimeError("the API server thread exited during startup (see the server log)")
            try:
                with urllib.request.urlopen(self.base_url + "/api/health", timeout=2) as r:
                    if r.status == 200:
                        return
            except (urllib.error.URLError, OSError):
                time.sleep(0.3)
        raise RuntimeError("the API did not become healthy in time")

    def stop(self, timeout: float = 60.0) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout)
            if self._thread.is_alive():
                raise RuntimeError("the API server did not stop in time")
        if self._handler is not None:
            for name in ("uvicorn", "uvicorn.error", "uvicorn.access", "app"):
                logging.getLogger(name).removeHandler(self._handler)
            self._handler.close()
            self._handler = None
        self._server = self._thread = None

    def get_json(self, path: str) -> Any:
        with urllib.request.urlopen(self.base_url + path, timeout=30) as r:
            return json.loads(r.read().decode("utf-8"))
