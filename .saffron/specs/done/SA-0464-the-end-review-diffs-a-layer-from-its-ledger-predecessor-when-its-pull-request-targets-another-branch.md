---
id: SA-0464
title: "The end review diffs a layer from its ledger predecessor when its pull request targets another branch, so an unowned layer between them is charged to it"
type: bug
priority: 2
estimated_lines: 107
estimate_measured: true
touches:
  - saffron/end_review.py
  - saffron/finish.py
  - tests/test_end_review.py
  - tests/test_finish.py
  - tests/test_cli.py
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
  - tests/test_batch.py
  - tests/test_scheduler.py
  - tests/test_reconcile.py
  - tests/test_queued_specs.py
  - tests/test_follow_up.py
  - tests/test_regate.py
  - tests/test_package.py
budget_usd: 55
max_attempts: 3
max_turns: 210
risk: standard
acceptance:
  - claim: >-
      `end_review.branch_heads`' resolver reads each layer's pull request
      base. When it names another layer's branch of the same batch, in
      place of the ledger predecessor's branch, that branch's head as
      fetched when the end review runs becomes the layer's `base` and
      `diff_base`. A restack can move that head past the one its row
      recorded. That holds for a layer
      with an in-batch predecessor and for a bottom layer. It holds for a
      layer above it in the ledger and for one below it. A pull request
      base that matches the ledger reads exactly as today: the default
      branch for a bottom layer, and the stack base's own branch for a
      layer stacked on it. The witness builds finish 112's shape on a real
      origin. The ledger
      stacks `A`, `B`, `C`, but `C` is cut from `A` and `B` from `C`.
      `C` then gains a commit and `B` is restacked on it, after both rows
      are recorded. `B`'s diff then holds `B`'s file alone, and `C`'s
      holds `C`'s two. Bottom layer `P`'s `base` and `diff_base` both equal
      `Q`'s fetched head.
    witness: tests/test_end_review.py::test_a_layer_whose_pull_request_targets_another_layer_of_its_stack_is_diffed_from_that_layer
    wrong_versions:
      - "A pull request base naming another layer is accepted, but the layer still takes the ledger's candidates, so `B` is diffed from `A`'s head and its diff carries `C`'s file."
      - "The pull request base's head is offered after the ledger's candidates, so `B`'s head, which contains `A`'s, still picks `A`."
      - "Only a layer with a predecessor has its pull request base read, so the bottom layer `P`, cut from `Q`, keeps the merge-base rule."
      - "The chosen branch becomes `base` while `diff_base` stays the pushed head's parent commit."
      - "The other layer's recorded `pushed_sha` is the candidate, not its fetched head, so `B` is diffed from `C`'s old head and its diff carries `C`'s second file."
    covers:
      - set: the layer's ledger predecessor
        members:
          - member: a layer of the same batch (`B`, `C`)
            driven_by: tests/test_end_review.py::test_a_layer_whose_pull_request_targets_another_layer_of_its_stack_is_diffed_from_that_layer
          - member: a bottom layer (`P`, and `A` matching)
            driven_by: "Only a layer with a predecessor has its pull request base read, so the bottom layer `P`, cut from `Q`, keeps the merge-base rule."
          - member: the stack base, outside the batch (`T1`, matching)
            driven_by: tests/test_end_review.py::test_a_layer_whose_pull_request_targets_another_layer_of_its_stack_is_diffed_from_that_layer
      - set: where the pull request base points
        members:
          - member: a layer above it in the ledger (`B` on `C`)
            driven_by: "A pull request base naming another layer is accepted, but the layer still takes the ledger's candidates, so `B` is diffed from `A`'s head and its diff carries `C`'s file."
          - member: a layer below it that is not its predecessor (`C` on `A`)
            driven_by: tests/test_end_review.py::test_a_layer_whose_pull_request_targets_another_layer_of_its_stack_is_diffed_from_that_layer
          - member: the ledger's own choice (`A` on the default branch, `T1` on the stack base)
            driven_by: tests/test_end_review.py::test_a_layer_whose_pull_request_targets_another_layer_of_its_stack_is_diffed_from_that_layer
      - set: the fields the chosen branch sets
        members:
          - member: "`base`"
            driven_by: "The pull request base's head is offered after the ledger's candidates, so `B`'s head, which contains `A`'s, still picks `A`."
          - member: "`diff_base`"
            driven_by: "The chosen branch becomes `base` while `diff_base` stays the pushed head's parent commit."
      - set: which head of the chosen branch
        members:
          - member: its head as fetched now
            driven_by: "The other layer's recorded `pushed_sha` is the candidate, not its fetched head, so `B` is diffed from `C`'s old head and its diff carries `C`'s second file."
  - claim: >-
      For a layer with no predecessor, or one whose predecessor has a task
      row, a pull request base that reads back and names neither the
      ledger's choice nor another layer's branch of the same batch makes
      the resolver raise `end_review.PullRequestBaseRefused`, a
      `ValueError`. Its text is the line `publish_finish` escalates with,
      `escalate: <spec id>'s pull request targets <got>, not <wanted>`.
      `<wanted>` is the default branch for a bottom layer. The stack base's
      own branch, named by a layer above the bottom, is outside the stack.
      So is a layer of another batch, and a task of the same batch with no
      `stack_layers` row. An unreadable base keeps the ledger's candidates,
      as a matching one does. That covers a non-zero exit, a `gh` that
      cannot start, and an empty answer.
    witness: tests/test_end_review.py::test_a_layer_whose_pull_request_targets_a_branch_outside_its_stack_is_refused_with_the_finish_escalation
    wrong_versions:
      - "An unreadable pull request base refuses, as `publish_finish` does, so a non-zero exit or a `gh` that cannot start costs the whole end review."
      - "Only a `None` base is read as unreadable, so an empty answer refuses."
      - "`gh` raising `OSError` escapes the resolver as itself."
      - "The stack base's branch counts as a layer of the stack, so `T2` on `saffron/SB` resolves."
      - "Any batch's layer counts as the stack, so `B` on `saffron/Q` reaches the containment check and raises a plain `ValueError`."
      - "Any task of the same batch counts as a layer, through `tasks` and `runs` rather than `stack_layers`, so `B` on `saffron/STRAY` resolves."
      - "The text names the predecessor's recorded head rather than its branch."
    covers:
      - set: the bases that refuse
        members:
          - member: a branch no layer carries, on a layer with a predecessor
            driven_by: tests/test_end_review.py::test_a_layer_whose_pull_request_targets_a_branch_outside_its_stack_is_refused_with_the_finish_escalation
          - member: a branch no layer carries, on a bottom layer
            driven_by: tests/test_end_review.py::test_a_layer_whose_pull_request_targets_a_branch_outside_its_stack_is_refused_with_the_finish_escalation
          - member: the stack base's branch, above the bottom
            driven_by: "The stack base's branch counts as a layer of the stack, so `T2` on `saffron/SB` resolves."
          - member: a layer of another batch
            driven_by: "Any batch's layer counts as the stack, so `B` on `saffron/Q` reaches the containment check and raises a plain `ValueError`."
          - member: a task of the same batch that is no layer
            driven_by: "Any task of the same batch counts as a layer, through `tasks` and `runs` rather than `stack_layers`, so `B` on `saffron/STRAY` resolves."
      - set: the unreadable bases that keep the ledger's candidates
        members:
          - member: "`gh` exits non-zero"
            driven_by: "An unreadable pull request base refuses, as `publish_finish` does, so a non-zero exit or a `gh` that cannot start costs the whole end review."
          - member: "`gh` cannot start"
            driven_by: "`gh` raising `OSError` escapes the resolver as itself."
          - member: an empty answer
            driven_by: "Only a `None` base is read as unreadable, so an empty answer refuses."
      - set: the parts of the escalation text
        members:
          - member: "`<got>`, the branch read back"
            driven_by: tests/test_end_review.py::test_a_layer_whose_pull_request_targets_a_branch_outside_its_stack_is_refused_with_the_finish_escalation
          - member: "`<wanted>`, the predecessor's branch or the default branch"
            driven_by: "The text names the predecessor's recorded head rather than its branch."
    positive_case: >-
      Each case first resolves a sibling layer through the same resolver and
      the same `gh` fake, whose pull request base matches its ledger row, and that layer
      resolves with no raise.
  - claim: >-
      `run_end_review` reads every layer's pull request base through
      `resolve`, bottom to top, before the join lens. A refusal on any
      layer raises out of `run_end_review` with no cell opened, no agent
      turn and no `end_review` row. That holds for the middle layer of
      three, for the top layer over a stack base, and for a lone layer,
      which has no join. Of two refusing layers, the lower one's is
      raised. Each layer's pull request is asked once, an unreadable one
      included, though the read and both walks resolve every layer. The read adds nothing to
      `StackReview.fields`, so a reserve short of the join resolves no
      layer there.
    witness: tests/test_end_review.py::test_the_end_review_refuses_a_stack_before_any_lens_when_one_layers_pull_request_base_is_outside_it
    wrong_versions:
      - "There is no read before the join, so each walk records the refusal as an `error` and `run_end_review` returns."
      - "The pull request bases are read only when the batch holds two or more layers, so a lone layer's refusal never raises."
      - "The pull request bases are read after the join, so the join's cell opens and its lens runs before the refusal."
      - "Only the top layer's pull request base is read up front, so the middle layer's refusal is recorded by the walks."
      - "The read stores each layer it resolves in `StackReview.fields`, so a reserve short of the join still grades every layer."
      - "The layers are read top down, so of `A` and `B` both refusing, `B`'s refusal is raised."
      - "The resolver asks `gh` on every resolve, so each pull request is asked three times."
      - "An unreadable answer is not cached, so a `gh` that recovers between the read and a walk refuses inside the walk."
    covers:
      - set: where the refused layer sits
        members:
          - member: the middle of three
            driven_by: "Only the top layer's pull request base is read up front, so the middle layer's refusal is recorded by the walks."
          - member: the top of two, over a stack base
            driven_by: tests/test_end_review.py::test_the_end_review_refuses_a_stack_before_any_lens_when_one_layers_pull_request_base_is_outside_it
          - member: a lone layer, with no join
            driven_by: "The pull request bases are read only when the batch holds two or more layers, so a lone layer's refusal never raises."
          - member: the bottom of two refusing layers
            driven_by: "The layers are read top down, so of `A` and `B` both refusing, `B`'s refusal is raised."
      - set: what a refusal leaves undone
        members:
          - member: no cell opened
            driven_by: "The pull request bases are read after the join, so the join's cell opens and its lens runs before the refusal."
          - member: no agent turn
            driven_by: tests/test_end_review.py::test_the_end_review_refuses_a_stack_before_any_lens_when_one_layers_pull_request_base_is_outside_it
          - member: no `end_review` row
            driven_by: "There is no read before the join, so each walk records the refusal as an `error` and `run_end_review` returns."
      - set: what the read records
        members:
          - member: nothing in `StackReview.fields`
            driven_by: "The read stores each layer it resolves in `StackReview.fields`, so a reserve short of the join still grades every layer."
          - member: one `gh` call per pull request
            driven_by: "The resolver asks `gh` on every resolve, so each pull request is asked three times."
          - member: one `gh` call for an unreadable pull request
            driven_by: "An unreadable answer is not cached, so a `gh` that recovers between the read and a walk refuses inside the walk."
    positive_case: >-
      The same witness, with the same cell double and scripted agent, reviews
      batch S once more with `B` on `C` and `C` on `A`. That opens four
      cells, the join's and one per layer, and runs seven agent turns.
  - claim: >-
      A resolver raise other than the refusal, from the read before the
      join, is left to the two walks. Each still records that layer's
      lenses `error` at cost 0 and reaches the layer below.
    witness: tests/test_end_review.py::test_a_layer_whose_branch_head_cannot_be_resolved_errors_at_no_cost
    preserves: true
    wrong_versions:
      - "The read before the join re-raises every exception, so a gone layer branch stops the whole end review."
  - claim: >-
      `publish_finish` reads each layer's pull request base through
      `end_review.pull_request_base`, the read the resolver makes, and
      builds no `gh pr view` call of its own. It compares that read's
      answer, so a wrong answer for the middle layer of three ends in its
      escalation line, after reading only the first two layers.
    witness: tests/test_finish.py::test_publish_finish_reads_each_pull_request_base_through_the_end_reviews_own_read
    wrong_versions:
      - "`publish_finish` keeps its own `gh pr view <url> --json baseRefName` call, so the shared read is never asked."
    covers:
      - set: the layers read
        members:
          - member: every layer, bottom to top, on a pushed stack
            driven_by: tests/test_finish.py::test_publish_finish_reads_each_pull_request_base_through_the_end_reviews_own_read
          - member: up to the first mismatch, on an escalated one
            driven_by: tests/test_finish.py::test_publish_finish_reads_each_pull_request_base_through_the_end_reviews_own_read
    positive_case: >-
      The same `gh` fake records the finishing layer's `gh pr create` call,
      and that call alone, on the pushed stack.
  - claim: >-
      Both commands that run a stack's end review refuse such a stack
      before any lens: the in-batch end review `_stack_end_review` builds,
      and `saffron finish`. Each prints one line, `end review:
      PullRequestBaseRefused: ` followed by the escalation for `SY-1`,
      whose pull request targets a branch no layer carries. No layer
      reaches `review_layer`. The resolver's default `gh` is
      `package_phase.run_gh`, looked up when it reads a pull request base,
      so a test that replaces it there reaches that read.
    witness: tests/test_cli.py::test_both_end_review_paths_print_the_pull_request_base_escalation_and_review_no_layer
    wrong_versions:
      - "The default `gh` is bound when `branch_heads` is defined, so the replaced `package_phase.run_gh` is never reached and the real `gh` runs."
      - "`run_end_review` catches the refusal and returns an empty `StackReview`, so nothing prints."
    covers:
      - set: the commands
        members:
          - member: the in-batch end review
            driven_by: "`run_end_review` catches the refusal and returns an empty `StackReview`, so nothing prints."
          - member: "`saffron finish`"
            driven_by: tests/test_cli.py::test_both_end_review_paths_print_the_pull_request_base_escalation_and_review_no_layer
    positive_case: >-
      The same fixture, with `gh` answering `main`, first runs the in-batch
      end review, and `SY-1` reaches `review_layer`.
---

## Context

Backlog item b-3e49f0. In finish 112, the ledger
recorded `SA-0445` as `SA-0444`'s predecessor. But `SA-0444`'s pull
request was based on `saffron/SA-0446`. The end review diffed `SA-0444`
from `SA-0445`'s head, so its diff held all of `SA-0446`. The lenses
raised 9 blockers and a concern charging `SA-0446`'s files to `SA-0444`,
and the finish drafted three follow-ups from them. Only afterwards did
`publish_finish` print `escalate: SA-0444's pull request targets
saffron/SA-0446, not saffron/SA-0445`. Backlog item b-f91b7b names the
restack that made that order, and stays out of this spec.

What the code does at base:

- `end_review.branch_heads` builds the resolver both end-review walks
  read a layer through (`saffron/end_review.py:239-305`). It never asks
  for a pull request base. `_layer_candidates` offers a layer with a
  predecessor its predecessor's fetched head, then its recorded head.
  With the predecessor's branch gone, it offers the layer's own parent
  commit first (`saffron/end_review.py:193-236`, the ledger read at
  `saffron/end_review.py:227-229`). A bottom layer gets the merge base
  of its head and the default branch, or its pushed head's parent.
- In a stack batch's tail, `publish_finish` is the only reader of a
  layer's pull request base (`saffron/finish.py:482`). Its loop derives
  `wanted`, the predecessor's branch, the stack base task's branch, or
  the default branch. It then
  calls `gh pr view <url> --json baseRefName --jq .baseRefName` and
  escalates on a mismatch (`saffron/finish.py:532-570`). It runs after
  the end review, the follow-ups and the finishing commit.
- `run_end_review` runs `review_joins`, then `review_stack`
  (`saffron/end_review.py:690-760`). `review_joins` catches any raise
  from `resolve` and records the join an `error` at cost 0
  (`saffron/end_review.py:591-665`). `review_stack` reads each layer
  through `_review_one_layer`, which does the same for that layer's
  lenses (`saffron/end_review.py:431-482`). `review_stack` walks top
  down, so a raise on a lower layer leaves the layers above it reviewed
  and paid for.
- `saffron/cli.py` builds the resolver with `end_review.branch_heads(
  pinned.mirror, pinned.url)` (`saffron/cli.py:1038`). A raise out of
  `run_end_review` reaches the guard at `saffron/cli.py:1055-1058`. It
  prints `end review: <type>: <text>` and records every layer's lenses
  `error` at cost 0. `_batch` and `_finish` both build their end review
  through that function (`saffron/cli.py:2656`, `saffron/cli.py:2934`).
  Once those rows exist, a second `saffron finish` on the batch refuses,
  since it already holds an end review (`saffron/cli.py:2850-2857`).
- `finish.py` imports `saffron.follow_up` (`saffron/finish.py:31`), and
  `follow_up.py` imports `saffron.end_review` (`saffron/follow_up.py:31`).
  So `end_review.py` cannot import `finish.py`, and the shared read lives
  in `end_review.py`.
- `tests/conftest.py:17-20` raises `HostToolExecInTest`, a
  `BaseException`, for any unmarked test that executes `gh`.

## Problem

1. In `saffron/end_review.py`, add `pull_request_base(gh, pr_url)`. It
   makes the `gh pr view` call `publish_finish` makes today, with the same
   argv, so `tests/test_finish.py`'s `_FakeGh` still answers it. It
   returns the stripped branch name, or `None` on a non-zero exit. It also
   returns `None` when the call raises `OSError`, since `cli.py`'s own
   guarded runner never reaches the resolver.
2. Move the escalation's text there too, so `publish_finish` and the
   resolver print one sentence. `publish_finish` keeps its `ESCALATE`
   prefix and its own `wanted` derivation. Its loop calls
   `pull_request_base` in place of its inline `gh` call.
3. Add `PullRequestBaseRefused`, a `ValueError` subclass, to
   `saffron/end_review.py`.
4. Give `branch_heads` a keyword `gh`, defaulting to `None`. `None` means
   `package_phase.run_gh`, looked up when a pull request base is read.
   `cli.py` passes none, so production reads the live `gh`.
5. In the resolver, after the layer's own branch is fetched, find the
   branch the ledger wants. For a layer with a predecessor, that is the
   predecessor's branch, read through the query `_layer_candidates` already
   uses. For a bottom layer, it is the default branch's name from the
   resolver's own cached `fetch_default_branch` call. Read the pull request
   base once per pull request URL per resolver.
   - Equal: build the candidates through `_layer_candidates`, as today.
   - Another layer's branch of the same batch: the candidates are that
     branch's fetched head alone. The containment check and its
     `ValueError` stay as they are.
   - Unreadable, `None` or empty: build the candidates through
     `_layer_candidates`, as today. A `gh` hiccup then costs no end review.
   - Anything else: raise `PullRequestBaseRefused` whose text is
     `escalate: ` followed by the shared sentence.
6. In `run_end_review`, before `review_joins`, call the given `resolve`
   once for each layer of the batch, bottom to top. Re-raise
   `PullRequestBaseRefused`. Pass over any other exception, which the
   walks record as they do today. Call `resolve` itself here, never the
   recording wrapper. `_keeping_graded_heads` (`saffron/cli.py:1063`)
   copies `StackReview.fields`, so a layer the walks never reached must
   stay out of it.
7. Update the docstrings the change makes incomplete. `branch_heads`'
   says `_layer_candidates` picks the candidate bases, which stops being
   the whole rule. `run_end_review`'s gains the read before the join.
8. Update the existing tests that reach the resolver with no `gh`.
   - Pass every `end_review.branch_heads(mirror, url)` call in
     `tests/test_end_review.py`, from line 2163 on, one shared fake. It
     answers each layer's pull request base as its ledger row stacks it.
   - `tests/test_end_review.py:1383` passes `ledger = object()`
     (`tests/test_end_review.py:1395`), which has no `_db` for the new read.
   - `tests/test_cli.py:9926` and the fixture `_end_review_mutants_home`
     (`tests/test_cli.py:17965`) reach the real resolver through
     `cli._stack_end_review`.

## Out of scope

- **`publish_finish`'s own refusal.** A layer diffed from another layer
  still escalates there, since its check compares with the ledger
  predecessor. The finishing layer is cut from the ledger's top layer.
- **The join lens's range and the top layer.** `review_joins` reads from
  the ledger's bottom layer's `diff_base` to the ledger's top layer's
  head. In batch S that range misses the real top layer `B`. This spec
  moves each layer's own diff, never the join's range.
- **A batch whose ledger bottom is not its git bottom.** In batch P,
  `P` resolves from `Q`. But `Q`'s pull request targets the default
  branch, which is no layer, so `Q` refuses. Criterion 1's bottom-layer clause
  covers one layer's resolve. It does not mean such a batch is reviewed.
- **A merged bottom layer under a deferred finish.** Unmeasured: whether
  GitHub retargets a child's pull request to the default branch once its
  parent's branch is deleted. If it does, a deferred `saffron finish`
  after the bottom layer merged refuses that child. Today it falls back
  past the gone branch (`ParentGone`).
- **A layer diffed from another layer has no recorded-head fallback.**
  Its one candidate is that layer's fetched head. The ledger arm also
  offers the predecessor's recorded head.
- **A predecessor with no task row.** The resolver reads no pull request
  base for it, and keeps today's candidates. `publish_finish` already
  escalates it as `has no row`.
- **`driver.py rebase` and `stack`** (b-f91b7b), and `regate.py`'s own
  `state,baseRefName` read.
- **`saffron/cli.py`**, which siblings in the same batch edit. So a
  refused end review cannot be retried. The guard's `error` rows make a
  later `saffron finish` refuse the batch (`saffron/cli.py:2850-2857`),
  and changing that needs `cli.py`.
- **`CONTEXT.md`'s Escalation line entry** (`CONTEXT.md:304-308`) names
  `publish_finish` as its printer. The end review now prints one too,
  inside its own `end review:` line. `CONTEXT.md` is protected, so the
  operator updates it.

## Notes for the agent

This change edits `branch_heads`, `run_end_review` and `publish_finish`,
but each witness leans on a name the change adds, so no mutant can match.
Each declares a witness and no mutant, and `witness` reports `skip` for
them. Cache each pull request's answer for the resolver's life, an
unreadable one too, though the resolver's docstring says a raise is never
cached. In criterion 3's witness, one layer's `gh` exits non-zero at the
first ask and answers outside the stack after. Assert it is asked once
across the read and both walks. The fourth criterion's witness exists
at base and is `preserves`. The cell edits its `branch_heads` call to pass
a `gh`, as step 8 asks, and leaves its assertions alone.

Import `PullRequestBaseRefused` and `pull_request_base` inside each test
body, never at module scope. A module-scope import of a name the change
adds makes the reverted suite a collection error.

The witnesses for the first three criteria share one fixture on a real
origin, cut from `_resolver_origin` (`tests/test_end_review.py:1983`). It
holds batch S, ledger `A`, `B`, `C`, with `C` cut from `A` and `B` from
`C`. Batch P, ledger `P`, `Q`, has `P` cut from `Q`. Batch T stacks
`T1` and `T2` on a stack base `SB` from an earlier batch. `ELSEWHERE` is
a branch no layer carries. `STRAY` is a task of batch S with no
`stack_layers` row, on a branch that points at `A`'s head. Criterion 3
also needs a one-layer batch, which the cell adds. Criterion 1 asserts
`P`'s `base` and `diff_base` as shas, since `P`'s diff alone matches the
merge-base rule. After the rows are recorded, `C` gains a
commit on the origin and `B` is restacked onto it. Give no layer the spec id `TE-8`, which
`_open_cell_double` fails on purpose (`tests/test_end_review.py:707-718`).

The sixth criterion's witness can extend `_end_review_mutants_home` with
the pull request base its `gh` answers, and follow
`test_both_end_review_paths_hand_their_lenses_the_mutants_each_layers_row_pins`
(`tests/test_cli.py:18072`) for both paths.

The size estimate comes from a prototype. Its source diff measured 426
changed tokens, step 7's docstrings included.
