"""One mistake at a time in a grid that has none."""

import pytest

from casequal import matpower, psse
from casequal.checks import CHECKS, check
from casequal.model import CaseError
from grid import Grid

FORMATS = {"33": lambda g: psse.read(g.raw(33), "x.raw"), "35": lambda g: psse.read(g.raw(35), "x.raw"),
           "m": lambda g: matpower.read(g.matpower(), "x.m")}


def found(grid, form="33", **options):
    outcome = check(FORMATS[form](grid), **options)
    return {r.check.id: [f.item for f in r.findings] for r in outcome.results if r.findings}


def result(grid, name, form="33"):
    return next(r for r in check(FORMATS[form](grid)).results if r.check.id == name)


@pytest.mark.parametrize("form", FORMATS)
def test_a_good_grid_has_no_findings(form):
    outcome = check(FORMATS[form](Grid()))
    assert outcome.state.solved and outcome.state.share < 1e-9
    assert found(Grid(), form) == {}
    made = {r.check.id for r in outcome.results if not r.skipped}
    never = {"capability-curve", "gas-summer", "gas-winter", "unlike-others"}
    only_raw = {"interchange", "tap-step", "tap-step-severe", "source-r-x", "terminal-voltage"}
    assert made == {c.id for c in CHECKS} - never - (only_raw if form == "m" else set())


def test_nerc_numbers_run_from_1_to_20():
    assert [c.number for c in CHECKS if c.number] == list(range(1, 21))


@pytest.mark.parametrize("form", FORMATS)
def test_output_outside_the_limits(form):
    g = Grid()
    g.gens[0]["PT"] = g.gens[0]["PG"] - 1
    g.gens[1]["PB"] = g.gens[1]["PG"] + 1
    assert found(g, form) == {"pmax": ["generator 1 '1'"], "pmin": ["generator 5 '1'"]}


def test_rounding_is_not_a_finding_and_a_real_excess_is():
    g = Grid()
    g.gens[0]["PT"] = g.gens[0]["PG"] - 0.0004
    assert found(g) == {}
    g.gens[0]["PT"] = g.gens[0]["PG"] - 0.001
    assert "pmax" in found(g)


def test_generators_switched_off_are_left_out():
    g = Grid()
    g.gens.append({**g.gens[0], "ID": "2", "STAT": 0, "PT": 1})
    assert found(g) == {}


def test_planned_exchange_has_to_add_up():
    g = Grid()
    g.areas = [{"I": 1, "PDES": 50.0}, {"I": 2, "PDES": -50.0}]
    assert found(g) == {}
    g.areas[1]["PDES"] = -48.0
    assert found(g) == {"interchange": ["areas"]}
    g.areas = []
    assert "no area data" in result(g, "interchange").skipped


@pytest.mark.parametrize("form", FORMATS)
def test_two_generators_with_different_set_points(form):
    g = Grid()
    g.gens[1]["PG"] /= 2
    g.gens[1]["QG"] /= 2
    g.gens[1]["PB"] = 0
    g.gens.append({**g.gens[1], "ID": "2"})
    assert found(g, form) == {}
    g.gens[2]["VS"] = 1.03
    assert found(g, form) == {"set-points": ["bus 5"]}


def test_set_points_conflict_with_the_band_of_another_device():
    g = Grid()
    g.gens[1]["IREG"] = 3
    g.gens[1]["VS"] = 1.0  # inside the band of the switched shunt at bus 3
    assert found(g) == {}
    g.gens[1]["VS"] = 1.04
    assert found(g) == {"set-points": ["bus 3"]}
    g.shunts[0]["MODSW"] = 0  # locked, so it holds nothing
    assert found(g) == {}


def test_a_generator_on_a_plain_load_bus_holds_nothing():
    g = Grid()
    g.gens.append({**g.gens[1], "ID": "2", "PG": 0.0, "QG": 0.0, "PB": 0, "I": 3, "IREG": 5, "VS": 1.05})
    assert "set-points" not in found(g)


def test_tap_steps_against_the_voltage_band():
    g = Grid()
    t = g.transformers[2]
    t.update({"COD1": 1, "CONT1": 4, "VMA1": 1.01, "VMI1": 1.0})  # 0.01 wide, steps of 0.2/32 = 0.00625: exactly 1.6
    assert found(g) == {}
    t["VMA1"] = 1.009
    assert found(g) == {"tap-step": ["transformer 3-4 '1'"]}
    t["VMA1"] = 1.006
    assert found(g) == {"tap-step": ["transformer 3-4 '1'"], "tap-step-severe": ["transformer 3-4 '1'"]}
    t["COD1"] = -1  # control switched off
    assert found(g) == {}


@pytest.mark.parametrize("form", FORMATS)
def test_ratings(form):
    g = Grid()
    g.lines[0]["RATE2"] = 190
    g.transformers[0]["RATE1-2"] = 460
    g.transformers[1]["RATE1-3"] = 160
    items = found(g, form)
    assert items["low-emergency"] == ["line 2-3 '1'"]
    assert items["high-emergency"] == ["transformer 1-2 '1'"]
    assert [x.split("'")[0] for x in items["rate-c"]] == ["transformer 1-2 ", "transformer 5-3 "]
    assert len(items) == 3


def test_missing_ratings_are_counted_and_not_judged():
    g = Grid()
    g.lines[0]["RATE1"] = 0
    r = result(g, "low-emergency")
    assert r.total == 4 and not r.findings and r.notes == ["1 have no Rate A (0 in the file), and those aren't judged."]


@pytest.mark.parametrize("form", FORMATS)
def test_overloads(form):
    g = Grid()
    flow = 53.6  # roughly what each of the two carries
    g.transformers[2].update({"RATE1-1": flow, "RATE1-2": 100})
    g.transformers[3].update({"RATE1-1": flow / 1.15, "RATE1-2": 100})
    items = found(g, form)
    assert set(items) == {"overload", "overload-severe"}
    assert items["overload-severe"] == ["transformer 3-4 '2'"]


def test_flow_checks_need_a_finished_power_flow():
    g = Grid()
    g.bus(4)["VA"] = -20
    outcome = check(psse.read(g.raw(), "x.raw"))
    assert not outcome.state.solved
    skipped = {r.check.id for r in outcome.results if "finished power flow" in r.skipped}
    assert skipped == {"overload", "overload-severe", "reactive-at-limit", "circulating", "terminal-voltage"}


@pytest.mark.parametrize("form", FORMATS)
def test_reactive_power_at_its_limit(form):
    g = Grid()
    g.gens[0]["QT"] = g.gens[0]["QG"]
    g.gens[1]["QB"] = g.gens[1]["QG"]
    assert found(g, form) == {"reactive-at-limit": ["generator 1 '1'", "generator 5 '1'"]}
    g.gens[0]["QB"] = g.gens[0]["QT"]  # a fixed output isn't a limit reached
    assert found(g, form) == {"reactive-at-limit": ["generator 5 '1'"]}
    g.gens[1]["MBASE"] = 10
    assert found(g, form) == {}


def test_wind_is_left_out_of_reactive_limits():
    g = Grid()
    g.gens[0].update({"QT": g.gens[0]["QG"], "WMOD": 1})
    assert found(g) == {}


@pytest.mark.parametrize("form", FORMATS)
def test_reactive_limits_that_are_too_wide(form):
    g = Grid()
    g.gens[0]["QT"] = 82.5  # 110 MW and 82.5 MVAr is exactly 0.80
    g.gens[1]["QB"] = -61.9  # 100 MW and -61.97 is 0.85
    assert found(g, form) == {}
    g.gens[0]["QT"] = 83
    g.gens[1]["QB"] = -63
    assert found(g, form) == {"reactive-limit-pf": ["generator 1 '1'", "generator 5 '1'"]}


@pytest.mark.parametrize("form", FORMATS)
def test_transformers_working_against_each_other(form):
    g = Grid()
    g.transformers[2]["WINDV1"] = 1.2
    g.transformers[2]["RATE1-1"] = g.transformers[3]["RATE1-1"] = 0
    for t in g.transformers[2:]:
        t["R1-2"] = 0.018  # still inside the X/R range
    g.bus(4)["VA"] = 1.9
    g.balance()
    assert found(g, form).get("circulating") == ["transformers 3-4 '1' and '2'"]


@pytest.mark.parametrize("form", FORMATS)
def test_load_with_a_poor_power_factor(form):
    g = Grid()
    g.loads[1].update({"PL": 10.0, "QL": 18.0})
    assert found(g, form)["load-pf"] == ["load 3 '1'" if form != "m" else "load 3"]
    g.loads[1].update({"PL": 1.0, "QL": 1.7})  # under 2 MVA
    assert "load-pf" not in found(g, form)
    g.loads[1].update({"PL": 10.0, "QL": -18.0})
    assert "load-pf" not in found(g, form)


def test_source_impedance():
    g = Grid()
    g.gens[0].update({"ZR": 0.2, "ZX": 0.2})
    g.gens[1].update({"ZR": 0.0, "ZX": 0.0})
    r = result(g, "source-r-x")
    assert [f.item for f in r.findings] == ["generator 1 '1'"] and r.total == 1 and "1 have no source impedance" in r.notes[0]
    g.gens[0].update({"ZR": 9999.0, "ZX": 9999.0})
    assert not result(g, "source-r-x").findings


def test_terminal_voltage_of_a_generator_that_holds_another_bus():
    g = Grid()
    g.bus(5)["VM"] = 1.06
    g.gens[1]["QT"] = 70
    g.balance()
    assert found(g) == {}
    g.gens[1].update({"IREG": 3, "VS": 1.0})
    assert found(g) == {"terminal-voltage": ["generator 5 '1'"]}
    g.gens[1]["WMOD"] = 1  # not a synchronous machine
    assert found(g) == {}


@pytest.mark.parametrize("form", FORMATS)
def test_x_over_r(form):
    g = Grid()
    g.lines[0]["R"] = 0.0005  # exactly 100
    g.transformers[0]["R1-2"] = 0.021
    g.transformers[1]["R1-2"] = 0.0  # not entered
    g.balance()
    assert found(g, form) == {"x-over-r": ["line 2-3 '1'", "transformer 1-2 '1'"]}


def test_x_over_r_leaves_out_jumpers():
    g = Grid()
    g.lines.append({"I": 2, "J": 3, "CKT": "2", "R": 0.0000001, "X": 0.0001, "STAT": 0})
    assert found(g, include_off=True) == {}


@pytest.mark.parametrize("form", FORMATS)
def test_limits_the_wrong_way_round(form):
    g = Grid()
    g.gens[0].update({"QT": -40, "QB": 60})
    assert "limits-swapped" in found(g, form)


@pytest.mark.parametrize("form", FORMATS)
def test_line_between_two_voltage_levels(form):
    g = Grid()
    g.bus(3)["BASKV"] = 220
    assert found(g, form) == {"voltage-levels": ["line 2-3 '1'"]}


def test_equipment_on_a_bus_that_is_not_there():
    g = Grid()
    g.loads.append({"I": 77, "ID": "1", "STAT": 1, "PL": 5.0, "QL": 1.0})
    g.gens[1]["IREG"] = 88
    items = found(g)["missing-bus"]
    assert items == ["load 77 '1'", "generator 5 '1', the bus it controls"]


def test_out_of_service_equipment_only_on_request():
    g = Grid()
    g.lines.append({**g.lines[0], "CKT": "2", "STAT": 0, "RATE2": 10})
    assert found(g) == {}
    assert found(g, include_off=True) == {"low-emergency": ["line 2-3 '2'"]}


def test_accepted_findings_stay_listed():
    g = Grid()
    g.lines[0]["RATE2"] = 190
    outcome = check(psse.read(g.raw(), "x"), accepted={("low-emergency", "line 2-3 '1'"): "cable, checked with the owner"})
    assert outcome.open == 0 and outcome.accepted == 1


def test_only_some_checks():
    outcome = check(psse.read(Grid().raw(), "x"), only={"pmax", "rate-c"})
    assert [r.check.id for r in outcome.results] == ["pmax", "rate-c"]


@pytest.mark.parametrize("text", ["", "hello", "0, 100, 32\na\nb\n", "0, 100, 33\na\nb\n0\n"])
def test_files_that_are_refused(text):
    with pytest.raises(CaseError):
        psse.read(text, "x")
