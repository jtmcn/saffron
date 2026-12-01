---
id: b-69f30d
title: "The comment above `STALE_PUSH_STATES` names three readers and misses `cli._adopt`"
status: done
tier: 3
filed: 2026-11-27
closed: 2026-12-01
specs: [SA-0463]
prs: [1383]
commits: []
cites: []
related: [b-619b7d]
---

## Problem

Found by the delegate in the spec loop's run 86.

The comment at `saffron/scheduler.py:156-157` lists `_stale_push_state`,
`reconcile`'s `MERGE_ONLY_STATES` and the push guard in `phases/package.py` as
the readers of `STALE_PUSH_STATES`. `SA-0429` added a fourth in `cli._adopt`
(`saffron/cli.py:3309-3310`). `saffron/scheduler.py` belongs to queued
`SA-0438`, so the fix waits for it.

## Done looks like

The comment names every reader, or names none. `SA-0438` merges first.

## Record

- 2026-11-27: filed from the spec loop's run 86.
- 2026-12-01: done by `SA-0463` in the spec loop's run 90, PR #1383.
