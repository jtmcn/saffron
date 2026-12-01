---
id: b-3e49f0
title: "`saffron finish`'s end review diffs a layer from its task's parent in the ledger, so an unowned layer between them is reviewed as the upper layer's own diff"
status: done
tier: 2
filed: 2026-11-29
closed: 2026-12-01
specs: [SA-0464]
prs: [1360, 1361, 1363, 1382]
commits: []
cites: []
related: [b-f91b7b, b-f10412]
---

## Problem

Found in the spec loop's run 88, in finish 112.

The ledger records `SA-0445` as `SA-0444`'s predecessor. Its pull request
#1361 is based on `saffron/SA-0446`, which #1363 carries. The end review
diffed `SA-0444` from #1360's head. `_layer_candidates` offers a layer only
its predecessor's heads (`saffron/end_review.py:203-212`). So `SA-0444`'s
diff held all of `SA-0446`.

The lenses raised 9 blockers and a concern on that diff. Each charged
`SA-0446`'s `mutants.py`, `cli.py`, prompt and test files to `SA-0444`, as
outside its touches. The three follow-ups the finish drafted came from it.
The finish then printed this line:

```
escalate: SA-0444's pull request targets saffron/SA-0446, not saffron/SA-0445
```

Only `publish_finish` reads a layer's pull request base
(`saffron/finish.py:532-570`). It runs after the end review and the
finishing commit.

## Done looks like

`saffron finish` reads each layer's pull request base before any lens runs.
It diffs the layer from that base, or refuses with the same escalation. A
test drives a stack whose pull request base differs from its ledger
predecessor.

## Record

- 2026-11-29: filed from the spec loop's run 88.
- 2026-12-01: done by `SA-0464` in the spec loop's run 90, PR #1382. The end review reads each layer's pull request base first, and finish 115 graded `SA-0463` from its own base. Both cells died in the cell runtime, so the delegate applied run 1's exported patch by hand. Finish 114's follow-up `SA-0465` is queued.
