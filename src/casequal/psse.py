"""Reads PSS/E power flow files (``.raw``).

Revision 33 has a fixed layout. From revision 34 on, the program writes a label
line starting with ``@!`` above each kind of record, and this goes by those
labels. Older revisions, and newer files with the labels taken out, are refused:
guessing at the columns would put wrong numbers into every check.
"""

from __future__ import annotations

import cmath
import math
import re
from collections.abc import Iterator

from .model import (
    LARGEST,
    Area,
    Branch,
    Bus,
    Case,
    CaseError,
    Control,
    Generator,
    Impedance,
    Load,
    SwitchedShunt,
    Winding,
)

_END = re.compile(r"^\s*0\s*(/.*)?$")
_BEGIN = re.compile(r"BEGIN\s+(.*?)\s+DATA", re.I)
_QUOTED = re.compile(r"'[^']*'")

# The order of the sections in revision 33.
_ORDER = ["BUS", "LOAD", "FIXED SHUNT", "GENERATOR", "BRANCH", "TRANSFORMER", "AREA", "TWO-TERMINAL DC", "VSC DC LINE",
          "IMPEDANCE CORRECTION", "MULTI-TERMINAL DC", "MULTI-SECTION LINE", "ZONE", "INTER-AREA TRANSFER", "OWNER",
          "FACTS DEVICE", "SWITCHED SHUNT", "GNE", "INDUCTION MACHINE"]

_OWNERS = "O1 F1 O2 F2 O3 F3 O4 F4"
_LAYOUT_33 = {
    "BUS": ["I NAME BASKV IDE AREA ZONE OWNER VM VA NVHI NVLO EVHI EVLO"],
    "LOAD": ["I ID STAT AREA ZONE PL QL IP IQ YP YQ OWNER SCALE INTRPT"],
    "FIXED SHUNT": ["I ID STAT GL BL"],
    "GENERATOR": [f"I ID PG QG QT QB VS IREG MBASE ZR ZX RT XT GTAP STAT RMPCT PT PB {_OWNERS} WMOD WPF"],
    "BRANCH": [f"I J CKT R X B RATE1 RATE2 RATE3 GI BI GJ BJ STAT MET LEN {_OWNERS}"],
    "TRANSFORMER": [
        f"I J K CKT CW CZ CM MAG1 MAG2 NMETR NAME STAT {_OWNERS} VECGRP",
        "R1-2 X1-2 SBASE1-2 R2-3 X2-3 SBASE2-3 R3-1 X3-1 SBASE3-1 VMSTAR ANSTAR",
        *(f"WINDV{n} NOMV{n} ANG{n} RATE{n}-1 RATE{n}-2 RATE{n}-3 COD{n} CONT{n} RMA{n} RMI{n} VMA{n} VMI{n} NTP{n} "
          f"TAB{n} CR{n} CX{n} CNXA{n}" for n in (1, 2, 3)),
    ],
    "AREA": ["I ISW PDES PTOL ARNAME"],
    "SWITCHED SHUNT": ["I MODSW ADJM STAT VSWHI VSWLO SWREG RMPCT RMIDNT BINIT"],
}
_NEEDED = {
    "BUS": ["I BASKV IDE VM VA"],
    "LOAD": ["I ID STAT PL QL IP IQ YP YQ"],
    "FIXED SHUNT": ["I ID STAT GL BL"],
    "GENERATOR": ["I ID PG QG QT QB VS IREG MBASE ZR ZX STAT PT PB WMOD"],
    "BRANCH": ["I J CKT R X B RATE1 RATE2 RATE3 GI BI GJ BJ STAT"],
    "TRANSFORMER": ["I J K CKT CW CZ CM MAG1 MAG2 STAT", "R1-2 X1-2 SBASE1-2 R2-3 X2-3 SBASE2-3 R3-1 X3-1 SBASE3-1",
                    *(f"WINDV{n} NOMV{n} ANG{n} RATE{n}-1 RATE{n}-2 RATE{n}-3 COD{n} CONT{n} RMA{n} RMI{n} VMA{n} VMI{n} NTP{n}"
                      for n in (1, 2, 3))],
    "AREA": ["I PDES"],
    "SWITCHED SHUNT": ["I MODSW STAT VSWHI VSWLO SWREG BINIT"],
    "SYSTEM SWITCHING DEVICE": ["I J STAT"],
}
# What PSS/E takes a blank to mean, where that isn't 0.
_BLANK: dict[str, str | float] = {
    "ID": "1", "CKT": "1", "STAT": 1.0, "IDE": 1.0, "VM": 1.0, "VS": 1.0, "ZX": 1.0, "QT": 9999.0, "QB": -9999.0,
    "PT": 9999.0, "PB": -9999.0, "CW": 1.0, "CZ": 1.0, "CM": 1.0, "VSWHI": 1.0, "VSWLO": 1.0, "MODSW": 1.0,
    **{f"WINDV{n}": 1.0 for n in (1, 2, 3)}, **{f"RMA{n}": 1.1 for n in (1, 2, 3)}, **{f"RMI{n}": 0.9 for n in (1, 2, 3)},
    **{f"VMA{n}": 1.1 for n in (1, 2, 3)}, **{f"VMI{n}": 0.9 for n in (1, 2, 3)}, **{f"NTP{n}": 33.0 for n in (1, 2, 3)},
}
_UNLIMITED = {"QT", "QB", "PT", "PB"}
_SAME = {"STATUS": "STAT", "ST": "STAT", "SWREM": "SWREG"}


class _Columns:
    """Where each named column sits in one kind of record line."""

    def __init__(self, names: list[str]) -> None:
        self.at = {name: n for n, name in reversed(list(enumerate(names)))}


class _Row:
    __slots__ = ("cells", "columns", "where")

    def __init__(self, cells: list[str], columns: _Columns, where: int) -> None:
        self.cells, self.columns, self.where = cells, columns, where

    def text(self, name: str) -> str:
        n = self.columns.at.get(name)
        if n is None or n >= len(self.cells):
            return str(_BLANK.get(name, ""))
        return self.cells[n].strip().strip("'").strip() or str(_BLANK.get(name, ""))

    def number(self, name: str) -> float:
        n = self.columns.at.get(name)
        cell = self.cells[n].strip() if n is not None and n < len(self.cells) else ""
        if not cell:
            return float(_BLANK.get(name, 0.0))
        try:
            value = float(cell)
        except ValueError:
            try:
                value = float(cell.strip("'").replace("D", "E").replace("d", "e"))
            except ValueError:
                value = math.nan
        if abs(value) == math.inf and name in _UNLIMITED:  # PSS/E writes 9999, and some other programs write Inf
            return value
        if not abs(value) < LARGEST:
            raise CaseError(f"line {self.where}: {name} should be a number, not {cell!r}")
        return value

    def whole(self, name: str) -> int:
        value = self.number(name)
        if not value.is_integer():
            raise CaseError(f"line {self.where}: {name} needs an integer, got {value}")
        return int(value)


def _cells(line: str) -> list[str]:
    if "'" in line:
        held: list[str] = []

        def hold(match: re.Match[str]) -> str:
            held.append(match.group())
            return f"\0{len(held) - 1}\0"

        line = _QUOTED.sub(hold, line)
        cells = _split(line)
        return [re.sub("\0(\\d+)\0", lambda m: held[int(m.group(1))], cell) if "\0" in cell else cell for cell in cells]
    return _split(line)


def _split(line: str) -> list[str]:
    if "/" in line:
        line = line[: line.index("/")]
    return line.split(",") if "," in line else line.split()


def _label(text: str) -> str:
    name = re.sub(r"[\s']", "", text).upper()
    return _SAME.get(name, name)


class _File:
    def __init__(self, text: str) -> None:
        self.lines = text.splitlines()
        self.at = 0
        head = self._next_data()
        if head is None:
            raise CaseError("the file is empty")
        cells = _cells(head[1])
        try:
            self.base = float(cells[1])
            self.revision = int(float(cells[2]))
        except (IndexError, ValueError, OverflowError):
            raise CaseError("the first line doesn't look like a PSS/E RAW file. It should give the system base and the "
                            "revision, like '0, 100.00, 33'") from None
        if self.revision < 33:
            raise CaseError(f"this is a revision {self.revision} RAW file, and only 33 and newer are read. "
                            "Save it again from PSS/E or PowerWorld as revision 33")
        self.transformer_current = _positive(cells, 3)
        self.line_current = _positive(cells, 4)
        if self.revision == 33:
            self.at = head[0] + 2  # two title lines
            self.section = "BUS"
        else:
            self.section = "SYSTEM-WIDE"
            title = [n for n in range(head[0], min(head[0] + 6, len(self.lines))) if not self.lines[n].startswith("@!")][:2]
            self.at = title[-1] + 1 if title else head[0]

    def _next_data(self) -> tuple[int, str] | None:
        while self.at < len(self.lines):
            line = self.lines[self.at]
            self.at += 1
            if line.strip() and not line.lstrip().startswith("@!"):
                return self.at, line
        return None

    def sections(self) -> Iterator[tuple[str, list[_Columns], list[tuple[int, str]]]]:
        while self.section:
            labels: list[_Columns] = []
            rows: list[tuple[int, str]] = []
            name, self.section = self.section, ""
            while self.at < len(self.lines):
                line = self.lines[self.at]
                self.at += 1
                if line.startswith("@!"):
                    if self.revision > 33 and not rows:
                        labels.append(_Columns([_label(x) for x in line[2:].split(",")]))
                    continue
                if not line.strip():
                    continue
                if line.strip().upper() == "Q":
                    break
                if _END.match(line):
                    self.section = self._after(name, line)
                    break
                rows.append((self.at, line))
            yield name, labels, rows

    def _after(self, name: str, line: str) -> str:
        if self.revision == 33:  # a fixed order, and the comment on the line may be missing
            place = _ORDER.index(name) + 1
            return _ORDER[place] if place < len(_ORDER) else ""
        found = _BEGIN.search(line)
        if found:
            title = re.sub(r"\s+", " ", found.group(1).upper())
            for known in (*_ORDER, "SYSTEM SWITCHING DEVICE", "SUBSTATION"):
                if title == known or (title.startswith(known + " ") and known not in ("LOAD", "BRANCH")):
                    return known
            for start, known in (("VOLTAGE SOURCE", "VSC DC LINE"), ("VSC", "VSC DC LINE"), ("FACTS", "FACTS DEVICE"),
                                 ("AREA", "AREA"), ("MULTI-SECTION", "MULTI-SECTION LINE")):
                if title.startswith(start):
                    return known
            return title
        return ""


def _positive(cells: list[str], n: int) -> bool:
    try:
        return float(cells[n]) > 0
    except (IndexError, ValueError):
        return False


def read(text: str, path: str) -> Case:
    source = _File(text)
    if not 0 < source.base < LARGEST:
        raise CaseError("the system base on the first line has to be above zero")
    case = Case(path, f"PSS/E RAW, revision {source.revision}", source.base, areas=[],
                line_rating_is_current=source.line_current, transformer_rating_is_current=source.transformer_current)
    seen = set()
    for name, labels, lines in source.sections():
        seen.add(name)
        if not lines:
            continue
        columns = _columns(name, labels, source.revision) if name in _NEEDED else []
        rows = [(where, _cells(line)) for where, line in lines]
        if name == "TRANSFORMER":
            _transformers(case, rows, columns)
        elif name in _READERS:
            for where, cells in rows:
                _READERS[name](case, _Row(cells, columns[0], where))
        else:
            _others(case, name, rows)
    for name in ("BUS", "GENERATOR", "BRANCH"):
        if name not in seen:
            raise CaseError(f"the file stops before its {name.lower()} data")
    if not case.buses:
        raise CaseError("the file has no buses")
    return case


def _columns(section: str, labels: list[_Columns], revision: int) -> list[_Columns]:
    if revision == 33:
        return [_Columns(line.split()) for line in _LAYOUT_33[section]]
    need = _NEEDED[section]
    if len(labels) < len(need):
        raise CaseError(f"this revision {revision} file has no '@!' label line above its {section.lower()} data, so its "
                        "columns can't be told for sure. Save it again from PSS/E, or as revision 33")
    for columns, names in zip(labels, need, strict=False):
        missing = [x for x in names.split() if x not in columns.at]
        if missing:
            raise CaseError(f"the '@!' label line above the {section.lower()} data doesn't name {', '.join(missing)}")
    return labels


def _exists(case: Case, what: str, bus: int, where: int) -> bool:
    if bus in case.buses:
        return True
    case.bad_references.append((what, bus, where))
    return False


def _bus(case: Case, row: _Row) -> None:
    number = row.whole("I")
    if number in case.buses:
        raise CaseError(f"line {row.where}: bus {number} is in the file twice")
    case.buses[number] = Bus(number, row.text("NAME"), row.number("BASKV"), row.whole("IDE"), row.number("VM"),
                             row.number("VA"), row.where, row.whole("AREA"))


def _load(case: Case, row: _Row) -> None:
    bus, ident = row.whole("I"), row.text("ID")
    # A constant admittance load draws reactive power when YQ is negative.
    case.loads.append(Load(bus, ident, row.number("STAT") > 0, row.number("PL"), row.number("QL"),
                           complex(row.number("IP"), row.number("IQ")), complex(row.number("YP"), -row.number("YQ")),
                           row.where))
    _exists(case, f"load {bus} '{ident}'", bus, row.where)


def _fixed_shunt(case: Case, row: _Row) -> None:
    bus = row.whole("I")
    if row.number("STAT") > 0:
        case.shunts.append((bus, complex(row.number("GL"), row.number("BL"))))
    _exists(case, f"fixed shunt {bus} '{row.text('ID')}'", bus, row.where)


def _generator(case: Case, row: _Row) -> None:
    bus, ident = row.whole("I"), row.text("ID")
    controls, mode = abs(row.whole("IREG")) or bus, row.whole("WMOD")
    what = f"generator {bus} '{ident}'"
    case.generators.append(Generator(
        bus, ident, row.number("STAT") > 0, row.number("PG"), row.number("QG"), row.number("PT"), row.number("PB"),
        row.number("QT"), row.number("QB"), row.number("VS"), controls, row.number("MBASE") or case.base_mva,
        holds_voltage=mode not in (2, 3),  # 2 and 3 hold a power factor
        wind=mode != 0, synchronous=mode == 0, r_source=row.number("ZR"), x_source=row.number("ZX"), where=row.where))
    if _exists(case, what, bus, row.where):
        _exists(case, f"{what}, the bus it controls", controls, row.where)


def _branch(case: Case, row: _Row) -> None:
    # Older files mark the metered end with a minus sign on J.
    ends = (row.whole("I"), abs(row.whole("J")))
    branch = Branch(
        ends, row.text("CKT"), row.number("STAT") > 0, False,
        [Winding("", (row.number("RATE1"), row.number("RATE2"), row.number("RATE3")))],
        [Impedance("", row.number("R"), row.number("X"))],
        z=(complex(row.number("R"), row.number("X")),), taps=(1 + 0j, 1 + 0j), b=row.number("B"),
        shunts=(complex(row.number("GI"), row.number("BI")), complex(row.number("GJ"), row.number("BJ"))), where=row.where)
    case.branches.append(branch)
    for end in ends:
        _exists(case, branch.name, end, row.where)


def _transformers(case: Case, rows: list[tuple[int, list[str]]], columns: list[_Columns]) -> None:
    n = 0
    while n < len(rows):
        where, cells = rows[n]
        head = _Row(cells, columns[0], where)
        count = 3 if head.whole("K") else 2
        if n + count + 2 > len(rows):
            raise CaseError(f"line {where}: this transformer needs {count + 2} lines, and the section ends first")
        middle = _Row(rows[n + 1][1], columns[1], rows[n + 1][0])
        sides = [_Row(rows[n + 2 + k][1], columns[2 + k], rows[n + 2 + k][0]) for k in range(count)]
        case.branches.append(_transformer(case, head, middle, sides))
        n += count + 2


def _transformer(case: Case, head: _Row, middle: _Row, sides: list[_Row]) -> Branch:
    count = len(sides)
    buses = tuple(abs(head.whole(name)) for name in ("I", "J", "K")[:count])
    where, status = head.where, head.whole("STAT")
    branch = Branch(buses, head.text("CKT"), status > 0, True, [], [], where=where)
    good = all([_exists(case, branch.name, bus, where) for bus in buses])
    kv = [case.buses[bus].kv if bus in case.buses else 0.0 for bus in buses]
    cw, cz = head.whole("CW"), head.whole("CZ")

    taps, units = [], []
    for k, side in enumerate(sides):
        nominal = side.number(f"NOMV{k + 1}") or kv[k]
        # What one unit of WINDV is, in per unit of the bus voltage.
        unit = 1.0 if cw == 1 or not kv[k] else (1.0 if cw == 2 else nominal) / kv[k]
        units.append(unit)
        turns = side.number(f"WINDV{k + 1}") * unit
        angle = 0.0 if k and count == 2 else side.number(f"ANG{k + 1}")
        taps.append(cmath.rect(turns or 1.0, math.radians(angle)))
        rates = tuple(side.number(f"RATE{k + 1}-{r}") for r in (1, 2, 3))
        if k == 0 or count == 3:
            branch.windings.append(Winding(f"winding {k + 1}" if count == 3 else "", rates))  # type: ignore[arg-type]
            _tap_control(case, branch, side, k + 1, unit, where)
    branch.taps = tuple(taps)

    on_base = []
    for first, pair in enumerate(("1-2", "2-3", "3-1")[: 3 if count == 3 else 1]):
        r, x, mva = middle.number(f"R{pair}"), middle.number(f"X{pair}"), middle.number(f"SBASE{pair}") or case.base_mva
        if cz == 3:  # load loss in watts, and the size of Z on the winding base
            r = 1e-6 * r / mva
            x = math.sqrt(max(x * x - r * r, 0.0))
        branch.impedances.append(Impedance(f"windings {pair}" if count == 3 else "", r, x))
        scale = 1.0
        if cz in (2, 3):
            nominal = sides[first].number(f"NOMV{first + 1}") or kv[first]
            scale = case.base_mva / mva * ((nominal / kv[first]) ** 2 if kv[first] else 1.0)
        on_base.append(complex(r, x) * scale)
    if count == 3:
        a, b, c = on_base
        branch.z = ((a + c - b) / 2, (a + b - c) / 2, (b + c - a) / 2)
        branch.winding_on = (status in (1, 2, 3), status in (1, 3, 4), status in (1, 2, 4))
    else:
        branch.z = (on_base[0],)

    if good:
        g, b_mag = head.number("MAG1"), head.number("MAG2")
        if head.whole("CM") == 2:  # no-load loss in watts, exciting current in per unit
            mva = middle.number("SBASE1-2") or case.base_mva
            nominal = sides[0].number("NOMV1") or kv[0]
            loss = g * 1e-6 / case.base_mva
            size = b_mag * mva / case.base_mva
            back = (kv[0] / nominal) ** 2 if nominal else 1.0
            g, b_mag = loss * back, -math.sqrt(max(size * size - loss * loss, 0.0)) * back
        branch.shunts = (complex(g, b_mag), *([0j] * (count - 1)))
    return branch


def _tap_control(case: Case, branch: Branch, side: _Row, n: int, unit: float, where: int) -> None:
    bus = abs(side.whole(f"CONT{n}"))
    if side.whole(f"COD{n}") != 1 or not bus:
        return
    if not _exists(case, f"{branch.name}, the bus it controls", bus, where):
        return
    steps = side.whole(f"NTP{n}") - 1
    step = abs(side.number(f"RMA{n}") - side.number(f"RMI{n}")) * unit / steps if steps > 0 else 0.0
    branch.controls.append(Control(bus, side.number(f"VMA{n}"), side.number(f"VMI{n}"), step or None))


def _area(case: Case, row: _Row) -> None:
    assert case.areas is not None
    case.areas.append(Area(row.whole("I"), row.text("ARNAME"), row.number("PDES"), row.where))


def _switched_shunt(case: Case, row: _Row) -> None:
    bus, mode = row.whole("I"), row.whole("MODSW")
    controls = abs(row.whole("SWREG")) or bus
    ident = row.text("ID")
    case.switched_shunts.append(SwitchedShunt(bus, ident, row.number("STAT") > 0, row.number("BINIT"), controls,
                                              mode in (1, 2), row.number("VSWHI"), row.number("VSWLO"), row.where))
    if _exists(case, f"switched shunt {bus} '{ident}'", bus, row.where):
        _exists(case, f"switched shunt {bus} '{ident}', the bus it controls", controls, row.where)


def _switch(case: Case, row: _Row) -> None:
    ends = (row.whole("I"), abs(row.whole("J")))
    good = all([_exists(case, f"switch {ends[0]}-{ends[1]} '{row.text('CKT')}'", bus, row.where) for bus in ends])
    if good and row.number("STAT") > 0:
        case.joined.append(ends)


def _others(case: Case, name: str, rows: list[tuple[int, list[str]]]) -> None:
    """Equipment whose flows aren't worked out: only note the buses it sits on."""

    def note(cells: list[str], *columns: int) -> None:
        for n in columns:
            try:
                bus = abs(int(float(cells[n])))
            except (IndexError, ValueError, OverflowError):
                continue
            if bus in case.buses:
                case.unmodelled.add(bus)

    if name in ("TWO-TERMINAL DC", "VSC DC LINE"):
        for n, (_, cells) in enumerate(rows):
            if n % 3:
                note(cells, 0)
    elif name == "FACTS DEVICE":
        for _, cells in rows:
            note(cells, 1, 2)
    elif name == "INDUCTION MACHINE":
        for _, cells in rows:
            note(cells, 0)
    elif name == "MULTI-TERMINAL DC":
        n = 0
        while n < len(rows):
            try:
                converters, dc_buses, dc_links = (abs(int(float(x))) for x in rows[n][1][1:4])
            except (ValueError, OverflowError):
                return
            for _, cells in rows[n + 1 : n + 1 + converters]:
                note(cells, 0)
            n += 1 + converters + dc_buses + dc_links
    elif name == "GNE":
        for _, cells in rows:
            note(cells, *range(3, len(cells)))


_READERS = {"BUS": _bus, "LOAD": _load, "FIXED SHUNT": _fixed_shunt, "GENERATOR": _generator, "BRANCH": _branch,
            "AREA": _area, "SWITCHED SHUNT": _switched_shunt, "SYSTEM SWITCHING DEVICE": _switch}
