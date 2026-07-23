from __future__ import annotations

import os
from pathlib import Path
import socket
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import time

import pytest

from bolt_core.mcp_client_manager import McpClientManager
from bolt_core.mcp_policy import McpToolPolicyError
from bolt_core.mcp_registry import McpServerConfig


class _FixtureRegistry:
    def __init__(self, config: McpServerConfig) -> None:
        self._config = config

    def get(self, server_id: str) -> McpServerConfig:
        if server_id != self._config.server_id:
            raise KeyError(server_id)
        return self._config


def _port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def _wait_for_port(port: int) -> None:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return
        except OSError:
            time.sleep(0.05)
    raise AssertionError("fixture MCP HTTP server did not start")


def test_managed_streamable_http_client_uses_official_sdk_transport():
    port = _port()
    fixture = Path(__file__).parent / "fixtures" / "fake_mcp_http_server.py"
    environment = {**os.environ, "MCP_FIXTURE_PORT": str(port)}
    process = subprocess.Popen(
        [sys.executable, "-u", str(fixture)], env=environment,
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
    )
    try:
        _wait_for_port(port)
        config = McpServerConfig(
            server_id="http_fixture",
            transport="streamable_http",
            command=None,
            args=(),
            cwd=None,
            env_credential_refs={},
            url=f"http://127.0.0.1:{port}/mcp",
            source="fixture",
            version="1.0.0",
            artifact_sha256="0" * 64,
            scope="workspace",
            allowed_tools=("read_http_fixture",),
        )
        manager = McpClientManager(_FixtureRegistry(config), workspace=Path(__file__).parent)

        result = manager.call_tool("http_fixture", "read_http_fixture", {"path": "README.md"})

        assert result["allowed"] is True
        assert "http-fixture:README.md" in result["output"]
    finally:
        process.terminate()
        process.wait(timeout=5)


def test_managed_streamable_http_client_rejects_redirect_response():
    class RedirectHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:9/private")
            self.end_headers()

        def log_message(self, _format, *_args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), RedirectHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        config = McpServerConfig(
            server_id="redirect_fixture",
            transport="streamable_http",
            command=None,
            args=(),
            cwd=None,
            env_credential_refs={},
            url=f"http://127.0.0.1:{server.server_port}/mcp",
            source="fixture",
            version="1.0.0",
            artifact_sha256="0" * 64,
            scope="workspace",
            allowed_tools=("read_http_fixture",),
        )
        manager = McpClientManager(_FixtureRegistry(config), workspace=Path(__file__).parent)

        with pytest.raises(McpToolPolicyError, match="transport failed"):
            manager.call_tool("redirect_fixture", "read_http_fixture", {})
    finally:
        server.shutdown()
        thread.join(timeout=5)
