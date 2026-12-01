---
id: b-bad3b0
title: "`reconcile` never asks about a kept `ORPHANED` row with a pull request, so it stays `ORPHANED` after the merge"
status: done
tier: 2
filed: 2026-11-27
closed: 2026-12-01
specs: [SA-0462]
prs: [1381]
commits: []
cites: [§4.1]
related: [b-619b7d, b-f7db70]
---

## Problem

Found by the delegate's seat on #1327 (`SA-0429`), in the spec loop's run 86.

`saffron adopt` can keep an `ORPHANED` task with a `pr_url` after a red
re-gate. `reconcile` skips a row whose state is in neither
`PR_PENDING_STATES` nor `MERGE_ONLY_STATES` (`saffron/reconcile.py:180-183`).
`ORPHANED` is in neither. The seat's probe seeds three adopted rows and a
`gh` that answers `MERGED`. `reconcile` asks about the `REBUTTAL_UNJUDGED` and
`EXHAUSTED` rows and moves both to `MERGED`. It never asks about the
`ORPHANED` row, which stays `ORPHANED`. Rerun at `0fe0d509`.

## Done looks like

`reconcile` moves a kept `ORPHANED` row with a `pr_url` to `MERGED` once its
pull request merges. A test seeds such a row beside the two states that move
today.

## Record

- 2026-11-27: filed from the spec loop's run 86.
- 2026-12-01: done by `SA-0462` in the spec loop's run 90, PR #1381. `ORPHANED` joined `MERGE_ONLY_STATES`, so `reconcile` asks a kept row that carries a pull request.
