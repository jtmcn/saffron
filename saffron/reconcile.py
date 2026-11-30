"""Reconciling `tasks.state` against decisions made outside the ledger
(`DESIGN.md` §4.2.1, §6.1). PACKAGE's last word is `READY_FOR_REVIEW`, or
`MERGE_FAILED` where the push or the pull request could not be made; the ledger
learns what happened to the first of those only by asking GitHub.

`GhRunner` is duplicated a third time here, matching `scheduler.py` and
`phases/package.py` (both forbidden to import from here).

**The reader/writer asymmetry is the whole defect risk.** `scheduler._open_prs`
treats a failed `gh` as "nothing found", safe for a *refuser*. Here that
would be catastrophic — an untrustworthy answer read as "not merged" would
stamp `REJECTED` on a healthy branch — so every failure path below returns
`None`, and the caller counts it rather than acting on it.

**A live task is skipped by its state**, and that is not the whole of it. A
first run carries no `pr_url`, since `set_task_package` writes one only once
PACKAGE ends. A cell bound for PACKAGE leaves its row in flight, `REVIEWING`
or `REBUTTING`, until PACKAGE ends (backlog item b-dce9a4). `cli.main` takes
the home lock (`saffron/home_lock.py`) before `cell`, `batch`, `draft`,
`package` and `finish`. So a batch scan never runs beside a live row one of
them holds. `replay` takes no lock, since v1 deletes it.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import NamedTuple
from urllib.parse import urlsplit

from saffron.ledger import Ledger
from saffron.scheduler import STALE_PUSH_STATES

GhRunner = Callable[[list[str]], subprocess.CompletedProcess[str]]


def run_gh(argv: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, capture_output=True, text=True, check=False)


# Undecided states. A row in `MERGE_ONLY_STATES` is asked too, below, and moves only on a merge.
# `MERGED`/`REJECTED` stay out, so a row never moves backwards once gh errors on it.
PR_PENDING_STATES = frozenset({"READY_FOR_REVIEW", "APPROVED", "CHANGES_REQUESTED"})

# A merge is the one answer that moves a settled task in these states.
# PACKAGE, `saffron adopt`, and a stamped `ORPHANED` corpse each attach one.
MERGE_ONLY_STATES = (
    frozenset({"EXHAUSTED", "NOT_IMPLEMENTED", "ORPHANED"}) | STALE_PUSH_STATES
)

# §4.2.1: a corpse only at a batch scan's own premise (one batch runs at a
# time). Neither `queue` nor `reconcile` is a batch scan, so this is
# consulted only when a caller asserts that premise (`stamp_orphaned=True`).
# `ORPHANED` is in `scheduler.REQUEUE_STATES`, so stamping a live row hands
# it back out as resumable: a second cell on the same branch.
IN_FLIGHT_STATES = frozenset(
    {
        "DRAFT",
        "QUEUED",
        "DIAGNOSING",
        "IMPLEMENTING",
        "GATING",
        "REPAIRING",
        "REVIEWING",
        "REBUTTING",
    }
)

# What one `_next_state` outcome writes into, keyed off the state it produces.
_BUCKET = {
    "APPROVED": "approved",
    "MERGED": "merged",
    "REJECTED": "rejected",
    "CHANGES_REQUESTED": "changes_requested",
}


class HeadMoved(NamedTuple):
    """A pull request whose head is not the commit PACKAGE pushed. Review
    fixes or a restack moved it, and only a re-gate judges it (backlog
    item 97)."""

    task_id: int
    packaged: str
    head: str


class Regated(NamedTuple):
    """One task's re-gate, reported when it matches the head GitHub
    answered for the row (backlog item 97)."""

    task_id: int
    head: str
    new_failures: int


class Left(NamedTuple):
    """A `MERGED` answer whose base is not the default branch, and whose
    merge commit the default branch does not hold yet. The row stays as
    it was, and this names the base it merged into (b-72892c)."""

    task_id: int
    base: str


class MergeLanding(NamedTuple):
    """Whether a `MERGED` pull request's merge commit reached the default
    branch. `landed` is `None` when the answer cannot be trusted: a
    missing base, an unsplittable `pr_url`, an unresolved default branch,
    a missing merge commit on a non-default base, or an unreadable
    compare. The row then counts as unasked and moves nowhere (b-72892c)."""

    landed: bool | None
    base: str | None


@dataclass
class ReconcileResult:
    """What one call changed. Task ids, not bare counts, so an operator can
    trace exactly which row moved and why."""

    merged: list[int] = field(default_factory=list)
    rejected: list[int] = field(default_factory=list)
    changes_requested: list[int] = field(default_factory=list)
    approved: list[int] = field(default_factory=list)
    orphaned: list[int] = field(default_factory=list)
    # Pull requests `gh` gave no trustworthy answer about — missing,
    # unauthenticated, erroring, or an unparseable/wrong shape. Absence of an
    # answer is never recorded as "not merged"; the row is left exactly as it
    # was and its id recorded here.
    unasked: list[int] = field(default_factory=list)
    # A trustworthy `MERGED` answer whose merge commit the default branch
    # does not hold yet. Left exactly as it was, named with its base (b-72892c).
    left: list[Left] = field(default_factory=list)
    # The merge path writes a head onto the ledger at the merge below;
    # `head_moved` is reported only — the extra commits are not ours to judge.
    head_moved: list[HeadMoved] = field(default_factory=list)
    # A re-gate at the head GitHub answered this scan. Moves no state.
    regated: list[Regated] = field(default_factory=list)


def _pr_status(url: str, gh: GhRunner) -> dict | None:
    """One pull request's `state`, `reviewDecision`, `isDraft`,
    `headRefOid`, `baseRefName` and `mergeCommit`, or `None` on anything
    that keeps the answer from being trustworthy."""
    done = gh(
        [
            "gh",
            "pr",
            "view",
            url,
            "--json",
            "state,reviewDecision,isDraft,headRefOid,baseRefName,mergeCommit",
        ]
    )
    if done.returncode != 0:
        return None
    try:
        parsed = json.loads(done.stdout)
    except (json.JSONDecodeError, TypeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _repo_and_owner(pr_url: str) -> tuple[str, str] | None:
    """`(repo url, owner/repo)`, cut from a pull request url shaped
    `https://<host>/<owner>/<repo>/pull/<n>`. `None` when it cannot be
    split that way: no `/pull/` tail, no number after it, or no owner
    and repo before it. Never raises on an odd shape (b-72892c)."""
    if "/pull/" not in pr_url:
        return None
    repo_url, _, tail = pr_url.partition("/pull/")
    if not repo_url or not tail:
        return None
    parts = [p for p in urlsplit(repo_url).path.split("/") if p]
    if len(parts) < 2:
        return None
    return repo_url, f"{parts[-2]}/{parts[-1]}"


def _default_branch(repo_url: str, gh: GhRunner) -> str | None:
    """What `gh repo view <repo url> --json defaultBranchRef` names, or
    `None` on a failed call, an unparseable body, a wrong shape, or a null
    `defaultBranchRef` or name inside it."""
    done = gh(["gh", "repo", "view", repo_url, "--json", "defaultBranchRef"])
    if done.returncode != 0:
        return None
    try:
        parsed = json.loads(done.stdout)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(parsed, dict):
        return None
    ref = parsed.get("defaultBranchRef")
    if not isinstance(ref, dict):
        return None
    name = ref.get("name")
    return name if isinstance(name, str) and name else None


def _compare_holds(
    owner_repo: str, default: str, commit: str, gh: GhRunner
) -> bool | None:
    """Whether `default` holds `commit`, read from `gh api
    repos/<owner_repo>/compare/<default>...<commit> --jq .status`.
    `behind`/`identical` says yes, `ahead`/`diverged` says no, and a
    failed call or any other status says neither (b-72892c)."""
    done = gh(
        [
            "gh",
            "api",
            f"repos/{owner_repo}/compare/{default}...{commit}",
            "--jq",
            ".status",
        ]
    )
    if done.returncode != 0:
        return None
    status = done.stdout.strip()
    if status in ("behind", "identical"):
        return True
    if status in ("ahead", "diverged"):
        return False
    return None


def _merge_landing(
    pr_url: str,
    pr: dict,
    gh: GhRunner,
    *,
    default_branch_of: Callable[[str], str | None],
) -> MergeLanding:
    """Whether `pr`'s merge commit reached the default branch, named
    either way. A base equal to the default branch lands with no further
    call and no merge commit required (b-72892c)."""
    base = pr.get("baseRefName")
    if not isinstance(base, str) or not base:
        return MergeLanding(None, None)
    split = _repo_and_owner(pr_url)
    if split is None:
        return MergeLanding(None, None)
    repo_url, owner_repo = split
    default = default_branch_of(repo_url)
    if default is None:
        return MergeLanding(None, None)
    if base == default:
        return MergeLanding(True, base)
    merge_commit = pr.get("mergeCommit")
    commit = merge_commit.get("oid") if isinstance(merge_commit, dict) else None
    if not isinstance(commit, str) or not commit:
        return MergeLanding(None, base)
    holds = _compare_holds(owner_repo, default, commit, gh)
    return MergeLanding(holds, base)


def _default_branch_cache(gh: GhRunner) -> Callable[[str], str | None]:
    """A `default_branch_of` that asks `gh repo view` at most once per
    repo url across the calls it serves: one `reconcile()` scan, or one
    `merged_off_default_branch()` check (b-72892c)."""
    cache: dict[str, str | None] = {}

    def default_branch_of(repo_url: str) -> str | None:
        if repo_url not in cache:
            cache[repo_url] = _default_branch(repo_url, gh)
        return cache[repo_url]

    return default_branch_of


def merged_off_default_branch(carried_url: str, gh: GhRunner) -> str | None:
    """The base a carried pull request merged into, when it is reported
    `MERGED` and that base is not the default branch its merge commit
    reached. `None` for every other answer: open, closed, merged into the
    default branch, or one this module cannot trust. `saffron adopt`'s
    own refusal is unchanged there (b-72892c)."""
    pr = _pr_status(carried_url, gh)
    if pr is None or pr.get("state") != "MERGED":
        return None
    landing = _merge_landing(
        carried_url, pr, gh, default_branch_of=_default_branch_cache(gh)
    )
    if landing.landed is False and landing.base:
        return landing.base
    return None


def _next_state(pr: dict) -> str | None:
    """What a task should become given `pr`, or `None` to leave it exactly
    as it was. Five outcomes, and only five: merged, closed-unmerged,
    open-with-changes-requested, open and marked ready, open-undecided. Any
    other `reviewDecision` or unrecognised `state` is treated as the last.

    Marked ready is `APPROVED`: PACKAGE opens a draft, and GitHub refuses an
    author's own approval, so the operator's `gh pr ready` is the signal (item 52)."""
    state = pr.get("state")
    if state == "MERGED":
        return "MERGED"
    if state == "CLOSED":
        return "REJECTED"
    if state == "OPEN" and pr.get("reviewDecision") == "CHANGES_REQUESTED":
        return "CHANGES_REQUESTED"
    # `is False`, not falsy: an answer without the field says nothing about a draft.
    if state == "OPEN" and pr.get("isDraft") is False:
        return "APPROVED"
    return None


def reconcile(
    ledger: Ledger,
    repo_id: int,
    *,
    gh: GhRunner = run_gh,
    stamp_orphaned: bool = False,
    spec_id: str | None = None,
) -> ReconcileResult:
    """Bring one repo's `tasks.state` into line with what GitHub decided,
    and — only when `stamp_orphaned=True` asserts §4.2.1's batch-scan
    premise — stamp any corpse a dead scan left behind. Defaults to `False`,
    which is what `saffron queue` and `saffron reconcile` want; `saffron
    batch` is the one caller that passes `True`.

    `spec_id` narrows the rows read to one spec, matched exactly rather
    than by prefix. `None`, the default, reads every task in the repo, the
    shape every caller before `task._resolve_stacked_on` still wants."""
    result = ReconcileResult()
    rows = ledger.tasks_by_repo(repo_id)
    if spec_id is not None:
        rows = [row for row in rows if row["spec_id"] == spec_id]
    default_branch_of = _default_branch_cache(gh)

    for row in rows:
        state, pr_url = row["state"], row["pr_url"]
        # `EXHAUSTED`, `NOT_IMPLEMENTED`, `ORPHANED`, `REBUTTAL_UNJUDGED` and
        # `REVIEW_INCOMPLETE` are askable too, below, through `MERGE_ONLY_STATES`.
        if not pr_url or (
            state not in PR_PENDING_STATES and state not in MERGE_ONLY_STATES
        ):
            continue
        merged_head = row["merged_head_sha"]
        if merged_head:
            # GitHub already said this merged. b-3e0dbe reports, unmeasured
            # here, that gh fails once the branch is deleted.
            ledger.set_task_state(row["task_id"], "MERGED")
            result.merged.append(row["task_id"])
            continue
        pr = _pr_status(pr_url, gh)
        if pr is None:
            result.unasked.append(row["task_id"])
            continue
        # Before the state check, so a merge still reports a moved head.
        # A non-merged row in `MERGE_ONLY_STATES` is asked every scan, reporting each time.
        head, pushed = pr.get("headRefOid"), row["pushed_sha"]
        if isinstance(head, str) and head and pushed and head != pushed:
            result.head_moved.append(HeadMoved(row["task_id"], pushed, head))
        # Also before the state check, so the re-gate is reported whatever
        # the row becomes, including a merge or an approval.
        regate = ledger.regate(row["task_id"])
        if regate is not None and isinstance(head, str) and head == regate["head_sha"]:
            result.regated.append(Regated(row["task_id"], head, regate["new_failures"]))
        candidate = _next_state(pr)
        if candidate == "MERGED":
            landing = _merge_landing(
                pr_url, pr, gh, default_branch_of=default_branch_of
            )
            if landing.landed is None:
                result.unasked.append(row["task_id"])
                continue
            if landing.landed is False:
                assert landing.base is not None
                result.left.append(Left(row["task_id"], landing.base))
                continue
        # Merging is the only answer that moves a row in `MERGE_ONLY_STATES` (b-8e30bd, b-a7e5f3).
        new_state = (
            candidate
            if state not in MERGE_ONLY_STATES or candidate == "MERGED"
            else None
        )
        if new_state is None or new_state == state:
            continue
        # Bucket first: a state outside `_BUCKET` must not raise *after* the
        # row is written, which would abort the loop half-reconciled.
        bucket = _BUCKET.get(new_state)
        if bucket is None:
            continue
        if new_state == "MERGED" and isinstance(head, str) and head:
            ledger.record_merged_head(row["task_id"], head)
        ledger.set_task_state(row["task_id"], new_state)
        getattr(result, bucket).append(row["task_id"])

    if stamp_orphaned:
        for row in rows:
            if row["state"] in IN_FLIGHT_STATES:
                ledger.set_task_state(row["task_id"], "ORPHANED")
                result.orphaned.append(row["task_id"])

    return result
