---
id: b-ee82a6
title: "The multi-parent refusal says an adopted parent pushed nothing"
status: open
tier: 2
filed: 2026-12-01
specs: []
prs: [1383]
commits: []
cites: [§4.2]
related: [b-10db37]
---

## Problem

Found in the spec loop's run 90.

`SA-0463` (#1383) taught the two one-parent refusals to name a kept
adopt's untrusted push. `_resolve_multi_parent` (`saffron/task.py:445-451`)
still raises "its latest run pushed nothing" for such a parent. The spec
left it out of scope. About ten asserts in `tests/test_cli.py` pin that
text for the multi-parent path, for example near `:1945`.

## Done looks like

The multi-parent refusal reads `scheduler._adopted_untrusted_push` and names
the adopted push and the adopt remedy, as the one-parent refusals do.

## Record

- 2026-12-01: filed from the spec loop's run 90.
