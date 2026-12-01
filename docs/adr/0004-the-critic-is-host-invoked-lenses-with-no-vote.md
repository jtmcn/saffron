---
id: 4
title: "The critic is host-invoked lenses, and any one blocker goes to REBUT"
status: accepted
date: 2026-09-22
supersedes: []
superseded_by: []
appendices: [A, K, L, Q]
principles: [4, 9, 15, 16, 17, 18, 27, 28, 29, 30, 34, 36, 42, 48, 50, 51, 55, 57, 58, 61]
---

## Context

Appendix A replaced a majority of lenses with any single blocker, because a
vote over disjoint lenses never votes. In Appendix K three tasks went green,
and the one reviewed was broken in ways only an adversary found. So the critic
is the component that makes the loop's output mean anything.

Appendix L built the critic and measured it against a diff whose defects were
written down first. It found the worst one as a `blocker`, and four true
defects the prior review had not. It invented none. L also found two lenses
filing one finding, so the lenses are less disjoint than §5.5 assumed.

Appendix Q moved every lens out of the implementer's container. Until rev 21
each lens was a new conversation in the implementer's own cell.

The decision is spread across §3.3, §5.5, §5.5.1, §5.6 and §11. Two rules
live only in code. `saffron/cell/session.py` holds REBUT's budget check, and
`saffron/phases/rebut.py` has the adequacy session answer the host's blockers.

## Decision

REVIEW is a set of lenses. Each lens is a fresh, read-only session with its own
remit. Its prompt asks for the reason not to merge the change, and forbids
inventing one. The four lenses are correctness, contract, adequacy and conventions.
ADR 3 records what adequacy is, and ADR 8 records conventions.

The host starts every lens itself. A lens is never a subagent, because the
model decides when to spawn a subagent. A lens that runs only when the model
thinks it relevant is a suggestion. Every declared lens runs on every
reviewed diff, at every risk tier. A lens that errors stops the task at
`REVIEWING`, so an unrun lens never reads as a clean review.
Amended 2026-11-07, by hand for b-80cc6e: since `SA-0287` that stop ends
`REVIEW_INCOMPLETE`, a decided state, and the task is not left at `REVIEWING`.

Each lens runs in a critic cell. The cell is a new container whose tree is the
base with the exported patch applied, so a lens reads the patch that ships.
The gate table a lens is shown comes from a gate-only cell on the same tree. A
patch that does not apply ends the task `EXHAUSTED`, so a forged export is no
free way past the critic. A binary change is the one exception. Its stub
applies to no base, and it ends `GATE_ERROR`, charged to nobody. Nothing ships
from it, so it is no way past the critic either.

A finding is a claim. The host counts it only if it anchors, either inside a
diff hunk or on a line that names an identifier the diff changed. A dropped
finding is recorded with `anchored = false`, never deleted. The host also
files blockers. A vacuity probe that survives promotes its finding, and a
criterion probe that survives becomes an adequacy finding (ADR 3). A
criterion-probe session or probe cell that errors leaves its claim `unproven`,
and the task goes on.

Severity has three levels. A `blocker` goes to REBUT. A `concern` reaches the
operator. A `note` appears in the pull request and is counted in no severity
total.

There is no vote. Any one anchored blocker goes to REBUT, unless the task is
already over its budget. No ceiling check stops REVIEW. REBUT checks the spend
ceiling before the rebuttal turn, and a task over it ends `EXHAUSTED` with its
findings written.
Amended 2026-10-03, `SA-0203`: a task at or past its budget still goes to
REBUT, once. Its REBUT sessions share a fixed cap of $7.00, and a session the
cap cannot cover does not start. A REBUT the cap cuts short ends `EXHAUSTED`
with its blockers standing, never halted at `REBUTTING`.
Amended 2026-10-07, `SA-0231`: the cap holds under the budget too, and is
$10.00, the most any of 67 measured REBUTs spent ($9.29, `SA-0223`), rounded
up. A REBUT it cuts short, where `run_rebut` would halt at
`REBUTTING`, ends `EXHAUSTED` saying REBUT ran out of its budget.
Amended 2026-10-14, `SA-0293`, never implemented: the verdicts draw on a $2.00 reserve on top
of the cap, plus what the rebuttal turns left of it. A costly fix can no
longer starve the verdict (b-4901d2).
Amended 2026-10-15, by hand for b-4901d2 in place of `SA-0293`: the
extraction draws on a $4.00 reserve plus what the rebuttal turn left. The
verdicts draw on $2.00 plus what the extraction left. A costly fix starved
the extraction of `SA-0273`.
Amended 2026-10-20, `SA-0299`: a host-filed survivor counts whether or not it
anchors. One that does not anchor is still recorded `anchored = false`.
Each goes to REBUT as an anchored blocker does
(b-e40d09).

Amended 2026-12-01, `SA-0466` (b-acecf4): a fix turn that ends with no result
event and leaves HEAD unmoved attempted nothing. A second fix turn follows it
on a fresh $10.00 cap, and the reserves open from what that turn left. Both
turns' costs count, so REBUT can spend past its cap by one crashed fix turn.

Otherwise the implementer gets one attempt to fix each blocker or argue against
it. A rebuttal that neither moved HEAD nor argued halts at `REBUTTING`, and the
gates do not run. Otherwise the gates run again, and a red re-run ends the task
`EXHAUSTED`. Then each lens with a blocker answers it in a fresh session, in a
critic cell rebuilt from the post-rebuttal patch. The answer is `confirmed`,
`withdrawn` or `contradicted`. The adequacy
session answers the host's blockers too. Each session also reads the diff
REVIEW saw, because a blocker's line number was filed against that tree. A
verdict set that leaves a blocker unanswered is an error, never a withdrawal. A
verdict session that errors halts the task at `REBUTTING`.
Amended 2026-11-07, by hand for b-80cc6e: since `SA-0276` each halt this
paragraph names ends `REBUTTAL_UNJUDGED`, a decided state, and the task is not
left at `REBUTTING`.

Any confirmed blocker reaches `READY_FOR_REVIEW`, whether the implementer
argued against it or fixed it and stayed green. So do a withdrawn set and a
green fix. So does a contradicted blocker, whose rebuttal and finding rest on
two spec lines that disagree (`SA-0188`). The lens quotes both lines. The host
demotes the answer to `confirmed` unless each quote is in the spec text shown
and the two differ. The operator adjudicates a confirmed or contradicted
blocker in the pull request.

Inside a stack batch, ADR 7 takes four exceptions to this decision for its end
review. Every in-cell critic keeps it whole.

## Principles

- **4** upholds. No lens runs in the container the implementer had root in.
  The gate re-run after a rebuttal still does. Q keeps the repair loop's suites
  in the cell as feedback, and the REBUT re-run follows that reasoning, since
  PACKAGE re-verifies. Each session's spend cap is the runtime's in-cell
  backstop, which §4.3 calls worthless as a guarantee. The host sums REVIEW's
  cost only after every session has run.
- **9** upholds. Any one blocker routes to REBUT. Disjoint lenses never form a
  majority, and overlapping ones agree for reasons that are not evidence
  (principle 51).
- **15** departs. At REVIEW a lens's finding counts only once the host anchors it. At
  REBUT the adequacy session can withdraw a probe the host ran and saw
  survive, so a reading overrules a measurement. ADR 3 records the same step.
- **16** upholds. The budget exit keeps the work. The findings are written,
  and the branch is pushed unpackaged when `scope` passes it.
- **17** departs. A lens runs on a $2 floor after the budget is gone, so REVIEW
  spends past the ceiling. REBUT refuses only once the task is already over.
  Below that, its rebuttal, extraction and verdict sessions run on the same
  floored cap, never reduced between sessions (item 120).
- **18** departs. REBUT extracts its output in a separate turn. A lens and a
  verdict session emit their block in the same turn as the work, with
  read-only tools.
- **27** upholds. The verdict session reads each blocker against the diff it
  was filed on, since the rebuttal moves its line.
- **28** departs. `LensReview.drop_rate` excludes a host-filed survivor, and the
  ledger's drop rate in §4.1 counts it against the lens (backlog item
  b-b431c1). Since `SA-0299` a survivor that fails
  to anchor still reaches REBUT (backlog item b-e40d09).
- **29** departs. "Any one blocker goes to REBUT" has an exception. REBUT's
  budget check sends a task over its ceiling to `EXHAUSTED` with no rebuttal.
  That also narrows ADR 3's rule that a surviving probe reaches REBUT. §4.3's
  rule that every phase is bounded on spend has one too, since REVIEW is not.
  §5.5.1 states REVIEW's exemption but cites a §5.5 sentence that does not
  exist. Only a comment in `saffron/cell/session.py` states REBUT's check
  (backlog item b-26315b).
- **30** departs. At least seven sentences still call the lenses disjoint,
  where L measured an overlap:
  - §4.6, §5.5 and §7's plausible-but-wrong row in `DESIGN.md`.
  - `CONTEXT.md`'s entry for a lens.
  - The lens comment in `ontology/factory.ttl`, and a shape comment in
    `ontology/shapes/factory-shapes.ttl`.
  - Backlog item 79.

  Backlog item b-ac97c0 owns these.
- **34** departs. A lens that errors stops the task, so an absent review never
  reads as a clean one. A criterion-probe session that errors does not. Its
  claim is filed `unproven`, and the watch line counts it as unnamed, the same
  as a session that named no edit (backlog item b-7c88f8).
- **36** departs. A verdict set missing a blocker is an error, not a partial
  result read as withdrawals. A probe cell that errors part-way leaves every
  later claim `unproven`, and the task reaches `READY_FOR_REVIEW` on the
  partial set (backlog item b-7c88f8).
- **42** upholds. The budget exit ends a reviewed diff with no pull request,
  and the pushed branch keeps it readable.
- **48** upholds. The lenses look for what the gates did not check, which is
  why the critic runs after the gates pass.
- **50** upholds. The critic does not replace the operator. The operator
  merges and adjudicates an argued blocker.
- **51** departs. The no-vote rule rests on disjoint lenses, and L measured two
  lenses filing one finding. No production check reads overlap. The scoring
  harness keeps one finding per defect per run, so it shows overlap only across
  runs. Item 6 records that the overlap did not recur. §5.5.1 records a class
  owned by nobody. Every prompt still routes callers and downstream findings to
  the retired blast radius lens.
- **55** upholds. Five routes reach `READY_FOR_REVIEW`. The fourth is a fix
  that committed and stayed green, whose blocker the verdict still confirmed.
  The fifth is a contradicted blocker, counted apart from the confirmed ones.
  `rebuttal.json` tells the routes apart, and the sustained blockers alone do
  not. Three routes share `EXHAUSTED` at REBUT, and item 132 owns the
  definition that covers only one. Only the budget exit writes no
  `rebuttal.json`, and it emits a `Budget` event. §3.3 draws only the red
  re-run. The three halts sit in states `saffron/reconcile.py` counts as in
  flight, so a batch scan reads a deliberate halt as a crash. Item 120 owns
  that for `REBUTTING`, and backlog item b-032c3e for `REVIEWING`.
- **57** upholds. This ADR condenses §3.3, §5.5, §5.5.1, §5.6 and §11. It adds
  two rules no section states. REBUT's budget check is in
  `saffron/cell/session.py`. The adequacy session answering host blockers is a
  stopgap that backlog item b-9ed36d holds open.
- **58** upholds. A lens in the implementer's cell was a fresh conversation on
  a tree the implementer controlled. The critic cell does not rely on the
  implementer having been honest.
- **61** departs. `harness/lens_scoring.py` scores the lenses on a declared
  fixture. No adjudication is written to the ledger, so §11's count of agreed
  blockers has no input on real diffs.

## Consequences

Every lens and every criterion-probe session is a paid session on every
reviewed diff. Each is capped at what is left of the budget, with a $2 floor,
and the cap is not reduced between sessions. REBUT adds the rebuttal turn and
one verdict session per lens with a blocker. The rebuttal is two turns, one
to argue or fix and one to extract. An extraction that is not the schema gets
one re-ask in the same session, so a third turn can run (`SA-0341`). REBUT's budget is its own: a
$10.00 cap and two reserves, whatever the task has left (`SA-0231`,
b-4901d2).

Whether the critic earns its cost is to be measured, not argued. §11 asks for
the count of blockers the operator agrees with, and nothing records it yet.
It names cutting a lens whose count trends toward zero as an option, not a
rule. `harness/lens_scoring.py`
scores the lenses against a fixture whose defects are declared (backlog
item 79).

A risk tier adds no lens. Whether a tier gates one is open. Item 6 closed
without settling it, and backlog item b-07f694 holds the question.
Amended 2026-11-07, by the operator's ruling for b-07f694: no risk tier gates a
lens, so every lens runs at every tier. 100 of 179 specs ran `elevated`, so a
gate would skip a lens on 79 tasks. `DESIGN.md` §5.5.1 and §5.6 record it.
