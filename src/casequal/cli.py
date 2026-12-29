"""Command line."""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

from . import __version__, matpower, psse
from .checks import BY_ID, CHECKS, REPORT_URL, check
from .model import Case, CaseError
from .report import as_csv, as_json, as_text

EXIT_CODES = """exit codes:
  0  nothing found
  1  at least one finding that hasn't been accepted
  2  the file or the command can't be read
"""


def load(path: Path) -> Case:
    try:
        text = path.read_bytes().decode("utf-8", errors="replace")
    except OSError as error:
        raise CaseError(f"can't open it: {error.strerror or error}") from None
    ending = path.suffix.lower()
    if ending == ".m":
        return matpower.read(text, str(path))
    if ending == ".raw":
        return psse.read(text, str(path))
    raise CaseError("the name should end in .m (MATPOWER) or .raw (PSS/E)")


def load_accepted(path: Path) -> dict[tuple[str, str], str]:
    """Reads the findings someone has looked at and accepted: columns check, item and reason."""
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            rows = csv.DictReader(handle)
            missing = {"check", "item", "reason"} - set(rows.fieldnames or [])
            if missing:
                raise CaseError(f"it needs the columns check, item and reason, and has no {', '.join(sorted(missing))}")
            accepted = {}
            for row in rows:
                name, item, reason = ((row[x] or "").strip() for x in ("check", "item", "reason"))
                if not reason:  # copied from a report, and nobody has given a reason yet
                    continue
                if name not in BY_ID:
                    raise CaseError(f"line {rows.line_num}: there is no check called {name!r}")
                accepted[name, item] = reason
            return accepted
    except (OSError, UnicodeDecodeError, csv.Error) as error:
        raise CaseError(f"can't read it: {error}") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="casequal", description="Check a power grid model file for data errors, using NERC's published case quality metrics. "
        "This isn't a NERC product.", epilog=EXIT_CODES, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("check", help="check a model file", epilog=EXIT_CODES,
                              formatter_class=argparse.RawDescriptionHelpFormatter)
    run.add_argument("file", type=Path, help="a MATPOWER .m or PSS/E .raw file")
    run.add_argument("--only", action="append", default=[], metavar="CHECK", help="make only this check (repeatable)")
    run.add_argument("--accept", type=Path, metavar="CSV", help="findings already looked at, with columns check, item and reason")
    run.add_argument("--include-out-of-service", action="store_true",
                     help="also check the ratings, impedances and limits of equipment that is switched off")
    run.add_argument("--all", action="store_true", help="show every finding, not only the first five of each check")
    run.add_argument("--report", choices=("text", "json", "csv"), default="text")
    run.add_argument("-o", "--output", type=Path, help="write the report here instead of the screen")

    commands.add_parser("list", help="list the checks")

    args = parser.parse_args(argv)
    if args.command == "list":
        for item in CHECKS:
            print(f"{item.number or '-':>2}  {item.id:<18} {item.title}: {item.meaning}")
        print(f"\nNumbers are NERC's. Source: {REPORT_URL}")
        return 0
    unknown = [name for name in args.only if name not in BY_ID]
    if unknown:
        return _fail(f"there is no check called {unknown[0]!r}. 'casequal list' shows them")
    try:
        accepted = load_accepted(args.accept) if args.accept else {}
    except CaseError as error:
        return _fail(f"{args.accept}: {error}")
    try:
        case = load(args.file)
    except CaseError as error:
        return _fail(f"{args.file}: {error}")
    outcome = check(case, set(args.only) or None, args.include_out_of_service, accepted)
    text = {"text": as_text, "json": as_json, "csv": as_csv}[args.report](outcome, 0 if args.all else 5)
    if args.output:
        try:
            args.output.write_text(text, encoding="utf-8", newline="")
        except OSError as error:
            return _fail(f"can't write {args.output}: {error.strerror or error}")
        print(f"Report written to {args.output}")
    else:
        sys.stdout.write(text)
    unused = set(accepted) - {(f.check, f.item) for r in outcome.results for f in r.findings}
    if unused and not args.only:
        print(f"casequal: {len(unused)} accepted findings no longer show up, such as {' '.join(min(unused))}", file=sys.stderr)
    return 1 if outcome.open else 0


def _fail(message: str) -> int:
    print(f"casequal: {message}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
