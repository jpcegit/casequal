"""Tests the power balance check on models it wasn't adjusted on.

For each file: how many buses are flagged as it stands, and how many of 100
planted mistakes of each kind are found. A mistake here is a value changed after
the power flow was worked out, which is the only kind this check can see. "Named"
counts the lines that the report names outright, and not only by the bus at an end.

    python benchmarks/balance.py ACTIVSg10k.raw case2848rte.m case2736sp.m
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

from casequal.checks import check
from casequal.cli import load
from casequal.model import Case, CaseError

PLACES = 100


def found(case: Case) -> dict[str, str] | None:
    result = check(case, {"power-balance"}).results[0]
    return None if result.skipped else {f.item: f.detail for f in result.findings}


def plant(case: Case, before: dict[str, str], kind: str) -> tuple[int, int, int]:
    """How many were planted, found and named."""
    pick = random.Random(1)
    if kind == "line":
        fits = [n for n, b in enumerate(case.branches) if b.on and not b.transformer and len(b.buses) == 2 and b.z[0].real > 0]
    elif kind == "load":
        fits = [n for n, x in enumerate(case.loads) if x.on and x.p > 2]
    else:
        fits = [n for n, x in enumerate(case.generators) if x.on and x.p > 5]
    chosen = pick.sample(fits, min(PLACES, len(fits)))
    hit = named = 0
    for start in range(0, len(chosen), 10):  # ten at a time, so that they stay apart
        places: list[tuple[tuple[int, ...], str]] = []
        undo = []
        for n in chosen[start : start + 10]:
            if kind == "line":
                branch = case.branches[n]
                undo.append((branch, "z", branch.z))
                branch.z = (complex(10 * branch.z[0].real, branch.z[0].imag),)
                places.append((branch.buses, branch.name))
            else:
                item = case.loads[n] if kind == "load" else case.generators[n]
                undo.append((item, "p", item.p))
                item.p *= 1.1
                places.append(((item.bus,), kind))
        outcome = check(case, {"power-balance"})
        for item, field, value in undo:
            setattr(item, field, value)
        new = {f.item: f.detail for f in outcome.results[0].findings if before.get(f.item) != f.detail}
        for buses, name in places:
            details = [new[x] for x in {f"bus {outcome.state.place_of.get(b)}" for b in buses} if x in new]
            hit += bool(details)
            named += any(name in x for x in details)
    return len(chosen), hit, named


def main(files: list[str]) -> int:
    print(f"{'model':24}{'buses':>7}{'flagged as it stands':>22}{'load +10%':>12}{'output +10%':>13}{'line R x10':>12}{'named':>7}")
    for file in files:
        try:
            case = load(Path(file))
        except CaseError as error:
            print(f"{Path(file).name:24} not read: {error}")
            continue
        before = found(case)
        if before is None:
            print(f"{Path(file).name:24}{len(case.buses):>7}{'not made':>22}")
            continue
        cells = [plant(case, before, kind) for kind in ("load", "output", "line")]
        print(f"{Path(file).name:24}{len(case.buses):>7}{len(before):>22}" + "".join(
            f"{f'{hit}/{count}':>{width}}" for (count, hit, _), width in zip(cells, (12, 13, 12), strict=True)) + f"{cells[2][2]:>7}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
