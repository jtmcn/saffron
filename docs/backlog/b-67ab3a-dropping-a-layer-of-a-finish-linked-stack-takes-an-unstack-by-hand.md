---
id: b-67ab3a
title: A finish links its stack on GitHub, which then refuses a base change, so dropping one layer takes an unstack and a relink by hand
status: partial
tier: 3
filed: 2026-11-30
outside_cell: true
specs: []
prs: [1371, 1372, 1373]
commits: []
cites: []
related: [b-f91b7b]
---

## Problem

Found in the spec loop's run 89.

Finish 113 ended with `finish: linked 7 pull requests`, as GitHub stack
#1374. The operator then dropped `SA-0460` (#1371), the layer under
`SA-0461` (#1372). Retargeting #1372 onto `saffron/SA-0458` failed: "Cannot
change the base branch because the pull request is part of a stack."

The delegate found the stack's number in the pull request's `stack` field
from the REST API. It ran `gh stack unstack 1374`, retargeted #1372, closed
#1371, rebuilt both upper layers and pushed each with a lease. `gh stack
checkout 1372` also switched the main checkout to `saffron/SA-0461`. The
driver has no step for removing a layer. `driver.py stack --top 1375` then
listed the dropped #1371 and left out the finishing layer #1373, so the
stack was linked by hand.

## Done looks like

`driver.py` takes a dropped layer out of a linked stack. It unstacks, moves
each base, rebuilds and pushes the layers above, and relinks, in that order.
A test drives a four-layer stack with its second layer dropped.

## Record

- 2026-11-30: filed from the spec loop's run 89.
- 2026-11-30: partial. `driver.py stack` now leaves a dropped spec out and takes `--top` more than once, so a finish's layer links above the stack. Unstacking, moving bases and rebuilding the layers above a dropped one stay by hand.
