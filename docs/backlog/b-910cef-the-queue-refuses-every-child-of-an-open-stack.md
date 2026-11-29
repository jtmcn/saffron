---
id: b-910cef
title: "The queue's open pull request refusal blocks every child of an open stack, so a second batch cannot run"
status: done
closed: 2026-11-28
tier: 2
filed: 2026-10-09
specs: [SA-0438]
prs: [780, 1348]
commits: []
cites: [§4.2.1]
related: [b-e0e1cf, b-883f74, b-0bd8c9]
---

## Problem

Found in the spec loop's run 32.

`SA-0233`'s PACKAGE seed failed, and batch 20 refused nine specs that
reached it. The operator asked for a second batch over those nine and
`SA-0251`. The queue refused all ten against the stack's own open pull
requests. A plain queue admitted only `SA-0235` and `SA-0251`, and
`--stack` admitted none.

`open_pr_refusal` exempts only the candidate's ancestor branches by
`depends_on` (`saffron/scheduler.py:688-713`). A stack batch cuts every
layer from its predecessor, so each later spec's tree holds every layer's
changes. Its `touches` overlap pull requests it does not name as parents.
The ten specs moved to the next loop.

## Done looks like

A batch can run specs whose parents sit in an open stack. The exemption reads
the stack's recorded chain, not `depends_on` alone. A test queues a child of
an open three-layer stack whose `touches` overlap the bottom layer.

## Record

- 2026-10-09: filed from the spec loop's run 32.
- 2026-11-07: recurred in the spec loop's run 50, filed then as b-0bd8c9.
  A `--stack` batch refused `SA-0327` for overlapping #990, the top layer of
  an open stack it would be cut from. The operator merged the stack first.
  b-0bd8c9 closed in grooming as a second sighting of this item.
- 2026-11-28: done in #1348 (`SA-0438`), from the spec loop's run 87. The
  queue exempts a parent's lower layers by its recorded stack chain. The
  stack batch's own exempt set keeps the gap, which b-0127fb holds.
