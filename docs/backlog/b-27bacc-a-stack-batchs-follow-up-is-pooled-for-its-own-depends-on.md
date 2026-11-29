---
id: b-27bacc
title: "A stack batch's follow-up is pooled for declaring a `depends_on`, so the writer's spend buys no spec"
status: done
closed: 2026-11-27
tier: 2
filed: 2026-10-10
specs: [SA-0381]
prs: [1183]
commits: []
cites: []
related: [b-8a0c9a, b-25f2b2]
---

## Problem

Found in the spec loop's run 33, reading the end review of batch 21
(`~/.saffron/batches/v0/finish/21/findings.json`).

The writer drafted follow-ups for the end review's findings, and none
became a spec. `follow_up._validate` refuses a candidate that declares a
`depends_on` entry (`saffron/follow_up.py:185`). In a stack every layer
sits on another, so the writer named one each time. Three groups were
pooled for that reason. Two more were pooled because the writer's text had
no YAML frontmatter. One was pooled because the writer declared type `test`.
The batch's `follow_ups` list came back empty.

## Done looks like

- The writer is told the shape `_validate` accepts, or `_validate` admits a
  stack follow-up that names the layer it fixes as its parent.
- A pooled draft says which rule refused it in the batch log, and the
  writer is not paid again for that rule.
- A test drafts a follow-up in a stack and admits it.

## Record

- 2026-10-10: filed from the spec loop's run 33.
- 2026-10-11: recurred in the spec loop's run 34, batch 22. The writer
  drafted for four groups, and none became a spec. One draft's
  frontmatter was not valid YAML, from an unquoted list item holding
  quotes. One writer session ended `api_error` with no output. Two failed
  preflight on a proxy 503 tunnelling to `api.anthropic.com`.
- 2026-10-12: recurred in the spec loop's run 35, batch 24. Fifteen
  findings gave no follow-up. Seven were pooled for a `depends_on` entry.
  Six were pooled because the text did not parse. One draft had a backtick
  opening a YAML list item. One mutant named text the spec body also held.
- 2026-10-19: recurred in the spec loop's run 44, batch 38. The writer drafted thirteen follow-ups, and twelve were pooled. Eight declared a `depends_on` entry. Three named a mutant whose text the spec body also held. One declared type `test`. The one admitted became `SA-0296` (#915).
- 2026-10-30: recurred in the spec loop's run 50, finish 61. The writer drafted one follow-up, for the end review's one concern. It declared a `depends_on` entry and was pooled.
- 2026-11-09: recurred in the spec loop's run 56, finish 73. Of seventeen findings, eleven were pooled for a `depends_on` entry and one for a red suite. Two were unverified because their cited line moved, and three became follow-ups.
- 2026-11-27: closed as done by `SA-0381` (#1183), checked at `0fe0d509` in the
  spec loop's run 86. `write_follow_ups` cuts a draft's `depends_on` lines, and
  `_pool` names each pooled draft's rule in the log (`saffron/follow_up.py:321-322`).
  `tests/test_follow_up.py:2560` mints a draft that declared one.
