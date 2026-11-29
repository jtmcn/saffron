---
id: b-7f6ce2
title: A blocker REBUT withdraws once the witness kills its one probe, so the probe's siblings still pass
status: open
tier: 3
filed: 2026-11-13
closed:
specs: []
prs: []
commits: []
cites: [§5.6]
related: [b-92c92a, b-9ed36d]
---

## Problem

Found reviewing #1183 (`SA-0381`) in the spec loop's run 67.

The host filed a criterion probe as a blocker. It skipped the cut for any
draft holding `&`, and the witness stayed green. The implementer added an
unused `&flow_deps` anchor to one test draft. The probe then failed, and
the adequacy lens withdrew its blocker
(`~/.saffron/batches/v0/SA-0381/rebuttal.json`).

The same probe with `#` or `*` in place of `&` still passed. Both review
seats found it, and a review commit added a comment and a glob to one draft.
The verdict session saw one probe killed and judged the class closed.

## Done looks like

A probe REBUT reruns to withdraw a blocker is joined by its siblings: the
same edit with each other character class the claim names. The blocker
stays unless every sibling also fails the witness.

## Record

- 2026-11-13: filed from the spec loop's run 67.
- 2026-11-17: backtested in the spec loop's run 77 on `SA-0381`. The
  withdrawn probe was the criterion's own edit for `&`. Neither `#` nor `*`
  is a declared wrong version. They appear only in the claim's prose. So the
  host cannot name the siblings, and a model must. That is the shape of
  b-f06097. The item's "every sibling also fails the witness" also waits on
  the operator's witness-rule question from run 76.
- 2026-11-28: recurred twice in the spec loop's run 87, on `SA-0449`
  (#1351) and `SA-0450` (#1352). REBUT reran each host-filed blocker's one
  edit, the tuned witness failed it, and the adequacy lens withdrew it
  (`~/.saffron/batches/v0/SA-0449/rebuttal.json`, and `SA-0450`'s). The
  pull request seats then found another build of a declared wrong version
  that passed the witness. The seats name `SA-0449`'s wrong version 4 and
  `SA-0450`'s wrong version 3. Each fix is a `review(...)` commit on its
  pull request. Here the siblings are declared wrong versions, not claim
  prose, so the host holds their text. At REVIEW the host expressed
  `SA-0450`'s version 3 once and the witness killed that one edit
  (`wrong-versions.json`).
