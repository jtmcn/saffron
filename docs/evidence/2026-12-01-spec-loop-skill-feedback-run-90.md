# Feedback on run-saffron-spec-loop (run 90, 2026-12-01)

Run 90 kept the goal of runs 55 to 89: implement every backlog item. It
wrote three specs through `create-saffron-spec`, then ran them in two
batches. Batch 114 ran `SA-0462` and `SA-0464`. Batch 115 ran `SA-0463`
alone, after batch 114 failed on infrastructure. Only one of the three
cells packaged on its own.

| Spec | PR | Outcome | Spend of budget | Turns |
|---|---|---|---|---|
| `SA-0462` | #1381 | `REBUTTAL_UNJUDGED`, finished by hand | $44.99 of $52 | 267 |
| `SA-0464` | #1382 | `ORPHANED` twice, finished by hand | $91.95 of $55 | 636 |
| `SA-0463` | #1383 | `READY_FOR_REVIEW` | $26.24 of $55 | 166 |
| finishing layer | #1384 | follow-up `SA-0465` drafted, unrun | | |

Spend is what `driver.py record` prints from the ledger. Turns sum the
IMPLEMENTING and REPAIRING attempts in the ledger. `SA-0464`'s count spans
two runs of one task. The cells spent $163.18. Finish 114 spent $14.66 and
finish 115 spent $2.10. `SA-0464` ran $36.95 over its budget because the
batch restarted it, which is accepted and noted.

Correction to run 89: its finish spent $29.87, not $23.22.

## What the run found

1. **A REBUT agent crash left eight blockers unjudged.** `SA-0462`'s REBUT
   agent exited with code -6 and no result. The task ended
   `REBUTTAL_UNJUDGED` with no pull request. Six of the eight blockers were
   real. The operator chose to finish it by hand. Filed as b-acecf4.
2. **The cell runtime failed twice on one task.** `SA-0464`'s first run went
   green and through REBUT, then failed in teardown. The batch started the
   task again from scratch, and that run failed in its first repair. The
   first run's exported patch passed `make check` unchanged and became
   #1382. Recorded on b-f582ee.
3. **A wedged cell outlived every teardown command.** `container stop` hung,
   and `kill` and `delete --force` returned 0 with the cell still listed.
   Two runtime helpers survived `container system stop`. Ending those two
   processes freed the cell. Recorded on b-490c9c.
4. **A finish whose publish escalated could not run again.** Finish 114
   refused at publish because #1382 still targeted `main`. A second finish
   refused a batch that already holds an end review. The delegate pushed
   the finishing layer by hand as #1384, with no ledger fact. Filed as
   b-e556a8.
5. **The stack merged in two parts.** `SA-0463`'s own end review needed
   `SA-0464`'s fix live, or it would charge `SA-0463` with the other layers'
   files. So #1381, #1382 and #1384 merged first. `SA-0463` was then rebased
   onto `main`, and finish 115 drained clean.
6. **The driver warned to hold a push it need not.** `status` named the
   batch 115 shell as a cell building on `saffron/SA-0462`. Filed as
   b-945d0f.
7. **Two scratchpad files vanished mid-run.** `checkq.sh` and `cell.env`
   were gone, and nothing else was. The delegate recreated both. The cause
   is unknown.

## What the reviews found

Every PR seat finding that the in-cell critic missed has a line in
`.saffron/rejections.md`, dated 2026-12-01.

- `SA-0462`: six witnesses passed a wrong edit at the cell's head. Both
  seats then found five more witness holes and a restated state set.
- `SA-0464`: four witnesses left a spec-named case undriven, and one
  docstring said every other base raised.
- `SA-0463`: one witness drove two rows in one state only, and no witness
  adopted over no earlier push.

In each spec, the seats' wrong versions of the source failed a test. Every
hole they found was in a witness or a docstring.

## Run 89's items, checked

- [ ] **The end review lets a review commit keep the code's text true:**
  open, on b-651e80. No finish here reverted a review commit.
- [ ] **The driver takes a dropped layer out of a linked stack:** open, on
  b-67ab3a. No layer was dropped.
- [ ] **The finish commits each follow-up's spec text:** open, on b-28a499.
  Finish 114 committed `SA-0465`'s text, but it ran no follow-up.
- [ ] **A held blocker on an equivalent mutant is marked as held:** open, on
  b-92c92a. No REBUT held one.
- [ ] **The mutants header says when no read ran:** open, on b-e074df.

## Summary: what Saffron should absorb next

1. **REBUT retries a crashed agent once.** A phase change, on b-acecf4.
   Item 1 cost an operator question, eight probes and three review commits.
2. **A green, rebutted patch packages when teardown fails.** A phase change,
   on b-f582ee. Item 2 cost $36.95 over budget and a hand-applied patch.
3. **The finish resumes at publish, or retargets each base first.** A phase
   change, on b-e556a8. Item 4 cost a hand push with no ledger fact.
4. **Teardown frees a wedged cell.** A tool change, on b-490c9c. Item 3
   took five commands and two process kills.
5. **The hold warning reads a cell's own base.** A tool change, on
   b-945d0f.

This PR changes no skill text.

## Next run

The queue holds `SA-0465`, finish 114's follow-up. Run 91 runs it beside
the next backlog items turned into specs.
