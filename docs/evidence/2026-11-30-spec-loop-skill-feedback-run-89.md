# Feedback on run-saffron-spec-loop (run 89, 2026-11-30)

Run 89 kept the goal of runs 55 to 88: implement every backlog item. It ran
four specs in batch 113. Its finish ran two follow-ups, and the operator
dropped one of them.

| Spec | PR | Outcome | Spend of budget | Turns of ceiling |
|---|---|---|---|---|
| `SA-0455` | #1367 | `READY_FOR_REVIEW` | $19.99 of $50 | 92 of 170 |
| `SA-0457` | #1368 | `READY_FOR_REVIEW` | $7.26 of $30 | 54 of 80 |
| `SA-0456` | #1369 | `READY_FOR_REVIEW` | $18.92 of $30 | 66 of 120 |
| `SA-0458` | #1370 | `READY_FOR_REVIEW` | $5.99 of $20 | 21 of 90 |
| `SA-0460` | #1371 | dropped by the operator | $7.32 of $8 | 37 of 30 |
| `SA-0461` | #1372 | `READY_FOR_REVIEW` | $11.00 of $20 | 34 of 70 |

Spend is what `driver.py record` prints from the ledger. Turns count the
IMPLEMENT and repair sessions. Batch 113 ran at $350 with `--stack
--defer-end-review` and held back an $87.50 reserve. Its four cells spent
$52.16. The ledger holds $75.38 over all six tasks, so the finish spent
$23.22. `SA-0460` ran 7 turns past its ceiling, which is accepted and noted.

## What the run found

1. **PACKAGE built each layer on the reviewed head below it.** Each review
   commit was pushed while the next cell ran. Each PACKAGE then rebased its
   layer onto that pushed head. The stack needed no restack and no base
   moved by hand. Runs 87 and 88 both rebuilt their chains by hand.
2. **The finish ran its follow-ups and pushed its layer.** Finish 113 ran
   `SA-0460` and `SA-0461` green and pushed #1373. Recorded on b-4a9207.
   It still left both spec texts out of its commit. Recorded on b-28a499.
3. **A follow-up reverted a true docstring and pinned the false one.**
   `SA-0457`'s review commit fixed a docstring that the diff had made false.
   The end review read that as a breach of the spec's "does not edit" line.
   `SA-0460` put the false text back and pinned it in a test. The operator
   dropped it. Filed as b-651e80.
4. **Dropping that layer took an unstack by hand.** The finish linked all
   seven pull requests as GitHub stack #1374, which refused a base change.
   The delegate unstacked it, moved #1372's base, rebuilt two layers and
   pushed each with a lease. `driver.py stack --top` then listed the dropped
   #1371 and left out the finishing layer #1373. The stack was linked by
   hand. Filed as b-67ab3a.
5. **REBUT kept a blocker the seats showed equivalent.** `SA-0455`'s host
   kept one adequacy blocker on a `preserves` criterion, for a line the
   diff never wrote. Recorded on b-92c92a.
6. **The operator took the layering call for `SA-0461`.** It makes
   `saffron/record/` import `saffron.scheduler` for the first time. The
   operator accepted the import.

## What the reviews found

Every PR seat finding that the in-cell critic missed has a line in
`.saffron/rejections.md`, dated 2026-11-30.

- `SA-0455`: migrate copied the scheduler's untrusted push states with
  nothing tying them, and two lines cited only the older item.
- `SA-0457`: a docstring went false under the diff, and the mutants header
  claims a read on paths that read nothing. The second is b-e074df.
- `SA-0456`: the follow-up witness never read the resend prompt. Two Spec
  seat probes blanked the citation reason, and both passed.
- `SA-0458`: one assertion could never fail, and a comment denied a copy.

The seats killed every wrong version each spec declared. The only survivors
were equivalent mutants, on `SA-0455` and `SA-0456`.

## Run 88's items, checked

- [ ] **REBUT's repair turn covers `integrity`:** open, on b-8826cf. No
  REBUT added a suppression this run.
- [x] **The driver retargets each base before such a push:** not needed this
  run, as item 1 says. b-f91b7b stays open for the reordering case.
- [ ] **The finish reads each layer's pull request base:** open, on
  b-3e49f0. Every layer here had its own task, so the case never arose.
- [ ] **Adopt moves a task off a PR merged into another branch:** open, on
  b-72892c. Nothing was adopted this run.
- [ ] **The `prose` gate reads `docs/evidence/`:** open, on b-e9cd43. No
  layer wrote there.

## Summary: what Saffron should absorb next

1. **The end review lets a review commit keep the code's text true.** A
   phase change, on b-651e80. Item 3 cost a dropped layer, a restack and an
   operator question.
2. **The driver takes a dropped layer out of a linked stack.** A tool
   change, on b-67ab3a. Item 4 took five commands by hand.
3. **The finish commits each follow-up's spec text.** A phase change, on
   b-28a499. Step 5 placed `SA-0461` in `done/` by hand.
4. **A held blocker on an equivalent mutant is marked as held.** A phase
   change, on b-92c92a. Item 5 reached both seats as a question.
5. **The mutants header says when no read ran.** A prompt change, on
   b-e074df.

This PR changes no skill text.

## Next run

The queue is empty once this stack merges. Run 90 turns the next backlog
items into specs through `create-saffron-spec`.
