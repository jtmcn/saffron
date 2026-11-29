---
id: b-5a7610
title: "ADR 7 still says no item covers how gate 0's open pull request check treats a stack's layers"
status: done
closed: 2026-11-28
tier: 3
outside_cell: true
filed: 2026-11-28
specs: []
prs: [1358]
commits: []
cites: [§4.2.1]
related: [b-910cef, b-0127fb]
---

## Problem

Found in the spec loop's run 87, after `SA-0438` (#1348).

ADR 7 lists what it leaves to the specs that build it. One bullet reads
that backlog item 59 exempted a declared chain, and no item covers a
stack's layers (`docs/adr/0007-a-stack-batch-runs-the-spec-dag-and-writes-its-own-follow-ups.md:312-313`).
b-910cef covers them, and `SA-0438` makes the queue exempt a parent's lower
layers. `SA-0162` exempts a batch's recorded layers for a follow-up or a
revision (`saffron/scheduler.py:944-947`). b-0127fb holds the gap left.
`docs/adr/**` is `protected`, so a cell cannot edit it.

## Done looks like

The bullet names b-910cef, `SA-0162` and b-0127fb, or leaves the list.

## Record

- 2026-11-28: filed from the spec loop's run 87.
- 2026-11-28: done in #1358, by hand. The bullet names `SA-0162`, b-910cef and b-0127fb.
