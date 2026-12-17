"""Convert Typer usage errors to the CLI's opt-in JSON envelope."""

import json
import sys
from collections.abc import Sequence
from typing import Any

import typer
from typer._click.core import Command, Context
from typer._click.exceptions import (
    BadOptionUsage,
    BadParameter,
    MissingParameter,
    NoSuchOption,
    UsageError,
)
from typer._click.globals import get_current_context
from typer.core import TyperGroup

_INHERITED_JSON = "mcpbudget_json"


def inherit_json(ctx: typer.Context, as_json: bool) -> None:
    if as_json:
        ctx.meta[_INHERITED_JSON] = True


def use_json(as_json: bool) -> bool:
    ctx = get_current_context(silent=True)
    return as_json or (ctx is not None and ctx.meta.get(_INHERITED_JSON) is True)


def _parsed_options(
    command: Command, args: list[str], *, unknown_command_tail: bool = False
) -> tuple[bool, list[str]]:
    # Typer 0.29 vendors this parser. Ask the same command grammar for raw
    # options without conversions, callbacks, or help/version side effects.
    with command.context_class(
        command,
        allow_interspersed_args=unknown_command_tail or command.allow_interspersed_args,
        ignore_unknown_options=True,
        resilient_parsing=True,
    ) as ctx:
        values, remainder, _ = command.make_parser(ctx).parse_args(list(args))
    return values.get("as_json") is True, remainder


def _json_requested(command: Command, args: list[str]) -> bool:
    requested, remainder = _parsed_options(command, args)
    if requested or not isinstance(command, TyperGroup):
        return requested
    if not remainder:
        return False

    # A usage error may leave unknown options ahead of the subcommand. They
    # carry no declared value. A known child, if present, still has its own
    # grammar, in particular options that consume a literal "--json" value.
    index = next(
        (i for i, word in enumerate(remainder) if not word.startswith("-")),
        len(remainder),
    )
    if index == len(remainder):
        return False
    name, tail = remainder[index], remainder[index + 1 :]
    child = command.commands.get(name)
    if child is None:
        # No child grammar exists. Recognize standalone --json in this tail
        # only; '--' still terminates options in the Typer parser.
        return _parsed_options(command, tail, unknown_command_tail=True)[0]
    return _json_requested(child, tail)


def _safe_message(exc: UsageError) -> str:
    # Typer's messages may contain argv values or names; never interpolate them.
    if isinstance(exc, MissingParameter):
        return "Missing required argument or option."
    if isinstance(exc, NoSuchOption):
        return "Unknown option."
    if isinstance(exc, BadOptionUsage):
        return "An option is missing a value or does not take one."
    if isinstance(exc, BadParameter):
        return "Invalid argument or option value."
    return "Unknown command or invalid arguments."


class JsonUsageGroup(TyperGroup):
    def parse_args(self, ctx: Context, args: list[str]) -> list[str]:
        if (
            not args
            and self.no_args_is_help
            and not ctx.resilient_parsing
            and ctx.meta.get(_INHERITED_JSON) is True
        ):
            # Don't construct NoArgsIsHelpError: Rich can render help while
            # that exception is being created, before main sees the error.
            ctx.fail("Missing command.")
        return super().parse_args(ctx, args)

    def main(
        self,
        args: Sequence[str] | None = None,
        prog_name: str | None = None,
        complete_var: str | None = None,
        standalone_mode: bool = True,
        windows_expand_args: bool = True,
        **extra: Any,
    ) -> Any:
        if not standalone_mode or not _json_requested(
            self, list(sys.argv[1:] if args is None else args)
        ):
            return super().main(
                args=args,
                prog_name=prog_name,
                complete_var=complete_var,
                standalone_mode=standalone_mode,
                windows_expand_args=windows_expand_args,
                **extra,
            )

        try:
            exit_code = super().main(
                args=args,
                prog_name=prog_name,
                complete_var=complete_var,
                standalone_mode=False,
                windows_expand_args=windows_expand_args,
                **extra,
            )
        except UsageError as exc:
            typer.echo(
                json.dumps(
                    {"error": {"code": "usage", "message": _safe_message(exc)}},
                    separators=(",", ":"),
                )
            )
            raise SystemExit(2) from None
        raise SystemExit(exit_code)
