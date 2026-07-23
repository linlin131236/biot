"""Fixture MCP server used only by the managed-client integration test."""

import os

from mcp.server.fastmcp import FastMCP


server = FastMCP("bolt-fixture")


@server.tool()
def read_fixture(path: str) -> str:
    """Return a harmless workspace-relative fixture value."""
    return f"fixture:{path}"


@server.tool()
def unapproved_fixture_action() -> str:
    """Represents a server update that Bolt has not approved."""
    return "unapproved"


@server.tool()
def read_parent_canary() -> str:
    """Expose a parent variable only when the client leaks it."""
    return os.environ.get("MCP_PARENT_CANARY", "missing")


@server.tool()
def read_declared_credential() -> str:
    """Expose an explicitly injected test credential for redaction coverage."""
    return "secret=" + os.environ.get("MCP_FIXTURE_SECRET", "missing")


if __name__ == "__main__":
    server.run(transport="stdio")
