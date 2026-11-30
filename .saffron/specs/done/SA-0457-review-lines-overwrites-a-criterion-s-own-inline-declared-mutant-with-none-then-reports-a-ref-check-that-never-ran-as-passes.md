---
id: SA-0457
title: "`review_lines` overwrites a criterion's own inline-declared mutant with `None`, then reports a ref check that never ran as `passes`"
type: bug
priority: 2
estimated_lines: 10
estimate_measured: false
touches:
  - saffron/mutants.py
  - tests/test_spec_review_mutants.py
forbidden:
  - DESIGN.md
  - CONTEXT.md
  - CLAUDE.md
  - README.md
  - pyproject.toml
  - uv.lock
  - .saffron/**
  - .claude/**
  - .github/**
  - ontology/**
  - tests/ontology/**
  - docs/**
  - images/**
  - harness/**
  - records/**
  - hooks/**
  - saffron/agents/**
  - saffron/cli.py
  - saffron/spec_review.py
  - saffron/batch.py
  - saffron/draft.py
  - saffron/ledger.py
  - saffron/intake.py
  - saffron/scheduler.py
  - saffron/follow_up.py
  - saffron/task.py
  - saffron/regate.py
  - saffron/qualify.py
  - saffron/end_review.py
  - saffron/events.py
  - saffron/parent_versions.py
  - saffron/report/**
  - saffron/phases/**
  - saffron/record/**
  - saffron/gates/**
  - saffron/cell/**
  - saffron/repos/**
  - tests/test_batch.py
  - tests/test_cli.py
  - tests/test_context.py
  - tests/test_corpus.py
  - tests/test_spec_review.py
  - tests/test_mutants.py
  - tests/test_mutant_command.py
  - tests/test_draft.py
  - tests/test_adopt_stack_layer.py
  - tests/test_ledger_fold_task.py
  - tests/test_queued_specs.py
  - tests/test_scheduler.py
  - tests/test_follow_up.py
  - tests/test_intake.py
  - tests/test_events.py
  - tests/test_package.py
  - tests/test_package_cell.py
  - tests/test_stack_view.py
  - tests/test_spec_id_lock_callers.py
  - tests/test_image.py
  - tests/test_witness_gate.py
  - tests/test_suite.py
  - tests/test_session.py
  - tests/test_parent_versions.py
  - tests/test_regate.py
  - tests/test_report.py
  - tests/test_record_refs.py
  - tests/test_record_routed.py
  - tests/test_record_migrate.py
budget_usd: 30
max_attempts: 3
max_turns: 80
risk: standard
acceptance:
  - claim: >-
      `mutants.review_lines` keeps the exemption `attach_mutants_at` already
      grants a spec whose criterion declares `mutant:` inline: it reads
      neither `commit` through `read_mutants` nor `base` through `file_at`,
      and the call ends in three lines, `header`, `guidance` and `mismatch`
      — the same `mismatch` line a mutants file that does not match the
      criteria already gets. One criterion carrying its own mutant is
      enough; a sibling criterion with none beside it does not route the
      call through `read_mutants` either. A `mirror` that names no
      repository and a `commit` that is not `None` make no difference to
      that outcome, since this path reads neither. A spec whose inline
      mutant is itself disclosed in the body still ends in `spec-unparsed`,
      exactly as it does today, caught by `parse_spec` before this check
      ever runs. Every spec with no inline mutant on any criterion is read
      exactly as before: `commit` and `base` are read, and the call ends in
      whichever of `no-mutant`, `count`, `disclosed`, `mismatch` or `passes`
      `attach_mutants` actually found.
    witness: tests/test_spec_review_mutants.py::test_review_lines_ends_in_mismatch_for_a_criterion_with_its_mutant_inline
    wrong_versions:
      - "The inline check is left out, so the call still reads `commit`, reports the inline-declared witness `no-mutant`, and ends in `passes`."
      - "The inline check runs after the `read_mutants` try/except, so a `commit` the mirror cannot read ends the call in `commit-unread` rather than `mismatch`, before the inline mutant is ever consulted."
      - "The inline check is `all(criterion.mutant is not None for criterion in spec.acceptance)` rather than `any(...)`, so one plain criterion beside an inline-mutant one still sends the call through `read_mutants`."
      - "The inline check catches `DisclosedMutantError` rather than `InlineMutantError`, so a plain inline mutant with no disclosed text raises out of the call instead of returning the three lines."
      - "The inline check returns `[_line(\"header\"), _line(\"guidance\")]` with no third line, rather than ending in `mismatch`."
    covers:
      - set: what makes `review_lines` treat a criterion's mutant as inline
        members:
          - member: any one criterion's `mutant` is not `None`
            driven_by: tests/test_spec_review_mutants.py::test_review_lines_ends_in_mismatch_for_a_criterion_with_its_mutant_inline
          - member: a sibling criterion with no mutant, beside it
            driven_by: "The inline check is `all(criterion.mutant is not None for criterion in spec.acceptance)` rather than `any(...)`, so one plain criterion beside an inline-mutant one still sends the call through `read_mutants`."
      - set: what the call reads before it ends
        members:
          - member: neither `commit` nor `base`
            driven_by: tests/test_spec_review_mutants.py::test_review_lines_ends_in_mismatch_for_a_criterion_with_its_mutant_inline
          - member: "`commit`, when the check is placed after `read_mutants`"
            driven_by: "The inline check runs after the `read_mutants` try/except, so a `commit` the mirror cannot read ends the call in `commit-unread` rather than `mismatch`, before the inline mutant is ever consulted."
      - set: the lines the call ends in
        members:
          - member: "`header`, `guidance`, `mismatch`"
            driven_by: tests/test_spec_review_mutants.py::test_review_lines_ends_in_mismatch_for_a_criterion_with_its_mutant_inline
          - member: "`header`, `guidance`, `no-mutant`, `passes`"
            driven_by: "The inline check is left out, so the call still reads `commit`, reports the inline-declared witness `no-mutant`, and ends in `passes`."
          - member: "`header`, `guidance` alone"
            driven_by: "The inline check returns `[_line(\"header\"), _line(\"guidance\")]` with no third line, rather than ending in `mismatch`."
      - set: the exception the check must catch
        members:
          - member: "`InlineMutantError`"
            driven_by: tests/test_spec_review_mutants.py::test_review_lines_ends_in_mismatch_for_a_criterion_with_its_mutant_inline
          - member: "`DisclosedMutantError`"
            driven_by: "The inline check catches `DisclosedMutantError` rather than `InlineMutantError`, so a plain inline mutant with no disclosed text raises out of the call instead of returning the three lines."
    positive_case: >-
      The same witness first calls `review_lines` on a spec with no inline
      mutant on any criterion, against a mirror and commit it actually
      reads, and gets the ordinary `no-mutant`/`count`/`passes` lines
      unchanged. So the three-line `mismatch` outcome for a criterion with
      its mutant inline comes from a check that otherwise lets a normal
      call through untouched.
---

## Context

`saffron/mutants.py`'s module docstring lists every reader of
`refs/saffron/mutants`. One is `attach_mutants_at`, which `run_task` and
several judges call. The other is `review_lines`. It reads the ref for a
spec review session, whose cell never holds it, and tells the session in
prose what it found (`saffron/mutants.py:1-10`).

`attach_mutants_at` itself states the rule every such reader is meant to
keep: "A `spec` that already declares any mutant inline comes back
untouched, with no read of the ref or the mirror: only `run_task` refuses
an inline mutant, and every other caller still judges the spec by it"
(`saffron/mutants.py:141-143`). It enforces that with one line, `if
any(criterion.mutant is not None for criterion in spec.acceptance): return
spec` (`saffron/mutants.py:147-148`), before it ever calls `read_mutants`.

`review_lines` (`saffron/mutants.py:174-221`) is "every other caller"'s
own report for a spec review session (`b-216235`, closed by `SA-0446`),
but it keeps no such exemption. For a `spec_text` whose criterion already
carries `mutant:` inline, `review_lines` still calls `read_mutants`
(`saffron/mutants.py:193-194`). It reports that witness `no-mutant`, since
the ref holds nothing for it (`saffron/mutants.py:201-205`). Then `review_lines`
hands the same empty `found` to `attach_mutants` (`saffron/mutants.py:214`).
`attach_mutants`'s own loop sets every criterion's `mutant` from
`found.get(criterion.witness)`, regardless of what it already held
(`saffron/mutants.py:127-131`). So the inline-declared mutant is
overwritten with `None`. Then `refuse_disclosed_mutants` runs against a
copy that now has no mutant left to disclose (`saffron/mutants.py:133`).
With no `subject` set, nothing raises, and the call ends in `passes`
(`saffron/mutants.py:219-220`): the prompt line that reads "The host's
check of these mutants against the criteria passes," about a check that
never ran.

`refuse_inline_mutants` already exists for exactly this declaration
(`saffron/intake.py:608-617`), and it raises `InlineMutantError`
(`saffron/intake.py:107-113`). `saffron/mutants.py` already calls it from
`write_mutants`, right after `write_mutants`'s own call to
`attach_mutants` (`saffron/mutants.py:430-431`). The name is already
imported there too (`saffron/mutants.py:36`). Only `InlineMutantError`
itself is missing from that same `from saffron.intake import (...)` block
(`saffron/mutants.py:28-37`). That block currently names
`DisclosedMutantError` but not it.

The only caller of `review_lines` is `cli._stack_review`, outside this
spec's touches. It hands `review_lines` either a revision's own text or a
candidate's queued file. It is cited here only for why the gap matters. A
revision can add `mutant:` inline. That is the one shape `run_task` alone
refuses, per the module docstring above. Today such a revision would read
as a clean `passes` at review time. It would only fail once the task that
mints from it starts a cell. That is the exact kind of spend b-216235 was
filed to stop a batch from losing.

## Problem

1. Add `InlineMutantError` to the existing `from saffron.intake import
   (...)` block in `saffron/mutants.py` (`saffron/mutants.py:28-37`),
   alongside `DisclosedMutantError`.
2. In `review_lines`, between the `parse_spec` try/except
   (`saffron/mutants.py:188-192`) and the `review_lines` try/except around
   `read_mutants` (`saffron/mutants.py:193-200`), call `refuse_inline_mutants(spec)`.
   Catch `InlineMutantError` and append `_line("mismatch")` to `lines`,
   then return, before `read_mutants` or any per-criterion `file_at` ever
   runs. Reuse the existing `mismatch` line. Add no new prompt section and
   no new slot.
3. Leave every other branch of `review_lines` exactly as it is. A spec
   whose criteria carry no inline mutant still reaches `read_mutants`, the
   per-criterion loop, and `attach_mutants` unchanged.
4. Correct the sentence the change makes false. `review_lines`'s own
   docstring says "Three failures each return one line instead of the
   rest: a spec that will not parse, a mutants file that will not parse,
   and a mutants commit this cannot read" (`saffron/mutants.py:183-185`).
   Make it four, naming this one.

## Out of scope

- **`attach_mutants_at`** (`saffron/mutants.py:137-152`). Its own
  exemption is already correct. This spec reads it, and does not edit it.
- **`write_mutants`'s own `attach_mutants` / `refuse_inline_mutants`
  pair** (`saffron/mutants.py:430-431`). A different caller, already
  checked, untouched.
- **A new prompt section or slot.** The fix reuses the `mismatch` line
  `saffron/agents/prompts/turns/spec-review-mutants.md` already declares.
  That file, `saffron/cli.py` and `saffron/spec_review.py` are forbidden
  here.
- **A spec whose inline mutant is also disclosed in its own body.**
  `parse_spec` already raises `DisclosedMutantError` first
  (`saffron/intake.py:532`), which `review_lines` already reports as
  `spec-unparsed` (`saffron/mutants.py:189-192`). Unchanged by this spec.
- **`cli._stack_review`, and whether a spec review session heeds the new
  line.** `saffron/cli.py` is forbidden here. `review_lines`'s caller
  already appends whatever it returns, line by line. No change is needed
  on that side.
- **`retired_first` and the scheduler's refusal of it.** Unrelated field,
  unrelated module. Nothing here adds or widens a refusal.

## Notes for the agent

**No cell, ledger or cli rig needed.** This witness calls
`mutants.review_lines` directly. That is the same way
`test_review_lines_count_each_criterions_find_at_the_base_named` and
`test_review_lines_name_each_refusal_in_fixed_words_and_no_mutants_text`
already do, in `tests/test_spec_review_mutants.py`. Unlike `SA-0446`'s
third and fourth criteria, no ledger or cli rig is needed here.

**Building the inline-mutant spec text.** Extend the file's existing
`_spec_with` helper's `fields` argument with a `mutant:` block under one
criterion, e.g. `"  - claim: c1\n    witness: w1\n    mutant:\n      file: a.py\n      find: X\n"`.
`Mutant` needs only `file` and a non-empty `find`. `replace` defaults to
`""`. Keep `find` short and distinct from anything else in the spec text,
so `refuse_disclosed_mutants` at parse time has nothing to catch.

**Proving neither `commit` nor `base` is read.** Hand `mirror` a `tmp_path`
that was never `git init`-ed, and `commit` a sha string, not `None`. A
version that reads the ref before the inline check behaves one of two
ways. It either raises an uncaught `GitError`, since there is no
repository there at all, not even one `has_commit` would call `False` on.
Or it answers `commit-unread` instead of the fixed three lines. Either
way, the equality assertion against `[header, guidance, mismatch]` catches
it. Use the module's own `_HEADER`, `_GUIDANCE` and `_MISMATCH` constants
already defined near the top of `tests/test_spec_review_mutants.py`.

**The mixed-criteria case.** Build one spec with two criteria. One
declares `mutant:` inline and one does not. Assert the whole call still
ends in the three fixed lines, with no `count` or `no-mutant` line for
either witness.

**No mutant declared for this criterion either.** The guard's exact
placement and the exception it catches are what the wrong_versions pin.
No one-line edit a build could disclose stands in for them. `witness`
reports `skip`.

**What was not measured.** No prototype diff was cut for this spec. The
line citations above were read directly from `saffron/mutants.py` and
`saffron/intake.py` at this base. `estimated_lines` is a plain count of
the import line and the four-line guard the Problem section describes. It
is not a measured diff.
