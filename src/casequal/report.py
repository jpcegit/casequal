"""Turns an outcome into text, JSON or CSV."""

from __future__ import annotations

import csv
import io
import json
import math
import textwrap

from . import __version__
from .checks import RED_SHARE, REPORT_URL, Outcome, Result


def _count(number: int, one: str, many: str | None = None) -> str:
    return f"{number:,} {one if number == 1 else many or one + 's'}"


def headline(outcome: Outcome) -> str:
    checks = [r for r in outcome.results if not r.check.hint]
    made = [r for r in checks if not r.skipped]
    hit = [r for r in made if r.open]
    text = (f"{_count(len(checks), 'check')}: {len(hit)} found something, {len(made) - len(hit)} found nothing, "
            f"{len(checks) - len(made)} can't be made on this file.")
    look = sum(len(r.open) for r in outcome.results if r.check.hint)
    if not checks:
        return _count(look, "line is", "lines are") + " worth a look." if look else "nothing found."
    if look:
        text += f" {_count(look, 'line is', 'lines are')} worth a look."
    if outcome.accepted:
        text += f" {_count(outcome.accepted, 'finding')} already accepted."
    return text


def _state_line(outcome: Outcome) -> str:
    state = outcome.state
    if not state.judged:
        return "The stored voltages can't be judged, so checks that need flows aren't made."
    if state.solved:
        gap = f"{100 * state.share:.2f}%" if state.share >= 0.0001 else "under 0.01%"
        return (f"The stored voltages are a finished power flow (what enters and leaves the buses differs by {gap} of the load), "
                "so checks that need flows are made.")
    return (f"The stored voltages aren't a finished power flow (what enters and leaves the buses differs by {100 * state.share:,.3g}% of the load), "
            "so checks that use the flow in each branch aren't made.")


def _score(result: Result) -> str:
    if result.skipped:
        return "not made"
    if not result.total:
        return "nothing to check"
    if result.check.id == "interchange":
        return "1 problem" if result.findings else "fine"
    share = 100 * result.share
    digits = "0%" if not result.findings else f"{share:.2f}%" if share >= 0.005 else "<0.01%"
    red = "  over 5%" if result.check.number and result.share > RED_SHARE else ""
    return f"{len(result.findings):,} of {result.total:,} ({digits}){red}"


def as_text(outcome: Outcome, limit: int = 5) -> str:
    """``limit`` is how many findings of each check to show, 0 for all of them."""
    case = outcome.case
    lines = [f"{case.path}: {headline(outcome)}",
             f"{case.format}: {_count(len(case.buses), 'bus', 'buses')}, {_count(len(case.branches), 'branch', 'branches')}, "
             f"{_count(len(case.generators), 'generator')}.",
             *textwrap.wrap(_state_line(outcome), 96), ""]
    for title, results in (("NERC's case quality metrics", [r for r in outcome.results if r.check.number]),
                           ("Extra checks (not NERC's)", [r for r in outcome.results if not r.check.number and not r.check.hint]),
                           ("Worth a look (not counted as findings)", [r for r in outcome.results if r.check.hint])):
        if not results:
            continue
        lines.append(title)
        for r in results:
            number = f"{r.check.number:>2}." if r.check.number else "  -"
            lines.append(f" {number} {r.check.title:<40} {_score(r)}")
        lines.append("")
    for r in outcome.results:
        found = r.open
        if not found and not r.notes:
            continue
        if found:
            lines.append(f"[{r.check.id}] {r.check.title}: {r.check.meaning}")
            shown = found[:limit] if limit else found
            for item in shown:
                lines += textwrap.wrap(f"{item.item}: {item.detail} (line {item.where})", 96,
                                       initial_indent="  ", subsequent_indent="      ", break_on_hyphens=False)
            if len(shown) < len(found):
                lines.append(f"  ... and {len(found) - len(shown):,} more. Add --all to see them.")
            lines += [x for note in r.notes for x in textwrap.wrap("Note: " + note, 96, initial_indent="  ", subsequent_indent="      ")]
            lines.append("")
    careful = [r for r in outcome.results if r.caution and not r.skipped]
    for r in careful:
        lines += textwrap.wrap(f"Take care with {r.check.id}: {r.caution}.", 96, subsequent_indent="    ", break_on_hyphens=False)
    if careful:
        lines.append("")
    skipped = [r for r in outcome.results if r.skipped]
    if skipped:
        lines.append("Not made on this file")
        reasons: dict[str, list[str]] = {}
        for r in skipped:
            reasons.setdefault(r.skipped, []).append(r.check.id)
        for reason, ids in reasons.items():
            lines += textwrap.wrap(f"{', '.join(ids)}: {reason}.", 96, initial_indent="  ", subsequent_indent="      ", break_on_hyphens=False)
        lines.append("")
    lines += textwrap.wrap("A finding is something to look at, and not always an error. Unusual equipment can be right.", 96)
    return "\n".join(lines) + "\n"


def as_json(outcome: Outcome, limit: int = 0) -> str:
    case, state = outcome.case, outcome.state
    share = None if state.share == math.inf else state.share
    return json.dumps({
        "casequal": __version__,
        "source": REPORT_URL,
        "file": case.path,
        "format": case.format,
        "counts": {"buses": len(case.buses), "branches": len(case.branches), "generators": len(case.generators)},
        "power_flow": {"solved": state.solved, "mismatch_share_of_load": share, "buses_left_out": state.left_out},
        "checks": [{
            "id": r.check.id, "nerc_number": r.check.number or None, "title": r.check.title, "worth_a_look_only": r.check.hint,
            "made": not r.skipped, "reason_not_made": r.skipped or None,
            "checked": r.total, "found": len(r.findings), "share": r.share if not r.skipped else None, "notes": r.notes, "caution": r.caution or None,
            "findings": [{"item": f.item, "detail": f.detail, "line": f.where, "accepted": f.accepted} for f in r.findings],
        } for r in outcome.results],
    }, indent=2) + "\n"


def as_csv(outcome: Outcome, limit: int = 0) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["check", "item", "reason", "detail", "line"])
    for r in outcome.results:
        for f in r.findings:
            writer.writerow([f.check, f.item, f.accepted or "", f.detail, f.where])
    return out.getvalue()
