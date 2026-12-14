"""Parse explicitly selected TOML files before starting any MCP connection."""

import tomllib
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from .models import InspectionError, safe_identifier

MAX_CONFIG_BYTES = 1 * 1024 * 1024
MAX_URL_LENGTH = 2048


def read_toml_file(path: Path) -> dict[str, object]:
    """Read and parse a bounded UTF-8 TOML file without unbounded memory allocation."""
    with path.open("rb") as stream:
        raw = stream.read(MAX_CONFIG_BYTES + 1)
    if len(raw) > MAX_CONFIG_BYTES:
        raise InspectionError("config", "Configuration file exceeds the 1 MiB limit.")
    return tomllib.loads(raw.decode("utf-8"))


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class _Connection(_Strict):
    timeout_seconds: float = Field(default=30.0, gt=0, le=300)
    max_pages: int = Field(default=100, ge=1, le=1000)


class StdioServer(_Connection):
    transport: Literal["stdio"]
    command: str = Field(min_length=1)
    args: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_arguments(self) -> Self:
        if not self.command.strip() or any("\0" in s for s in [self.command, *self.args]):
            raise ValueError("Invalid command or arguments")
        return self


class HttpServer(_Connection):
    transport: Literal["streamable_http"]
    url: str

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        # Keep the target explicit. No query credentials, fragments or URL userinfo.
        if (
            not value
            or len(value) > MAX_URL_LENGTH
            or any(c.isspace() or not c.isprintable() or c in "\\?#" for c in value)
        ):
            raise ValueError("Unexpected URL character")
        parts = urlsplit(value)
        if (
            not parts.hostname
            or parts.username is not None
            or parts.password is not None
            or parts.port == 0
        ):
            raise ValueError("Invalid origin")
        if parts.scheme != "https" and not (
            parts.scheme == "http" and parts.hostname in {"localhost", "127.0.0.1", "::1"}
        ):
            raise ValueError("HTTPS required outside loopback")
        return value


ServerConfig = Annotated[StdioServer | HttpServer, Field(discriminator="transport")]


class TokenizerConfig(_Strict):
    encoding: Literal["o200k_base", "cl100k_base"] | None = None
    model: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def check_selection(self) -> Self:
        if self.encoding is not None and self.model is not None:
            raise ValueError("Choose only one tokenizer selector")
        return self


Count = Annotated[int, Field(ge=0, le=2**53 - 1)]
Label = Annotated[str, Field(pattern=r"^[a-zA-Z0-9._-]{1,80}$")]


class ToolBudget(_Strict):
    tool_tokens: Count | None = None
    max_growth_tokens: Count | None = None
    max_growth_percent: float | None = Field(default=None, ge=0)


class Budgets(ToolBudget):
    total_schema_tokens: Count | None = None
    allow_additions: bool | list[str] = True
    allow_removals: bool | list[str] = True
    tools: dict[str, ToolBudget] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_policy(self) -> Self:
        for rule in (self.allow_additions, self.allow_removals):
            if isinstance(rule, list) and (
                len(rule) != len(set(rule)) or not all(map(safe_identifier, rule))
            ):
                raise ValueError("Invalid tool list")
        for name, override in self.tools.items():
            if not safe_identifier(name) or not override.model_fields_set:
                raise ValueError("Invalid tool override")
        return self

    def limits_for(self, name: str) -> ToolBudget:
        defaults = self.model_dump(include=set(ToolBudget.model_fields))
        if name in self.tools:
            defaults.update(self.tools[name].model_dump(exclude_none=True))
        return ToolBudget(**defaults)

    def require_policy(self) -> None:
        if not (self.model_fields_set - {"tools"} or self.tools):
            raise InspectionError(
                "config", "Configure at least one policy in [budgets] before check."
            )


class Config(_Strict):
    version: int = Field(ge=1, le=1)
    server_id: Label = "local"
    revision: Label | None = None
    fixture_id: Label | None = None
    server: ServerConfig
    tokenizer: TokenizerConfig = Field(default_factory=TokenizerConfig)
    budgets: Budgets = Field(default_factory=Budgets)


def load_config(path: Path) -> Config:
    try:
        return Config.model_validate(read_toml_file(path))
    except InspectionError:
        raise
    except OSError:
        raise InspectionError("config", "Cannot read the specified configuration file.") from None
    except ValidationError as exc:
        # ValidationError text can include secrets from the entire TOML document.
        error = exc.errors(include_input=False, include_context=False)[0]
        field = str(error["loc"][-1]) if error["loc"] else ""
        hints = {
            "version": "Set version = 1.",
            "server_id": "Use a short identifier with letters, digits, dot, dash or underscore.",
            "server": "Set [server] transport to stdio or streamable_http.",
            "stdio": "Check the executable and arguments.",
            "command": "Set server.command to a nonempty executable name.",
            "args": "Set server.args to an array of strings.",
            "url": "Use an HTTPS or loopback HTTP URL without credentials, query or fragment.",
            "timeout_seconds": "Set server.timeout_seconds above 0 and at most 300.",
            "max_pages": "Set server.max_pages to an integer from 1 through 1000.",
            "tokenizer": "Choose either tokenizer.encoding or tokenizer.model.",
            "model": "Use a nonempty model name.",
            "encoding": "Use o200k_base or cl100k_base.",
        }
        message = hints.get(field, "Check field names and types against the example TOML.")
        if "budgets" in error["loc"]:
            message = "Check [budgets] keys, nonnegative limits, distinct tool names and overrides."
        elif error["type"] == "extra_forbidden":
            message = "Unknown configuration option. Check the allowed keys for this transport."
        elif "args" in error["loc"]:
            message = hints["args"]
        raise InspectionError("config", message) from None
    except (ValueError, RecursionError):
        raise InspectionError(
            "config", "Expected valid UTF-8 TOML without duplicate keys."
        ) from None
