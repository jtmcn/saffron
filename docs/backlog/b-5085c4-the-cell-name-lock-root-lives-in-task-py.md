---
id: b-5085c4
title: "`CELL_NAME_LOCK_ROOT` lives in `saffron/task.py`, so three other callers import `task` for the lock module's own path"
status: done
closed: 2026-11-28
tier: 3
filed: 2026-11-28
specs: []
prs: [1359]
commits: []
cites: [§5.1]
related: [b-d9ed45, b-e93bf0]
---

## Problem

Found by the Standards seat on #1342 (`SA-0442`), in the spec loop's
run 87.

`CELL_NAME_LOCK_ROOT` is defined in `saffron/task.py:634`.
`saffron/cell_name_lock.py` owns the lock and takes its root as an
argument. `regate`, qualification and the end review's layer cell each
read the root as `task_module.CELL_NAME_LOCK_ROOT`
(`saffron/regate.py:230`, `saffron/qualify.py:237`,
`saffron/end_review.py:790`). The autouse fixture patches it on `task`
too (`tests/conftest.py:141`).

## Done looks like

The root is defined in `saffron/cell_name_lock.py`, and every caller and
the fixture read it there.

## Record

- 2026-11-28: filed from the spec loop's run 87.
- 2026-11-28: done in #1359, by hand. The root lives in
  `saffron/cell_name_lock.py`, and every caller and the fixture read it there.
