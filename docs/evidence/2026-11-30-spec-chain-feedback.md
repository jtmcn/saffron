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
