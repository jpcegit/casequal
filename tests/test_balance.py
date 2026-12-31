"""The check that power adds up at each bus."""

import json

import pytest
from test_checks import FORMATS, found, result

from casequal import psse
from casequal.checks import check
from casequal.network import decimals, half_step, solve_state
from casequal.report import as_json, as_text
from grid import Grid


@pytest.mark.parametrize("values", [[], [0], [1.123456789012], [1.2] * 98 + [0.00001] * 2,
                                     [1.2] * 99 + [0.00001], [0.123456789012, -0.004, 0.1, 0.0] * 50])
def test_half_step_matches_sorted_percentile_including_repeated_values(values):
    lengths = sorted(decimals(value) for value in values)
    places = lengths[int(0.98 * len(lengths))] if lengths else 12
    assert half_step(iter(values)) == (0.5 * 10.0**-places if places < 12 else 0.0)


def rounded():
    """The same grid with its voltages written short after the loads were worked out, as many files have them."""
    g = Grid()
    for bus in g.buses:
        bus["VM"], bus["VA"] = round(bus["VM"], 3), round(bus["VA"], 2)
    return g


def balance(grid, form="33"):
    return {f.item: f.detail for f in result(grid, "power-balance", form).findings}


@pytest.mark.parametrize("form", FORMATS)
def test_a_load_that_is_too_high(form):
    g = Grid()
    assert balance(g, form) == {}
    g.loads[2]["PL"] *= 1.1
    said = balance(g, form)
    assert set(said) == {"bus 4"}
    assert "MW more goes out than comes in" in said["bus 4"] and "MVAr" not in said["bus 4"]
    assert "Nothing next to it is off" in said["bus 4"] and "The gap is 9.09% of the load" in said["bus 4"]


@pytest.mark.parametrize("form", FORMATS)
def test_a_wrong_line_is_off_at_both_ends(form):
    g = Grid()
    g.lines[0]["R"] *= 2
    said = balance(g, form)
    assert set(said) == {"bus 2", "bus 3"}
    assert "Bus 3 is off too, so look at line 2-3 '1' between them" in said["bus 2"]


def test_a_wrong_voltage_is_off_all_around():
    g = Grid()
    g.buses += [{**g.bus(4), "I": n, "NAME": f"SPARE {n}"} for n in range(6, 10)]
    g.bus(3)["VA"] += 0.5
    assert "buses next to it are off too" in balance(g)["bus 3"]


def test_reactive_power_is_not_judged_where_a_generator_sets_it():
    g = Grid()
    g.gens[1]["QG"] += 5
    assert balance(g) == {}
    g.gens[1]["PG"] += 5
    assert "5 MW more comes in than goes out." in balance(g)["bus 5"]
    g = Grid()
    g.gens[1].update({"QT": 10, "QB": 10})
    g.gens[1]["QG"] += 5
    assert "5 MVAr more comes in than goes out." in balance(g)["bus 5"]


def test_the_swing_bus_is_not_judged():
    g = Grid()
    g.gens[0]["PG"] += 50
    assert "power-balance" not in found(g)


def test_small_gaps_are_left_alone():
    g = Grid()
    g.loads[2]["PL"] += 0.4
    assert balance(g) == {}
    g.loads[2]["PL"] += 0.2
    assert set(balance(g)) == {"bus 4"}


def test_rounding_in_the_file_is_not_a_mistake():
    g = rounded()
    state = solve_state(psse.read(g.raw(), "x"))
    assert abs(state.leftovers[2]) > 0.3  # it doesn't add up any more, and rounding explains it
    checked = result(g, "power-balance")
    assert checked.findings == []
    assert "can't be told from rounding" in checked.caution


def test_the_warning_shows_even_when_nothing_is_found():
    outcome = check(psse.read(rounded().raw(), "x"), {"power-balance"})
    assert outcome.open == 0
    assert "Take care with power-balance: the numbers in this file are rounded so much" in as_text(outcome)
    assert "rounded" in json.loads(as_json(outcome))["checks"][0]["caution"]
    assert "Take care" not in as_text(check(psse.read(Grid().raw(), "x")))


def test_far_too_much_rounding_means_no_check():
    g = rounded()
    for bus in g.buses:
        bus["VM"], bus["VA"] = round(bus["VM"], 1), round(bus["VA"])
    assert "rounded so much" in result(g, "power-balance").skipped


def test_an_unfinished_power_flow_is_not_a_list_of_mistakes():
    g = Grid()
    for load in g.loads:
        load["PL"] += 20
    g.gens[1]["PG"] += 20
    assert "aren't a finished power flow" in result(g, "power-balance").skipped


@pytest.mark.parametrize("form", FORMATS)
def test_buses_joined_by_a_jumper_are_one_place_and_its_charging_counts(form):
    """The load of bus 4 moves to a new bus 40, joined to it by a branch without impedance."""
    g = Grid()
    g.buses.insert(0, {**g.bus(4), "I": 40, "NAME": "TOWN TWO"})
    g.loads[2]["I"] = 40
    charging = 0.3
    g.loads[2]["QL"] += charging * 100 * g.bus(4)["VM"] ** 2  # what the charging makes has to go somewhere
    g.lines.append({"I": 40, "J": 4, "CKT": "1", "R": 0, "X": 0.0001, "B": charging, "RATE1": 0, "RATE2": 0, "RATE3": 0, "STAT": 1})
    assert balance(g, form) == {}
    g.lines[-1]["B"] = 0
    assert set(balance(g, form)) == {"bus 4"}  # named by the lowest number
