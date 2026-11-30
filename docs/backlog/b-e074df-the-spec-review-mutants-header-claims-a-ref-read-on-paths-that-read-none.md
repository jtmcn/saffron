---
id: b-e074df
title: The spec review's mutants lines open with a header that claims a read of the ref, on paths that read neither the ref nor the mirror
status: open
tier: 3
filed: 2026-11-30
specs: []
prs: [1368]
commits: []
cites: [§5.4.1]
related: [b-216235]
---

## Problem

Found in the spec loop's run 89.

`mutants.review_lines` always starts with the `header` line from
`saffron/agents/prompts/turns/spec-review-mutants.md`. It says "The host read
this spec's mutants on refs/saffron/mutants, a ref this cell never holds."
Two paths return before any read. A spec that will not parse ends in
`spec-unparsed`. A spec that declares a mutant inline ends in `mismatch`,
since `SA-0457` (#1368). Neither reads the ref or the mirror.

The Standards seat on #1368 found it. The prompt file was forbidden to
`SA-0457`, so the fix was out of its scope.

## Done looks like

A path that reads nothing opens with a line that says so, or carries no
`header` line. A test drives both early returns and reads the first line.

## Record

- 2026-11-30: filed from the spec loop's run 89.
