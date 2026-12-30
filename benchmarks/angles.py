"""Reads the phase shifts in a MATPOWER file as radians with the opposite sign, and checks the power balance again.

    git clone --depth 1 https://github.com/MATPOWER/matpower
    python benchmarks/angles.py matpower/data/case*pegase.m
"""

from __future__ import annotations

import cmath
import math
import sys
from pathlib import Path

from casequal.checks import check
from casequal.cli import load
from casequal.model import Case


def off(case: Case) -> tuple[int, float]:
    outcome = check(case, {"power-balance"})
    return len(outcome.results[0].findings), outcome.state.share


def main(files: list[str]) -> int:
    print(f"{'case':22}{'shifted':>9}{'flagged as it is':>18}{'the other way':>15}{'left over, of the load':>25}")
    for file in files:
        case = load(Path(file))
        before, gap = off(case)
        shifted = 0
        for b in case.branches:
            angles = [cmath.phase(tap) for tap in b.taps]
            if any(angles):
                shifted += 1
                b.taps = tuple(cmath.rect(abs(tap), -math.degrees(a)) for tap, a in zip(b.taps, angles, strict=True))
        after, left = off(case)
        print(f"{Path(file).name:22}{shifted:>9}{before:>18}{after:>15}{gap:>16.2%}{left:>9.2%}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
