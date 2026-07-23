"""Local-only Streamable HTTP MCP fixture for transport integration tests."""

import os

from mcp.server.fastmcp import FastMCP


server = FastMCP(
    "bolt-http-fixture",
    host="127.0.0.1",
    port=int(os.environ["MCP_FIXTURE_PORT"]),
    json_response=True,
)


@server.tool()
def read_http_fixture(path: str) -> str:
    """Return a harmless fixture response."""
    return f"http-fixture:{path}"


if __name__ == "__main__":
    server.run(transport="streamable-http")
