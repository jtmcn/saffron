---
id: SA-0463
title: "After a kept adopt, two stale-parent refusals say the parent pushed nothing, and the stale-push texts misname their set and readers"
type: bug
priority: 3
estimated_lines: 100
estimate_measured: true
touches:
  - saffron/scheduler.py
  - saffron/task.py
  - saffron/phases/package.py
  - saffron/record/migrate.py
  - tests/test_scheduler.py
  - tests/test_task.py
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
  - saffron/cli.py
  - saffron/reconcile.py
  - saffron/ledger.py
  - saffron/regate.py
  - saffron/batch.py
  - saffron/record/contract.py
  - saffron/record/fold.py
  - saffron/record/memory.py
  - saffron/record/refs.py
  - saffron/record/routed.py
  - saffron/gates/**
  - saffron/cell/**
  - saffron/repos/**
  - tests/test_cli.py
  - tests/test_adopt_stack_layer.py
  - tests/test_ledger_fold_task.py
  - tests/test_record_migrate.py
  - tests/test_reconcile.py
  - tests/test_package.py
  - tests/test_queued_specs.py
budget_usd: 55
max_attempts: 3
max_turns: 240
risk: standard
acceptance:
  - claim: >-
      `_stack_base_candidate`'s stale-row refusal names a head that a kept
      `saffron adopt` recorded untrusted. For a newest waiting row in
      either `STALE_PUSH_STATES` state whose `pushed_in_state` is `None`
      and whose `pushed_sha` is a resolved sha, a `stack=True`
      `build_queue` scan refuses the child with a reason ending
      "— <dep>'s newest waiting task is <state> and its latest push was
      adopted and is untrusted, so merge it, or run `saffron adopt <dep>
      <pr>` once its head re-gates green", with `<pr>` written as is. A
      stale row with no push, with its push recorded in an earlier state,
      or with an untrusted push whose `pushed_sha` is not a resolved sha,
      such as `abc`, still ends "— <dep>'s newest waiting task is <state>
      and its latest run pushed nothing, so merge it, or rerun it". The
      witness drives five row shapes in each of the two states, ten
      children in one scan.
    witness: tests/test_scheduler.py::test_a_stack_order_names_a_kept_adopts_untrusted_push_and_the_adopt_remedy
    positive_case: >-
      The rows that keep the old text are read in the same scan as the
      adopted rows, and the adopted rows' reasons carry the new cause and
      remedy. So the old text on the other rows comes from a reading that
      tells the shapes apart.
    wrong_versions:
      - "The adopted text keys on `pushed_in_state` being `None` alone, so a stale row with no push at all reads as adopted."
      - "The adopted text keys on a resolved `pushed_sha` alone, so a row whose push was recorded in an earlier state reads as adopted."
      - "The adopted text keys on the row carrying a pull request url, so a row that pushed in an earlier state and carries a url reads as adopted."
      - "The cause says the push was adopted, but the remedy stays `_MERGE_OR_RERUN`."
      - "The adopt remedy replaces `_MERGE_OR_RERUN` on every stale row, the ones with no push included."
      - "The adopted text applies to `REBUTTAL_UNJUDGED` alone, so a `REVIEW_INCOMPLETE` row keeps the old text."
      - "The remedy drops merging: run `saffron adopt <dep> <pr>` once its head re-gates green."
      - "The remedy tells the row to adopt again: run `saffron adopt <dep> <pr>` again once its head re-gates green."
      - "The adopted text keys on `pushed_in_state` being `None` and a truthy `pushed_sha`, so an untrusted push of `abc` reads as adopted."
    covers:
      - set: the stale row shapes the refusal meets
        members:
          - member: "a kept adopt over no earlier push: the url, then the head untrusted"
            driven_by: "The cause says the push was adopted, but the remedy stays `_MERGE_OR_RERUN`."
          - member: "a kept adopt over a push recorded in `READY_FOR_REVIEW`"
            driven_by: tests/test_scheduler.py::test_a_stack_order_names_a_kept_adopts_untrusted_push_and_the_adopt_remedy
          - member: no push at all
            driven_by: "The adopted text keys on `pushed_in_state` being `None` alone, so a stale row with no push at all reads as adopted."
          - member: "a push recorded in `READY_FOR_REVIEW`, a url, and no adopt"
            driven_by: "The adopted text keys on a resolved `pushed_sha` alone, so a row whose push was recorded in an earlier state reads as adopted."
          - member: "an untrusted push of `abc`, a sha that does not resolve"
            driven_by: "The adopted text keys on `pushed_in_state` being `None` and a truthy `pushed_sha`, so an untrusted push of `abc` reads as adopted."
      - set: the `STALE_PUSH_STATES` states
        members:
          - member: "`REBUTTAL_UNJUDGED`"
            driven_by: tests/test_scheduler.py::test_a_stack_order_names_a_kept_adopts_untrusted_push_and_the_adopt_remedy
          - member: "`REVIEW_INCOMPLETE`"
            driven_by: "The adopted text applies to `REBUTTAL_UNJUDGED` alone, so a `REVIEW_INCOMPLETE` row keeps the old text."
      - set: the parts of the adopted reason
        members:
          - member: the cause
            driven_by: tests/test_scheduler.py::test_a_stack_order_names_a_kept_adopts_untrusted_push_and_the_adopt_remedy
          - member: the remedy
            driven_by: "The remedy drops merging: run `saffron adopt <dep> <pr>` once its head re-gates green."
  - claim: >-
      `task._resolve_stacked_on`'s one-parent stale refusal names a head
      that a kept `saffron adopt` recorded untrusted. For a newest row in
      either `STALE_PUSH_STATES` state with `pushed_in_state` `None` and a
      resolved `pushed_sha`, it raises `_StackingRefused` whose reason is
      exactly "<parent> is <state> and its latest push was adopted and is
      untrusted". A stale row with no push, with its push recorded in an
      earlier state, or with an untrusted push whose `pushed_sha` is not a
      resolved sha, such as `abc`, still raises exactly "<parent> is
      <state> and its latest run pushed nothing". A kept-adopt row whose spec already has
      a `MERGED` row is not refused, and the resolver fetches its branch.
      The witness drives each shape with no `gh` and with a `gh` that
      answers the pull request open.
    witness: tests/test_task.py::test_a_one_parent_refusal_names_a_kept_adopts_untrusted_push
    wrong_versions:
      - "The adopted text keys on `pushed_in_state` being `None` alone, so a stale row with no push at all reads as adopted."
      - "The adopted text keys on a truthy `pushed_sha` alone, so a row whose push was recorded in an earlier state reads as adopted."
      - "The adopted text applies to `REBUTTAL_UNJUDGED` alone."
      - "The adopted refusal is raised ahead of the landed check, so a kept-adopt parent that already landed by a `MERGED` row is refused."
      - "The adopted text applies only when no `gh` is passed."
      - "The adopted text drops the state: \"<parent> is stale and its latest push was adopted and is untrusted\"."
      - "The adopted text keys on `pushed_in_state` being `None` and a truthy `pushed_sha`, so an untrusted push of `abc` reads as adopted."
    covers:
      - set: the stale row shapes the refusal meets
        members:
          - member: "a kept adopt over no earlier push"
            driven_by: "The adopted text applies to `REBUTTAL_UNJUDGED` alone."
          - member: "a kept adopt over a push recorded in `READY_FOR_REVIEW`"
            driven_by: tests/test_task.py::test_a_one_parent_refusal_names_a_kept_adopts_untrusted_push
          - member: no push at all
            driven_by: "The adopted text keys on `pushed_in_state` being `None` alone, so a stale row with no push at all reads as adopted."
          - member: "a push recorded in `READY_FOR_REVIEW`, and no adopt"
            driven_by: "The adopted text keys on a truthy `pushed_sha` alone, so a row whose push was recorded in an earlier state reads as adopted."
          - member: "a kept adopt whose spec has a `MERGED` row"
            driven_by: "The adopted refusal is raised ahead of the landed check, so a kept-adopt parent that already landed by a `MERGED` row is refused."
          - member: "an untrusted push of `abc`, a sha that does not resolve"
            driven_by: "The adopted text keys on `pushed_in_state` being `None` and a truthy `pushed_sha`, so an untrusted push of `abc` reads as adopted."
      - set: the `STALE_PUSH_STATES` states
        members:
          - member: "`REBUTTAL_UNJUDGED`"
            driven_by: "The adopted text drops the state: \"<parent> is stale and its latest push was adopted and is untrusted\"."
          - member: "`REVIEW_INCOMPLETE`"
            driven_by: "The adopted text applies to `REBUTTAL_UNJUDGED` alone."
      - set: the `gh` modes
        members:
          - member: no `gh`
            driven_by: tests/test_task.py::test_a_one_parent_refusal_names_a_kept_adopts_untrusted_push
          - member: "a `gh` that answers open"
            driven_by: "The adopted text applies only when no `gh` is passed."
    positive_case: >-
      The landed row's not-refused clause is seen through the same call:
      the fetch double records the kept-adopt head, so the resolver
      reached the fetch, and every other row in the same loop raises.
  - claim: >-
      The comment above `STALE_PUSH_STATES` in `saffron/scheduler.py`
      names none of the modules or functions that read the set. It still
      says a row in either state needs a push recorded in that same state.
      The witness finds the readers itself, by `ast` over every module
      under `saffron/`. A reader is each module that imports the name from
      `saffron.scheduler`, by its stem, and each function whose body names
      it, by its name. It asserts that this set is not empty, and that no
      member appears as a whole word in the comment.
    witness: tests/test_scheduler.py::test_the_comment_above_stale_push_states_names_none_of_its_readers
    wrong_versions:
      - "The comment keeps its base second line, naming `_stale_push_state`, `reconcile` and `phases/package.py`."
      - "The comment adds `cli._adopt` to the base list."
      - "The comment names `_stale_push_state` alone."
      - "The comment names `_adopt`, `_outcome_facts` and `push_unpackaged_work`, the functions outside `scheduler.py` that read the set."
      - "The comment names the importing modules: `reconcile`, `cli`, `migrate` and `package`."
      - "The whole comment is deleted, its first line included."
    covers:
      - set: the readers of `STALE_PUSH_STATES` at base
        members:
          - member: "`_stale_push_state`"
            driven_by: "The comment names `_stale_push_state` alone."
          - member: "`reconcile`, its importing module"
            driven_by: "The comment keeps its base second line, naming `_stale_push_state`, `reconcile` and `phases/package.py`."
          - member: "`package`, its importing module"
            driven_by: "The comment names the importing modules: `reconcile`, `cli`, `migrate` and `package`."
          - member: "`cli`, its importing module"
            driven_by: "The comment names the importing modules: `reconcile`, `cli`, `migrate` and `package`."
          - member: "`migrate`, its importing module"
            driven_by: "The comment names the importing modules: `reconcile`, `cli`, `migrate` and `package`."
          - member: "`_adopt` in `cli.py`"
            driven_by: "The comment adds `cli._adopt` to the base list."
          - member: "`_outcome_facts` in `record/migrate.py`"
            driven_by: "The comment names `_adopt`, `_outcome_facts` and `push_unpackaged_work`, the functions outside `scheduler.py` that read the set."
          - member: "`push_unpackaged_work` in `phases/package.py`"
            driven_by: "The comment names `_adopt`, `_outcome_facts` and `push_unpackaged_work`, the functions outside `scheduler.py` that read the set."
    positive_case: >-
      The witness feeds the base comment's second line, as a literal,
      through the same whole-word match, and asserts the match is not
      empty. So the empty match on the comment at head comes from a
      matcher that sees a name.
  - claim: >-
      `push_unpackaged_work`'s docstring in `saffron/phases/package.py`
      and `saffron/record/migrate.py`'s module docstring each name
      `STALE_PUSH_STATES`, or both `REBUTTAL_UNJUDGED` and
      `REVIEW_INCOMPLETE`. The witness reads each with
      `ast.get_docstring(node, clean=False)` over its source file, as the
      `prose` gate does. `push_unpackaged_work`'s docstring is ten lines or
      fewer, counted as that gate counts them: split on newlines, each line
      wider than 88 characters counted as the lines it wraps to.
    witness: tests/test_scheduler.py::test_each_text_listing_the_stale_push_states_names_the_set_or_both
    wrong_versions:
      - "`migrate.py`'s module docstring still names `REBUTTAL_UNJUDGED` alone."
      - "`push_unpackaged_work`'s docstring is cut to ten lines but lists `REBUTTAL_UNJUDGED` alone among the other-row states."
      - "`push_unpackaged_work`'s docstring adds `REVIEW_INCOMPLETE` to its list and stays at its base length."
    covers:
      - set: the texts that list the stale push states
        members:
          - member: "`push_unpackaged_work`'s docstring"
            driven_by: "`push_unpackaged_work`'s docstring is cut to ten lines but lists `REBUTTAL_UNJUDGED` alone among the other-row states."
          - member: "`migrate.py`'s module docstring"
            driven_by: "`migrate.py`'s module docstring still names `REBUTTAL_UNJUDGED` alone."
      - set: what the witness measures of `push_unpackaged_work`'s docstring
        members:
          - member: it names the set or both states
            driven_by: "`push_unpackaged_work`'s docstring is cut to ten lines but lists `REBUTTAL_UNJUDGED` alone among the other-row states."
          - member: its length
            driven_by: "`push_unpackaged_work`'s docstring adds `REVIEW_INCOMPLETE` to its list and stays at its base length."
  - claim: >-
      `_stack_base_candidate` still refuses a stale `REBUTTAL_UNJUDGED`
      row as `SA-0330` built it.
    witness: tests/test_scheduler.py::test_a_stack_order_refuses_a_child_whose_stack_base_pushed_nothing_in_its_latest_run
    preserves: true
  - claim: >-
      `_stack_base_candidate` still refuses a stale `REVIEW_INCOMPLETE`
      row as `SA-0408` built it.
    witness: tests/test_scheduler.py::test_a_stack_order_refuses_a_child_whose_review_incomplete_stack_base_pushed_nothing
    preserves: true
  - claim: >-
      The one-parent resolver still refuses a stale `REBUTTAL_UNJUDGED`
      parent, and still stacks on one that already landed, as `SA-0330`
      built it.
    witness: tests/test_cli.py::test_a_child_of_a_rebuttal_unjudged_parent_stacks_only_on_its_latest_runs_push
    preserves: true
  - claim: >-
      The multi-parent refusal still names each stale parent, as
      `SA-0330` built it.
    witness: tests/test_cli.py::test_a_multi_parent_child_is_refused_for_any_open_parent_whose_latest_run_pushed_nothing
    preserves: true
---

## Context

Backlog item **b-10db37**, with **b-69f30d** and **b-ce832b**. b-10db37
came from the spec loop's session 88. b-69f30d came from session 86, and
b-ce832b from session 79.

**A kept adopt leaves a push in no state.** `_adopt` reads
`STALE_PUSH_STATES` (`saffron/cli.py:3330-3334`). For a state in it, adopt
records the url, then the head with `trusted=False`. That write sets
`pushed_sha` and sets `pushed_in_state` to `NULL`
(`saffron/ledger.py:1026-1031`). A re-gate that is not green on the
adopted head keeps the state.

**The refusals then call that push nothing.** `_stale_push_state` is true
for a row in either state whose `pushed_in_state` differs from its state,
`None` included (`saffron/scheduler.py:178-185`). Three refusals read it.
This spec takes the two below. The third is in Out of scope.

- `_stack_base_candidate` returns the cause "{dep}'s newest waiting task
  is {state} and its latest run pushed nothing" with the remedy
  `_MERGE_OR_RERUN` (`saffron/scheduler.py:1297-1302`). That remedy is
  "merge it, or rerun it" (`saffron/scheduler.py:1269`).
  `_stack_dependency_reason` joins them as "{reason} — {cause}, so
  {remedy}" (`saffron/scheduler.py:1425-1428`).
- `_resolve_stacked_on`'s one-parent path raises `_StackingRefused` with
  "{parent_id} is {state} and its latest run pushed nothing", unless
  `_parent_landed` finds the parent landed
  (`saffron/task.py:594-600`). This check sits after the `gh` branch, so
  it runs in both `gh` modes (`saffron/task.py:543-591`).

The row holds the adopted url and head, so "pushed nothing" is false
there. The scan's remedy omits `saffron adopt`, and the resolver's
refusal carries no remedy. The scan's only adopt remedy is for a row
with no url (`saffron/scheduler.py:1309-1313`). It spells the pull
request as a literal `<pr>`.

**The comment above `STALE_PUSH_STATES` names three readers**
(`saffron/scheduler.py:173-175`). They are `_stale_push_state`,
`reconcile`'s `MERGE_ONLY_STATES` and the push guard in
`phases/package.py`. Two more import the set. `cli.py` imports it
(`saffron/cli.py:71`) and reads it in `_adopt`
(`saffron/cli.py:3332`). `record/migrate.py` imports it
(`saffron/record/migrate.py:49`) and reads it in `_outcome_facts`
(`saffron/record/migrate.py:628`).

**Two texts list the stale states without `REVIEW_INCOMPLETE`.** A
grep of `saffron/` found them. It read each `REBUTTAL_UNJUDGED` line that
lacks `REVIEW_INCOMPLETE`. The
comment above `_ADOPTABLE_STATES`, b-ce832b's third, names both now.
`push_unpackaged_work`'s docstring lists the states its guard refuses
(`saffron/phases/package.py:1175-1179`). It names `CHANGES_REQUESTED`,
`APPROVED`, `REBUTTAL_UNJUDGED` and `EXHAUSTED`. The
guard itself reads `STALE_PUSH_STATES` (`saffron/phases/package.py:1258-1268`).
That docstring runs from `saffron/phases/package.py:1165` to `:1195`,
past the ten lines the `prose` gate allows
(`.saffron/gates/prose.py:69`, `.saffron/gates/prose.py:367-388`).
`migrate.py`'s module docstring says a row that pushed in
`REBUTTAL_UNJUDGED` reads as refused (`saffron/record/migrate.py:4-5`).
A module docstring is exempt from the length rule
(`.saffron/gates/prose.py:68`).

## Problem

1. **Name the adopted push in `_stack_base_candidate`.** Take a stale row
   whose `pushed_in_state` is `None`, with a resolved `pushed_sha`. It
   gets the cause "{dep}'s newest waiting task is {state} and its latest
   push was adopted and is untrusted". Its remedy is "merge it, or run
   `saffron adopt {dep} <pr>` once its head re-gates green". A merge still
   admits the dependents (`CONTEXT.md:996-997`), so the remedy keeps it.
   It says no "again", because a row older than the column, or a migrated
   one, was never adopted. Any other stale row keeps its base cause and
   `_MERGE_OR_RERUN`. Read "resolved"
   the way the scan already does, with `_RESOLVED_SHA`
   (`saffron/scheduler.py:97`, `saffron/scheduler.py:1303`).
2. **Name it in `_resolve_stacked_on` too.** The stale branch that
   follows the landed check is `saffron/task.py:594-600`. There the same
   row raises
   "{parent_id} is {state} and its latest push was adopted and is
   untrusted". Every other stale row keeps its base text. The landed
   exception still comes first, so a landed parent is never refused.
   Put the row test in one predicate beside `_stale_push_state` and read
   it from both places, as `task.py` already imports `_stale_push_state`
   (`saffron/task.py:118-128`). Leave `_stale_push_state` itself as it
   is. A ledger test maps the `pushed_in_state` column to it by name and
   reads its code for that name (`tests/test_ledger.py:1160`,
   `tests/test_ledger.py:1243-1244`). So do not make it call the new
   predicate.
3. **Fix the two comments that the new remedy makes false.** The comment
   at `saffron/scheduler.py:1266-1267` counts three remedies and one adopt
   remedy built inline. Keep it to two lines. `_stack_base_candidate`'s
   docstring says a stale row refuses as `_MERGE_OR_RERUN`
   (`saffron/scheduler.py:1285-1286`). It sits at the ten-line limit, so
   reword it within its lines.
4. **Drop the reader list above `STALE_PUSH_STATES`.** Delete the second
   comment line at `saffron/scheduler.py:174`, or rewrite it to name no
   reader. Keep the first line, which says what the set means.
5. **Name the set in both docstrings.** Rewrite `push_unpackaged_work`'s
   docstring to ten lines or fewer. It keeps what a caller needs: the
   branch, the guard's refusals with `STALE_PUSH_STATES` named, the
   `scope` bound, that it writes only `ledger.record_push`, and that it
   never raises. In `migrate.py`'s module docstring, name
   `STALE_PUSH_STATES` or both states in place of `REBUTTAL_UNJUDGED`.

## Out of scope

- **The multi-parent refusal.** `_resolve_multi_parent` still says
  "{pronoun} latest run pushed nothing" for an adopted parent
  (`saffron/task.py:445-451`). The operator scoped this spec to the two
  refusals above, so a backlog item takes it.
- **The skill's own text.** b-10db37 also names the driver's
  `_HALT_GUIDANCE` and `.claude/skills/run-saffron-spec-loop/GOTCHAS.md`.
  Both are skill text, which the delegate edits by hand. `.claude/**`
  stays forbidden.
- **The same shorthand in prose.** `CONTEXT.md:200`, `DESIGN.md:470`,
  `DESIGN.md:501` and `docs/adr/0007-a-stack-batch-runs-the-spec-dag-and-writes-its-own-follow-ups.md:47`
  say such a parent's latest run pushed nothing. So does the comment at
  `saffron/scheduler.py:156`. The refusal still holds for an adopted
  push. Only its wording moves, so they stay as they are.
- **`saffron/cli.py` and `saffron/reconcile.py`.** Sibling `SA-0462` edits
  both in the same batch. `SA-0455` already rewrote the comment above
  `_ADOPTABLE_STATES` (`saffron/cli.py:3191-3192`), b-ce832b's third text.
- **Rows that read as adopted without an adopt.** The `pushed_in_state`
  column was added to existing ledgers with no value
  (`saffron/ledger.py:440-452`). A stale row of that age with a pushed sha
  reads as adopted. So does a migrated stale row with a url, which gets an
  untrusting push (`saffron/record/migrate.py:611-634`). The operator
  settled the row test, so this spec keeps it.

## Notes for the agent

**This is an edit to existing code.** Criteria 1 and 2 change two
refusals that exist. Criteria 3 and 4 change a comment and two
docstrings. The operator pushes mutants once this spec merges. No
refusal is added or widened, so no spec needs retiring first.

**Write each witness as a new plain `def`**, in the file its node id
names. Import any name the change adds inside the test body, never at
module scope. The reverted suite then fails the test rather than failing
to collect it.

**Seed a kept adopt in `_adopt`'s own order.** Call
`ledger.adopt_pull_request(task_id, url)`, then
`ledger.record_push(task_id, sha, trusted=False)`. For the shape over an
earlier push, first set `READY_FOR_REVIEW` and record a trusted push
with a url, then set the stale state. Give the earlier-push row with no
adopt a url too. The url-keyed wrong version passes without one.
`set_task_package` records the push and the url together. A `stack=True` scan reads a pushed sha only as forty
or sixty-four lowercase hex digits, so give each fake head that shape.
`_task_at` and `set_task_package` (`tests/test_scheduler.py:50`,
`tests/test_scheduler.py:59`) seed the scheduler's rows. Measured on the
prototype: ten children in one `stack=True` scan each refuse alone.

**Seed the unresolved row the same way.** Call `adopt_pull_request`, then
`record_push(task_id, "abc", trusted=False)`. Its `pushed_in_state` is
`None` and its `pushed_sha` is truthy, so only the resolved-sha half of
the row test tells it from an adopted row.

**Assert the scheduler's reason by its tail.** Each reason ends "— " plus
the cause, ", so " and the remedy. The prototype asserted
`reason.endswith(tail)` and one " — " per reason.

**Drive the resolver directly.** Build each row with `upsert_repo`,
`create_run` and `create_task`, one ledger file per row. Pass
`mirror=tmp_path` and no `base_sha`. `_parent_landed` then answers from
`MERGED` rows alone and runs no git (`saffron/task.py:351-354`). For the
`gh` mode, pass a callable returning a `subprocess.CompletedProcess` whose stdout is
`{"state": "OPEN", "reviewDecision": null}`. For the landed row, create
the `MERGED` row first, and replace `task_module._fetch_parent_head` with
a double that records the sha it was handed.

**Find the readers in the comment witness from the source.** Use `ast`
over `saffron/**/*.py`. A module counts when an `ImportFrom` of
`saffron.scheduler` names `STALE_PUSH_STATES`, by its stem. A function
in any module under `saffron/`, `scheduler.py` included, counts when its
body holds an `ast.Name` with that id, by its name.
Assert only that the set is not empty. Never assert that a given module
is in it, since sibling `SA-0462` edits `cli.py` and `reconcile.py`. Read the comment as the block of
`#` lines directly above the line starting `STALE_PUSH_STATES =`. Match a
reader as a whole word with `re.escape`. First hold the base comment's second
line as a literal in the test. Assert the same match finds a reader in
it. Assert too that
the comment at head still holds the words "same state".

**The docstring witness reads the source.** Parse
`saffron/phases/package.py` and `saffron/record/migrate.py` with `ast`.
Read `push_unpackaged_work`'s and the module's docstrings with
`ast.get_docstring(node, clean=False)`, as the `prose` gate does
(`.saffron/gates/prose.py:376`). Python 3.13 and later dedent `__doc__`,
so `__doc__` is not the text the gate measures.

**Measured on the prototype.** The source diff came to 400 changed tokens
outside `tests/`. `push_unpackaged_work`'s rewrite took
`saffron/phases/package.py`'s `prose` count from 150 hits to 118.
`scheduler.py` and `task.py` held theirs. Every wrong version above
failed its own witness, each on the row or text it names.
