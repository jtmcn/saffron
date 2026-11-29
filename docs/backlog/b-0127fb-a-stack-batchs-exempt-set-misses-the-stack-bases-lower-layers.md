---
id: b-0127fb
title: "A stack batch's exempt set reads the stack base's `depends_on` chain alone, so a revised spec or a follow-up still refuses on the base's lower layers"
status: open
tier: 2
filed: 2026-11-27
specs: []
prs: []
commits: []
cites: [§4.2.1]
related: [b-910cef, b-e39286]
---

## Problem

Found in `SA-0438`'s spec chain, in the spec loop's run 86.

`_resolve_stack_base` builds `StackBase.chain_branches` from the `depends_on`
walk alone (`saffron/scheduler.py:1262-1267`). A stack batch seeds its exempt
set from it (`saffron/batch.py:614-621`). One check reads that set to refuse a
revised spec of the order again. Another reads it to refuse a follow-up.
`SA-0438` makes the queue exempt the layers below a parent, but forbids
`saffron/batch.py`. So both checks keep the gap beside the stack base's lower
layers.

## Done looks like

A stack batch's exempt set holds the layers below the stack base, as the
queue's own exemption does after `SA-0438`. A test revises a spec and drafts
a follow-up that each overlap a lower layer, and neither is refused.

## Record

- 2026-11-27: filed from the spec loop's run 86.
- 2026-11-28: found again in the spec loop's run 87, by a review seat on
  #1348 (`SA-0438`). `chain_branches` (`saffron/scheduler.py:1265-1267`)
  seeds the exempt set (`saffron/batch.py:614-620`), so a follow-up keeps
  the gap #1348 closed for the queue.
