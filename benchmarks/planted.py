"""Plants typical mistakes in a public grid model and counts how many are found.

The mistakes are made up here, so this shows what the checks can and can't see.
It isn't proof that they find what goes wrong in practice (corrected.py is
closer to that). Each kind is planted in 20 random places at a time, 5 times
over, in the text of a 2,000-bus PSS/E file. "Extra" counts new findings about
anything that wasn't touched.

The mistakes are made after the power flow was worked out. Someone who makes the
same mistake and works out the flow again hides it from the power-balance check,
so "without balance" counts what the other checks found on their own. The list of
lines that are unlike others isn't counted here (alike.py does that).

    git clone --depth 1 https://github.com/cuihantao/PowerfulCases
    python benchmarks/planted.py PowerfulCases/powerfulcases/cases/synthetic/ACTIVSg2000/ACTIVSg2000.raw
"""

from __future__ import annotations

import random
import re
import sys
from collections.abc import Callable
from pathlib import Path

from casequal import checks, psse

ROUNDS, PLACES = 5, 20
Row = list[str]

BUS, LOAD, _, GENERATOR, BRANCH, _, AREA = range(7)


def sections(text: str) -> tuple[list[str], list[list[Row]], list[str]]:
    """The header, the rows of each section, and the lines that end the sections."""
    lines = text.splitlines()
    rows: list[list[Row]] = [[]]
    ends = []
    for line in lines[3:]:
        if re.match(r"\s*0\s*/", line):
            ends.append(line)
            rows.append([])
        else:
            rows[-1].append(line.split(","))
    return lines[:3], rows, ends


def put_together(head: list[str], rows: list[list[Row]], ends: list[str]) -> str:
    out = list(head)
    for n, section in enumerate(rows):
        out += [",".join(row) for row in section]
        out += ends[n : n + 1]
    return "\n".join(out)


def scale(column: int, by: float) -> Callable[[Row], None]:
    def change(row: Row) -> None:
        row[column] = f"{float(row[column]) * by:.6g}"

    return change


def copy_scaled(column: int, source: int, by: float) -> Callable[[Row], None]:
    def change(row: Row) -> None:
        row[column] = f"{float(row[source]) * by:.6g}"

    return change


def swap(a: int, b: int) -> Callable[[Row], None]:
    def change(row: Row) -> None:
        row[a], row[b] = row[b], row[a]

    return change


def on(row: Row) -> bool:
    """In service, making more than 5 MW."""
    return int(row[14]) == 1 and float(row[2]) > 5


# What is planted, the section, which rows it fits, the change, and what it is.
KINDS: list[tuple[str, int, Callable[[Row], bool], Callable[[Row], None], str]] = [
    ("generator maximum 10% below its output", GENERATOR, on, copy_scaled(16, 2, 0.9), "generator"),
    ("generator minimum 10% above its output", GENERATOR, on, copy_scaled(17, 2, 1.1), "generator"),
    ("generator's two reactive limits swapped", GENERATOR, lambda r: on(r) and float(r[4]) != float(r[5]), swap(4, 5), "generator"),
    ("generator's R and X swapped", GENERATOR, lambda r: on(r) and float(r[9]) != float(r[10]), swap(9, 10), "generator"),
    ("Rate B 20% below Rate A", BRANCH, lambda r: float(r[6]) > 0, copy_scaled(7, 6, 0.8), "line"),
    ("Rate B the same as Rate A but with an extra 0", BRANCH, lambda r: float(r[6]) > 0, copy_scaled(7, 6, 10), "line"),
    ("line resistance with a 0 missing (10 times)", BRANCH, lambda r: float(r[3]) > 0, scale(3, 10), "line"),
    ("line resistance with an extra 0 (a tenth)", BRANCH, lambda r: float(r[3]) > 0, scale(3, 0.1), "line"),
    ("line reactance with a 0 missing (10 times)", BRANCH, lambda r: float(r[4]) > 0, scale(4, 10), "line"),
    ("load's MW and MVAr swapped", LOAD, lambda r: float(r[5]) > 2 and float(r[6]) > 0, swap(5, 6), "load"),
    ("load 10% too high", LOAD, lambda r: float(r[5]) > 2, scale(5, 1.1), "load"),
    ("load 1% too high", LOAD, lambda r: float(r[5]) > 2, scale(5, 1.01), "load"),
    ("load left out", LOAD, lambda r: float(r[5]) > 2, lambda r: r.clear(), "load"),
    ("generator output 10% too high", GENERATOR, on, scale(2, 1.1), "generator"),
    ("line switched off by mistake", BRANCH, lambda r: int(r[13]) == 1, lambda r: r.__setitem__(13, "0"), "line"),
    ("bus left out", BUS, lambda r: True, lambda r: r.clear(), "bus"),
    ("bus at the wrong voltage level (10 times)", BUS, lambda r: True, scale(2, 10), "bus"),
]


def name(kind: str, row: Row) -> tuple[str, ...]:
    """The bus numbers, and for generators and lines the identifier as well."""
    if kind == "line":
        return (str(int(row[0])), str(int(row[1])), row[2].strip(" '"))
    return (str(int(row[0])), row[1].strip(" '")) if kind == "generator" else (str(int(row[0])),)


def touches(kind: str, item: str, planted: set[tuple[str, ...]]) -> set[tuple[str, ...]]:
    """The planted places that a finding is about."""
    buses = re.findall(r"\d+", item.split("'")[0])
    if kind in ("line", "generator") and "'" not in item:  # a finding about a bus at the end of the line
        return {p for p in planted if buses[0] in (p[:2] if kind == "line" else p[:1])}
    if kind in ("line", "generator"):
        return planted & {(*buses, *re.findall(r"'(.*?)'", item))}
    return {p for p in planted if p[0] in buses}


def main(file: str) -> int:
    head, rows, ends = sections(Path(file).read_text(encoding="utf-8", errors="replace"))
    look = lambda r: {(f.check, f.item) for x in checks.check(psse.read(put_together(head, r, ends), "planted")).results if not x.check.hint for f in x.findings}  # noqa: E731
    before = look(rows)
    print(f"{len(before)} findings before anything is planted\n")
    print(f"{'planted':46}{'places':>7}{'found':>7}{'without balance':>17}{'extra':>7}   found by")
    for title, section, fits, change, kind in KINDS:
        planted_count = found_count = alone_count = extra = 0
        by: dict[str, int] = {}
        for turn in range(ROUNDS):
            chosen = set(random.Random(turn).sample([n for n, r in enumerate(rows[section]) if fits(r)], PLACES))
            changed = [list(s) for s in rows]
            changed[section] = [list(r) for r in rows[section]]
            planted = {name(kind, rows[section][n]) for n in chosen}
            for n in chosen:
                change(changed[section][n])
            changed[section] = [r for r in changed[section] if r]
            found: set[tuple[str, ...]] = set()
            alone: set[tuple[str, ...]] = set()
            for check, item in look(changed) - before:
                hit = touches(kind, item, planted)
                found |= hit
                if check != "power-balance":
                    alone |= hit
                extra += not hit
                if hit:
                    by[check] = by.get(check, 0) + 1
            planted_count += len(planted)
            found_count += len(found)
            alone_count += len(alone)
        print(f"{title:46}{planted_count:>7}{found_count:>7}{alone_count:>17}{extra:>7}   {', '.join(sorted(by, key=by.__getitem__, reverse=True)) or '-'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
