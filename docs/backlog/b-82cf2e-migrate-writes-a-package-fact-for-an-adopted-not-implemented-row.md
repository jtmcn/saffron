---
id: b-82cf2e
title: "`migrate` writes a `task_package` fact claiming `READY_FOR_REVIEW` for an adopted `NOT_IMPLEMENTED` row"
status: open
tier: 2
filed: 2026-10-12
specs: []
prs: []
commits: []
cites: [§4.1]
related: [b-a7e5f3]
---

## Problem

Found by the contract lens and both seats on #830 (`SA-0264`), in the spec
loop's run 35.

`saffron adopt` lets a `NOT_IMPLEMENTED` task carry a `pr_url`. In
`saffron/record/migrate.py`, `_PACKAGED` (line 439) does not hold
`NOT_IMPLEMENTED`. So `_outcome_facts` writes such a row's `task_package`
fact with `state: "READY_FOR_REVIEW"` (lines 452-453). A later `task_state`
fact restores `NOT_IMPLEMENTED`, so the fold lands right. The record still
holds a fact for a PACKAGE run that never happened. `saffron/record/**`
was forbidden to `SA-0264`.

## Done looks like

- An adopted `NOT_IMPLEMENTED` row migrates to facts that name its own
  state at every step.
- A test migrates such a row and reads each fact's state.

## Record

- 2026-10-12: filed from the spec loop's run 35 (#830).
- 2026-11-10: a second shape, found by `SA-0364`'s writer across the mirror's
  405 refs. `SA-0338`, `SA-0353` and `SA-0360` were adopted from `EXHAUSTED`
  and then merged. Each ref's `task_package` fact reads `EXHAUSTED`, where
  `_outcome_facts` derives `READY_FOR_REVIEW` from the `pr_url`. So `migrate`
  refuses all three refs.
- 2026-11-27: still open after #1333 (`SA-0441`), from the spec loop's run 86.
  That fix keeps a kept `REBUTTAL_UNJUDGED` or `ORPHANED` row's own state.
  `_outcome_facts` still derives `READY_FOR_REVIEW` for a `NOT_IMPLEMENTED` row
  (`saffron/record/migrate.py:611-612`), and `SA-0441` names that row out of scope.
- 2026-11-27: a third shape, from the same run. A merged row reads `MERGED`,
  so its package fact derives `READY_FOR_REVIEW` whatever state adopt left.
  `SA-0432`'s task merged from a kept `REBUTTAL_UNJUDGED` with `pushed_in_state`
  `NULL`. A migrated copy folds back with `READY_FOR_REVIEW` there.
