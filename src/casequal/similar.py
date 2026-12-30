"""Compares each line with the other lines at its voltage.

A line's R, X and B all grow with its length, so three ratios that don't depend
on the length are compared: X/R, the root of X/B (the surge impedance) and R
over the root of X times B (the resistance per length). Lines built alike have
nearly the same ones, whatever their length.
"""

from __future__ import annotations

import math
import statistics
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from .model import Branch, Case
from .network import half_step

ALIKE = 1.42  # lines are alike when each of the three ratios is within this many times
NEED = 3  # a line with fewer lines like it than this stands out
ENOUGH = 20  # a voltage level with fewer lines than this can't show what is usual

Three = tuple[float, float, float]


@dataclass(slots=True)
class Odd:
    branch: Branch
    kv: int
    others: int
    times: Three  # its ratios over the middle ones at its voltage
    would_fit: list[str]


@dataclass(slots=True)
class Compared:
    odd: list[Odd]
    lines: int = 0
    incomplete: int = 0  # no R, X or B above zero
    alone: int = 0  # too few lines at the same voltage


def _ratios(r: float, x: float, b: float) -> Three:
    return math.log(x / r), (math.log(x) - math.log(b)) / 2, math.log(r) - (math.log(x) + math.log(b)) / 2


class _Level:
    """The lines at one voltage, sorted by the first ratio."""

    def __init__(self, ratios: Iterable[Three]) -> None:
        self.sorted = sorted(ratios)
        self.first = [x[0] for x in self.sorted]
        self.middle = tuple(statistics.median(x[k] for x in self.sorted) for k in range(3))

    def has_like(self, ratios: Three, slack: Three, need: int) -> bool:
        room = [math.log(ALIKE) + s for s in slack]
        for at in range(bisect_left(self.first, ratios[0] - room[0]), len(self.sorted)):
            other = self.sorted[at]
            if other[0] > ratios[0] + room[0]:
                break
            if abs(other[1] - ratios[1]) <= room[1] and abs(other[2] - ratios[2]) <= room[2]:
                need -= 1
                if not need:
                    return True
        return False


def compare_lines(case: Case, branches: Iterable[Branch]) -> Compared:
    out = Compared([])
    levels: dict[int, list[tuple[Branch, float, float, float]]] = defaultdict(list)
    for branch in branches:
        if branch.transformer or any(bus not in case.buses for bus in branch.buses):
            continue
        kv, far = (case.buses[bus].kv for bus in branch.buses)
        r, x, b = branch.z[0].real, branch.z[0].imag, branch.b
        if kv <= 0 or abs(kv - far) > 0.05 * kv:
            continue
        if min(r, x, b) <= 0:
            out.incomplete += 1
        else:
            levels[round(kv)].append((branch, r, x, b))
    every = [line for lines in levels.values() for line in lines]
    step_z, step_b = half_step(v for _, r, x, _ in every for v in (r, x)), half_step(b for *_, b in every)
    for kv, lines in sorted(levels.items()):
        if len(lines) < ENOUGH:
            out.alone += len(lines)
            continue
        level = _Level(_ratios(r, x, b) for _, r, x, b in lines)
        out.lines += len(lines)
        for branch, r, x, b in lines:
            # How far rounding in the file can move each ratio.
            at_r, at_x, at_b = (math.log1p(step / v) for step, v in ((step_z, r), (step_z, x), (step_b, b)))
            slack = (at_r + at_x, (at_x + at_b) / 2, at_r + (at_x + at_b) / 2)
            ratios = _ratios(r, x, b)
            if level.has_like(ratios, slack, NEED + 1):  # one of them is the line itself
                continue
            tries = {"R 10 times as high": (r * 10, x, b), "a tenth of its R": (r / 10, x, b), "X 10 times as high": (r, x * 10, b),
                     "a tenth of its X": (r, x / 10, b), "B 10 times as high": (r, x, b * 10), "a tenth of its B": (r, x, b / 10),
                     "R and X swapped": (x, r, b)}
            fits = [words for words, values in tries.items() if level.has_like(_ratios(*values), slack, NEED)]
            times = tuple(math.exp(a - m) for a, m in zip(ratios, level.middle, strict=True))
            out.odd.append(Odd(branch, kv, len(lines) - 1, times, fits))  # type: ignore[arg-type]
    return out
