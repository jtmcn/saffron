# Feedback on run-saffron-spec-loop (run 86, 2026-11-27)

Run 86 kept the goal of runs 55 to 85: implement every backlog item. It ran
four specs over four batches and one finish. Two batches started no cell.

| Batch | Spec | PR | Outcome | Cell spend of budget |
|---|---|---|---|---|
| 107 | `SA-0430` | #1320 | `READY_FOR_REVIEW`, then PACKAGE failed | $22.86 of $32 |
| 108 | `SA-0429`, `SA-0431` | | `ORPHANED`, no cell started | $0 |
| 109 | `SA-0429`, `SA-0431` | | `ORPHANED`, no cell started | $0 |
| 110 | `SA-0429` | #1327 | `READY_FOR_REVIEW` | $28.36 of $42 |
| 110 | `SA-0431` | #1336 | `EXHAUSTED`, adopted | $62.15 of $66 |
| 110 | `SA-0432` | #1337 | `REBUTTAL_UNJUDGED`, adopted | $23.92 of $62 |
| finish 110 | `SA-0441` | #1333 | `READY_FOR_REVIEW` | $8.55 of $18 |

Each cell figure is the batch log's outcome line. The ledger's task totals
run higher, since they add the spec review and any earlier attempt.
`SA-0431`'s total is $101.46, with two IMPLEMENT runs around a rate limit.
Batch 110 ran at $400 with `--stack --defer-end-review`, spent $161.00 and
ended `DRAINED`. Batches 107, 108 and 109 ended `INFRASTRUCTURE`.

Beside the loop, the spec chain wrote eight specs from `SA-0435` to `SA-0444`.
Batch 111 runs nine queued specs at $550.

## What the run found

1. **A policy merge broke a running batch.** #1319 merged `SA-0431`'s spec at
   17:11 UTC, while batch 107 ran. It added `witness.assertion` to
   `.saffron/policy.yaml`, and the loader for that key landed only with #1336.
   `SA-0430` went green at 17:54 UTC, and PACKAGE then failed. The delegate
   packaged it by hand. Filed as b-63e07a.
2. **The cell runtime wedged until a reboot.** After a proxy and its networks
   were removed, a second `network create --internal` hung. Batches 108 and
   109 each ended within six minutes at $0. Filed as b-f4de7d, beside
   b-b6b5c5 for the pool walk.
3. **Two cells were adopted by hand.** `SA-0431` ended `EXHAUSTED` when REBUT
   left a file unformatted. The `tests` gate also went red, since one test runs
   the format gate, so no repair turn ran. `SA-0432`'s REBUT crashed with
   exit -6. Two review commits each, then `saffron adopt` moved both to
   `READY_FOR_REVIEW`. Recorded on b-0bd346 and b-53354f.
4. **A follow-up took an id an open spec held.** Spec pull request #1332 held
   `SA-0441`. Finish 110 minted its follow-up as `SA-0441` too, and the spec
   moved to `SA-0444`. Recorded on b-90c8fa.
5. **Batch 111 could not admit all nine specs.** The batch log prints $828 to
   run every candidate and keep both shares whole. The delegate reports that
   `--partial` refused the night, and the batch ran at $550.
6. **A spec needed its citations refreshed after a merge.** `SA-0429` moved
   five lines in `ledger.py` and `cli.py` that `SA-0438` cited. The delegate
   refreshed them by hand as #1338 before batch 111.

## What the reviews found

- `SA-0429`: a helper restated `_seed_task`, a repeat adopt was a decline
  and not a red re-gate, and two comments went stale.
- `SA-0431`: a summary was pinned only by substring, and five docstrings went
  stale. The format-only red is item 3.
- `SA-0432`: seven probe gaps. The stall witness never read that a refusal
  reached ssh. The keepalive members never read that their stand-in ran.
- `SA-0441`: the preserve witness never drove a state outside the kept set
  or an empty url. A docstring cited `cli.py` by line.

Each finding has a line in `.saffron/rejections.md`, dated 2026-11-27.

## Run 85's items, checked

- [ ] **A cell runs no full suite during REBUT:** open, on b-f582ee. No
  container refused an exec this run.
- [x] **`saffron adopt` takes an `ORPHANED` or `REBUTTAL_UNJUDGED` task:**
  done in #1320 and #1327. `SA-0432` took that route in item 3.
- [ ] **The queue checks two queued specs' claims against each other:** open.
- [ ] **REBUT retries an agent that exited with no result event:** open, on
  b-53354f. It recurred as item 3.
- [ ] **The `terms` gate reads `CONTEXT.md`'s _Avoid_ words in Python:** open,
  on item 174.

## Summary: what Saffron should absorb next

1. **REBUT's repair turn reads a form gate's own test as a form failure.** A
   phase change, on b-0bd346. Item 3 is the evidence, and its rejection line
   sits in bucket 1.
2. **REBUT retries an agent that exited with no result event.** A phase
   change, on b-53354f. Item 3 is its third sighting.
3. **A batch reads policy with a loader that accepts it, or pins it.** A tool
   change, on b-63e07a. Item 1 cost a batch.
4. **The follow-up mint and `next-id` read open spec pull requests.** A tool
   change, on b-90c8fa. Item 4 is the evidence.
5. **A hung network create names its recovery.** A runtime and host change,
   on b-f4de7d and b-b6b5c5. Item 2 cost two batches and a reboot.
6. **The skill refreshes a queued spec's citations once a sibling merges.**
   Skill text, for item 6. `driver.py` already resolves citations, and the
   step that runs it before a batch is the change.
7. **The skill says what to do when admission refuses `--partial`.** Skill
   text, for item 5. The budget stays the operator's call.

This PR changes no skill text.

## Next run

Run 87 reads batch 111's outcomes, then reviews and stacks what it produced.
