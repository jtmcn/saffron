---
id: SA-0462
title: "`reconcile` reads a pull request merged off the default branch as merged, `saffron adopt` cannot move its task to the next one, and a kept `ORPHANED` row is never asked"
type: bug
priority: 2
estimated_lines: 115
estimate_measured: true
touches:
  - saffron/reconcile.py
  - saffron/cli.py
  - tests/test_reconcile.py
  - tests/test_cli.py
  - tests/test_loop_reconciles_first.py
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
  - saffron/task.py
  - saffron/ledger.py
  - saffron/regate.py
  - saffron/batch.py
  - saffron/finish.py
  - saffron/phases/**
  - saffron/record/**
  - saffron/gates/**
  - saffron/cell/**
  - saffron/repos/**
  - tests/test_scheduler.py
  - tests/test_task.py
  - tests/test_session.py
  - tests/test_regate.py
  - tests/test_adopt_stack_layer.py
  - tests/test_spec_loop_driver.py
  - tests/test_queued_specs.py
budget_usd: 52
max_attempts: 3
max_turns: 240
risk: standard
acceptance:
  - claim: >-
      `reconcile` moves a row to `MERGED` on a `MERGED` answer only when the
      default branch holds the pull request's merge commit. A merge into the
      default branch moves it. So does a merge into another base whose merge
      commit the default branch holds, the shape of a landed stack layer. A
      merge into another base whose merge commit the default branch lacks
      leaves the row in its state with no merged head. The result names the
      task and that base, and leaves it out of the unasked list. This holds
      for a row in each state `reconcile` asks about. An answer the check
      cannot trust leaves the row as it was and counts it unasked, and
      nothing raises out of the loop. That covers a missing base, or a
      missing merge commit on a merge into another base. A merge into the
      default branch moves the row whether or not its merge commit is
      present. It also covers a failed compare and an unknown compare status.
      So does a `gh repo view` that fails, prints no JSON, prints a list, or
      answers a null `defaultBranchRef` or a null name inside it. So does a `pr_url` the check cannot split
      into a repo url, with no pull number at its end or no owner and repo in its path.
      The witness's default branch is not `main`.
    witness: tests/test_reconcile.py::test_a_pull_request_merged_off_the_default_branch_leaves_its_task_as_it_was
    wrong_versions:
      - "A `MERGED` answer moves the row whatever its base, as at base."
      - "The result names the default branch rather than the base the pull request merged into."
      - "A base other than the default branch leaves the row, whatever the compare answers, so a landed stack layer never moves."
      - "The check compares the pull request's head commit, not its merge commit, so a squash merge into another base reads as off the default branch."
      - "A failed compare reads as on the default branch, so the row moves."
      - "A failed compare reads as off the default branch, so the row is named as merged elsewhere rather than unasked."
      - "A missing `baseRefName` reads as the default branch, so the row moves."
      - "A default branch `gh` cannot name reads as `main`."
      - "A compare status of `identical` reads as off the default branch."
      - "A compare status of `diverged` reads as on the default branch."
      - "An unknown compare status reads as off the default branch."
      - "A missing merge commit on a merge into another base reads as on the default branch."
      - "The check runs for `PR_PENDING_STATES` alone, so an `EXHAUSTED` or other merge-only row still moves on a merge off the default branch."
      - "A row left off the default branch still has its merged head recorded."
      - "A row left off the default branch is also counted unasked."
      - "A `gh repo view` body that is not JSON, or not the expected shape, raises out of the loop."
      - "A merge into the default branch with no merge commit counts unasked rather than moving."
      - "The url split raises out of the loop on a `pr_url` it cannot split."
      - "`gh repo view` is asked with the uncut pull request url, which real `gh` refuses."
      - "The compare path puts the merge commit before the default branch."
      - "The compare path names `main` rather than the default branch `gh` named."
    covers:
      - set: the answers about a merged pull request
        members:
          - member: base is the default branch
            driven_by: tests/test_reconcile.py::test_a_pull_request_merged_off_the_default_branch_leaves_its_task_as_it_was
          - member: base is the default branch, no merge commit
            driven_by: "A merge into the default branch with no merge commit counts unasked rather than moving."
          - member: another base, compare `behind` (a landed stack layer)
            driven_by: "A base other than the default branch leaves the row, whatever the compare answers, so a landed stack layer never moves."
          - member: another base, compare `identical`
            driven_by: "A compare status of `identical` reads as off the default branch."
          - member: another base, squash merge whose head the default branch lacks and whose merge commit it holds
            driven_by: "The check compares the pull request's head commit, not its merge commit, so a squash merge into another base reads as off the default branch."
          - member: another base, compare `ahead`
            driven_by: "A `MERGED` answer moves the row whatever its base, as at base."
          - member: another base, compare `diverged`
            driven_by: "A compare status of `diverged` reads as on the default branch."
          - member: compare fails
            driven_by: "A failed compare reads as on the default branch, so the row moves."
          - member: compare prints an unknown status
            driven_by: "An unknown compare status reads as off the default branch."
          - member: no `baseRefName`
            driven_by: "A missing `baseRefName` reads as the default branch, so the row moves."
          - member: no merge commit, another base
            driven_by: "A missing merge commit on a merge into another base reads as on the default branch."
          - member: "`gh repo view` fails"
            driven_by: "A default branch `gh` cannot name reads as `main`."
          - member: "`gh repo view` prints no JSON, a list, a null `defaultBranchRef`, or a null name inside it"
            driven_by: "A `gh repo view` body that is not JSON, or not the expected shape, raises out of the loop."
          - member: "a `pr_url` with no pull number at its end, or no owner and repo in its path"
            driven_by: "The url split raises out of the loop on a `pr_url` it cannot split."
      - set: the commands the check sends
        members:
          - member: "`gh repo view` with the cut repo url"
            driven_by: "`gh repo view` is asked with the uncut pull request url, which real `gh` refuses."
          - member: "the compare path's two operands, in order"
            driven_by: "The compare path puts the merge commit before the default branch."
          - member: "the compare path's default branch, read from `gh`"
            driven_by: "The compare path names `main` rather than the default branch `gh` named."
      - set: the states `reconcile` asks about
        members:
          - member: "`READY_FOR_REVIEW`, `APPROVED`, `CHANGES_REQUESTED`"
            driven_by: tests/test_reconcile.py::test_a_pull_request_merged_off_the_default_branch_leaves_its_task_as_it_was
          - member: "`EXHAUSTED`, `NOT_IMPLEMENTED`, `ORPHANED`, `REBUTTAL_UNJUDGED`, `REVIEW_INCOMPLETE`"
            driven_by: "The check runs for `PR_PENDING_STATES` alone, so an `EXHAUSTED` or other merge-only row still moves on a merge off the default branch."
      - set: what a left row keeps
        members:
          - member: its state
            driven_by: "A `MERGED` answer moves the row whatever its base, as at base."
          - member: no merged head
            driven_by: "A row left off the default branch still has its merged head recorded."
          - member: out of the unasked list
            driven_by: "A row left off the default branch is also counted unasked."
          - member: named in the result with the base it merged into
            driven_by: "The result names the default branch rather than the base the pull request merged into."
    positive_case: >-
      The same call moves the on-default, `behind`, `identical` and squash
      rows to `MERGED` and reads a merged head on each, through the same
      state and `merged_head_sha` reads that see the left rows unchanged. The
      untrusted answers are read through the result's `unasked` list, which
      names each of them.
  - claim: >-
      `saffron reconcile` prints one line for a task whose pull request
      merged off the default branch. The line names the task and the base it
      merged into, and the row stays as it was. The task gets no `→ MERGED`
      line. A scan whose only news is such a task does not print
      `reconcile: nothing moved`.
    witness: tests/test_cli.py::test_reconcile_names_the_base_a_pull_request_merged_into_off_the_default_branch
    wrong_versions:
      - "`_print_reconcile_summary` prints nothing for a task merged off the default branch."
      - "The line names the task but not the base it merged into."
      - "A scan whose only news is a task merged off the default branch still prints `reconcile: nothing moved`."
      - "The task is printed with a `→ MERGED` line."
    covers:
      - set: the scans the witness reads
        members:
          - member: beside a landed layer that moves to `MERGED`
            driven_by: "The task is printed with a `→ MERGED` line."
          - member: alone, with nothing else moving
            driven_by: "A scan whose only news is a task merged off the default branch still prints `reconcile: nothing moved`."
    positive_case: >-
      The same output carries the landed layer's `→ MERGED` line, read by the
      same line match that finds no such line for the left task. The second
      scan prints the left task's line again, so the missing `nothing moved`
      line is read from output that printed.
  - claim: >-
      `reconcile` asks about a kept `ORPHANED` row that carries a `pr_url`, as
      it asks about the `REBUTTAL_UNJUDGED` and `EXHAUSTED` rows. A merge into
      the default branch moves all three to `MERGED`. A closed, open,
      changes-requested or ready answer leaves an `ORPHANED` row
      `ORPHANED`. An `ORPHANED` row with no `pr_url` is not asked.
    witness: tests/test_reconcile.py::test_a_kept_orphaned_row_with_a_pull_request_moves_only_on_a_merge
    wrong_versions:
      - "`ORPHANED` stays out of the states `reconcile` asks, as at base."
      - "`ORPHANED` joins `PR_PENDING_STATES`, so a closed answer writes `REJECTED` and a ready one `APPROVED`."
      - "An `ORPHANED` row is asked even with no `pr_url`."
    covers:
      - set: the answers about a kept `ORPHANED` row's pull request
        members:
          - member: merged into the default branch
            driven_by: "`ORPHANED` stays out of the states `reconcile` asks, as at base."
          - member: closed
            driven_by: "`ORPHANED` joins `PR_PENDING_STATES`, so a closed answer writes `REJECTED` and a ready one `APPROVED`."
          - member: open with changes requested
            driven_by: tests/test_reconcile.py::test_a_kept_orphaned_row_with_a_pull_request_moves_only_on_a_merge
          - member: open and marked ready
            driven_by: tests/test_reconcile.py::test_a_kept_orphaned_row_with_a_pull_request_moves_only_on_a_merge
          - member: open draft
            driven_by: tests/test_reconcile.py::test_a_kept_orphaned_row_with_a_pull_request_moves_only_on_a_merge
      - set: the kept rows beside it
        members:
          - member: "`REBUTTAL_UNJUDGED`"
            driven_by: tests/test_reconcile.py::test_a_kept_orphaned_row_with_a_pull_request_moves_only_on_a_merge
          - member: "`EXHAUSTED`"
            driven_by: tests/test_reconcile.py::test_a_kept_orphaned_row_with_a_pull_request_moves_only_on_a_merge
          - member: "`ORPHANED` with no `pr_url`"
            driven_by: "An `ORPHANED` row is asked even with no `pr_url`."
    positive_case: >-
      The fake `gh` records every url `gh pr view` is asked about. The same
      list that holds no call for the bare `ORPHANED` row holds one for each
      row with a `pr_url`, and that count equals the rows with one.
  - claim: >-
      `saffron adopt SA-NNNN <pr>` moves a spec's newest task off a carried
      pull request that GitHub reports `MERGED` into a branch whose merge
      commit the default branch lacks. It records the named pull request in
      its place and prints a line naming the carried one and its base. It
      then goes on as adopt does at base: a `READY_FOR_REVIEW` task runs no
      re-gate, and a task in each other state adopt takes re-gates once. This
      holds for every state in `_ADOPTABLE_STATES`, under a compare of
      `ahead` and of `diverged`. Any other answer about the carried pull
      request keeps today's refusal: exit 1, both urls printed, no write and
      no re-gate. That covers open, closed, merged into the default branch,
      a landed stack layer, `identical`, a failed `gh pr view`, a failed
      compare, and a default branch `gh` cannot name. Adopt asks about the
      carried url only when it differs from the named one. Re-adopting the
      url a task carries asks `gh` nothing but the named pull request.
    witness: tests/test_cli.py::test_adopt_moves_a_task_off_a_pull_request_merged_off_the_default_branch
    wrong_versions:
      - "Adopt refuses any carried url other than the named one, as at base."
      - "Adopt moves off any carried pull request GitHub reports `MERGED`, whatever its base."
      - "Adopt moves off a carried pull request GitHub reports `CLOSED`."
      - "Adopt moves off a carried pull request `gh` cannot describe."
      - "A failed compare reads as off the default branch, so adopt moves."
      - "A default branch `gh` cannot name reads as `main`, so adopt moves."
      - "Adopt reads the base name alone, so it moves off a landed stack layer."
      - "Adopt moves on a compare of `ahead` but not `diverged`."
      - "Adopt records the new url and returns, so no state but `READY_FOR_REVIEW` re-gates."
      - "Adopt's line names neither the carried url nor its base."
      - "Adopt's line names the carried url but not its base."
      - "`cli.py` restates the compare's status set and reads `identical` as off the default branch."
      - "Adopt asks about the carried url even when it is the named one."
    covers:
      - set: the states adopt takes
        members:
          - member: "`READY_FOR_REVIEW`, no re-gate"
            driven_by: tests/test_cli.py::test_adopt_moves_a_task_off_a_pull_request_merged_off_the_default_branch
          - member: "`EXHAUSTED`, `MERGE_FAILED`, `NOT_IMPLEMENTED`, `ORPHANED`, `REBUTTAL_UNJUDGED`, `REVIEW_INCOMPLETE`, one re-gate each"
            driven_by: "Adopt records the new url and returns, so no state but `READY_FOR_REVIEW` re-gates."
      - set: the carried answers that move the task
        members:
          - member: merged, another base, compare `ahead`
            driven_by: "Adopt refuses any carried url other than the named one, as at base."
          - member: merged, another base, compare `diverged`
            driven_by: "Adopt moves on a compare of `ahead` but not `diverged`."
      - set: the carried answers that keep the refusal
        members:
          - member: open
            driven_by: tests/test_cli.py::test_adopt_moves_a_task_off_a_pull_request_merged_off_the_default_branch
          - member: closed
            driven_by: "Adopt moves off a carried pull request GitHub reports `CLOSED`."
          - member: merged into the default branch
            driven_by: "Adopt moves off any carried pull request GitHub reports `MERGED`, whatever its base."
          - member: merged into another base, compare `behind`
            driven_by: "Adopt reads the base name alone, so it moves off a landed stack layer."
          - member: merged into another base, compare `identical`
            driven_by: tests/test_cli.py::test_adopt_moves_a_task_off_a_pull_request_merged_off_the_default_branch
          - member: "`gh pr view` fails"
            driven_by: "Adopt moves off a carried pull request `gh` cannot describe."
          - member: compare fails
            driven_by: "A failed compare reads as off the default branch, so adopt moves."
          - member: "`gh repo view` fails"
            driven_by: "A default branch `gh` cannot name reads as `main`, so adopt moves."
      - set: the carried urls adopt meets
        members:
          - member: another url, asked about
            driven_by: tests/test_cli.py::test_adopt_moves_a_task_off_a_pull_request_merged_off_the_default_branch
          - member: the named url itself, asked about nothing
            driven_by: "Adopt asks about the carried url even when it is the named one."
    positive_case: >-
      The same witness first moves a task in each state through the same
      `_task_row` read and the same `_FakeRegate` spy. The read sees the new
      url, and the spy records one call for each state but
      `READY_FOR_REVIEW`. So the unchanged rows and the empty spy on the
      refused adopts come from instruments that saw writes.
  - claim: >-
      A `MERGED` row stays `MERGED` across two scans that each skip it.
    witness: tests/test_reconcile.py::test_a_merged_task_never_moves_again
    preserves: true
---

## Context

Backlog items **b-72892c** and **b-bad3b0**, both tier 2. The operator
settled their scope as one spec.

**What GitHub says about a stack layer, measured on 2026-11-30.**
`gh pr view <url> --json state,baseRefName,mergeCommit,headRefOid`
answered these for this repo:

| Pull request | `state` | `baseRefName` | merge commit on `main` now |
|---|---|---|---|
| #1360 (`SA-0445`) | `MERGED` | `main` | yes |
| #1361 (`SA-0444`) | `MERGED` | `saffron/SA-0446` | yes |
| #1362 (`SA-0446`) | `MERGED` | `saffron/SA-0445` | yes, since 11-30 00:04 UTC |
| #1363 (`SA-0446`) | `MERGED` | `saffron/SA-0445` | yes |
| #1349 (`SA-0447`) | `MERGED` | `saffron/SA-0443` | yes |
| #1375 (loop docs) | `MERGED` | `saffron/batch-113-finish` | yes, it is `main`'s head |

So a base other than the default branch is the normal shape of a landed
stack layer. What sets #1362 apart is time. GitHub marked it merged into
`saffron/SA-0445` at 2026-11-29 19:02 UTC, when a restack put its head there.
The stack's bottom layer, #1360, merged into `main` at 11-30 00:04 UTC. Any
`reconcile` in those five hours read #1362's task as merged with nothing on
`main`. b-72892c
names the base `saffron/SA-0444`. The measured base is `saffron/SA-0445`.

A squash merge's head is not on the default branch. #51, squash-merged
into `main`, answered a `mergeCommit` that differs from its `headRefOid`.
So the commit to check is `mergeCommit.oid`, never the head.

**Asking whether the default branch holds a commit, measured the same
day.** `gh repo view https://github.com/jtmcn/saffron --json defaultBranchRef`
printed `{"defaultBranchRef":{"name":"main"}}`. It took the slug form too.
It refused a pull request url (`invalid path`). `gh api
repos/jtmcn/saffron/compare/main...<sha> --jq .status` printed `behind` for
#1362's merge commit, `identical` for `main` itself, and `diverged` for
#1371's unmerged head. It exited 1 with HTTP 404 for a sha GitHub does
not hold. A compare from `main`'s previous head to its current head
printed `ahead`. `behind` and `identical` mean the default branch holds
the commit. All of this was measured on the host's `gh` 2.106.0. The
cell's tests fake every `gh` call, so no cell runs `gh` itself.

**`reconcile` today.** `_pr_status` asks for `state`, `reviewDecision`,
`isDraft` and `headRefOid` (`saffron/reconcile.py:118-130`). `_next_state`
maps `MERGED` to `MERGED` with no other test (`saffron/reconcile.py:141-143`).
The loop records the head and writes the state
(`saffron/reconcile.py:205-222`). No code in `saffron/` reads a pull
request's base for `reconcile`. `regate.py` asks `state,baseRefName` for
its own decline (`saffron/regate.py:62-70`). `finish.py` asks
`baseRefName` with `--jq` (`saffron/finish.py:551-563`). The default
branch is read with `git ls-remote` in `saffron/phases/package.py:128-136`, which
needs a cwd that `reconcile` does not hold.

**A row is asked only in two sets.** The loop skips a row with no `pr_url`
or a state in neither `PR_PENDING_STATES` nor `MERGE_ONLY_STATES`
(`saffron/reconcile.py:180-183`). `PR_PENDING_STATES` holds
`READY_FOR_REVIEW`, `APPROVED` and `CHANGES_REQUESTED`
(`saffron/reconcile.py:44`). `MERGE_ONLY_STATES` holds `EXHAUSTED`,
`NOT_IMPLEMENTED` and `STALE_PUSH_STATES` (`saffron/reconcile.py:48`),
which is `REBUTTAL_UNJUDGED` and `REVIEW_INCOMPLETE`
(`saffron/scheduler.py:175`). A row in `MERGE_ONLY_STATES` moves only on
`MERGED` (`saffron/reconcile.py:206-211`). `ORPHANED` is in neither set,
so b-bad3b0's kept row is never asked.

**`saffron adopt` today.** It refuses with exit 1 when the newest task
already carries a different url (`saffron/cli.py:3314-3319`). A `READY_FOR_REVIEW` task then records the
url and returns with no re-gate (`saffron/cli.py:3321-3328`). Each other
state records the url and the head and re-gates
(`saffron/cli.py:3330-3348`). `ledger.adopt_pull_request` writes whatever
url it is handed as a fresh `task_package` fact
(`saffron/ledger.py:1901-1928`), so replacing a url needs no ledger
change.

**`_print_reconcile_summary`** prints one line per moved task, one per
unasked task, the head-moved and re-gate lines, and `reconcile: nothing
moved` when every list is empty (`saffron/cli.py:3534-3595`). `saffron
reconcile`, `saffron queue`, `saffron batch` and the loop driver all print
through it (`saffron/cli.py:2589`, `:3126`, `:3153`,
`_reconcile_first` in `.claude/skills/run-saffron-spec-loop/driver.py`).

## Problem

1. **Check where a merge landed.** Take a `MERGED` answer for a row with
   no merged head recorded. Before `reconcile` writes anything, it learns
   whether the default branch holds the merge commit. Ask `gh pr view` for
   `baseRefName` and `mergeCommit` beside the fields it asks now, and name
   all six fields in `_pr_status`'s docstring. Read the
   default branch with `gh repo view <repo url> --json defaultBranchRef`,
   where the repo url is the pull request url with its `/pull/<n>` tail
   cut. When the base is the default branch, the row moves as today. Else
   ask `gh api repos/<owner>/<repo>/compare/<default>...<merge commit>
   --jq .status`. `behind` or `identical` moves the row. `ahead` or
   `diverged` leaves it, and the result names the task and the base. Any
   missing field, failed call or other status counts the row unasked,
   under the module's rule that an untrustworthy answer never moves a row
   (`saffron/reconcile.py:9-13`). A left row is asked again on the next
   scan, so it moves once the stack lands.
2. **Print the left task.** `_print_reconcile_summary` prints one line per
   such task, naming it and the base. The task counts as news, so `nothing
   moved` does not print beside it.
3. **Ask a kept `ORPHANED` row.** It joins `MERGE_ONLY_STATES`, defined in
   `saffron/reconcile.py`, so only a merge moves it. Reword the comment at
   `saffron/reconcile.py:178-179` to name it. The comment above the set
   (`saffron/reconcile.py:46-47`) is two lines, the `prose` gate's limit,
   so a reworded one stays at two. b-bad3b0's probe is the
   witness's shape.
4. **Let adopt move off a merge off the default branch.** Ask about the
   carried url with item 1's check before the refusal. Do it inside
   today's `carried_url and carried_url != adopted_url` branch
   (`saffron/cli.py:3314-3319`). Re-adopting the url a task carries calls
   no new `gh`. Define the check once in
   `saffron/reconcile.py` and import it into `cli.py`. Then the two
   commands cannot disagree. A carried pull request merged off the default
   branch gets a line naming it and its base. Adopt then goes on to the
   existing state branches unchanged. Any other answer keeps the refusal
   and its line. Name the new case in the adopt help string
   (`saffron/cli.py:239-242`) and in `_adopt`'s docstring. The docstring
   sits at the ten-line limit at base (`saffron/cli.py:3266-3275`), so it
   stays within ten lines. No test pins the help string.
5. **Bring the existing fakes level with the new calls.** The prototype
   applied items 1 to 4 with no test edits, and 26 tests went red. They fall into four groups:
   - Every `MERGED` answer that a test expects to move a row now needs
     `"baseRefName": "main"`, and its fake must answer `gh repo view`. In
     `tests/test_reconcile.py` that is 15 tests. `_FakeGh` asserts
     `argv[:3] == ["gh", "pr", "view"]` (`tests/test_reconcile.py:71`), so
     it gains `gh repo view` and `gh api` answers. The fixed-body fakes are
     `_fake_gh_says_merged` (`tests/test_cli.py:4634-4637`), `fake_gh_merged`
     (`tests/test_cli.py:5199-5204`), `_gh_by_url`
     (`tests/test_cli.py:812-823`) and `_merged_gh`
     (`tests/test_loop_reconciles_first.py:27-31`).
   - Two fixtures carry `https://example.invalid/pull/reconciled` and
     `.../rev-selfmerged` (`tests/test_cli.py:2381`, `:3449`) into a merged
     answer. They need a `https://<host>/<owner>/<repo>/pull/<n>` url.
   - `test_saffron_cell_cuts_from_the_default_branch_once_its_parents_newest_task_merged_or_closed`
     seeds an older `ORPHANED` row with a `pr_url` and pins that only the
     newer url is asked (`tests/test_cli.py:838-933`). That pin is the
     claim b-bad3b0 falsifies, so the expected url lists gain the older
     url. Its case 6 sets the newer row `ORPHANED` beside a `MERGED`
     answer, which now moves it, so case 6 answers it open.
   - `_fake_gh_names_a_pull_request` asserts the number it is asked
     (`tests/test_cli.py:4744-4745`). The two refusal tests that use it
     now reach a call about the carried url, so it answers that call
     `OPEN`.

## Out of scope

- **A row the old `reconcile` already stamped `MERGED`.** `MERGED` is not
  in `_ADOPTABLE_STATES` (`saffron/cli.py:3193-3203`), and `reconcile`
  never asks a `MERGED` row again. Task 500 is such a row. Its merge
  commit reached `main` since, so it reads right today.
- **`saffron queue`, `saffron batch` and the loop driver's printed line.**
  They print through `_print_reconcile_summary`, so they gain the line.
  The witness drives `saffron reconcile` alone.
- **`task._resolve_stacked_on`.** A parent left off the default branch is
  neither `MERGED` nor unasked there (`saffron/task.py:552-571`). So a
  child stacks on the parent's branch. A branch that is gone unstacks the
  child with a line (`tests/test_cli.py:809`). `task.py` stays forbidden.
- **An `APPROVED` or `CHANGES_REQUESTED` row left off the default branch.**
  Both are in `PR_PENDING_STATES` (`saffron/reconcile.py:44`) and outside
  `_ADOPTABLE_STATES` (`saffron/cli.py:3193-3203`). So adopt refuses such
  a row, and it stays left until its stack lands.
- **The scheduler's comments and refusals.** `SA-0463` edits
  `saffron/scheduler.py` in the same batch. The comment at
  `saffron/scheduler.py:174` names `MERGE_ONLY_STATES` as a reader, and the
  set keeps that name.
- **A stamped `ORPHANED` row with a `pr_url`.** A batch scan stamps
  in-flight rows `ORPHANED` (`saffron/reconcile.py:224-228`). One that
  carries a `pr_url` is now asked on every later scan, as a kept
  `REBUTTAL_UNJUDGED` row is. The home ledger held none on 2026-11-30.
- **A stack landed by squash.** A squash merge puts a new commit on the
  default branch, never a layer's own merge commit. Such a layer's row
  stays left, and `reconcile` prints its line on each scan. The scheduler
  still admits its children once the spec retires
  (`saffron/scheduler.py:834-835`).
- **`DESIGN.md` and `CONTEXT.md`.** This spec's own commit amends them by
  hand. In `DESIGN.md` that is the `ORPHANED` row of §3.3 and a paragraph
  in §6.1. In `CONTEXT.md` it is the **`ORPHANED`**, **Pull request** and
  **Adopt** entries.

## Notes for the agent

**This change is mostly new code.** The check is new, so each criterion
declares a witness and no mutant on the ref. The `ORPHANED` change edits
an existing set literal. `ruff format` decides its wrapping, so no mutant
pins it either.

**Read an untrusted answer as unasked, never as merged or as off the
default branch.** The module docstring names that rule
(`saffron/reconcile.py:9-13`). Each failing call, and each missing field,
is its own path, and the first witness drives each one.

**Keep the check in one function in `saffron/reconcile.py`.** `reconcile`
calls it on an answer it already holds. Adopt calls it through a helper
that asks `gh pr view` about the carried url first. Do not restate the
compare or the status set in `cli.py`.

**Key the fakes on the commands above.** The compare fake reads the merge
commit after the `...` in the path. Give each seeded row its own merge
commit, so one row's status cannot answer for another. The squash row's
head and merge commit differ, and the fake answers `ahead` for the head
and `behind` for the merge commit.

**`_gh_by_url` records `argv[3]` for every call** (`tests/test_cli.py:817-819`).
A new `gh repo view` call enters `urls_asked` unless the fake filters on
`gh pr view` first. A witness must not reject caching the default branch
once per `reconcile` call, so count `gh pr view` calls alone. The same
holds for `_FakeGh.calls` in `tests/test_reconcile.py`, which records
`argv[3]` on every call. Its `sorted(gh.calls) == sorted(answers)` asserts
beside a `MERGED` answer (`:1039`, `:1148`, `:1235`) compare `gh pr view`
urls alone.

**Make the fakes refuse what real `gh` refuses.** A `gh repo view` fake
fails on an argument holding `/pull/`, as measured. A compare fake fails
unless its path's left operand is the default branch it named. Name the
default branch something other than `main` in the first witness.

**Never let an adopt test reach the real `run_regate`.** Replace
`cli.regate.run_regate` with `_FakeRegate` (`tests/test_cli.py:4754-4782`).
Seed adopt's rows through `_routed_ledger` (`tests/test_cli.py:4555-4561`),
since a moved task writes facts. A plain `Ledger` raised `RecordError` on
the prototype's first write.

**Import a name the change adds inside the test function.** Imported at
module scope, a new `saffron.reconcile` name breaks collection when
`revert` runs the witness. `revert` reads that as a skip.

**Measured on the prototype.** All five criteria passed. Each of the
forty wrong versions above failed its witness. Two of them survived the
first fixture: the uncut repo url and a compare path naming `main`. The
fakes above kill them. The two new witnesses in
`tests/test_reconcile.py` and the two in `tests/test_cli.py` each failed
with the source reverted. The diff measured 460 changed tokens of
source, inside the bug ceiling of 1300, and 1896 under the test paths,
which `size` does not count.
