---
id: b-b6b5c5
title: "The subnet pool walk reads every refused network create as a held /24, so a refused name walks the whole pool"
status: open
tier: 2
filed: 2026-11-27
specs: []
prs: []
commits: []
cites: [§5.1]
related: [b-7c1c99, b-490c9c]
---

## Problem

Found by the delegate in the spec loop's run 86. No log of the failure is
kept, so this item states what the code does.

`allocate_network` catches every `CellRuntimeError` from `create_network`
and moves to the next /24 (`saffron/cell/runtime.py:426-441`). A create can
be refused for its name as well as for its subnet. PACKAGE removes its gate
network by name first, but ignores that removal's result
(`saffron/phases/package.py:580-584`). So a create refused for the name
reads as a refused /24 on every step of the walk. The walk then names
whatever other network holds each /24 and ends with "every /24 of the
subnet pool is held".

## Done looks like

A create refused for a reason other than its subnet raises as itself on
the first /24. A test fakes a runtime that refuses the name and asserts one
create call and the runtime's own text.

## Record

- 2026-11-27: filed from the spec loop's run 86.
