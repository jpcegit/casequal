"""The checks.

The first twenty are NERC's steady-state case quality metrics, numbered in the
order of its report. The others are extra and marked as such. Where the report
leaves something open, docs/how-it-decides.md says what is done here.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from .model import Branch, Case, Generator
from .network import State, is_jumper, solve_state

REPORT_URL = "https://www.nerc.com/globalassets/our-work/assessments/2025-case-quality-metrics-assessment.pdf"

POWER_TOLERANCE = 0.0005  # MW or MVAr, the rounding in a RAW file
VOLTAGE_TOLERANCE = 0.00005  # per unit
RED_SHARE = 0.05  # NERC shows a score above this in red


@dataclass(slots=True)
class Finding:
    check: str
    item: str
    detail: str
    where: int  # line of the file
    accepted: str | None = None  # the reason given for accepting it


@dataclass(slots=True)
class Result:
    check: Check
    skipped: str = ""  # why the check couldn't be made
    total: int = 0
    findings: list[Finding] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def open(self) -> list[Finding]:
        return [x for x in self.findings if x.accepted is None]

    @property
    def share(self) -> float:
        return len(self.findings) / self.total if self.total else 0.0


@dataclass(frozen=True, slots=True)
class Check:
    id: str
    number: int  # NERC's number, 0 for the extra checks
    title: str
    meaning: str
    run: Callable[[Look, Result], None]


class Skip(Exception):
    """A check that can't be made on this file, with the reason."""


class Look:
    """A case with the things that several checks need."""

    def __init__(self, case: Case, include_off: bool = False) -> None:
        self.case = case
        self.include_off = include_off
        self.state: State = solve_state(case)
        self.generators = [g for g in case.generators if g.on or include_off]
        self.branches = [(n, b) for n, b in enumerate(case.branches) if b.on or include_off]

    def need_solved(self) -> None:
        if self.state.solved:
            return
        if not self.state.judged:
            raise Skip("every bus has equipment whose flow isn't worked out here, such as DC lines")
        if self.state.share == math.inf:
            raise Skip("the voltages in the file aren't a finished power flow")
        raise Skip("the voltages in the file aren't a finished power flow: what enters and leaves the buses differs by "
                   f"{100 * self.state.share:.3g}% of the load")


def size(gen: Generator, case: Case) -> float:
    """MVA size. Many files leave the machine base at the system base, which says nothing."""
    if gen.mva == case.base_mva or gen.mva <= 0:
        return gen.p_max
    return gen.mva


def label(gen: Generator) -> str:
    return f"generator {gen.bus} '{gen.id}'"


def n(value: float) -> str:
    return f"{value:.6g}"


def _say(result: Result, item: str, detail: str, where: int) -> None:
    result.findings.append(Finding(result.check.id, item, detail, where))


# NERC's metrics


def _p_max(look: Look, result: Result) -> None:
    for gen in look.case.generators:
        if gen.on:
            result.total += 1
            if gen.p > gen.p_max + POWER_TOLERANCE:
                _say(result, label(gen), f"makes {n(gen.p)} MW, and its maximum is {n(gen.p_max)} MW", gen.where)


def _p_min(look: Look, result: Result) -> None:
    for gen in look.case.generators:
        if gen.on:
            result.total += 1
            if gen.p < gen.p_min - POWER_TOLERANCE:
                _say(result, label(gen), f"makes {n(gen.p)} MW, and its minimum is {n(gen.p_min)} MW", gen.where)


def _interchange(look: Look, result: Result) -> None:
    areas = look.case.areas
    if areas is None:
        raise Skip("this format has no planned exchange between areas")
    if not areas:
        raise Skip("the file has no area data")
    result.total = 1
    total = sum(area.interchange for area in areas)
    if abs(total) > 0.05:
        _say(result, "areas", f"the planned exchanges of the {len(areas)} areas add up to {n(total)} MW, and they should add up to 0",
             areas[0].where)


def _set_points(look: Look, result: Result) -> None:
    """Two devices that hold the same bus at different voltages."""
    case = look.case
    points: dict[int, list[tuple[str, float, float, int]]] = defaultdict(list)
    for gen in case.generators:
        bus = case.buses.get(gen.bus)
        if gen.on and gen.holds_voltage and bus and bus.type in (2, 3) and gen.q_max != gen.q_min:
            points[gen.controls].append((label(gen), gen.set_point, gen.set_point, gen.where))
    for shunt in case.switched_shunts:
        if shunt.on and shunt.holds_voltage:
            points[shunt.controls].append((f"switched shunt {shunt.bus} '{shunt.id}'".replace(" ''", ""),
                                           shunt.v_low, shunt.v_high, shunt.where))
    for branch in case.branches:
        if branch.on:
            for control in branch.controls:
                points[control.bus].append((branch.name, control.v_low, control.v_high, branch.where))
    for bus_number, devices in sorted(points.items()):
        result.total += 1
        low = max(devices, key=lambda d: d[1])  # the highest lower limit
        high = min(devices, key=lambda d: d[2])  # the lowest upper limit
        if low[1] > high[2] + VOLTAGE_TOLERANCE:
            _say(result, f"bus {bus_number}", f"{_aim(high)}, and {_aim(low)}", case.buses[bus_number].where
                 if bus_number in case.buses else low[3])


def _aim(device: tuple[str, float, float, int]) -> str:
    name, low, high, _ = device
    return f"{name} holds it at {n(low)} pu" if low == high else f"{name} holds it between {n(low)} and {n(high)} pu"


def _tap_steps(look: Look, result: Result, limit: float) -> None:
    if look.case.areas is None:
        raise Skip("this format has no automatic tap changing")
    for branch in look.case.branches:
        for control in branch.controls:
            if not branch.on:
                continue
            result.total += 1
            if not control.tap_step:
                if "Some have no tap steps entered, and those aren't judged." not in result.notes:
                    result.notes.append("Some have no tap steps entered, and those aren't judged.")
                continue
            band = control.v_high - control.v_low
            if band / control.tap_step < limit - 1e-6:
                _say(result, branch.name, f"the voltage band is {n(band)} pu wide and one tap step is {n(control.tap_step)} pu, "
                     f"{band / control.tap_step:.3g} steps", branch.where)


def _ratings(look: Look, result: Result) -> Iterator[tuple[Branch, str, float, float, float]]:
    missing = 0
    for _, branch in look.branches:
        for winding in branch.windings:
            a, b, c = winding.rates
            missing += a <= 0
            yield branch, f"{branch.name} {winding.label}".rstrip(), a, b, c
    if missing:
        result.notes.append(f"{missing} have no Rate A (0 in the file), and those aren't judged.")


def _low_emergency(look: Look, result: Result) -> None:
    for branch, name, a, b, _ in _ratings(look, result):
        if a > 0 and b > 0:
            result.total += 1
            if b < a - POWER_TOLERANCE:
                _say(result, name, f"the emergency rating (Rate B) is {n(b)}, below the normal rating (Rate A) of {n(a)}", branch.where)


def _high_emergency(look: Look, result: Result) -> None:
    for branch, name, a, b, _ in _ratings(look, result):
        if a > 0 and b > 0:
            result.total += 1
            if b > 3.0 * a + POWER_TOLERANCE:
                _say(result, name, f"the emergency rating (Rate B) is {n(b)}, {b / a:.3g} times the normal rating (Rate A) of {n(a)}",
                     branch.where)


def _overloads(look: Look, result: Result, limit: float) -> None:
    look.need_solved()
    case = look.case
    for position, branch in look.branches:
        flows = look.state.flows.get(position)
        if not flows:
            continue
        as_current = case.transformer_rating_is_current if branch.transformer else case.line_rating_is_current
        loads = [None if f is None else abs(f.current) * case.base_mva if as_current else abs(f.power) for f in flows]
        for k, winding in enumerate(branch.windings):
            here = loads if len(branch.windings) == 1 else loads[k : k + 1]
            seen = [x for x in here if x is not None]
            if winding.rates[0] <= 0 or not seen:
                continue
            result.total += 1
            part = max(seen) / winding.rates[0]
            if part > limit + 1e-6:
                _say(result, f"{branch.name} {winding.label}".rstrip(),
                     f"carries {n(max(seen))} MVA, {100 * part:.1f}% of its normal rating (Rate A) of {n(winding.rates[0])}", branch.where)


def _at_limits(look: Look, result: Result) -> None:
    look.need_solved()
    for gen in look.case.generators:
        if not gen.on or gen.wind or gen.p <= 0 or size(gen, look.case) <= 10 or gen.q_max == gen.q_min:
            continue
        result.total += 1
        if gen.q >= gen.q_max - POWER_TOLERANCE:
            _say(result, label(gen), f"makes {n(gen.q)} MVAr, at its maximum of {n(gen.q_max)}", gen.where)
        elif gen.q <= gen.q_min + POWER_TOLERANCE:
            _say(result, label(gen), f"makes {n(gen.q)} MVAr, at its minimum of {n(gen.q_min)}", gen.where)


def _limit_power_factor(look: Look, result: Result) -> None:
    for gen in look.generators:
        if gen.p_max in (0, math.inf) or size(gen, look.case) <= 10:
            continue
        result.total += 1
        real = abs(gen.p_max)
        making = real / math.hypot(real, gen.q_max) if gen.q_max > 0 else 1.0
        taking = real / math.hypot(real, gen.q_min) if gen.q_min < 0 else 1.0
        parts = []
        if making < 0.80 - 1e-6:
            parts.append(f"making its maximum of {n(gen.q_max)} MVAr would mean a power factor of {making:.2f} (0.80 expected)"
                         if gen.q_max < math.inf else "it has no limit on the reactive power it makes")
        if taking < 0.85 - 1e-6:
            parts.append(f"taking in its {n(-gen.q_min)} MVAr would mean a power factor of {taking:.2f} (0.85 expected)"
                         if gen.q_min > -math.inf else "it has no limit on the reactive power it takes in")
        if parts:
            _say(result, label(gen), f"at {n(gen.p_max)} MW, " + ", and ".join(parts), gen.where)


def _circulating(look: Look, result: Result) -> None:
    look.need_solved()
    base = look.case.base_mva
    groups: dict[tuple[int, ...], list[tuple[Branch, list]]] = defaultdict(list)
    for position, branch in look.branches:
        flows = look.state.flows.get(position)
        if branch.transformer and flows and None not in flows:
            groups[tuple(sorted(branch.buses))].append((branch, flows))
    for ends, group in groups.items():
        if len(group) < 2:
            continue
        result.total += 1
        for bus in ends:
            currents = [(b, flows[b.buses.index(bus)].current) for b, flows in group]
            pairs = [(a, b, abs(x) * base, abs(y) * base) for i, (a, x) in enumerate(currents) for b, y in currents[i + 1 :]
                     if (x * y.conjugate()).real < 0 and min(abs(x), abs(y)) * base > 0.1]
            if pairs:
                one, two, x, y = max(pairs, key=lambda p: min(p[2:]))
                _say(result, f"transformers {'-'.join(map(str, one.buses))} '{one.id}' and '{two.id}'",
                     f"they sit side by side and carry current in opposite directions ({n(x)} and {n(y)} MVA at 1 pu)", one.where)
                break


def _load_power_factor(look: Look, result: Result) -> None:
    case = look.case
    for load in case.loads:
        bus = case.buses.get(load.bus)
        if not (load.on or look.include_off) or not bus or bus.type == 4:
            continue
        power = load.power(bus.vm)
        if abs(power) <= 2 or power.real <= 0 or power.imag <= 0:
            continue
        result.total += 1
        factor = power.real / abs(power)
        if factor < 0.5:
            _say(result, f"load {load.bus} '{load.id}'".replace(" ''", ""),
                 f"draws {n(power.real)} MW and {n(power.imag)} MVAr, a power factor of {factor:.2f} (0.5 or more expected)", load.where)
    if case.loads_are_per_bus:
        result.notes.append("This format has one load for each bus, so several loads at a bus are judged as one.")


def _source(look: Look, result: Result) -> None:
    empty = 0
    known = False
    for gen in look.generators:
        if gen.r_source is None or gen.x_source is None:
            continue
        known = True
        if abs(gen.x_source) >= 9999:
            continue
        if gen.r_source == 0 and gen.x_source == 0:
            empty += 1
            continue
        result.total += 1
        if gen.r_source >= gen.x_source:
            _say(result, label(gen), f"the source resistance is {n(gen.r_source)} pu and the reactance {n(gen.x_source)} pu. The resistance "
                 "should be the smaller one", gen.where)
    if not known:
        raise Skip("this format has no generator source impedance")
    if empty:
        result.notes.append(f"{empty} have no source impedance at all (0 and 0), and those aren't judged.")


def _terminal_voltage(look: Look, result: Result) -> None:
    case = look.case
    if case.areas is None:
        raise Skip("in this format a generator can only hold the voltage of its own bus")
    look.need_solved()
    for gen in case.generators:
        if not gen.on or gen.controls == gen.bus or gen.synchronous is False or gen.bus not in case.buses:
            continue
        result.total += 1
        vm = case.buses[gen.bus].vm
        if not 0.95 - VOLTAGE_TOLERANCE <= vm <= 1.05 + VOLTAGE_TOLERANCE:
            _say(result, label(gen), f"its own bus is at {n(vm)} pu, outside 0.95 to 1.05, while it holds the voltage of bus {gen.controls}",
                 gen.where)


def _capability(look: Look, result: Result) -> None:
    raise Skip("the capability curves of generators aren't in this file. PSS/E keeps them in a separate one")


def _x_over_r(look: Look, result: Result) -> None:
    for _, branch in look.branches:
        if len(branch.buses) == 2 and is_jumper(branch):
            continue
        for pair in branch.impedances:
            if pair.r <= 0 or pair.x <= 0:
                continue
            result.total += 1
            ratio = pair.x / pair.r
            name = f"{branch.name} {pair.label}".rstrip()
            if branch.transformer and not 5 <= ratio <= 2000:
                _say(result, name, f"X is {ratio:.4g} times R, and 5 to 2,000 is expected for a transformer", branch.where)
            elif not branch.transformer and ratio >= 100:
                _say(result, name, f"X is {ratio:.4g} times R, and less than 100 is expected for a line", branch.where)
    if look.case.areas is None:
        result.notes.append("This format doesn't say which branches are transformers. Here they are those with a tap ratio other than 1, "
                            "a phase shift, or a ratio of 1 between two voltage levels.")


def _gas(look: Look, result: Result) -> None:
    raise Skip("this compares a summer case with a winter case, and needs to know which generators burn gas")


# Extra checks


def _missing_bus(look: Look, result: Result) -> None:
    case = look.case
    result.total = len(case.loads) + len(case.generators) + len(case.branches) + len(case.switched_shunts)
    for what, bus, where in case.bad_references:
        _say(result, what, f"refers to bus {bus}, which isn't in the file", where)


def _limits_swapped(look: Look, result: Result) -> None:
    for gen in look.generators:
        result.total += 1
        parts = []
        if gen.p_min > gen.p_max + POWER_TOLERANCE:
            parts.append(f"the minimum of {n(gen.p_min)} MW is above the maximum of {n(gen.p_max)} MW")
        if gen.q_min > gen.q_max + POWER_TOLERANCE:
            parts.append(f"the minimum of {n(gen.q_min)} MVAr is above the maximum of {n(gen.q_max)} MVAr")
        if parts:
            _say(result, label(gen), ", and ".join(parts), gen.where)


def _voltage_levels(look: Look, result: Result) -> None:
    buses = look.case.buses
    for _, branch in look.branches:
        if branch.transformer or any(bus not in buses for bus in branch.buses):
            continue
        result.total += 1
        a, b = (buses[bus].kv for bus in branch.buses)
        if a > 0 and b > 0 and abs(a - b) > 1e-6 * max(a, b):
            _say(result, branch.name, f"joins a {n(a)} kV bus and a {n(b)} kV bus, and isn't entered as a transformer", branch.where)


def _third_rating(look: Look, result: Result) -> None:
    for branch, name, _, b, c in _ratings(look, Result(result.check)):
        if b > 0 and c > 0:
            result.total += 1
            if c < b - POWER_TOLERANCE:
                _say(result, name, f"Rate C is {n(c)}, below Rate B of {n(b)}", branch.where)


CHECKS: tuple[Check, ...] = (
    Check("pmax", 1, "Output above the maximum", "a generator makes more than it says it can", _p_max),
    Check("pmin", 2, "Output below the minimum", "a generator makes less than it says it can", _p_min),
    Check("interchange", 3, "Planned exchange between areas", "what areas plan to send each other should add up to 0", _interchange),
    Check("set-points", 4, "Conflicting voltage set points", "two devices hold one bus at different voltages", _set_points),
    Check("tap-step", 5, "Voltage band narrow for the tap step", "the band is under 1.6 tap steps wide, so the tap can keep switching back and forth",
          lambda look, result: _tap_steps(look, result, 1.6)),
    Check("tap-step-severe", 6, "Voltage band under one tap step", "the band is under one tap step wide, so a step can miss it",
          lambda look, result: _tap_steps(look, result, 1.0)),
    Check("low-emergency", 7, "Emergency rating below the normal rating", "Rate B is under Rate A", _low_emergency),
    Check("high-emergency", 8, "Emergency rating very high", "Rate B is over 3 times Rate A", _high_emergency),
    Check("overload", 9, "Overloads", "a branch carries more than its normal rating", lambda look, result: _overloads(look, result, 1.0)),
    Check("overload-severe", 10, "Overloads above 105%", "a branch carries over 105% of its normal rating",
          lambda look, result: _overloads(look, result, 1.05)),
    Check("reactive-at-limit", 11, "Reactive power at its limit", "a generator has no reactive power left to give or take", _at_limits),
    Check("reactive-limit-pf", 12, "Reactive limits too wide", "the limits would mean an unlikely power factor", _limit_power_factor),
    Check("circulating", 13, "Current circulating between transformers", "transformers side by side work against each other", _circulating),
    Check("load-pf", 14, "Load power factor under 0.5", "a load draws far more reactive than real power", _load_power_factor),
    Check("source-r-x", 15, "Generator source resistance too high", "the resistance should be below the reactance", _source),
    Check("terminal-voltage", 16, "Generator terminal voltage", "a generator holds another bus while its own is out of 0.95 to 1.05 pu",
          _terminal_voltage),
    Check("capability-curve", 17, "Capability curve", "the curve shouldn't cut into the entered limits", _capability),
    Check("x-over-r", 18, "Unlikely X/R ratio", "X against R is outside the usual range", _x_over_r),
    Check("gas-summer", 19, "Gas plants, summer against winter", "output in summer should be lower than in winter", _gas),
    Check("gas-winter", 20, "Gas plants, winter against summer", "output in winter should be higher than in summer", _gas),
    Check("missing-bus", 0, "Bus that isn't in the file", "equipment is attached to a bus that doesn't exist", _missing_bus),
    Check("limits-swapped", 0, "Minimum above the maximum", "a generator's limits contradict each other", _limits_swapped),
    Check("voltage-levels", 0, "Line between two voltage levels", "a line joins buses of different voltage", _voltage_levels),
    Check("rate-c", 0, "Rate C below Rate B", "the ratings aren't in rising order", _third_rating),
)
BY_ID = {check.id: check for check in CHECKS}


@dataclass(slots=True)
class Outcome:
    case: Case
    state: State
    results: list[Result]

    @property
    def open(self) -> int:
        return sum(len(r.open) for r in self.results)

    @property
    def accepted(self) -> int:
        return sum(len(r.findings) - len(r.open) for r in self.results)


def check(case: Case, only: set[str] | None = None, include_off: bool = False,
          accepted: dict[tuple[str, str], str] | None = None) -> Outcome:
    look = Look(case, include_off)
    results = []
    for item in CHECKS:
        if only and item.id not in only:
            continue
        result = Result(item)
        try:
            item.run(look, result)
        except Skip as reason:
            result.skipped = str(reason)
        for finding in result.findings:
            if accepted:
                finding.accepted = accepted.get((finding.check, finding.item))
        results.append(result)
    return Outcome(case, look.state, results)
