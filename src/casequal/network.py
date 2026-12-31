"""Works out the flow in each branch from the voltages stored in the file.

Nothing is solved here. The file already holds a voltage for every bus, and with
those the flows follow from Ohm's law. If the file holds a finished power flow,
what flows into each bus also flows out of it. ``State.solved`` says whether it does.
"""

from __future__ import annotations

import cmath
import math
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

from .model import Branch, Case

# Branches with less reactance than this are switches or bus ties in practice,
# and dividing by it would only magnify rounding.
JUMPER_X = 0.0001
# The file counts as solved when the leftovers at all buses add up to at most
# this share of the load.
SOLVED_SHARE = 0.01
_MOST_DECIMALS = 12  # a value with this many wasn't rounded


@dataclass(slots=True)
class Flow:
    """What enters a branch at one of its buses."""

    power: complex  # MVA
    current: complex  # per unit


@dataclass(slots=True)
class State:
    flows: dict[int, list[Flow | None]] = field(default_factory=dict)  # by position in case.branches
    mismatch: float = 0.0  # MVA, all buses added up
    load: float = 0.0  # MVA
    worst: tuple[float, int] = (0.0, 0)  # MVA, bus
    left_out: int = 0  # buses not judged, because of DC lines and the like
    judged: int = 0
    # Buses joined by switches are one place, named by the lowest bus number.
    leftovers: dict[int, complex] = field(default_factory=dict)  # MVA that enters and doesn't leave, by place
    rounding: dict[int, float] = field(default_factory=dict)  # MVA that the rounding of the voltages and impedances can explain, by place
    place_of: dict[int, int] = field(default_factory=dict)  # by bus

    @property
    def share(self) -> float:
        return self.mismatch / self.load if self.load else (0.0 if self.mismatch < 1e-6 else math.inf)

    @property
    def solved(self) -> bool:
        return self.judged > 0 and self.share <= SOLVED_SHARE


def is_jumper(branch: Branch) -> bool:
    return len(branch.buses) == 2 and abs(branch.z[0].imag) <= JUMPER_X and abs(branch.z[0]) <= 2 * JUMPER_X


def branch_flow(branch: Branch, voltages: list[complex], base: float) -> list[Flow | None]:
    """The flow into the branch at each of its buses, or None where it can't be told."""
    count = len(voltages)
    inner = [v / tap for v, tap in zip(voltages, branch.taps, strict=True)]
    if count == 2:
        if is_jumper(branch):
            return [None, None]
        through = (inner[0] - inner[1]) / branch.z[0]
        charging = 0.5j * branch.b
        into = [through + inner[0] * charging, -through + inner[1] * charging]
    else:
        if any(on and z == 0 for on, z in zip(branch.winding_on, branch.z, strict=True)):
            return [None] * count
        gates = [1 / z if on else 0j for on, z in zip(branch.winding_on, branch.z, strict=True)]
        total = sum(gates)
        middle = sum(g * v for g, v in zip(gates, inner, strict=True)) / total if total else 0j
        into = [g * (v - middle) for g, v in zip(gates, inner, strict=True)]
    out: list[Flow | None] = []
    for n, v in enumerate(voltages):
        current = into[n] / branch.taps[n].conjugate()
        if branch.shunts:
            current += branch.shunts[n] * v
        out.append(Flow(v * current.conjugate() * base, current))
    return out


def half_step(values: Iterable[float]) -> float:
    """Half of the last decimal these values were written with. A few longer ones don't change that."""
    # Repeated values count separately in the percentile, but need rounding only once.
    counts = Counter(values)
    rank = int(0.98 * counts.total())
    lengths = [0] * (_MOST_DECIMALS + 1)
    for value, count in counts.items():
        lengths[decimals(value)] += count
    for places, count in enumerate(lengths[:-1]):
        rank -= count
        if rank < 0:
            return 0.5 * 10.0**-places
    return 0.0


def decimals(value: float) -> int:
    tolerance = 1e-13 * max(1.0, abs(value))
    for places in range(_MOST_DECIMALS):
        if abs(round(value, places) - value) <= tolerance:
            return places
    return _MOST_DECIMALS


def solve_state(case: Case) -> State:
    state = State()
    # How far a stored voltage can be from the one that was worked out, in per unit.
    blur = half_step(bus.vm for bus in case.buses.values()) + math.radians(half_step(bus.va for bus in case.buses.values()))
    blunt = {kind: math.sqrt(2) * half_step(part for branch in case.branches if branch.transformer == kind
                                             for pair in branch.impedances for part in (pair.r, pair.x)) for kind in (False, True)}
    slack = dict.fromkeys(case.buses, 0.0)
    voltage = {n: cmath.rect(bus.vm, math.radians(bus.va)) for n, bus in case.buses.items()}
    balance = dict.fromkeys(case.buses, 0j)
    group = {n: n for n in case.buses}

    def root(n: int) -> int:
        while group[n] != n:
            group[n] = group[group[n]]
            n = group[n]
        return n

    def join(a: int, b: int) -> None:
        a, b = root(a), root(b)
        group[max(a, b)] = min(a, b)

    skip = set(case.unmodelled)
    for a, b in case.joined:
        join(a, b)
    for n, branch in enumerate(case.branches):
        if not branch.on or any(bus not in voltage for bus in branch.buses):
            continue
        flows = branch_flow(branch, [voltage[bus] for bus in branch.buses], case.base_mva)
        state.flows[n] = flows
        for bus, flow in zip(branch.buses, flows, strict=True):
            if flow is not None:
                balance[bus] -= flow.power
            elif len(flows) > 2:
                skip.add(bus)
        if flows[0] is None and len(flows) == 2:
            join(*branch.buses)
            for bus, tap in zip(branch.buses, branch.taps, strict=True):  # its charging still counts
                balance[bus] += 0.5j * branch.b * abs(voltage[bus] / tap) ** 2 * case.base_mva
            continue
        smallest = min((abs(complex(pair.r, pair.x)) for pair in branch.impedances), default=0.0)
        for k, bus in enumerate(branch.buses):
            z, flow = abs(branch.z[k if len(flows) > 2 else 0]), flows[k]
            if z and smallest and flow is not None:
                slack[bus] += 2 * blur * case.base_mva / (z * abs(branch.taps[k])) + abs(flow.power) * blunt[branch.transformer] / smallest
    for load in case.loads:
        if load.on and load.bus in voltage:
            drawn = load.power(case.buses[load.bus].vm)
            balance[load.bus] -= drawn
            if case.buses[load.bus].type != 4:
                state.load += abs(drawn)
    for at, admittance in case.shunts:
        if at in voltage:
            balance[at] -= admittance.conjugate() * case.buses[at].vm ** 2
    for shunt in case.switched_shunts:
        if shunt.on and shunt.bus in voltage:
            balance[shunt.bus] += 1j * shunt.b * case.buses[shunt.bus].vm ** 2
    for gen in case.generators:
        if gen.on and gen.bus in voltage:
            balance[gen.bus] += complex(gen.p, gen.q)

    skipped = {root(n) for n in skip}
    for n, place in case.buses.items():
        if place.type == 4:
            continue
        top = state.place_of[n] = root(n)
        if top in skipped:
            state.left_out += 1
            continue
        state.judged += 1
        state.leftovers[top] = state.leftovers.get(top, 0j) + balance[n]
        state.rounding[top] = state.rounding.get(top, 0.0) + slack[n]
    for n, left in state.leftovers.items():
        size = abs(left)
        state.mismatch += size
        if size > state.worst[0]:
            state.worst = (size, n)
    return state
