# Feedback on run-saffron-spec-loop (run 88, 2026-11-29)

Run 88 kept the goal of runs 55 to 87: implement every backlog item. It ran
three specs in batch 112. Its finish drafted three follow-ups and ran none.

| Spec | PR | Outcome | Spend of budget |
|---|---|---|---|
| `SA-0445` | #1360 | `READY_FOR_REVIEW` | $44.11 of $72 |
| `SA-0446` | #1363 | `EXHAUSTED`, taken by hand | $30.80 of $60 |
| `SA-0444` | #1361 | `READY_FOR_REVIEW` | $20.46 of $60 |

Each figure is what `driver.py record` prints from the ledger. Batch 112 ran
at $450 with `--stack --defer-end-review`, and held back a $112.50 reserve.
The finish's sessions spent $52.17. Its end review filed 19 findings, and 9
blockers among them were false, as item 3 says.

## What the run found

1. **REBUT added a suppression and ended the task `EXHAUSTED`.** `SA-0446`
   was green before REBUT. Its rebuttal fixed both witness blockers, then
   added `# noqa: BLE001`, which `integrity` refuses. The repo enables no BLE
   rule. The operator chose to take it by hand. Recorded on b-8826cf.
2. **A restack made GitHub mark #1362 merged.** #1362 was based on
   `saffron/SA-0444` when one push moved that branch to contain SA-0446's
   head. GitHub closed #1362 as merged into `saffron/SA-0444` and deleted its
   head. Nothing reached `main`. The branch was restored and #1363 opened.
   The driver's `rebase` left out the layer adopted after the batch, so the
   chain was built by hand. Filed as b-f91b7b, and recorded on b-f10412.
3. **Adopt refused the replacement pull request.** `saffron adopt SA-0446
   1363` said the task already carries #1362. The operator chose to run
   #1363 unadopted, as `SA-0438`'s #1348 ran. The finish then reviewed
   SA-0444's layer from SA-0445's head. That charged SA-0446's files to
   SA-0444 as nine false blockers. Filed as b-72892c and b-3e49f0.
4. **The finish's follow-ups never ran.** Its batch refused `SA-0457`,
   `SA-0458` and `SA-0459` for touches overlapping open #1363. `SA-0460`'s
   writer hit its budget cap with no output. Step 5 queued `SA-0457` and
   `SA-0458`. `SA-0459` was declined, since `TURN_PROMPTS` is the registry
   it calls misplaced. Recorded on b-4a9207.
5. **The `prose` gate passed new prose under `docs/evidence/`.** SA-0444's
   README carried three em-dashes, a semicolon and five long sentences. The
   Standards seat found them by running the gate's own check by hand.
   Recorded on b-e9cd43.
6. **A stale log fooled a wait.** A `make check` waiter matched `make exit`
   in a log left by an earlier session under the same name. The waiter was
   re-armed on the log's head line.

## What the reviews found

Every PR seat finding that the in-cell critic missed has a line in
`.saffron/rejections.md`, dated 2026-11-29.

- `SA-0444`: the helper witness never checked that HEAD reached either repo.
  A helper building an empty repo passed all 59 tests. The README hid the
  bundle and its prerequisite commit.
- `SA-0445`: the `keep_dir` docstring named one error return of several. Two
  Spec seat notes were measured and kept. A literal 9.0 equals the formula,
  and the fixtures carry no model to compare.
- `SA-0446`: the module docstring counted readers it never named. The Spec
  seat killed 37 of 37 probes. One note on a cached head was kept, since the
  fetch counter already kills that wrong version.

## Run 87's items, checked

- [ ] **REBUT reruns each sibling build before a lens withdraws:** open, on
  b-7f6ce2. SA-0445's two withdrawn blockers held at the PR seats.
- [ ] **The finish puts each follow-up's spec on a branch:** open, on
  b-28a499. The finish committed its layer to the mirror and pushed nothing.
- [x] **`saffron adopt` takes a `REVIEW_INCOMPLETE` task:** specified as
  `SA-0455` (#1356), queued for batch 113.
- [x] **The follow-up writer's citation check reads `/dev/null` as no
  file:** specified as `SA-0456` (#1357), queued for batch 113.
- [ ] **`saffron mutant` counts the find at a named ref:** open, on
  b-03a5c6. No mutant was written this run.
- [x] **The seat prompt says to probe in a worktree of the seat's own:**
  every seat this run probed in its own worktree, as its brief said.

## Summary: what Saffron should absorb next

1. **REBUT's repair turn covers `integrity`, or REBUT never adds a
   suppression.** A phase change, on b-8826cf. Item 1 cost a by-hand adopt
   and two operator questions.
2. **The driver retargets each base before a push that would contain a
   child's head.** A tool change, on b-f91b7b. Item 2 closed a reviewed
   pull request.
3. **The finish reads each layer's pull request base.** A phase change,
   on b-3e49f0. Item 3 put nine false blockers in front of the operator.
4. **Adopt moves a task off a pull request merged into a non-default
   branch.** A tool change, on b-72892c. Item 3 left #1363 unowned.
5. **The `prose` gate reads `docs/evidence/`, or says it is exempt.** A gate
   change, on b-e9cd43. Item 5 reached a seat as a concern.

This PR changes no skill text.

## Next run

Run 89 runs batch 113 over `SA-0455`, `SA-0456`, `SA-0457` and `SA-0458`,
once this stack merges.
