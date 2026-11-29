---
id: b-e93bf0
title: "Once `SA-0442` lands, a held lock in a stack batch's spec review counts as an abort, and `saffron review` names no holder"
status: open
tier: 2
filed: 2026-11-27
specs: []
prs: []
commits: []
cites: [§4.2]
related: [b-d9ed45]
---

## Problem

Found in `SA-0442`'s spec chain, in the spec loop's run 86. The spec's own
Out of scope traces both from the code, unmeasured.

`SA-0442` takes the spec id's lock in `layer_cell` and lets `LockHeld` raise.
In a stack batch's spec review, the batch then records an `error` round,
`GATE_ERROR` and a miss, and raises (`saffron/batch.py:773-787`). `_drive`
counts the raise as an abort (`saffron/batch.py:326-342`). Two in a row stop
the batch `INFRASTRUCTURE`. A `Refused` from `run_task` leaves that count
alone. The revision's layer cell lands the same way.

`saffron review` turns the raise into a lens error on every lens, prints
`0 blocker(s)` and exits 2. The holder appears only in the review file.

## Done looks like

A held lock in a stack batch's spec review or revision counts as a
refusal, not an abort. `saffron review` prints the holder on a held lock.
A test holds the lock and runs each path.

## Record

- 2026-11-27: filed from the spec loop's run 86.
