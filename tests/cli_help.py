"""Read visible option names without changing the environment of the CLI."""

import re


def visible_help(output: str) -> str:
    # Typer enables Rich styling on GitHub Actions. Even NO_COLOR permits
    # emphasis between the two hyphens of a flag. Remove SGR sequences only.
    return re.sub(r"\x1b\[[0-9;]*m", "", output)
