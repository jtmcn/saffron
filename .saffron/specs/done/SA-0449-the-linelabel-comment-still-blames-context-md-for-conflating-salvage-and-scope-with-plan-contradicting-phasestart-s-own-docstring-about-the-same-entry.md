---
id: SA-0449
title: "The `LineLabel` comment still blames CONTEXT.md for conflating `SALVAGE:` and `SCOPE:` with `PLAN:`, contradicting `PhaseStart`'s own docstring about the same entry"
type: bug
priority: 3
estimated_lines: 54
estimate_measured: true
touches:
  - saffron/events.py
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
  - docs/**
  - docs/appendices/**
  - docs/adr/**
  - images/**
  - harness/**
  - records/**
  - hooks/**
  - ontology/**
  - saffron/phases/package.py
  - saffron/cli.py
  - saffron/regate.py
  - saffron/task.py
  - saffron/finish.py
  - saffron/ledger.py
  - saffron/cell/**
  - saffron/gates/**
  - saffron/record/**
  - saffron/report/**
  - saffron/intake.py
  - saffron/scheduler.py
  - tests/test_follow_up.py
  - tests/test_image.py
  - tests/test_intake.py
  - tests/test_package.py
  - tests/test_package_cell.py
  - tests/test_queued_specs.py
  - tests/test_spec_id_lock_callers.py
  - tests/test_stack_view.py
budget_usd: 20
max_attempts: 3
max_turns: 60
acceptance:
  - claim: >-
      The comment above `LineLabel` (`saffron/events.py:81-87`) and
      `PhaseStart`'s docstring (`saffron/events.py:203-205`) name the same
      scope for what CONTEXT.md's plan-checkpoint entry governs: only
      `PLAN:` is the label its own `_Avoid_` line names (`CONTEXT.md:377`
      lists only `"PLAN"`, never `"SALVAGE"` or `"SCOPE"`); `SALVAGE:` and
      `SCOPE:` differ from their phase by this module's own design, not by
      that rule. The reworded comment keeps naming `PLAN:`, `SALVAGE:` and
      `SCOPE:` as the three labels that print from a phase other than their
      own, and still carries `SA-0040`'s closing sentence about the two
      fields.
    witness: tests/test_events.py::test_the_label_comment_agrees_with_phasestart_on_what_context_names
    positive_case: >-
      The witness's own read of `CONTEXT.md:377` is not a check that
      passes no matter what the file says: fed a copy of that line
      rewritten to also list `"SALVAGE"`, the same assertion fails, so the
      clean pass over the file as it stands is an instrument that does
      look at its content.
    wrong_versions:
      - "The comment above `LineLabel` is left as your base has it, still saying labelling `PLAN:`, `SALVAGE:` and `SCOPE:` as phases together would restate the conflation CONTEXT.md exists to prevent."
      - "The comment is reworded to drop `SALVAGE:` and `SCOPE:` from its explanation entirely, naming only `PLAN:` and why it differs."
      - "The comment is reworded to say `SALVAGE:` and `SCOPE:` stay apart by CONTEXT.md's own rule too, rather than by this module's design alone."
      - "`PhaseStart`'s docstring is widened back to say collapsing `PLAN:`, `SALVAGE:` and `SCOPE:` together is the thing CONTEXT.md's plan-checkpoint entry forbids, instead of the comment above `LineLabel` being narrowed to match it."
    covers:
      - set: the two places asserting what CONTEXT.md's plan-checkpoint entry governs
        members:
          - member: the comment above `LineLabel`
            driven_by: "The comment above `LineLabel` is left as your base has it, still saying labelling `PLAN:`, `SALVAGE:` and `SCOPE:` as phases together would restate the conflation CONTEXT.md exists to prevent."
          - member: "`PhaseStart`'s docstring"
            driven_by: "`PhaseStart`'s docstring is widened back to say collapsing `PLAN:`, `SALVAGE:` and `SCOPE:` together is the thing CONTEXT.md's plan-checkpoint entry forbids, instead of the comment above `LineLabel` being narrowed to match it."
---

## Context

Backlog follow-up to **SA-0436**. That spec widened `LineLabel` with
`re-verify`. It also narrowed `PhaseStart`'s docstring in the same diff,
since `saffron/events.py` was already open. `saffron/events.py:203-205`
(at your base) now says only `PLAN:` is the one CONTEXT.md's
plan-checkpoint entry names. It says the others stay apart by this
module's design.

That edit left a different comment untouched. The comment sits directly
above the `LineLabel` literal it describes, at `saffron/events.py:81-87`
(at your base). It says `PLAN:` and `SALVAGE:` both print from inside
IMPLEMENT. It says `SCOPE:` prints from inside DIAGNOSE. It says
labelling them phases would restate in code the conflation CONTEXT.md
exists to prevent. It cites CONTEXT.md's plan checkpoint `_Avoid_` line
as the source of that conflation, naming `PLAN` on it. It says the
checkpoint is deliberately not a phase.

That comment claims CONTEXT.md's rule covers `PLAN:`, `SALVAGE:` and
`SCOPE:` together. `PhaseStart`'s docstring claims CONTEXT.md names only
`PLAN:`. `CONTEXT.md:377` settles which claim is right. That line reads
`_Avoid_: "the planning phase", "the plan step", "PLAN".` It names `PLAN`
alone. Neither `SALVAGE` nor `SCOPE` appears on it. The module now
asserts two different, contradictory scopes for the same vocabulary entry
three lines apart.

## Problem

Reword the comment above `LineLabel` (`saffron/events.py:81-87`) to
state the same scope `PhaseStart`'s docstring already states. `PLAN:`,
`SALVAGE:` and `SCOPE:` all print from inside a phase other than their
own name. Only `PLAN:` is named by CONTEXT.md's plan-checkpoint entry.
`SALVAGE:` and `SCOPE:` stay apart by this module's own design, not by
that rule. Keep the comment's closing sentence about the two fields
`PhaseStart` carries. Keep the `SA-0040` citation too.

Add a witness in `tests/test_events.py`, named
`test_the_label_comment_agrees_with_phasestart_on_what_context_names`.
It reads the comment text and `PhaseStart.__doc__` out of the source and
checks the two agree with each other and with `CONTEXT.md`'s own
`_Avoid_` line. A future edit to either place that reopens the
contradiction fails this test, instead of sitting unread as it did
before this spec.

## Out of scope

- `FAMILIES`, `FINDINGS` and the `LineLabel` members themselves. Nothing
  here adds, removes or renames a label. `re-verify` and the other nine
  members (`saffron/events.py:88-99`) are untouched.
- `CONTEXT.md` is read by the witness but not edited. It is forbidden
  here. The sentence it carries at line 377 is not in question. Only
  which of the two places in `events.py` describes it correctly is in
  question.
- Any other comment or docstring in `saffron/events.py` that is not one of
  the two the finding names.

## Notes for the agent

**Which side moves.** `PhaseStart`'s docstring is the one `SA-0436`
already wrote carefully. It narrowed that docstring on purpose, in the
same diff that added `re-verify:`. Fix this by rewording the older,
unedited comment above `LineLabel` to match it. Do not widen
`PhaseStart`'s docstring back to the comment's old, broader claim. The
last `wrong_versions` entry and the `covers` block exist so a build that
"fixes" the contradiction the wrong way still fails.

**Reading a comment, not a docstring.** `PhaseStart.__doc__` is a real
string the interpreter keeps. The comment above `LineLabel` is not a
string the interpreter keeps. `ast` drops comments when it parses a
module. The witness reads `saffron/events.py`'s source text directly. It
slices out the block between `"# The prefix a progress line actually
carries"` and `"LineLabel = Literal["`. It strips each line's leading `#`
and joins the lines with spaces before checking substrings. A harmless
line-wrap reflow of the prose then cannot break the assertion the way a
literal multi-line match would.

**Why ground it in CONTEXT.md too.** The witness also reads
`CONTEXT.md`'s own `_Avoid_` line (line 377). It asserts that line names
`PLAN` without naming `SALVAGE` or `SCOPE`. The test does not only check
that the two Python comments agree with each other. It also checks they
agree with the file whose rule they are both describing.
