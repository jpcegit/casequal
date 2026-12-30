"""Plants typical mistakes in the newer of two real versions of a grid, and counts how many the comparison brings out.

The pairs are two hours of one grid, with thousands of real changes between
them. Each kind is planted in 20 random places at a time, 5 times over.
"listed" counts the planted places that show as a change at all, and "slip" the
ones on the short list of changes that look like a slip. The line above each
table says how many are on that list before anything is planted.

    git clone --depth 1 https://github.com/MATPOWER/matpower
    python benchmarks/versions.py matpower/data/case2746wp.m matpower/data/case2746wop.m
"""

from __future__ import annotations

import copy
import random
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from casequal import compare
from casequal.cli import load
from casequal.model import Branch, Case, Generator, Load, Winding

ROUNDS, PLACES = 5, 20


def z(by_r: float = 1, by_x: float = 1, swap: bool = False) -> Callable[[Branch], None]:
    def change(b: Branch) -> None:
        r, x = b.z[0].real * by_r, b.z[0].imag * by_x
        b.z = (complex(x, r) if swap else complex(r, x),)

    return change


def rate(by: float) -> Callable[[Branch], None]:
    def change(b: Branch) -> None:
        a, *rest = b.windings[0].rates
        b.windings = [Winding(b.windings[0].label, (a * by, *rest))]  # type: ignore[arg-type]

    return change


def values(**by: float) -> Callable:
    def change(x: object) -> None:
        for name, times in by.items():
            setattr(x, name, getattr(x, name) * times)

    return change


def swapped(a: str, b: str) -> Callable:
    def change(x: object) -> None:
        one, two = getattr(x, a), getattr(x, b)
        setattr(x, a, two)
        setattr(x, b, one)

    return change


def big(x: object) -> bool:
    return x.on and x.p > 5 and abs(x.q) > 1  # type: ignore[attr-defined]


def label(x: Branch | Load | Generator) -> str:
    if isinstance(x, Branch):
        return x.name
    kind = "load" if isinstance(x, Load) else "generator"
    return f"{kind} {x.bus}" + (f" '{x.id}'" if x.id else "")


def line(b: Branch) -> bool:
    return not b.transformer and b.z[0].real > 0 and b.z[0].imag > 0 and b.b > 0


KINDS: list[tuple[str, str, Callable, Callable]] = [
    ("line reactance 10 times", "branches", line, z(by_x=10)),
    ("line resistance a tenth", "branches", line, z(by_r=0.1)),
    ("line R and X swapped", "branches", line, z(swap=True)),
    ("line reactance 10% too high", "branches", line, z(by_x=1.1)),
    ("line charging 10 times", "branches", line, values(b=10)),
    ("Rate A 10 times", "branches", lambda b: b.windings[0].rates[0] > 0, rate(10)),
    ("generator maximum 10 times", "generators", lambda g: g.p_max > 5, values(p_max=10)),
    ("load MW 10 times", "loads", big, values(p=10)),
    ("load MW a tenth", "loads", big, values(p=0.1)),
    ("load MW and MVAr swapped", "loads", lambda x: big(x) and x.q > 0, swapped("p", "q")),
    ("load MW with a minus sign", "loads", big, values(p=-1)),
    ("load MW twice as high", "loads", big, values(p=2)),
    ("load MW 10% too high", "loads", big, values(p=1.1)),
]


def main(old_file: str, new_file: str) -> int:
    old, new = load(Path(old_file)), load(Path(new_file))
    before = compare.compare(old, new)
    share = [f"{sum(c.group == g.title for c in before.slips)} of {g.both:,} {g.title.lower()}" for g in before.groups if g.both]
    print(f"{Path(old_file).stem} and {Path(new_file).stem}: {len(before.slips)} on the short list as they are ({', '.join(share)})\n")
    print(f"{'planted':34}{'places':>7}{'listed':>8}{'slip':>7}")
    common = {b[key].name for _, take in compare.GROUPS for a, b in [(take(old), take(new))] for key in a.keys() & b.keys()}
    known = {(c.item, c.value) for c in before.slips}
    for title, part, fits, change in KINDS:
        places = listed = slips = 0
        things = getattr(new, part)
        able = [k for k, x in enumerate(things) if fits(x) and label(x) in common]
        for turn in range(ROUNDS):
            chosen = random.Random(turn).sample(able, min(PLACES, len(able)))
            planted: Case = replace(new, **{part: list(things)})
            for k in chosen:
                getattr(planted, part)[k] = copy.copy(things[k])
                change(getattr(planted, part)[k])
            result = compare.compare(old, planted)
            names = {label(things[k]) for k in chosen}
            places += len(names)
            listed += len(names & {c.item for g in result.groups for changes in g.changes.values() for c in changes})
            slips += len(names & {c.item for c in result.slips if (c.item, c.value) not in known})
        print(f"{title:34}{places:>7}{listed:>8}{slips:>7}")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
