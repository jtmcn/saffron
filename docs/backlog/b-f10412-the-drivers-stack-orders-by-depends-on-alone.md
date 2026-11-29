---
id: b-f10412
title: "The loop driver's `stack` orders layers by `depends_on` alone, so it misreads a stack batch's chain"
status: partial
tier: 2
filed: 2026-10-09
outside_cell: true
specs: []
prs: [780, 788, 790, 1067]
commits: []
cites: []
related: [b-2247dd, b-883f74]
---

## Problem

Found in the spec loop's run 32, linking stack #791.

A stack batch cuts every layer from its predecessor's head, whatever
`depends_on` says. `_stack_order` in
`.claude/skills/run-saffron-spec-loop/driver.py:538-591` sorts layers by
`depends_on` alone. So it put siblings in an order the branches do not hold.
It printed that #788's diff is unaffected, which is false when a layer is
built on its predecessor.

It also keeps only rows it reads as reviewable, with a pull request in the
ledger. #780 (`SA-0233`, hand-packaged after a PACKAGE seed failure) and #790
(`SA-0255`, finished by hand) have none. So `stack` left both out. The
delegate wrote a script to rebase the real chain and to put #780 on top.

## Done looks like

`stack` reads the order a stack batch built, from its predecessor heads, and
prints no claim about a diff it did not measure. A layer the delegate packaged
by hand can be named on the command line. A test drives a three-layer stack
batch whose `depends_on` names none of its predecessors.

## Record

- 2026-10-09: filed from the spec loop's run 32.
- 2026-10-12: recurred in the spec loop's run 35. Batch 24 stacked
  `SA-0261` below `SA-0264`, against the snapshot's order. `size` then
  measured three layers against a child and read 0. It counted three
  others' parents into them. Its dry run linked the eight PRs out of order
  and was not executed. The operator marked them ready with `gh pr ready` on the
  batch's own bases.
- 2026-11-07: marked by hand in grooming. The work is in the spec loop's driver under
  `.claude/`, and `SA-0279` refuses any spec that touches that path.
- 2026-11-08: partial by hand in #1067. `stack` orders a batch's layers by the predecessor the ledger records. A hand-packaged layer has no ledger pull request, so `stack` still leaves it out, and naming one on the command line is not built.
- 2026-11-09: recurred in the spec loop's run 56. Batch 73 cut `SA-0353` and `SA-0354` both from `SA-0355`, and the delegate chained `SA-0354` onto `SA-0353`. `stack` put #1098 below #1099, and `size` measured `SA-0353` against its own head (0 tokens). The delegate linked the stack by hand.
- 2026-11-29: recurred in the spec loop's run 88. `rebase` and `stack` read the order file. The operator took `SA-0446` by hand and adopted it after the batch. So `rebase` left it out, and `stack` placed it from its stale #1362. The restack that followed closed #1362 (b-f91b7b).
