"""Start a real StreamWatch server for the browser tests."""

import os
import socket
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterator

import pytest


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="session")
def server_url() -> Iterator[str]:
    """Run uvicorn in a subprocess with an empty in-memory database."""
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    env = {**os.environ, "STREAMWATCH_DB": ":memory:"}
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "streamwatch:create_app",
            "--factory",
            "--port",
            str(port),
        ],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(f"{url}/docs", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("StreamWatch did not start")
        yield url
    finally:
        process.terminate()
        process.wait(timeout=10)
