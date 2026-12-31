"""Compares a model's total load with demand that was recorded.

The record is a CSV file the user has downloaded. Nothing is fetched here.
"""

from __future__ import annotations

import csv
import json
import math
import re
import textwrap
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__
from .model import Case, CaseError

NUMBER = re.compile(r"[-+]?(\d+|\d{1,3}(,\d{3})+)(\.\d*)?(e[-+]?\d+)?", re.IGNORECASE)
MISSING = {"", "-", "n/a", "na", "n/e", "nan", "null", "none"}
PLACES = re.compile(r"authority|region|area|zone|state|country", re.IGNORECASE)
WILD = 1.5  # a highest value this many times the 99th percentile may be a wrong reading


@dataclass(slots=True)
class Record:
    path: str
    columns: list[str]
    values: list[float]  # sorted, MW
    missing: int = 0

    def at(self, share: float) -> float:
        return self.values[round(share * (len(self.values) - 1))]


@dataclass(slots=True)
class Fit:
    case: Case
    record: Record
    areas: list[int]
    load: float
    by_area: dict[int, float]
    notes: list[str] = field(default_factory=list)

    @property
    def below(self) -> float:
        """The share of the record that is lower than the model, values equal to it counted half."""
        values = self.record.values
        return (bisect_left(values, self.load) + bisect_right(values, self.load)) / 2 / len(values)

    @property
    def outside(self) -> bool:
        return not self.record.values[0] <= self.load <= self.record.values[-1]


def _rows(path: Path) -> Iterator[tuple[int, list[str]]]:
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            first = handle.readline()
            handle.seek(0)
            rows = csv.reader(handle, delimiter=max(",;\t", key=first.count))
            for row in rows:
                if any(cell.strip() for cell in row):
                    yield rows.line_num, [cell.strip() for cell in row]
    except OSError as error:
        raise CaseError(f"can't open it: {error.strerror or error}") from None
    except (UnicodeDecodeError, csv.Error) as error:
        raise CaseError(f"can't read it as a CSV file: {error}") from None


def _find(names: list[str], wanted: str) -> int:
    hits = [k for k, name in enumerate(names) if name.lower() == wanted.lower()]
    if len(hits) != 1:
        raise CaseError(f"it has {'no' if not hits else 'more than one'} column called {wanted!r}. Its columns are {', '.join(names)}")
    return hits[0]


def read(path: Path, columns: Iterable[str] = (), only: Iterable[tuple[str, str]] = ()) -> Record:
    """``columns`` are added together. ``only`` keeps the rows with that value in that column."""
    rows = _rows(path)
    _, names = next(rows, (0, []))
    if len(names) < 1 or all(NUMBER.fullmatch(x) for x in names):
        raise CaseError("its first line should hold the names of the columns")
    chosen = [_find(names, x) for x in columns]
    if len(set(chosen)) != len(chosen):
        raise CaseError("the same demand column was selected more than once")
    if not chosen:
        chosen = [k for k, x in enumerate(names) if re.search("demand|load", x, re.IGNORECASE) and "forecast" not in x.lower()]
        if len(chosen) != 1:
            raise CaseError(f"say which column holds the demand with --column. Its columns are {', '.join(names)}")
    keep = [(_find(names, name), value) for name, value in only]
    places = {k: set[str]() for k, x in enumerate(names) if PLACES.search(x) and k not in chosen and k not in {q for q, _ in keep}}
    values, missing = [], 0
    for line, row in rows:
        if len(row) > len(names):
            raise CaseError(f"line {line}: more values than column names. Quote numbers containing commas")
        if len(row) < len(names):
            row += [""] * (len(names) - len(row))
        if any(row[k].lower() != value.lower() for k, value in keep):
            continue
        for k, seen in places.items():
            if len(seen) < 2:
                seen.add(row[k])
        cells = [row[k] for k in chosen]
        if any(cell.lower() in MISSING for cell in cells):
            missing += 1
            continue
        for cell in cells:
            if not NUMBER.fullmatch(cell):
                raise CaseError(f"line {line}: {cell!r} can't be read as a number")
        total = sum(float(cell.replace(",", "")) for cell in cells)
        if not math.isfinite(total):
            raise CaseError(f"line {line}: the demand total must be finite")
        values.append(total)
    mixed = [names[k] for k, seen in places.items() if len(seen) > 1]
    if mixed and values:
        raise CaseError(f"its rows have different values under {mixed[0]!r}. Say which to use, with --rows \"{mixed[0]}=...\"")
    if not values:
        raise CaseError("no row in it has a demand" + (" and the value asked for" if keep else ""))
    return Record(str(path), [names[k] for k in chosen], sorted(values), missing)


def compare(case: Case, record: Record, areas: Iterable[int] = ()) -> Fit:
    by_area: dict[int, float] = defaultdict(float)
    for load in case.loads:
        bus = case.buses.get(load.bus)
        if load.on and bus:
            by_area[bus.area] += load.power(bus.vm).real
    wanted = list(dict.fromkeys(areas))
    unknown = [a for a in wanted if a not in by_area]
    if unknown:
        raise CaseError(f"no load in the model is in area {unknown[0]}. Its areas with loads are {', '.join(map(str, sorted(by_area)))}")
    fit = Fit(case, record, wanted, sum(by_area[a] for a in wanted or by_area), dict(sorted(by_area.items())))
    if record.values[-1] > WILD * record.at(0.99) > 0:
        fit.notes.append(f"The highest value, {record.values[-1]:,.0f} MW, is far above the rest, so it may be a wrong reading that hides a load that is too high.")
    if record.values[0] < record.at(0.01) / WILD:
        fit.notes.append(f"The lowest value, {record.values[0]:,.0f} MW, is far below the rest, so it may be a wrong reading that hides a load that is too low.")
    return fit


def _says(fit: Fit) -> str:
    low, high = fit.record.values[0], fit.record.values[-1]
    if fit.load > high:
        return f"That is {fit.load / high:.3g} times the highest value." if high > 0 else "That is above the highest value."
    if fit.load < low:
        return f"That is {100 * fit.load / low:.3g}% of the lowest value."
    share = 100 * fit.below
    return f"That is inside the range, and above {'under 0.1' if share < 0.1 else 'over 99.9' if share > 99.9 else f'{share:.1f}'}% of the values."


def as_text(fit: Fit) -> str:
    record = fit.record
    where = f"in area {', '.join(map(str, fit.areas))}" if fit.areas else "in the whole model"
    out = [f"{fit.case.path} compared with {record.path}", "",
           f"Load {where}: {fit.load:,.0f} MW.", _says(fit), "",
           f"{len(record.values):,} values of {' + '.join(record.columns)}, in MW"]
    for name, share in (("lowest", 0.0), ("1 in 100 is under", 0.01), ("middle", 0.5), ("1 in 100 is over", 0.99), ("highest", 1.0)):
        out.append(f"  {name:<18}{record.at(share):>10,.0f}")
    if record.missing:
        out.append(f"  {record.missing:,} rows have no value and are left out")
    out.append("")
    if len(fit.by_area) > 1 and not fit.areas:
        out += ["Load by area, for use with --area", *(f"  {area:>5}{mw:>12,.0f} MW" for area, mw in fit.by_area.items()), ""]
    for note in fit.notes:
        out += [*textwrap.wrap(note, 96), ""]
    out += textwrap.wrap("This only tests the total. It can't show a wrong load that is made up for by others, or one that is too small to "
                         "move the total out of the range. Recorded demand often includes losses in the grid, and leaves out what rooftop solar "
                         "supplies, so check what the record counts.", 96)
    return "\n".join(out) + "\n"


def as_json(fit: Fit) -> str:
    record = fit.record
    return json.dumps({
        "casequal": __version__, "model": fit.case.path, "record": record.path, "columns": record.columns, "areas": fit.areas or None,
        "load_mw": fit.load, "outside": fit.outside, "share_of_values_below": fit.below, "values": len(record.values),
        "rows_without_a_value": record.missing,
        "recorded_mw": {"lowest": record.values[0], "percentile_1": record.at(0.01), "middle": record.at(0.5),
                        "percentile_99": record.at(0.99), "highest": record.values[-1]},
        "load_by_area_mw": {str(a): mw for a, mw in fit.by_area.items()}, "notes": fit.notes,
    }, indent=2) + "\n"
