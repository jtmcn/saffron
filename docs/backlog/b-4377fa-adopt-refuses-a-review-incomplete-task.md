---
id: b-4377fa
title: "`saffron adopt` refuses a task in `REVIEW_INCOMPLETE`, so a by-hand pull request for it cannot be named as the task's own"
status: done
tier: 2
filed: 2026-11-28
closed: 2026-11-30
specs: [SA-0455]
prs: [1367]
commits: []
cites: [§5.7]
related: [b-bece8b, b-ce832b, b-910cef]
---

## Problem

Found in the spec loop's run 87, on `SA-0438`.

`SA-0438`'s task ended `REVIEW_INCOMPLETE`. The operator chose to take it
by hand, and #1348 is that pull request. `saffron adopt` cannot name it as
the task's own.

`_ADOPTABLE_STATES` lists six states and leaves out `REVIEW_INCOMPLETE`
(`saffron/cli.py:3172-3181`). `_adopt` refuses any other state with "which
adopt does not take" (`saffron/cli.py:3263-3267`). `REBUTTAL_UNJUDGED` is
adoptable, and `SA-0408` gave `REVIEW_INCOMPLETE` that state's push
refusals. Adoption did not follow. b-bece8b is the same refusal for
`PLAN_REJECTED`.

## Done looks like

`saffron adopt` takes a `REVIEW_INCOMPLETE` task and re-gates it toward
`READY_FOR_REVIEW`, as it does for `REBUTTAL_UNJUDGED`. A test adopts one.

## Record

- 2026-11-28: filed from the spec loop's run 87.
- 2026-11-30: done by `SA-0455` in the spec loop's run 89, PR #1367. Finish 113's follow-up `SA-0461` (#1372) then made `saffron/record/migrate.py` import `STALE_PUSH_STATES` rather than keep its own copy.
