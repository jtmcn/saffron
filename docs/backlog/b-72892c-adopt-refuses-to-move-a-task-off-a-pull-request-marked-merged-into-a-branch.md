---
id: b-72892c
title: "`saffron adopt` refuses to move a task off a pull request GitHub marked merged into a non-default branch, and `reconcile` can read that task as merged"
status: done
tier: 2
filed: 2026-11-29
closed: 2026-12-01
specs: [SA-0462]
prs: [1362, 1363, 1381]
commits: []
cites: [§5.7]
related: [b-a7e5f3, b-bad3b0, b-f91b7b]
---

## Problem

Found in the spec loop's run 88.

A restack made GitHub close #1362 (`SA-0446`) as merged into
`saffron/SA-0444` (b-f91b7b). The same layer then opened as #1363.
`saffron adopt SA-0446 1363` refused it with this line:

```
SA-0446's newest task already carries https://github.com/jtmcn/saffron/pull/1362, not https://github.com/jtmcn/saffron/pull/1363
```

Task 500 still names #1362. #1363 runs unadopted, as `SA-0438`'s #1348 did
in run 87. No command moves a task to the pull request that now carries its
layer.

`reconcile` asks `gh` for a pull request's `state` and never its base
(`saffron/reconcile.py:121-124`). A `MERGED` answer moves the task to
`MERGED` (`saffron/reconcile.py:142-143`). So task 500 reads as merged once
`reconcile` asks about #1362, though nothing reached `main`. That half is
read from the code, not measured.

## Done looks like

`saffron adopt` moves a task off a pull request that GitHub merged into a
branch other than the default branch. `reconcile` leaves a task whose pull
request merged into such a branch out of `MERGED`. Each has a test.

## Record

- 2026-11-29: filed from the spec loop's run 88.
- 2026-12-01: done by `SA-0462` in the spec loop's run 90, PR #1381. `reconcile` moves a merged task only when the default branch holds its merge commit, and `saffron adopt` moves a task off a carried pull request merged off the default branch. The cell ended `REBUTTAL_UNJUDGED` after its REBUT agent crashed, so the delegate finished it by hand.
