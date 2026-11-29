---
id: SA-0448
title: "The line `prose_wrong_version_lines` builds always says `its notes say`, but it reads a lead from the whole body, not just `## Notes for the agent`"
type: bug
priority: 2
estimated_lines: 30
estimate_measured: true
touches:
  - saffron/intake.py
  - tests/test_intake.py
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
  - saffron/ledger.py
  - saffron/scheduler.py
  - saffron/task.py
  - saffron/events.py
  - saffron/regate.py
  - saffron/parent_versions.py
  - saffron/follow_up.py
  - saffron/record/**
  - saffron/report/**
  - saffron/phases/**
  - saffron/gates/**
  - saffron/cell/**
  - saffron/agents/**
  - tests/test_cli.py
  - tests/test_scheduler.py
  - tests/test_events.py
  - tests/test_follow_up.py
  - tests/test_image.py
  - tests/test_package.py
  - tests/test_package_cell.py
  - tests/test_queued_specs.py
  - tests/test_spec_id_lock_callers.py
  - tests/test_stack_view.py
budget_usd: 15
max_attempts: 3
max_turns: 80
risk: standard
acceptance:
  - claim: >-
      `intake.prose_wrong_version_lines(spec)` reads `WRONG_VERSION_LEAD`'s
      first match from the body's own `## Notes for the agent` section
      alone, never from a mention elsewhere. The section runs from its
      `##` heading to the next line starting `##`, or to the body's end,
      found without regard to case, the same shape `_CRITERIA_SECTION`
      already uses for `## Acceptance criteria` (`saffron/intake.py:46-49`).
      Where the body holds no such section, or that section holds no
      match, the function returns an empty list, whatever `## Context` or
      any other section holds. A new witness proves this for a body whose
      lead sits only under `## Context`, with `## Notes for the agent`
      holding none, for a spec whose first and third criteria both
      declare no `wrong_versions`, checked on two separate calls. The
      existing witness still reads two lines, naming the quoted lead,
      from each of eight bodies, each carrying that lead under
      `## Notes for the agent`, dropping the ninth body it drove before,
      whose lead sat only under `## Context`.
    witness: tests/test_intake.py::test_prose_wrong_version_lines_ignores_a_lead_outside_the_notes_section
    positive_case: >-
      tests/test_intake.py::test_prose_wrong_version_lines_names_each_criterion_that_declares_none
      still reads two lines, naming the quoted lead, from each of its eight
      remaining bodies.
    covers:
      - set: sections of the body
        members:
          - member: a lead outside the notes section, under `## Context` alone
            driven_by: tests/test_intake.py::test_prose_wrong_version_lines_ignores_a_lead_outside_the_notes_section
    wrong_versions:
      - A search of the whole body, every section, not only `## Notes for the agent`.
---

## Context

This spec follows a review of the stack built above `SA-0437`, a review
that files no backlog record of its own. Every line below was read at
`8c32c13f`.

**The mismatch.** `prose_wrong_version_lines` builds the line
`f"{spec.id} criterion {number}: its notes say {lead!r} and it "
"declares no wrong_versions"` (`saffron/intake.py:766`). The phrase "its
notes say" promises the quoted `lead` sits in the spec's notes. The
function's own docstring instead says it searches the whole body
(`saffron/intake.py:753`), and the code matches that docstring:
`match = WRONG_VERSION_LEAD.search(spec.body)` (`saffron/intake.py:757`)
reads every section, not only `## Notes for the agent`. `SA-0437`'s own
acceptance criterion states this as the shape it meant to build: "The
whole body is searched, every section"
(`.saffron/specs/SA-0437-a-queued-spec-listing-wrong-versions-in-prose-prints-no-line-about-it.md:74`).

**The test suite already proves the mismatch.** `tests/test_intake.py:1404-1408`
builds a body whose lead sits only under `## Context`. That lead reads
"Each of these failed its own guard, so watch closely.", and
`## Notes for the agent` holds "Nothing follows here." instead. The test
still asserts two lines quoting that lead
(`tests/test_intake.py:1379-1417`), so the function names "its notes"
for a lead the notes never held.

**Why this matters.** `driver.py check` prints each line
`prose_wrong_version_lines` returns as `concern: <line>`
(`.claude/skills/run-saffron-spec-loop/driver.py:2823`). An operator
reading that concern looks under `## Notes for the agent` for the quoted
phrase, since the line itself says so. Where the lead instead sits under
`## Context` or `## Out of scope`, the operator finds nothing there, and
no gate catches the gap: `coverage_problems` and
`prose_wrong_version_lines` are both pure judges whose own tests check
only the literal text returned, not whether that text names the right
section (`saffron/intake.py:712-767`).

## Problem

In `saffron/intake.py`, add `_NOTES_SECTION`, a module-level compiled
pattern that finds the `## Notes for the agent` heading. It captures
everything up to the next line starting `##`, or to the body's end,
without regard to case. This mirrors `_CRITERIA_SECTION`
(`saffron/intake.py:46-49`).

Change `prose_wrong_version_lines` to search `_NOTES_SECTION`'s captured
text for `WRONG_VERSION_LEAD`'s first match, rather than the whole body.
Where the body holds no `## Notes for the agent` section, return an
empty list, the same as where that section holds no match. Update the
function's docstring to name the section it now reads.
`WRONG_VERSION_LEAD` itself, and every other line of
`prose_wrong_version_lines`, stay as they are.

## Out of scope

- **`WRONG_VERSION_LEAD`'s own pattern.** This spec changes where it is
  searched, not what it matches.
- **`.claude/skills/run-saffron-spec-loop/driver.py` and
  `.saffron/deadcode-allow.py`.** Neither reads where the lead sits, only
  the lines the function returns. Both stay as they are.
- **`SA-0437`'s own queued spec file.** Its acceptance criterion's prose
  still says the whole body is searched. That file sits outside this
  spec's `touches`. This spec does not retire it or edit it. The code it
  already shipped is what this spec corrects.
- **A heading spelled `### Notes for the agent`, or any other level.**
  `_NOTES_SECTION` matches only a line starting `##`, the same as
  `_CRITERIA_SECTION`. A third `#` keeps the line from matching at all.
  Such a heading is out of scope here, the same as for the criteria
  section.
- **A second lead later in the same `## Notes for the agent` section.**
  Only the first match is read, as today.

## Notes for the agent

**One criterion, over existing code.** `prose_wrong_version_lines` and
its two existing tests already exist. This criterion narrows what the
function searches, and corrects the one existing test body that proved
the old, mismatched behavior.

**The fixture helper is unchanged.** `_wrong_version_spec(notes,
context, flags)` already renders `context` under `## Context` and
`notes` under `## Notes for the agent` (`tests/test_intake.py:1357-1376`).
Reuse it for the new witness: call it with the lead inside `context` and
plain text inside `notes`, so the lead sits outside the notes section.

**Drop the mismatched body.** Remove the ninth tuple from
`test_prose_wrong_version_lines_names_each_criterion_that_declares_none`'s
`bodies` list (`tests/test_intake.py:1404-1408`), the one whose lead sits
in `context` while `notes` holds none. Leave its other eight tuples and
its loop as they are.

**Write the new witness.** Add
`test_prose_wrong_version_lines_ignores_a_lead_outside_the_notes_section`,
placed beside the test it narrows. Build a spec with
`_wrong_version_spec("Nothing follows here.", "Each of these failed its
own guard, so watch closely.", (False, True, False))`, the same two
strings the dropped tuple carried. Assert `prose_wrong_version_lines`
returns `[]` on two separate calls, the same double-call shape the other
tests in this file already use.

**The `prose` gate** counts each changed comment and docstring. Write
none with an em dash, a semicolon, a contraction, the perfect tense or a
sentence over 25 words.

**Size.** A prototype measured 64 counted tokens in `saffron/intake.py`
and 88 in `tests/test_intake.py`, 152 in all, against the 1300-token
`bug` ceiling. Each file gained 16 lines and lost 5.
