---
id: b-8826cf
title: "A rebuttal that adds a suppression ends its task EXHAUSTED, since REBUT's one repair turn covers form gates and not `integrity`"
status: open
tier: 2
filed: 2026-10-29
specs: []
prs: []
commits: []
cites: [§5.4, §5.6]
related: [b-92c92a]
---

## Problem

Found in the spec loop's run 50, on `SA-0325` in batch 59.

Attempt 1 was green. REVIEW raised three blockers, and REBUT fixed all
three. Its fix for the contract blocker put a closure inside a loop, and
ruff flagged B023 on ten lines. REBUT silenced each one with a `noqa`
comment. `integrity` counted ten new failures, and REBUT does not re-enter
the repair loop. The task ended `EXHAUSTED` at $18.23 of $20 on a diff
whose only defect was the suppressions.

The delegate moved the closure above the loop by hand (`2992c066`, #989).
That cleared B023 with no suppression, and `saffron adopt` re-gated it
green.

## Done looks like

A rebuttal whose only new failures are ones a repair turn could clear gets
that turn. Or REBUT's prompt says a suppression fails `integrity`, and a
measured run shows it no longer writes one.

## Record

- 2026-10-29: filed from the spec loop's run 50.
- 2026-11-07: retitled in grooming. Since `SA-0311`, REBUT gets one repair turn for form gates. `integrity` is a core gate, so a suppression still gets none.
- 2026-11-08: recurred in the spec loop's run 55, on `SA-0338` in batch 70.
  REBUT fixed nine blockers, and its own new comment added one `prose` hit.
  The task ended `EXHAUSTED`, and its five children were refused by reach.
- 2026-11-09: recurred in the spec loop's run 56. `SA-0353`'s REBUT fixed twelve adequacy blockers and its new witness wrote `import pytest as _pytest`. That one line failed `structure` and `tests/test_saffron_gates.py::test_structure_names_its_tool_and_passes_on_this_repos_code`, and the task ended `EXHAUSTED` at $53.80 of $60. `SA-0356` was refused by reach. A one-line review commit turned both green.
- 2026-11-29: recurred in the spec loop's run 88. `SA-0446`'s REBUT added `# noqa: BLE001` in `tests/test_spec_review_mutants.py`, and `integrity` refused it. The cell ended `EXHAUSTED` again. The operator took the task by hand. A review commit removed the suppression, since the repo enables no BLE rule, and the work was adopted green. #1363 now carries it.
