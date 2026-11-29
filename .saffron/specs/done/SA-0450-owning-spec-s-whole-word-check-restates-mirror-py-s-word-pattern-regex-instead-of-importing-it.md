---
id: SA-0450
title: "`_owning_spec`'s whole-word check restates `mirror.py`'s `_word_pattern` regex instead of importing it"
type: bug
priority: 3
estimated_lines: 46
estimate_measured: true
touches:
  - saffron/follow_up.py
  - tests/test_follow_up.py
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
  - harness/**
  - images/**
  - records/**
  - hooks/**
  - saffron/repos/mirror.py
  - saffron/agents/**
  - saffron/cli.py
  - saffron/ledger.py
  - saffron/intake.py
  - saffron/qualify.py
  - saffron/finish.py
  - saffron/end_review.py
  - saffron/spec_review.py
  - saffron/mutants.py
  - saffron/batch.py
  - saffron/scheduler.py
  - saffron/task.py
  - saffron/events.py
  - saffron/regate.py
  - saffron/parent_versions.py
  - saffron/cell/**
  - saffron/gates/**
  - saffron/phases/**
  - saffron/record/**
  - saffron/report/**
  - tests/test_cli.py
  - tests/test_finish.py
  - tests/test_qualify.py
  - tests/test_scheduler.py
  - tests/test_events.py
  - tests/test_image.py
  - tests/test_intake.py
  - tests/test_package.py
  - tests/test_package_cell.py
  - tests/test_queued_specs.py
  - tests/test_spec_id_lock_callers.py
  - tests/test_stack_view.py
  - tests/test_adopt_stack_layer.py
  - tests/test_ledger_fold_task.py
budget_usd: 25
max_attempts: 3
max_turns: 90
risk: standard
acceptance:
  - claim: >-
      `_owning_spec` (`saffron/follow_up.py:163-178`) decides whether a
      claim names a spec id as a whole word with `saffron.repos.mirror`'s
      own `_word_pattern`, imported alongside `changed_files` and
      `file_at` at `saffron/follow_up.py:39`, rather than with its own
      restated copy of the lookaround regex. `follow_up._word_pattern` is
      the exact object `mirror._word_pattern` is, the one
      `unresolved_consumes` and `removed_name_readers` already call, and
      `_owning_spec` calls it in its loop. `_names_as_whole_word` is gone.
    witness: tests/test_follow_up.py::test_owning_specs_whole_word_check_calls_mirrors_word_pattern_not_a_restated_copy
    wrong_versions:
      - "`_owning_spec` keeps its own copy of the lookaround regex, under a name of its own, instead of importing `mirror`'s `_word_pattern`."
      - "`follow_up.py` imports `_word_pattern` under a different name, so no `follow_up._word_pattern` ever matches `mirror`'s own object."
      - "`follow_up.py` imports `_word_pattern` but `_owning_spec` still tests the claim with a second, separate regex of its own."
    positive_case: >-
      The same call that proves `_owning_spec` reaches `mirror`'s
      `_word_pattern`, through the counting spy, also returns the spec id
      the claim names. So the import carries the real match, not a stub
      that only happens to satisfy the identity check.
---

## Context

This spec grows from a finding filed against `SA-0440`'s own diff, not
from a backlog record. Every line below was read at
`4200adc39fd95aab2032c366ae592861e20e6954`.

**The restated regex.** `saffron/follow_up.py:159`'s `_names_as_whole_word`
builds its own copy of
`rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])"`.
`saffron/repos/mirror.py:369-370` already defines that exact pattern as
`_word_pattern`. `unresolved_consumes` already calls it, at
`saffron/repos/mirror.py:393`. `removed_name_readers` already calls it
too, at `saffron/repos/mirror.py:447`. Both use it for the same "as a
whole word" check `_owning_spec` needs at `saffron/follow_up.py:163-178`.

**Private helpers already cross these two modules.**
`saffron/qualify.py:44` imports `_git`, a private helper, alongside
`file_at` and `rebuild_tree` from `saffron.repos.mirror`. It calls `_git`
at `saffron/qualify.py:197`, `:216` and `:224`. So a private name of
`mirror`'s was already importable the same way before this spec.

## Problem

Remove `_names_as_whole_word` from `saffron/follow_up.py`. Import
`_word_pattern` from `saffron.repos.mirror` at `saffron/follow_up.py:39`,
alongside `changed_files` and `file_at`, the way `saffron/qualify.py:44`
already imports `_git`. Change `_owning_spec`'s loop to call
`_word_pattern(spec_id).search(claim)` directly in place of
`_names_as_whole_word(claim, spec_id)`. Behaviour is unchanged. Every
claim `_owning_spec` owns today, it still owns. Every one it passes over
today, it still passes over. The regex is the same one, read from one
place now instead of two.

## Out of scope

- **`saffron/repos/mirror.py`.** `_word_pattern` already does what
  `_owning_spec` needs. Nothing there changes, and the file is forbidden.
- **`saffron/qualify.py`'s own import of `_git`.** It is cited only as
  the precedent for importing a private helper across these two modules.
  It is left exactly as it stands, and the file is forbidden.
- **Every other private helper `follow_up.py` defines.** `_slug`,
  `_unretired_specs`, `_cut_depends_on_and_consumes` and the rest stay
  local as they are. Only the one restated regex moves.
- **`unresolved_consumes` and `removed_name_readers`.** Neither changes
  what it reads, or how. They are cited only as the existing callers of
  the function this spec imports.

## Notes for the agent

**Edit, not new.** `_owning_spec`'s body and docstring change in place,
calling a function `mirror.py` already exercises through
`unresolved_consumes` and `removed_name_readers`. No criterion here
declares a mutant, so `witness` reports `skip` for it.

**Why the witness checks identity.** The old and new regex are character
for character the same. A plain call-and-compare test of `_owning_spec`'s
return value would still pass with the restated copy left in place.
`revert` would block a witness that passes unchanged there. The witness
instead asserts `follow_up._word_pattern is mirror._word_pattern` by
identity first. Only then does it wrap that same name with a counting
spy through `monkeypatch.setattr(follow_up, "_word_pattern", spy)` and
call `_owning_spec`. A build that keeps its own copy under any name
fails the identity assertion. A build that imports the name but never
calls it from `_owning_spec` fails the call count instead.

**Measured.** A prototype of this change passed all 23 tests in
`tests/test_follow_up.py`, `ruff check` and `ruff format --check` on
both touched files, and the `dead` gate. With `saffron/follow_up.py`
reverted to base, the new witness failed on
`AttributeError: module 'saffron.follow_up' has no attribute
'_word_pattern'`. A version that restated the regex under the name
`_word_pattern` itself, rather than importing `mirror`'s, failed the
same witness on the identity assertion instead. It compared two
distinct function objects. The diff changed 36 lines and removed 10 more, about
180 whitespace-separated tokens across both files. A `bug` spec's
ceiling is 1300.
