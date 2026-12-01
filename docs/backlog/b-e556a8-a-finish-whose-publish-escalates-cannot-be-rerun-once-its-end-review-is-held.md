---
id: b-e556a8
title: "A finish whose publish escalates cannot be rerun once its end review is held"
status: open
tier: 2
filed: 2026-12-01
specs: [SA-0467]
prs: [1382, 1384]
commits: []
cites: [§5.7]
related: [b-4a9207, b-3e49f0]
---

## Problem

Found in the spec loop's run 90.

Finish 114 ran its end review for $14.66, drafted follow-up `SA-0465` and
committed its finishing layer. `publish_finish` then escalated: "SA-0464's
pull request targets main, not saffron/SA-0462". The delegate retargeted
#1382 and ran `saffron finish 114` again. It refused: "batch 114 already
holds an end review". The delegate pushed the finishing layer by hand as
#1384 and wrote no `record_stack_finish` fact.

The skill's step 2 never says to retarget each layer's pull request to its
ledger predecessor before the finish. PACKAGE opens a stacked layer's pull
request on its predecessor's branch, and on the default branch only once
that predecessor is merged (`saffron/phases/package.py:744-774`). #1382
and #1383 targeted `main` because they were opened by hand.

## Done looks like

`saffron finish` resumes at publish when the batch holds an end review and
no finishing push. Or the finish retargets each layer itself, the way
`driver.py stack` does, before it checks the bases.

## Record

- 2026-12-01: filed from the spec loop's run 90.
