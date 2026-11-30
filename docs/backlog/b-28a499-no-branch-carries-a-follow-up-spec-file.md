---
id: b-28a499
title: "No branch carries a follow-up's spec file, and the driver's `record` reports the missing copy as unreadable"
status: open
tier: 3
filed: 2026-11-28
specs: []
prs: []
commits: []
cites: [§5.7]
related: [b-703e64, b-fdbedc]
---

## Problem

Found in the spec loop's run 87, finishing batch 111.

`commit_finish` leaves each follow-up layer's spec out of the finishing
commit, by design (b-703e64). It writes the text to the batch tree's
`ran/` directory and emits "left out of the commit"
(`saffron/finish.py:193-220`). With nothing else to write, the tree is
unchanged and nothing is committed (`saffron/finish.py:229-235`). So no
branch holds `SA-0447` to `SA-0450`. The driver's `record` then reads the
spec at the branch head and prints "the branch's copy is unreadable"
(`.claude/skills/run-saffron-spec-loop/driver.py:1484-1488`). The step-5
pull request writes the files by hand.

## Done looks like

The driver names a follow-up whose spec no branch holds as that, not as
unreadable. A follow-up's spec file reaches a branch the stack carries.

## Record

- 2026-11-28: filed from the spec loop's run 87.
- 2026-11-30: recurred in finish 113. It wrote `SA-0460` and `SA-0461` to `finish/113/ran/` and left both out of its commit. `driver.py record SA-0461` then called the branch's copy unreadable. Run 89's step 5 put `SA-0461` in `done/` by hand.
