---
id: b-f582ee
title: A transient seed failure after green records `ORPHANED`, and nothing resumes the green patch
status: partial
tier: 1
filed: 2026-09-30
specs: [SA-0161, SA-0232, SA-0369, SA-0380, SA-0425]
prs: [779, 1178, 1179, 1180, 1315]
commits: []
cites: [§5.1]
related: [b-8170eb, 45]
---

## Problem

Found in the spec loop's run 23, 2026-09-30.

`SA-0161`'s first cell went green on attempt 2 at $14.63. The host then
seeded a fresh gate cell from the mirror (`saffron/cell/session.py:1279`,
`worktree.prepare_worktree`). The seed failed:

```
remote: error: unable to open loose object ccda5c08...: Permission denied
fatal: git upload-pack: aborting due to possible repository corruption on the remote side.
```

`saffron cell` raised `CellRuntimeError` and exited 2. The ledger recorded
`ORPHANED` with no pull request. The patch survived only as
`~/.saffron/batches/v0/SA-0161/patch.diff`, which no command resumes from.

Minutes later the same object read cleanly from a container over the same
read-only bind mount. The failure was transient, and its cause is unknown.
The re-run paid for the whole cell again, $20.30.

## Done looks like

A seed failure in a post-IMPLEMENT cell is retried once before it ends the
task. A task that still ends there keeps its green patch where a later
command can package it, and says which command does.

## Record

- 2026-09-30: filed from the spec loop's run 23.
- 2026-10-05: run 28 saw the same refusal while a cell seeded its
  worktree, on `f61da02f`. A retry worked (b-6ac0cd).
- 2026-10-09: `SA-0232` (#779) landed in the spec loop's run 32. A seed whose
  fetch fails is retried once on a cleared volume after a pause. Resuming an
  `ORPHANED` task's green patch is still open.
- 2026-10-09: recurred in run 32 on the mirror's loose object 6c8cc03b. It
  failed `SA-0233`'s PACKAGE seed and `SA-0251`'s first seed. `git repack -d`
  and moving the mirror aside cleared it again.
- 2026-11-10: a new shape in the spec loop's run 59. `SA-0362` went green and
  finished REBUT. Then the cell runtime failed to start any process in its
  container ("no PID data from sync pipe"). The patch export ran inside that
  container, so no `patch.diff` was written and the task ended `ORPHANED` at
  $31.46 of $32. `saffron adopt` refuses an `ORPHANED` task, so the hand
  rebuild (#1127) is no task's pull request.
- 2026-11-10: a second loss in the spec loop's run 60. `SA-0365`'s second
  repair chased the clock flake #1112 fixes and looped the suite. Then its
  agent died with exit -6, and the cell runtime failed with "no PID data from
  sync pipe". No patch was exported, and the task reads `ORPHANED` at $49.80
  of $60. #1137 is a hand rebuild.
- 2026-11-11: a third cell, in the spec loop's run 61. `SA-0368` went green
  on attempt 2. REBUT's agent then died with exit -6 before any result event,
  so no blocker was answered and the task reads `EXHAUSTED` at $39.92 of $52.
  The patch was exported, and PACKAGE opened #1145. A runtime death read as
  `EXHAUSTED` is an `error` charged to the task.
- 2026-11-11: `SA-0369` (#1150) landed in the spec loop's run 62. A cell
  the runtime cannot exec in now has its container removed, and its patch is
  read from the worktree volume by a read-only container. Resuming an
  `ORPHANED` task's patch is still open, and so is a runtime death read as
  `EXHAUSTED`.
- 2026-11-13: `SA-0380` (#1178) landed in the spec loop's run 66, with its
  follow-ups `SA-0382` (#1179) and `SA-0383` (#1180). `saffron package`
  now packages an `ORPHANED` task whose cell went green and reviewed clean,
  and `run_task` names that command. A runtime death read as `EXHAUSTED` is
  still open.
- 2026-11-23: batch 104 orphaned `SA-0423` twice. Each time the container refused an exec after REBUT ("no PID data from sync pipe"), and the runtime kept no logs. The proxy and two networks outlived teardown. The operator took the patch by hand as #1305.
- 2026-11-24: `SA-0425` (#1315) landed by hand in the spec loop's run 85. A REBUT death without the budget signal now ends `REBUTTAL_UNJUDGED`, never `EXHAUSTED`. Batch 106 then orphaned `SA-0425` on the same container fault, the third after REBUT. In `SA-0423` and `SA-0425` the REBUT agent ran the whole suite in the cell right before the fault (`timeout 400 uv run pytest -q`). The retry and the fault's cause stay open.
- 2026-12-01: recurred in the spec loop's run 90. `SA-0464`'s first cell went green and through REBUT, then the cell runtime failed in teardown. The batch started the task again from scratch, which crashed in its first repair, for $91.95 of $55. The delegate applied the first run's exported patch by hand (#1382).
