---
id: b-e80c4d
title: "`saffron adopt` cannot take a task `reconcile` left at `APPROVED` or `CHANGES_REQUESTED` after a merge off the default branch"
status: open
tier: 2
filed: 2026-12-01
specs: []
prs: [1381]
commits: []
cites: [§6.1]
related: [b-72892c]
---

## Problem

Found in the spec loop's run 90.

`SA-0462` (#1381) leaves a row whose pull request merged off the default
branch in its state, and names it. A row left at `APPROVED` or
`CHANGES_REQUESTED` is not in `_ADOPTABLE_STATES`. So `saffron adopt`
cannot move it to the pull request now carrying its layer. The spec named
this in its Out of scope, and `DESIGN.md` §6.1 says adopt moves only a row
in a state it takes.

## Done looks like

A row `reconcile` left off the default branch can be adopted whatever its
pending state, or `reconcile` names the remedy it needs.

## Record

- 2026-12-01: filed from the spec loop's run 90.
