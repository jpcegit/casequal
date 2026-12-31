"""Compares two versions of one grid model.

Everything that came, went or changed is counted. The changes that look like a
typing mistake are listed first, because in a real update they are few and the
other changes can be thousands. docs/how-it-decides.md gives the rules.
"""

from __future__ import annotations

import cmath
import csv
import io
import json
import math
import statistics
import textwrap
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from . import __version__
from .checks import n
from .model import Case, CaseError
from .network import decimals

SAME_SHARE = 0.5  # with fewer buses or branches in common, the files aren't versions of one model
CLOSE = 0.02  # how near ten times, swapped and so on has to be for a value that is entered by hand
TEN = 0.25  # and for a load, which also changes for real, in powers of ten
MOVED = 2.0  # how many times more or less than the middle load a load may go
APART = 2.0  # MW and MVAr are told apart when one is this many times the other
ALONE = 3.0  # R, X or B changing this many times while the other two stay
FEW_LOADS = 20  # an area with fewer loads than this is compared with the whole model


@dataclass(slots=True)
class Thing:
    """One piece of equipment as a set of named values."""

    name: str
    where: int
    on: bool | None = None  # None: it can't be switched
    values: dict[str, float] = field(default_factory=dict)
    area: int = 0
    ends: tuple[int, ...] = ()


@dataclass(slots=True)
class Change:
    group: str
    item: str
    value: str
    old: float
    new: float
    old_line: int
    new_line: int
    note: str = ""  # why it looks like a slip


@dataclass(slots=True)
class Group:
    title: str
    both: int = 0
    gone: list[Thing] = field(default_factory=list)
    came: list[Thing] = field(default_factory=list)
    switched: list[Change] = field(default_factory=list)
    changes: dict[str, list[Change]] = field(default_factory=lambda: defaultdict(list))
    typical: float | None = None  # what loads and outputs were multiplied by, at the middle one


@dataclass(slots=True)
class Comparison:
    old: Case
    new: Case
    groups: list[Group]
    slips: list[Change]

    @property
    def different(self) -> bool:
        return any(g.gone or g.came or g.switched or g.changes for g in self.groups)


# Values that a program works out or an operator moves, so that a new one is normal.
DRIFTING = {"MW", "MVAr", "output MW"}


def _put(out: dict[object, Thing], key: tuple, thing: Thing) -> None:
    """Keep all of them when a file uses one name twice."""
    while key in out:
        key = (*key, "again")
    out[key] = thing


def _turned(new: Thing) -> dict[str, float]:
    """The values of a transformer as they'd be with its two ends written the other way round."""
    values = dict(new.values)
    if values.get("tap ratio"):
        values["tap ratio"], values["phase shift"] = 1 / values["tap ratio"], -values["phase shift"]
    return values


def _buses(case: Case) -> dict[object, Thing]:
    return {b.number: Thing(f"bus {b.number}", b.where, None, {"kV": b.kv}, b.area) for b in case.buses.values()}


def _loads(case: Case) -> dict[object, Thing]:
    out: dict[object, Thing] = {}
    for x in case.loads:
        power = x.power(1.0)
        name = f"load {x.bus} '{x.id}'" if x.id else f"load {x.bus}"
        area = case.buses[x.bus].area if x.bus in case.buses else 0
        _put(out, (x.bus, x.id), Thing(name, x.where, x.on, {"MW": power.real, "MVAr": power.imag}, area))
    return out


def _generators(case: Case) -> dict[object, Thing]:
    out: dict[object, Thing] = {}
    for g in case.generators:
        values = {"output MW": g.p, "maximum MW": g.p_max, "minimum MW": g.p_min, "maximum MVAr": g.q_max, "minimum MVAr": g.q_min,
                  "voltage set point": g.set_point, "machine base": g.mva}
        if g.r_source is not None and g.x_source is not None:
            values |= {"source R": g.r_source, "source X": g.x_source}
        _put(out, (g.bus, g.id), Thing(f"generator {g.bus} '{g.id}'", g.where, g.on, values))
    return out


def _branches(case: Case) -> dict[object, Thing]:
    """Lines by their two buses in either order, because programs write them both ways."""
    out: dict[object, Thing] = {}
    for b in case.branches:
        values: dict[str, float] = {}
        many = len(b.z) > 1
        for k, z in enumerate(b.z):
            end = f" of winding {k + 1}" if many else ""
            values[f"R{end}"], values[f"X{end}"] = z.real * 100 / case.base_mva, z.imag * 100 / case.base_mva
        # A MATPOWER branch can change classification when its tap changes.
        # Compare the same columns on both sides, including charging.
        if not many:
            values["B"] = b.b * case.base_mva / 100
        if b.transformer:
            for k, tap in enumerate(b.taps if many else (b.taps[0] / b.taps[1],)):
                end = f" of winding {k + 1}" if many else ""
                values[f"tap ratio{end}"], values[f"phase shift{end}"] = abs(tap), math.degrees(cmath.phase(tap))
        else:
            values["tap ratio"], values["phase shift"] = 1.0, 0.0
        for w in b.windings:
            for letter, rate in zip("ABC", w.rates, strict=True):
                values[f"Rate {letter}" + (f" of {w.label}" if w.label else "")] = rate
        for bus, y in zip(b.buses, b.shunts, strict=False):
            values[f"G at bus {bus}"], values[f"B at bus {bus}"] = y.real * case.base_mva / 100, y.imag * case.base_mva / 100
        _put(out, (b.buses if many else tuple(sorted(b.buses)), b.id), Thing(b.name, b.where, b.on, values, ends=b.buses))
    return out


def _shunts(case: Case) -> dict[object, Thing]:
    total: dict[int, complex] = defaultdict(complex)
    for bus, power in case.shunts:
        total[bus] += power
    out: dict[object, Thing] = {bus: Thing(f"fixed shunt {bus}", 0, None, {"MW at 1 pu": s.real, "MVAr at 1 pu": s.imag})
                                for bus, s in total.items()}
    for x in case.switched_shunts:
        out["switched", x.bus, x.id] = Thing(f"switched shunt {x.bus}" + (f" '{x.id}'" if x.id else ""), x.where, x.on,
                                             {"MVAr at 1 pu": x.b, "highest voltage": x.v_high, "lowest voltage": x.v_low})
    return out


def _areas(case: Case) -> dict[object, Thing]:
    return {a.number: Thing(f"area {a.number}", a.where, None, {"planned exchange MW": a.interchange}) for a in case.areas or []}


GROUPS: list[tuple[str, Callable[[Case], dict[object, Thing]]]] = [
    ("Buses", _buses), ("Loads", _loads), ("Generators", _generators), ("Lines and transformers", _branches), ("Shunts", _shunts),
    ("Areas", _areas)]


def same(a: float, b: float) -> bool:
    """Equal, or equal once the longer one is rounded like the shorter one."""
    if not (math.isfinite(a) and math.isfinite(b)):
        return a == b
    gap = abs(a - b)
    if gap <= max(1e-9, 1e-6 * abs(a)):
        return True
    return gap <= 1e-3 * abs(a) and gap <= 0.500001 * 10.0 ** -min(decimals(a), decimals(b))


def _near(a: float, b: float) -> bool:
    if not (math.isfinite(a) and math.isfinite(b)):
        return a == b
    return abs(a - b) <= CLOSE * max(abs(a), abs(b))


def _digits_swapped(a: float, b: float) -> bool:
    """Two digits next to each other changed places, as in 152 for 125."""
    one, two = (f"{abs(x):.6g}" for x in (a, b))
    if a * b <= 0 or len(one) != len(two) or "e" in one + two:
        return False
    off = [k for k in range(len(one)) if one[k] != two[k]]
    return len(off) == 2 and off[1] == off[0] + 1 and one[off[0]] == two[off[1]] and one[off[1]] == two[off[0]]


def _power_of_ten(ratio: float, near: float) -> str:
    """'10 times' and so on, or nothing."""
    if ratio <= 0 or not math.isfinite(ratio):
        return ""
    size = math.log10(ratio)
    step = round(size)
    if not 1 <= abs(step) <= 3 or abs(size - step) > near:
        return ""
    about = "about " if abs(size - step) > 1e-4 else ""
    return about + {1: "10 times", 2: "100 times", 3: "1,000 times", -1: "a tenth of", -2: "a hundredth of", -3: "a thousandth of"}[step] + " what it was"


def _slips(old: Thing, new: Thing, changed: list[str]) -> Iterable[tuple[str, str]]:
    """Which changed values look like a slip, and why. For values that are entered by hand and then stay."""
    a, b = old.values, new.values
    done: set[str] = set()
    for x, y in (("R", "X"), ("maximum MW", "minimum MW"), ("maximum MVAr", "minimum MVAr"), ("source R", "source X"), ("Rate A", "Rate B")):
        if x in changed and y in changed and a[x] and a[y] and not _near(a[x], a[y]) and _near(b[x], a[y]) and _near(b[y], a[x]):
            done |= {x, y}
            yield x, f"{x} and {y} changed places"
    for name in changed:
        if name in done or not a[name] or name == "output MW":
            continue
        ratio = b[name] / a[name]
        why = _power_of_ten(ratio, math.log10(1 + CLOSE))
        if abs(ratio + 1) <= CLOSE and abs(a[name]) > 1e-3 and name != "phase shift":
            why = "the sign changed"
        elif not why and name != "voltage set point" and _digits_swapped(a[name], b[name]):  # set points have few digits and are all alike
            why = "two digits changed places"
        elif name in ("kV", "X") and b[name] == 0:
            why = "the value is gone"
        if why:
            done.add(name)
            yield name, why
    parts = [x for x in ("R", "X", "B") if a.get(x) and b.get(x)]
    moved = [x for x in parts if x in changed]
    if len(parts) == 3 and len(moved) == 1 and moved[0] not in done:
        ratio = abs(b[moved[0]] / a[moved[0]])
        if max(ratio, 1 / ratio) >= ALONE:
            rest = " and ".join(x for x in parts if x != moved[0])
            yield moved[0], f"{ratio:.3g} times what it was, while {rest} stayed the same"


def _load_slips(old: Thing, new: Thing, typical: float) -> Iterable[tuple[str, str]]:
    """The same for a load, which moves all the time: its MW has to be far off while its MVAr moved like the others, or the two are swapped."""
    p, q, p_new, q_new = old.values["MW"], old.values["MVAr"], new.values["MW"], new.values["MVAr"]
    if not p or not q or abs(p_new - p * typical) < 1:
        return

    def like(value: float, expected: float, times: float) -> bool:
        return value * expected > 0 and 1 / times <= value / expected <= times

    allowing = f", allowing for the middle load going to {typical:.3g} times" if abs(typical - 1) > 0.02 else ""
    if abs(p) > APART * abs(q) and like(p_new, q * typical, MOVED) and like(q_new, p * typical, MOVED):
        yield "MW", f"MW and MVAr changed places{allowing}"
    elif like(q_new, q * typical, MOVED):
        ten = _power_of_ten(p_new / p / typical, TEN)
        if ten:
            yield "MW", ten + allowing
        elif like(-p_new, p * typical, MOVED):
            yield "MW", "the sign changed"


def _typical(old: dict[object, Thing], new: dict[object, Thing], value: str) -> dict[int | None, float]:
    """The middle ratio of new to old, for each area with enough loads and for everything (None)."""
    ratios: dict[int | None, list[float]] = defaultdict(list)
    for key in old.keys() & new.keys():
        a, b = old[key].values[value], new[key].values[value]
        if a > 1 and b > 0:
            ratios[None].append(b / a)
            ratios[old[key].area].append(b / a)
    return {area: statistics.median(x) for area, x in ratios.items() if area is None or len(x) >= FEW_LOADS}


def compare(old: Case, new: Case) -> Comparison:
    if old.loads_are_per_bus != new.loads_are_per_bus:
        raise CaseError("one is a MATPOWER file and the other a PSS/E file, and those number their equipment differently. "
                        "Compare two files of one kind")
    groups, slips = [], []
    for title, take in GROUPS:
        a, b = take(old), take(new)
        both = [key for key in a if key in b]
        if title in ("Buses", "Lines and transformers") and min(len(a), len(b)):
            fits = [key for key in both if title != "Buses" or _near(a[key].values["kV"], b[key].values["kV"])]
            if len(fits) < SAME_SHARE * min(len(a), len(b)):
                what = "buses have the same number and voltage" if title == "Buses" else "lines and transformers join the same buses"
                raise CaseError(f"these don't look like two versions of one model: only {len(fits):,} of {min(len(a), len(b)):,} {what} "
                                "in both. Equipment is matched by its numbers, so this doesn't work after buses were renumbered")
        group = Group(title, len(both), [a[k] for k in a if k not in b], [b[k] for k in b if k not in a])
        drifts = {"Loads": "MW", "Generators": "output MW"}.get(title)
        typical = _typical(a, b, drifts) if drifts else {}
        group.typical = typical.get(None)
        for key in both:
            x, y = a[key], b[key]
            if x.ends != y.ends:
                y.values = _turned(y)
            if x.on != y.on:
                group.switched.append(Change(title, y.name, "in service", float(bool(x.on)), float(bool(y.on)), x.where, y.where))
            changed = [name for name, value in y.values.items() if name in x.values and not same(x.values[name], value)]
            if not changed:
                continue
            found = {name: Change(title, y.name, name, x.values[name], y.values[name], x.where, y.where) for name in changed}
            for name, change in found.items():
                group.changes[name].append(change)
            usual = typical.get(x.area, typical.get(None, 1.0))
            for name, why in _load_slips(x, y, usual) if title == "Loads" and "MW" in changed else _slips(x, y, changed):
                found[name].note = why
                slips.append(found[name])
        groups.append(group)
    return Comparison(old, new, groups, slips)


def _far(change: Change, typical: float | None) -> float:
    """How far a change is from the others, for putting the largest first."""
    if not (math.isfinite(change.old) and math.isfinite(change.new)):
        return math.inf
    if change.old == 0 or change.new == 0 or change.old * change.new < 0:
        return math.inf if abs(change.new - change.old) > 1 else 0.0
    return abs(math.log(change.new / change.old / (typical if typical and change.value in DRIFTING else 1.0)))


def _lines(change: Change) -> str:
    return f" (line {change.old_line} before, line {change.new_line} now)" if change.old_line and change.new_line else ""


def as_text(result: Comparison, limit: int = 5) -> str:
    """``limit`` is how many of each list to show, 0 for all."""
    out = [f"{result.old.path} compared with {result.new.path}", ""]

    def show(items: list, say: Callable, indent: str = "  ") -> None:
        for item in items[:limit] if limit else items:
            out.extend(textwrap.wrap(say(item), 96, initial_indent=indent, subsequent_indent=indent + "    ", break_on_hyphens=False))
        if limit and len(items) > limit:
            out.append(f"{indent}... and {len(items) - limit:,} more. Add --all to see them.")

    if not result.different:
        return "\n".join([*out, "No differences in what is compared. Voltages and reactive output aren't, because the power flow sets them.", ""])
    width = max(len(g.title) for g in result.groups) + 2
    out.append(" " * width + "".join(f"{x:>11}" for x in ("in both", "gone", "new", "switched", "changed")))
    for g in result.groups:
        touched = len({(c.item, c.new_line) for changes in g.changes.values() for c in changes})
        out.append(f"{g.title:<{width}}" + "".join(f"{x:>11,}" for x in (g.both, len(g.gone), len(g.came), len(g.switched), touched)))
    out += ["", f"Changes that look like a slip: {len(result.slips):,}"]
    show(result.slips, lambda c: f"{c.item}, {c.value}: {n(c.old)} became {n(c.new)}. {c.note[0].upper()}{c.note[1:]}{_lines(c)}")
    for g in result.groups:
        if not (g.gone or g.came or g.switched or g.changes):
            continue
        out += ["", g.title]
        for word, things in (("gone", g.gone), ("new", g.came)):
            if things:
                out.append(f"  {word}: {len(things):,}")
                show(things, lambda x: x.name + (f" (line {x.where})" if x.where else ""), "    ")
        if g.switched:
            out.append(f"  switched on or off: {len(g.switched):,}")
            show(g.switched, lambda c: f"{c.item} is now {'on' if c.new else 'off'}{_lines(c)}", "    ")
        for value, changes in g.changes.items():
            usual = g.typical if value in DRIFTING and value != "MVAr" else None
            middle = "" if not usual else f". The middle one is {usual:.3g} times what it was" if abs(usual - 1) > 0.005 else ". The middle one is the same as before"
            out.append(f"  {value}: {len(changes):,} of {g.both:,} changed{middle}")
            show(sorted(changes, key=lambda c: -_far(c, usual)), lambda c: f"{c.item}: {n(c.old)} became {n(c.new)}{_lines(c)}", "    ")
    out += ["", *textwrap.wrap("A slip here is a guess from the numbers alone, and it can be a real change. A wrong value that isn't far "
                               "from the old one looks like any other change.", 96), ""]
    return "\n".join(out)


def as_json(result: Comparison, limit: int = 0) -> str:
    def value(x: float) -> float | str:
        if math.isinf(x):
            return "Inf" if x > 0 else "-Inf"
        return x

    def row(c: Change) -> dict:
        return {"item": c.item, "value": c.value, "old": value(c.old), "new": value(c.new),
                "old_line": c.old_line, "new_line": c.new_line, "slip": c.note or None}

    return json.dumps({
        "casequal": __version__, "old": result.old.path, "new": result.new.path, "slips": [row(c) for c in result.slips],
        "groups": [{"title": g.title, "in_both": g.both, "gone": [x.name for x in g.gone], "new": [x.name for x in g.came],
                    "typical_ratio": g.typical, "switched": [row(c) for c in g.switched],
                    "changed": [row(c) for changes in g.changes.values() for c in changes]} for g in result.groups],
    }, indent=2, allow_nan=False) + "\n"


def as_csv(result: Comparison, limit: int = 0) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["what", "item", "value", "old", "new", "slip", "old_line", "new_line"])
    for g in result.groups:
        writer.writerows(["gone", x.name, "", "", "", "", x.where or "", ""] for x in g.gone)
        writer.writerows(["new", x.name, "", "", "", "", "", x.where or ""] for x in g.came)
        for changes in (g.switched, *g.changes.values()):
            writer.writerows(["switched" if c.value == "in service" else "changed", c.item, c.value, n(c.old), n(c.new), c.note,
                              c.old_line or "", c.new_line or ""] for c in changes)
    return out.getvalue()
