---
id: SA-0458
title: "spec-review-mutants.md excuses an unreadable mutants commit, never an unreadable mutant file, so `unreadable-file` reads like an unexplained reason to revise"
type: bug
priority: 3
estimated_lines: 2
touches:
  - saffron/agents/prompts/turns/spec-review-mutants.md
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
  - images/**
  - records/**
  - hooks/**
  - docs/**
  - harness/**
  - saffron/cli.py
  - saffron/mutants.py
  - saffron/batch.py
  - saffron/scheduler.py
  - saffron/spec_review.py
  - saffron/task.py
  - saffron/ledger.py
  - saffron/end_review.py
  - saffron/intake.py
  - saffron/phases/**
  - saffron/repos/**
  - saffron/agents/context.py
  - saffron/agents/artifacts.py
  - tests/test_cli.py
  - tests/test_batch.py
  - tests/test_batch_build_cache.py
  - tests/test_context.py
  - tests/test_corpus.py
  - tests/test_spec_review.py
  - tests/test_spec_reviewer.py
  - tests/test_mutants.py
  - tests/test_constant_mutants.py
  - tests/test_mutant_command.py
budget_usd: 15
max_attempts: 3
max_turns: 45
acceptance:
  - claim: >-
      `saffron/agents/prompts/turns/spec-review-mutants.md`'s `unreadable-file`
      section (line 14) ends with the plain line
      `- {witness}: a mutant whose file cannot be read here.` Its `guidance`
      section (line 5) already excuses a different case with the closing
      clause: `is the host's to fix, and never a reason to revise the spec.`
      `unreadable-file` carries no such clause yet. Handed a criterion whose
      attached mutant names a file that is a directory at the review's own
      base, or one that is not UTF-8 there, `mutants.review_lines`
      (`saffron/mutants.py:174-221`) still appends `unreadable-file`'s line
      for that criterion. It still judges the whole set with
      `attach_mutants` and still ends on `passes` when nothing else fails.
      After this change, `unreadable-file`'s own line ends on the same
      clause `guidance` already carries, word for word. `guidance`'s own
      text stays exactly as it reads today.
    witness: tests/test_spec_review_mutants.py::test_unreadable_file_carries_guidance_s_own_amnesty_clause
    wrong_versions:
      - "The clause is added only to the `guidance` line; the `unreadable-file` line keeps its old, shorter sentence."
      - "The `unreadable-file` line gains a clause reading \"this is a known limitation\" rather than naming it the host's own, never the spec's."
      - "The clause is appended to the `count` line instead of the `unreadable-file` line, so a directory or non-UTF-8 mutant's own line is unchanged."
---

## Context

`saffron/mutants.py`'s `review_lines` (`saffron/mutants.py:174-221`)
tells a spec review's own cell what the host found, checking the
criteria's mutants against `refs/saffron/mutants`. That cell never
holds the ref itself (module docstring, `saffron/mutants.py:1-9`). Its
prompt is `saffron/agents/prompts/turns/spec-review-mutants.md`.

That prompt's `guidance` section (line 5) already excuses one case by
name. It calls a mutants file or a mutants commit the host cannot read
the host's own problem, never a reason to revise the spec.

This file reached the tree already landed, beside a prior spec in this
same stack. That prior spec's own problem was a different one, about a
fixture witness needing commits that only local branches carry. Nothing
here reopens it.

## Problem

`review_lines` renders one line per criterion carrying an attached
mutant. For such a criterion, it reads that mutant's own target file
with `file_at`, at the base the review's cell will be seeded at
(`saffron/mutants.py:207`).

`file_at` (`saffron/repos/mirror.py:267-273`) returns `None` for a path
absent from that tree, and `review_lines` renders that as a plain
`count` of zero (`saffron/mutants.py:211-212`). `file_at` raises instead
for a path it finds and cannot read as a regular file: a directory, or a
symlink leaving the tree. `review_lines` then appends the
`unreadable-file` section's own line (`saffron/mutants.py:209`,
`saffron/agents/prompts/turns/spec-review-mutants.md:14`), with no
further words: `- {witness}: a mutant whose file cannot be read here.`

Nothing in that line, and nothing in `guidance` above it, tells the
reading session this is also the host's own problem. `guidance` names
only one pair of cases: a mutants file the host cannot read, and a
mutants commit the host cannot read. A mutant's own target file, named
by its own `file` field, is neither of those two things.

So a criterion's mutant can sit on a path that is a directory at this
review's own base. It can sit on a path that stopped being a regular
file there too. Either way the line reads as unexplained, with no
amnesty attached: the same false signal `guidance` was written to end.

## Out of scope

- Every case where `file_at` returns `None` rather than raising. That
  already renders as a plain `count` of zero
  (`saffron/mutants.py:211-212`), and `guidance`'s own first sentence
  already covers it.
- `saffron/mutants.py`, `saffron/repos/mirror.py` and `saffron/cli.py`,
  each forbidden above. Which exception `review_lines` catches, and
  where in its line list it appends which section, both stay unchanged.
  Only the prompt's own words, and the tests pinning them, change.
- The three failures that each replace the whole line list instead of
  adding to it: `spec-unparsed`, `file-unparsed`, `commit-unread`. Each
  already reads as a thing the spec or the host got wrong on its own.
  None of the three shares `unreadable-file`'s ambiguity about whose
  problem it is.
- The prior spec's own fixture-witness problem and every test in
  `tests/test_corpus.py`. A different gap, found beside that work, not a
  continuation of it.

## Notes for the agent

**Where the words change.** Only
`saffron/agents/prompts/turns/spec-review-mutants.md:14`'s own line
gains a clause. It is the same clause `guidance` (line 5) already ends
on: `, which is the host's to fix, and never a reason to revise the
spec.` Keep `{witness}` the line's only slot. `_sections` (`saffron/mutants.py:160-164`)
and `_line` (`saffron/mutants.py:170-171`) format this section exactly as they do
today. Nothing there needs to change.

**The new witness.** Add a new test function to
`tests/test_spec_review_mutants.py`, named for the claim above. Read
both the module's `_GUIDANCE` constant and its `_unreadable` helper
(lines 30-57 today), after updating `_unreadable` to return the new,
longer sentence. Assert each ends on one shared `amnesty` string, read
once and compared both places, rather than two hand-typed copies of the
same words. A build that adds the clause only to `guidance`, or phrases
it differently on the `unreadable-file` line, fails that comparison.

**Leave the existing test alone, except for `_unreadable`.**
`test_review_lines_name_each_refusal_in_fixed_words_and_no_mutants_text`
already calls `_unreadable` for both causes the line can have: a
directory (around today's lines 368-381) and a file that is not UTF-8
(lines 383-397). Updating the helper in the one place keeps both
comparisons true, with no other edit to that test.

**No mutant.** This spec's own change is one clause of prose and the
tests pinning it. It declares none. `witness` reports `skip` for its one
claim.
