---
id: b-6b6127
title: "`driver.py check` prices a fixed generated file at the median overrun, so a spec whose size is known blocks on a guess"
status: open
outside_cell: true
tier: 3
filed: 2026-11-27
specs: []
prs: []
commits: []
cites: []
related: [b-fbd181]
---

## Problem

Found in the spec loop's run 86, on `SA-0444`.

`SA-0444` declares `estimated_lines: 798` with `estimate_measured: true`. Most
of those lines are one generated bundle of fixed size. `driver.py check`
multiplies every measured estimate by the median overrun of landed measured
specs, which is 1.77 over 165 specs at `0fe0d509`. So it prices 1413 lines
and blocks the spec at the test ceiling. The operator overrode the blocker.

## Done looks like

A spec can declare lines whose size is fixed, and `check` prices them at
1.0 beside the overrun on the rest. A test checks a spec with a fixed share.

## Record

- 2026-11-27: filed from the spec loop's run 86.
