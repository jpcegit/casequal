# How it decides

"The report" is NERC's
[2025 Case Quality Metrics Assessment](https://www.nerc.com/globalassets/our-work/assessments/2025-case-quality-metrics-assessment.pdf).
It describes each metric in a paragraph and leaves some details open. What
follows under "chosen here" is this project's reading, and not NERC's.
Everything is in [`checks.py`](../src/casequal/checks.py).

## Choices that hold for every check

- Only equipment that is in service counts. With `--include-out-of-service`, the
  checks on ratings, impedances, reactive limits, loads and voltage levels cover the rest as well.
- Values from the file are compared with a tolerance of 0.0005 MW or MVAr and
  0.00005 per unit, so that rounding in the file isn't reported.
- The share is the number of items found divided by the number of items judged. The
  report marks shares over 5% in red, and "over 5%" in the output means the same.
- Accepted findings still count in the share, but not in the exit code.

## Is the power flow finished?

Overloads, reactive power at its limit, circulating current and terminal voltage only
mean something when the voltages in the file are the result of a power flow.
casequal works out every flow from the stored voltages, adds up what
enters and leaves each bus, and adds the leftovers of all buses together. The file
counts as solved when they come to at most 1% of the load.

The 1% is chosen here. In the public models tried, the values go from 0.88% straight to 1.2%, so
there is little room around it. Some models above it are nearly solved, and only the reactive output of their
generators is out of date.
Buses with DC lines, FACTS devices and similar equipment are left out of the sum,
because their flow isn't worked out here.

Branches with a reactance of 0.0001 per unit or less are taken as switches. Their
two buses are judged together and they get no flow. The charging entered for them still counts.

## NERC's metrics

| | What the report says | Chosen here |
|---|---|---|
| 1, 2 Output limits | output between Pmin and Pmax | |
| 3 Interchange | planned exchanges add up to 0 MW | a finding above 0.05 MW |
| 4 Voltage set points | devices that control the same bus shouldn't have conflicting set points | counted per bus. A generator has one voltage, and shunts and tap changers have a band. It is a conflict when no voltage suits all of them. Generators whose two reactive limits are equal, or that hold a power factor, don't count |
| 5, 6 Tap steps | voltage band divided by tap step at least 1.6, and severe under 1.0 | tap changers with no steps entered count in the total but aren't judged, and a note says so |
| 7 Low emergency rating | Rate A not above Rate B | a rating of 0 means not entered. These are left out and noted |
| 8 High emergency rating | Rate B at most 3 times Rate A | same |
| 9, 10 Overloads | over 100% and over 105% of Rate A | the more loaded end counts. The rating is a current when the file's header says so |
| 11 Reactive power at its limit | units over 10 MVA with different limits, without wind and units that make nothing | size as below. A wind machine code (WMOD) other than 0 counts as wind |
| 12 Reactive limits | units over 10 MVA, power factor at Pmax of at least 0.80 making and 0.85 taking in. Pmax of 0 left out | size as below |
| 13 Circulating current | parallel transformers with currents in opposite directions | counted per group between the same buses. Both must carry over 0.1 MVA, and opposite means more than 90° apart |
| 14 Load power factor | loads over 2 MVA that draw both real and reactive power, at least 0.5 | counted per load in a `.raw` file and per bus in a `.m` file, which has only one |
| 15 Source impedance | resistance below reactance, except when the reactance is 9999 | both 0 means not entered, and is noted |
| 16 Terminal voltage | 0.95 to 1.05 when the generator holds another bus, without non-synchronous machines | a wind machine code (WMOD) other than 0 means non-synchronous |
| 17 Capability curve | | not made: the curves are in another file |
| 18 X/R | transformers 5 to 2,000 and lines under 100, without zero resistance and negative values | each pair of windings of a three-winding transformer counts |
| 19, 20 Gas plants | summer output against winter output | not made: this needs two files and the fuel of each plant |

**Size of a generator.** This is its machine base (MBASE). Many files leave that at
the system base, usually 100 MVA, whatever the size. In that case Pmax is used.

## Extra checks

These aren't NERC's, and are listed apart in the output.

- **missing-bus**: equipment refers to a bus number that isn't in the file.
- **limits-swapped**: a generator's minimum is above its maximum.
- **voltage-levels**: a line joins buses with different base voltages. It is either a
  transformer entered as a line or a bus with the wrong voltage.
- **rate-c**: Rate C is below Rate B. Some companies use the third rating for something
  else, and then this check means nothing.
- **power-balance**: more power comes into a bus than goes out, or less.
- **unlike-others**: a line's numbers are unlike the other lines at its voltage. It is listed
  under "Worth a look", isn't counted as a finding and doesn't change the exit code.

### The power balance

Everything is worked out from the voltages in the file: the flow in each branch, the loads and the
shunts. Generators count with the output in the file. The rest is what doesn't add up.

- Buses joined by switches are judged as one place, named by the lowest bus number.
- The swing bus is left out, because its generator takes up whatever is left.
- MVAr is judged only where no generator in service can adjust its reactive power.
- A gap is reported when it is over 0.5 MW or MVAr plus what rounding can explain. For that, each
  voltage, angle and impedance is taken to be off by up to half of its last digit.
- If the allowance for rounding is over 1 MW or MVAr at half of the buses, the report says that smaller gaps can't be seen.
  If the allowances add up to more than the load, the check isn't made.
- The 1% above isn't used here. If over a tenth of the places are off, the file isn't taken as a finished power flow. In
  a model with under 100 places, up to 10 may be off, but never over three quarters.

When a branch joins two places that are off and explains both, the report names that branch. That is a hint
where to look, and it can be another branch or a stored voltage.

### Lines unlike the others

A line's resistance R, reactance X and charging B all grow with its length. Three ratios
don't: X/R, the square root of X/B, and R divided by the square root of X times B. Two lines are alike when
each of the three is within 1.42 times. A line is listed when fewer than 3 others at its voltage are like it.

Lines without a positive R, X and B are left out, and so are voltages with fewer than 20 lines. If a
single slip would make the line like the others, such as an R that is ten times too high, the report says which.

## MATPOWER files

- A `.m` file is a program. It is read as text and nothing in it is run. If it
  changes a table after writing it, for example to convert units, it is refused.
- The format doesn't say which branches are transformers. Those with a tap ratio
  other than 1, a phase shift, or a ratio of 1 between two voltage levels count as
  transformers. The rest count as lines. For X/R this can change the result a lot:
  in some models of the French grid, thousands of branches with a ratio of 1 count as lines
  here, and as transformers in the `.raw` version of the same model.
- An unlimited rating (`Inf`) counts as not entered.

## PSS/E files

- Fields are found by the order in revision 33 and by the labels in revisions
  34 and 35.
- Transformer data can be entered in several units (CW, CZ and CM). All are turned into
  per unit on the system base for the flows. X/R uses the values as
  entered, after a load loss in watts is turned into a resistance.
- Impedance correction tables aren't applied, which can make a solved
  file with phase shifters look slightly unbalanced.

## Comparing two versions

- Equipment is matched by its bus numbers and identifier. A line may be entered from either end.
- The files count as versions of one model when at least half of the buses have the same number and
  voltage, and at least half of the lines join the same buses.
- Voltages and reactive output aren't compared, because the power flow sets them.
- A value that is only rounded differently isn't a change.
- Two-terminal branches use a tap ratio of 1 and a phase shift of 0 for a plain line.
  This keeps tap, shift and charging changes visible when a line becomes a transformer.
- An unlimited generator limit differs from every finite limit. The JSON comparison
  uses the strings `"Inf"` and `"-Inf"` for those limits. Finite values stay numeric.

These changes go on the short list of likely slips:

- a value is 10, 100 or 1,000 times what it was, or that much smaller, within 2%
- the sign changed
- two values changed places: R and X, the highest and lowest output, Rate A and Rate B
- two digits next to each other changed places
- a voltage level or a reactance became 0
- one of R, X and B changed by three times or more while the other two stayed the same

A load's MW is held against the middle change of the loads in its area. It goes on the list when it is
about ten times off, has changed places with its MVAr or lost its sign, while the other value moved like the rest.

## The load against demand records

- The model's load is the MW of all loads in service at the voltages in the file, in the areas asked for.
- The record is a CSV file with one value for each time. Several columns can be added together.
- A file that mixes several places is refused until `--rows` picks one.
- Rows without a value are counted and left out. If the highest or lowest value is far from the next ones, a note says so, because
  such records have outliers.
- The exit code is 1 when the load is above the highest or below the lowest value.
