---
id: SA-0465
title: "Criterion 2's unreadable-answer witness never calls `pull_request_base` itself, so an empty string from its `OSError` branch still passes in place of `None`"
type: bug
priority: 3
estimated_lines: 4
estimate_measured: true
touches:
  - tests/test_end_review.py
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
  - saffron/end_review.py
  - saffron/finish.py
  - saffron/cli.py
  - saffron/reconcile.py
  - saffron/scheduler.py
  - saffron/ledger.py
  - saffron/batch.py
  - saffron/follow_up.py
  - saffron/regate.py
  - saffron/task.py
  - saffron/agents/**
  - saffron/phases/**
  - saffron/record/**
  - saffron/gates/**
  - saffron/cell/**
  - saffron/repos/**
  - tests/conftest.py
  - tests/test_cli.py
  - tests/test_finish.py
  - tests/test_reconcile.py
  - tests/test_batch.py
  - tests/test_scheduler.py
  - tests/test_queued_specs.py
  - tests/test_follow_up.py
  - tests/test_regate.py
  - tests/test_package.py
budget_usd: 20
max_attempts: 2
max_turns: 90
risk: standard
acceptance:
  - claim: >-
      `pull_request_base`'s `except OSError:` clause itself answers
      `None` (`saffron/end_review.py:192-193`), not merely a value every
      current caller happens to treat alike with `None`. `branch_heads`'s
      resolver only looks past a pull request base when it is truthy
      (`if pr_base and pr_base != wanted`, `saffron/end_review.py:356`),
      and `publish_finish` prints `nothing readable` only when the
      answer `is not None` (`saffron/finish.py:554`); both read `None`
      and any other falsy answer alike today. Criterion 2's own witness
      in `tests/test_end_review.py`, the loop asserting
      `fields_quiet.base == f.base_sha`
      (`tests/test_end_review.py:3044-3047`), never calls
      `pull_request_base` itself, so `_layer_candidates` is reached the
      same way whichever falsy value the raising stub produced. So a
      build whose `OSError` branch answers an empty string in place of
      `None` still passes that loop.
    witness: tests/test_end_review.py::test_a_layer_whose_pull_request_targets_a_branch_outside_its_stack_is_refused_with_the_finish_escalation
    preserves: true
    wrong_versions:
      - "The `OSError` branch returns an empty string in place of `None`. `branch_heads`'s `if pr_base and pr_base != wanted` guard and `publish_finish`'s `is not None` check both still read it as unreadable, so nothing downstream notices."
    positive_case: >-
      The same call, with a `gh` that exits zero and answers `main\n`,
      returns the stripped string `main`, so `pull_request_base`'s
      `None` is pinned on the branch that raises, not on a `gh` that
      simply answers nothing.
---

## Context

Backlog growing out of `SA-0464`
(`1141a85cc4815057bfd796777b296915eaeb8ec1`). `SA-0464` added
`pull_request_base` to `saffron/end_review.py:170-194`. Its `try` makes
the `gh pr view <pr_url> --json baseRefName --jq .baseRefName` call.
`publish_finish` used to make that call inline. Its `except OSError:`
clause answers `None` (`saffron/end_review.py:192-193`), and its last
line answers `None` for a non-zero exit too
(`saffron/end_review.py:194`).

Two readers already tell `None` apart from any other falsy string:

- When a pull request base is truthy, `branch_heads`'s resolver treats
  it as naming something to look at: `if pr_base and pr_base !=
  wanted:` (`saffron/end_review.py:356`). It reads each one once per
  pull request, through `read_pr_base`
  (`saffron/end_review.py:319-325`). `None` and an empty string both
  fall through that `if` the same way, to `_layer_candidates`, so the
  resolver itself needs no distinction.
- `publish_finish` does need one. On a mismatch it builds `got`, the
  text the escalation names, as `base if base is not None else
  "nothing readable"` (`saffron/finish.py:554`). An empty string in
  `base` would print itself in that escalation in place of the phrase
  `nothing readable`.

Criterion 2's own witness,
`test_a_layer_whose_pull_request_targets_a_branch_outside_its_stack_is_refused_with_the_finish_escalation`
(`tests/test_end_review.py:2968`), drives three unreadable shapes
through one loop: a non-zero exit, an `OSError` `gh` itself raises
through `gh_raises` (`tests/test_end_review.py:3038-3039`), and an
empty answer. Its only assertion on each pass,
`fields_quiet.base == f.base_sha`
(`tests/test_end_review.py:3044-3047`), never calls
`pull_request_base` itself. `_layer_candidates` reaches it the same
way whichever falsy value `gh_raises` produced. So a build whose
`OSError` branch answers an empty string in place of `None` still
passes that loop. No test in the repository calls
`pull_request_base` directly.

`tests/test_finish.py`'s own escalation suite,
`test_each_escalation_leaves_the_stack_unpushed`
(`tests/test_finish.py:2438`), reaches a `None` answer only through a
non-zero exit. It does so by popping a layer's entry out of the
bases mapping through `missing_base_specs`
(`tests/test_finish.py:2504-2507`). Its double, `_FakeGh`
(`tests/test_finish.py:206-236`), never raises `OSError`, so it does
not reach the `except OSError:` branch either.
A probe that changes `saffron/end_review.py:193` from `return None`
to `return ""` survives the whole suite.

## Problem

1. In `tests/test_end_review.py`'s
   `test_a_layer_whose_pull_request_targets_a_branch_outside_its_stack_is_refused_with_the_finish_escalation`,
   add one assertion directly after the existing `for stub in
   (gh_nonzero, gh_raises, gh_empty):` loop. Call `pull_request_base`
   itself on the raising stub and pin its answer to `None` by
   identity: `end_review.pull_request_base(gh_raises,
   "https://h/pull/RB-A") is None`. `gh_raises` and the `end_review`
   import the test already opens are both in scope at that point. Add
   no new fixture, stub, or import.
2. Change nothing in `saffron/end_review.py` or `saffron/finish.py`.
   `pull_request_base` already answers `None` from its `except
   OSError:` clause. This spec only adds the witness that was missing
   for it.

## Out of scope

- **`tests/test_finish.py`'s own escalation suite.** It already
  reaches a `None` answer through a non-zero exit. `publish_finish`'s
  `nothing readable` text already has that coverage from a different
  unreadable shape. Giving it its own `OSError` case would duplicate
  this spec's own assertion, and `tests/test_finish.py` is forbidden
  here besides.
- **Any change to production code.** `pull_request_base`,
  `branch_heads` and `publish_finish` are already correct at base.
  This spec adds a witness, not a behavior change.

## Notes for the agent

**This is a one-line addition to an existing test.** Place the new
line inside the scope the existing `for stub in (gh_nonzero,
gh_raises, gh_empty):` block already opens. There, `gh_raises`,
`f.ledger` and the `end_review` import are already bound. Add no new
test function, no new fixture, and no new `monkeypatch` or `gh`
double.

Measured on the prototype: the whole diff is 4 changed lines inside
`tests/test_end_review.py`, 53 changed tokens. Reverting
`saffron/end_review.py:193` to `return ""` failed only this one new
line. Every other assertion in `tests/test_end_review.py` and in
`tests/test_finish.py` still passed against it.
