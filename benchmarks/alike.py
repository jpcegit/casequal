"""Makes one line's numbers wrong at a time, and counts how often that line is listed as unlike the others.

"Listed as it is" is what the check says about the file before anything is
changed. Some of those lines may be wrong in the public file and most are
probably just unusual, and nothing here can tell which.

    git clone --depth 1 https://github.com/MATPOWER/matpower
    python benchmarks/alike.py matpower/data/case2383wp.m matpower/data/case2848rte.m
"""

from __future__ import annotations

import copy
import random
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from casequal import similar
from casequal.cli import load
from casequal.model import Branch, Case

PLACES = 100
KINDS: list[tuple[str, Callable[[complex, float], tuple[complex, float]]]] = [
    ("X x10", lambda z, b: (complex(z.real, z.imag * 10), b)),
    ("X /10", lambda z, b: (complex(z.real, z.imag / 10), b)),
    ("R x10", lambda z, b: (complex(z.real * 10, z.imag), b)),
    ("R /10", lambda z, b: (complex(z.real / 10, z.imag), b)),
    ("R<>X", lambda z, b: (complex(z.imag, z.real), b)),
    ("B x10", lambda z, b: (z, b * 10)),
    ("B /10", lambda z, b: (z, b / 10)),
    ("X x2", lambda z, b: (complex(z.real, z.imag * 2), b)),
]


def candidates(case: Case) -> list[int]:
    """Lines the check can judge: all three numbers there, and enough lines at that voltage."""

    def whole(b: Branch) -> bool:
        return (
            not b.transformer
            and all(n in case.buses for n in b.buses)
            and min(b.z[0].real, b.z[0].imag, b.b) > 0
            and abs(case.buses[b.buses[0]].kv - case.buses[b.buses[1]].kv) < 0.05 * case.buses[b.buses[0]].kv
        )

    level = lambda b: round(case.buses[b.buses[0]].kv)  # noqa: E731
    many = Counter(level(b) for b in case.branches if whole(b))
    return [n for n, b in enumerate(case.branches) if whole(b) and many[level(b)] >= 25]


def main(files: list[str]) -> int:
    print(f"{'case':24}{'lines':>7}{'listed as it is':>17}   " + "".join(f"{k:>7}" for k, _ in KINDS) + "   (listed, of 100)")
    for file in files:
        case = load(Path(file))
        plain = similar.compare_lines(case, case.branches)
        places = candidates(case)
        if not plain.lines or len(places) < PLACES:
            print(f"{Path(file).name:24}{plain.lines:>7}   too few lines to try")
            continue
        chosen = random.Random(1).sample(places, PLACES)
        row = ""
        for _, change in KINDS:
            hits = 0
            for n in chosen:
                branches = list(case.branches)
                wrong = copy.copy(branches[n])
                z, wrong.b = change(wrong.z[0], wrong.b)
                wrong.z = (z,)
                branches[n] = wrong
                hits += any(odd.branch is wrong for odd in similar.compare_lines(case, branches).odd)
            row += f"{hits:>7}"
        print(f"{Path(file).name:24}{plain.lines:>7}{len(plain.odd):>9} ({len(plain.odd) / plain.lines:5.1%})   {row}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
