---
id: b-b6f5ad
title: "No witness drives a follow-up group after an all-owned group, so a `break` in place of `continue` passes"
status: done
closed: 2026-11-28
tier: 3
filed: 2026-11-28
specs: []
prs: [1355]
commits: []
cites: [§4.2.1]
related: [b-cc87b1]
---

## Problem

Found by the Spec seat on #1341 (`SA-0440`), in the spec loop's run 87.

`write_follow_ups` pools each owned finding, then skips a group with none
left (`saffron/follow_up.py:410-422`). Both of `SA-0440`'s witnesses end on
the group they test. One puts its all-owned group last
(`tests/test_follow_up.py:3056-3068`). The other drives a mixed group after
a filler (`tests/test_follow_up.py:3191-3203`). So `break` in place of
`continue` drops every later group, and no test fails.

## Done looks like

A test puts an unowned group after an all-owned one and asserts it reaches
the writer.

## Record

- 2026-11-28: filed from the spec loop's run 87.
- 2026-11-28: done in #1355, by hand. A test drives an unowned group after an
  all-owned one, and a `break` mutant fails it.
