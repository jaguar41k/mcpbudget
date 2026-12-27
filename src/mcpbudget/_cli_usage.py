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
from typer.core import TyperCommand, TyperGroup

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


class StabilityCommand(TyperCommand):
    """Reject duplicate single-use options using the actual Typer parser grammar."""

    def parse_args(self, ctx: Context, args: list[str]) -> list[str]:
        if not ctx.resilient_parsing:
            _, _, order = self.make_parser(ctx).parse_args(list(args))
            seen: set[str] = set()
            for parameter in order:
                name = parameter.name
                if name is None or name == "fail_on":
                    continue
                if name in seen:
                    raise BadOptionUsage("", "A single-use stability option was repeated.", ctx=ctx)
                seen.add(name)
        return super().parse_args(ctx, args)


class ABCommand(TyperCommand):
    """Reject repeated single-use options using the actual leaf command grammar."""

    def parse_args(self, ctx: Context, args: list[str]) -> list[str]:
        if not ctx.resilient_parsing:
            _, _, order = self.make_parser(ctx).parse_args(list(args))
            seen: set[str] = set()
            for parameter in order:
                name = parameter.name
                if name is None:
                    continue
                if name in seen:
                    raise BadOptionUsage("", "A single-use A/B option was repeated.", ctx=ctx)
                seen.add(name)
        return super().parse_args(ctx, args)


def _ab_requested(command: Command, args: list[str]) -> bool:
    if not isinstance(command, TyperGroup):
        return False
    _, remainder = _parsed_options(command, args)
    index = next(
        (i for i, word in enumerate(remainder) if not word.startswith("-")), len(remainder)
    )
    if index == len(remainder):
        return False
    name = remainder[index]
    child = command.commands.get(name)
    if name == "ab" and isinstance(child, TyperGroup):
        return True
    if name == "workload" and child is not None:
        return _ab_requested(child, remainder[index + 1 :])
    return False


def _stability_requested(command: Command, args: list[str]) -> bool:
    # Only the new subcommand receives safe text usage messages. The older CLI
    # retains its current text and JSON behavior verbatim.
    _, remainder = _parsed_options(command, args)
    child = next((name for name in remainder if not name.startswith("-")), None)
    return (
        isinstance(command, TyperGroup)
        and child == "stability"
        and isinstance(command.commands.get(child), StabilityCommand)
    )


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
        raw = list(sys.argv[1:] if args is None else args)
        requested = _json_requested(self, raw) if standalone_mode else False
        stability = _stability_requested(self, raw) if standalone_mode else False
        ab = _ab_requested(self, raw) if standalone_mode else False
        if not standalone_mode or not (requested or stability or ab):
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
            if ab:
                from ._ab_output import emit_error as emit_ab_error

                emit_ab_error("usage", _safe_message(exc), requested)
            elif stability:
                from ._stability_output import emit_error

                emit_error("usage", _safe_message(exc), requested)
            elif requested:
                typer.echo(
                    json.dumps(
                        {"error": {"code": "usage", "message": _safe_message(exc)}},
                        separators=(",", ":"),
                    )
                )
            else:
                typer.echo(f"MCPBudget [usage] {_safe_message(exc)}", err=True)
            raise SystemExit(2) from None
        except (OSError, SystemExit) as exc:
            # Typer itself can handle EPIPE during help/dispatch by exiting 1.
            # That is not a verified stability policy violation. Normal report
            # exit 1 is returned (rather than raised) by non-standalone main.
            if not (stability or ab) or (isinstance(exc, SystemExit) and exc.code in (0, None)):
                raise
            from ._stability_output import diagnostic

            if ab:
                diagnostic("MCPBudget [write] Verified A/B could not complete its output.")
            else:
                diagnostic(
                    "MCPBudget [write] Catalog stability command could not complete its output."
                )
            raise SystemExit(2) from None
        if ab and exit_code == 130:
            from ._stability_output import diagnostic

            diagnostic("MCPBudget [cancelled] Verified A/B was interrupted before command exit.")
            raise SystemExit(2)
        if stability and exit_code == 130:
            # A cancellation during Typer parsing/dispatch, outside the normal
            # observation/output handlers. Do not append possibly duplicate JSON.
            from ._stability_output import diagnostic

            diagnostic(
                "MCPBudget [cancelled] Catalog stability was interrupted before command exit."
            )
            raise SystemExit(2)
        raise SystemExit(exit_code)
