"""Puts back what MATPOWER's PSS/E export leaves out, and checks that the power adds up again.

Compares each .raw file with the .m file it was made from. Loads that are in the
.m file and not in the .raw file are put back, and so is the charging that is
missing on transformers. What the power balance finds is counted before and after.

    git clone --depth 1 https://github.com/cuihantao/PowerfulCases
    python benchmarks/converted.py PowerfulCases/powerfulcases/cases/matpower
"""

from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

from casequal.checks import check
from casequal.cli import load
from casequal.model import Branch, Case, CaseError


def off(case: Case) -> set[str] | None:
    result = check(case, {"power-balance"}).results[0]
    return None if result.skipped else {f.item for f in result.findings}


def main(folder: str) -> int:
    print(f"{'case':20}{'only in .raw':>14}{'loads gone':>12}{'with any MW':>13}{'charging gone':>15}{'left after':>12}")
    for raw in sorted(Path(folder).glob("*/*.raw")):
        try:
            made, original = load(raw), load(raw.with_suffix(".m"))
        except (CaseError, OSError):
            continue
        before, right = off(made), off(original)
        if before is None or right is None or not before - right:
            continue
        there = {x.bus for x in made.loads}
        gone = [x for x in original.loads if x.bus not in there]
        made.loads += gone
        same: dict[tuple[int, ...], list[Branch]] = defaultdict(list)
        for b in original.branches:
            same[tuple(sorted(b.buses))].append(b)
        charging = 0
        for b in made.branches:
            twins = same[tuple(sorted(b.buses))]
            twin = twins.pop(0) if twins else b
            if b.transformer and not b.b and twin.b:
                b.b = twin.b
                charging += 1
        some = sum(abs(x.power(1.0).real) > 0 for x in gone)
        print(f"{raw.stem:20}{len(before - right):>14}{len(gone):>12}{some:>13}{charging:>15}{len((off(made) or set()) - right):>12}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
