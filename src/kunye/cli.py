"""Command-line front end. Every message comes from the catalog (:mod:`kunye.i18n`).

Nothing the user typed is repeated in an error: an argument may be a password pasted in
the wrong place (design §8.2 T1). A crash prints the exception's type only, never its
message, which could quote data.

Database URLs carry passwords, so they are taken from environment variables named with
``--db-env`` and never from the command line, where the shell's history would keep
them. An error about a ``--db-env`` option names it by its position, not by its value.
"""

from __future__ import annotations

import argparse
import codecs
import enum
import importlib.util
import io
import os
import re
import sys
import traceback
from collections.abc import Iterable, Sequence
from typing import NoReturn

from kunye import __version__
from kunye.compare import Comparison, ReportError, compare, load_report
from kunye.i18n import number, t
from kunye.models import Confidence, ScanReport, SourceKind, SourceStatus
from kunye.report import display, render_json, render_text
from kunye.report.compare import render_comparison_json, render_comparison_text
from kunye.report.csv_ import render_csv
from kunye.report.html import render_html
from kunye.report.pdf import render_pdf
from kunye.report.xlsx import render_xlsx
from kunye.scan import MAX_SAMPLE_SIZE, ScanOptions, scan
from kunye.sources.dsn import DB_SCHEMES, DsnError, parse_dsn
from kunye.sources.s3 import S3UrlError, parse_s3_url

_ENV_NAME = re.compile("[A-Za-z_][A-Za-z0-9_]*")
# A connection string in keyword form (libpq "password=…", ODBC "Pwd=…") is not a path:
# shown as a missing file, its password would reach the progress line and the report.
_KEYWORD_PASSWORD = re.compile(r"(?:^|[\s;])(?:password|pwd)\s*=", re.IGNORECASE)
# The driver module each database needs, and the extra that installs it.
_DRIVERS = {SourceKind.POSTGRES: ("psycopg", "postgres"), SourceKind.MYSQL: ("pymysql", "mysql")}
_FORMATS = ("text", "json", "html", "pdf", "csv", "xlsx")
_BINARY_FORMATS = frozenset({"pdf", "xlsx"})
# The module a report format needs, and the extra that installs it.
_REPORT_EXTRAS = {"html": ("jinja2", "html"), "pdf": ("fpdf", "pdf"), "xlsx": ("openpyxl", "xlsx")}


class ExitCode(enum.IntEnum):
    """Process exit codes, documented in both READMEs (design §9.4)."""

    OK = 0
    THRESHOLD = 1  # --fail-on threshold reached
    USAGE = 2  # bad option, missing environment variable, refused input
    SOURCE_ERROR = 3  # a source could not be read at all, or an unexpected error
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
        # argparse's messages quote the offending value; only an option's name is kept.
        prefix = "argument -"
        if message.startswith(prefix) and ": " in message:
            option = message[len("argument ") : message.index(": ")]
            text = t("cli.bad_option", option=display(option))
        else:
            text = t("cli.bad_usage")
        self.print_usage(sys.stderr)
        self.exit(ExitCode.USAGE, t("cli.error", message=text) + "\n")


def _sample_size(text: str) -> int:
    value = int(text)
    if not 1 <= value <= MAX_SAMPLE_SIZE:
        raise argparse.ArgumentTypeError("out of range")  # replaced by cli.bad_option
    return value


def _parsers() -> tuple[argparse.ArgumentParser, dict[str, argparse.ArgumentParser]]:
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
    commands = parser.add_subparsers(title=t("cli.commands_title"), dest="command")
    scan_parser = commands.add_parser(
        "scan",
        help=t("cli.scan.help"),
        description=t("cli.scan.help"),
        formatter_class=_HelpFormatter,
        add_help=False,
    )
    sources = scan_parser.add_argument_group(t("cli.sources_title"))
    sources.add_argument(
        "sources",
        nargs="*",
        metavar=t("cli.scan.source_metavar"),
        help=t("cli.scan.sources_help"),
    )
    sources.add_argument(
        "--db-env",
        action="append",
        default=[],
        metavar=t("cli.scan.db_env_metavar"),
        help=t("cli.scan.db_env_help"),
    )
    scan_options = scan_parser.add_argument_group(t("cli.options_title"))
    scan_options.add_argument("-h", "--help", action="help", help=t("cli.help_help"))
    scan_options.add_argument(
        "--format", choices=_FORMATS, default="text", help=t("cli.scan.format_help")
    )
    scan_options.add_argument(
        "--output", metavar=t("cli.scan.output_metavar"), help=t("cli.scan.output_help")
    )
    scan_options.add_argument(
        "--sample-size",
        type=_sample_size,
        default=ScanOptions().sample_size,
        metavar="N",
        help=t("cli.scan.sample_size_help"),
    )
    scan_options.add_argument(
        "--no-samples", action="store_true", help=t("cli.scan.no_samples_help")
    )
    scan_options.add_argument(
        "--fail-on", choices=[level.value for level in Confidence], help=t("cli.scan.fail_on_help")
    )
    scan_options.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar=t("cli.scan.exclude_metavar"),
        help=t("cli.scan.exclude_help"),
    )
    scan_options.add_argument("--quiet", action="store_true", help=t("cli.scan.quiet_help"))
    scan_parser.usage = _fixed_usage(scan_parser)
    return parser, {"scan": scan_parser, "compare": _compare_parser(commands)}


def _compare_parser(commands: argparse._SubParsersAction[_Parser]) -> argparse.ArgumentParser:
    parser = commands.add_parser(
        "compare",
        help=t("cli.compare.help"),
        description=t("cli.compare.help"),
        formatter_class=_HelpFormatter,
        add_help=False,
    )
    reports = parser.add_argument_group(t("cli.compare.reports_title"))
    reports.add_argument(
        "old", metavar=t("cli.compare.old_metavar"), help=t("cli.compare.old_help")
    )
    reports.add_argument(
        "new", metavar=t("cli.compare.new_metavar"), help=t("cli.compare.new_help")
    )
    options = parser.add_argument_group(t("cli.options_title"))
    options.add_argument("-h", "--help", action="help", help=t("cli.help_help"))
    options.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help=t("cli.compare.format_help"),
    )
    options.add_argument(
        "--output", metavar=t("cli.scan.output_metavar"), help=t("cli.scan.output_help")
    )
    options.add_argument(
        "--fail-on",
        choices=[level.value for level in Confidence],
        help=t("cli.compare.fail_on_help"),
    )
    options.add_argument("--quiet", action="store_true", help=t("cli.scan.quiet_help"))
    parser.usage = _fixed_usage(parser)
    return parser


def _fixed_usage(parser: argparse.ArgumentParser) -> str:
    """The parser's usage line without its prefix, wrapped for the Turkish prefix.

    Python 3.11's parse_known_intermixed_args replaces a missing usage with
    ``format_usage()[7:]``, which assumes the English "usage: " and would leave part of
    "kullanım: " behind; a usage set here is used as it is.
    """
    formatter = parser.formatter_class(prog=parser.prog)
    formatter.add_usage(None, parser._actions, parser._mutually_exclusive_groups)
    text = formatter.format_help().strip()
    return text.removeprefix(t("cli.usage_prefix")).replace("%", "%%")


def _utf8_output() -> None:
    """Write UTF-8 even where the platform picks a narrower encoding for a pipe or file
    (English Windows uses cp1252, which cannot encode Turkish letters such as "ı")."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper) and codecs.lookup(stream.encoding).name != "utf-8":
            stream.reconfigure(encoding="utf-8")


def shown_argument(token: str) -> str:
    """How an unrecognised argument is named in an error: a long option by its name
    before "=", a short option by its letter (its value may follow it directly, as in
    ``-pPASSWORD``), anything else not at all."""
    if token.startswith("--"):
        return display(token.split("=", 1)[0])
    if token.startswith("-"):
        return display(token[:2])
    return "…"


def _usage_error(parser: argparse.ArgumentParser, message: str) -> int:
    parser.print_usage(sys.stderr)
    print(t("cli.error", message=message), file=sys.stderr)
    return ExitCode.USAGE


def _source_problem(sources: Sequence[str]) -> str | None:
    """Why a positional source cannot be scanned: a URL other than a good ``s3://`` one,
    a connection string, or an S3 URL without boto3."""
    schemes = [source.split("://", 1)[0].lower() for source in sources if "://" in source]
    if any(scheme in DB_SCHEMES for scheme in schemes):
        return t("cli.positional_dsn")
    if any(_KEYWORD_PASSWORD.search(source) for source in sources):
        return t("cli.positional_dsn")
    if any(scheme != "s3" for scheme in schemes):
        return t("cli.url_source")
    for source in sources:
        if "://" not in source:
            continue
        try:
            parse_s3_url(source)
        except S3UrlError:
            return t("cli.s3_bad_url")
    if schemes and importlib.util.find_spec("boto3") is None:
        return t("cli.missing_extra", extra="s3")
    return None


def _database_urls(variables: Sequence[str]) -> tuple[list[str], str | None]:
    """The URLs held by the ``--db-env`` variables, or why one cannot be used."""
    urls: list[str] = []
    kinds: list[SourceKind] = []
    for position, name in enumerate(variables, 1):
        if not _ENV_NAME.fullmatch(name):
            return [], t("cli.db_env_bad_name", position=position)
        value = os.environ.get(name, "")
        if not value:
            return [], t("cli.db_env_missing", position=position)
        try:
            kinds.append(parse_dsn(value).kind)
        except DsnError:
            return [], t("cli.db_env_bad_url", position=position)
        urls.append(value)
    for kind in kinds:
        module, extra = _DRIVERS[kind]
        if importlib.util.find_spec(module) is None:
            return [], t("cli.missing_extra", extra=extra)
    return urls, None


def _format_problem(form: str, output: str | None) -> str | None:
    """Why the report cannot be written in ``form``, found before anything is scanned."""
    if form in _BINARY_FORMATS and output is None:
        return t("cli.binary_needs_output", format=form)
    needed = _REPORT_EXTRAS.get(form)
    if needed is not None and importlib.util.find_spec(needed[0]) is None:
        return t("cli.missing_extra", extra=needed[1])
    return None


def _render(report: ScanReport, form: str) -> bytes:
    if form == "pdf":
        return render_pdf(report)
    if form == "xlsx":
        return render_xlsx(report)
    renderers = {"json": render_json, "html": render_html, "csv": render_csv}
    return renderers.get(form, render_text)(report).encode("utf-8")


def _to_stdout(data: bytes, form: str) -> None:
    """CSV goes out as the bytes it is, so that Windows does not turn each CRLF into
    CR CR LF; the other text formats take the platform's line ends."""
    buffer = getattr(sys.stdout, "buffer", None)
    if form == "csv" and buffer is not None:
        sys.stdout.flush()
        buffer.write(data)
        buffer.flush()
    else:
        sys.stdout.write(data.decode("utf-8"))
        sys.stdout.flush()


def _progress(message: str, quiet: bool) -> None:
    if not quiet:
        print(message, file=sys.stderr)


def _write(path: str, data: bytes) -> None:
    """Write the report readable by its owner only (it says where personal data is).
    It is rendered whole before the file is opened, so a report that fails to render
    leaves an old file as it was."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0)
    with open(os.open(path, flags, 0o600), "wb") as stream:
        if sys.platform != "win32":
            os.fchmod(stream.fileno(), 0o600)  # O_CREAT's mode does not apply to an old file
        stream.write(data)


def _exit_code(report: ScanReport, fail_on: str | None) -> int:
    if any(source.status is SourceStatus.FAILED for source in report.sources):
        return ExitCode.SOURCE_ERROR
    if fail_on is not None:
        threshold = Confidence(fail_on).rank
        found = report.summary.detections
        if any(count for level, count in found.items() if level.rank >= threshold):
            return ExitCode.THRESHOLD
    return ExitCode.OK


def _output_problem(output: str | None) -> str | None:
    if output is None or os.path.isdir(os.path.dirname(os.path.abspath(output))):
        return None
    return t("cli.output_dir_missing")


def _deliver(data: bytes, form: str, output: str | None, quiet: bool) -> int | None:
    """Write the report to its file or to stdout; an exit code only if that failed."""
    try:
        if output is None:
            _to_stdout(data, form)
        else:
            _write(output, data)
    except OSError as error:
        print(t("cli.output_error", error=type(error).__name__), file=sys.stderr)
        return ExitCode.USAGE
    if output is not None:
        _progress(t("cli.written", path=display(output)), quiet)
    return None


def _compare_exit_code(result: Comparison, fail_on: str | None) -> int:
    """1 when a detection at or above ``fail_on`` is new or rose in confidence."""
    if fail_on is None:
        return ExitCode.OK
    threshold = Confidence(fail_on).rank
    for difference in result.differences:
        new, old = difference.new, difference.old
        rose = old is None or (new is not None and new.confidence.rank > old.confidence.rank)
        if new is not None and new.confidence.rank >= threshold and rose:
            return ExitCode.THRESHOLD
    return ExitCode.OK


def _compare(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    reports: list[ScanReport] = []
    for position, path in enumerate((args.old, args.new), 1):
        try:
            reports.append(load_report(path))
        except ReportError as error:
            problem = t(f"compare.problem.{error.problem.value}")
            message = t("cli.compare.bad_report", position=position, problem=problem)
            return _usage_error(parser, message)
    output_problem = _output_problem(args.output)
    if output_problem is not None:
        return _usage_error(parser, output_problem)
    result = compare(reports[0], reports[1])
    render = render_comparison_json if args.format == "json" else render_comparison_text
    failed = _deliver(render(result).encode("utf-8"), args.format, args.output, args.quiet)
    return _compare_exit_code(result, args.fail_on) if failed is None else failed


def _scan(args: argparse.Namespace, sources: Sequence[str]) -> int:
    quiet: bool = args.quiet
    options = ScanOptions(
        sample_size=args.sample_size,
        include_samples=not args.no_samples,
        exclude=tuple(args.exclude),
        on_source=lambda location: _progress(t("cli.scanning", location=display(location)), quiet),
    )
    report = scan(sources, options)
    data = _render(report, args.format)
    summary = report.summary
    done = t(
        "cli.done",
        containers=number(summary.containers),
        fields=number(summary.fields_scanned),
        found=number(sum(summary.detections.values())),
    )
    _progress(done, quiet)
    failed = _deliver(data, args.format, args.output, quiet)
    return _exit_code(report, args.fail_on) if failed is None else failed


def _internal_error(error: Exception) -> int:
    print(t("cli.internal_error", error=type(error).__name__), file=sys.stderr)
    if os.environ.get("KUNYE_DEBUG") == "1":
        for frame in traceback.extract_tb(error.__traceback__):
            line = str(frame.lineno)
            print(
                t("cli.debug_frame", file=frame.filename, line=line, function=frame.name),
                file=sys.stderr,
            )
    return ExitCode.SOURCE_ERROR


def main(argv: Sequence[str] | None = None) -> int:
    _utf8_output()
    arguments = sys.argv[1:] if argv is None else list(argv)
    parser, commands = _parsers()
    command = arguments[0] if arguments[:1] and arguments[0] in commands else None
    try:
        if command is not None:
            # Intermixed, so that sources may follow options: kunye scan a --quiet b.
            args, unknown = commands[command].parse_known_intermixed_args(arguments[1:])
            args.command = command
        else:
            args, unknown = parser.parse_known_args(arguments)
    except SystemExit as exc:  # --help, --version and usage errors end here
        return int(exc.code or 0)
    if args.command is None and not unknown:
        return _usage_error(parser, t("cli.no_command"))
    used = commands.get(args.command, parser)
    if unknown:
        shown = ", ".join(shown_argument(token) for token in unknown)
        return _usage_error(used, t("cli.unknown_arguments", arguments=shown))
    try:
        return _compare(used, args) if args.command == "compare" else _run_scan(used, args)
    except KeyboardInterrupt:
        print(t("cli.interrupted"), file=sys.stderr)
        return ExitCode.INTERRUPTED
    except Exception as error:  # never a traceback: its message could quote data
        return _internal_error(error)


def _run_scan(scan_parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    """Check the scan's arguments, all before anything is read, then scan."""
    if not args.sources and not args.db_env:
        return _usage_error(scan_parser, t("cli.no_sources"))
    problem = _source_problem(args.sources)
    if problem is not None:
        return _usage_error(scan_parser, problem)
    urls, problem = _database_urls(args.db_env)
    if problem is None:
        problem = _format_problem(args.format, args.output)
    if problem is not None:
        return _usage_error(scan_parser, problem)
    problem = _output_problem(args.output)
    if problem is not None:
        return _usage_error(scan_parser, problem)
    return _scan(args, [*args.sources, *urls])
