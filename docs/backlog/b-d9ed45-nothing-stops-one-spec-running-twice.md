---
id: b-d9ed45
title: Nothing stops one spec running in two cells at once, and the second removes the first one's container and volumes
status: done
closed: 2026-11-28
tier: 2
filed: 2026-10-11
specs: [SA-0422, SA-0442]
prs: [1090, 1299, 1342]
commits: []
cites: [§5.1]
related: [b-ca3bc6, b-a714d2]
---

## Problem

Found 2026-10-11 while listing what blocks two cells on one host.

A cell's container and volumes are named from the spec id alone:
`saffron-cell-<SPEC>`, `saffron-wt-<SPEC>` and `saffron-st-<SPEC>`
(`saffron/cell/session.py:1899-1901`). The critic and gate cells follow the
same rule. Each create is preceded by a remove of the same name, so a run
killed by SIGKILL cannot block the next one.

That pre-clean cannot tell a leftover from a live cell. Two `saffron cell`
runs of one spec, or a batch beside a by-hand cell, end with the second run
removing the first run's container mid-task. How the first run then ends is
not measured.

The batch directory is keyed by spec too (`saffron/task.py`), so both runs
append to one `events.jsonl`.

## Done looks like

A second run of a spec that is already running is refused before any
container is touched, naming the run that holds it. A leftover from a dead
run is still cleaned up. A test holds the claim for one spec and asserts a
second start refuses.

## Record

- 2026-10-11: filed from the parallel-cells survey, beside b-ca3bc6.
- 2026-11-10: partial. `SA-0352` (#1090) takes one lock per `--home` before
  `cell` or `batch`. So a second run of a spec on the same home refuses before
  any container is touched, naming the holder. Two homes on one host still
  share the runtime's container names, and nothing refuses that case.
- 2026-11-21: `SA-0422` queued for the half left. `run_task` takes one
  lock per spec id that every home shares, and refuses a task another
  process holds. `regate`, the qualifying step, the end review's layer cell
  and the probe networks still pre-clean spec-keyed names with no lock.
- 2026-11-22: `SA-0422` (#1299) landed. `run_task` refuses a spec id
  another process holds on any home. The callers its spec left out still
  pre-clean with no lock, so the item stays partial.
- 2026-11-27: `SA-0442` queued for the callers left. `regate`,
  qualification, the end review's layer cell and `saffron package`'s probe
  network each take the spec id's lock before their first runtime call. A
  runtime check for a live container was weighed and set aside: a SIGKILLed
  holder's container still lists as `running` (measured, apple/container
  1.7.1).
- 2026-11-28: done in #1342 (`SA-0442`), from the spec loop's run 87.
  `regate`, qualification, the end review's layer cell and `saffron
  package` each take the spec id's lock before their first runtime call.
  Two names stay unlocked across homes, by that spec's Out of scope:
  `saffron-regate-probe-<task id>` and `saffron-pkg-<label>-<sha>`.
  b-e93bf0 holds the stack batch's abort count.
