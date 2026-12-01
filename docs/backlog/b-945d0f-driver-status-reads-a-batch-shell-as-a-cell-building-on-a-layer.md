---
id: b-945d0f
title: "`driver.py status` reads a batch's shell as a cell building on a layer, and warns to hold a push it need not"
status: open
tier: 3
filed: 2026-12-01
specs: []
prs: [1382]
commits: []
cites: []
related: [b-3a79a0]
---

## Problem

Found in the spec loop's run 90.

Batch 115 ran `SA-0463`, cut from the default branch. `driver.py status`
printed "hold any push to saffron/SA-0462 (#1381): SA-0464 runs on its
packaged head". It named the delegate's zsh process running batch 115.
No cell built on `saffron/SA-0462` at the time.

## Done looks like

The hold warning names a layer only when a live cell's base is that
layer's branch, read from the cell's own task row.

## Record

- 2026-12-01: filed from the spec loop's run 90.
