---
id: b-f91b7b
title: A restack that pushes a branch containing a child's head, while the child's pull request is based on that branch, makes GitHub mark the child merged and delete its head
status: open
tier: 2
filed: 2026-11-29
outside_cell: true
specs: []
prs: [1362, 1363]
commits: []
cites: []
related: [b-f10412, b-3a79a0]
---

## Problem

Found in the spec loop's run 88.

#1362 (`SA-0446`) was based on `saffron/SA-0444`. The restack put `SA-0444`
above `SA-0446`. One leased push then moved `saffron/SA-0444` to a commit
that held all of `SA-0446`. GitHub read #1362's base as holding its whole
head. It closed #1362 as merged into `saffron/SA-0444` and deleted
`saffron/SA-0446`. The PR events read `closed`, `base_ref_force_pushed` and
`head_ref_deleted`, all at 2026-11-29T19:02.

The delegate restored the branch and opened #1363 for the same layer.
Nothing reached `main`. The driver's `rebase` prints one push of every
layer (`.claude/skills/run-saffron-spec-loop/driver.py:1029-1031`). It never
moves a pull request's base first. `stack` links the bases only after that
push.

## Done looks like

`driver.py rebase` and `stack` retarget each pull request's base before the
push that reorders its branches. Or they refuse an order that puts a child's
head inside the branch its open pull request is based on. A test drives a
reordered three-layer stack and reads each base before the push.

## Record

- 2026-11-29: filed from the spec loop's run 88.
