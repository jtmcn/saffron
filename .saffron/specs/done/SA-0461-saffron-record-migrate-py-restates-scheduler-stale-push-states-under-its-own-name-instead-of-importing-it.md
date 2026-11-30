---
id: SA-0461
title: "`saffron/record/migrate.py` restates `scheduler.STALE_PUSH_STATES` under its own name instead of importing it"
type: bug
priority: 3
estimated_lines: 29
estimate_measured: true
touches:
  - saffron/record/migrate.py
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
  - saffron/scheduler.py
  - saffron/cli.py
  - saffron/ledger.py
  - saffron/task.py
  - saffron/regate.py
  - saffron/reconcile.py
  - saffron/repos/mirror.py
  - saffron/record/contract.py
  - saffron/record/fold.py
  - saffron/record/memory.py
  - saffron/record/refs.py
  - saffron/record/routed.py
  - saffron/gates/**
  - saffron/cell/**
  - tests/test_cli.py
  - tests/test_follow_up.py
  - tests/test_spec_citations.py
  - tests/test_spec_review_mutants.py
  - tests/test_record_migrate.py
  - tests/test_scheduler.py
  - tests/test_task.py
budget_usd: 20
max_attempts: 3
max_turns: 70
risk: standard
acceptance:
  - claim: >-
      `saffron/record/migrate.py`'s `_outcome_facts` decides which kept
      `saffron adopt` states get an untrusting `task_push` fact by reading
      `saffron.scheduler.STALE_PUSH_STATES` itself, imported alongside
      `RefsRecord` at the top of the module, rather than by reading a
      second, independently spelled frozenset of its own. `migrate` carries
      no name called `_ADOPT_UNTRUSTED_PUSH_STATES` any more.
      `migrate.STALE_PUSH_STATES` is the exact object
      `scheduler.STALE_PUSH_STATES` is, the one `cli.py` already imports at
      its own `saffron/cli.py:71` and reads at `_adopt`'s
      `if state in STALE_PUSH_STATES:` (`saffron/cli.py:3332`), and the one
      `scheduler.py`'s own comment above the constant
      (`saffron/scheduler.py:173-174`) already names three readers of.
    witness: tests/test_ledger_fold_task.py::test_migrate_reads_the_untrusted_push_states_rather_than_restating_them
    wrong_versions:
      - "`saffron/record/migrate.py` keeps `_ADOPT_UNTRUSTED_PUSH_STATES` as its own restated frozenset, under its own name, instead of importing `scheduler.STALE_PUSH_STATES`."
      - "`saffron/record/migrate.py` redefines a module-level `STALE_PUSH_STATES` itself, with the same two strings `scheduler`'s holds, rather than importing `scheduler`'s own object, so the name matches but the object does not."
      - "`saffron/record/migrate.py` imports `STALE_PUSH_STATES` from `saffron.scheduler` under a different name, so no `migrate.STALE_PUSH_STATES` ever exists to compare."
      - "`saffron/record/migrate.py` imports `STALE_PUSH_STATES` but also leaves `_ADOPT_UNTRUSTED_PUSH_STATES` in place as a second, now-unread copy of the same two strings."
    positive_case: >-
      The same identity check, run after a kept `REVIEW_INCOMPLETE` or
      `REBUTTAL_UNJUDGED` row is folded through `_outcome_facts`, still
      finds that row's record carrying its own untrusting `task_push`
      fact (the two preserved criteria below). So the imported object is
      not merely present and equal to itself: `_outcome_facts`'s own
      `if state in STALE_PUSH_STATES:` reads it to decide what to write.
  - claim: >-
      A kept `REBUTTAL_UNJUDGED` or `ORPHANED` row still migrates with its
      own push trust, as `SA-0441` built it and `SA-0455` left it.
    witness: tests/test_ledger_fold_task.py::test_migrate_keeps_a_kept_rebuttal_unjudged_or_orphaned_rows_own_push_trust
    preserves: true
  - claim: >-
      A kept `REVIEW_INCOMPLETE` row still migrates with its own state and
      push trust, as `SA-0455` built it.
    witness: tests/test_ledger_fold_task.py::test_migrate_keeps_a_kept_review_incomplete_rows_own_state_and_push_trust
    preserves: true
---

## Context

This spec grows from a finding filed against `SA-0455`'s own diff, cited at
`21482ae9cc5300df16f83c6702516c222b3c90ec`, not from a backlog record.

**The restated set.** `saffron/record/migrate.py:595` reads
`_ADOPT_UNTRUSTED_PUSH_STATES = frozenset({"REBUTTAL_UNJUDGED",
"REVIEW_INCOMPLETE"})`. `saffron/scheduler.py:175` already defines that
exact pair as `STALE_PUSH_STATES`. A comment above it, at
`saffron/scheduler.py:173-174`, names three readers. They are
`_stale_push_state`, `reconcile`'s `MERGE_ONLY_STATES`, and the push
guard in `phases/package.py`. None of the three is a parallel copy.
`saffron/cli.py:71` already imports `STALE_PUSH_STATES` directly, inside
the `from saffron.scheduler import (...)` block. `_adopt` reads it at
`saffron/cli.py:3332`'s `if state in STALE_PUSH_STATES:`. That line
decides which kept states get an untrusting push recorded after the url.
It is the same choice `migrate.py`'s restated copy exists to mirror.

**Nothing blocks the direct import.** `saffron/record/migrate.py:44-48`
imports from `saffron.gates.baseline`, `saffron.gates.contract`,
`saffron.gates.suite`, `saffron.record.contract` and `saffron.record.refs`
already. `saffron/scheduler.py:86-107` imports from `saffron.cell.session`,
`saffron.gates.core.scope`, `saffron.intake`, `saffron.ledger` and
`saffron.repos.mirror`. None of its imports reach back into
`saffron.record`. So `saffron/record/migrate.py` importing
`saffron.scheduler.STALE_PUSH_STATES` closes no cycle.

**The diff's own test shows the import was available all along.**
`tests/test_ledger_fold_task.py:1688-1693`'s
`test_migrates_untrusted_push_states_match_the_states_adopt_untrusts`
imports both `migrate._ADOPT_UNTRUSTED_PUSH_STATES` and
`scheduler.STALE_PUSH_STATES`. It asserts only that they hold the same
two strings. A test that only keeps two copies of one literal from
drifting apart is itself a liability of the second copy. A direct
import removes the drift by construction. This spec removes the test
as well.

## Problem

1. **Import the constant, do not restate it.** In
   `saffron/record/migrate.py`, add `from
   saffron.scheduler import STALE_PUSH_STATES` to the import block at
   `saffron/record/migrate.py:44-48`, after the `saffron.record.refs`
   import (`record` sorts before `scheduler`). Delete the comment and
   literal at `saffron/record/migrate.py:593-595`
   (`_ADOPT_UNTRUSTED_PUSH_STATES` and the two lines above it). Change
   `_outcome_facts`'s `if state in _ADOPT_UNTRUSTED_PUSH_STATES:`
   (`saffron/record/migrate.py:631`) to `if state in STALE_PUSH_STATES:`.
   `_ADOPT_KEPT_STATES` (`saffron/record/migrate.py:589-591`) is untouched:
   it has no counterpart elsewhere, and this spec does not claim it needs
   one.
2. **Rewrite the docstring's one mention of the deleted name.**
   `_outcome_facts`'s docstring (`saffron/record/migrate.py:598-608`) names
   `_ADOPT_UNTRUSTED_PUSH_STATES` in parentheses at line 606. Reword that
   sentence to name `STALE_PUSH_STATES` instead. Say the choice is the
   one `_adopt` itself reads. `SA-0455`'s own wording already pointed at
   `STALE_PUSH_STATES` by name, without importing it. The docstring sits
   at the ten-line limit the `prose` gate holds for it, so it stays
   within ten lines.
3. **Replace the agreement test with an identity witness.** Behaviour
   cannot distinguish an imported `STALE_PUSH_STATES` from a locally
   redefined frozenset holding the same two strings. Both versions would
   make every existing fold test pass unchanged, since the values agree
   today. Rewrite `tests/test_ledger_fold_task.py:1688-1693`'s
   `test_migrates_untrusted_push_states_match_the_states_adopt_untrusts`
   into a new test. The new test asserts `migrate.STALE_PUSH_STATES is
   STALE_PUSH_STATES`, the object `saffron.scheduler` holds. It also
   asserts that `migrate` carries no `_ADOPT_UNTRUSTED_PUSH_STATES`
   attribute any more. Measured on the prototype, with
   `saffron/record/migrate.py` reverted to base, the rewritten test
   fails. It raises `AttributeError: module 'saffron.record.migrate' has
   no attribute 'STALE_PUSH_STATES'`. Take a version that locally
   redefines `STALE_PUSH_STATES` with the same two strings, inside
   `migrate.py`, rather than importing it. The same test fails there
   too, on the `is` assertion. It compares two distinct frozenset
   objects that print as equal.

## Out of scope

- **`saffron/scheduler.py`'s own comment.** `saffron/scheduler.py:173-174`
  still names only three readers of `STALE_PUSH_STATES`, and after this
  spec `saffron/record/migrate.py` is a fourth. Backlog item b-69f30d
  already tracks that comment for missing `cli._adopt` as a reader. This
  spec adds `migrate.py` to the same gap, rather than editing the
  forbidden file itself.
- **`_ADOPT_KEPT_STATES`.** `saffron/record/migrate.py:589-591` names the
  three states a kept `saffron adopt` can leave with a `pr_url`. It has no
  twin anywhere else in the tree, so nothing here imports it from, or
  into, another module.
- **Any behavioural change to a folded row.** `STALE_PUSH_STATES` and
  `_ADOPT_UNTRUSTED_PUSH_STATES` hold the same two strings today. Every
  existing fold test keeps the same outcome, before this spec and after
  it. That is exactly why the deleted test was never a behavioural
  witness for this change. A new, structural witness takes its place.
- **`saffron/cli.py`, `saffron/task.py`, `saffron/reconcile.py` and
  `saffron/ledger.py`.** None of these change: `cli.py` already imports
  the real constant, and nothing else in this spec's remit touches a
  reader of `STALE_PUSH_STATES` outside `saffron/record/migrate.py`. All
  four are forbidden.

## Notes for the agent

**This is a one-name substitution.** The fix adds one import line. It
deletes one comment and its literal. It changes
`_ADOPT_UNTRUSTED_PUSH_STATES` to `STALE_PUSH_STATES` at its one use
site and its one docstring mention. No other line of `_outcome_facts`
changes. No other function in `saffron/record/migrate.py` reads the
deleted name.

**Why the witness checks identity, not equality.**
`_ADOPT_UNTRUSTED_PUSH_STATES == STALE_PUSH_STATES` was already true at
base. That is the whole reason the restated copy went unnoticed. An
`==` witness would still pass on a build that keeps a second,
separately constructed frozenset under the name `STALE_PUSH_STATES`.
Only `is` rules that out. It reads the same object the module-level
name `saffron.scheduler.STALE_PUSH_STATES` is bound to, the one
`saffron/cli.py:71` already imports the same way.

**Measured.** A prototype of this change passed every test in
`tests/test_ledger_fold_task.py`, 27 of 27. It also passed every test in
`tests/test_record_migrate.py`, 22 of 22. `ruff check` and `ruff format
--check` passed on both touched files. Importing `saffron.scheduler`
from `saffron.record.migrate` raised no `ImportError`:
`saffron/scheduler.py` imports nothing from `saffron.record`, so no
cycle closes. With `saffron/record/migrate.py` reverted to base, the
rewritten witness failed. It raised the `AttributeError` quoted above.
Take a version that redefines `STALE_PUSH_STATES` locally instead of
importing it. There the witness failed on the `is` assertion instead.
It compared `frozenset({'REBUTTAL_UNJUDGED', 'REVIEW_INCOMPLETE'})`
against an equal but distinct object. The diff changed 16 lines in
`saffron/record/migrate.py` and 14 in `tests/test_ledger_fold_task.py`,
about 336 whitespace-and-punctuation tokens across both files. A `bug`
spec's ceiling is 1300.
