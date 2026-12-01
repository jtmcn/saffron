---
id: SA-0467
title: "A finish refuses a layer whose pull request targets the default branch instead of retargeting it, and the refusal holds an end review, so the finish cannot be repeated"
type: bug
priority: 2
estimated_lines: 103
estimate_measured: true
touches:
  - saffron/finish.py
  - saffron/cli.py
  - tests/test_finish.py
  - tests/test_cli.py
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
  - saffron/end_review.py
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
  - tests/test_end_review.py
  - tests/test_rebut.py
  - tests/test_adopt_stack_layer.py
  - tests/test_batch.py
  - tests/test_scheduler.py
  - tests/test_reconcile.py
  - tests/test_queued_specs.py
  - tests/test_follow_up.py
  - tests/test_regate.py
  - tests/test_package.py
budget_usd: 62
max_attempts: 3
max_turns: 260
risk: standard
acceptance:
  - claim: >-
      `publish_finish` edits each layer whose pull request targets the
      default branch onto the branch its ledger predecessor names, with
      `gh pr edit <url> --base <wanted>`, then reads that base again. It
      does so for each layer in turn, just before that layer's base check,
      and before the push and `gh pr create`. `wanted` is the in-batch
      predecessor's branch, or the stack base task's branch for a layer
      stacked on a stack base outside the batch. A bottom layer with no
      predecessor wants the default branch, so its pull request is never
      edited. The witness's three-layer stack has every pull request on
      the default branch, and its `gh` calls are, in order: view `TE-1`,
      view `TE-2`, edit `TE-2`, view `TE-2`, view `TE-3`, edit `TE-3`,
      view `TE-3`, then `gh pr create`. The finishing branch is absent
      from the remote at each edit and present afterwards. A one-layer
      batch on a stack base's task is edited onto that task's branch.
    witness: tests/test_finish.py::test_publish_finish_retargets_each_layer_whose_pull_request_targets_the_default_branch_before_it_pushes
    wrong_versions:
      - "The bottom layer is edited too, onto the default branch it already targets, whenever its base reads as the default branch."
      - "The edit's exit code is trusted and the base is never read again, so the call list lacks each re-read."
      - "Only a layer whose predecessor is in the batch is edited, so the layer stacked on a stack base outside the batch still escalates."
      - "Every layer is edited in one pass before any base check reads a base, so the calls are no longer interleaved bottom to top."
    covers:
      - set: the layer's ledger predecessor
        members:
          - member: a layer of the same batch (`TE-2`, `TE-3`)
            driven_by: tests/test_finish.py::test_publish_finish_retargets_each_layer_whose_pull_request_targets_the_default_branch_before_it_pushes
          - member: none, the bottom layer (`TE-1`)
            driven_by: "The bottom layer is edited too, onto the default branch it already targets, whenever its base reads as the default branch."
          - member: the stack base's task, outside the batch
            driven_by: "Only a layer whose predecessor is in the batch is edited, so the layer stacked on a stack base outside the batch still escalates."
      - set: the order of each layer's calls
        members:
          - member: the base read before the edit
            driven_by: "Every layer is edited in one pass before any base check reads a base, so the calls are no longer interleaved bottom to top."
          - member: the base read again after the edit
            driven_by: "The edit's exit code is trusted and the base is never read again, so the call list lacks each re-read."
          - member: every edit before the push and `gh pr create`
            driven_by: tests/test_finish.py::test_publish_finish_retargets_each_layer_whose_pull_request_targets_the_default_branch_before_it_pushes
    positive_case: >-
      The same call record holds `TE-2`'s and `TE-3`'s edits. So the
      absence of any edit naming `TE-1`'s pull request comes from a record
      that sees an edit. The remote's refs show the finishing branch after
      the call, so the read that finds it absent at each edit sees a push.
  - claim: >-
      `publish_finish` edits no pull request whose base reads as anything
      but the default branch. Such a base still escalates with the line it
      prints at base, `escalate: <spec id>'s pull request targets <got>,
      not <wanted>`, and nothing is pushed. That holds for an upper layer
      on an unrelated branch, for an upper layer whose base is unreadable
      (`nothing readable`), and for a bottom layer on an unrelated branch.
    witness: tests/test_finish.py::test_publish_finish_still_escalates_a_pull_request_base_it_does_not_retarget
    wrong_versions:
      - "Any base that differs from `wanted` is edited, so the middle layer on an unrelated branch is moved and the finish pushes."
      - "An unreadable base is edited as if it named the default branch."
      - "A bottom layer whose base differs from the default branch is edited onto it."
    covers:
      - set: the bases that are not edited
        members:
          - member: an unrelated branch on an upper layer
            driven_by: "Any base that differs from `wanted` is edited, so the middle layer on an unrelated branch is moved and the finish pushes."
          - member: an unreadable base on an upper layer
            driven_by: "An unreadable base is edited as if it named the default branch."
          - member: an unrelated branch on the bottom layer
            driven_by: "A bottom layer whose base differs from the default branch is edited onto it."
    positive_case: >-
      The same witness first gives the middle layer the default branch as
      its base. The list of `gh pr edit` calls it filters from the fake's
      record then holds that layer's one edit, and the finish pushes. So
      the empty list in the three refusals comes from a record that sees
      an edit.
  - claim: >-
      A retarget that does not take escalates with the existing line and
      pushes nothing. The witness's middle layer targets the default
      branch. The line is `escalate: TE-2's pull request targets <got>,
      not <wanted>`, with `TE-1`'s branch as `<wanted>`. `<got>` is `trunk` when the edit exits
      non-zero, when `gh` raises `OSError`, or when the edit exits 0 and
      the base reads back unchanged. It is `nothing readable` when the
      base cannot be read after the edit. In each case the remote and
      mirror refs are unchanged, no `gh pr create` is made, and the batch
      holds no finishing row.
    witness: tests/test_finish.py::test_publish_finish_escalates_a_retarget_that_does_not_take_and_pushes_nothing
    wrong_versions:
      - "A non-zero edit raises `PackageError` out of `publish_finish` in place of returning the escalation line."
      - "An `OSError` from `gh` escapes `publish_finish`."
      - "An edit that exits 0 is trusted without a second read, so a base that never moved passes the check and the finish pushes."
      - "An unreadable base after the edit is reported as the base read before it, so the line says `trunk`."
    covers:
      - set: how a retarget fails to take
        members:
          - member: the edit exits non-zero
            driven_by: "A non-zero edit raises `PackageError` out of `publish_finish` in place of returning the escalation line."
          - member: "`gh` raises `OSError`"
            driven_by: "An `OSError` from `gh` escapes `publish_finish`."
          - member: the edit exits 0 and the base reads back unchanged
            driven_by: "An edit that exits 0 is trusted without a second read, so a base that never moved passes the check and the finish pushes."
          - member: the base is unreadable after the edit
            driven_by: "An unreadable base after the edit is reported as the base read before it, so the line says `trunk`."
    positive_case: >-
      The same witness first lets the middle layer's edit take, and the
      remote's refs then differ from the snapshot taken before the call.
      So the unchanged refs in the four failures come from a read that
      sees a push.
  - claim: >-
      `saffron finish` makes the same edit before `run_stack_batch` starts
      the end review. The step runs after the readiness probe passes, and
      after the end review row and finishing row refusals. It walks each
      layer above a bottom layer with no predecessor, bottom to top, and
      never reads that bottom layer's base. In the witness, both layers'
      pull requests target the default branch.
      `SY-1` is edited onto the stack base's branch and `SY-2` onto
      `SY-1`'s, each read before and after its edit. All six `gh` calls
      come before `run_stack_batch` is called. Four bases get no edit and
      no refusal: an unreadable one, an empty one, one equal to `wanted`,
      and one naming another layer of the batch in `stack_layers`. None
      reads the default branch, which the witness makes unreachable
      there. A layer whose stack base task has no row is not read either.
      The stack base's branch on an upper layer counts as unrelated. Every other outcome prints one `saffron: finish
      refused:` line and exits 2. An unrelated base refuses with no edit,
      as `SY-2's pull request targets elsewhere, not <wanted>`. So does an
      edit that exits non-zero, or exits 0 while the base still reads as
      `main`, with `main` as the base named. A base that cannot be read
      after the edit refuses with `nothing readable`. `<wanted>` is
      `SY-1`'s branch in each. A default branch that cannot be read
      refuses with the `PackageError`'s text and no edit, for a default
      branch base and for an unrelated one. No refusal calls
      `run_stack_batch`, so the batch holds no end review row, and a
      later `saffron finish` after a refused edit runs. A batch already
      holding an end review row, and a failed readiness probe, refuse
      with no `gh` call.
    witness: tests/test_cli.py::test_saffron_finish_retargets_each_layer_onto_its_predecessor_before_its_end_review
    wrong_versions:
      - "Only a `None` base counts as unreadable, so an empty base reads the default branch and refuses."
      - "A stack base task with no row refuses the finish."
      - "A bottom layer with no predecessor has its base read too, so `SY-1` on an unrelated branch refuses."
      - "The default branch is read before a base equal to `wanted` is skipped, so an unreachable default branch refuses that stack."
      - "The step reuses `_finish`'s `layer_branches`, which adds the stack base's branch, so `SY-2` on that branch is left alone."
      - "`saffron finish` edits nothing and leaves the edit to `publish_finish`, which runs only after the end review."
      - "A refusal line is printed and the finish still calls `run_stack_batch`."
      - "An edit whose base reads back as the default branch is left for the end review, so the finish exits 0."
      - "The edit's exit code alone decides, so an edit that exits 0 counts as taken whatever the base reads back."
      - "A base that cannot be read after the edit is skipped like an unreadable base, so the finish exits 0."
      - "A `PackageError` from reading the default branch escapes `saffron finish`."
      - "Only a layer whose predecessor is in the batch is edited, so `SY-1`, on the stack base, keeps the default branch."
      - "An unrelated base is left for the end review to judge, so the finish exits 0."
      - "An unreadable base refuses the finish."
      - "A base naming another layer of the batch is refused as unrelated."
      - "The default branch is read before an unreadable base or another layer's branch is skipped, so an unreachable default branch refuses those stacks too."
      - "The edit step runs before the end review row check, so a batch holding an end review still sees `gh` calls."
      - "The edit step runs before the readiness probe, so a failed probe still sees `gh` calls."
    covers:
      - set: the layer's ledger predecessor
        members:
          - member: the stack base's task (`SY-1`)
            driven_by: "Only a layer whose predecessor is in the batch is edited, so `SY-1`, on the stack base, keeps the default branch."
          - member: a layer of the same batch (`SY-2`)
            driven_by: tests/test_cli.py::test_saffron_finish_retargets_each_layer_onto_its_predecessor_before_its_end_review
      - set: the bases the step leaves alone
        members:
          - member: an unreadable base
            driven_by: "An unreadable base refuses the finish."
          - member: an empty base
            driven_by: "Only a `None` base counts as unreadable, so an empty base reads the default branch and refuses."
          - member: a base equal to `wanted`
            driven_by: "The default branch is read before a base equal to `wanted` is skipped, so an unreachable default branch refuses that stack."
          - member: a stack base task with no row
            driven_by: "A stack base task with no row refuses the finish."
          - member: a bottom layer with no predecessor, never read
            driven_by: "A bottom layer with no predecessor has its base read too, so `SY-1` on an unrelated branch refuses."
          - member: another layer's branch
            driven_by: "A base naming another layer of the batch is refused as unrelated."
          - member: either, with the default branch unreachable
            driven_by: "The default branch is read before an unreadable base or another layer's branch is skipped, so an unreachable default branch refuses those stacks too."
      - set: how the edit step refuses
        members:
          - member: an unrelated base
            driven_by: "An unrelated base is left for the end review to judge, so the finish exits 0."
          - member: the stack base's branch on an upper layer
            driven_by: "The step reuses `_finish`'s `layer_branches`, which adds the stack base's branch, so `SY-2` on that branch is left alone."
          - member: an edit that exits non-zero
            driven_by: "An edit whose base reads back as the default branch is left for the end review, so the finish exits 0."
          - member: an edit that exits 0 while the base reads back unchanged
            driven_by: "The edit's exit code alone decides, so an edit that exits 0 counts as taken whatever the base reads back."
          - member: a base unreadable after the edit
            driven_by: "A base that cannot be read after the edit is skipped like an unreadable base, so the finish exits 0."
          - member: a default branch that cannot be read
            driven_by: "A `PackageError` from reading the default branch escapes `saffron finish`."
          - member: any refusal, which starts no end review
            driven_by: "A refusal line is printed and the finish still calls `run_stack_batch`."
      - set: the refusals that come first
        members:
          - member: a batch already holding an end review row
            driven_by: "The edit step runs before the end review row check, so a batch holding an end review still sees `gh` calls."
          - member: a failed readiness probe
            driven_by: "The edit step runs before the readiness probe, so a failed probe still sees `gh` calls."
          - member: no step at all, the edit left to `publish_finish`
            driven_by: "`saffron finish` edits nothing and leaves the edit to `publish_finish`, which runs only after the end review."
    positive_case: >-
      The same witness's first case sees `run_stack_batch` called once,
      after all six `gh` calls, through the same spy. A later `saffron
      finish` after a refused edit sees it called again. So the empty spy
      in each refusal comes from a spy that records a start. The first
      case's call record holds both edits, so the record that holds none
      for an unrelated base, an unreachable default branch, a held end
      review or a failed probe is one that sees `gh` calls. The default
      branch fake records a read in the refusing cases, so the empty read
      record for an unreadable base is one that sees a read.
---

## Context

Backlog item b-e556a8. Finish 114 ran its end review for $14.66, drafted
`SA-0465` and committed its finishing layer. `publish_finish` then
escalated: `SA-0464's pull request targets main, not saffron/SA-0462`.
The delegate retargeted #1382 by hand, and a second `saffron finish 114`
refused, since the batch already held an end review. The finishing layer
went up by hand as #1384, with no `record_stack_finish` fact.

GitHub's timeline for #1382 and #1383 shows each base moved from `main`
at 10:32 on 2026-12-01 (read with `gh api graphql`, `BaseRefChangedEvent`,
on this host). Both pull requests were opened by hand after their cells
died in the cell runtime (b-3e49f0's Record). PACKAGE opens a stacked
layer on its predecessor's branch, and on the default branch only once
that predecessor is an ancestor of it (`saffron/phases/package.py:744-774`).
#1361's first base was `saffron/SA-0445`, its predecessor.

Finish 114 ran an engine without `SA-0464`. At this base the same stack
is refused earlier, before any lens, and the refusal still holds an end
review. What the code does at base:

- `publish_finish` derives `wanted` for each layer: the in-batch
  predecessor's branch, the stack base task's branch read by record key,
  or the default branch for a layer with no predecessor
  (`saffron/finish.py:532-551`). It reads the base through
  `end_review.pull_request_base` and escalates on any mismatch with
  `end_review.pull_request_base_message` (`saffron/finish.py:552-558`).
  The default branch comes from `package_phase.default_branch`
  (`saffron/finish.py:524`). Nothing in `saffron/` runs `gh pr edit`.
- The resolver `branch_heads` builds raises `PullRequestBaseRefused` for
  a base that is neither `wanted` nor another layer's branch of the same batch
  (`saffron/end_review.py:361-364`). The default branch is never a
  layer's branch, so an upper layer on it is refused.
  `run_end_review` resolves every layer first and re-raises that
  refusal (`saffron/end_review.py:811-817`).
- `_stack_end_review` catches the raise and returns
  `_end_review_error_reviews` (`saffron/cli.py:1061-1064`). That records
  every lens of every layer `error` at cost 0
  (`saffron/cli.py:964-1006`, the write at `saffron/cli.py:993`).
- `_finish` refuses a batch that already holds an end review row
  (`saffron/cli.py:2856-2863`). It builds `pinned` after the readiness
  probe (`saffron/cli.py:2890-2892`) and calls `run_stack_batch` later,
  which runs the end review.
- `_guarded_gh` calls `cli.run_gh` and turns an `OSError` into exit 127
  (`saffron/cli.py:3528-3543`). `_stack_finish` hands `publish_finish`
  `_guarded_gh([])` (`saffron/cli.py:1318-1328`).
- `tests/conftest.py:17` names `gh` among the tools an unmarked test is
  barred from executing. `tests/conftest.py:86-97` raises
  `HostToolExecInTest` for one that does.

`gh pr edit [<number> | <url> | <branch>] --base <branch>` changes a pull
request's base (`gh pr edit --help`, gh 2.106.0 on this host). Measured
on 2026-12-01 with gh 2.106.0, from a directory outside any repository,
with no write made:
- `gh pr edit https://github.com/jtmcn/saffron/pull/999999 --base main`
  exits 1.
- `gh pr edit <a merged pull request's url> --base
  saffron/no-such-branch-xyz` exits 1, and that pull request's base stays
  `main`.

The fakes refuse both shapes the same way. Whether a base read straight
after a successful edit always shows the new base is unmeasured. The
re-read refusal covers a read that does not.

## Problem

1. In `saffron/finish.py`, give the `wanted` rule one home, a helper both
   callers below read. Do not change the rule: in-batch predecessor, then
   stack base task by record key, then the default branch. A stack base
   with no row stays `publish_finish`'s escalation, as at base.
2. Add a helper that runs `gh pr edit <url> --base <wanted>` and reads the
   base again through `end_review.pull_request_base`. A non-zero exit or an
   `OSError` leaves the base as it was read.
3. In `publish_finish`'s base loop, a layer whose base reads as the
   default branch, with a `wanted` that differs from it, is edited
   before the comparison. Any mismatch after that escalates with the
   existing line. The escalation for any other base is unchanged.
4. Add a public function in `saffron/finish.py` that walks a batch's
   layers bottom to top. It reads no base for a layer with no
   predecessor, and skips a stack base with no row. For each other layer
   it reads the base, in this order:
   - Unreadable or empty, equal to `wanted`, or another layer's branch of
     the same batch: skip it. The default branch is not read for these.
     The batch's layers are its `stack_layers` rows, the set the
     resolver's `_BATCH_LAYER_BRANCH` reads (`saffron/end_review.py:108-113`).
     Do not reuse `_finish`'s `layer_branches`, which adds the stack base's
     branch (`saffron/cli.py:2907-2917`). A stack base's branch on an upper
     layer is unrelated and refuses.
   - Otherwise read the default branch. A base naming anything else
     refuses with no edit.
   - A base naming the default branch is edited and read again. A base
     that does not read back as `wanted` refuses.

   A refusal returns the sentence from
   `end_review.pull_request_base_message`, without the `ESCALATE` prefix,
   with `nothing readable` for an unreadable re-read. Otherwise return
   `None`. Take the default branch as a callable, so a `PackageError`
   from it reaches the caller.
5. In `_finish`, call that function once `pinned` is built, with
   `_guarded_gh([])` and the default branch read through
   `package_phase.default_branch(pinned.url, cwd=pinned.mirror)`. That
   puts it after the end review row and finishing row refusals
   (`saffron/cli.py:2856-2868`) and after the readiness probe. On a
   sentence, or a `PackageError`, print one `_FINISH_REFUSED` line naming
   it and return 2. Update `_finish`'s docstring, which says the readiness
   probe runs last. It is ten lines at base, the `prose` limit. It and
   the `finish` help text (`saffron/cli.py:266-271`) say the command
   pushes nothing itself. Add that it can edit a pull request's base.
6. Existing tests that pin the old behaviour, all in touched files:
   - `tests/test_finish.py`'s `_FakeGh` raises on any `gh pr edit`. Teach
     it to answer one. It moves `bases[url]` only for a known pull request
     and a branch the test declares. Every other edit gets exit 1, as
     GitHub refuses it. Let a test override the edit's answer. Keep
     recording every call.
   - `test_each_escalation_leaves_the_stack_unpushed`'s `middle-base` case
     gives `TE-2` the default branch. Give it an unrelated branch instead.
     Its line then names that branch, and its read count stays 2.
   - `test_a_stack_on_an_earlier_pull_request_is_finished_against_its_branch_and_never_linked`'s
     escalating half gives the layer the default branch. Give it an
     unrelated branch, and update its docstring and comment.
   - `tests/test_cli.py`'s
     `test_saffron_finish_runs_a_deferred_stack_batchs_tail_on_its_own_id_at_its_pinned_base`
     and `test_saffron_finish_refuses_a_batch_it_cannot_finish_before_any_cell`
     reach the new step with no `gh` fake, and `HostToolExecInTest` stops
     them. So does
     `tests/test_spec_review_mutants.py::test_a_stack_batch_and_a_finish_hand_their_ledger_to_the_spec_review`,
     which builds the same two-layer home through `_deferred_finish_home`.
     Replace `cli.run_gh` in all three with a fake whose bases already
     equal each layer's `wanted`.

## Out of scope

- A finish that resumes at publish, for a batch holding an end review
  and no finishing push. b-e556a8's first remedy stays open, so the item
  stays `partial` after this spec.
- The end review's resolver and its refusal (`saffron/end_review.py`).
  After this spec, `saffron finish` edits a default-branch base before the
  resolver reads it. The in-batch end review of `saffron batch --stack`
  gets no edit step. PACKAGE opens a stacked layer on its predecessor's
  branch there (`saffron/phases/package.py:774`). If one still sits on the
  default branch, the resolver refuses it and every lens is filed `error`.
  `commit_finish` can still commit the layers' spec texts
  (`saffron/finish.py:196-211`), so `publish_finish` then edits that base
  and pushes where it escalated at base.
- A layer whose predecessor merged before PACKAGE. PACKAGE then opens it
  on the default branch, and this spec edits it onto the merged branch.
  A deleted branch fails the edit and refuses the finish. A branch that
  still exists takes the edit. A later merge of the moved pull request
  then lands on that merged branch, off the default branch.
- The three bases the new step skips and the resolver accepts: another
  batch layer's branch, an unreadable base and a stack base task with no
  row. `publish_finish` still escalates each after the end review is
  paid (`saffron/finish.py:544-558`). b-e556a8's shape remains for those
  three, so the item stays `partial`.
- A bottom layer with no predecessor. The new step reads no base for it.
  An unrelated base there still reaches the resolver, which files every
  lens `error` and holds the rows, as at base.
- Any check that a layer's head descends from `wanted` before the edit.
  The edit trusts the ledger. A hand-opened layer cut from another branch
  is moved onto `wanted`, and the resolver then raises its containment
  `ValueError` with rows held.
- An undo of an earlier layer's edit after a later layer's edit fails.
  Each edit moves a base onto the branch the ledger names, so it stands.
- `gh stack link` (`link_stack`), which runs after the push.

## Notes for the agent

- The change is new code: a helper, an edit call and one call site in
  each of two functions. No criterion has a mutant on the ref, so
  `witness` reports `skip` for each. That is honest, not a missing mutant.
- Every `gh` call the witnesses make goes through a recording fake that
  refuses what GitHub refuses. Ordering claims are asserted on that one
  record, so keep every edit and every base read on the same `gh` the
  test hands in.
- `run_end_review` re-reads each base through the resolver's own `gh`
  later. That second read is the resolver's, and nothing here changes it.
- `default_branch` makes a network call. Two `saffron finish` tests
  build one layer with no predecessor. One is
  `test_both_end_review_paths_print_the_pull_request_base_escalation_and_review_no_layer`.
  The new step makes no `gh` call and no default branch read for them.
- For the delegate's step 5, not the cell: step 2 of
  `.claude/skills/run-saffron-spec-loop/SKILL.md` never told the delegate
  to retarget by hand. After this spec lands, `saffron finish` retargets
  a default-branch layer itself, so the skill needs no new step there.
