# Feedback on run-saffron-spec-loop (run 87, 2026-11-28)

Run 87 kept the goal of runs 55 to 86: implement every backlog item. It ran
nine specs in batch 111 and four follow-ups in its finish.

| Spec | PR | Outcome | Spend of budget |
|---|---|---|---|
| `SA-0440` | #1341 | `READY_FOR_REVIEW` | $23.66 of $30 |
| `SA-0442` | #1342 | `READY_FOR_REVIEW` | $43.70 of $60 |
| `SA-0434` | #1343 | `READY_FOR_REVIEW` | $8.52 of $26 |
| `SA-0435` | #1344 | `READY_FOR_REVIEW` | $7.85 of $28 |
| `SA-0436` | #1345 | `READY_FOR_REVIEW` | $24.70 of $36 |
| `SA-0437` | #1346 | `READY_FOR_REVIEW` | $10.85 of $40 |
| `SA-0443` | #1347 | `READY_FOR_REVIEW` | $9.47 of $30 |
| `SA-0438` | #1348 | `REVIEW_INCOMPLETE`, taken by hand | $53.28 of $32 |
| `SA-0444` | | `GATE_ERROR` in its spec review | $4.99 of $60 |
| `SA-0447` | #1349 | `READY_FOR_REVIEW`, a follow-up | $9.79 of $15 |
| `SA-0448` | #1350 | `READY_FOR_REVIEW`, a follow-up | $13.48 of $15 |
| `SA-0449` | #1351 | `READY_FOR_REVIEW`, a follow-up | $9.35 of $20 |
| `SA-0450` | #1352 | `READY_FOR_REVIEW`, a follow-up | $8.58 of $25 |

Each figure is what `driver.py record` prints from the ledger. A follow-up's
figure adds its drafting to its cell. Batch 111 ran at $550 with `--stack
--defer-end-review --partial`, and held back a $137.50 reserve for the finish.
The finish's end review filed 28 findings: 7 blockers, 20 concerns and a note.

## What the run found

1. **`saffron adopt` refused a `REVIEW_INCOMPLETE` task.** `SA-0438` ran past
   its budget, and the operator chose to take it by hand. Two by-hand commits
   went green, and #1348 opened. Adopt then refused the task. Filed as b-4377fa.
2. **The finish left each follow-up spec off every branch.** Its log says each
   one was left out of the commit, and the tree was unchanged. `driver.py
   record` then could not read the branch's copy of any of the four. Filed as
   b-28a499. Step 5 copied the four files into `done/` by hand.
3. **The follow-up writer cited `/dev/null` as a file.** A new file's diff
   header became `/dev/null:203-251`, and the draft went back once. Another
   draft cited an item id that does not exist. Filed as b-296f38.
4. **REBUT withdrew blockers whose sibling builds still passed.** On
   `SA-0449` and `SA-0450`, REBUT tuned each witness to kill the filed
   probe, and the lens withdrew it. The PR seats then found sibling builds
   from each spec's own wrong versions alive. Recorded on b-7f6ce2.
5. **`saffron mutant` counted the find at HEAD.** The mutant for `SA-0445`
   edits text its cell writes, so the find occurs nowhere on `main`. It took
   a throwaway worktree with the prototype applied. Filed as b-03a5c6.
6. **The first wave of seats probed in the review worktree.** Their probes
   collided with the delegate's fixes, which waited as patches. Later seats
   each probed in a worktree of their own, as their brief said.
7. **The restack refused twice before it ran.** `driver.py rebase` refused a
   branch checked out in a worktree, and a local branch ahead of its record.
   Each worktree was detached and each review commit pushed first.

## What the reviews found

Every PR seat finding that the in-cell critic missed has a line in
`.saffron/rejections.md`, dated 2026-11-28. Most were witness gaps.

- `SA-0438`: the witness drove no edited parent, and the cross-batch hop keyed
  on a task id that a later push replaces.
- `SA-0440`, `SA-0442`, `SA-0435`, `SA-0436` and `SA-0443`: a witness read
  less than its claim, such as a prompt never read or a positive case missing.
- `SA-0447`: the forge test's own calls never ran under a forced owner.
- `SA-0448`: no witness put a section after the notes.
- `SA-0449`: the witness never compared the comment with the docstring.
- `SA-0450`: the witness passed a build that decides with its own regex.
- `SA-0434` and `SA-0437` needed no change.

## Run 86's items, checked

- [ ] **REBUT's repair turn reads a form gate's own test as a form failure:**
  open, on b-0bd346. No cell ended red on format this run.
- [ ] **REBUT retries an agent that exited with no result event:** open, on
  b-53354f. It did not recur.
- [ ] **A batch reads policy with a loader that accepts it:** open, on
  b-63e07a. No policy change merged during a batch.
- [ ] **The follow-up mint and `next-id` read open spec pull requests:** open,
  on b-90c8fa. No id collided this run.
- [ ] **A hung network create names its recovery:** open, on b-f4de7d. No
  network create hung.
- [x] **The skill refreshes a queued spec's citations once a sibling merges:**
  `driver.py check` ran `cite` over each spec before the batch.
- [x] **The skill says what to do when admission refuses `--partial`:** the
  batch ran at $550 with `--partial`. Its log reads `refusals: 0`,
  and all nine specs started.

## Summary: what Saffron should absorb next

1. **REBUT reruns each sibling build before a lens withdraws.** A phase
   change, on b-7f6ce2. Item 4 reached two PR seats as blockers.
2. **The finish puts each follow-up's spec on a branch.** A phase change, on
   b-28a499. Item 2 left four specs on no branch.
3. **`saffron adopt` takes a `REVIEW_INCOMPLETE` task.** A tool change, on
   b-4377fa. Item 1 left #1348 outside the stack.
4. **The follow-up writer's citation check reads `/dev/null` as no file.** A
   tool change, on b-296f38. Item 3 cost a redraft.
5. **`saffron mutant` counts the find at a named ref.** A tool change, on
   b-03a5c6. Item 5 needed a throwaway worktree.
6. **The seat prompt says to probe in a worktree of the seat's own.** Skill
   text, for item 6. `REVIEW-PROMPT.md` is the place.

This PR changes no skill text.

## Next run

Run 88 runs batch 112 over `SA-0444`, `SA-0445` and `SA-0446`, once #1348 and
this stack merge.
