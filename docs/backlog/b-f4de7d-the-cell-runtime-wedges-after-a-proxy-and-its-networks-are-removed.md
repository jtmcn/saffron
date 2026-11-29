---
id: b-f4de7d
title: "The cell runtime wedges after a proxy and its networks are removed, and only a host reboot recovers it"
status: open
outside_cell: true
tier: 2
filed: 2026-11-27
specs: []
prs: []
commits: []
cites: [§5.1]
related: [b-7c1c99, b-490c9c]
---

## Problem

Found in the spec loop's run 86. Batches 108 and 109 each ended
`INFRASTRUCTURE` within six minutes at $0. After a proxy and its networks
were removed, a second `network create --internal` hung on the apple
container runtime. The delegate reports that a host reboot was the only
recovery, and batch 110 ran two days later.

b-7c1c99 bounds a hung create and names the /24. It holds no recovery step,
so the operator found one by hand.

## Done looks like

`docs/HOST-HARDENING.md` names the wedge and its recovery, or a recovery
short of a reboot is measured and named there. A batch whose network create
hangs says which recovery to run.

## Record

- 2026-11-27: filed from the spec loop's run 86.
