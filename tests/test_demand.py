"""A model's total load against a file of recorded demand."""

import json

import pytest

from casequal import demand, matpower, psse
from casequal.cli import main
from casequal.model import CaseError
from grid import Grid

TOTAL = sum(x["PL"] for x in Grid().loads)


@pytest.fixture
def record(tmp_path):
    def write(text, name="record.csv"):
        path = tmp_path / name
        path.write_text(text, encoding="utf-8")
        return path
    return write


def values(*numbers, title="Demand (MW)"):
    return "\n".join([f"Hour,{title}", *(f"{k},{x}" for k, x in enumerate(numbers))])


@pytest.mark.parametrize("form", ["raw", "m"])
def test_the_total_against_the_range(form, record):
    case = psse.read(Grid().raw(), "x.raw") if form == "raw" else matpower.read(Grid().matpower(), "x.m")
    inside = demand.compare(case, demand.read(record(values(TOTAL * 0.5, TOTAL * 0.9, TOTAL * 1.5, TOTAL * 0.7))))
    assert inside.load == pytest.approx(TOTAL) and not inside.outside and inside.below == 0.75
    high = demand.compare(case, demand.read(record(values(TOTAL / 4, TOTAL / 2))))
    assert high.outside and "2 times the highest value" in demand.as_text(high)
    low = demand.compare(case, demand.read(record(values(TOTAL * 2, TOTAL * 4))))
    assert low.outside and "50% of the lowest value" in demand.as_text(low)


def test_only_some_areas(record):
    g = Grid()
    g.bus(4)["AREA"] = 7
    case = psse.read(g.raw(), "x.raw")
    kept = demand.read(record(values(1, 2)))
    assert demand.compare(case, kept, [7]).load == pytest.approx(g.loads[2]["PL"])
    assert demand.compare(case, kept, [7, 1, 7]).load == pytest.approx(TOTAL)
    assert "    7" in demand.as_text(demand.compare(case, kept))
    with pytest.raises(CaseError, match="no load in the model is in area 3"):
        demand.compare(case, kept, [3])


def test_loads_that_are_off_are_left_out(record):
    g = Grid()
    g.loads[0]["STAT"] = 0
    case = psse.read(g.raw(), "x.raw")
    assert demand.compare(case, demand.read(record(values(1)))).load == pytest.approx(TOTAL - g.loads[0]["PL"])


# The columns of the six-month files that the US Energy Information Administration gives out, with made-up numbers.
EIA = '''"Balancing Authority","Data Date","Hour Number","Demand Forecast (MW)","Demand (MW)","Demand (MW) (Adjusted)","Region"
"AAA","01/01/2024","1","1,000","1,234","1,234","CAL"
"AAA","01/01/2024","2","1,000","","1,240","CAL"
"BBB","01/01/2024","1","50","60","60","TEX"
'''


def test_a_file_with_many_places(record):
    path = record(EIA)
    with pytest.raises(CaseError, match=r"--column.*Demand \(MW\) \(Adjusted\)"):
        demand.read(path)
    with pytest.raises(CaseError, match="different values under 'Balancing Authority'"):
        demand.read(path, ["Demand (MW)"])
    one = demand.read(path, ["demand (mw)"], [("Balancing Authority", "aaa")])
    assert (one.values, one.missing) == ([1234.0], 1)
    with pytest.raises(CaseError, match="no row"):
        demand.read(path, ["Demand (MW)"], [("Balancing Authority", "CCC")])


def test_columns_added_together_and_other_separators(record):
    path = record("Hour;Homes;Industry\n1;10;5\n2;20;n/e\n\n3;30.5;5\n")
    got = demand.read(path, ["Homes", "Industry"])
    assert (got.values, got.missing, got.columns) == ([15.0, 35.5], 1, ["Homes", "Industry"])


@pytest.mark.parametrize(("row", "columns", "message"), [
    ("1,1,200", [], "more values"), ("1,1e999", [], "finite"),
    ("1,20", ["load", "Load"], "more than once"),
])
def test_demand_does_not_use_an_ambiguous_or_overflowing_total(record, row, columns, message):
    with pytest.raises(CaseError, match=message):
        demand.read(record("Hour,Load\n" + row), columns)


@pytest.mark.parametrize(("text", "says"), [
    ("", "names of the columns"), ("1,2\n3,4", "names of the columns"), ("Hour,Load\n1,abc", "line 2: 'abc'"),
    ("Hour;Load\n1;12,5", "'12,5' can't be read"), ("Hour,Load\n1,", "no row"), ("Hour,Wind\n1,2", "--column"), ("Load,Load\n1,2", "--column")])
def test_files_it_refuses(text, says, record):
    with pytest.raises(CaseError, match=says):
        demand.read(record(text))


def test_a_wild_value_is_pointed_out(record):
    case = psse.read(Grid().raw(), "x.raw")
    usual = [TOTAL * (1 + k / 1000) for k in range(300)]
    assert demand.compare(case, demand.read(record(values(*usual)))).notes == []
    notes = demand.compare(case, demand.read(record(values(*usual, TOTAL * 50, 0)))).notes
    assert len(notes) == 2 and "far above the rest" in notes[0] and "far below the rest" in notes[1]


def test_command_line(tmp_path, record, capsys):
    model = tmp_path / "g.raw"
    model.write_text(Grid().raw())
    good, bad = record(values(TOTAL * 0.9, TOTAL * 1.1), "good.csv"), record(values(1, 2), "bad.csv")
    assert main(["demand", str(model), str(good)]) == 0
    assert "inside the range" in capsys.readouterr().out
    assert main(["demand", str(model), str(bad), "--report", "json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["outside"] and data["load_mw"] == pytest.approx(TOTAL)
    for wrong, names in (([str(model), str(tmp_path / "no.csv")], "no.csv"), ([str(tmp_path / "no.raw"), str(good)], "no.raw"),
                         ([str(model), str(good), "--rows", "Hour"], "COLUMN=VALUE"), ([str(model), str(good), "--column", "x"], "good.csv"),
                         ([str(model), str(good), "--area", "9"], "g.raw")):
        assert main(["demand", *wrong]) == 2
        assert names in capsys.readouterr().err
