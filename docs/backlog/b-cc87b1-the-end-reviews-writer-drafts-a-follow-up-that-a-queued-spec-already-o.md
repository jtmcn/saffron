---
id: b-cc87b1
title: The end review's writer drafts a follow-up that a queued spec already owns, and leaves its origin item's `specs:` stale
status: partial
tier: 2
filed: 2026-10-23
specs: [SA-0440]
prs: [939, 1341]
commits: []
cites: [§4.2.1]
related: [b-703e64, b-fe82d9, b-589cf6]
---

## Problem

Found in the spec loop's run 46, in batch 47.

Batch 47's end review filed the in-cell critic's concern at
`saffron/finish.py:259` as a follow-up. The finding's own claim said queued
`SA-0306` owned the fix. The writer still drafted `SA-0310` for $1.11, which
restates `SA-0306`'s criterion. The draft did not add `SA-0310` to
`b-8a0c9a`'s `specs:` list.

The finish committed the draft and escalated on "13 new failures". A local
run of that commit found one, the records test for that `specs:` list. Task
336 was then left `ORPHANED`.

## Done looks like

Qualification drops a finding whose claim names a queued spec as its owner.
A drafted follow-up updates its origin item's `specs:` list in the same
commit.

## Record

- 2026-10-23: filed from the spec loop's run 46.
- 2026-11-28: partial in #1341 (`SA-0440`), from the spec loop's run 87.
  Qualification pools a finding whose claim names an unretired spec that
  touches its file. Left: a drafted follow-up still leaves its origin item's
  `specs:` list stale, since core cannot write this repo's backlog.
- 2026-11-29: a second gap from the spec loop's run 88. Finish 112's follow-ups `SA-0457` and `SA-0458` came from b-216235, which run 88 closed. `tests/records` refuses a done item whose `specs:` names a queued spec. So the origin item records them only in its `## Record`.
