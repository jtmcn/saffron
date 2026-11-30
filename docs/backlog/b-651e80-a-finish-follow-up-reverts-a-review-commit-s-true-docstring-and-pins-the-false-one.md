---
id: b-651e80
title: A finish's follow-up reverts a review commit's correction of a docstring that its spec made false, then pins the false text in a test
status: open
tier: 2
filed: 2026-11-30
specs: []
prs: [1368, 1371]
commits: []
cites: [§5.7]
related: [b-cc87b1, b-4a9207]
---

## Problem

Found in the spec loop's run 89.

`SA-0457` (#1368) made `review_lines` refuse an inline mutant. The
`attach_mutants_at` docstring still said only `run_task` refuses one. The
Standards seat on #1368 found the stale line. The delegate's review commit
`7bed9e4e` named all three readers that refuse one.

`SA-0457`'s spec said of `attach_mutants_at` that it "reads it, and does not
edit it". Finish 113's end review read the review commit's edit as a breach
of that line and filed a blocker. The finish then drafted `SA-0460`. It put
the false sentence back and added a test that pins the whole docstring word
for word. Its cell went green as #1371, at $7.32 of $8.

The operator dropped `SA-0460`. #1371 was closed, and `SA-0461` and the
finishing layer were restacked onto `SA-0458`.

## Done looks like

The end review reads a spec's "does not edit" line as scope for the cell. A
review commit that keeps the code's own text true is not a breach of it. A
follow-up whose diff makes a docstring disagree with the code it describes is
refused before its cell.

## Record

- 2026-11-30: filed from the spec loop's run 89.
