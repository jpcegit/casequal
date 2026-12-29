"""Compares the flows worked out here with the ones stored in solved MATPOWER cases.

Some MATPOWER cases keep the result of a power flow in extra columns of the
branch table. casequal never reads those columns, so they check its arithmetic.

    git clone --depth 1 https://github.com/MATPOWER/matpower
    python benchmarks/flows.py matpower/data/*.m
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from casequal import matpower, network
from casequal.model import CaseError


def main(files: list[str]) -> int:
    print(f"{'case':30}{'values':>9}{'typical difference':>20}{'largest':>12}   MVA")
    compared = worst = 0
    for file in map(Path, files):
        text = file.read_text(encoding="utf-8", errors="replace")
        try:
            case = matpower.read(text, file.name)
        except CaseError:
            continue
        table = re.search(r"^mpc\.branch = \[(.*?)^\];", text, re.M | re.S)
        stored = [[float(x) for x in line.split("%")[0].strip(" \t;").split()] for line in table[1].splitlines() if line.split("%")[0].strip()] if table else []
        if len(stored) != len(case.branches) or not all(len(row) >= 17 for row in stored) or not any(row[13] for row in stored):
            continue
        state = network.solve_state(case)
        if not state.solved:
            print(f"{file.stem:30}  the voltages in it aren't a finished power flow")
            continue
        gaps = []
        for position, row in enumerate(stored):
            flows = state.flows.get(position)
            if flows and None not in flows:
                gaps += [abs(flows[0].power - complex(row[13], row[14])), abs(flows[1].power - complex(row[15], row[16]))]
        gaps.sort()
        compared += len(gaps)
        worst = max(worst, gaps[-1])
        print(f"{file.stem:30}{len(gaps):>9}{gaps[len(gaps) // 2]:>20.5f}{gaps[-1]:>12.5f}")
    print(f"{'all':30}{compared:>9}{'':>20}{worst:>12.5f}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
