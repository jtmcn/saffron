---
id: SA-0455
title: "`saffron adopt` refuses a `REVIEW_INCOMPLETE` task, so a by-hand pull request for it cannot be named as the task's own"
type: feature
priority: 2
depends_on: [SA-0446]
estimated_lines: 196
estimate_measured: true
touches:
  - saffron/cli.py
  - saffron/record/migrate.py
  - tests/test_cli.py
  - tests/test_ledger_fold_task.py
forbidden:
  - DESIGN.md
  - CONTEXT.md
  - CLAUDE.md
  - README.md
  - pyproject.toml
  - uv.lock
  - .saffron/**
  - .claude/**
  - ontology/**
  - tests/ontology/**
  - docs/**
  - images/**
  - harness/**
  - records/**
  - hooks/**
  - saffron/ledger.py
  - saffron/scheduler.py
  - saffron/regate.py
  - saffron/reconcile.py
  - saffron/task.py
  - saffron/batch.py
  - saffron/phases/**
  - saffron/record/contract.py
  - saffron/record/fold.py
  - saffron/record/memory.py
  - saffron/record/refs.py
  - saffron/record/routed.py
  - saffron/gates/**
  - saffron/cell/**
  - saffron/repos/**
  - tests/test_adopt_stack_layer.py
  - tests/test_record_migrate.py
  - tests/test_regate.py
  - tests/test_reconcile.py
  - tests/test_scheduler.py
  - tests/test_task.py
  - tests/test_session.py
  - tests/test_queued_specs.py
budget_usd: 50
max_attempts: 3
max_turns: 170
risk: standard
acceptance:
  - claim: >-
      `saffron adopt` takes a newest task in `REVIEW_INCOMPLETE`. It
      records the pull request's url, then its head as the task's
      `pushed_sha` in no state, and re-gates the task once. The witness
      drives three parent rows, none with a url. One holds a push recorded
      in `REVIEW_INCOMPLETE`, the shape `SA-0438`'s task left. One holds a
      push recorded in an earlier state. One holds no push. Each is first
      adopted on a re-gate that keeps the state: new failures on the
      adopted head, a decline that records nothing, or zero new failures
      on another head. Adopt then exits 0 and prints that it kept
      `REVIEW_INCOMPLETE`. The row's `pushed_in_state` reads `None`. A plain
      `build_queue` scan takes the child. A `stack=True` scan refuses it as
      `depends_on`, naming the parent. `task._resolve_stacked_on` with no
      `gh` raises `_StackingRefused`. Adopted again on the same pull request
      with a fresh head that re-gates green, the task moves to
      `READY_FOR_REVIEW`. Both scans then take the child, the `stack=True`
      scan's `stack_base` names the adopted task and its branch, and the
      resolver fetches that branch.
    witness: tests/test_cli.py::test_adopt_takes_a_review_incomplete_task_and_admits_its_child_only_after_a_green_regate
    wrong_versions:
      - "`REVIEW_INCOMPLETE` stays out of the states adopt takes."
      - "`REVIEW_INCOMPLETE` takes the `READY_FOR_REVIEW` route: adopt records the url, keeps a resolved `pushed_sha`, and skips the re-gate."
      - "Adopt moves a `REVIEW_INCOMPLETE` task to `READY_FOR_REVIEW` before any re-gate."
      - "Adopt records a `REVIEW_INCOMPLETE` head in the `EXHAUSTED` order, so the url's fact trusts the push, because only `REBUTTAL_UNJUDGED` takes the untrusted branch."
      - "Adopt records the untrusted head before the url, so the url's fact trusts it again."
      - "Adopt records the url but not the head for a `REVIEW_INCOMPLETE` task, so the row keeps its old `pushed_sha`, or none."
      - "Adopt records a `REVIEW_INCOMPLETE` head trusted when the row's own push was recorded in `REVIEW_INCOMPLETE`."
      - "Adopt records a `REVIEW_INCOMPLETE` head trusted when the row's only push came in an earlier state."
      - "Adopt records a `REVIEW_INCOMPLETE` head trusted when the row holds no `pushed_sha` yet."
      - "Adopt moves a `REVIEW_INCOMPLETE` task whenever its re-gate names the adopted head, new failures or not."
      - "Adopt moves a `REVIEW_INCOMPLETE` task on a zero-failure re-gate whatever head it names."
      - "Adopt exits 1 when a `REVIEW_INCOMPLETE` task's re-gate declines."
      - "Adopt keeps a `REVIEW_INCOMPLETE` task's state even on a green re-gate of the adopted head."
    covers:
      - set: the parent rows adopt meets
        members:
          - member: "a push recorded in `REVIEW_INCOMPLETE`, no url (the `SA-0438` row)"
            driven_by: "Adopt records a `REVIEW_INCOMPLETE` head trusted when the row's own push was recorded in `REVIEW_INCOMPLETE`."
          - member: "its only push recorded in an earlier state, no url"
            driven_by: "Adopt records a `REVIEW_INCOMPLETE` head trusted when the row's only push came in an earlier state."
          - member: "no push and no url"
            driven_by: "Adopt records a `REVIEW_INCOMPLETE` head trusted when the row holds no `pushed_sha` yet."
      - set: the re-gates that keep the state
        members:
          - member: new failures on the adopted head
            driven_by: "Adopt moves a `REVIEW_INCOMPLETE` task whenever its re-gate names the adopted head, new failures or not."
          - member: a decline that records nothing
            driven_by: "Adopt exits 1 when a `REVIEW_INCOMPLETE` task's re-gate declines."
          - member: zero new failures on another head
            driven_by: "Adopt moves a `REVIEW_INCOMPLETE` task on a zero-failure re-gate whatever head it names."
      - set: the adopts on one pull request
        members:
          - member: the first, with no url carried
            driven_by: tests/test_cli.py::test_adopt_takes_a_review_incomplete_task_and_admits_its_child_only_after_a_green_regate
          - member: a green re-adopt of a fresh head, with the url carried
            driven_by: "Adopt keeps a `REVIEW_INCOMPLETE` task's state even on a green re-gate of the adopted head."
      - set: the readers that refuse or admit the child
        members:
          - member: a plain `build_queue` scan
            driven_by: tests/test_cli.py::test_adopt_takes_a_review_incomplete_task_and_admits_its_child_only_after_a_green_regate
          - member: a `stack=True` `build_queue` scan, with its `stack_base`
            driven_by: tests/test_cli.py::test_adopt_takes_a_review_incomplete_task_and_admits_its_child_only_after_a_green_regate
          - member: "`task._resolve_stacked_on` with no `gh`"
            driven_by: tests/test_cli.py::test_adopt_takes_a_review_incomplete_task_and_admits_its_child_only_after_a_green_regate
    positive_case: >-
      The same witness adopts each task again on a green re-gate and reads
      the child from the same two scans and the same resolver call. Both
      scans take it there and the resolver fetches, so the refusals it
      reads first are readings that admit. The spy on the re-gate asserts
      one call on both adopts, so the kept adopt's call is seen as well.
  - claim: >-
      A `REBUTTAL_UNJUDGED` or `ORPHANED` task still re-gates under adopt as
      `SA-0429` built it, and its child is admitted only after a green
      re-gate.
    witness: tests/test_cli.py::test_adopt_admits_a_rebuttal_unjudged_or_orphaned_tasks_child_only_after_a_green_regate
    preserves: true
  - claim: >-
      `saffron migrate` keeps a `REVIEW_INCOMPLETE` row that adopt kept. The
      witness seeds two such rows the way `_adopt` writes them, the url and
      then the head untrusted. One first pushed in `REVIEW_INCOMPLETE`, the
      `SA-0438` shape, and one in `REVIEWING`. Each row's `task_package`
      fact names `REVIEW_INCOMPLETE`, not a derived `READY_FOR_REVIEW`.
      Folded, each row's state, url, head and branch equal the source
      row's. Its `pushed_in_state` reads `None`, as the source row's does.
      A kept `ORPHANED` control still folds to `pushed_in_state`
      `ORPHANED`.
    witness: tests/test_ledger_fold_task.py::test_migrate_keeps_a_kept_review_incomplete_rows_own_state_and_push_trust
    wrong_versions:
      - "`REVIEW_INCOMPLETE` stays out of `_ADOPT_KEPT_STATES`, and the untrusting push stays `REBUTTAL_UNJUDGED`'s alone."
      - "`REVIEW_INCOMPLETE` joins `_ADOPT_KEPT_STATES`, but the untrusting push stays `REBUTTAL_UNJUDGED`'s alone."
      - "The untrusting push covers the row's `REVIEW_INCOMPLETE` state, but the state stays out of `_ADOPT_KEPT_STATES`, so the package fact derives `READY_FOR_REVIEW`."
      - "The untrusting push covers every kept state, `ORPHANED` included."
      - "A kept `REVIEW_INCOMPLETE` row gets a trusted push after its package fact."
      - "The untrusting push lands before the package fact, so the package fact trusts the head again."
    covers:
      - set: the kept rows migrate meets
        members:
          - member: "`REVIEW_INCOMPLETE`, first pushed in `REVIEW_INCOMPLETE` (the `SA-0438` shape)"
            driven_by: tests/test_ledger_fold_task.py::test_migrate_keeps_a_kept_review_incomplete_rows_own_state_and_push_trust
          - member: "`REVIEW_INCOMPLETE`, first pushed in `REVIEWING`"
            driven_by: tests/test_ledger_fold_task.py::test_migrate_keeps_a_kept_review_incomplete_rows_own_state_and_push_trust
          - member: "`ORPHANED`, the control"
            driven_by: "The untrusting push covers every kept state, `ORPHANED` included."
      - set: the readers
        members:
          - member: the record's `task_package` fact
            driven_by: "The untrusting push covers the row's `REVIEW_INCOMPLETE` state, but the state stays out of `_ADOPT_KEPT_STATES`, so the package fact derives `READY_FOR_REVIEW`."
          - member: the folded row
            driven_by: "`REVIEW_INCOMPLETE` joins `_ADOPT_KEPT_STATES`, but the untrusting push stays `REBUTTAL_UNJUDGED`'s alone."
    positive_case: >-
      The `ORPHANED` control is read through the same fold and the same
      column, and reads `ORPHANED`. So the `None` read on the other two
      rows comes from a read that sees a state.
  - claim: >-
      A kept `REBUTTAL_UNJUDGED` or `ORPHANED` row still migrates with its
      own push trust, as `SA-0441` built it.
    witness: tests/test_ledger_fold_task.py::test_migrate_keeps_a_kept_rebuttal_unjudged_or_orphaned_rows_own_push_trust
    preserves: true
  - claim: >-
      For `EXHAUSTED`, `NOT_IMPLEMENTED` and `MERGE_FAILED`, a green re-gate
      of the adopted head still moves the task to `READY_FOR_REVIEW`, and
      both scans then admit the child on it.
    witness: tests/test_cli.py::test_adopt_moves_a_task_whose_regate_is_green_on_the_adopted_head_to_ready_for_review
    preserves: true
---

## Context

Backlog item **b-4377fa**. `SA-0438`'s task ended `REVIEW_INCOMPLETE` in the
spec loop's session 87. The operator took it by hand as #1348, and
`saffron adopt` could not name that pull request as the task's own.

**Adopt refuses the state before any `gh` call.** `_ADOPTABLE_STATES` holds
`EXHAUSTED`, `MERGE_FAILED`, `NOT_IMPLEMENTED`, `ORPHANED`,
`READY_FOR_REVIEW` and `REBUTTAL_UNJUDGED` (`saffron/cli.py:3172-3181`).
Any other state exits 1 with "which adopt does not take"
(`saffron/cli.py:3263-3267`). `SA-0429` added `ORPHANED` and
`REBUTTAL_UNJUDGED`.

**Every reader past that refusal already treats the state as it treats
`REBUTTAL_UNJUDGED`.** `STALE_PUSH_STATES` holds both
(`saffron/scheduler.py:175`). For a state in it, `_adopt` records the url
first and the head untrusted after it (`saffron/cli.py:3308-3312`). It then
calls `regate.run_regate` (`saffron/cli.py:3317-3325`). A zero-failure
re-gate of the adopted head sets `READY_FOR_REVIEW` and places a stack
layer (`saffron/cli.py:3326-3340`). Any other outcome prints `kept <state>`
and exits 0. The re-gate reads no task state. Its row query selects the
branch, `spec_sha`, `pr_url` and pushed sha (`saffron/regate.py:27-31`).

**What the queue reads.** `REVIEW_INCOMPLETE` is in `DONE_STATES`
(`saffron/scheduler.py:143`), so its spec is not offered again. It is in
`DEPENDENCY_WAITING_STATES` (`saffron/scheduler.py:163`), so a plain scan
admits its child. `_stale_push_state` distrusts a push not recorded in the
row's own state (`saffron/scheduler.py:178-185`). A `stack=True` scan reads
it at `saffron/scheduler.py:1297`, and `task._resolve_stacked_on` at
`saffron/task.py:595-600`. `MERGE_ONLY_STATES` takes in both members of
`STALE_PUSH_STATES` (`saffron/reconcile.py:48`). So a kept row with a url
is asked about on each scan, and a merge moves it to `MERGED`
(`saffron/reconcile.py:178-190`).

The home ledger's row for `SA-0438` is task 486. It is `REVIEW_INCOMPLETE`
with no url, and its push was recorded in `REVIEW_INCOMPLETE`.

## Problem

1. **Take the state.** Add `REVIEW_INCOMPLETE` to `_ADOPTABLE_STATES`
   (`saffron/cli.py:3172-3181`). No other line of `_adopt` changes. The
   untrusted branch at `saffron/cli.py:3310` already reads
   `STALE_PUSH_STATES`. Measured on the prototype: that one added member
   passes the witness, and every other adopt test stays green once item 4
   lands.
2. **Rewrite the comment above `_ADOPTABLE_STATES`**
   (`saffron/cli.py:3170-3171`). It names `REBUTTAL_UNJUDGED` and `ORPHANED`
   as the states that also re-gate, and must name the new one too. The
   `prose` gate holds a comment block to two lines, so keep it at two.
   `_adopt`'s docstring sits at the ten-line limit the `prose` gate holds,
   so put no new words there.
3. **Update the `adopt` help string** (`saffron/cli.py:240-242`). It names
   the five re-gated states at base.
4. **Edit the refusal table** in
   `test_adopt_refuses_with_exit_one_and_writes_nothing`
   (`tests/test_cli.py:4920-4929`). Its `takes` set gains the state, and
   its count of other states falls from 22 to 21. Measured on the
   prototype: without this edit that test fails, because the state it
   seeds as refused now reaches `gh`.
5. **Keep a kept row whole through `saffron migrate`.** `_ADOPT_KEPT_STATES`
   holds `REBUTTAL_UNJUDGED` and `ORPHANED` (`saffron/record/migrate.py:591`).
   Its untrusting `task_push` fact is written for `REBUTTAL_UNJUDGED` alone
   (`saffron/record/migrate.py:627`). Measured on the prototype before this
   item: a kept `REVIEW_INCOMPLETE` row migrated with a `task_package` fact
   naming `READY_FOR_REVIEW`. It folded to `pushed_in_state`
   `READY_FOR_REVIEW`, where the source row holds `None`. `SA-0441` fixed
   that shape for the other two states. Add the state to the set, and write
   the untrusting push for it as for `REBUTTAL_UNJUDGED`. The comment above
   the set says "two states", so reword it within its two lines.
   `_outcome_facts`' docstring names only `REBUTTAL_UNJUDGED` as a row that
   gets the untrusting push (`saffron/record/migrate.py:601-604`). Rewrite
   that sentence to name `REBUTTAL_UNJUDGED` and `REVIEW_INCOMPLETE` both.
   The docstring sits at the ten-line limit, so it stays within ten lines.

## Out of scope

- **`PLAN_REJECTED`.** Backlog item b-bece8b holds the same refusal for that
  state. It names the queue as one route, and adopt as the other.
- **`migrate.py`'s module docstring.** Its lines 4-5 name only
  `REBUTTAL_UNJUDGED` as a pushed row that reads as refused. Backlog item
  b-ce832b owns that text.
- **The stack layer.** `_adopted_stack_layer` reads no task state
  (`saffron/cli.py:3233-3261`). `SA-0429`'s stack-layer witness holds it,
  and no wrong version tells this state apart there.
- **A repeat red adopt, and a fold of what `_adopt` writes.** `SA-0429`
  drove both for its states. This spec's witnesses drive neither for this
  state. Neither path names either
  `STALE_PUSH_STATES` member (`saffron/cli.py:3270-3297`,
  `saffron/ledger.py:1023-1031`).
- **The comment above `STALE_PUSH_STATES`.** It misses `cli._adopt` as a
  reader (backlog item b-69f30d). `saffron/scheduler.py` stays forbidden.
- **`DESIGN.md` and `CONTEXT.md`.** This spec's own commit amends them by
  hand. In `DESIGN.md` that is the §3.3 row and the §5.5 paragraph. In
  `CONTEXT.md` it is the **Adopt** entry and both kept states' entries.
- **`SA-0408`'s refusal.** `SA-0408` kept adopt refusing this state, so a
  row could not push again in it. `SA-0429`'s untrusted head now meets that
  reason, so this spec reverses it.
- **Refusal text after a kept adopt.** Some lines still say such a row
  pushed nothing, or omit adopt as a remedy. They sit in
  `saffron/scheduler.py`, `saffron/task.py` and the loop driver, all
  forbidden, so a backlog item takes them.

## Notes for the agent

**This is an edit to existing code.** The core change adds one member to
a set literal. That literal already spells one member a line, so the code
around it forces the new line's spelling.

**Mutants sit on the ref.** The operator pushes them once this spec
merges, on text the change leaves alone.

**The readers in criterion 1 are narrowed.** Measured on the prototype:
each of criterion 1's thirteen wrong versions fails on an assertion about
the adopt's exit, its output, its re-gate call or the row. Each fails
before the witness reads any scan. No edit inside this spec's `touches`
changes a reader's answer while the row reads right. So the plain scan,
the `stack=True` scan and the resolver are each driven by the witness
alone. They check that the row means what the claim says.

**Write the witness as a new plain `def`.** A test at base cannot be the
declared witness. So do not widen the `scenarios` tuple of
`test_adopt_admits_a_rebuttal_unjudged_or_orphaned_tasks_child_only_after_a_green_regate`
(`tests/test_cli.py:5514`). Reuse its helpers instead: `_write_parent_and_child`
(`tests/test_cli.py:5474`), `_FakeRegate` (`tests/test_cli.py:4754`), and
the `_fetch_parent_head` double that test builds.

**Never let a test reach the real `run_regate`.** Replace
`cli.regate.run_regate` with `_FakeRegate` on every adopt. Its pair outcome
records a re-gate row, and its bare int is the decline shape. Assert its
`calls` on the kept adopt and on the green one.

**Seed the three parent rows the way the ledger writes them.** For the
first, set `REVIEW_INCOMPLETE`, then call `ledger.record_push`. For the
second, call `record_push` in `REVIEWING`, then set `REVIEW_INCOMPLETE`. For
the third, set `REVIEW_INCOMPLETE` and record no push. Give each its own
ledger and checkout, and seed the parent with the `spec_sha` that
`intake.load_spec` returns for its file. A `stack=True` scan reads a pushed
sha only as forty or sixty-four lowercase hex digits, so give each fake
head that shape.

**Seed the migrate witness's rows in `_adopt`'s own order.** For a
`REVIEW_INCOMPLETE` row, call `adopt_pull_request`, then `record_push` with
`trusted=False`. `_seeded_kept_adopt` (`tests/test_ledger_fold_task.py:1556`)
takes the other order for any state but `REBUTTAL_UNJUDGED`, so it cannot
seed this row as it stands. Open the source as a plain `Ledger`, the shape
`migrate` reads.

**Pair each row with its own kept re-gate.** The first adopt of the first
row is red on the adopted head. The second row's is a decline, and the
third row's is zero failures on another head. Measured on the prototype:
each of the three wrong versions on push shapes fails on one row alone.
So does each of the three on kept re-gates. Read each refusal's kind and
the parent id it names, never its full text.
