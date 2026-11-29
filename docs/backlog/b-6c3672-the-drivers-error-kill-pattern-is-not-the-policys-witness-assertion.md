---
id: b-6c3672
title: "The driver's `_ERROR_KILL` pattern is not the policy's `witness.assertion`, so `probe` and the gate can read one kill two ways"
status: open
outside_cell: true
tier: 3
filed: 2026-11-27
specs: []
prs: []
commits: []
cites: [§5.4.1]
related: [b-c2f264]
---

## Problem

Found by the delegate in the spec loop's run 86, after `SA-0431` (#1336).

`driver.py probe` reads a kill as raised-only when each failed line matches
`_ERROR_KILL`, which is ` - (?!AssertionError)\w+Error\b`
(`.claude/skills/run-saffron-spec-loop/driver.py:1754`). The `witness` gate
now reads `witness.assertion` from `.saffron/policy.yaml`, which is
`^(?:assert\b|AssertionError\b|Failed\b)`. The two disagree. A reason such as
`SystemExit` or `Exception` is an assertion kill to the driver and a raise to
the gate.

## Done looks like

`driver.py probe` reads the repo's declared `witness.assertion`, so the
driver and the gate judge each kill alike. A test drives a reason the two
patterns read differently today.

## Record

- 2026-11-27: filed from the spec loop's run 86.
