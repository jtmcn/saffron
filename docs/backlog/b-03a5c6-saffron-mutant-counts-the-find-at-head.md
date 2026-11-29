---
id: b-03a5c6
title: "`saffron mutant` counts each find at HEAD, so a mutant of the fixed text cannot be pushed before its cell lands"
status: open
tier: 3
filed: 2026-11-28
specs: []
prs: []
commits: []
cites: [§5.4.1]
related: [80, b-216235]
---

## Problem

Found in the spec loop's run 87, writing `SA-0445`.

`write_mutants` refuses a mutant unless its find occurs exactly once in
its file at `HEAD` (`saffron/mutants.py:349-353`). `_occurrences_at_head`
reads the file with `git show HEAD:<path>` (`saffron/mutants.py:228-238`).
A mutant of an edit names the fixed text, which `main` does not hold until
the cell lands. So `saffron mutant SA-NNNN --from <yaml>` from `main`
refuses it. The delegate pushed `SA-0445`'s mutants from a throwaway
worktree with the prototype applied.

## Done looks like

_Not stated in the original item._

## Record

- 2026-11-28: filed from the spec loop's run 87.
