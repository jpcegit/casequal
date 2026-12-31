"""Reading the two formats, and the arithmetic on transformers."""

import cmath
import math

import pytest
from hypothesis import given
from hypothesis import strategies as st

from casequal import matpower, psse
from casequal.checks import check
from casequal.model import CaseError
from casequal.network import branch_flow, solve_state
from grid import Grid

PLAIN = Grid()


def flows(case):
    state = solve_state(case)
    return {(b.name, end): flow.power for n, b in enumerate(case.branches) for end, flow in enumerate(state.flows[n])}


def test_the_three_files_hold_the_same_grid():
    one, two, three = (psse.read(PLAIN.raw(33), "a"), psse.read(PLAIN.raw(35), "a"), matpower.read(PLAIN.matpower(), "a"))
    assert flows(one) == pytest.approx(flows(two)) and flows(one) == pytest.approx(flows(three))
    assert [b.name for b in one.buses.values()] == [b["NAME"] for b in PLAIN.buses] == [b.name for b in two.buses.values()]
    assert one.format.endswith("33") and two.format.endswith("35")


def test_line_numbers_point_at_the_equipment():
    text = PLAIN.raw(33)
    case = psse.read(text, "a")
    lines = text.splitlines()
    assert lines[case.buses[4].where - 1].startswith("4, 'TOWN / LOW'")
    assert lines[case.branches[2].where - 1].startswith("5, 3, 0, '1'")
    text = PLAIN.matpower()
    assert text.splitlines()[matpower.read(text, "a").branches[0].where - 1].startswith("2\t3\t")


@pytest.mark.parametrize("cw", [1, 2, 3])
@pytest.mark.parametrize("cz", [1, 2, 3])
def test_transformer_units(cw, cz):
    """The same transformer, entered in each of the units PSS/E allows."""
    g = Grid()
    g.bus(1)["BASKV"], nominal, mva = 20.0, 21.0, 250.0  # winding 1 is wound for 21 kV on a 20 kV bus
    turns = 1.02
    t = g.transformers[0]
    t["WINDV1"] = turns
    g.balance()
    r, x = t["R1-2"], t["X1-2"]  # per unit on 100 MVA and 20 kV
    back = mva / 100 * (20 / nominal) ** 2
    if cz > 1:
        t.update({"R1-2": r * back, "X1-2": x * back, "SBASE1-2": mva})
    if cz == 3:
        t.update({"R1-2": r * back * mva * 1e6, "X1-2": abs(complex(r, x)) * back})
    if cw == 2:
        t.update({"WINDV1": turns * 20, "WINDV2": 230.0})
    if cw == 3:
        t.update({"WINDV1": turns * 20 / nominal})
    t.update({"CW": cw, "CZ": cz, "NOMV1": nominal, "NOMV2": 230.0})
    assert solve_state(psse.read(g.raw(), "a")).mismatch < 1e-6


def test_no_load_loss_in_watts():
    g = Grid()
    t = g.transformers[0]
    vm = g.bus(1)["VM"]
    t.update({"MAG1": 0.003, "MAG2": -0.004})
    g.gens[0]["PG"] += 0.3 * vm**2
    g.gens[0]["QG"] += 0.4 * vm**2
    assert solve_state(psse.read(g.raw(), "a")).mismatch < 1e-6
    t.update({"CM": 2, "MAG1": 0.3e6, "MAG2": 0.5 / 200, "SBASE1-2": 200, "NOMV1": 20.0})
    assert solve_state(psse.read(g.raw(), "a")).mismatch < 1e-6


angles = st.floats(-20, 20)
volts = st.floats(0.9, 1.1)
ohms = st.floats(0.02, 0.3)


@given(st.tuples(volts, volts, volts), st.tuples(angles, angles, angles), st.tuples(ohms, ohms, ohms), st.floats(0.9, 1.1))
def test_three_windings_equal_a_star_of_three_branches(vm, va, x, turns):
    """The middle point is solved here by plain nodal algebra on the entered pair impedances."""
    x12, x23, x31 = x[0] + x[1], x[1] + x[2], x[2] + x[0]
    g = Grid()
    for n, bus in enumerate((1, 2, 4)):
        g.bus(bus).update({"VM": vm[n], "VA": va[n]})
    g.transformers = [{"I": 1, "J": 2, "K": 4, "CKT": "9", "CW": 1, "CZ": 1, "CM": 1, "STAT": 1, "X1-2": x12, "X2-3": x23, "X3-1": x31,
                       "WINDV1": turns, "WINDV2": 1.0, "WINDV3": 1.0}]
    case = psse.read(g.raw(), "a")
    branch = case.branches[-1]
    v = [cmath.rect(m, math.radians(a)) for m, a in zip(vm, va, strict=True)]
    got = branch_flow(branch, v, 100.0)
    inside = [v[0] / turns, v[1], v[2]]
    y = [1 / (1j * k) for k in x]
    middle = sum(a * b for a, b in zip(y, inside, strict=True)) / sum(y)
    want = [100 * i * (a * (i - middle)).conjugate() for a, i in zip(y, inside, strict=True)]
    for a, b in zip(got, want, strict=True):
        assert a.power == pytest.approx(b, abs=1e-6)


def test_three_winding_transformer_checks_name_the_winding():
    g = Grid()
    g.transformers.append({"I": 1, "J": 2, "K": 4, "CKT": "9", "CW": 1, "CZ": 1, "CM": 1, "STAT": 1, "R1-2": 0.1, "X1-2": 0.2,
                           "R2-3": 0.001, "X2-3": 0.2, "R3-1": 0.001, "X3-1": 0.2, "WINDV1": 1, "WINDV2": 1, "WINDV3": 1,
                           "RATE1-1": 10, "RATE1-2": 10, "RATE1-3": 10, "RATE2-1": 10, "RATE2-2": 9, "RATE2-3": 10})
    items = {r.check.id: [f.item for f in r.findings] for r in check(psse.read(g.raw(), "a")).results}
    assert items["low-emergency"] == ["transformer 1-2-4 '9' winding 2"]
    assert items["x-over-r"] == ["transformer 1-2-4 '9' windings 1-2"]


def test_switches_join_two_buses_into_one():
    g = Grid()
    text = g.raw(35).replace("0 / END OF SYSTEM SWITCHING DEVICE", "@!  I, J, CKT, X, RATE1, STAT\n3, 6, '*1', 0.0001, 0, 1\n"
                             "0 / END OF SYSTEM SWITCHING DEVICE")
    g.buses.append({**g.bus(3), "I": 6, "NAME": "SPLIT"})
    g.loads[1]["I"] = 6
    text = g.raw(35).replace("0 / END OF SYSTEM SWITCHING DEVICE", "@!  I, J, CKT, X, RATE1, STAT\n3, 6, '*1', 0.0001, 0, 1\n"
                             "0 / END OF SYSTEM SWITCHING DEVICE")
    assert solve_state(psse.read(text, "a")).solved
    assert not solve_state(psse.read(text.replace("0.0001, 0, 1\n", "0.0001, 0, 0\n"), "a")).solved


def test_buses_with_dc_lines_are_not_judged():
    text = PLAIN.raw().replace("0 / END OF TWO-TERMINAL DC", "'DC 1', 1, 8.2, 100, 400\n1, 2, 15, 5\n4, 2, 15, 5\n0 / END OF TWO-TERMINAL DC")
    case = psse.read(text, "a")
    assert {1, 4} <= case.unmodelled


def test_newer_files_need_their_label_lines():
    text = "\n".join(x for x in PLAIN.raw(35).splitlines() if not x.startswith("@!"))
    with pytest.raises(CaseError, match="label line"):
        psse.read(text, "a")


@pytest.mark.parametrize(("change", "message"), [
    (lambda t: t.replace("mpc.version = '2'", "mpc.version = '1'"), "version 1"),
    (lambda t: t + "mpc.branch(:, 3) = mpc.branch(:, 3) / 100;\n", "changes the tables"),
    (lambda t: t.replace("mpc.gen = [", "mpc.generators = ["), "no mpc.gen"),
    (lambda t: t.replace("];", ""), "never ends"),
    (lambda t: t.replace("\n1\t3\t", "\n1\tthree\t"), "isn't a number"),
    (lambda t: t.replace("\n2\t1\t", "\n1\t1\t"), "twice"),
])
def test_matpower_files_that_are_refused(change, message):
    with pytest.raises(CaseError, match=message):
        matpower.read(change(PLAIN.matpower()), "a")


def test_a_voltage_written_as_a_fraction():
    case = matpower.read(PLAIN.matpower().replace("\t69\t", "\t135/sqrt(3)\t"), "a")
    assert case.buses[4].kv == pytest.approx(135 / 3**0.5)


@given(st.text(max_size=200))
def test_no_text_crashes_the_readers(text):
    for reader, start in ((psse, "0, 100, 33\n\n\n"), (psse, "0, 100, 35\n\n\n"), (matpower, "mpc.bus = [\n")):
        try:
            reader.read(start + text, "a")
        except CaseError:
            pass


@given(st.integers(0, 10_000), st.text(alphabet="0123456789,.-' \n/@!Q;[]", max_size=6), st.sampled_from([33, 35, 2]))
def test_a_damaged_file_is_read_or_refused(at, junk, kind):
    text = PLAIN.matpower() if kind == 2 else PLAIN.raw(kind)
    at %= len(text)
    try:
        case = (matpower if kind == 2 else psse).read(text[:at] + junk + text[at + 3 :], "a")
    except CaseError:
        return
    check(case)


@pytest.mark.parametrize(("ratio", "shift", "kv", "expected"), [
    (0, 0, 230, False), (1, 0, 230, False), (1, 0, 220, True), (0.98, 0, 230, True), (0, 5, 230, True), (0, 0, 220, False)])
def test_which_matpower_branches_are_transformers(ratio, shift, kv, expected):
    g = Grid()
    g.transformers = [{**g.transformers[0], "I": 2, "J": 3, "WINDV1": ratio, "ANG1": shift}]
    g.bus(3)["BASKV"] = kv
    assert matpower.read(g.matpower(), "a").branches[-1].transformer is expected


def test_dc_line_missing_bus_is_a_finding():
    text = PLAIN.matpower() + "mpc.dcline = [2 999 1 0 0 0 0 1 1 0 0 0 0 0 0 0 0];\n"
    case = matpower.read(text, "dc.m")
    out = check(case, {"missing-bus"})
    assert case.unmodelled == {2}
    finding, = out.results[0].findings
    assert "999" in finding.detail and finding.where == len(text.splitlines())


@pytest.mark.parametrize("form", ["m", "raw"])
def test_generator_on_fractional_bus_is_not_silently_moved(form):
    grid = Grid()
    grid.gens[0]["I"] = 1.5
    with pytest.raises(CaseError, match=r"line \d+.*integer"):
        if form == "m":
            matpower.read(grid.matpower(), "a")
        else:
            psse.read(grid.raw(), "a")


@pytest.mark.parametrize("statement", ["mpc.bus = sortrows(mpc.bus);", "mpc.branch = mpc.branch(1:2,:);"])
def test_computed_table_reassignment_is_refused(statement):
    with pytest.raises(CaseError, match="changes the tables"):
        matpower.read(PLAIN.matpower() + statement, "a")


def test_empty_bus_table_is_not_a_valid_grid():
    with pytest.raises(CaseError, match="no buses"):
        matpower.read("mpc.baseMVA = 100;\nmpc.bus = [];\nmpc.branch = [];\nmpc.gen = [];\n", "a")


def test_code_after_a_table_cannot_disappear():
    text = PLAIN.matpower().replace("];", "]; mpc.bus(:, 3) = 0;", 1)
    with pytest.raises(CaseError, match="after the table"):
        matpower.read(text, "a")
