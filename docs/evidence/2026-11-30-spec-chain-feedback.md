# Spec chain feedback, 2026-11-30

Run 90 drafted three specs in parallel from origin/main at `0b678053`. Each
writer had its own worktree, and the ids were set before any writer started.
The checks continue the numbering of `2026-11-18-spec-chain-feedback.md`.

## SA-0463 (b-10db37, b-69f30d, b-ce832b)

One writer, two reviews, one writer revision and a final round by hand.
The writer took 29 minutes. Round 1 found two blockers, both witness gaps.
No row had an unresolved sha beside a NULL `pushed_in_state`, so a truthy
test passed. The comment witness knew only importing modules and
`scheduler.py` functions. It also found that the docstring witness read
`__doc__`, which Python 3.13 dedents, where the gate reads raw text. Round 2
found one blocker. The notes still counted only functions in importing
modules, so `_stale_push_state` had no driver of its own. 25 wrong
versions, all run as edits and killed.

115. A witness that reads a set from the source collects it over the whole
     package, and each member gets a wrong version that names it alone.
116. A docstring witness reads `ast.get_docstring(node, clean=False)`, as
     the `prose` gate does, never `__doc__`.

## SA-0464 (b-3e49f0)

One writer, two reviews, one writer revision and a final round by hand.
The writer took 40 minutes. Round 1 found no blocker and six concerns. The
delegate changed one decision there: an unreadable base keeps the ledger's
candidates instead of refusing, since a `gh` hiccup would otherwise cost the
whole end review. A wrong version that counted any task of the batch as a
layer survived the first witness. Round 2 found one blocker. A resolver that
caches only readable answers passed every witness, and could refuse inside a
walk after the join lens ran. It also found bottom layer `P`'s diff matched
the old rule, so only a sha assertion tells them apart. 23 wrong versions,
all run as edits and killed.

117. A claim that a call happens once names the unreadable answer as a
     member, since a cache that skips failures is the likely build.
118. A diff witness checks that the old rule's diff differs on its fixture,
     or asserts the base as a sha.

## SA-0462 (b-72892c, b-bad3b0)

One writer, two reviews, one writer revision and a final round by hand.
The writer took 45 minutes. It narrowed the delegate's decision on evidence
it measured. Every stack layer above the bottom merges into a layer branch
and lands on `main` later, so a test of the base name alone would strand
them all. It checks the merge commit against the default branch instead,
with `gh` shapes measured live. Round 1 found no blocker and six concerns.
Two of five wrong versions the reviewer named survived the fakes, which then
learned to refuse what real `gh` refuses. Round 2 found no blocker and three
concerns. A call count depended on whether the default branch was cached,
and the result's base had no wrong version. 41 wrong versions, all run as
edits and killed.

119. A fake for a tool refuses what the real tool refuses, measured, so a
     wrong spelling of the call dies in the fake.
120. A call count in a claim names the one command it counts, so a cache
     elsewhere in the same fake cannot change it.

## SA-0467 (b-e556a8)

One writer, two reviews and two writer revisions. The writer took 32
minutes. It widened the operator's decision on evidence. Since `SA-0464`,
the end review refuses a layer still based on the default branch before
`publish_finish` runs, so the spec retargets in `_finish` first. Round 1
found one blocker: criterion 4 drove only a refused edit, so an edit that
exited 0 and never took reached the end review. The delegate measured
`gh pr edit`'s refusals live with no write. Round 2 found no blocker. Its
three concerns were members of step 4 that no witness drove, and a set in
`_finish` that holds the stack base's branch where the resolver's does not.
29 wrong versions, all run as edits and killed.

121. A refusal criterion drives every way the action can fail to take,
     including an exit-0 call whose effect reads back unchanged.
122. Where two modules build a set of the same name, the spec names which
     one decides, and a witness case sits where they differ.

## SA-0466 (b-acecf4)

One writer, two reviews, one writer revision and one round of hand fixes.
The writer took 36 minutes. It found that the operator's cap choice left
`SA-0462` only $1.96 for a second fix turn. So the delegate asked again, and
the operator chose a fresh cap. That moved the change into
`saffron/cell/session.py` and the task to `risk: elevated`. Round 1 found
two blockers. A note said fresh-cap second turns were refused, and a crash
with a $0.00 floor had no witness, so a truthiness test passed. Round 2
found no blocker. Its three concerns were one line the spec counted two
ways, and two Out of scope paths no witness drove. 28 wrong versions ran
and were killed. Round 2's three were written by hand and not run.

123. A writer prices the operator's decision against the case that filed
     the item, and asks again when that case would not be rescued.
124. A claim on a zero-valued numeric field drives the zero, so a
     truthiness test is a wrong version.
125. An Out of scope line saying today's path stands is a member of some
     criterion's set, or a reviewer will ask which witness drives it.
