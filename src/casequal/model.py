"""The parts of a grid model that the checks look at.

Both readers fill in these classes. Impedances are kept as the file gives them
(for the checks) and again in per unit on the system base (for the flows).
Angles are in degrees, powers in MW and MVAr. ``where`` is the line of the file.
"""

from __future__ import annotations

from dataclasses import dataclass, field

LARGEST = 1e12  # nothing in a grid model comes near this, so a larger number is a mistake

class CaseError(Exception):
    """The file can't be read, with a reason meant for a person."""


@dataclass(slots=True)
class Bus:
    number: int
    name: str
    kv: float
    type: int  # 1 load, 2 generator, 3 swing, 4 isolated
    vm: float
    va: float
    where: int = 0
    area: int = 0


@dataclass(slots=True)
class Load:
    bus: int
    id: str
    on: bool
    p: float
    q: float
    current: complex = 0j  # part that follows the voltage, MVA at 1 pu
    admittance: complex = 0j  # part that follows the voltage squared, MVA at 1 pu
    where: int = 0

    def power(self, vm: float) -> complex:
        return complex(self.p, self.q) + self.current * vm + self.admittance * vm * vm


@dataclass(slots=True)
class Generator:
    bus: int
    id: str
    on: bool
    p: float
    q: float
    p_max: float
    p_min: float
    q_max: float
    q_min: float
    set_point: float
    controls: int  # the bus whose voltage it holds
    mva: float
    holds_voltage: bool = True
    wind: bool = False
    synchronous: bool | None = None  # None: the file doesn't say
    r_source: float | None = None
    x_source: float | None = None
    where: int = 0


@dataclass(slots=True)
class Control:
    """Automatic tap changing that holds a voltage inside a band."""

    bus: int
    v_high: float
    v_low: float
    tap_step: float | None  # per unit


@dataclass(slots=True)
class Winding:
    """One rated side of a branch. Ratings of 0 mean that none was entered."""

    label: str
    rates: tuple[float, float, float]


@dataclass(slots=True)
class Impedance:
    """An R and X pair as entered, with the label of the windings it is for."""

    label: str
    r: float
    x: float


@dataclass(slots=True)
class Branch:
    """A line, a two-winding transformer or a three-winding transformer."""

    buses: tuple[int, ...]
    id: str
    on: bool
    transformer: bool
    windings: list[Winding]
    impedances: list[Impedance]
    # For the flows: one series impedance from each bus to the middle (three
    # windings) or a single one between the two buses, on the system base.
    z: tuple[complex, ...] = ()
    taps: tuple[complex, ...] = ()
    b: float = 0.0
    shunts: tuple[complex, ...] = ()  # G + jB in per unit at each bus
    winding_on: tuple[bool, ...] = ()
    controls: list[Control] = field(default_factory=list)
    where: int = 0

    @property
    def name(self) -> str:
        kind = "transformer" if self.transformer else "line"
        return f"{kind} {'-'.join(map(str, self.buses))} '{self.id}'"


@dataclass(slots=True)
class SwitchedShunt:
    bus: int
    id: str
    on: bool
    b: float  # MVAr at 1 pu as it stands now
    controls: int
    holds_voltage: bool
    v_high: float
    v_low: float
    where: int = 0


@dataclass(slots=True)
class Area:
    number: int
    name: str
    interchange: float
    where: int = 0


@dataclass(slots=True)
class Case:
    path: str
    format: str
    base_mva: float
    buses: dict[int, Bus] = field(default_factory=dict)
    loads: list[Load] = field(default_factory=list)
    shunts: list[tuple[int, complex]] = field(default_factory=list)  # in-service, G + jB, MVA at 1 pu
    generators: list[Generator] = field(default_factory=list)
    branches: list[Branch] = field(default_factory=list)
    switched_shunts: list[SwitchedShunt] = field(default_factory=list)
    areas: list[Area] | None = None  # None: the format has no planned interchange
    joined: list[tuple[int, int]] = field(default_factory=list)  # closed switches
    unmodelled: set[int] = field(default_factory=set)  # buses with DC lines, FACTS and the like
    line_rating_is_current: bool = False
    transformer_rating_is_current: bool = False
    loads_are_per_bus: bool = False
    bad_references: list[tuple[str, int, int]] = field(default_factory=list)  # what, missing bus, where
    dc_lines: int = 0  # MATPOWER DC lines checked for missing endpoints
