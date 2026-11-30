---
id: SA-0456
title: "The citation check reads a `/dev/null` diff header as a missing file, so a follow-up draft citing one goes back to its writer"
type: bug
priority: 3
estimated_lines: 22
estimate_measured: true
touches:
  - saffron/spec_citations.py
  - tests/test_spec_citations.py
  - tests/test_follow_up.py
forbidden:
  - DESIGN.md
  - CONTEXT.md
  - CLAUDE.md
  - README.md
  - pyproject.toml
  - uv.lock
  - .saffron/**
  - .claude/**
  - ontology/**
  - tests/ontology/**
  - docs/**
  - harness/**
  - images/**
  - records/**
  - hooks/**
  - saffron/agents/**
  - saffron/follow_up.py
  - saffron/cli.py
  - saffron/batch.py
  - saffron/finish.py
  - saffron/spec_review.py
  - saffron/scheduler.py
  - saffron/task.py
  - saffron/cell/**
  - saffron/gates/**
  - saffron/phases/**
  - saffron/record/**
  - tests/test_cli.py
  - tests/test_batch.py
  - tests/test_spec_loop_driver.py
  - tests/test_scheduler.py
  - tests/test_queued_specs.py
budget_usd: 30
max_attempts: 3
max_turns: 120
risk: standard
acceptance:
  - claim: >-
      `citation_count_and_defects`, `citation_defects` and
      `citations_held_at` read a backticked /dev/null followed by a line
      range as no citation. The witness drives three forms of the range: a
      span, a single line and line 0. Such a token is not counted, and
      draws no defect, a shape defect included. It clears the paragraph's
      anchor, so a bare citation after it draws the no-path defect, with or
      without a real path named before it. It also clears every name its
      sentence holds before it, so the next citation there takes only the
      names written after the token, and none when none follow. A plain
      backticked /dev/null, with no range, is skipped. It leaves the names
      before it in the clause. A bare citation after it reads the last real
      path named before it, or draws the no-path defect where there is
      none. Three
      near misses keep their reading, so a citation of /dev/zero, of
      /dev/null.py or of pkg/dev/null is still refused as a missing file.
      The three functions agree on one text.
    witness: tests/test_spec_citations.py::test_a_dev_null_token_is_no_citation_and_anchors_no_bare_one
    positive_case: >-
      The same text cites a missing file under `pkg/` and the three near
      misses, and each is counted and refused as a missing file. A bare
      citation after a plain `/dev/null` that follows `pkg/other.py` is
      refused for overrunning that file. Another bare citation after a plain
      `/dev/null` is held by `citations_held_at` under the name its clause
      opens in `mod/lib.py`. A citation after a plain `/dev/null` is held
      under the name written before the token, nameless or not. Each
      citation after a ranged `/dev/null` is checked against only the names
      written after the token, and passes.
    covers:
      - set: functions that read a spec's citations
        members:
          - member: "`citation_count_and_defects`, its count and its defects"
            driven_by: tests/test_spec_citations.py::test_a_dev_null_token_is_no_citation_and_anchors_no_bare_one
          - member: "`citation_defects`, its defects"
            driven_by: tests/test_spec_citations.py::test_a_dev_null_token_is_no_citation_and_anchors_no_bare_one
          - member: "`citations_held_at`, the anchor a bare citation reads"
            driven_by: tests/test_spec_citations.py::test_a_dev_null_token_is_no_citation_and_anchors_no_bare_one
      - set: forms of a `/dev/null` token
        members:
          - member: a span of lines
            driven_by: tests/test_spec_citations.py::test_a_dev_null_token_is_no_citation_and_anchors_no_bare_one
          - member: a single line
            driven_by: tests/test_spec_citations.py::test_a_dev_null_token_is_no_citation_and_anchors_no_bare_one
          - member: line 0, which a citation's shape check refuses
            driven_by: tests/test_spec_citations.py::test_a_dev_null_token_is_no_citation_and_anchors_no_bare_one
          - member: a plain path with no range
            driven_by: tests/test_spec_citations.py::test_a_dev_null_token_is_no_citation_and_anchors_no_bare_one
      - set: what a bare citation after a `/dev/null` token reads
        members:
          - member: after a ranged token that follows a real path, the no-path defect
            driven_by: tests/test_spec_citations.py::test_a_dev_null_token_is_no_citation_and_anchors_no_bare_one
          - member: after a ranged token with no real path before it, the no-path defect
            driven_by: tests/test_spec_citations.py::test_a_dev_null_token_is_no_citation_and_anchors_no_bare_one
          - member: after a plain token that follows a real path, that path
            driven_by: tests/test_spec_citations.py::test_a_dev_null_token_is_no_citation_and_anchors_no_bare_one
          - member: after a plain token with no real path before it, the no-path defect
            driven_by: tests/test_spec_citations.py::test_a_dev_null_token_is_no_citation_and_anchors_no_bare_one
      - set: what a `/dev/null` token does to the names before it in its sentence
        members:
          - member: a ranged token, then a named citation, which takes only its own name
            driven_by: tests/test_spec_citations.py::test_a_dev_null_token_is_no_citation_and_anchors_no_bare_one
          - member: a name, a ranged token, then a nameless citation, which takes no name
            driven_by: tests/test_spec_citations.py::test_a_dev_null_token_is_no_citation_and_anchors_no_bare_one
          - member: a named citation, a ranged token, then a nameless citation, which takes no name
            driven_by: tests/test_spec_citations.py::test_a_dev_null_token_is_no_citation_and_anchors_no_bare_one
          - member: a name, a plain token, then a nameless citation, which takes that name
            driven_by: tests/test_spec_citations.py::test_a_dev_null_token_is_no_citation_and_anchors_no_bare_one
          - member: a name, a plain token, then a named citation, which takes both names
            driven_by: tests/test_spec_citations.py::test_a_dev_null_token_is_no_citation_and_anchors_no_bare_one
      - set: paths near `/dev/null` that stay citations
        members:
          - member: "`/dev/zero`, another path under `/dev/`"
            driven_by: tests/test_spec_citations.py::test_a_dev_null_token_is_no_citation_and_anchors_no_bare_one
          - member: "`/dev/null.py`, a path that starts with `/dev/null`"
            driven_by: tests/test_spec_citations.py::test_a_dev_null_token_is_no_citation_and_anchors_no_bare_one
          - member: "`pkg/dev/null`, a repo path that ends with `/dev/null`"
            driven_by: tests/test_spec_citations.py::test_a_dev_null_token_is_no_citation_and_anchors_no_bare_one
    wrong_versions:
      - A `/dev/null` token stays a citation, and only the resolve loop skips it, so it is counted and line 0 draws a shape defect.
      - A `/dev/null` token with a range keeps the paragraph's earlier anchor, so the bare citation after it reads that real path.
      - A `/dev/null` token with a range becomes the paragraph's anchor, so the bare citation after it reads as a missing file.
      - A `/dev/null` token with a range leaves its clause open, so the next citation in its sentence takes the names before it too.
      - A `/dev/null` token with a range clears only the open clause's names, so a nameless citation after it takes the previous citation's names.
      - A `/dev/null` token with a range moves the names before it to the previous clause, so a nameless citation after it takes them.
      - A plain backticked `/dev/null` clears the names before it, so a nameless citation after it takes none.
      - A plain backticked `/dev/null` ends its clause as a citation does, so a named citation after it takes only its own name.
      - A plain backticked `/dev/null` still becomes the paragraph's anchor.
      - A plain backticked `/dev/null` clears the paragraph's anchor, so a bare citation after it draws the no-path defect.
      - Only a span is read as no citation, so a single line under `/dev/null` is still refused.
      - Every path under `/dev/` is read as no citation, so `/dev/zero` passes.
      - Any path holding `/dev/null` is read as no citation, so `/dev/null.py` passes.
      - Any path ending in `/dev/null` is read as no citation, so `pkg/dev/null` passes.
      - Only `citation_defects` drops the `/dev/null` defects, so `citation_count_and_defects` still counts and refuses them.
      - The shared check is left as it stands, and `write_follow_ups` drops each cite line that names `/dev/null`.
  - claim: >-
      `write_follow_ups`, given a `cite` built on `citation_defects` at the
      stack's top head, mints a draft whose one citation is a /dev/null
      token with a line range. It mints it on that draft's first write,
      with no send-back. In the same call, a draft citing a missing file is
      still sent back once. Its resend prompt names that citation as not
      resolving, and its second draft is minted.
    witness: tests/test_follow_up.py::test_a_draft_citing_only_dev_null_is_minted_with_no_send_back
    positive_case: >-
      The same call's second group drafts a citation of a file the mirror
      lacks. Its writer is called twice, and the second prompt carries the
      line `1 citation(s) do not resolve` with that citation's own defect.
    covers:
      - set: drafts by what their one citation names
        members:
          - member: a `/dev/null` token with a line range, minted on its first write
            driven_by: tests/test_follow_up.py::test_a_draft_citing_only_dev_null_is_minted_with_no_send_back
          - member: a file the mirror lacks, sent back once and then minted
            driven_by: tests/test_follow_up.py::test_a_draft_citing_only_dev_null_is_minted_with_no_send_back
    wrong_versions:
      - "`write_follow_ups` mints a draft whatever `cite` returns, so the missing-file draft is never sent back."
---

## Context

Backlog item **b-296f38**, filed 2026-11-28 from the spec loop,
in finish 111. It cites `DESIGN.md` §5.7, and the batch's own citation
check is §4.2.1. Every line number below was read at `4eb8ddf2`.

**What the writer cited.** The end review's follow-up writer drafted a
spec on `tests/test_image.py`. Its one citation named `/dev/null` with a
range of lines 203 to 251. That is the old side of a new file's diff
header, which the writer read as a path. No batch-tree file keeps the
draft, so the sighting is the delegate's.

**How the check parses a citation.** A backtick's content is a citation
when `_CITE_CONTENT` matches it (`saffron/spec_citations.py:70`). That is a
path with no space or colon, then a colon and a range. `_paragraph_citations`
takes a path-shaped path part as a citation, and as the anchor for a later
bare one (`_paragraph_citations`, `saffron/spec_citations.py:179-183`). A
path with `/` in it is path-shaped (`_is_path_shaped`,
`saffron/spec_citations.py:81-91`), so `/dev/null` is one. A plain
path-shaped token with no range becomes the anchor too
(`_paragraph_citations`, `saffron/spec_citations.py:187-188`). A citation
ends its clause, so the next citation in its sentence starts with no names
(`_paragraph_citations`, `saffron/spec_citations.py:201-202`).

**How it is then refused.** `citation_count_and_defects` refuses a path
the commit's tree lacks with `no such file at <commit>`
(`citation_count_and_defects`, `saffron/spec_citations.py:448-458`).
`citation_defects` returns that defects half
(`citation_defects`, `saffron/spec_citations.py:480-483`).
`citations_held_at` reads the same parse and holds no citation whose path
does not resolve (`citations_held_at`, `saffron/spec_citations.py:529-533`).

**Who reads the parse.** The finish's `cite` adapter calls
`citation_defects` on each follow-up draft at the stack top's branch head
(`saffron/cli.py:1971-1977`). The stack batch's `_stack_cite` calls
`citations_held_at` and then `citation_defects` on a queued spec
(`_stack_cite`, `saffron/cli.py:1484-1521`). The loop driver's
`_cite_defects` calls `citation_count_and_defects`
(`_cite_defects`, `.claude/skills/run-saffron-spec-loop/driver.py:3021-3032`).

**What a refusal costs a follow-up.** `write_follow_ups` calls `cite` on
each draft that parses and validates
(`write_follow_ups`, `saffron/follow_up.py:558-565`). Any line it returns
sends the draft back to the writer with `<n> citation(s) do not resolve`
(`write_follow_ups`, `saffron/follow_up.py:575-588`). A second refusal
pools the group, as its docstring says
(`write_follow_ups`, `saffron/follow_up.py:333-338`).

## Problem

The check reads `/dev/null` as a file the commit lacks. It is a diff
header's name for no file at all. So a draft citing it is sent back for a
defect that no edit of its own path can fix. The writer pays a
second spec writer session, and a second such citation pools the group.

The item offers two arms. The operator chose the second: the check reads
`/dev/null` as no file, where citations are parsed, so every caller above
gets it at once. The writer's prompt is not changed.

## Out of scope

- **The follow-up writer's prompt.** It still does not tell the writer
  that `/dev/null` names no file. `saffron/agents/**` is forbidden.
- **Other diff-header spellings.** A path carrying git's `a/` or `b/`
  prefix is still read as that path. Where the tree lacks it, the check
  still refuses it.
- **Every other path.** The witness drives three near misses,
  `/dev/zero`, `/dev/null.py` and `pkg/dev/null`. No other path's reading
  is driven. The change
  leaves every other path as it reads now.
- **The driver's `_moved_citations`.** It reads `_extract_citations` too
  (`_moved_citations`, `.claude/skills/run-saffron-spec-loop/driver.py:3044-3056`).
  It skips a path the tree lacks already, so only its bare-citation
  anchor changes. No witness drives it, and `.claude/**` is forbidden.
- **A queued spec.** A queued spec citing `/dev/null` with a range now
  passes `_stack_cite` instead of being refused. This narrows a refusal,
  so `retired_first` stays empty. A bare citation after such a token now
  has no path, so `citations_held_at` holds no name for it. The batch's
  `rewrite_moved_citations` call then moves nothing for it, and the batch
  refuses it as before (`run_stack_batch`, `saffron/batch.py:742-744`).

## Notes for the agent

1. **`saffron/spec_citations.py`.** In `_paragraph_citations`, a path part
   that is exactly `/dev/null` makes no citation. It clears the anchor. It
   also empties both the open clause's names and the previous clause's
   names, so a nameless citation after it takes no names. A plain
   backticked `/dev/null` leaves the anchor and both name lists as they
   were. Match the whole path, never a
   prefix or a suffix. Every function that calls `_extract_citations` then
   reads it the same way. A one-line comment naming the diff header is
   enough. The function's docstring says a plain backticked path anchors a
   bare citation, so add what each `/dev/null` form does. Change no defect
   line's words.
2. **`tests/test_spec_citations.py`.** The first witness uses `cite_repo`
   and one text of twelve paragraphs, one sentence or two each.
   - The first holds the three range forms of `/dev/null`.
   - The second holds a missing file under `pkg/` and the three near
     misses.
   - The third names `pkg/other.py`, then a ranged `/dev/null`, then a
     bare line 4.
   - The fourth holds a plain `/dev/null` and then a bare line 3.
   - The fifth holds a ranged `/dev/null` and then a bare line 6.
   - The sixth names `pkg/other.py`, then a plain `/dev/null`, then a bare
     line 5, which overruns that three-line file.
   - The seventh names `mod/lib.py`, then a plain `/dev/null`, then
     `_diff` with a bare range of its lines 4 to 6.
   - The eighth is one sentence. `_diff` comes first, then a `/dev/null` at
     line 0, then `bar` and a citation of line 21 of `mod/lib.py`. The
     ranged token clears `_diff` from the clause before it, so that
     citation's own name is `bar` alone. `bar` opens no construct in
     `mod/lib.py`, so the citation draws no defect, and discards `_diff`'s
     lines 4 to 6.
   - The ninth names `_diff`, then a ranged `/dev/null`, then a nameless
     citation of line 21 of `mod/lib.py`. It expects no defect, and holds
     nothing.
   - The tenth names `_diff` with a citation of its lines 4 to 6, then a
     ranged `/dev/null`, then a nameless citation of line 21. Only the
     first citation is held, and nothing is refused.
   - The eleventh names `_diff`, then a plain `/dev/null`, then a nameless
     citation of lines 4 to 6 of `mod/lib.py`, held under `_diff`.
   - The twelfth is the eleventh with `bar` named before the citation. It
     is still held under `_diff`.

   Compare the count and the whole defect list by ==, and
   `citations_held_at`'s whole mapping by ==. The prototype's count was 15,
   a count of citations, not of defects. Its defect list held 8, the
   second paragraph's four plus one no-path or overrun defect each from
   the third, fourth, fifth and sixth. No other paragraph draws a defect.
3. **`tests/test_follow_up.py`.** The second witness reuses `_build`,
   `_stack`, `_concern_group`, `_candidate` and `_mint_stub`. Give it two
   groups on `src/b.py` and swap each draft's body for its citation
   sentence. Its `cite` adapter calls `citation_defects` on `built.mirror`
   at `built.shas["H2"]`, as the finish's adapter does at its head. Assert
   the writer's whole call order by ==, then that nothing is pooled and
   two candidates are minted. Give each group a second body, so the
   unfixed check fails the order assertion rather than raising inside the
   writer.

**Edit or new.** Both criteria test new behaviour of an existing
function. No mutant is declared, since the fix's spelling is new text, so
`witness` reports `skip` for each. The wrong versions name what each
witness must still kill. A prototype ran fifteen of criterion 1's sixteen
as edits, and its witness failed each. The last leaves the check as it
stands, where that witness fails too. Criterion 2's one wrong version failed its
own witness.

**Each absence has its positive case.** The first witness reads one text
through all three functions. Its refused and held citations sit beside
the `/dev/null` tokens. The second witness's missing-file group
goes through the same `cite` adapter and is sent back.

**At base both witnesses fail in their bodies.** Import nothing the change
adds at module scope. The prototype's first witness counted 23 at base,
and its second saw the `/dev/null` group written twice.

**What stays green.** Every other test in `tests/test_spec_citations.py`,
`tests/test_follow_up.py`, `tests/test_spec_loop_driver.py` and
`tests/test_batch.py` passed on the prototype, as did the citation tests
of `tests/test_cli.py`.

**The `prose` gate** counts each new comment and docstring. Write none
with an em dash, a semicolon, a contraction, the perfect tense or a
sentence over 25 words.

**No `depends_on`.** No queued spec touches these three files. `SA-0445`
and `SA-0446` list `saffron/follow_up.py` and `tests/test_follow_up.py`
under `forbidden`, not `touches`.

**Size.** A prototype measured 85 counted tokens in
`saffron/spec_citations.py` with `size_gate`, against the `bug` ceiling of
1300. It measured 473 more under the test paths.
