"""A small made-up grid that passes every check, written out in each file format.

Tests change one thing in it and look at what is found. The flows are worked out
here with separate, plain formulas, so the tests don't rest on the package's own.
A few values have many decimals, so that rounding can't explain a mistake.
"""

import cmath
import itertools
import math

BASE = 100.0
BUS = "I NAME BASKV IDE AREA ZONE OWNER VM VA NVHI NVLO EVHI EVLO".split()
LOAD = "I ID STAT AREA ZONE PL QL IP IQ YP YQ OWNER SCALE INTRPT".split()
FIXED = "I ID STAT GL BL".split()
OWN = "O1 F1 O2 F2 O3 F3 O4 F4".split()
GEN = [*"I ID PG QG QT QB VS IREG MBASE ZR ZX RT XT GTAP STAT RMPCT PT PB".split(), *OWN, "WMOD", "WPF"]
LINE = [*"I J CKT R X B RATE1 RATE2 RATE3 GI BI GJ BJ STAT MET LEN".split(), *OWN]
T1 = [*"I J K CKT CW CZ CM MAG1 MAG2 NMETR NAME STAT".split(), *OWN, "VECGRP"]
T2 = "R1-2 X1-2 SBASE1-2 R2-3 X2-3 SBASE2-3 R3-1 X3-1 SBASE3-1 VMSTAR ANSTAR".split()
AREA = "I ISW PDES PTOL ARNAME".split()
SHUNT = "I MODSW ADJM STAT VSWHI VSWLO SWREG RMPCT RMIDNT BINIT".split()


def winding(n):
    names = "WINDV NOMV ANG RATE-1 RATE-2 RATE-3 COD CONT RMA RMI VMA VMI NTP TAB CR CX CNXA".split()
    return [x.replace("RATE-", f"RATE{n}-") if x.startswith("RATE") else f"{x}{n}" for x in names]


class Grid:
    def __init__(self):
        def bus(i, name, kv, kind, vm, va):
            return {"I": i, "NAME": name, "BASKV": kv, "IDE": kind, "AREA": 1, "ZONE": 1, "OWNER": 1, "VM": vm, "VA": va}

        def transformer(i, j, ckt):
            return {"I": i, "J": j, "K": 0, "CKT": ckt, "CW": 1, "CZ": 1, "CM": 1, "MAG1": 0, "MAG2": 0, "NMETR": 2, "NAME": "",
                    "STAT": 1, "R1-2": 0.004, "X1-2": 0.1001234567891, "SBASE1-2": 100, "WINDV1": 1, "NOMV1": 0, "ANG1": 0, "RATE1-1": 150,
                    "RATE1-2": 170, "RATE1-3": 180, "COD1": 0, "CONT1": 0, "RMA1": 1.1, "RMI1": 0.9, "VMA1": 1.1, "VMI1": 0.9,
                    "NTP1": 33, "WINDV2": 1, "NOMV2": 0}

        def gen(i, p_max):
            return {"I": i, "ID": "1", "QT": 60, "QB": -40, "VS": 1.02, "IREG": 0, "MBASE": 120, "ZR": 0.0, "ZX": 0.2,
                    "STAT": 1, "PT": p_max, "PB": 20, "WMOD": 0}

        self.buses = [bus(1, "GEN ONE", 20, 3, 1.02, 9.0123456789123), bus(2, "NORTH, HIGH", 230, 1, 1.0051234567891, 4), bus(3, "SOUTH HIGH", 230, 1, 1.0, 2),
                      bus(4, "TOWN / LOW", 69, 1, 0.99, -1), bus(5, "GEN FIVE", 20, 2, 1.02, 6)]
        self.loads = [{"I": n, "ID": "1", "STAT": 1} for n in (2, 3, 4)]
        self.fixed = [{"I": 4, "ID": "1", "STAT": 1, "GL": 0.5, "BL": 10}]
        self.gens = [gen(1, 110), gen(5, 100)]
        self.lines = [{"I": 2, "J": 3, "CKT": "1", "R": 0.005, "X": 0.0501234567891, "B": 0.1, "RATE1": 200, "RATE2": 220, "RATE3": 240, "STAT": 1}]
        self.transformers = [transformer(1, 2, "1"), transformer(5, 3, "1"), transformer(3, 4, "1"), transformer(3, 4, "2")]
        self.areas = [{"I": 1, "ISW": 1, "PDES": 0, "PTOL": 5, "ARNAME": "ONE"}]
        self.shunts = [{"I": 3, "MODSW": 1, "ADJM": 0, "STAT": 1, "VSWHI": 1.03, "VSWLO": 0.98, "SWREG": 0, "RMPCT": 100, "BINIT": 5}]
        self.balance()

    def bus(self, number):
        return next(b for b in self.buses if b["I"] == number)

    def _volts(self, number):
        b = self.bus(number)
        return cmath.rect(b["VM"], math.radians(b["VA"]))

    def balance(self):
        """Sets the output of the generators and the loads so that every bus balances."""
        out = {b["I"]: 0j for b in self.buses}
        for item in (*self.lines, *self.transformers):
            if not item["STAT"]:
                continue
            a, b = self._volts(item["I"]), self._volts(item["J"])
            z = complex(item.get("R", item.get("R1-2")), item.get("X", item.get("X1-2")))
            tap = item.get("WINDV1", 1)
            half = 0.5j * item.get("B", 0)
            out[item["I"]] += a * ((a / tap - b) / z / tap + half * a).conjugate() * BASE
            out[item["J"]] += b * ((b - a / tap) / z + half * b).conjugate() * BASE
        for item in self.fixed:
            out[item["I"]] += complex(item["GL"], -item["BL"]) * self.bus(item["I"])["VM"] ** 2
        for item in self.shunts:
            out[item["I"]] += -1j * item["BINIT"] * self.bus(item["I"])["VM"] ** 2
        for item in self.gens:
            item["PG"], item["QG"] = out[item["I"]].real, out[item["I"]].imag
        for item in self.loads:
            item["PL"], item["QL"] = -out[item["I"]].real, -out[item["I"]].imag
        return self

    def raw(self, revision=33):
        """The file as PSS/E would write it. From revision 34 on, the columns come in another order."""
        labelled = revision > 33
        lines = [f"0, {BASE}, {revision}, 0, 0, 60.0 / made up", "A made-up grid", "for tests"]
        if labelled:
            lines += ["GENERAL, THRSHZ=0.0001", "0 / END OF SYSTEM-WIDE DATA, BEGIN BUS DATA"]

        def section(title, following, rows, layouts):
            """``rows`` holds a list of (layout number, values) for each piece of equipment."""
            if labelled:
                layouts = [[*reversed(names)] for names in layouts]
                lines.extend("@!" + ",".join(f"   {self._title(x)}" for x in names) for names in layouts)
            for item in rows:
                for k in range(4 if len(layouts) > 1 and not item.get("K") else len(layouts)):
                    lines.append(", ".join(self._cell(item.get(name)) for name in layouts[k]))
            lines.append(f"0 / END OF {title} DATA, BEGIN {following} DATA")

        section("BUS", "LOAD", self.buses, [BUS])
        section("LOAD", "FIXED SHUNT", self.loads, [LOAD])
        section("FIXED SHUNT", "GENERATOR", self.fixed, [FIXED])
        section("GENERATOR", "BRANCH", self.gens, [GEN])
        section("BRANCH", "SYSTEM SWITCHING DEVICE" if labelled else "TRANSFORMER", self.lines, [LINE])
        if labelled:
            lines.append("0 / END OF SYSTEM SWITCHING DEVICE DATA, BEGIN TRANSFORMER DATA")
        section("TRANSFORMER", "AREA", self.transformers, [T1, T2, winding(1), winding(2), winding(3)])
        section("AREA", "TWO-TERMINAL DC", self.areas, [AREA])
        between = ["TWO-TERMINAL DC", "VSC DC LINE", "IMPEDANCE CORRECTION", "MULTI-TERMINAL DC", "MULTI-SECTION LINE", "ZONE",
                   "INTER-AREA TRANSFER", "OWNER", "FACTS DEVICE", "SWITCHED SHUNT"]
        for one, two in itertools.pairwise(between):
            lines.append(f"0 / END OF {one} DATA, BEGIN {two} DATA")
        section("SWITCHED SHUNT", "GNE", self.shunts, [SHUNT])
        lines += ["0 / END OF GNE DATA, BEGIN INDUCTION MACHINE DATA", "0 / END OF INDUCTION MACHINE DATA", "Q", ""]
        return "\n".join(lines)

    @staticmethod
    def _title(name):
        return f"'{name}'" if name in ("ID", "NAME") else name

    @staticmethod
    def _cell(value):
        if value is None:
            return ""
        return f"'{value}'" if isinstance(value, str) else repr(value)

    def matpower(self):
        """The same grid for MATPOWER. The switched shunt becomes a fixed one there."""
        text = ["function mpc = small", "%% a made-up grid", "mpc.version = '2';", f"mpc.baseMVA = {BASE};", "mpc.bus = ["]
        for b in self.buses:
            load = next((x for x in self.loads if x["I"] == b["I"] and x["STAT"]), {})
            g = sum(x["GL"] for x in self.fixed if x["I"] == b["I"])
            s = sum(x["BL"] for x in self.fixed if x["I"] == b["I"]) + sum(x["BINIT"] for x in self.shunts if x["I"] == b["I"])
            text.append("\t".join(map(repr, [b["I"], b["IDE"], load.get("PL", 0), load.get("QL", 0), g, s, b["AREA"], b["VM"], b["VA"],
                                             b["BASKV"], 1, 1.1, 0.9])) + ";")
        text += ["];", "mpc.gen = ["]
        text += ["\t".join(map(repr, [g[x] for x in "I PG QG QT QB VS MBASE STAT PT PB".split()])) + ";" for g in self.gens]
        text += ["];", "mpc.branch = [  % from, to, r, x, b"]
        text += ["\t".join(map(repr, [x["I"], x["J"], x["R"], x["X"], x["B"], x["RATE1"], x["RATE2"], x["RATE3"], 0, 0, x["STAT"]])) + ";"
                 for x in self.lines]
        text += ["\t".join(map(repr, [x["I"], x["J"], x["R1-2"], x["X1-2"], 0, x["RATE1-1"], x["RATE1-2"], x["RATE1-3"], x["WINDV1"],
                                      x["ANG1"], x["STAT"]])) + ";" for x in self.transformers]
        names = "\n".join(f"\t'{b['NAME']}';" for b in self.buses)
        return "\n".join([*text, "];", "mpc.bus_name = {", names, "};", ""])
