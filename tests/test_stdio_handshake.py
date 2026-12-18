import json
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from mcp.types import (
    CLIENT_CAPABILITIES_META_KEY,
    CLIENT_INFO_META_KEY,
    PROTOCOL_VERSION_META_KEY,
)

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core.stdio_handshake import ENV_VAR, stdio_handshake_only_from_env  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent

METHOD_NOT_FOUND = -32601

SERVER_SCRIPT = """
import sys
from fastmcp import FastMCP
from core.stdio_handshake import restrict_stdio_to_handshake

app = FastMCP("handshake-test")

@app.tool
def ping() -> str:
    return "pong"

if sys.argv[1] == "handshake-only":
    restrict_stdio_to_handshake(app)
app.run(show_banner=False)
"""

DISCOVER_PROBE = {
    "_meta": {
        PROTOCOL_VERSION_META_KEY: "2026-07-28",
        CLIENT_INFO_META_KEY: {"name": "probe", "version": "1"},
        CLIENT_CAPABILITIES_META_KEY: {},
    }
}
INITIALIZE = {
    "protocolVersion": "2025-11-25",
    "capabilities": {},
    "clientInfo": {"name": "probe", "version": "1"},
}


class StdioClient:
    """A minimal JSON-RPC client for one stdio server process."""

    def __init__(self, mode: str) -> None:
        self.process = subprocess.Popen(
            [sys.executable, "-c", SERVER_SCRIPT, mode],
            cwd=REPO_ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )
        self._lines: queue.Queue[str] = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()
        self._next_id = 0

    def _pump(self) -> None:
        assert self.process.stdout is not None
        for line in self.process.stdout:
            self._lines.put(line)

    def _send(self, message: dict) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        self.process.stdin.flush()

    def request(self, method: str, params: dict) -> dict:
        self._next_id += 1
        self._send({"id": self._next_id, "method": method, "params": params})
        return json.loads(self._lines.get(timeout=60))

    def notify(self, method: str) -> None:
        self._send({"method": method})

    def close(self) -> None:
        self.process.terminate()
        self.process.wait(timeout=10)


@pytest.fixture
def start_server():
    clients: list[StdioClient] = []

    def start(mode: str) -> StdioClient:
        clients.append(StdioClient(mode))
        return clients[-1]

    yield start
    for client in clients:
        client.close()


def test_handshake_only_lets_a_client_fall_back_from_the_discover_probe(start_server):
    client = start_server("handshake-only")

    probe = client.request("server/discover", DISCOVER_PROBE)
    initialized = client.request("initialize", INITIALIZE)
    client.notify("notifications/initialized")
    tools = client.request("tools/list", {})

    assert probe["error"]["code"] == METHOD_NOT_FOUND
    assert initialized["result"]["protocolVersion"]
    assert [tool["name"] for tool in tools["result"]["tools"]] == ["ping"]


def test_by_default_a_2026_07_28_opening_request_is_still_served(start_server):
    client = start_server("default")

    probe = client.request("server/discover", DISCOVER_PROBE)

    assert "result" in probe


@pytest.mark.parametrize("value", ["true", "TRUE", "1", "yes", " Yes "])
def test_handshake_only_flag_accepts_true_values(value):
    assert stdio_handshake_only_from_env({ENV_VAR: value}) is True


@pytest.mark.parametrize(
    "environ", [{}, {ENV_VAR: ""}, {ENV_VAR: "false"}, {ENV_VAR: "0"}, {ENV_VAR: "no"}]
)
def test_handshake_only_flag_is_off_by_default(environ):
    assert stdio_handshake_only_from_env(environ) is False


def test_handshake_only_flag_rejects_unrecognised_values():
    with pytest.raises(ValueError):
        stdio_handshake_only_from_env({ENV_VAR: "maybe"})
