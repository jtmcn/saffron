---
id: b-acecf4
title: "A REBUT agent that crashes leaves every blocker unjudged, and nothing retries it"
status: open
tier: 1
filed: 2026-12-01
specs: [SA-0466]
prs: [1381]
commits: []
cites: [§5.5]
related: [b-92c92a]
---

## Problem

Found in the spec loop's run 90.

`SA-0462`'s cell went green and its REVIEW filed eight adequacy blockers.
The REBUT agent then died mid-turn: `ProcessError: Command failed with exit
code -6`. Its last tool call was `sleep 10; git add -A && prose_limit --tree`.
REBUT recorded "the rebuttal moved no commit and made no argument", and the
task ended `REBUTTAL_UNJUDGED` at $44.99 of $52. PACKAGE opened no pull
request.

Six of the eight blockers were real. The delegate re-ran each probe and
fixed the witnesses by hand (#1381).

## Done looks like

An agent process that exits without a result event is an `error`, not a
REBUT that argued nothing. REBUT retries it once within the task's budget
before the state is decided. A second crash ends the task with a state
that names the crash.

## Record

- 2026-12-01: filed from the spec loop's run 90.
