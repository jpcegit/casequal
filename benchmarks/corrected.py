"""Finds the errors that others corrected in a public library of grid models.

The Power Grid Lib (PGLib-OPF) is a library of grid models kept by an IEEE task
force. Version 19.01 lists, inside its files, every branch whose emergency
ratings it had to raise because they were below another rating. This runs the
rating checks on version 18.08, the last one before, and compares branch by
branch. Ratings that were 0, meaning not entered, are counted apart, because
casequal says how many there are and doesn't call them errors. Version 18.06 cleaned up transformers that were entered as lines, so
the voltage level check is run on 17.08, the version before that.

    git clone https://github.com/power-grid-lib/pglib-opf
    python benchmarks/corrected.py pglib-opf
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections import Counter

from casequal import checks, matpower

NOTE = re.compile(r"Updated Thermal Rating: on (?:line|transformer) (\d+)-(\d+) : Rate (?:B, Rate )?C - ([\d.]+)")


def git(folder: str, *words: str) -> str:
    return subprocess.run(["git", "-C", folder, *words], check=True, capture_output=True, text=True, encoding="utf-8").stdout


def cases(folder: str, tag: str) -> list[str]:
    return [x for x in git(folder, "ls-tree", "--name-only", tag).split() if x.endswith(".m")]


def flagged(folder: str, tag: str, name: str, *ids: str) -> set[tuple[int, int, str]]:
    """Each flagged branch once: its two buses and its number among the branches between them."""
    case = matpower.read(git(folder, "show", f"{tag}:{name}"), name)
    outcome = checks.check(case, only=set(ids), include_off=True)
    return {tuple(re.findall(r"\d+", x.item)[:3]) for result in outcome.results for x in result.findings}


def main(folder: str) -> int:
    failed = False
    before, after = "v18.08", "v19.01"
    print(f"Ratings out of order, {before} against the corrections listed in {after}")
    print(f"{'case':34}{'corrected':>10}{'found':>7}{'missed':>8}{'extra':>7}{'left in ' + after:>17}{'were empty':>12}")
    sums = [0] * 6
    earlier = set(cases(folder, before))
    for name in cases(folder, after):
        if name not in earlier:
            continue
        notes = [m.groups() for m in NOTE.finditer(git(folder, "show", f"{after}:{name}"))]
        listed = Counter((a, b) for a, b, old in notes if float(old))
        found = Counter((a, b) for a, b, _ in flagged(folder, before, name, "low-emergency", "rate-c"))
        left = len(flagged(folder, after, name, "low-emergency", "rate-c"))
        row = [listed.total(), (listed & found).total(), (listed - found).total(), (found - listed).total(), left, len(notes) - listed.total()]
        if any(row):
            print(f"{name.removeprefix('pglib_opf_'):34}{row[0]:>10}{row[1]:>7}{row[2]:>8}{row[3]:>7}{row[4]:>17}{row[5]:>12}")
        sums = [x + y for x, y in zip(sums, row, strict=True)]
    print(f"{'all':34}{sums[0]:>10}{sums[1]:>7}{sums[2]:>8}{sums[3]:>7}{sums[4]:>17}{sums[5]:>12}\n")
    failed |= any(sums[2:5])

    before, after = "v17.08", "v18.06"
    print(f"Lines between two voltage levels, {before} and {after}")
    print(f"{'case':34}{before:>10}{after:>10}")
    totals = [0, 0]
    for name in cases(folder, before):
        row = [len(flagged(folder, tag, name, "voltage-levels")) for tag in (before, after)]
        if any(row):
            print(f"{name.removeprefix('pglib_opf_'):34}{row[0]:>10}{row[1]:>10}")
        totals = [x + y for x, y in zip(totals, row, strict=True)]
    print(f"{'all':34}{totals[0]:>10}{totals[1]:>10}")
    return int(failed or totals[1] > 0)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
