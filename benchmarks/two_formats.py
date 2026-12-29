"""Reads one grid from a PSS/E file and from a MATPOWER file, and compares the findings.

Most of these PSS/E files were made from the MATPOWER ones by other software, so
they test whether the two readers here see the same grid. ACTIVSg2000 and
ACTIVSg70k are the exception: those PSS/E files have their own origin and hold
a slightly different state of the grid.

    git clone --depth 1 https://github.com/cuihantao/PowerfulCases
    git clone --depth 1 https://github.com/MATPOWER/matpower
    python benchmarks/two_formats.py PowerfulCases/powerfulcases/cases matpower/data
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

from casequal import checks, matpower, psse
from casequal.model import CaseError


def main(raw_folder: str, m_folder: str) -> int:
    print(f"{'case':24}{'judged alike in both':>22}{'same findings':>15}{'only in .raw':>14}{'only in .m':>12}   checks that differ")
    unread = 0
    for raw in sorted(Path(raw_folder).rglob("*.raw")):
        m = next((p for p in (Path(m_folder) / f"{x}{raw.stem}.m" for x in ("", "case_")) if p.exists()), None)
        if m is None:
            continue
        try:
            one = checks.check(psse.read(raw.read_text(encoding="utf-8", errors="replace"), raw.name))
            two = checks.check(matpower.read(m.read_text(encoding="utf-8", errors="replace"), m.name))
        except CaseError:
            unread += 1
            continue
        alike = same = left = right = 0
        differ = []
        for a, b in zip(one.results, two.results, strict=True):
            if a.skipped or b.skipped:
                continue
            alike += 1
            # Identifiers differ between the formats, so equipment is told by its buses.
            x, y = (Counter(tuple(re.findall(r"\d+", f.item.split("'")[0])) for f in r.findings) for r in (a, b))
            same += (x & y).total()
            left += (x - y).total()
            right += (y - x).total()
            if x != y:
                differ.append(f"{a.check.id} {(x - y).total()}/{(y - x).total()}")
        print(f"{raw.stem:24}{alike:>22}{same:>15}{left:>14}{right:>12}   {', '.join(differ) or '-'}")
    print(f"{unread} pairs left out because casequal refuses one of the files")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
