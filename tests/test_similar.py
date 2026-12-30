"""The list of lines that few others are like."""

import json

import pytest

from casequal import matpower
from casequal.checks import check
from casequal.cli import main
from casequal.report import as_text
from grid import Grid


def many(count=30, **change):
    """Lines of one kind and many lengths, with the first one changed."""
    g = Grid()
    base = g.lines[0]
    g.lines = [{**base, "CKT": str(n), "R": 0.004123 * k, "X": 0.0301234 * k * (1 + 0.004 * n), "B": 0.0612345 * k}
               for n in range(count) for k in [0.2 + 0.13 * n]]
    for name, times in change.items():
        g.lines[5][name] *= times
    return g


def outcome(grid):
    return check(matpower.read(grid.matpower(), "x.m"), {"unlike-others"})


def test_lines_of_one_kind_are_alike_at_any_length():
    result = outcome(many()).results[0]
    assert (result.total, result.findings) == (30, [])


@pytest.mark.parametrize("name", ["R", "X", "B"])
@pytest.mark.parametrize("times", [10, 0.1])
def test_one_wrong_value_stands_out_and_the_likely_fix_is_named(name, times):
    found, = outcome(many(**{name: times})).results[0].findings
    assert found.item.startswith("line 2-3")
    assert (f"{name} 10 times as high" if times < 1 else f"a tenth of its {name}") in found.detail


def test_it_is_worth_a_look_and_no_finding(tmp_path, capsys):
    out = outcome(many(R=10))
    assert out.open == 0 and "1 line is worth a look" in as_text(out)
    path = tmp_path / "g.m"
    path.write_text(many(R=10).matpower())
    assert main(["check", str(path), "--only", "unlike-others"]) == 0
    capsys.readouterr()
    main(["check", str(path), "--report", "json"])
    hints = [c for c in json.loads(capsys.readouterr().out)["checks"] if c["worth_a_look_only"]]
    assert [(c["id"], c["found"]) for c in hints] == [("unlike-others", 1)]


def test_an_accepted_line_is_no_longer_shown():
    g = many(R=10)
    case = matpower.read(g.matpower(), "x.m")
    item = check(case, {"unlike-others"}).results[0].findings[0].item
    out = check(case, {"unlike-others"}, accepted={("unlike-others", item): "a cable"})
    assert not out.results[0].open and "worth a look." not in as_text(out).split("\n")[0]


def test_four_lines_of_another_kind_are_alike():
    g = many()
    for line in g.lines[:4]:
        line["R"] *= 6
    assert outcome(g).results[0].findings == []


def test_too_few_lines_to_compare():
    assert "no voltage level has 20 lines" in outcome(many(12)).results[0].skipped


def test_lines_without_charging_are_counted_and_left_out():
    g = many()
    g.lines[3]["B"] = 0
    result = outcome(g).results[0]
    assert result.total == 29 and "1 line" in result.notes[0]


def test_values_written_with_few_digits_are_given_room():
    g = many()
    for n, line in enumerate(g.lines):
        line["R"] = 0.0001 * (1 + n % 3)
        line["X"], line["B"] = 0.0015, 0.0031
    assert outcome(g).results[0].findings == []
