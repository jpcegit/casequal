"""Reads MATPOWER case files (``.m``, version 2).

The file is a program in the MATLAB language. This reads the tables written in
it and never runs it. A file that goes on to change its tables with code is
refused, because the tables alone would then be wrong.
"""

from __future__ import annotations

import cmath
import math
import re

from .model import LARGEST, Branch, Bus, Case, CaseError, Generator, Impedance, Load, Winding

_ASSIGN = re.compile(r"^\s*mpc\.(\w+)\s*=\s*(.*)$")
_CHANGES = re.compile(r"^\s*(?:mpc\.(?:bus|gen|branch|dcline|baseMVA)\s*\([^=]*=(?!=)|mpc\s*=\s*\w)")
_RATIO = re.compile(r"^([-+]?\d+(?:\.\d*)?)/(sqrt\()?(\d+(?:\.\d*)?)(?(2)\))$")
_WIDTHS = {"bus": 13, "gen": 10, "branch": 11, "dcline": 2}
_INTEGERS = {"bus": (0, 1, 6), "gen": (0,), "branch": (0, 1), "dcline": (0, 1)}
_UNLIMITED = {"gen": (3, 4, 8, 9), "branch": (5, 6, 7)}  # columns where Inf is allowed, for no limit
_WIND = {"wind", "wt", "ws", "wind (onshore)", "wind (offshore)"}
_NOT_SYNCHRONOUS = {"wind", "solar", "battery", "ess", "pv", "wt", "ws", "ba", "dc", "dcline", "es", "hvdc"}


def read(text: str, path: str) -> Case:
    tables: dict[str, list[tuple[int, list[str]]]] = {}
    scalars: dict[str, str] = {}
    lines = text.splitlines()
    if not any(re.match(r"^\s*function\b", line) for line in lines) and "mpc." not in text:
        raise CaseError("this doesn't look like a MATPOWER case file: it has no 'mpc.' tables")
    if any(re.match(r"^\s*function\s*\[", line) for line in lines):
        raise CaseError("this is an old version 1 MATPOWER case. Open it in MATPOWER and save it again with savecase")
    i = 0
    while i < len(lines):
        code = _code(lines[i])
        found = _ASSIGN.match(code)
        if _CHANGES.match(code) or (found and found[1] in _WIDTHS and not found[2].startswith("[")):
            raise CaseError(f"line {i + 1} changes the tables with code ({code.strip()[:60]}), and the tables alone "
                            "would be wrong. Load it in MATPOWER, save it with savecase and check that file")
        if not found:
            i += 1
            continue
        name, rest = found.groups()
        opener = rest[:1]
        if opener in ("[", "{"):
            tables[name], i = _table(lines, i, code.index(opener, found.start(2)) + 1, "]" if opener == "[" else "}")
        else:
            scalars[name] = rest.strip().rstrip(";").strip()
            i += 1
    for name in ("bus", "gen", "branch"):
        if name not in tables:
            raise CaseError(f"the file has no mpc.{name} table")
    if "baseMVA" not in scalars:
        raise CaseError("the file doesn't give mpc.baseMVA")
    version = scalars.get("version", "'2'").strip("'\"")
    if version != "2":
        raise CaseError(f"the file says it is MATPOWER case version {version}. Only version 2 is read")
    base = _number(scalars["baseMVA"], 0)
    if not 0 < base < LARGEST:
        raise CaseError("mpc.baseMVA has to be above zero")

    case = Case(path, "MATPOWER case", base, loads_are_per_bus=True)
    names = [row[0] if row else "" for _, row in tables.get("bus_name", [])]
    rows = _numbers(tables["bus"], "bus")
    if not rows:
        raise CaseError("the file has no buses")
    for n, (where, row) in enumerate(rows):
        number = int(row[0])
        if number in case.buses:
            raise CaseError(f"line {where}: bus {number} is in the file twice")
        case.buses[number] = Bus(number, names[n] if len(names) == len(rows) else "", row[9], int(row[1]), row[7], row[8], where,
                                int(row[6]))
        if row[2] or row[3]:
            case.loads.append(Load(number, "", True, row[2], row[3], where=where))
        if row[4] or row[5]:
            case.shunts.append((number, complex(row[4], row[5])))

    gens = _numbers(tables["gen"], "gen")
    fuels = _labels(tables, "genfuel", len(gens))
    kinds = _labels(tables, "gentype", len(gens))
    seen: dict[int, int] = {}
    for n, (where, row) in enumerate(gens):
        number = int(row[0])
        seen[number] = seen.get(number, 0) + 1
        words = {labels[n].lower() for labels in (fuels, kinds) if labels}
        p_max, p_min = row[8], row[9]
        case.generators.append(Generator(
            number, str(seen[number]), row[7] > 0, row[1], row[2], p_max, p_min, row[3], row[4],
            set_point=row[5], controls=number, mva=row[6],
            holds_voltage=p_max > 0 or p_min >= 0,  # a purely negative generator is a load that can be cut
            wind=bool(words & _WIND),
            synchronous=not (words & _NOT_SYNCHRONOUS) if words else None, where=where))
        if number not in case.buses:
            case.bad_references.append((f"generator {number} '{seen[number]}'", number, where))

    pairs: dict[tuple[int, int], int] = {}
    for where, row in _numbers(tables["branch"], "branch"):
        ends = (int(row[0]), int(row[1]))
        pairs[ends] = pairs.get(ends, 0) + 1
        ratio, shift = row[8], row[9]
        tap = cmath.rect(ratio or 1.0, math.radians(shift))
        # Some files give every line a ratio of 1, so between buses of one voltage that alone makes no transformer.
        levels = {case.buses[end].kv for end in ends if end in case.buses}
        branch = Branch(
            ends, str(pairs[ends]), row[10] > 0, shift != 0 or ratio not in (0, 1) or (ratio == 1 and len(levels) > 1),
            [Winding("", (_rating(row[5]), _rating(row[6]), _rating(row[7])))], [Impedance("", row[2], row[3])],
            z=(complex(row[2], row[3]),), taps=(tap, 1 + 0j), b=row[4], where=where)
        case.branches.append(branch)
        for end in ends:
            if end not in case.buses:
                case.bad_references.append((branch.name, end, where))
    for where, row in _numbers(tables.get("dcline", []), "dcline"):
        case.dc_lines += 1
        a, b = int(row[0]), int(row[1])
        for end in (a, b):
            if end in case.buses:
                case.unmodelled.add(end)
            else:
                case.bad_references.append((f"DC line {a}-{b}", end, where))
    return case


def _rating(value: float) -> float:
    return value if abs(value) < LARGEST else 0.0  # no limit is the same as none entered


def _code(line: str) -> str:
    """The line without its comment. A % inside quotes isn't a comment."""
    if "%" not in line:
        return line
    if "'" not in line:
        return line[: line.index("%")]
    quoted = False
    for n, char in enumerate(line):
        if char == "'":
            quoted = not quoted
        elif char == "%" and not quoted:
            return line[:n]
    return line


def _table(lines: list[str], i: int, start: int, closer: str) -> tuple[list[tuple[int, list[str]]], int]:
    """Rows of a bracketed table that opens on line ``i``, and the next line to read."""
    rows: list[tuple[int, list[str]]] = []
    first, code = i, _code(lines[i])[start:]
    row: list[str] = []
    row_at = i + 1
    while True:
        done = False
        if closer == "]":
            end = code.find("]")
            if end >= 0:
                if code[end + 1:].strip(" \t;,"):
                    raise CaseError(f"line {i + 1}: unexpected code after the table. Save the case with savecase")
                code, done = code[:end], True
            joined = "..." in code
            code = code.replace("...", " ")
            parts = code.split(";")
            for n, part in enumerate(parts):
                words = part.replace(",", " ").split()
                if words and not row:
                    row_at = i + 1
                row += words
                if row and (n < len(parts) - 1 or not joined):
                    rows.append((row_at, row))
                    row = []
        else:
            for found in re.finditer(r"'((?:[^']|'')*)'|(\})", code):
                if found.group(2):
                    done = True
                    break
                rows.append((i + 1, [found.group(1).replace("''", "'").strip()]))
        i += 1
        if done:
            return rows, i
        if i >= len(lines):
            raise CaseError(f"the table that starts on line {first + 1} never ends")
        code = _code(lines[i])


def _numbers(rows: list[tuple[int, list[str]]], table: str) -> list[tuple[int, list[float]]]:
    out = []
    need = _WIDTHS.get(table, 0)
    for where, row in rows:
        if len(row) < need:
            raise CaseError(f"line {where}: a row of mpc.{table} has {len(row)} columns, and it needs at least {need}")
        try:
            values = [float(x) for x in row]
        except ValueError:
            values = [_number(x, where) for x in row]
        for n, value in enumerate(values[: need or None]):
            if not abs(value) < LARGEST and not (abs(value) == math.inf and n in _UNLIMITED.get(table, ())):
                raise CaseError(f"line {where}: {row[n]!r} in column {n + 1} of mpc.{table} can't be right")
        for n in _INTEGERS[table]:
            if not values[n].is_integer():
                raise CaseError(f"line {where}: column {n + 1} of mpc.{table} needs an integer, got {row[n]!r}")
        out.append((where, values))
    return out


def _number(text: str, where: int) -> float:
    try:
        return float(text)
    except ValueError:
        pass
    ratio = _RATIO.match(text)  # some cases write a voltage as 135/sqrt(3)
    if ratio:
        top, root, bottom = ratio.groups()
        below = float(bottom)
        if below > 0:
            return float(top) / (math.sqrt(below) if root else below)
    place = f"line {where}: " if where else ""
    raise CaseError(f"{place}{text!r} isn't a number")


def _labels(tables: dict, name: str, count: int) -> list[str]:
    rows = [row[0] for _, row in tables.get(name, [])]
    return rows if len(rows) == count else []
