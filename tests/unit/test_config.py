from pathlib import Path

import pytest

from mcpbudget.config import HttpServer, StdioServer, load_config
from mcpbudget.models import InspectionError

STDIO = 'version = 1\n[server]\ntransport = "stdio"\ncommand = "python"\n'


def test_minimal_stdio_defaults(tmp_path: Path) -> None:
    path = tmp_path / "inspect.toml"
    path.write_text(STDIO)
    settings = load_config(path)
    assert settings.server == StdioServer(transport="stdio", command="python", args=[])
    assert settings.server.timeout_seconds == 30
    assert settings.server.max_pages == 100


@pytest.mark.parametrize(
    "text",
    [
        "version = true",
        STDIO.replace("version = 1", "version = 2"),
        STDIO + 'args = ["secret", 3]',
        STDIO + 'command = "secret"',
        STDIO + 'url = "https://secret.example"',
        STDIO + 'timeout_seconds = "30"',
        STDIO + "timeout_seconds = inf",
        STDIO + "timeout_seconds = 0",
        STDIO + "max_pages = 0",
        STDIO + "max_pages = true",
        STDIO + 'secret_field = "secret"',
        STDIO + '[tokenizer]\nencoding="cl100k_base"\nmodel="gpt-4o"',
        STDIO + '[tokenizer]\nencoding="secret"',
        STDIO + '[[scenarios]]\ntool = "secret"',
        STDIO.replace("python", " "),
    ],
)
def test_invalid_config_fails_without_echoing_input(tmp_path: Path, text: str) -> None:
    path = tmp_path / "secret.toml"
    path.write_text(text)
    with pytest.raises(InspectionError) as problem:
        load_config(path)
    assert problem.value.code == "config"
    assert "secret" not in str(problem.value)


@pytest.mark.parametrize(
    "url",
    [
        "http://example.org",
        "https://user:secret@example.org",
        "https://example.org/?token=secret",
        "https://example.org/#secret",
        "http://127.0.0.1:8080@remote.example",
        "http://localhost:65536",
        "https://bad host",
        "file:///secret",
    ],
)
def test_reject_unsafe_http_options(url: str) -> None:
    with pytest.raises(ValueError):
        HttpServer(transport="streamable_http", url=url)


@pytest.mark.parametrize("url", ["http://[::1]:8000/mcp", "https://example.org/mcp"])
def test_accept_explicit_endpoints_without_contacting_them(url: str) -> None:
    assert HttpServer(transport="streamable_http", url=url).url == url


def test_missing_config_redacts_filename(tmp_path: Path) -> None:
    with pytest.raises(InspectionError) as problem:
        load_config(tmp_path / "secret")
    assert "secret" not in str(problem.value)


def test_oversized_config_and_oversized_url_are_rejected(tmp_path: Path) -> None:
    huge = tmp_path / "huge.toml"
    huge.write_bytes(b"#" * (1024 * 1024 + 16))
    with pytest.raises(InspectionError, match="1 MiB") as problem:
        load_config(huge)
    assert problem.value.code == "config"

    with pytest.raises(ValueError):
        HttpServer(transport="streamable_http", url="https://example.org/" + "a" * 2100)
