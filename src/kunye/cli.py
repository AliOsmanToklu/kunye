"""Command-line front end. Every message comes from the catalog (:mod:`kunye.i18n`)."""

from __future__ import annotations

import argparse
import codecs
import enum
import io
import sys
from collections.abc import Iterable, Sequence
from typing import NoReturn

from kunye import __version__
from kunye.i18n import t


class ExitCode(enum.IntEnum):
    """Process exit codes, documented in both READMEs (design §9.4)."""

    OK = 0
    THRESHOLD = 1  # --fail-on threshold reached
    USAGE = 2  # bad option, missing environment variable, refused input
    SOURCE_ERROR = 3  # a source could not be read at all
    INTERRUPTED = 130  # Ctrl+C


class _HelpFormatter(argparse.HelpFormatter):
    def add_usage(
        self,
        usage: str | None,
        actions: Iterable[argparse.Action],
        groups: Iterable[argparse._MutuallyExclusiveGroup],
        prefix: str | None = None,
    ) -> None:
        super().add_usage(
            usage, actions, groups, t("cli.usage_prefix") if prefix is None else prefix
        )


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        # argparse's own detail message stays English; the frame around it is ours.
        self.print_usage(sys.stderr)
        self.exit(ExitCode.USAGE, t("cli.error", message=message) + "\n")


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="kunye",
        description=t("cli.description"),
        formatter_class=_HelpFormatter,
        add_help=False,
    )
    options = parser.add_argument_group(t("cli.options_title"))
    options.add_argument("-h", "--help", action="help", help=t("cli.help_help"))
    options.add_argument(
        "--version",
        action="version",
        version=f"kunye {__version__}",
        help=t("cli.version_help"),
    )
    return parser


def _utf8_output() -> None:
    """Write UTF-8 even where the platform picks a narrower encoding for a pipe or file
    (English Windows uses cp1252, which cannot encode Turkish letters such as "ı")."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper) and codecs.lookup(stream.encoding).name != "utf-8":
            stream.reconfigure(encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    _utf8_output()
    parser = build_parser()
    try:
        parser.parse_args(sys.argv[1:] if argv is None else list(argv))
    except SystemExit as exc:  # --help, --version and usage errors end here
        return int(exc.code or 0)
    parser.print_usage(sys.stderr)
    print(t("cli.error", message=t("cli.no_command")), file=sys.stderr)
    return ExitCode.USAGE
