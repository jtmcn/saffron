---
id: b-055fa3
title: A fixture witness needs heads that only local branches carry, so pruning one fails it at base and head
status: done
tier: 2
filed: 2026-09-22
closed: 2026-11-29
specs: [SA-0121, SA-0444]
prs: [435, 1361]
commits: []
cites: []
related: [89]
---

## Problem

Found in the spec loop's run 13, 2026-09-22.

`SA-0121`'s witness,
`tests/test_corpus.py::test_every_shipped_fixture_reproduces_its_own_declared_range`,
needs each fixture's head commit. Three of those heads sit only on local
branches: `joel/batch-documents`, `joel/sa-0054-review-fixes` and
`backup/spec-review-pre-delta`. None is on GitHub.

The mirror copies every local ref with `fetch --prune origin +refs/*:refs/*`
(`saffron/repos/mirror.py:63`). So the cell sees them today. Deleting any of the
three branches fails the witness at base and at head.

## Done looks like

Each fixture's head is reachable from a ref the repo keeps on purpose, and a
test names the ref each fixture needs.

## Record

- 2026-09-22: filed from the spec loop's run 13.
- 2026-10-17: the three local branches were deleted, and `SA-0294`'s cell baseline failed 4 `tests/test_corpus.py` witnesses. GitHub holds all 26 `refs/fixtures/*`, but the checkout held 10. The mirror copies refs from the checkout, so the cell lacked five fixture heads. `git fetch origin '+refs/fixtures/*:refs/fixtures/*'` restored them. A fresh clone fetches none of them.
- 2026-10-19: the 2026-10-17 entry names the wrong hop. `ensure_mirror` fetches `+refs/*`, so the mirror holds every fixture object. The cell's seed fetches only `+refs/heads/*` (`saffron/cell/worktree.py:74-75`). So a fixture head that no branch reaches never reaches `/work`. In the spec loop's run 44, `SA-0276`'s baseline failed the same 4 witnesses. Four local `fixtures/SA-00NN` branches worked around it, as in run 42. A repo-side merge of the fixture heads, or a seed refspec in `policy.yaml`, would fix it.
- 2026-11-29: done by `SA-0444` in the spec loop's run 88, PR #1361. The witnesses now read each fixture head from a bundle, so a repo without the local branches passes them.
