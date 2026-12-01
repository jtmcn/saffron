---
id: b-10db37
title: "After a kept adopt, a stale row's refusal says its latest run pushed nothing, and no remedy names `saffron adopt`"
status: done
tier: 3
filed: 2026-11-29
closed: 2026-12-01
specs: [SA-0463]
prs: [1383]
commits: []
cites: []
related: [b-619b7d, b-4377fa, b-bad3b0]
---

## Problem

Found in the spec loop's run 88.

`saffron adopt` keeps a `STALE_PUSH_STATES` task's state when its re-gate is
red. It then records the adopted head as an untrusted push
(`saffron/cli.py:3331-3333`). That push sets `pushed_in_state` to `NULL`
(`saffron/ledger.py:1026-1031`). So `_stale_push_state` reads the row as
stale, and every refusal it drives says the task pushed nothing.

- `saffron/scheduler.py:1298-1300`: "{dep}'s newest waiting task is {state}
  and its latest run pushed nothing".
- `saffron/task.py:598-600`: "{parent_id} is {state} and its latest run
  pushed nothing".
- `saffron/scheduler.py:1269`: the remedy that refusal ends on is "merge it,
  or rerun it". It omits `saffron adopt`.

The row holds the adopted pull request and its head, so "pushed nothing" is
false. The loop's own guidance omits adopt too. `_HALT_GUIDANCE`
(`.claude/skills/run-saffron-spec-loop/driver.py:1501-1512`) offers a re-run,
a by-hand branch or a drop. So does `.claude/skills/run-saffron-spec-loop/GOTCHAS.md:66-72`.

## Done looks like

Each refusal above says the latest push was adopted and is untrusted, once
an adopt kept the state. Each remedy names `saffron adopt` after a fix that
turns the re-gate green. The driver's halt guidance and `GOTCHAS.md` name it
too. A test pins each refusal's text after a kept adopt.

## Record

- 2026-11-29: filed from the spec loop's run 88.
- 2026-12-01: done by `SA-0463` in the spec loop's run 90, PR #1383. The multi-parent refusal still says the parent pushed nothing, filed as its own item.
