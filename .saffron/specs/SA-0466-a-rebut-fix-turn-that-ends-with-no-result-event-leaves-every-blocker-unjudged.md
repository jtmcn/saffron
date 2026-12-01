---
id: SA-0466
title: "A REBUT fix turn that ends with no result event leaves every blocker unjudged, and no second fix turn follows it"
type: bug
priority: 1
estimated_lines: 79
estimate_measured: true
touches:
  - saffron/phases/rebut.py
  - saffron/cell/session.py
  - saffron/events.py
  - tests/test_rebut.py
  - tests/test_session.py
  - tests/test_events.py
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
  - saffron/cell/runtime.py
  - saffron/cell/runtimes/**
  - saffron/cell/worktree.py
  - saffron/cell/proxy.py
  - saffron/cell/egress_report.py
  - saffron/gates/**
  - saffron/agents/**
  - saffron/record/**
  - saffron/phases/implement.py
  - saffron/phases/review.py
  - saffron/phases/package.py
  - saffron/ledger.py
  - saffron/task.py
  - saffron/batch.py
  - saffron/finish.py
  - tests/test_finish.py
  - tests/test_end_review.py
  - tests/test_implement.py
  - tests/test_task.py
  - tests/test_queued_specs.py
  - tests/test_scheduler.py
budget_usd: 62
max_attempts: 3
max_turns: 260
acceptance:
  - claim: >-
      A REBUT fix turn that raises `implement.AgentFailed` with no result
      event, while HEAD stays where it was, is followed by a second fix
      turn. A raise with no result event is one whose attempt carries a
      `cost_floor_usd_est` that is not None, $0.00 included. The
      second fix turn takes the first one's prompt and resumes the session
      the first one resumed. It is passed a `last_cost_usd` of 0.0, while the
      first keeps the carry `run_rebut` was given. The crash line replaces
      today's summary line for the first fix turn, so one REBUT line comes
      between the two fix calls. It opens with "the fix turn ended with no
      result event and HEAD did not move" and carries the first error. HEAD
      is measured again after the second fix turn, and the rest of REBUT
      reads that answer. REBUT's cost sums every call, the crashed one
      included. The first error is kept as `first_fix_error` on the
      `RebuttalTurn`, and under `rebuttal` in `RebutResult.as_dict`. The
      witness drives four crashes: a runner that exited, a wall bound kill,
      an idle bound kill, and a runner that exited with a $0.00 floor and a
      $2.00 carry. After each, one second fix turn argues with HEAD still
      unmoved, and another moves HEAD. Every one of the eight ends
      `READY_FOR_REVIEW` on a confirmed verdict.
    witness: tests/test_rebut.py::test_a_fix_turn_with_no_result_event_and_head_unmoved_is_followed_by_a_second_fix_turn_and_is_judged
    positive_case: >-
      The recorder that reads 0.0 as the second fix turn's carry reads the
      `run_rebut` carry on the first, through the same kwargs. So a carry
      left out is told apart from one passed as 0.0.
    wrong_versions:
      - "The second fix turn is passed the same `last_cost_usd` carry as the first."
      - "The second fix turn resumes no session, or a session other than the one the first resumed."
      - "REBUT's cost keeps the second fix turn's calls and drops the crashed one."
      - "Only a runner that exited earns the second fix turn, so a wall or idle bound kill does not."
      - "No REBUT line comes between the two fix turns."
      - "`as_dict` leaves `first_fix_error` out of its `rebuttal` object."
      - "HEAD is not measured again after the second fix turn, so a second fix turn that moves HEAD reads as a claimed fix with no commit."
      - "The floor is read by truthiness, so a $0.00 floor earns no second fix turn."
    covers:
      - set: the ways a fix turn ends with no result event
        members:
          - member: the runner exited on its own, with no bound
            driven_by: tests/test_rebut.py::test_a_fix_turn_with_no_result_event_and_head_unmoved_is_followed_by_a_second_fix_turn_and_is_judged
          - member: the wall bound killed it
            driven_by: "Only a runner that exited earns the second fix turn, so a wall or idle bound kill does not."
          - member: the idle bound killed it
            driven_by: "Only a runner that exited earns the second fix turn, so a wall or idle bound kill does not."
          - member: a runner that exited with a $0.00 floor
            driven_by: "The floor is read by truthiness, so a $0.00 floor earns no second fix turn."
      - set: what the second fix turn does
        members:
          - member: argues, with HEAD still unmoved
            driven_by: tests/test_rebut.py::test_a_fix_turn_with_no_result_event_and_head_unmoved_is_followed_by_a_second_fix_turn_and_is_judged
          - member: moves HEAD
            driven_by: "HEAD is not measured again after the second fix turn, so a second fix turn that moves HEAD reads as a claimed fix with no commit."
      - set: what the second fix turn shares with the first
        members:
          - member: the prompt
            driven_by: tests/test_rebut.py::test_a_fix_turn_with_no_result_event_and_head_unmoved_is_followed_by_a_second_fix_turn_and_is_judged
          - member: the resumed session
            driven_by: "The second fix turn resumes no session, or a session other than the one the first resumed."
          - member: no carry on the second, the carry kept on the first
            driven_by: "The second fix turn is passed the same `last_cost_usd` carry as the first."
      - set: where the crash is recorded
        members:
          - member: the REBUT line between the two fix turns
            driven_by: "No REBUT line comes between the two fix turns."
          - member: REBUT's summed cost
            driven_by: "REBUT's cost keeps the second fix turn's calls and drops the crashed one."
          - member: "`first_fix_error` on the `RebuttalTurn` and in `as_dict`"
            driven_by: "`as_dict` leaves `first_fix_error` out of its `rebuttal` object."
  - claim: >-
      After a fix turn with no result event and HEAD unmoved, a second fix
      turn that records no rebuttal, with HEAD still unmoved, makes
      `run_rebut` return `REBUTTAL_UNJUDGED`. "Records no rebuttal" means
      the `RebuttalTurn` carries an `error`. This criterion reads the result
      `run_rebut` returns. A REBUT pool cut still replaces that state and
      why afterwards, as criterion 4 drives. The why opens with "the fix turn ended with no
      result event and HEAD did not move". It names the first error, and the
      second error after it. It never says "moved no commit and made no
      argument". `as_dict` writes that same why. No third fix turn follows.
      The witness drives four second fix turns: a second crash with no
      result event, a failure with an `api_error` result, a refusal with no
      attempt, and one whose extraction and re-prompt both fall outside the
      schema. It also drives a second fix turn that returns with no error,
      claims a fix for one blocker and leaves HEAD unmoved. Its why is
      today's "claimed a fix for 1 blocker(s) and committed nothing" line,
      with no crash sentence.
    witness: tests/test_rebut.py::test_a_second_fix_turn_that_records_nothing_ends_unjudged_naming_the_first_crash
    positive_case: >-
      In the same test, one fix turn that fails with an `api_error` result
      earns no second fix turn. Its why, read the same way, still says
      "moved no commit and made no argument" and does not open with the
      crash's sentence. So the absent sentence is read where it does appear.
    wrong_versions:
      - "The why keeps today's sentence after a second fix turn, naming the second error alone."
      - "The crash's why applies only when the second fix turn also ended with no result event."
      - "The why names the second error and drops the first."
      - "A second fix turn that ends with no result event earns a third."
      - "The crash's why is chosen by `first_fix_error` alone, so it replaces a second fix turn's own claimed-fix line."
    covers:
      - set: the ways a second fix turn records no rebuttal
        members:
          - member: a second crash with no result event
            driven_by: "A second fix turn that ends with no result event earns a third."
          - member: a failure with an `api_error` result
            driven_by: "The crash's why applies only when the second fix turn also ended with no result event."
          - member: a refusal with no attempt
            driven_by: "The crash's why applies only when the second fix turn also ended with no result event."
          - member: an extraction and its re-prompt both outside the schema
            driven_by: "The crash's why applies only when the second fix turn also ended with no result event."
      - set: what the why carries
        members:
          - member: the opening sentence, never today's sentence
            driven_by: "The why keeps today's sentence after a second fix turn, naming the second error alone."
          - member: the first error, before the second
            driven_by: "The why names the second error and drops the first."
      - set: second fix turns that keep today's why
        members:
          - member: a claimed fix with no error and HEAD unmoved
            driven_by: "The crash's why is chosen by `first_fix_error` alone, so it replaces a second fix turn's own claimed-fix line."
  - claim: >-
      Only a fix turn that raised with no result event and left HEAD
      unmoved is followed by a second fix turn, and only then is
      `first_fix_error` set. Such a raise carries a `cost_floor_usd_est`
      that is not None, $0.00 included. A
      fix turn earns none when it moved HEAD, when it failed with a result
      event, or when it failed with no attempt. The witness counts fix turns
      for each row. One is a crash with no result event that moved
      HEAD. Then come an `api_error` result, a turn ceiling, and the budget
      signal spelled by `terminal_reason` alone and by `subtype` alone.
      Then a failure carrying no attempt, and last a crash with no result
      event in the extraction, with HEAD unmoved. Each makes one fix call and
      leaves `first_fix_error` unset. A crash with no result event and HEAD
      unmoved makes two fix calls and sets it, with its floor at $0.30 and
      at $0.00.
    witness: tests/test_rebut.py::test_only_a_fix_turn_with_no_result_event_and_head_unmoved_is_followed_by_a_second_fix_turn
    positive_case: >-
      The same test's row with a crash, no result event and HEAD unmoved
      makes two fix calls through the same counter, and sets
      `first_fix_error`. So the counter is seen to count a second fix turn.
    wrong_versions:
      - "Every failed fix turn with HEAD unmoved earns a second one."
      - "A crash with no result event earns a second fix turn whether or not HEAD moved."
      - "A raise with no result event is read from `terminal_reason` being unset, not from the attempt's floor."
      - "A failure with no attempt counts as a raise with no result event."
      - "The floor is read by truthiness, so a $0.00 floor earns no second fix turn."
      - "Any `AgentFailed` in `run_rebuttal` whose attempt carries a floor sets the flag, the extraction's included."
    covers:
      - set: the fix turns that earn no second one
        members:
          - member: a crash with no result event that moved HEAD
            driven_by: "A crash with no result event earns a second fix turn whether or not HEAD moved."
          - member: an `api_error` result
            driven_by: "Every failed fix turn with HEAD unmoved earns a second one."
          - member: a turn ceiling
            driven_by: "Every failed fix turn with HEAD unmoved earns a second one."
          - member: the budget signal by `terminal_reason` alone
            driven_by: "Every failed fix turn with HEAD unmoved earns a second one."
          - member: the budget signal by `subtype` alone
            driven_by: "A raise with no result event is read from `terminal_reason` being unset, not from the attempt's floor."
          - member: a failure with no attempt
            driven_by: "A failure with no attempt counts as a raise with no result event."
          - member: an extraction crash with no result event and HEAD unmoved
            driven_by: "Any `AgentFailed` in `run_rebuttal` whose attempt carries a floor sets the flag, the extraction's included."
      - set: the floors of a crash with HEAD unmoved
        members:
          - member: a nonzero floor
            driven_by: tests/test_rebut.py::test_only_a_fix_turn_with_no_result_event_and_head_unmoved_is_followed_by_a_second_fix_turn
          - member: a $0.00 floor
            driven_by: "The floor is read by truthiness, so a $0.00 floor earns no second fix turn."
  - claim: >-
      A second fix turn gets REBUT's whole cap, `REBUT_CAP_USD`, again,
      since the crash before it did nothing. The extraction's and the
      verdicts' reserves keep their size and open from what the second fix
      turn left of that fresh cap. Both fix turns' costs still reach the
      `REBUTTING` attempt rows and the task's spend. A form-gate repair turn
      after REBUT still counts the crash in its remainder. The witness
      drives whole cells through `_drive`. After a $3.00 crash the second
      fix turn's `max_budget_usd` is $10.00. Then the extraction gets $12.50
      and the verdict $14.00. The rows carry $3.00, $1.50, $0.50 and $0.25,
      and the outcome's spend is $6.00. After `SA-0462`'s own $8.04 crash
      the second fix turn also gets $10.00. Ending on the budget signal at
      $10.00, it is a cut: the task ends `EXHAUSTED`, with no third fix turn
      and no `rebut_result`. Its line "REBUT ran out of its $10.00 budget"
      carries that turn's error, and the spend counts $18.04 for REBUT. A
      $10.00 crash leaves the second fix turn $10.00 too. A second crash
      there is no cut and ends `REBUTTAL_UNJUDGED`, its line opening with the
      crash's sentence and never saying "ran out". A budget signal on the
      first fix turn ends `EXHAUSTED` after one fix turn. An `api_error`
      result on the first fix turn also buys no second one, and ends
      `REBUTTAL_UNJUDGED` with today's line. Two crashes, $3.00 and $2.00,
      end `REBUTTAL_UNJUDGED`. There the last REBUT line equals
      `rebuttal.json`'s why, which names the first crash and never says
      "made no argument". Both costs reach the rows and the spend. In a
      cell with a $12.00 budget, a crash, a second fix turn that moves HEAD
      and a re-run red on form gates alone leave the repair turn $7.15. That
      is $12.00 less the $0.75 spent before REBUT (plan, implement and four
      lens turns) and REBUT's $3.00, $1.00 and $0.10.
      Each row reads its state from the outcome and the `TaskOutcome` event.
    witness: tests/test_session.py::test_a_second_fix_turn_draws_on_rebuts_own_cap_and_a_budget_signal_still_ends_exhausted
    positive_case: >-
      The two budget-signal rows read "ran out" through the same last REBUT
      line. The `api_error` row reads "made no argument" through the same
      line and `rebuttal.json`. So each absent phrase is read where it does
      appear.
    wrong_versions:
      - "The second fix turn gets the remainder the crash left of the cap."
      - "The crashed cost is dropped from the recorded spend."
      - "The fresh cap is the cap counted from zero, so the crash's spend leaves REBUT's own tally and a form-gate repair turn's remainder."
      - "The fresh cap is added to the limit the crash left, so the second fix turn gets more than the cap."
      - "The fresh cap is set to the cap alone, not counted from what REBUT already spent, so the second fix turn gets the remainder."
      - "The second fix turn opens the extraction's reserve instead of a fresh cap."
      - "`as_dict` leaves `first_fix_error` out of its `rebuttal` object."
      - "The why keeps today's sentence after a second fix turn, naming the second error alone."
      - "The why names the second error and drops the first."
      - "Every failed fix turn with HEAD unmoved earns a second one."
      - "A second fix turn that ends with no result event earns a third."
    covers:
      - set: how a second fix turn meets the cap
        members:
          - member: the whole cap after a $3.00 crash
            driven_by: "The second fix turn gets the remainder the crash left of the cap."
          - member: the whole cap after SA-0462's $8.04 crash, ending on the budget signal as a cut with no third fix turn
            driven_by: "The fresh cap is added to the limit the crash left, so the second fix turn gets more than the cap."
          - member: the whole cap after a $10.00 crash, a second crash there no cut
            driven_by: "The fresh cap is set to the cap alone, not counted from what REBUT already spent, so the second fix turn gets the remainder."
          - member: the reserves opening from what the second fix turn left
            driven_by: "The second fix turn opens the extraction's reserve instead of a fresh cap."
      - set: where the crash's cost still lands
        members:
          - member: "the `REBUTTING` attempt rows"
            driven_by: tests/test_session.py::test_a_second_fix_turn_draws_on_rebuts_own_cap_and_a_budget_signal_still_ends_exhausted
          - member: the outcome's spend
            driven_by: "The crashed cost is dropped from the recorded spend."
          - member: a form-gate repair turn's remainder
            driven_by: "The fresh cap is the cap counted from zero, so the crash's spend leaves REBUT's own tally and a form-gate repair turn's remainder."
      - set: the first fix turns that buy no second one
        members:
          - member: the budget signal
            driven_by: "Every failed fix turn with HEAD unmoved earns a second one."
          - member: an `api_error` result
            driven_by: "Every failed fix turn with HEAD unmoved earns a second one."
      - set: where two crashes are recorded
        members:
          - member: the last REBUT line
            driven_by: "The why names the second error and drops the first."
          - member: "`rebuttal.json`'s why and its `first_fix_error`"
            driven_by: "`as_dict` leaves `first_fix_error` out of its `rebuttal` object."
          - member: the attempt rows and the spend
            driven_by: tests/test_session.py::test_a_second_fix_turn_draws_on_rebuts_own_cap_and_a_budget_signal_still_ends_exhausted
---

## Context

Backlog item **b-acecf4**, tier 1, cites `DESIGN.md` §5.5. The rule this
spec changes is in §5.6. It also takes the no-result half of **b-53354f**,
tier 2. Every line below was read at `a2a1e473`. The item asks for an
`error` and a second fix turn within the task's budget. The operator chose
otherwise on 2026-12-01. A second crash still ends `REBUTTAL_UNJUDGED`, its
why naming the crash. The second fix turn gets REBUT's whole cap again, so
REBUT can spend past the cap by one crashed fix turn.

**The live case.** In the spec loop's run 90, `SA-0462`'s REVIEW filed
eight adequacy blockers. Its REBUT fix turn then died. Its `rebuttal.json`
reads "the rebuttal moved no commit and made no argument: the agent
produced no result event, exited 1: ProcessError: Command failed with exit
code -6" (`~/.saffron/batches/v0/SA-0462/rebuttal.json`). Its attempt row,
6209 in the home ledger, carries `cost_usd_est` and `cost_floor_usd_est`
both at $8.04, and no `terminal_reason`. Six of the eight blockers were
real. b-53354f records the same shape for `SA-0424` in the spec loop's
run 84 and for `SA-0432` in run 86.

**What the fix turn does now.** `run_rebuttal` calls the agent once for the
fix (`saffron/phases/rebut.py:270-282`). The `except` branch after that
call (`:283-288`) returns the error with the attempt's cost, and buys no
extraction. Its docstring says the fix turn never runs again
(`:262`). `run_rebut` calls `run_rebuttal` once (`:923-936`), then measures
HEAD once (`:937`). With HEAD unmoved and no argument, it returns early
(`:967-986`). `rebut_state` then writes "the rebuttal moved no commit and
made no argument: " before the error (`:666-681`).

**How a raise with no result event reads.** `run_agent` raises
`AgentFailed` when no result event arrived (`saffron/phases/implement.py:381-401`).
Its attempt carries `cost_floor_usd_est`, the floor priced from the
stream (`:398`). A turn whose result event arrived builds its attempt
without that field (`:421-441`), so it stays `None` (`:105-107`).
`tests/test_implement.py:1190-1347` pins both halves. The bound that killed
the turn is `bound` on the same attempt, empty for a runner that exited on
its own. A no-result attempt has `terminal_reason` `None`. So does a result
event that omits it, which is why the floor is the field to read.

**The cap.** `_RebutCap` holds REBUT's pools (`saffron/cell/session.py:186-254`).
Each call gets `max_budget_usd` from what the current REBUT stage's pool has left
(`:225`). A call it cannot cover is refused with an `AgentFailed` that
carries no attempt. That refusal is a cut unless a death emptied that
REBUT stage's pool (`:226-234`). A budget signal is a cut at any spend (`:243-245`). A
death without it that brings that pool to its limit marks it emptied
(`:246-249`). After `run_rebut`, a cut with state `REBUTTAL_UNJUDGED` gets
the "ran out" line (`:4031-4037`) and ends `EXHAUSTED` (`:4118-4120`). The
why is the last REBUT line (`:4122`). The same why is written to the
task's `rebuttal.json` (`saffron/cell/session.py:4060-4062`). The cap is
`REBUT_CAP_USD`, $10.00 (`:94`). `_RebutCap.open` takes only the
extraction and the verdict, each adding its reserve to the limit so far
(`:210-216`). `run_rebut` hands it over as `open_pool` (`:4024`).
`run_rebuttal` calls it only after a fix turn that returned
(`saffron/phases/rebut.py:291`). So today a second call would draw on what
the crash left of the rebuttal turn's pool. A form-gate repair turn's
remainder subtracts `cap.spent` from the budget (`saffron/cell/session.py:3774`),
and the turn starts only while that sum is under it (`:3937`).

**The carry.** The fix turn passes the implement turn's cost as
`last_cost_usd` (`saffron/phases/rebut.py:279-281`). A turn with no result
event is charged `max(floor, last_cost_usd)` (`saffron/phases/implement.py:392`).
The extraction passes 0.0 so a killed one is never charged the fix turn's
cost again (`saffron/phases/rebut.py:300-302`, b-6a101f).

**A resume after such a death.** The home ledger holds one turn that
resumed a session after a death with no result event. `SA-0257`'s repair
turn, attempt 2402, ended with no result event and a floor of $1.61. Attempt
2403 resumed that task's implement session and returned `success` after one
turn. The ledger holds no REBUT fix turn resumed that way.

## Problem

A fix turn whose agent dies before any result event, with HEAD where it
was, did nothing about the blockers. §5.6 grants one fix turn, and REBUT
spends it on the crash. The task ends `REBUTTAL_UNJUDGED` with every blocker
unjudged, and its line says the rebuttal "moved no commit and made no
argument". It names a silence when the agent crashed.

## Out of scope

- **A fix turn that failed with a result event.** It ends as today. That
  covers an `api_error` result, as in b-53354f's first case on `SA-0419`.
  It also covers a turn ceiling and the budget signal. The operator scoped this to no result event on
  2026-12-01.
- **A crash after HEAD moved.** HEAD holds what it did, and today's path
  stands.
- **A crash in the extraction or its re-prompt.** The fix turn ended
  there, and today's path stands. Criterion 3 drives this row.
- **A second fix turn that is read and records nothing.** With no error,
  today's "recorded nothing" or "claimed a fix" line stands. Criterion 2
  drives the claimed fix.
- **The sizes of REBUT's cap and reserves.** They stay $10.00, $4.00 and
  $2.00.
- **The cut rules in `_RebutCap.wrap`.** They read a second fix turn as they
  read any REBUT call, and stay as they are.
- **`DESIGN.md` §5.6.** The spec's own pull request amends it by hand.

## Notes for the agent

**`DESIGN.md` §5.6 as amended.** Its first paragraph now speaks of a fix
turn that ends with no result event and leaves HEAD where it was. It says
such a turn attempted nothing, so a second fix turn follows it. The extraction paragraph says the fix turn is not
repeated for an unreadable extraction. A fix turn is repeated once only
when it ended with no result event and HEAD did not move. The paragraph
then states the cap, the carry and the line the criteria pin.

**Where the change goes.** `run_rebut` decides on the second fix turn,
since it alone measures HEAD. `run_rebuttal` still makes one fix call per
call. Have it say on the `RebuttalTurn` whether its fix turn raised with no
result event. Then `run_rebut` calls it for a second fix turn, with a
carry of 0.0. It sums the two costs, keeps the first error and measures
HEAD again. Read the
floor field on the attempt, and only when the attempt is present. Compare
it with None, since a no-result floor can be $0.00
(`saffron/phases/implement.py:384`, `tests/test_implement.py:1230`). Read
neither the message text nor `bound`. Update `run_rebuttal`'s docstring
line about the fix turn, since `run_rebut` now calls it twice. Keep the
second `RebuttalTurn`'s rebuttals, error and session id.
`rebut_state` writes the crash's why when `first_fix_error` and `error`
are both set, before its other no-move branches.

**The fresh cap.** Before the second fix turn, `run_rebut` tells
`open_pool` that the rebuttal turn's pool opens again. Widen both
`open_pool` annotations in `saffron/phases/rebut.py` to take it.
`_RebutCap.open` then sets the limit to what REBUT already spent plus the
whole cap. It clears the cut and the mark as it does for a reserve. Keep
`spent` counting the crash, since the repair turn's remainder reads it.
Update the class's docstring and `open`'s for the fresh cap. This diff
touches `saffron/cell/**`, so the task runs at `risk: elevated` and `size`
blocks.

**Readers of `rebuttal.json`.** Two read it back, and each reads only the
keys it names (`saffron/task.py:1250-1277`, `saffron/phases/package.py:1046-1058`).
So the new key changes neither.

**Words.** Write "second fix turn", never "retry" or "attempt" for it.
`CONTEXT.md` lists "retry" under Attempt's _Avoid_ line, and an attempt is
a numbered execution of a phase. Write "REBUT stage" or name the pool,
never a bare "stage" or "pool". Never write bare "run" for a turn.

**The event table.** The new REBUT line is a new family. Add a row to
`saffron/events.py`'s `FAMILIES`, citing `phases/rebut.py:run_rebut`, with
the prefix "REBUT: the fix turn ended with no result event". Then
`tests/test_events.py::test_the_table_did_not_quietly_lose_a_row` counts
76 and 76. Its docstring is at ten lines now. Fold its list of specs into
one sentence naming this one, or the `prose` gate counts it.

**One existing test asserts the old rule.**
`tests/test_session.py::test_a_rebut_session_that_dies_is_never_read_as_a_pool_cut`
drives its three `rebuttal-death-*` rows with `_wall_cut_turn`
(`tests/test_session.py:1490-1507`). That helper models `run_agent`'s
raise with no result event, but omits the floor `run_agent` sets. Give it
`cost_floor_usd_est=cost`. Those three rows then earn a second fix turn.
Each second fix turn gets a fresh $10.00, so none is refused. The $10.00
and $12.00 rows are no exception, since `wrap` refuses a call only when
nothing is left (`saffron/cell/session.py:225-226`). A refusal there would
be a cut, since `open` clears the mark, and would end `EXHAUSTED`. Script
each row's second fix turn explicitly, so the turn meant for it is never
taken as the extraction. A `second_fix` argument to `_rebut_capped` can
insert it right after the rebuttal turn. The prototype scripted it as a
second death at $0.01. Each row still ends `REBUTTAL_UNJUDGED` with no "ran
out", and its expected line becomes the crash's opening sentence
(`tests/test_session.py:6251-6253`). With those edits every test in
`tests/test_session.py` passed on the prototype.

**Building the witnesses.** In `tests/test_rebut.py`, the three new tests
need a `run_rebut` whose HEAD answers change between calls. The module's
`_run` measures a constant. A fake raise with no result event is an
`AgentFailed` whose attempt has no session and no `terminal_reason`. Its
subtype is `"error"`, its `bound` the one under test, and its
`cost_floor_usd_est` set, $0.00 in one row. That row's fake carries
`cost_usd_est` 2.00, which is `max(floor, carry)` as
`saffron/phases/implement.py:392` charges. In criterion 1, the row whose
second fix turn moves HEAD has its extraction record `fixed`. An `argued`
answer reaches the verdicts whether or not HEAD is measured again. The
module's `_agent` records each call's kwargs, `resume` and `last_cost_usd`
among them. Give the recorder and the `emit` one list, so the REBUT line's
place between the two fix calls is read off one timeline. In
`tests/test_session.py`, `_rebut_capped` scripts one rebuttal turn, so drive
`_drive` with the plan, implement and lens turns it builds. `_rebuttable`
with `rebut_commits=0` keeps HEAD unmoved, `_rebut_turn_options` reads each
REBUT call's `max_budget_usd`, and `_rebuttal_fixed_prefix` counts fix
turns. Criterion 4's $12.00 repair row needs HEAD unmoved after the first
fix turn and moved after the second. `_rebuttable`'s `_commits_ahead`
answers a constant after its first call (`tests/test_session.py:5732-5735`).
So that row stubs `commits_ahead` itself, answering 1 for IMPLEMENT, 0
after the first fix turn and 1 from then on. `_rebut_repair_drive` takes
that stub as `after_stub`.

**This change is new code.** The base has no line for the second fix turn
or the new why. So no mutant can pin their spelling. Each
criterion declares a witness and no mutant on the ref, and `witness` will
report `skip`. The wrong versions are the adversary. Commit as each witness
passes.
