"""Two versions of one grid, with one thing changed in the newer one."""

import csv
import io
import json

import pytest
from test_checks import FORMATS

from casequal.cli import main
from casequal.compare import as_csv, as_text, compare
from casequal.model import CaseError
from grid import Grid


def versions(change, form="33"):
    old, new = Grid(), Grid()
    change(new)
    return compare(FORMATS[form](old), FORMATS[form](new))


def changes(result):
    return {(c.item, c.value) for g in result.groups for some in g.changes.values() for c in some}


def slips(result):
    return {(c.item, c.value): c.note for c in result.slips}


@pytest.mark.parametrize("form", FORMATS)
def test_the_same_file_twice(form):
    result = versions(lambda g: None, form)
    assert not result.different and "No differences" in as_text(result)


def test_voltages_and_reactive_output_are_left_out():
    def change(g):
        g.bus(3)["VM"] = 0.97
        g.gens[1]["QG"] += 30
    assert not versions(change).different


@pytest.mark.parametrize("form", FORMATS)
@pytest.mark.parametrize(("name", "value", "times", "note"), [
    ("X", "X", 10, "10 times what it was"), ("R", "R", 0.1, "a tenth of what it was"), ("B", "B", 5, ""), ("RATE1", "Rate A", 10, "10 times what it was")])
def test_one_wrong_value_of_a_line(form, name, value, times, note):
    def change(g):
        g.lines[0][name] *= times
    result = versions(change, form)
    assert changes(result) == {("line 2-3 '1'", value)}
    said = slips(result)["line 2-3 '1'", value]
    assert note in said if note else said


@pytest.mark.parametrize("form", FORMATS)
def test_swapped_r_and_x(form):
    def change(g):
        g.lines[0]["R"], g.lines[0]["X"] = g.lines[0]["X"], g.lines[0]["R"]
    assert any("swap" in note or "places" in note for note in slips(versions(change, form)).values())


@pytest.mark.parametrize("form", FORMATS)
def test_a_small_change_is_listed_and_not_called_a_slip(form):
    def change(g):
        g.lines[0]["RATE1"] = 210
    result = versions(change, form)
    assert changes(result) == {("line 2-3 '1'", "Rate A")} and not result.slips


def test_a_whole_line_built_anew_is_not_called_a_slip():
    def change(g):
        for name in ("R", "X", "B"):
            g.lines[0][name] *= 2.7
    result = versions(change)
    assert len(changes(result)) == 3 and not result.slips


def test_what_came_and_went_and_was_switched():
    def change(g):
        g.lines.append({**g.lines[0], "CKT": "2"})
        del g.shunts[0]
        g.transformers[3]["STAT"] = 0
    result = versions(change)
    assert [x.name for g in result.groups for x in g.came] == ["line 2-3 '2'"]
    assert len([x for g in result.groups for x in g.gone]) == 1
    assert [c.item for g in result.groups for c in g.switched] == ["transformer 3-4 '2'"]


def test_a_line_written_the_other_way_round_is_the_same_line():
    def change(g):
        g.lines[0]["I"], g.lines[0]["J"] = 3, 2
    assert not versions(change).different


def test_a_transformer_written_the_other_way_round():
    old, new = Grid(), Grid()
    old.transformers[2]["WINDV1"] = 1.05
    t = new.transformers[2]
    t.update(I=t["J"], J=t["I"], WINDV1=1, WINDV2=1.05)
    pair = [FORMATS["33"](g) for g in (old, new)]
    assert not {c.value for c in compare(*pair).slips}


def test_a_load_ten_times_too_high_when_its_reactive_part_stayed():
    def change(g):
        g.loads[2]["PL"] *= 10
    result = versions(change)
    assert slips(result).keys() == {("load 4 '1'", "MW")}


def test_a_changed_set_point_is_never_called_swapped_digits():
    def change(g):
        g.gens[0]["VS"] = 1.20
        g.gens[1]["VS"] = 1.02
    result = versions(change)
    assert changes(result) and not result.slips


def test_rounding_is_no_change():
    def change(g):
        g.lines[0]["X"] = round(g.lines[0]["X"], 5)
    assert not versions(change).different


def test_files_that_are_not_versions_of_one_model():
    new = Grid()
    for bus in new.buses:
        bus["BASKV"] *= 2
    with pytest.raises(CaseError, match="two versions of one model"):
        compare(FORMATS["33"](Grid()), FORMATS["33"](new))
    with pytest.raises(CaseError, match="two files of one kind"):
        compare(FORMATS["33"](Grid()), FORMATS["m"](Grid()))


def test_command_line(tmp_path, capsys):
    old, new = tmp_path / "old.raw", tmp_path / "new.raw"
    g = Grid()
    old.write_text(g.raw())
    for n in range(2, 10):
        g.lines.append({**g.lines[0], "CKT": str(n)})
    g.lines[0]["X"] *= 10
    new.write_text(g.raw())
    assert main(["compare", str(old), str(old)]) == 0
    capsys.readouterr()
    assert main(["compare", str(old), str(new)]) == 1
    out = capsys.readouterr().out
    assert "Changes that look like a slip: 1" in out and "new: 8" in out and "and 3 more" in out
    assert main(["compare", str(old), str(new), "--all"]) == 1
    assert "more. Add" not in capsys.readouterr().out
    assert main(["compare", str(old), str(new), "--report", "json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["slips"][0]["value"] == "X" and data["slips"][0]["new_line"] == data["slips"][0]["old_line"] > 1
    assert main(["compare", str(old), str(tmp_path / "none.raw")]) == 2
    assert "none.raw" in capsys.readouterr().err
    (tmp_path / "g.m").write_text(Grid().matpower())
    assert main(["compare", str(old), str(tmp_path / "g.m")]) == 2


def test_csv_has_a_row_for_each_change():
    def change(g):
        g.lines[0]["RATE1"] = 2000
        g.transformers[3]["STAT"] = 0
    rows = list(csv.DictReader(io.StringIO(as_csv(versions(change)))))
    assert {(r["what"], r["value"], bool(r["slip"])) for r in rows} == {("changed", "Rate A", True), ("switched", "in service", False)}


@pytest.mark.parametrize(("field", "limit"), [("PT", float("inf")), ("QB", float("-inf"))])
def test_unbounded_limits_in_both_directions(field, limit):
    from casequal.compare import as_json

    grid = Grid()
    finite = FORMATS["m"](grid)
    grid.gens[0][field] = limit
    free = FORMATS["m"](grid)
    assert not compare(free, free).different
    for old, new, key in ((finite, free, "new"), (free, finite, "old")):
        result = compare(old, new)
        assert result.different and not result.slips
        assert "inf" in as_text(result)
        data = json.loads(as_json(result), parse_constant=pytest.fail)
        change, = [item for group in data["groups"] for item in group["changed"]]
        assert change[key] == ("Inf" if limit > 0 else "-Inf")


@pytest.mark.parametrize(("tap", "shift", "field"), [(1.05, 0, "tap ratio"), (1, 8, "phase shift")])
def test_matpower_line_becomes_transformer(tap, shift, field):
    from casequal import matpower

    grid = Grid()
    text = grid.matpower()
    edited = text.replace("\t0\t0\t1;\n", f"\t{tap}\t{shift}\t1;\n", 1)
    one, two = matpower.read(text, "one"), matpower.read(edited, "two")
    for a, b in ((one, two), (two, one)):
        assert {name for _, name in changes(compare(a, b))} == {field}
