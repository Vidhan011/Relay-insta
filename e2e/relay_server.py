"""Start an isolated, hermetic RELAY instance for one test agent.

Isolation rules (the reason agents can run in parallel without stepping on each other):
- a fresh RELAY_DATA directory per agent, deleted afterwards unless kept for debugging;
- a free loopback port per agent;
- the repo's .env is never read (PYTHON_DOTENV_DISABLED=1) and every inherited
  META_*, IG_*, ANTHROPIC_*, RELAY_* and BROWSERSTACK_* variable is dropped,
  so a test run can never reach Instagram or Claude, whatever the operator's shell holds.
"""
from __future__ import annotations

import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRUBBED_PREFIXES = ("BROWSERLESS_", "META_", "IG_", "ANTHROPIC_", "OP_API_", "RELAY_", "BROWSERSTACK_", "INSTAGRAM_")


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def hermetic_env(data_dir: Path, port: int, base: dict | None = None) -> dict:
    """Environment for a test server: inherited env minus anything that could reach a real service."""
    env = {k: v for k, v in (base if base is not None else os.environ).items()
           if not k.upper().startswith(SCRUBBED_PREFIXES)}
    env.update({
        "PYTHON_DOTENV_DISABLED": "1",
        "PYTHONUNBUFFERED": "1",
        "RELAY_DATA": str(data_dir),
        "RELAY_HOST": "127.0.0.1",
        "RELAY_PORT": str(port),
        "RELAY_ACCESS_PASSWORD": "",
        "RELAY_SECURE_COOKIE": "0",
        "RELAY_CLAUDE_ENABLED": "0",
        "ANTHROPIC_API_KEY": "",
        "OP_API_KEY": "",
        "ANTHROPIC_AUTH_TOKEN": "",
        "META_LIVE_ENABLED": "0",
    })
    return env


@dataclass
class RelayServer:
    name: str
    keep_data: bool = False
    startup_timeout: float = 60.0
    port: int = field(default_factory=free_port)
    data_dir: Path | None = None
    log_path: Path | None = None
    _proc: subprocess.Popen | None = None
    _log = None

    @property
    def local_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def url_for(self, host: str) -> str:
        """Base URL as seen from the browser (BrowserStack Local reaches it as bs-local.com)."""
        return f"http://{host}:{self.port}"

    def start(self) -> "RelayServer":
        self.data_dir = Path(tempfile.mkdtemp(prefix=f"relay-e2e-{self.name}-"))
        self.log_path = self.data_dir / "server.log"
        self._log = self.log_path.open("w")
        self._proc = subprocess.Popen(
            [sys.executable, "-m", "relay.dev"], cwd=ROOT,
            env=hermetic_env(self.data_dir, self.port),
            stdout=self._log, stderr=subprocess.STDOUT,
            start_new_session=True,  # own process group: teardown also reaps the worker child
        )
        deadline = time.monotonic() + self.startup_timeout
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                raise RuntimeError(f"RELAY exited during startup ({self._proc.returncode}). Log:\n{self.tail()}")
            try:
                with urllib.request.urlopen(self.local_url + "/api/v1/health", timeout=2) as r:
                    if r.status == 200:
                        return self
            except OSError:
                time.sleep(0.3)
        self.stop()
        raise RuntimeError(f"RELAY did not become healthy in {self.startup_timeout:.0f}s. Log:\n{self.tail()}")

    def tail(self, lines: int = 40) -> str:
        if not self.log_path or not self.log_path.exists():
            return ""
        return "\n".join(self.log_path.read_text(errors="replace").splitlines()[-lines:])

    def stop(self) -> None:
        if self._proc and self._proc.poll() is None:
            try:
                os.killpg(self._proc.pid, signal.SIGTERM)
                self._proc.wait(timeout=15)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                try:
                    os.killpg(self._proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        if self._log:
            self._log.close()
            self._log = None
        if self.data_dir and not self.keep_data:
            shutil.rmtree(self.data_dir, ignore_errors=True)

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()
