"""Plants mistakes in a model's loads and counts how often its total leaves the recorded range.

usage: python benchmarks/recorded.py model record.csv AREA COLUMN [COLUMN ...]
"""

import random
import sys
from pathlib import Path

from casequal import demand
from casequal.cli import load

TIMES = 200


def main() -> None:
    model, file, area, *columns = sys.argv[1:]
    case, record = load(Path(model)), demand.read(Path(file), columns)
    fit = demand.compare(case, record, [int(area)])
    mine = [x.power(case.buses[x.bus].vm).real for x in case.loads if x.on and case.buses[x.bus].area == int(area)]
    low, high = record.values[0], record.values[-1]
    out = [f"{fit.load:>9,.0f}{low:>9,.0f}{high:>9,.0f}{100 * fit.below:>8.1f}"]
    for times in (1.1, 1.25, 1.5, 2, 10, 0.8, 0.5, 0.1):
        out.append(f"{'yes' if not low <= fit.load * times <= high else 'no':>6}")
    pick = random.Random(1)
    for change in (lambda x: 9 * x, lambda x: -x):  # one load ten times too high, one left out
        hits = sum(not low <= fit.load + change(pick.choice(mine)) <= high for _ in range(TIMES))
        out.append(f"{100 * hits / TIMES:>5.0f}%")
    print("".join(out))


if __name__ == "__main__":
    main()
