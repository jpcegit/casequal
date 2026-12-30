"""The guide shows real output. This fails when the two drift apart."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from casequal.checks import CHECKS
from casequal.cli import main

ROOT = Path(__file__).parent.parent


def test_the_example_in_the_readme_is_what_the_program_prints(capsys, monkeypatch):
    monkeypatch.chdir(ROOT)
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    block = re.search(r"```console\n\$ casequal (check examples/small_grid\.raw)\n(.*?)```", text, re.S)
    assert block
    assert main(block[1].split()) == 1
    printed = capsys.readouterr().out.replace("\\", "/")  # Windows writes the path with backslashes
    for part in block[2].split("...\n"):
        assert part.strip() in printed


def test_the_comparison_in_the_readme_is_what_the_program_prints(capsys, monkeypatch):
    monkeypatch.chdir(ROOT)
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    block = re.search(r"```console\n\$ casequal (compare .*?)\n(.*?)```", text, re.S)
    assert block
    assert main(block[1].split()) == 1
    printed = capsys.readouterr().out
    for part in filter(None, block[2].split("...\n")):
        assert part.strip() in printed


def test_the_accepted_list_in_the_examples_works(capsys, monkeypatch):
    monkeypatch.chdir(ROOT)
    assert main(["check", "examples/small_grid.raw", "--accept", "examples/accepted.csv", "--only", "circulating"]) == 0
    assert "1 finding already" in capsys.readouterr().out


@pytest.mark.parametrize("check", [c for c in CHECKS if not c.number], ids=lambda c: c.id)
def test_the_extra_checks_are_described(check):
    assert f"**{check.id}**" in (ROOT / "docs/how-it-decides.md").read_text(encoding="utf-8")
