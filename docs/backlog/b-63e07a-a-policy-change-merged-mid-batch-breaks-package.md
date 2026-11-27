---
id: b-63e07a
title: "A `policy.yaml` change merged while a batch runs breaks PACKAGE, since the batch reads new policy with its old loader"
status: open
tier: 2
filed: 2026-11-27
specs: []
prs: []
commits: []
cites: [§2.1, §5.7]
related: [b-8d3de1, b-7fa522]
---

## Problem

Found in the spec loop's run 86. Batch 107 started at 15:55 UTC on
2026-11-24. At 17:11 UTC #1319 merged `SA-0431`'s spec, which added
`witness.assertion` to `.saffron/policy.yaml`. The loader that reads that key
landed only with #1336. `SA-0430`'s cell went green at 17:54 UTC. PACKAGE
then failed, and the batch ended `INFRASTRUCTURE`. The delegate traced it to
the new key and packaged `SA-0430` as #1320 by hand. The raise text is in
no file the run kept.

## Done looks like

A batch reads policy at the ref it validates with a loader that accepts
that ref's policy, or pins the policy it started with. A test merges a
policy key the running loader does not know and packages a task.

## Record

- 2026-11-27: filed from the spec loop's run 86.
