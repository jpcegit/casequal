import csv
import json

import pytest

from casequal.cli import main
from grid import Grid


@pytest.fixture
def grid(tmp_path):
    g = Grid()
    g.lines[0]["RATE2"] = 190
    for n, t in enumerate(g.transformers):
        t["RATE1-3"] = 100 + n
    path = tmp_path / "grid.raw"
    path.write_text(g.raw(), encoding="utf-8")
    return path


def test_exit_codes(tmp_path, grid, capsys):
    good = tmp_path / "good.m"
    good.write_text(Grid().matpower())
    assert main(["check", str(good)]) == 0
    assert "0 found something" in capsys.readouterr().out
    assert main(["check", str(grid)]) == 1
    assert "2 found something" in capsys.readouterr().out
    for bad in (tmp_path / "missing.raw", tmp_path / "x.txt"):
        assert main(["check", str(bad)]) == 2
        assert str(bad) in capsys.readouterr().err
    assert main(["check", str(good), "--only", "nothing"]) == 2


def test_text_shows_five_of_each_unless_asked_for_all(tmp_path, capsys):
    g = Grid()
    g.lines += [{**g.lines[0], "CKT": str(n), "RATE2": 10} for n in range(2, 10)]
    path = tmp_path / "many.raw"
    path.write_text(g.raw())
    main(["check", str(path), "--only", "low-emergency"])
    out = capsys.readouterr().out
    assert out.count("  line 2-3") == 5 and "and 3 more" in out
    main(["check", str(path), "--only", "low-emergency", "--all"])
    assert capsys.readouterr().out.count("  line 2-3") == 8


def test_json(grid, tmp_path):
    out = tmp_path / "r.json"
    main(["check", str(grid), "--report", "json", "-o", str(out)])
    data = json.loads(out.read_text())
    assert len(data["checks"]) == 26 and data["power_flow"]["solved"]
    low = next(c for c in data["checks"] if c["id"] == "low-emergency")
    assert (low["nerc_number"], low["checked"], low["found"]) == (7, 5, 1)
    assert low["findings"][0]["item"] == "line 2-3 '1'"
    assert next(c for c in data["checks"] if c["id"] == "gas-summer")["reason_not_made"]


def test_a_csv_report_becomes_the_accept_list(grid, tmp_path, capsys):
    listed = tmp_path / "accepted.csv"
    main(["check", str(grid), "--report", "csv", "-o", str(listed)])
    rows = list(csv.DictReader(listed.open()))
    assert len(rows) == 5
    assert main(["check", str(grid), "--accept", str(listed)]) == 1  # no reasons yet, so nothing is accepted
    for row in rows:
        row["reason"] = "checked, it is right"
    with listed.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, rows[0])
        writer.writeheader()
        writer.writerows(rows)
    capsys.readouterr()
    assert main(["check", str(grid), "--accept", str(listed)]) == 0
    assert "5 findings already accepted" in capsys.readouterr().out
    good = tmp_path / "good.raw"
    good.write_text(Grid().raw())
    assert main(["check", str(good), "--accept", str(listed)]) == 0
    assert "no longer show up" in capsys.readouterr().err


@pytest.mark.parametrize("text", ["check,item\n", "check,item,reason\nnonsense,x,y\n"])
def test_an_accept_list_with_a_mistake(grid, tmp_path, text, capsys):
    path = tmp_path / "a.csv"
    path.write_text(text)
    assert main(["check", str(grid), "--accept", str(path)]) == 2
    assert "a.csv" in capsys.readouterr().err


def test_list(capsys):
    assert main(["list"]) == 0
    assert "low-emergency" in capsys.readouterr().out
