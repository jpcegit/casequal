# casequal

Checks a power grid model file for data errors, using the case quality metrics
that NERC publishes for the models of North America's grid.

Before anyone builds a power line or connects a new plant, engineers test it on a
computer model of the grid. NERC, which writes the reliability
standards for North America's grid, calls these models "the foundation for many power
system studies" and grades the big ones each year. In the eastern summer model, its
[2025 report](https://www.nerc.com/globalassets/our-work/assessments/2025-case-quality-metrics-assessment.pdf)
counts 27 lines or transformers whose emergency rating is below their normal one, and 592
generators whose limits would mean an unlikely power factor.

NERC posts its scripts with the report, and names two commercial programs, PSS/E and
PSLF, as the ones the big models are put together in. casequal runs on the file
alone. It needs neither program, only Python, so a student, a small utility or an
automatic check can run it:

```console
$ casequal check examples/small_grid.raw
examples/small_grid.raw: 24 checks: 3 found something, 18 found nothing, 3 can't be made on this file.
PSS/E RAW, revision 33: 5 buses, 5 branches, 2 generators.
...
[pmax] Output above the maximum: a generator makes more than it says it can
  generator 5 '1': makes 71.952 MW, and its maximum is 68 MW (line 17)

[low-emergency] Emergency rating below the normal rating: Rate B is under Rate A
  line 2-3 '1': the emergency rating (Rate B) is 180, below the normal rating (Rate A) of 200
      (line 19)

[circulating] Current circulating between transformers: transformers side by side work against each other
  transformers 3-4 '1' and '2': they sit side by side and carry current in opposite directions
      (20.4049 and 33.6029 MVA at 1 pu) (line 29)
```

Each finding gives the line of the file. The full report also counts how many items
each check looked at and gives the share that failed, as NERC's tables do. It
shows the first five findings of each check, and `--all` shows every one.

## What it can't tell you

- **A clean result doesn't mean the model is right.** These checks catch values that
  can't be or are unlikely to be true. A believable wrong number passes. In the test
  below, a load that was 10% too high was never found, and most line resistances that
  were wrong by a factor of ten weren't either.
- **A finding isn't always an error.** Unusual equipment can be right. NERC's report
  recommends keeping a list of exceptions for generator values that were verified, and `--accept` takes one for any check.
- It makes 17 of NERC's 20 metrics for steady-state models. The capability curves
  aren't in these files, and the two on gas plants compare a summer case with a winter
  one. NERC's metrics for dynamic models aren't covered.
- NERC's report leaves some details open. [docs/how-it-decides.md](docs/how-it-decides.md)
  lists every choice made here, so the shares can differ from NERC's for the same file.
  They haven't been compared, because the models NERC grades aren't public.
- It hasn't been used on a real utility's model, and no planning engineer has
  reviewed it. If you are one, please open an issue.

## Install

Python 3.10 or newer. It has no other dependencies.

```console
git clone https://github.com/jpcegit/casequal
cd casequal
python -m pip install .
casequal check examples/small_grid.raw
```

Models of real grids are often confidential. casequal reads the file on your
computer and sends nothing anywhere.

## Files it reads

| Format | What is read |
|---|---|
| PSS/E `.raw` | revisions 33, 34 and 35. Older ones are refused, with a hint to save the file again |
| MATPOWER `.m` | version 2 cases. The tables are read as text, and no code in the file is ever run |

A MATPOWER file that changes its tables with code after writing them is refused,
because the tables alone would be wrong. MATPOWER files don't hold area exchanges,
tap steps or generator source impedances, so those checks are skipped, and the
report says so.

## The checks

`casequal list` prints them all, with NERC's numbers. In short:

| About | What is looked for |
|---|---|
| Generators | output outside the limits, limits that would mean an unlikely power factor, reactive power at its limit, source resistance above the reactance |
| Voltage | devices that hold one bus at different voltages, a voltage band too narrow for the transformer's tap steps, a terminal voltage outside 0.95 to 1.05 |
| Lines and transformers | overloads, emergency ratings below the normal rating or over three times as high, unlikely ratios of reactance to resistance, transformers side by side that work against each other |
| Loads and areas | loads with a power factor under 0.5, planned exchanges that don't add up to 0 |
| Not NERC's, added here | equipment on a bus that doesn't exist, a minimum above the maximum, a line between two voltage levels, a third rating below the second |

Five of them need a finished power flow. casequal works out the flow in each branch from the voltages in the
file, and tests that what flows into each bus also flows out. If it doesn't, it skips
those five and says why.

## Accepting what you have looked at

Save the findings, give a reason beside the ones that are right, and pass the list
back. Rows without a reason are ignored.

```console
casequal check grid.raw --report csv -o findings.csv
casequal check grid.raw --accept findings.csv
```

The command ends with exit code 0 when nothing is left, 1 when something is, and 2
when the file can't be read. That makes it easy to run each time a model
changes. `--report json` gives everything to another program.
[examples/accepted.csv](examples/accepted.csv) shows the list.

## How it was tested

The scripts are in [benchmarks](benchmarks), each with the commands to get the
public data. The checks were frozen before these were run.

**Against errors that others found.** The
[Power Grid Lib](https://github.com/power-grid-lib/pglib-opf), kept by an IEEE task
force, corrected its grid models over the years. Its version 19.01 lists each branch
whose second or third rating it raised for being below another one. casequal, given
the version before, was compared with that list branch by branch.

| | In the library's own list | Found | Missed | Flagged but not in the list |
|---|---:|---:|---:|---:|
| Ratings out of order, in 10 models | 1,030 | 1,030 | 0 | 0 |

An earlier version had 1,982 branches that joined two voltage levels without
being entered as transformers. casequal finds none after the library's cleanup.
There is no list to compare those with.

The list has 14,295 more lines, for ratings that were 0. That means no rating was entered,
so casequal notes how many there are and doesn't call them errors.

These are the simplest checks. They show that files are read correctly and that
nothing is lost, and say little about the harder checks.

**Against mistakes planted on purpose.** Each was planted in 100 places in a
[public 2,000-bus model](https://electricgrids.engr.tamu.edu/electric-grid-test-cases/activsg2000/).
Nothing else in the model was flagged because of them.

| Planted | Found |
|---|---:|
| Generator maximum below its output, or minimum above it | 100 of 100 each |
| Generator's reactive limits swapped, or its R and X swapped | 100 of 100 each |
| Emergency rating 20% too low, or with an extra 0 | 100 of 100 each |
| Load's MW and MVAr swapped | 100 of 100 |
| Bus left out | 100 of 100 |
| Bus given ten times its voltage (missed where only transformers connect to it) | 76 of 100 |
| Line's resistance a tenth, or its reactance ten times what it should be | 10 of 100 each |
| Line's resistance ten times what it should be | 0 of 100 |
| Load 10% too high | 0 of 100 |

**Against stored results.** Twelve public models come with the flows that MATPOWER
worked out. casequal's own flows match them at 508,554 line ends, with a largest
difference of 3.1 MVA and a typical one of 0.005 MVA or less.

**In both formats.** It could read both files of 54 public models that exist as `.raw` and `.m`. In 43 of
them casequal finds the same things in both. The others differ because the formats hold
different facts: a `.raw` file says which branches are transformers and
can hold several loads at one bus, a `.m` file doesn't. Two pairs hold different
states of the grid. Another 24 pairs were left out because one of the two files is refused.

## Similar tools

- [pandapower](https://pandapower.readthedocs.io) has a diagnostic function for its own models.
- [PowerModels.jl](https://github.com/lanl-ansi/PowerModels.jl) corrects some data
  problems as it loads a file, in Julia.
- [VeraGrid](https://github.com/SanPen/VeraGrid) is a desktop program with a grid analysis
  view that looks for some of the same things.
- For European exchange files (CGMES) there are separate rule checkers.

I looked for a tool that applies NERC's metrics to a file by itself, and found none. If
you know of one, please open an issue.

This is an independent project. NERC, Siemens, the MATPOWER project and the Power Grid Lib have no part in it.

## License

[MIT](LICENSE). The public models used in the tests aren't included here.
