"""The queue scan — which specs on disk are worth running tonight, and in
what order (DESIGN.md §4.2.1).

This is the second and third of `SA-0009`'s split. `SA-0015` built the
`spec_sha`-keyed done/re-queue filter and the ordering, refusing only a spec
`discover_specs` could not parse. `SA-0016` (here) adds four more: an open
pull request from another task already targeting this spec, a `touches`
overlap with an open pull request's changed files, an acceptance criterion
naming a path no `touches` pattern matches, and a `depends_on` that no
`MERGED` task or landed push satisfies. A repo that failed preflight is
refused by the batch, outside `build_queue`. `RefusalKind` names every
refusal §4.2.1 counts. A landed push counts only when the caller
passes `pushed_landed` (`SA-0131`).

`SA-0023` adds the seventh §4.2.1 now counts: `protected_touch_refusal`
refuses a spec whose declared `touches` collides with a literal entry in the
repo's `policy.yaml` `protected` list. Measured on `SA-0021` (task 18):
run as a cell, that collision was discovered by `validate_plan` after a
mirror fetch, an image build and one model turn — $0.82 to learn what both
declarations already said before any of that started. It is the cheapest
refusal here, needing no ledger and no `gh`, so `_refuse` checks it first.
`build_queue` never reads `policy.yaml` itself — the caller already holds the
export its specs come from, and hands the `protected` list in.
`SA-0279` widens the seventh refusal. It also refuses any `touches` entry
holding `.claude` as a path component, whatever `protected` and `forbidden`
declare. The cell agent's file tools refuse to write there. So the
`protected_touch` kind now also covers a path no `policy.yaml` declares.
Backlog item b-e471bd names it, and the work lands by hand.

`SA-0027` adds the eighth §4.2.1 now counts, and it belongs beside the fifth
(`_unmatched_criterion_path`): both are the same defect — a path an
acceptance criterion or a `saffron:retired-by` marker names that no
`touches` pattern reaches — read from two different sources. A guard
asserting "`SA-0026` will retire this" in a file `SA-0026`'s `touches` did
not cover was measured twice in one run (backlog item 35) and fixed
by hand both times; `retirement_refusal` reads that fact from the repository
rather than the spec's own prose, from `mirror.retirement_markers` handed in
by the caller, the same shape `protected` already takes.

Backlog item b-e773d9 adds a third site to the sixth refusal, under the
`depends_on` kind. Two live specs that share no path can still collide when
one declares `removes` and the other still reads the removed name.
`_removed_name_refusals` computes every clash once, over every partner,
before `build_queue` runs `_refuse` on each candidate. A partner is a candidate, or a live spec whose task still
sits in `DEPENDENCY_WAITING_STATES` at its current spec_sha. A clash refuses
only the later of two candidates, compared as strings, or the one candidate
beside a partner that is already waiting. The reason names a parent and
never the field, so the spec loop's own deferral on that text does not
swallow it.

Backlog item b-e7898b adds `retired_first`, a list of spec ids this spec
declares must already sit in `done/` at its own base. `retired_first_refusal`
credits only that: not a `MERGED` task, not a waiting task, not a place in a
stack order, not the stack base. `SA-0279` named its own three parents this
way in prose, and nothing read it. This check turns that sentence into a
fact the scan and `saffron cell` can both refuse on before any cell starts.

`SA-0430` narrows the first refusal's own same-spec exemption for one
re-queue state. `open_pr_refusal` exempts any resume from the pull request
on its own branch. "Is a resume" stood in for "owns that PR", and
recovering the real owner needs the ledger. `_orphaned_pr_refusal` is that
recovery. An `ORPHANED` resume is refused beside a `pr_url` any `ORPHANED`
row at its `spec_sha` carries. It is also refused beside an open pull
request on its branch that no *non*-`ORPHANED` row there owns, by its
`pushed_sha` or its own `pr_url`. An `ORPHANED` row's own push or url owns
nothing. Every other re-queue state keeps the wide exemption.

Backlog item b-910cef widens the second refusal's own exempt set.
`_ancestor_branches` only ever walked `depends_on`. A stack batch's own
layers declare none between themselves (ADR 7). So a candidate naming a
stack order's top layer still collided with the open pull requests of
every layer underneath it.

`_stacked_ancestor_branches` widens it. For every id the `depends_on`
walk reaches, its own newest waiting task can itself be a recorded
layer. When it is, every task recorded below it on that layer's own
`predecessor_key` chain is exempt too. The walk crosses from a batch's
first layer into the batch its own stack base belongs to, when that base
is a layer there.

A task that is no layer at all contributes nothing. Missed, or never run
under a stack batch's own review, it still refuses beside every layer
around it. Nothing walks past it in either direction.
"""

from __future__ import annotations

import json
import re
import sqlite3
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from saffron.cell.session import _SHA as _RESOLVED_SHA
from saffron.gates.core.scope import matches
from saffron.intake import (
    RETIRED_DIRNAME,
    DiscoveredSpec,
    DiscoveryFailure,
    Spec,
    discover_specs,
)
from saffron.ledger import Ledger
from saffron.repos.mirror import _word_pattern

# Same shape `saffron/phases/package.py` already uses for the same reason —
# a `gh` call the host makes, injectable so a test never reaches the network
# or whoever `gh` happens to be logged in as. Not imported from there: that
# module is forbidden to this spec, so the shape is copied, not shared.
GhRunner = Callable[[list[str]], subprocess.CompletedProcess[str]]

# Whether one recorded `pushed_sha` reached the default branch (`SA-0131`).
# `cli._pushed_landed` is the real implementation, bound to a mirror.
PushedLanded = Callable[[str], bool]


def run_gh(argv: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, capture_output=True, text=True, check=False)


# A spec is queued unless a task at *this* spec_sha is in one of these states
# — done with it, in the sense that running it again learns nothing new
# (§4.2.1). Keyed on spec_sha, not spec_id: an edited spec (a new spec_sha)
# is unaffected by a stale task's disposition.
DONE_STATES = frozenset(
    {
        "READY_FOR_REVIEW",
        "APPROVED",
        "MERGE_TRAIN",
        "MERGED",
        "MERGE_FAILED",
        "REJECTED",
        "EXHAUSTED",
        "NOT_IMPLEMENTED",
        "PLAN_REJECTED",
        "SCOPE_REVIEW",
        "SPEC_WITHHELD",
        "SPEC_DRAFTED",
        "REBUTTAL_UNJUDGED",
        "REVIEW_INCOMPLETE",
    }
)

# What always satisfies a dependency, independent of stacking: merging is
# permanent, so this is read across every `spec_sha` — a parent's spec text
# moving afterwards does not un-merge its code. §4.2's other admission,
# `DEPENDENCY_WAITING_STATES` below, used to be narrower than §4.2's own rule
# until a dependent had something to stack on; `SA-0026` resolves it, so both
# admissions are live now.
DEPENDENCY_MERGED = "MERGED"

# Not landed, and §4.2 admits each. A dependent stacks on the parent's pushed branch rather than `base_sha` (`task._resolve_stacked_on`, `SA-0026`).
# A `STALE_PUSH_STATES` member instead refuses the dependent when its latest run pushed nothing, unless it already landed (`SA-0330`, `b-e9dd4c`).
DEPENDENCY_WAITING_STATES = frozenset(
    {
        "READY_FOR_REVIEW",
        "APPROVED",
        "MERGE_TRAIN",
        "REBUTTAL_UNJUDGED",
        "REVIEW_INCOMPLETE",
    }
)

# Will not merge as it stands. Read only at the parent's *current* `spec_sha`:
# a dead row under a superseded sha is a fact about text that has since been
# edited, and says nothing about the spec on disk (measured, SA-0020's first
# attempt, 2026-08-30).
DEPENDENCY_DEAD_STATES = frozenset({"REJECTED", "EXHAUSTED"})

# A row in either state needs a push recorded in that same state to be trusted (`SA-0330`, `b-e9dd4c`).
STALE_PUSH_STATES = frozenset({"REBUTTAL_UNJUDGED", "REVIEW_INCOMPLETE"})


def _stale_push_state(row: sqlite3.Row) -> bool:
    """Whether `row`'s state is one `STALE_PUSH_STATES` names, with no push
    recorded in that same state: `pushed_in_state` is anything else, `None`
    included (`SA-0330`, `b-e9dd4c`). Neither state is ever re-entered
    (`SA-0331`, `SA-0408`), so nothing later ever makes such a push current again. The
    one rule `task.py`'s one-parent and multi-parent resolvers and
    `_stack_base_candidate` all read, rather than three copies of it."""
    return row["state"] in STALE_PUSH_STATES and row["pushed_in_state"] != row["state"]


def _adopted_untrusted_push(row: sqlite3.Row) -> bool:
    """Whether a `_stale_push_state` row's own push was a kept `saffron
    adopt`'s, recorded untrusted (b-10db37). True only when
    `pushed_in_state` is `None` and `pushed_sha` is a resolved sha. A
    row from before that column, or a migrated one, also carries `None`.
    An untrusted push whose sha does not resolve never reads as adopted.
    A push recorded in an earlier state leaves `pushed_in_state` set to
    that state, so it never reads as adopted here."""
    return row["pushed_in_state"] is None and bool(
        _RESOLVED_SHA.fullmatch(row["pushed_sha"] or "")
    )


# The other side of the same rule: re-queue when nothing was learned about
# the spec. A spec whose task is in one of these states is queued again,
# resuming that same task_id rather than minting a new one.
REQUEUE_STATES = frozenset(
    {
        "CHANGES_REQUESTED",
        "RATE_LIMITED",
        "PROVIDER_UNREACHABLE",
        "GATE_ERROR",
        "PREFLIGHT_FAILED",
        "ORPHANED",
    }
)

# Done, and not waiting on the operator (§6): `DONE_STATES` minus the
# five dependent-stacking states, minus `SCOPE_REVIEW`, which still waits.
SETTLED_STATES = (DONE_STATES - DEPENDENCY_WAITING_STATES) - {
    "SCOPE_REVIEW",
    "SPEC_DRAFTED",
}


@dataclass(frozen=True)
class StackBase:
    """A stack order's parent outside it: an earlier batch's or cell's own
    open pull request (ADR 7, `DESIGN.md` §4.2.1, backlog item b-e0e1cf).

    `task_id` is that pull request's own task, read for its branch and
    its pushed head. `_resolve_stack_base` chooses the deepest qualifying
    parent (`SA-0267`, b-1572e7). `chain_branches` is `_branch` of every
    other external parent its own chain reaches. It is defaulted, so a
    caller naming only the first three fields still builds an equal one.
    """

    spec_id: str
    task_id: int
    branch: str
    chain_branches: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Candidate:
    """One spec worth running tonight.

    `task_id` is `None` when there is no existing task to resume — either
    none was ever created at this `spec_sha`, or every one that exists is in
    an in-flight state. `SA-0019` ended the deferral this sentence used to
    record: `reconcile` stamps `ORPHANED`, but only when a caller asserts
    §4.2.1's batch-scan premise, and neither `queue` nor `reconcile` is a batch
    scan — so a corpse still reaches this function unstamped. It is set only
    when a task at this `spec_sha` is in a `REQUEUE_STATES` state, so the resumed
    work reattaches to the row it was sent back to fix rather than a fresh
    one gate 0 (`SA-0016`) would refuse on its own PR.
    """

    path: Path
    spec: Spec
    spec_sha: str
    task_id: int | None
    # Set by `build_queue` on every taken spec once one of them names the
    # order's one `StackBase` (`_resolve_stack_base`, `SA-0267`).
    stack_base: StackBase | None = None


# `preflight` has no site here: a repo that failed preflight is refused by the batch.
RefusalKind = Literal[
    "open_pr_on_spec",
    "open_pr_overlap",
    "malformed_spec",
    "preflight",
    "unmatched_criterion_path",
    "depends_on",
    "protected_touch",
    "retirement_marker",
]


@dataclass(frozen=True)
class Refusal:
    """One path refused before any cell starts, for the §4.2.1 refusal `kind` names.

    A parse failure also reaches here from `specs/done/`, where the path is
    not a candidate at all: that file is refused *credit* rather than refused
    a cell. It is still a refusal row, because the alternative is a dependent
    refused for a parent whose spec is sitting right where the operator put
    it, with nothing anywhere saying why."""

    path: Path
    reason: str
    kind: RefusalKind


# A task's branch is always this, keyed on the spec rather than the task
# (`cli.py`'s `_run_cell`) — which is exactly why refusal has to be keyed on
# `task_id` instead: a re-queued task's own still-open PR must not refuse it.
def _branch(spec_id: str) -> str:
    return f"saffron/{spec_id}"


def _reachable(spec_id: str, edges: Mapping[str, Sequence[str]]) -> frozenset[str]:
    """Every spec id a `depends_on` walk reaches from `spec_id`, through
    every entry and every link (backlog item 59, widened past K=1 for
    b-1572e7). `edges` maps a spec id to its whole `depends_on` list,
    built only from specs this scan found.

    The walk stops at a spec `edges` does not know about. That covers a
    retired parent and a dangling `depends_on` alike, so it ends rather
    than raising on a missing key. `visited` guards the cycle nothing
    validates against at parse time.
    """
    reached: set[str] = set()
    visited = {spec_id}
    stack = list(edges.get(spec_id, ()))
    while stack:
        current = stack.pop()
        if current in visited:
            continue
        visited.add(current)
        reached.add(current)
        stack.extend(edges.get(current, ()))
    return frozenset(reached)


def _ancestor_branches(
    spec_id: str, edges: Mapping[str, Sequence[str]]
) -> frozenset[str]:
    """Every branch a candidate's stack is cut from: `_reachable`'s ids,
    each turned into its branch.

    A stacked child is cut from its parent's branch head. A linear
    stack's every ancestor's changes are already in the child's own tree
    by construction. There is nothing to conflict with, at any depth or
    any entry.
    """
    return frozenset(_branch(dep) for dep in _reachable(spec_id, edges))


def _layer_row(layers: Sequence[sqlite3.Row], task_id: int) -> sqlite3.Row | None:
    """The row in one batch's own `ledger.stack_layers` whose own
    `task_id` is `task_id`. `None` when that task is no layer of this
    batch: missed, or never run under it at all."""
    return next((row for row in layers if int(row["task_id"]) == task_id), None)


def _stack_layer_chain_branches(
    ledger: Ledger,
    task_id: int,
    task_id_by_record_key: Mapping[str, int],
    spec_id_by_task: Mapping[int, str],
) -> frozenset[str]:
    """Every branch recorded below `task_id`'s own layer, in its own order
    and in the batch that order was cut from (b-910cef). `task_id`'s own
    branch is not included.

    Contributes nothing once `task_id` is no recorded layer: no batch, or
    no row there at all (missed). A missed task's own dependents stay
    refused around it (b-0bd8c9).

    Crosses a batch boundary by the predecessor's record key, as the
    same-batch step does, so a later push to it loses nothing."""
    branches: set[str] = set()
    current = task_id
    visited: set[int] = set()
    while current not in visited:
        visited.add(current)
        batch_id = ledger.stack_batch_of(current)
        if batch_id is None:
            break
        layers = ledger.stack_layers(batch_id)
        row = _layer_row(layers, current)
        if row is None:
            break
        predecessor_key = row["predecessor_key"]
        if predecessor_key is None:
            break
        same_batch = next((r for r in layers if r["task_key"] == predecessor_key), None)
        if same_batch is not None:
            branches.add(_branch(same_batch["spec_id"]))
            current = int(same_batch["task_id"])
            continue
        next_task_id = task_id_by_record_key.get(predecessor_key)
        if next_task_id is None:
            break
        spec_id = spec_id_by_task.get(next_task_id)
        if spec_id is not None:
            branches.add(_branch(spec_id))
        current = next_task_id
    return frozenset(branches)


def _stacked_ancestor_branches(
    spec_id: str,
    edges: Mapping[str, Sequence[str]],
    ledger: Ledger,
    repo_id: int | None,
    task_id_by_record_key: Mapping[str, int],
    spec_id_by_task: Mapping[int, str],
    chain_cache: dict[str, frozenset[str]],
) -> frozenset[str]:
    """`_ancestor_branches`, widened by the recorded stack-layer
    predecessors below each reachable ancestor's own newest waiting task
    (backlog item b-910cef). `chain_cache` is built once per `build_queue`
    call, keyed on spec id. Each id's own chain is read once per scan,
    never once per candidate.

    `repo_id is None` widens nothing: a repo with no ledger row has no
    `stack_layers` row to walk either.
    """
    branches = set(_ancestor_branches(spec_id, edges))
    if repo_id is None:
        return frozenset(branches)
    for dep in _reachable(spec_id, edges):
        if dep not in chain_cache:
            waiting = [
                row
                for row in ledger.tasks_by_spec_id(repo_id, dep)
                if row["state"] in DEPENDENCY_WAITING_STATES
            ]
            if waiting:
                newest_task_id = int(waiting[-1]["task_id"])
                chain_cache[dep] = _stack_layer_chain_branches(
                    ledger, newest_task_id, task_id_by_record_key, spec_id_by_task
                )
            else:
                chain_cache[dep] = frozenset()
        branches |= chain_cache[dep]
    return frozenset(branches)


def _deepest_open_parent(
    parents: frozenset[str],
    candidates: frozenset[str],
    edges: Mapping[str, Sequence[str]],
) -> tuple[str | None, frozenset[str]]:
    """Among `candidates`, the one whose own `depends_on` chain reaches
    the most of `parents`, walked over every entry and every link in
    `edges`. Also returns every member of `parents` that chain never
    reaches (b-1572e7). A tie goes to the lower id.

    `candidates` equals `parents` for `_refuse`'s own call. A stack
    order's `_resolve_stack_base` instead narrows `candidates` to the
    parents that can serve as a `StackBase`, while still counting reach
    over every external parent.
    """
    if not candidates:
        return None, frozenset(parents)
    chosen: str | None = None
    chosen_reach: frozenset[str] = frozenset()
    for candidate in sorted(candidates):
        reach = (_reachable(candidate, edges) & parents) - {candidate}
        if chosen is None or len(reach) > len(chosen_reach):
            chosen, chosen_reach = candidate, reach
    off_chain = frozenset(parents) - {chosen} - chosen_reach
    return chosen, off_chain


def _open_prs(repo_slug: str, gh: GhRunner) -> list[dict]:
    """Every open pull request in `repo_slug`, or `[]` on anything that keeps
    this from being a trustworthy answer.

    Best-effort, deliberately: this is the cheapest gate in the system
    (§4.2), not the one that owns GitHub's ground truth. A `gh` that fails or
    prints something unparseable is treated the same as "nothing found" —
    the auth check that would turn a broken `gh` into a hard stop belongs to
    preflight (§4.2.1), not here.

    Elements are filtered, not just the top level. `[1, 2]` and a `files` of
    `null` are both valid JSON that reach `.get` and raise mid-scan, and
    §4.2.1 gives a refusal defined handling where an exception has none — a
    `gh` whose output shape moves would take the whole night's scan with it.
    """
    # ponytail: `gh pr list` orders newest first, so past 100 it is the oldest
    # open pull requests that fall out of both GitHub-backed refusals — and a
    # stale long-lived PR is the kind a refusal most wants to see.
    done = gh(
        [
            "gh",
            "pr",
            "list",
            "--repo",
            repo_slug,
            "--state",
            "open",
            "--json",
            "number,headRefName,headRefOid,url,files",
            "--limit",
            "100",
        ]
    )
    if done.returncode != 0:
        return []
    try:
        parsed = json.loads(done.stdout)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(parsed, list):
        return []
    return [pr for pr in parsed if isinstance(pr, dict)]


_BACKTICKED = re.compile(r"`([^`\n]+)`")
# `ledger.py:225`, `ledger.py:225-233` and an editor's `ledger.py:225:9` are
# citations of a path, not paths. Repeated, or `:225:9` strips to `:225`.
_LINE_SUFFIX = re.compile(r"(?::\d+(?:-\d+)?)+$")
_GLOB_CHARS = frozenset("*?[")


def _criteria_texts(spec: Spec) -> list[str]:
    """The criteria as prose, the same selection `report/pr_body.py` makes:
    `acceptance:` when the spec declares it, the markdown checklist
    otherwise — `parse_spec` refuses both at once, so this is never a merge
    of two lists, only a choice between them."""
    return [c.claim for c in spec.acceptance] or spec.acceptance_criteria


def _path_tokens(text: str) -> list[str]:
    """The repo-relative path tokens named in one criterion's prose.

    Backtick-quoted spans only, split on whitespace so a span like
    `` `pytest tests/test_scheduler.py -k refusal` `` yields its path word
    rather than failing to match as one string with a command name stuck to
    the front of it.

    Restricted to words carrying a `/` and not ending in one. A bare
    `word.ext` is *not* enough: this repo's own specs backtick bare
    filenames in prose without meaning to declare a touches requirement —
    `SA-0008`'s own acceptance criteria say `` `rebut.py` `` while its
    `touches` is `saffron/phases/rebut.py`, and
    `scope.matches("rebut.py", "saffron/phases/rebut.py")` is `False`.
    Flagging every bare mention would refuse a spec that is not broken. A
    token is only "repo-relative" once it says which directory it is
    relative to.

    A directory mention (`` `saffron/` ``) is *not* enough either, for the
    same reason: `SA-0001`'s own criteria say "no file under `` `saffron/` ``
    is changed" — a constraint on the diff, not a path the diff must reach —
    and `touches` names files and globs, never a bare directory to disprove.

    A trailing `:123` is stripped: this repo cites files as `path.py:123`
    throughout its prose, and `scope.matches` compares whole strings, so the
    line number would make every citation unmatchable against a `touches`
    entry that in fact covers it.

    A token carrying a glob metacharacter is dropped rather than checked.
    `SA-0011`'s criteria name `` `tests/fixtures/*.md` `` to say the fixture
    is *not* a file — and a pattern is not a path `scope.matches` can answer
    for, since it takes a concrete path on the left.

    ponytail: dropped unconditionally, so a criterion naming a whole tree it
    will not touch (`` `saffron/report/**` ``) is ignored rather than refused.
    """
    tokens = []
    for span in _BACKTICKED.findall(text):
        for word in span.split():
            word = _LINE_SUFFIX.sub("", word)
            if "/" not in word or word.endswith("/"):
                continue
            if _GLOB_CHARS.intersection(word):
                continue
            tokens.append(word)
    return tokens


def _unmatched_criterion_path(spec: Spec) -> str | None:
    """The first path token an acceptance criterion names that no `touches`
    pattern matches, or `None`.

    Skipped when `touches` is empty — the documented shape for a bug
    awaiting DIAGNOSE (§5.2); every criterion names a path outside an empty
    list, so the unguarded form would refuse the entire bug class. Matched
    with `scope.matches`, the same function `scope`, `integrity` and `size`
    all reuse, so "declared" means one thing in every gate — never a second,
    more permissive rule invented here.

    A token the spec's own `forbidden` covers is a citation, not a target —
    `SA-0016`'s own criteria name `saffron/phases/package.py` for a shape to
    copy while forbidding that directory, so the unguarded form refused this
    very spec.

    ponytail: a spec that genuinely needs a forbidden path now ends
    `EXHAUSTED` instead — two attempts, since `session.py`'s no-progress rule
    catches a `scope` failure that repeats with the same identity, and up to
    `max_attempts` only if the repair turns keep moving the failure set. A
    whole task either way, not one attempt. Measured, the trade is right (two
    of seventeen falsely refused, and a false refusal costs a night).
    """
    if not spec.touches:
        return None
    for text in _criteria_texts(spec):
        for token in _path_tokens(text):
            if any(matches(token, pattern) for pattern in spec.forbidden):
                continue
            if not any(matches(token, pattern) for pattern in spec.touches):
                return token
    return None


def protected_touch_refusal(
    touches: list[str], protected: Sequence[str], forbidden: Sequence[str]
) -> str | None:
    """Why this spec's own `touches` collides with the repo's global deny list, or
    `None`. It also refuses a `touches` entry with a `.claude` path component, whatever
    `protected` or `forbidden` say, as the cell agent cannot write there (b-e471bd). The
    `protected_touch` kind now also covers a path no `policy.yaml` declares.

    Matched with `scope.matches`, the same glob every other `touches` comparison in this
    module uses (`_unmatched_criterion_path`, the open-pull-request overlap in
    `_refuse`) — a string compare here would repeat `SA-0016`'s fifth refusal's own
    mistake, where a criterion naming a nested file string-compared to no match against
    a `**` pattern that plainly covered it. `matches(entry, pattern)`, not the reverse:
    `entry` is a concrete path, `pattern` is `touches`' own glob, and `scope.matches`
    only interprets glob syntax on its right-hand side.

    ponytail: only a *literal* `protected` entry is decided here. An entry that is
    itself a glob (`.saffron/**`) would need `matches` to answer whether two patterns
    can ever intersect, which needs the file list at `base_sha` — neither the scan nor
    the attended run has that before a cell starts. This repo's own `policy.yaml` marks
    three of its six `protected` entries as literal paths, and a literal one is what
    `SA-0021` hit. An entry left undecided here still meets `validate_plan`'s own
    protected-path rejection once a plan names a concrete file. That is the backstop
    this refusal does not replace, only gets in front of.
    """
    # Exact component match, not a prefix. Read before `protected` and
    # `forbidden`, since the file tools refuse whatever they say.
    for entry in touches:
        if ".claude" in entry.split("/"):
            return (
                f"touches entry {entry!r} holds .claude, which the cell "
                "agent's own file tools refuse to write under (backlog item "
                "b-e471bd) — the work lands by hand"
            )

    for entry in protected:
        # ponytail: `_GLOB_CHARS` includes `[`, which `scope._to_regex` does
        # not tokenise — it escapes a bracket and matches it literally. So a
        # `protected` entry containing one is skipped as undecidable when the
        # matcher would in fact have decided it. Fails safe, and the backstop
        # below still catches it.
        if _GLOB_CHARS.intersection(entry):
            continue
        for pattern in touches:
            if not matches(entry, pattern):
                continue
            # A path the spec's own `forbidden` bars is barred twice over
            # already: `validate_plan` rejects a plan that declares it
            # (measured — same plan, same protected list, the reason names
            # `forbidden`), and `scope` fails it in the diff under `scope`'s
            # own `forbidden` code whatever the plan said (`SA-0024`,
            # DESIGN.md §3.2). Refusing here would cost a night for a path no
            # diff can keep, which is why `_unmatched_criterion_path` above
            # exempts the same list. A plan may clear the checkpoint by
            # declaring nothing — `files_to_change` has no minimum — so the
            # two backstops are alternatives, not a sequence.
            #
            # Not exempted when `pattern == entry`: a spec naming the same
            # literal path in `touches` and `forbidden` is contradicting
            # itself, not narrowing a glob.
            #
            # ponytail: a `forbidden` *glob* equal to the `touches` glob is
            # the same contradiction and is still exempted. Deciding it needs
            # glob-against-glob intersection, which this refusal does not do
            # (see the `_GLOB_CHARS` skip above) — so that spec reaches a cell
            # and spends the $0.82 this refusal exists to save.
            if pattern != entry and any(matches(entry, denied) for denied in forbidden):
                continue
            if pattern == entry:
                named = f"touches names {entry!r}"
            else:
                # Never "touches names X" for a glob: the operator greps the
                # spec for a path that is not written in it.
                named = f"touches pattern {pattern!r} covers {entry!r}"
            return (
                f"{named}, which policy.yaml's protected list "
                "denies for every spec in this repo — not this spec's own "
                "forbidden list"
            )
    return None


def retirement_refusal(spec: Spec, markers: Sequence[tuple[str, str]]) -> str | None:
    """Why one of this spec's own `saffron:retired-by` markers cannot be
    reached by it, or `None`.

    `markers` is every `(path, spec_id)` pair `mirror.retirement_markers`
    found at `base_sha` — the whole repository's, not this spec's own. A
    marker naming a different spec id is not this candidate's problem and is
    skipped outright; `_dangling_marker_refusals` is where an id nothing
    declares gets its own line.

    Matched with `scope.matches`, the same function `scope`, `integrity`,
    `size` and `_unmatched_criterion_path` all use — "declared" means one
    thing in every gate, never a second and more permissive rule invented
    here. `forbidden` is checked first and named differently from `touches`:
    a spec that may not touch the file at all is a different mistake from
    one whose `touches` merely does not reach it, and the two are fixed by an
    operator in different ways.

    The `touches` half is skipped when `spec.touches` is empty —
    `_unmatched_criterion_path`'s own guard: empty is the documented shape
    for a bug awaiting DIAGNOSE (§5.2), and every marker reads as unreached
    against it, which would refuse the whole bug class before the one phase
    that could ever populate `touches` gets to run. `forbidden` is not
    skipped alongside it — a bug spec can declare it before `touches`, and a
    file it may never touch is a fact DIAGNOSE cannot change.
    """
    for path, marker_spec_id in markers:
        if marker_spec_id != spec.id:
            continue
        if any(matches(path, pattern) for pattern in spec.forbidden):
            return (
                f"{path} asserts saffron:retired-by {spec.id}, but this "
                f"spec's own forbidden list denies it: "
                f"{', '.join(spec.forbidden)} — it may not touch that file at "
                "all, a different mistake from touches not reaching it"
            )
        if spec.touches and not any(matches(path, pattern) for pattern in spec.touches):
            return (
                f"{path} asserts saffron:retired-by {spec.id}, but no "
                f"touches pattern reaches it: {', '.join(spec.touches)}"
            )
    return None


def _dangling_marker_refusals(
    markers: Sequence[tuple[str, str]],
    known_ids: frozenset[str],
    unreadable: int = 0,
) -> list[Refusal]:
    """One `Refusal` per marker naming a spec id nothing in this directory —
    live or retired to `done/` — declares, SA-0024's `done/` rule applied to
    this class of dangling reference instead of a `depends_on`.

    Not a candidate's own refusal: no spec here owns a marker naming an id
    that never existed, or one that shipped and was retired under a
    different id than the one still written in the comment. Silence would be
    the alternative, and silence is exactly what this whole spec exists to
    end.

    `unreadable` is how many spec files — live or in `done/` — did not parse,
    and so declare no id at all. `known_ids` is built from the ones that did,
    so a marker naming an id declared *only* by an unparseable file lands here
    and would otherwise be called dangling, which is a claim about a file this
    scan never read. `_dependency_refusal` qualifies the identical case rather
    than asserting past it (§4.2.1): every branch names the state it read.
    """
    blind = ""
    if unreadable:
        plural = "s" if unreadable > 1 else ""
        blind = (
            f", and {unreadable} spec file{plural} here did not parse, so it "
            "declares no id either way"
        )
    return [
        Refusal(
            path=Path(path),
            reason=(
                f"saffron:retired-by {spec_id} at {path}, but no spec in "
                f"this directory or {RETIRED_DIRNAME}/ declares {spec_id} — "
                f"a dangling reference{blind}"
            ),
            kind="retirement_marker",
        )
        for path, spec_id in markers
        if spec_id not in known_ids
    ]


def _retired_ids(directory: Path) -> tuple[frozenset[str], list[DiscoveryFailure]]:
    """Spec ids the operator has retired to `specs/done/` as shipped.

    That directory means one thing (`.saffron/specs/done/README.md`): the
    spec's work is in the default branch. It is the same fact `MERGED`
    establishes, and the only one this gate needs — a child is cut from that
    branch, not stacked on its parent (§4.2). The ledger cannot always state
    it: only a cell writes a task, so work done by hand leaves no row at all.

    Read from frontmatter, never the filename — the id is declared, and a
    file renamed on retirement would otherwise credit the wrong spec. A
    retired spec that no longer parses is not credited: the refusal stands,
    which is the direction that cannot admit a child whose parent is absent.

    Its failures come back with the ids for that reason. Silently discarded,
    an unparseable file here produces a refusal that contradicts the
    filesystem — the child is told its parent is "not retired to `done/` as
    shipped" while the spec sits in `done/` — and §4.2.1's rule is that every
    branch names the state it actually read. `README.md` is not one of them:
    the directory's own documentation is a resident, not a broken spec.
    """
    retired = directory / RETIRED_DIRNAME
    if not retired.is_dir():
        return frozenset(), []
    # `discover_specs` globs non-recursively, so this reads `done/` alone and
    # cannot turn it into a second scan directory.
    shipped, unparseable = discover_specs(retired, retired=True)
    # A spec refused on *policy* read cleanly and declares a trustworthy id, so
    # retiring it still credits its dependents: `DiscoveryFailure.spec` is set
    # only for that case (item 82's disclosed mutant). Without this, adding an
    # intake rule silently withdraws the `done/` credit from every spec already
    # retired that the new rule happens to refuse — and `done/` exists for the
    # dependency the ledger cannot state.
    credited = {discovered.spec.id for discovered in shipped}
    credited |= {f.spec.id for f in unparseable if f.spec is not None}
    # `README.md` is a permanent resident, not a spec that stopped parsing —
    # it is the file this directory's meaning is written in.
    stopped = [f for f in unparseable if f.path.name != "README.md" and f.spec is None]
    return frozenset(credited), stopped


def _unreadable_retired_suffix(unreadable_retired: int) -> str:
    """The suffix `_dependency_refusal` and `retired_first_refusal` each
    append when `done/` held a file that did not parse, or the empty string
    when none did. One place for the text both reasons carry."""
    if not unreadable_retired:
        return ""
    plural = "s" if unreadable_retired > 1 else ""
    return (
        f" — and {unreadable_retired} file{plural} in "
        f"{RETIRED_DIRNAME}/ could not be read as a spec, so it "
        "declares no id to credit"
    )


def _dependency_refusal(
    dep: str,
    *,
    merged_anywhere: frozenset[str],
    states_oldest_first: dict[str, list[str]],
    retired: frozenset[str],
    unreadable_retired: int,
) -> str | None:
    """Why `dep` does not satisfy a dependency yet, or `None` if it does.

    `states_oldest_first` maps a spec id to the states of its tasks *at the
    sha that spec has on disk now*, oldest first — `tasks_by_spec` orders by
    `task_id`, so `[-1]` is the newest. A spec id absent from it was not in
    the scanned directory at all, which is a different fact from having no
    task, and the two get different reasons.

    Every branch names the state it actually read. The old refusal said
    "depends_on is not scheduled" about a spec whose state it never looked up,
    which reads as a verdict on the parent and sends an operator to investigate
    a spec with nothing wrong with it (§4.2.1).
    """
    if dep in merged_anywhere:
        return None

    # The operator's own assertion, where the ledger has no row to make it.
    if dep in retired:
        return None

    if dep not in states_oldest_first:
        # Not "no task at its current spec_sha" — it has no spec_sha here at
        # all. `discover_specs` globs `*.md` non-recursively, so a parent
        # retired to `specs/done/`, or an id that never existed, lands here.
        # Saying it had not run would name a check this scan cannot perform.
        # A file in `done/` that does not parse declares no id, so this
        # branch is reachable with the parent sitting in `done/`.
        blind = _unreadable_retired_suffix(unreadable_retired)
        return (
            f"depends_on {dep} is not among the specs in this directory, not "
            f"retired to {RETIRED_DIRNAME}/ as shipped, and no task in the "
            f"ledger says it merged{blind}"
        )

    states = states_oldest_first[dep]
    if not states:
        return (
            f"depends_on {dep} has no task at its current spec_sha, so nothing "
            "says it merged: it has not run, or not since it was last edited"
        )

    # Waiting outranks dead whatever the row order: a live task at
    # `READY_FOR_REVIEW` may still land, and a sibling row that did not is not
    # a fact about the one that might — so any row still waiting satisfies
    # the dependency, not just the newest row overall. `task._resolve_stacked_on`
    # (`SA-0026`) is what turns "satisfies" into a real `CellSpec.stacked_on`;
    # this function only decides whether the dependent may run at all.
    if any(state in DEPENDENCY_WAITING_STATES for state in states):
        return None

    dead = [s for s in states if s in DEPENDENCY_DEAD_STATES]
    if dead:
        return (
            f"depends_on {dep} is {dead[-1]}, which will not merge as it stands "
            "— a different fact about the night from a parent not yet run"
        )

    return f"depends_on {dep} is {states[-1]}, which is not {DEPENDENCY_MERGED}"


def retired_first_refusal(
    spec: Spec, retired: frozenset[str], unreadable_retired: int
) -> str | None:
    """Why one of `spec`'s own `retired_first` ids has not shipped, or
    `None` (backlog item b-e7898b).

    `retired` is `_retired_ids`' own answer at this scan's base: the id sits
    in `done/`, or it does not. Nothing else counts here. A `MERGED` task,
    a waiting task, a stack-order place and the stack base are each a
    different fact than the one this asks. It asks only whether the work
    already reached the default branch.
    """
    missing = [dep for dep in spec.retired_first if dep not in retired]
    if not missing:
        return None
    verb = "is" if len(missing) == 1 else "are"
    suffix = _unreadable_retired_suffix(unreadable_retired)
    return (
        f"retired_first names {', '.join(missing)}, which {verb} not "
        f"retired to {RETIRED_DIRNAME}/ as shipped{suffix}"
    )


def _entry_subject(entry: str) -> tuple[str, str]:
    """A `consumes` or `removes` entry's path half and subject.

    The subject is the name after the colon, or the path when the entry
    names none, the same reading `removes` and `consumes` share.
    """
    path, _, name = entry.partition(":")
    return path, name or path


def _whole_word(text: str, subject: str) -> bool:
    """Whether `subject` sits in `text` with no identifier character on
    either side, by the pattern `consumes` resolution already reads."""
    return bool(subject) and _word_pattern(subject).search(text) is not None


def _removed_name_clash(remover: Spec, reader: Spec) -> str | None:
    """The subject of one of `remover`'s `removes` entries that `reader`
    still reads, or `None`.

    It checks the reader's body and claims first. Then it checks its own
    `consumes` entries for the same subject. A bare removed path also
    checks a `consumes` entry's path half.
    """
    texts = [reader.body, *_criteria_texts(reader)]
    for entry in remover.removes:
        path, subject = _entry_subject(entry)
        bare = ":" not in entry
        if any(_whole_word(text, subject) for text in texts):
            return subject
        for consumed in reader.consumes:
            consumed_path, consumed_subject = _entry_subject(consumed)
            if consumed_subject == subject:
                return subject
            if bare and consumed_path == path:
                return subject
    return None


def _depends_on_path(
    start: str, target: str, edges: Mapping[str, Sequence[str]]
) -> bool:
    """Whether a forward walk of `depends_on` edges from `start` reaches
    `target`. `edges` holds every live spec's whole `depends_on` list, not
    only its first entry, and `visited` keeps a cycle from looping forever.
    """
    visited = {start}
    stack = list(edges.get(start, ()))
    while stack:
        current = stack.pop()
        if current == target:
            return True
        if current in visited:
            continue
        visited.add(current)
        stack.extend(edges.get(current, ()))
    return False


def _removed_name_refusals(
    specs: Sequence[DiscoveredSpec],
    candidate_ids: frozenset[str],
    states_at_current_sha: Mapping[str, list[str]],
) -> dict[str, str]:
    """Every candidate id a removed-name clash holds, mapped to its reason
    (backlog item b-e773d9, still the `depends_on` kind).

    A partner is a candidate, or a live spec whose task still sits in
    `DEPENDENCY_WAITING_STATES` at its current spec_sha. Of two candidates
    the later id, as a string, is held. A waiting partner holds the
    candidate whatever its id. `setdefault` keeps the first clash found.
    """
    partners = {
        discovered.spec.id: discovered.spec
        for discovered in specs
        if discovered.spec.id in candidate_ids
        or any(
            state in DEPENDENCY_WAITING_STATES
            for state in states_at_current_sha.get(discovered.spec.id, ())
        )
    }
    edges = {discovered.spec.id: discovered.spec.depends_on for discovered in specs}

    def joined(a: str, b: str) -> bool:
        return _depends_on_path(a, b, edges) or _depends_on_path(b, a, edges)

    held: dict[str, str] = {}
    for remover_id, remover in partners.items():
        if not remover.removes:
            continue
        for reader_id, reader in partners.items():
            if reader_id == remover_id or joined(remover_id, reader_id):
                continue
            subject = _removed_name_clash(remover, reader)
            if subject is None:
                continue
            remover_is_candidate = remover_id in candidate_ids
            reader_is_candidate = reader_id in candidate_ids
            if remover_is_candidate and reader_is_candidate:
                held_id = max(remover_id, reader_id)
                other_id = remover_id if held_id == reader_id else reader_id
            elif reader_is_candidate:
                held_id, other_id = reader_id, remover_id
            elif remover_is_candidate:
                held_id, other_id = remover_id, reader_id
            else:
                continue
            held.setdefault(
                held_id,
                f"{held_id} and {other_id} both name {subject}, "
                "declare one a parent of the other",
            )
    return held


def open_pr_refusal(
    candidate: Candidate, open_prs: list[dict], exempt_branches: frozenset[str]
) -> tuple[RefusalKind, str] | None:
    """The two open-pull-request refusals `_refuse` used to run inline, moved
    here. A follow-up and a revised spec of the order (`SA-0162`) can run
    them too, against their own exempt set rather than `_refuse`'s own
    `ancestor_branches`.

    The first is the same-spec check: another task's still-open pull request
    on this candidate's own branch. The second is the touches-overlap check.
    It skips `candidate`'s own branch and anything in `exempt_branches`. The
    caller's job is only to say which branches are exempt, never to drop its
    own from `open_prs` first."""
    own_branch = _branch(candidate.spec.id)
    same_spec_pr = next(
        (pr for pr in open_prs if pr.get("headRefName") == own_branch), None
    )
    # *Another* task: a candidate resuming its own `task_id` keeps its open PR,
    # or the refusal would refuse the re-queue it exists to resume (§4.2.1).
    # ponytail: "is a resume" stands in for "owns that PR" — the branch is
    # spec-keyed, so a second re-queueing task at this sha inherits the first
    # one's PR rather than being refused on it. Recovering the owner needs the
    # ledger, which this function does not take.
    if same_spec_pr is not None and candidate.task_id is None:
        # `or`, not a `.get` default: `_open_prs` filters shapes, not fields,
        # so a present-but-null url would otherwise print "None" at an operator.
        url = same_spec_pr.get("url") or own_branch
        return (
            "open_pr_on_spec",
            f"an open pull request from another task already targets this spec: {url}",
        )

    # K=1, walked transitively (backlog item 59): a child cut from its
    # parent's branch starts with the parent's changes already in its tree,
    # and a stack is transitive — the grandparent's changes, and every
    # ancestor's above it, are in that same tree by construction, so an
    # overlap with any of their pull requests is what stacking is *for*.
    # `exempt_branches` is the caller's own answer to what is already in
    # this candidate's tree: `_stacked_ancestor_branches` for `_refuse`
    # (b-910cef), a stack batch's layers for a follow-up or a revision (`SA-0162`).
    # Left un-exempted, this refusal shadows the dependency admission
    # entirely — a parent at `READY_FOR_REVIEW` has an open pull request by
    # definition, and almost every spec here touched the backlog file then
    # (`SA-0026`).
    for pr in open_prs:
        branch = pr.get("headRefName")
        if branch == own_branch or branch in exempt_branches:
            continue
        # `or []`, not a `.get` default: a `files` of `null` stores None.
        changed = [
            f.get("path", "") for f in (pr.get("files") or []) if isinstance(f, dict)
        ]
        overlap = [
            path
            for path in changed
            if any(matches(path, pattern) for pattern in candidate.spec.touches)
        ]
        if overlap:
            # The url, like the sibling refusal above: two lines in one morning
            # queue naming the same pull request two different ways is a reread.
            where = pr.get("url") or pr.get("headRefName", "")
            files = ", ".join(overlap[:3])
            if len(overlap) > 3:
                files += f", … ({len(overlap)} files)"
            return (
                "open_pr_overlap",
                f"touches overlaps open pull request {where}'s changed files: {files}",
            )
    return None


def _orphaned_pr_refusal(
    candidate: Candidate,
    rows: Sequence[sqlite3.Row],
    open_prs: list[dict],
    pr_url_by_task: Mapping[int, str],
    pushed_sha_by_task: Mapping[int, str],
) -> tuple[RefusalKind, str] | None:
    """Why an `ORPHANED` resume sits beside a pull request a green cell would
    push over, or `None` (`SA-0430`, backlog item b-f7db70).

    Read before `open_pr_refusal`'s own same-spec exemption, narrowing it
    for one re-queue state. `rows` is every row at this candidate's own
    `(spec_id, spec_sha)`, not only the resumed one.

    Any `ORPHANED` row here with a `pr_url` refuses on the newest one, or
    else beside an open pull request no *non*-`ORPHANED` row here owns.
    """
    if candidate.task_id is None:
        return None
    resumed = next(
        (row for row in rows if int(row["task_id"]) == candidate.task_id), None
    )
    if resumed is None or resumed["state"] != "ORPHANED":
        return None

    reason: str | None = None

    orphaned_with_url = [
        (int(row["task_id"]), pr_url_by_task.get(int(row["task_id"]), ""))
        for row in rows
        if row["state"] == "ORPHANED" and pr_url_by_task.get(int(row["task_id"]), "")
    ]
    if orphaned_with_url:
        _newest_task_id, newest_url = max(orphaned_with_url, key=lambda pair: pair[0])
        reason = f"an open pull request already targets this spec: {newest_url}"
    else:
        own_branch = _branch(candidate.spec.id)
        owned_heads = {
            pushed_sha_by_task.get(int(row["task_id"]), "")
            for row in rows
            if row["state"] != "ORPHANED"
            and pushed_sha_by_task.get(int(row["task_id"]), "")
        }
        # This filter is provably redundant here: no `ORPHANED` row in `rows`
        # reaches this branch with a url. Kept for safety against a refactor.
        owned_urls = {
            pr_url_by_task.get(int(row["task_id"]), "")
            for row in rows
            if row["state"] != "ORPHANED"
            and pr_url_by_task.get(int(row["task_id"]), "")
        }
        for pr in open_prs:
            if pr.get("headRefName") != own_branch:
                continue
            head = pr.get("headRefOid") or ""
            if not head or head in owned_heads:
                continue
            url = pr.get("url") or ""
            if url and url in owned_urls:
                continue
            where = url or own_branch
            reason = (
                "a pull request no task owns is open on this spec's own "
                f"branch: {where}"
            )
            break

    if reason is None:
        return None
    return ("open_pr_on_spec", reason)


def _refuse(
    candidate: Candidate,
    *,
    open_prs: list[dict],
    merged_anywhere: frozenset[str],
    states_at_current_sha: dict[str, list[str]],
    retired: frozenset[str],
    unreadable_retired: int,
    protected: Sequence[str],
    markers: Sequence[tuple[str, str]],
    ancestor_branches: frozenset[str],
    edges: Mapping[str, Sequence[str]],
    rows: Sequence[sqlite3.Row],
    pr_url_by_task: Mapping[int, str],
    pushed_sha_by_task: Mapping[int, str],
    check_dependencies: bool = True,
) -> tuple[RefusalKind, str] | None:
    """The kind and reason of the first §4.2.1 refusal this candidate earns, or
    `None`. Order matches the acceptance criteria's own listing — except the
    `SA-0023` check below, which runs first because it is the cheapest: no
    `gh`, no ledger, nothing but the spec and the policy already in hand.

    `check_dependencies=False` skips the `depends_on` loop below, leaving
    every other check as it runs today. Stack mode (`SA-0142`) passes it.
    A stack order decides `depends_on` over every candidate at once,
    not one entry at a time here."""
    # `rows`, `pr_url_by_task` and `pushed_sha_by_task` feed
    # `_orphaned_pr_refusal`, read before `open_pr_refusal` (`SA-0430`).
    if (
        reason := protected_touch_refusal(
            candidate.spec.touches, protected, candidate.spec.forbidden
        )
    ) is not None:
        return "protected_touch", reason

    if (
        orphaned := _orphaned_pr_refusal(
            candidate, rows, open_prs, pr_url_by_task, pushed_sha_by_task
        )
    ) is not None:
        return orphaned

    if (refused := open_pr_refusal(candidate, open_prs, ancestor_branches)) is not None:
        return refused

    if (escaped := _unmatched_criterion_path(candidate.spec)) is not None:
        return (
            "unmatched_criterion_path",
            f"acceptance criteria name {escaped!r}, which no touches pattern matches",
        )

    # The eighth refusal, beside the fifth: the same "touches doesn't reach
    # what this spec claims it will" defect, read from the repository's own
    # `saffron:retired-by` markers instead of the spec's acceptance criteria.
    if (retirement := retirement_refusal(candidate.spec, markers)) is not None:
        return "retirement_marker", retirement

    # Runs above the `check_dependencies` return, so a stack night's own
    # order still answers to this precondition (b-e7898b).
    if (
        not_shipped := retired_first_refusal(
            candidate.spec, retired, unreadable_retired
        )
    ) is not None:
        return "depends_on", not_shipped

    if not check_dependencies:
        return None

    unmet = []
    open_deps: list[str] = []
    for dep in candidate.spec.depends_on:
        reason = _dependency_refusal(
            dep,
            merged_anywhere=merged_anywhere,
            states_oldest_first=states_at_current_sha,
            retired=retired,
            unreadable_retired=unreadable_retired,
        )
        if reason is not None:
            unmet.append(reason)
        elif dep not in merged_anywhere and dep not in retired:
            open_deps.append(dep)
    if unmet:
        # The count, not just the first reason: an operator who clears one
        # dependency and rediscovers the next tomorrow has lost a night to a
        # line that could have said there were two.
        suffix = f" (+{len(unmet) - 1} more unmet)" if len(unmet) > 1 else ""
        return "depends_on", unmet[0] + suffix

    # A fourth `depends_on` site (b-1572e7): this candidate's own open
    # parents must lie on one chain too. A stack order pools that check.
    if len(open_deps) > 1:
        open_set = frozenset(open_deps)
        deepest, off_chain = _deepest_open_parent(open_set, open_set, edges)
        if off_chain:
            verb = "is" if len(off_chain) == 1 else "are"
            return (
                "depends_on",
                f"depends_on {', '.join(sorted(off_chain))} {verb} outside "
                f"{deepest}'s depends_on chain, and no spec may stack "
                "on two unrelated open parents",
            )

    return None


# Two of the four remedies a non-qualifying parent's cause ends on.
# The other two name the dep's id, so `_stack_base_candidate` builds them inline.
_RUN_TO_PR_FIRST = "run it to a pull request first"
_MERGE_OR_RERUN = "merge it, or rerun it"


def _stack_base_candidate(
    ledger: Ledger,
    repo_id: int,
    dep: str,
    pr_url_by_task: Mapping[int, str],
) -> StackBase | tuple[str, str]:
    """`dep`'s eligibility as this order's one `StackBase`: the `StackBase`
    itself, or the `(cause, remedy)` pair for `_stack_dependency_reason` to
    append (`SA-0267`).

    Reads `dep`'s tasks the way `task._resolve_stacked_on` does without a
    `gh`: the newest row in `DEPENDENCY_WAITING_STATES`. It qualifies only
    with a `branch`, a resolved `pushed_sha`, and a `pr_url` on that row.
    A stale `STALE_PUSH_STATES` row refuses as `_MERGE_OR_RERUN`, unless its
    own push reads adopted and untrusted (b-10db37), with its own remedy.
    """
    rows = ledger.tasks_by_spec_id(repo_id, dep)
    waiting = [row for row in rows if row["state"] in DEPENDENCY_WAITING_STATES]
    if not waiting:
        if not rows:
            return f"{dep} has no task recorded", _RUN_TO_PR_FIRST
        return f"{dep} has no waiting task", _MERGE_OR_RERUN
    newest = waiting[-1]
    if not newest["branch"]:
        return f"{dep}'s newest waiting task records no branch", _RUN_TO_PR_FIRST
    if _stale_push_state(newest):
        if _adopted_untrusted_push(newest):
            return (
                f"{dep}'s newest waiting task is {newest['state']} and its "
                "latest push was adopted and is untrusted",
                f"merge it, or run `saffron adopt {dep} <pr>` once its head "
                "re-gates green",
            )
        return (
            f"{dep}'s newest waiting task is {newest['state']} and its "
            "latest run pushed nothing",
            _MERGE_OR_RERUN,
        )
    if not _RESOLVED_SHA.fullmatch(newest["pushed_sha"] or ""):
        return (
            f"{dep}'s newest waiting task records no pushed sha",
            _RUN_TO_PR_FIRST,
        )
    pr_url = pr_url_by_task.get(int(newest["task_id"]), "")
    if not pr_url:
        return (
            f"{dep}'s newest waiting task has no pull request URL",
            f"run `saffron adopt {dep} <pr>` first",
        )
    return StackBase(
        spec_id=dep, task_id=int(newest["task_id"]), branch=newest["branch"]
    )


def _resolve_stack_base(
    ledger: Ledger,
    repo_id: int | None,
    kept: list[Candidate],
    kept_ids: frozenset[str],
    on_default_branch: frozenset[str],
    edges: Mapping[str, Sequence[str]],
) -> tuple[
    StackBase | None, dict[str, tuple[str, str]], frozenset[str], frozenset[str]
]:
    """The order's one `StackBase`, every non-qualifying external
    parent's cause, and every *other* qualifying id left off its chain.
    Also the ids of every spec that chain reaches (`SA-0267`, b-1572e7).

    "External" means named by a kept spec, outside the kept ids and off
    the default branch. The deepest qualifying one wins: its own chain
    reaches the most *other* external parents, counted across the whole
    order, lower id breaking a tie. The rest come back too, to refuse or
    to carry.
    """
    external = {
        dep
        for c in kept
        for dep in c.spec.depends_on
        if dep not in kept_ids and dep not in on_default_branch
    }
    if not external:
        return None, {}, frozenset(), frozenset()
    if repo_id is None:
        causes = {
            dep: (f"{dep} has no task recorded", _RUN_TO_PR_FIRST) for dep in external
        }
        return None, causes, frozenset(), frozenset()

    pr_url_by_task = {
        int(row["task_id"]): row["pr_url"] or ""
        for row in ledger.tasks_by_repo(repo_id)
    }
    qualifying: dict[str, StackBase] = {}
    causes: dict[str, tuple[str, str]] = {}
    for dep in external:
        result = _stack_base_candidate(ledger, repo_id, dep, pr_url_by_task)
        if isinstance(result, StackBase):
            qualifying[dep] = result
        else:
            causes[dep] = result

    if not qualifying:
        return None, causes, frozenset(), frozenset()
    chosen_id, off_chain = _deepest_open_parent(
        frozenset(external), frozenset(qualifying), edges
    )
    assert chosen_id is not None
    # The chosen stack base's whole chain, not only the external ids it reaches.
    # An intermediate spec no kept spec names is still on the stack base's branch.
    chain_ids = _reachable(chosen_id, edges)
    base = qualifying[chosen_id]
    base = replace(base, chain_branches=frozenset(_branch(dep) for dep in chain_ids))
    other_qualifying = off_chain & frozenset(qualifying)
    return base, causes, other_qualifying, chain_ids


def _second_stack_base_reason(stack_base_id: str, other_ids: Sequence[str]) -> str:
    """Why a spec naming one of `other_ids` is refused although each still
    qualifies as a stack base: `stack_base_id` already won the deepest-chain
    tie-break, and a stack order has at most one (`SA-0265`, `SA-0267`,
    b-1572e7)."""
    others = ", ".join(sorted(other_ids))
    verb = "is" if len(other_ids) == 1 else "are"
    return (
        f"depends_on {others} {verb} outside the stack order and not on "
        f"the default branch, and {stack_base_id} is already this batch's "
        "stack base, off whose chain they sit — merge it first, or run the "
        "spec in a later stack batch"
    )


def _stack_dependency_reason(
    candidate: Candidate,
    taken_ids: frozenset[str],
    on_default_branch: frozenset[str],
    causes: Mapping[str, tuple[str, str]] | None = None,
    other_qualifying: frozenset[str] = frozenset(),
    stack_base_id: str | None = None,
) -> str:
    """Why `candidate` never became ready in `_stack_order`.

    Names each `depends_on` entry that is neither taken into the order nor
    on the default branch, and no other entry (`SA-0267`). Every missing
    entry that is a second stack base off the chosen one's chain is named
    together, ahead of any single `causes` entry (b-1572e7).
    """
    missing = [
        dep
        for dep in candidate.spec.depends_on
        if dep not in taken_ids and dep not in on_default_branch
    ]
    verb = "is" if len(missing) == 1 else "are"
    reason = (
        f"depends_on {', '.join(missing)} {verb} outside the stack order "
        "and not on the default branch"
    )
    off_chain = [dep for dep in missing if dep in other_qualifying]
    if off_chain and stack_base_id is not None:
        return _second_stack_base_reason(stack_base_id, off_chain)
    causes = causes or {}
    for dep in missing:
        if dep in causes:
            cause, remedy = causes[dep]
            return f"{reason} — {cause}, so {remedy}"
    return reason


def _stack_order(
    candidates: list[Candidate],
    on_default_branch: frozenset[str],
    causes: Mapping[str, tuple[str, str]] | None = None,
    other_qualifying: frozenset[str] = frozenset(),
    stack_base_id: str | None = None,
) -> tuple[list[Candidate], list[Refusal]]:
    """One stack's fixed order over `candidates` (ADR 7, `SA-0142`).

    Takes one spec at a time. A spec is ready once every `depends_on` entry
    is already taken or in `on_default_branch`. Each step takes the ready
    spec with the lowest `priority`, then the lowest id as a string. It
    stops once nothing is ready. Every spec never taken is refused, naming
    what kept it from ever becoming ready. A cycle refuses both members.
    `causes`, `other_qualifying` and `stack_base_id` (`SA-0267`) pass
    straight through to `_stack_dependency_reason`.
    """
    remaining = list(candidates)
    taken: list[Candidate] = []
    taken_ids: set[str] = set()
    while True:
        ready = [
            c
            for c in remaining
            if all(
                dep in taken_ids or dep in on_default_branch
                for dep in c.spec.depends_on
            )
        ]
        if not ready:
            break
        best = min(ready, key=lambda c: (c.spec.priority, c.spec.id))
        taken.append(best)
        taken_ids.add(best.spec.id)
        remaining.remove(best)

    refusals = [
        Refusal(
            path=c.path,
            reason=_stack_dependency_reason(
                c,
                frozenset(taken_ids),
                on_default_branch,
                causes,
                other_qualifying,
                stack_base_id,
            ),
            kind="depends_on",
        )
        for c in remaining
    ]
    return taken, refusals


def build_queue(
    directory: Path,
    repo_id: int | None,
    ledger: Ledger,
    *,
    repo_slug: str | None = None,
    gh: GhRunner = run_gh,
    protected: Sequence[str] = (),
    markers: Sequence[tuple[str, str]] = (),
    pushed_landed: PushedLanded | None = None,
    stack: bool = False,
) -> tuple[list[Candidate], list[Refusal]]:
    """Turn the specs found in `directory` into a queue and its refusals.

    `repo_id` is `resolve_repo_id`'s answer, and `None` is a real case — a repo
    with no ledger row has no history to filter against, so every parseable
    spec is a fresh candidate — except one with a `depends_on` that only the
    ledger could satisfy, which is refused, because no row can say its parent
    merged. `specs/done/` is read either way, and `SA-0020` is why: retirement
    is the operator's assertion, not the ledger's, and a repo with no rows at
    all is exactly the repo whose work was done by hand. `retired_first` reads it too.

    `repo_slug` is `owner/repo` for the two refusals that need GitHub's
    state. `None` — the default, and what every caller before `SA-0017`
    wires the CLI gets — skips both outright rather than erroring: nothing
    reaching this function yet knows the real slug, and a refusal gate that
    cannot check GitHub must not pretend it did.

    `protected` is the repo's `policy.yaml` `protected` list (`SA-0023`).
    This function never reads `policy.yaml` itself — the caller already
    exports the tree its specs come from, and `policy.yaml` sits right beside
    them in it. `()`, the default, is what every caller before `SA-0023`
    gets, and reproduces exactly the queue they already had: nothing is
    protected, so nothing is refused on that account.

    `markers` is every `saffron:retired-by` marker `mirror.retirement_markers`
    found at `base_sha`, repository-wide (`SA-0027`). This function never
    reads the mirror itself, the same reason it never reads `policy.yaml` —
    the caller already has it open. `()`, the default, reproduces exactly the
    queue every caller before `SA-0027` got.

    `pushed_landed` answers whether one recorded `pushed_sha` reached the
    default branch, for a `depends_on` parent whose task never wrote
    `MERGED` (`SA-0131`). This function never reads the mirror itself, the
    same reason it skips `policy.yaml`: the caller already holds one, bound
    to this scan's own `base_sha`. `None`, the default, asks nothing, and
    reproduces exactly the queue every caller before `SA-0131` got.

    Ordered by `spec.priority` (lower runs first), then by `discover_specs`'
    filename order, kept by a stable `sorted` with no second key.

    `stack=True` orders and refuses on `depends_on` by `_stack_order`. In
    either mode, a candidate that clashes with a partner on a name one
    `removes` is held under the `depends_on` kind (`_removed_name_refusals`).
    """
    specs, failures = discover_specs(directory)
    existing = ledger.tasks_by_spec(repo_id) if repo_id is not None else {}
    # Feeds `_orphaned_pr_refusal` from the ledger alone (`SA-0430`), so an
    # `ORPHANED` resume's own `pr_url` refuses with no `repo_slug` at all.
    pr_url_by_task: dict[int, str] = {}
    pushed_sha_by_task: dict[int, str] = {}
    # `task_id_by_record_key` and `spec_id_by_task` resolve a layer's
    # predecessor once it sits outside the batch (b-910cef).
    task_id_by_record_key: dict[str, int] = {}
    spec_id_by_task: dict[int, str] = {}
    if repo_id is not None:
        for row in ledger.tasks_by_repo(repo_id):
            task_id = int(row["task_id"])
            pr_url_by_task[task_id] = row["pr_url"] or ""
            pushed_sha_by_task[task_id] = row["pushed_sha"] or ""
            spec_id_by_task[task_id] = row["spec_id"]
            record_key = ledger.record_key(task_id)
            if record_key:
                task_id_by_record_key[record_key] = task_id

    candidates: list[Candidate] = []
    for discovered in specs:
        rows = existing.get((discovered.spec.id, discovered.spec_sha), ())
        # Existential, not last-row-wins: §4.2.1 asks whether the spec has *a*
        # task that is done with it, and one key holds many (`tasks_by_spec`).
        if any(row["state"] in DONE_STATES for row in rows):
            continue
        resumable = [row for row in rows if row["state"] in REQUEUE_STATES]
        # Oldest first out of the query, so the last is the newest send-back.
        task_id = int(resumable[-1]["task_id"]) if resumable else None
        candidates.append(
            Candidate(
                path=discovered.path,
                spec=discovered.spec,
                spec_sha=discovered.spec_sha,
                task_id=task_id,
            )
        )

    # Read across every `spec_sha` — merging is permanent, and a parent's spec
    # text moving afterwards does not un-merge its code.
    merged_anywhere = frozenset(
        spec_id
        for (spec_id, _sha), rows in existing.items()
        if any(row["state"] == DEPENDENCY_MERGED for row in rows)
    )

    # `SA-0131`'s third admission: a parent whose push landed on the default
    # branch some other way, read only for ids a `depends_on` names.
    if pushed_landed is not None and repo_id is not None:
        named = {dep for discovered in specs for dep in discovered.spec.depends_on}
        pending = named - merged_anywhere
        if pending:
            landed: set[str] = set()
            # `tasks_by_repo`, not `tasks_by_spec`: only it carries `pushed_sha`.
            for row in ledger.tasks_by_repo(repo_id):
                spec_id = row["spec_id"]
                if spec_id not in pending or spec_id in landed:
                    continue
                pushed_sha = row["pushed_sha"]
                if not pushed_sha:
                    continue
                if pushed_landed(pushed_sha):
                    landed.add(spec_id)
            merged_anywhere = merged_anywhere | frozenset(landed)

    # Every other state is read only at the sha the spec has on disk now.
    states_at_current_sha = {
        discovered.spec.id: [
            row["state"]
            for row in existing.get((discovered.spec.id, discovered.spec_sha), ())
        ]
        for discovered in specs
    }

    retired, retired_failures = _retired_ids(directory)
    open_prs = _open_prs(repo_slug, gh) if repo_slug is not None else []

    # `spec_id` -> its whole `depends_on` list (item 59, widened for b-1572e7).
    # A spec with no deps and one absent from the directory look the same here.
    edges = {discovered.spec.id: discovered.spec.depends_on for discovered in specs}

    # Every id this directory declares, live or retired to `done/` — the same
    # union `_dependency_refusal` already treats as satisfied. A marker naming
    # anything else is a dangling reference, not any candidate's own refusal.
    known_ids = frozenset(discovered.spec.id for discovered in specs) | retired

    refusals = [
        Refusal(path=f.path, reason=f.reason, kind="malformed_spec") for f in failures
    ]
    refusals += [
        Refusal(
            path=f.path,
            reason=(
                f"retired to {RETIRED_DIRNAME}/ but does not parse, so it "
                f"credits no dependency: {f.reason}"
            ),
            kind="malformed_spec",
        )
        for f in retired_failures
    ]
    refusals += _dangling_marker_refusals(
        markers, known_ids, len(failures) + len(retired_failures)
    )

    # Computed once, over every partner, before `_refuse` runs on each
    # candidate below (backlog item b-e773d9).
    candidate_ids = frozenset(c.spec.id for c in candidates)
    removed_name_held = _removed_name_refusals(
        specs, candidate_ids, states_at_current_sha
    )

    # Keyed on spec id, built once here, never per candidate: each id's own
    # stack-layer chain is read once per scan (b-910cef).
    chain_cache: dict[str, frozenset[str]] = {}

    kept: list[Candidate] = []
    for candidate in candidates:
        refused = _refuse(
            candidate,
            open_prs=open_prs,
            merged_anywhere=merged_anywhere,
            states_at_current_sha=states_at_current_sha,
            retired=retired,
            unreadable_retired=len(retired_failures),
            protected=protected,
            markers=markers,
            ancestor_branches=_stacked_ancestor_branches(
                candidate.spec.id,
                edges,
                ledger,
                repo_id,
                task_id_by_record_key,
                spec_id_by_task,
                chain_cache,
            ),
            edges=edges,
            rows=existing.get((candidate.spec.id, candidate.spec_sha), ()),
            pr_url_by_task=pr_url_by_task,
            pushed_sha_by_task=pushed_sha_by_task,
            check_dependencies=not stack,
        )
        if refused is None and candidate.spec.id in removed_name_held:
            refusals.append(
                Refusal(
                    path=candidate.path,
                    reason=removed_name_held[candidate.spec.id],
                    kind="depends_on",
                )
            )
        elif refused is not None:
            kind, reason = refused
            refusals.append(Refusal(path=candidate.path, reason=reason, kind=kind))
        else:
            kept.append(candidate)

    if stack:
        on_default_branch = retired | merged_anywhere
        kept_ids = frozenset(c.spec.id for c in kept)
        stack_base, causes, other_qualifying, chain_ids = _resolve_stack_base(
            ledger, repo_id, kept, kept_ids, on_default_branch, edges
        )
        # The external parents on the chosen stack base's own chain need no
        # place in the order either. Its branch already carries their work.
        satisfied = (
            on_default_branch
            | chain_ids
            | ({stack_base.spec_id} if stack_base is not None else frozenset())
        )
        stack_base_id = stack_base.spec_id if stack_base is not None else None

        ordered, order_refusals = _stack_order(
            kept, satisfied, causes, other_qualifying, stack_base_id
        )
        # The stack base is carried when a taken spec names it, or a parent
        # on its own chain, not only the stack base's bare id.
        carries = (
            ({stack_base.spec_id} | chain_ids) if stack_base is not None else set()
        )
        if stack_base is not None and any(
            set(c.spec.depends_on) & carries for c in ordered
        ):
            ordered = [replace(c, stack_base=stack_base) for c in ordered]
        return ordered, refusals + order_refusals

    kept.sort(key=lambda c: c.spec.priority)
    return kept, refusals
