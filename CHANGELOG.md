# Changelog

## 0.2.0

- New check `power-balance`: buses where more power comes in than goes out, in a file with a finished power flow.
- New list "Worth a look": lines whose R, X and B are unlike the other lines at their voltage (`unlike-others`).
- `casequal compare OLD NEW` lists what changed between two versions of a model, with likely slips first.
- `casequal demand MODEL RECORD` holds a model's total load against a CSV file of recorded demand.
- The charging of branches that count as switches is now part of the flows.

## 0.1.0

First version: 17 of NERC's 20 steady-state case quality metrics and four extra
checks. Reads PSS/E RAW (revisions 33 to 35) and MATPOWER cases. Text, JSON and
CSV reports, and a list of accepted findings.
