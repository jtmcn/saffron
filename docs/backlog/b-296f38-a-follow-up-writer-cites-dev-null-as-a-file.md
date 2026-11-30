---
id: b-296f38
title: "The follow-up writer cites `/dev/null:203-251`, a new file's diff header, so its draft goes back for an unresolved citation"
status: done
tier: 3
filed: 2026-11-28
closed: 2026-11-30
specs: [SA-0456]
prs: [1369]
commits: []
cites: [§5.7]
related: [b-4a9207]
---

## Problem

Found in the spec loop's run 87, in finish 111. The sighting is the
delegate's, and no batch-tree file keeps the draft.

The end review's follow-up writer drafted a spec on `tests/test_image.py`.
It cited `/dev/null:203-251`, the old side of a new file's diff header.
`write_follow_ups` sends a draft with an unresolved citation back to the
writer once (`saffron/follow_up.py:336-338`). `_CITE_CONTENT` takes any
path with no space or colon, `/dev/null` included
(`saffron/spec_citations.py:70`). So the check reads it as a missing file.

## Done looks like

The writer never cites `/dev/null`, or the citation check names it as a
diff header rather than a missing file.

## Record

- 2026-11-28: filed from the spec loop's run 87.
- 2026-11-30: done by `SA-0456` in the spec loop's run 89, PR #1369.
