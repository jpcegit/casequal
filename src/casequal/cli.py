"""Command line."""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

from . import __version__, compare, demand, matpower, psse
from .checks import BY_ID, CHECKS, REPORT_URL, check
from .model import Case, CaseError
from .report import as_csv, as_json, as_text

EXIT_CODES = """exit codes:
  0  nothing found
  1  at least one finding that hasn't been accepted
  2  the file or the command can't be read
"""


COMPARE_CODES = """exit codes:
  0  no differences
  1  differences
  2  a file or the command can't be read, or the files aren't versions of one model
"""

DEMAND_CODES = """exit codes:
  0  the model's load is inside the recorded range
  1  it is outside
  2  a file or the command can't be read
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

    versions = commands.add_parser("compare", help="compare a model with an older version of itself", epilog=COMPARE_CODES,
                                   formatter_class=argparse.RawDescriptionHelpFormatter)
    versions.add_argument("old", type=Path, help="the older file")
    versions.add_argument("new", type=Path, help="the newer file, of the same kind")
    versions.add_argument("--all", action="store_true", help="show every change, not only the first five of each kind")
    versions.add_argument("--report", choices=("text", "json", "csv"), default="text")
    versions.add_argument("-o", "--output", type=Path, help="write the report here instead of the screen")

    recorded = commands.add_parser("demand", help="compare a model's total load with recorded demand", epilog=DEMAND_CODES,
                                   formatter_class=argparse.RawDescriptionHelpFormatter)
    recorded.add_argument("file", type=Path, help="a MATPOWER .m or PSS/E .raw file")
    recorded.add_argument("record", type=Path, help="a CSV file of recorded demand in MW, which you download yourself")
    recorded.add_argument("--column", action="append", default=[], metavar="NAME", help="the column with the demand (repeat to add columns)")
    recorded.add_argument("--rows", action="append", default=[], metavar="COLUMN=VALUE", help="use only the rows with this value (repeatable)")
    recorded.add_argument("--area", action="append", default=[], type=int, metavar="NUMBER", help="use only this area of the model (repeatable)")
    recorded.add_argument("--report", choices=("text", "json"), default="text")
    recorded.add_argument("-o", "--output", type=Path, help="write the report here instead of the screen")

    commands.add_parser("list", help="list the checks")

    args = parser.parse_args(argv)
    if args.command == "list":
        for item in CHECKS:
            print(f"{item.number or '-':>2}  {item.id:<18} {item.title}: {item.meaning}")
        print(f"\nNumbers are NERC's. Source: {REPORT_URL}")
        return 0
    if args.command == "compare":
        return _compare(args)
    if args.command == "demand":
        return _demand(args)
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
    if _write(text, args.output):
        return 2
    unused = set(accepted) - {(f.check, f.item) for r in outcome.results for f in r.findings}
    if unused and not args.only:
        print(f"casequal: {len(unused)} accepted findings no longer show up, such as {' '.join(min(unused))}", file=sys.stderr)
    return 1 if outcome.open else 0


def _compare(args: argparse.Namespace) -> int:
    cases = []
    for file in (args.old, args.new):
        try:
            cases.append(load(file))
        except CaseError as error:
            return _fail(f"{file}: {error}")
    try:
        result = compare.compare(*cases)
    except CaseError as error:
        return _fail(str(error))
    text = {"text": compare.as_text, "json": compare.as_json, "csv": compare.as_csv}[args.report](result, 0 if args.all else 5)
    return _write(text, args.output) or (1 if result.different else 0)


def _demand(args: argparse.Namespace) -> int:
    only = [tuple(x.strip() for x in item.split("=", 1)) for item in args.rows]
    if any(len(x) != 2 for x in only):
        return _fail("--rows should look like COLUMN=VALUE")
    file = args.file
    try:
        case = load(file)
        file = args.record
        record = demand.read(file, args.column, only)
        file = args.file
        fit = demand.compare(case, record, args.area)
    except CaseError as error:
        return _fail(f"{file}: {error}")
    return _write({"text": demand.as_text, "json": demand.as_json}[args.report](fit), args.output) or int(fit.outside)


def _write(text: str, output: Path | None) -> int:
    if not output:
        sys.stdout.write(text)
        return 0
    try:
        output.write_text(text, encoding="utf-8", newline="")
    except OSError as error:
        return _fail(f"can't write {output}: {error.strerror or error}")
    print(f"Report written to {output}")
    return 0


def _fail(message: str) -> int:
    print(f"casequal: {message}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
