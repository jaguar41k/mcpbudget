"""Local measurement of MCP tool definitions."""

from importlib.metadata import version

DISTRIBUTION_NAME = "mcpbudget-cli"


def package_version() -> str:
    """Return the installed version of the MCPBudget distribution."""
    return version(DISTRIBUTION_NAME)
