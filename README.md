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
examples/small_grid.raw: 25 checks: 3 found something, 19 found nothing, 3 can't be made on this file.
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

It can also [compare a model with an older version](#comparing-with-an-older-version)
and [hold its total load against demand records](#comparing-the-load-with-demand-records).

## What it can't tell you

- **A clean result doesn't mean the model is right.** A believable wrong number can pass.
- **Working out the power flow again hides mistakes.** The check that found the most
  planted mistakes adds up the power at each bus. It sees a load or line that was
  changed after the flow was worked out. When someone makes a mistake and then solves the
  model again, the new flow fits the mistake and this check finds nothing. In the test
  below, that takes the loads that were 10% too high from 83 found of 100 to 0.
- **The list of unusual lines misses a mistake that is repeated.** Four or more lines at
  one voltage with the same wrong number look alike, so none stands out.
- **The comparison with an older version is weak on loads.** Loads really do change a lot
  between two hours, and that hides mistakes in them.
- **The comparison with demand records only tests the total.** It almost never
  notices one wrong load.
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
| Not NERC's, added here | power that doesn't add up at a bus, equipment on a bus that doesn't exist, a minimum above the maximum, a line between two voltage levels, a third rating below the second |
| Worth a look | lines whose numbers are unlike the other lines at their voltage. These aren't counted as findings, because most are probably just unusual |

Five of NERC's need a finished power flow. casequal works out the flow in each branch from the voltages in the
file, and tests that what flows into each bus also flows out. If the difference comes to more than 1% of the load, it
skips those five and says why.

The power balance uses the same sums. If only a few buses are off, it names them, says by how much, and says where to look:

```
[power-balance] Power that doesn't add up: more comes into a bus than goes out, or the other way round
  bus 75: 0.881006 MVAr more comes in than goes out. Nothing next to it is off, so look at the
      load, generator or shunt there (line 78)
```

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

## Comparing with an older version

A wrong number is easier to see beside the number it replaced.

```console
$ casequal compare examples/small_grid.raw examples/small_grid_edited.raw
...
Changes that look like a slip: 1
  line 2-3 '1', X: 0.05 became 0.5. 10 times what it was (line 19 before, line 19 now)
...
Loads
  MW: 1 of 3 changed. The middle one is the same as before
    load 2 '1': 19.077 became 20.4 (line 10 before, line 10 now)
```

Every change is listed. The ones that look like a typing slip come first: a value that is
ten times what it was, two values that changed places, a lost minus sign, and so on.
Both files have to be of the same kind, and use the same bus numbers. It ends with exit code 0
when nothing differs, 1 when something does, and 2 when a file can't be read or the two aren't
versions of one model.

## Comparing the load with demand records

Many grid operators publish the demand they recorded for each hour. Download such a file, and
casequal says where the model's total load falls:

```console
casequal demand grid.raw demand.csv --column "Demand (MW)" --rows "Balancing Authority=CISO"
```

For grids in the United States, the Energy Information Administration has
hourly records, [described here](https://docs.catalyst.coop/pudl/en/latest/data_sources/eia930.html). The names in the example are the ones
its files use, but casequal hasn't been tried on one of those files yet. The test below used Australian
records. `--area` takes one area of the model. The command downloads nothing itself.

## How it was tested

The scripts are in [benchmarks](benchmarks), each with the commands to get the
public data.

NERC's checks were fixed before any of these were run. The later ones were adjusted on some
public models and then run on others, and each table says which.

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
The second column is for a mistake made after the power flow was worked out. The third is what is
left when the flow is worked out again with the mistake in it, which hides it from the power balance.

| Planted | Found, of 100 | Without the power balance |
|---|---:|---:|
| Generator maximum below its output, or minimum above it | 100 each | 100 each |
| Generator's reactive limits swapped, or its R and X swapped | 100 each | 100 each |
| Emergency rating 20% too low, or with an extra 0 | 100 each | 100 each |
| Load's MW and MVAr swapped | 100 | 100 |
| Bus left out | 100 | 100 |
| Bus given ten times its voltage (missed where only transformers connect to it) | 76 | 76 |
| Generator output 10% too high | 100 | 68 |
| Line's resistance a tenth of what it should be | 99 | 10 |
| Line's reactance ten times what it should be | 100 | 10 |
| Line's resistance ten times what it should be | 100 | 0 |
| Line switched off | 100 | 0 |
| Load left out | 100 | 0 |
| Load 10% too high | 83 | 0 |
| Load 1% too high | 29 | 0 |

Nothing else in the model was flagged because of them, except for the buses that were left out:
the power at their neighbours no longer adds up either, which gave 245 more findings.

**The power balance on other models.** It was adjusted on the 2,000-bus model above and on a French and
a Polish one, and changed again after three others showed false alarms. This
is how it does on models that played no part in that. "As it is" counts buses that are flagged before
anything is planted.

| Model | Buses | Flagged as it is | Load 10% too high | Generator output 10% too high | Line's resistance ten times |
|---|---:|---:|---:|---:|---:|
| Synthetic eastern United States (ACTIVSg70k) | 67,900 | 0 | 78 of 100 | 100 of 100 | 96 of 100 |
| Synthetic United States | 82,000 | 0 | 89 of 100 | 100 of 100 | 94 of 100 |
| French grid (case6468rte) | 6,468 | 2 | 94 of 100 | 100 of 100 | 94 of 100 |
| Polish grid (case3012wp) | 3,012 | 0 | 50 of 100 | 85 of 100 | 94 of 100 |
| Polish grid (case2737sop, the worst for loads) | 2,737 | 0 | 37 of 100 | 97 of 100 | 93 of 100 |

It finds far less where the voltages are stored with few digits,
because it doesn't report a gap that rounding could explain. In the IEEE 118-bus model it found 30 of 98 loads
and none of the lines. The report says so when that is the case.

**Lines unlike the others.** Adjusted on the 2,000-bus model and a French one (case1888rte), then
run on others. One line at a time was made wrong, 100 times for each kind. The last four columns say how many were listed.

| Model | Lines listed as it is | Resistance or reactance ten times or a tenth, or the two swapped | Charging ten times | Charging a tenth | Reactance doubled |
|---|---:|---:|---:|---:|---:|
| Synthetic Texas (ACTIVSg2000), adjusted on it | 5 of 2,338 (0.2%) | 100 | 100 | 100 | 95 |
| French grid (case1888rte), adjusted on it | 21 of 1,849 (1.1%) | 97 to 100 | 26 | 79 | 9 |
| Polish grid (case2383wp) | 8 of 2,528 (0.3%) | 100 | 100 | 100 | 15 |
| Polish grid (case2746wp) | 10 of 2,629 (0.4%) | 99 to 100 | 100 | 99 | 25 |
| Polish grid (case3012wp) | 16 of 2,691 (0.6%) | 94 to 100 | 40 | 97 | 16 |
| Polish grid (case3375wp) | 17 of 3,007 (0.6%) | 87 to 100 | 30 | 99 | 16 |
| French grid (case2848rte) | 30 of 2,702 (1.1%) | 99 to 100 | 30 | 78 | 20 |
| French grid (case6468rte) | 81 of 6,880 (1.2%) | 99 to 100 | 13 | 33 | 12 |
| Synthetic South Carolina (ACTIVSg500) | 0 of 295 (0.0%) | 100 | 100 | 100 | 100 |
| IEEE 300-bus | 11 of 204 (5.4%) | 99 to 100 | 50 | 68 | 55 |
| IEEE 118-bus | 3 of 165 (1.8%) | 100 | 99 | 100 | 74 |

So it is good at large mistakes, and it also lists lines in models nobody changed:
about 1 in 100 or fewer in most, but 5% in the IEEE 300-bus model and 4.5% in a public one of eastern Australia.
Some of those may be real mistakes, but I can't tell which.

**Comparing versions.** Two pairs of French models, each two states of one grid, have thousands of real
changes between them. Mistakes were planted in the newer one. All of them are in the full list of
changes. The question is how many are on the short list of likely slips.

| | case1888rte to case1951rte | case2848rte to case2868rte |
|---|---:|---:|
| On the short list before anything is planted | 21 | 28 |
| Line's reactance or charging ten times too high, its resistance a tenth, or the two swapped | 100 of 100 | 100 of 100 |
| Rating ten times too high | 95 of 100 | 96 of 100 |
| Generator maximum ten times too high | 100 of 100 | 100 of 100 |
| Load ten times too high, a tenth, swapped with its MVAr, or with a minus sign | 25 to 32 of 100 | 27 to 29 of 100 |
| Load doubled, or 10% too high | 0 of 100 | 0 of 100 |

On a Polish pair, which the rules were adjusted on, it was 79 to 85 of 100 for the loads that are 25 to 32 here.

Between versions 18.08 and 19.01 of the Power Grid Lib, the short list brought out mistakes that the library
had corrected: generators whose highest and lowest reactive power were swapped, in 4 models, and ratings that were ten times off, in 3.

**Demand records.** The model was a
[public one of eastern Australia](https://github.com/csiro-energy-systems/Synthetic-NEM-2000bus-Data), and the records were
half-hourly demand in its five states from 2002 to 2015. All five states were inside
the range. A total that was doubled left the range in 4 of 5, and one that was 10% too high in none.
One load made ten times too high was noticed 0 to 6 times in 100, and a load left out never. Use this to
catch a wrong unit or a region that is missing or in there twice, and nothing finer.

**Against stored results.** Twelve public models come with the flows that MATPOWER
worked out. casequal's own flows match them at 508,554 line ends, with a largest
difference of 3.1 MVA and a typical one of 0.005 MVA or less.

**In both formats.** It could read both files of 54 public models that exist as `.raw` and `.m`. In 31 of
them casequal finds the same things in both. In 12 more, only the power balance differs, for the reason in the next section.
The others differ mostly because the formats hold
different facts: a `.raw` file says which branches are transformers and
can hold several loads at one bus, a `.m` file doesn't. Another 24 pairs were left out because one of the two files is refused.

## What it found in public data

The power balance led to two mistakes that weren't planted. I looked for earlier reports of them and found none.
Neither has been confirmed by the people who keep the data.

**Loads lost when a file is converted.** MATPOWER can save a model as a PSS/E file. In 13 of the public models above, the
`.raw` file made that way has buses where the power doesn't add up, and the original doesn't. In 12 of
them, loads that draw only reactive power are missing: 235 in all. The
[line that picks the loads](https://github.com/MATPOWER/matpower/blob/master/lib/save2psse.m) tests the real
power twice and never the reactive power (`PD ~= 0 | PD ~= 0`). In 10, the charging of transformers is left out as well.
With both put back, every one of the extra findings is gone ([converted.py](benchmarks/converted.py)).

**Angles in the wrong unit.** The European models from the PEGASE project that come with MATPOWER seem to hold the
angles of their phase-shifting transformers in radians and with the opposite sign. The format asks for degrees.
Read the other way, the power at those transformers adds up:

| Model | Buses flagged as it is | With the angles in degrees and the sign turned |
|---|---:|---:|
| case89pegase | 6 | 0 |
| case1354pegase | 12 | 2 |
| case2869pegase | 24 | 2 |
| case9241pegase | 111 | 75 |
| case13659pegase | 122 | 70 |

[angles.py](benchmarks/angles.py) makes this table.

## Similar tools

- [pandapower](https://pandapower.readthedocs.io) has a diagnostic function for its own models.
- [PowerModels.jl](https://github.com/lanl-ansi/PowerModels.jl) corrects some data
  problems as it loads a file, in Julia.
- [VeraGrid](https://github.com/SanPen/VeraGrid) is a desktop program with a grid analysis
  view that looks for some of the same things.
- For comparing two versions, [Grid Compare](https://www.whit.com.au/gridcompare) and
  [PSSEcompare](https://github.com/sbhowmik7/PSSEcompare) need PSS/E on the computer.
  [grg-mpdata](https://github.com/lanl-ansi/grg-mpdata) lists the differences between two MATPOWER files, and
  [Surge](https://github.com/amptimal/surge) can compare two cases from Python. I found none that sorts out the changes that look like slips.
- For European exchange files (CGMES) there are separate rule checkers.

I looked for a tool that applies NERC's metrics to a file by itself, and found none. If
you know of one, please open an issue.

This is an independent project. NERC, Siemens, the MATPOWER project, the Power Grid Lib and the other projects named here have no part in it.

## License

[MIT](LICENSE). The public models used in the tests aren't included here.
