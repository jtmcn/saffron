"""`saffron`: cell, batch, draft, next-id, mutant, queue, reconcile, regate,
review, adopt, package, finish, watch, fold, migrate, chains, serve, replay.
`ratify` and `gc` are still unbuilt (§4.2.1, §4.5)."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import signal
import subprocess
import tempfile
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from typing import cast

from saffron import (
    commit_review,
    draft,
    end_review,
    finish,
    follow_up,
    home_lock,
    mutants,
    preflight,
    qualify,
    regate,
    scheduler,
    spec_review,
)
from saffron.agents import context
from saffron.batch import (
    StackResume,
    StopReason,
    run_batch,
    run_stack_batch,
    writer_left,
)
from saffron.cell import runtime, worktree
from saffron.cell.session import (
    _SAFFRON_ROOT,
    TURN_TIMEOUT_S,
    CellOutcome,
    _default_emit,
    stop_on_rejected,
)
from saffron.cell.session import _SHA as _RESOLVED_SHA
from saffron.events import Event, EventLog, RecordAppend
from saffron.gates.baseline import NewFailure
from saffron.intake import RETIRED_DIRNAME, Spec, SpecError, load_spec
from saffron.ledger import Ledger
from saffron.phases import implement, review
from saffron.phases import package as package_phase
from saffron.reconcile import (
    ReconcileResult,
    Regated,
    merged_off_default_branch,
    reconcile,
)
from saffron.record.fold import UnreadableTask, fold
from saffron.record.migrate import migrate_and_push
from saffron.record.refs import RefsRecord
from saffron.record.routed import RoutedRecord
from saffron.replay import replay
from saffron.report.index import accept_rate_header, orphan_rows
from saffron.report.stack import write_stack_view
from saffron.repos import image as repo_image
from saffron.repos import mirror as git_mirror
from saffron.repos.policy import Policy, PolicyError, load_policy, parse_policy
from saffron.scheduler import (
    STALE_PUSH_STATES,
    Candidate,
    GhRunner,
    Refusal,
    _branch,
    build_queue,
    protected_touch_refusal,
    retirement_refusal,
    run_gh,
)
from saffron.spec_citations import CitationDefect, citation_defects, citations_held_at
from saffron.task import (
    Handoff,
    PinnedBase,
    Refused,
    ResolvedCeilings,
    package_ready_task,
    run_task,
    spec_ceilings,
)
from saffron.watch import UnknownTask, follow, follow_every_task, once

DEFAULT_HOME = Path.home() / ".saffron"

# Exit codes (§3.3): 0 reviewable, 1 the task did not make it, 2 infrastructure,
# 143 SIGTERM. A crash or setup failure takes 2 from `main`'s handler, never 1.
CELL_EXIT = {
    "READY_FOR_REVIEW": 0,
    # Already the default for an unnamed state; named because PACKAGE returns it
    # and it is the task's failure, not the operator's.
    "MERGE_FAILED": 1,
    # Also already the default, and named for the opposite reason: a proposal
    # is a task that stopped on purpose with something for the operator to
    # ratify, not one that failed. It takes 1 because there is no reviewable
    # diff, and saying so here keeps that a decision rather than a fallthrough.
    "SCOPE_REVIEW": 1,
    "PREFLIGHT_FAILED": 2,
    "GATE_ERROR": 2,
    # Neither the task's failure nor the operator's: retry after the window.
    "RATE_LIMITED": 2,
    # The provider served the plan turn's first call nothing: an
    # infrastructure failure, not the task's (b-031ac2).
    "PROVIDER_UNREACHABLE": 2,
}


def _record_events(out_dir: Path) -> Callable[[RecordAppend], None]:
    """The shared `Ledger`'s `events` sink (record design §8). Each
    `RecordAppend` lands in the `events.jsonl` of its own fact's task, the
    same per-task directory `run_task` and `EventLog` write every other
    event to."""

    def sink(event: RecordAppend) -> None:
        # `failed` goes unread here on purpose. The record already holds
        # the fact. A missing line is only for a reader of `events.jsonl`.
        EventLog(out_dir / event.spec_id).append(event)

    return sink


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="saffron")
    parser.add_argument(
        "--home",
        type=Path,
        default=DEFAULT_HOME,
        help="ledger, mirrors and batch tree (default: ~/.saffron)",
    )
    subcommands = parser.add_subparsers(dest="command", required=True)

    replay_parser = subcommands.add_parser(
        "replay", help="replay an already-merged pull request, agent-free"
    )
    replay_parser.add_argument("repo", type=Path)
    replay_parser.add_argument("pr", type=int)
    replay_parser.add_argument("--spec", type=Path, default=None)
    replay_parser.add_argument("--out", type=Path, default=None)
    replay_parser.add_argument("--timeout", type=float, default=900)

    cell_parser = subcommands.add_parser(
        "cell", help="run one spec in one cell, attended (v0.5)"
    )
    cell_parser.add_argument("spec", type=Path)
    cell_parser.add_argument("--repo", type=Path, default=Path.cwd())
    # `None`, not a number: an argparse default makes "not given" and "given
    # the default" the same value, which is how the spec's own ceilings came to
    # be parsed, validated and then discarded below.
    cell_parser.add_argument("--budget", type=float, default=None)
    cell_parser.add_argument("--max-attempts", type=int, default=None)
    cell_parser.add_argument("--max-turns", type=int, default=None)

    queue_parser = subcommands.add_parser(
        "queue", help="show what a batch would run tonight, agent-free"
    )
    queue_parser.add_argument("--repo", type=Path, default=Path.cwd())
    queue_parser.add_argument("--stack", action="store_true")

    batch_parser = subcommands.add_parser(
        "batch", help="run one repo's night, unattended (§4.2.1)"
    )
    batch_parser.add_argument("--repo", type=Path, default=Path.cwd())
    # Sized against the queue (§7.1's own recommendation), not against
    # capacity — this is not the per-task ceiling `saffron cell --budget`
    # overrides, it is the whole night's.
    batch_parser.add_argument("--budget", type=_night_budget, default=50.0)
    # `HH:MM`, resolved to its next occurrence by `_resolve_until` — a
    # duration would need no "which day" question at all, and a time of day
    # is the shape an operator actually types before going to bed.
    batch_parser.add_argument("--until", type=_clock_time, default=None)
    # A stack batch plans its order once, at batch start, and runs it into
    # one pull request stack (ADR 7, `DESIGN.md` §4.2.1).
    batch_parser.add_argument("--stack", action="store_true")
    # Needs `--stack`, refused below before the ledger opens (b-8a0c9a).
    batch_parser.add_argument("--defer-end-review", action="store_true")
    # Starts the order below its printed total (b-fe3488). Needs `--stack`,
    # refused below before the ledger opens, the same way as above.
    batch_parser.add_argument("--partial", action="store_true")

    draft_parser = subcommands.add_parser(
        "draft",
        help="run the spec chain over one item as a recorded task, attended, "
        "and write the spec into the working tree uncommitted (§3.4)",
    )
    draft_parser.add_argument("item", type=Path)
    draft_parser.add_argument("--repo", type=Path, default=Path.cwd())

    next_id_parser = subcommands.add_parser(
        "next-id",
        help="print the next free spec id for a checkout, reading its "
        "spec files and, when one exists, the home ledger",
    )
    next_id_parser.add_argument("--repo", type=Path, default=Path.cwd())

    mutant_parser = subcommands.add_parser(
        "mutant",
        help="write one spec's mutants onto refs/saffron/mutants and push "
        "them to origin, refusing what run_task would refuse (item 80)",
    )
    mutant_parser.add_argument(
        "spec_id", help="the spec id the mutants file belongs to"
    )
    mutant_parser.add_argument("--from", dest="from_file", type=Path, required=True)
    mutant_parser.add_argument("--repo", type=Path, default=Path.cwd())

    reconcile_parser = subcommands.add_parser(
        "reconcile",
        help="ask GitHub what happened to this repo's open pull requests",
    )
    reconcile_parser.add_argument("--repo", type=Path, default=Path.cwd())

    regate_parser = subcommands.add_parser(
        "regate",
        help="judge a task's pull request at its current head with the "
        "task's own gates, agent-free (backlog item 97)",
    )
    regate_parser.add_argument("task_id", type=int)
    regate_parser.add_argument("--repo", type=Path, default=Path.cwd())

    review_parser = subcommands.add_parser(
        "review",
        help="read a task's own review commits with the end review's two "
        "lenses, charged to the task, and write their findings "
        "(backlog item b-549012)",
    )
    review_parser.add_argument("task_id", type=int)
    review_parser.add_argument("--repo", type=Path, default=Path.cwd())

    adopt_parser = subcommands.add_parser(
        "adopt",
        help="name a by-hand pull request as one spec's newest task's own, "
        "re-gating EXHAUSTED/NOT_IMPLEMENTED/MERGE_FAILED/ORPHANED/"
        "REBUTTAL_UNJUDGED/REVIEW_INCOMPLETE toward READY_FOR_REVIEW, moving off "
        "a carried pull request merged off the default branch (b-619b7d, b-4377fa, b-72892c)",
    )
    adopt_parser.add_argument(
        "spec_id", help="the spec id whose newest task adopts the pull request"
    )
    adopt_parser.add_argument("pr", type=int)
    adopt_parser.add_argument("--repo", type=Path, default=Path.cwd())

    package_parser = subcommands.add_parser(
        "package",
        help="run PACKAGE alone on a READY_FOR_REVIEW task whose own "
        "PACKAGE raised, or an ORPHANED one whose cell went green, no "
        "agent and no cell but re-verification's own",
    )
    package_parser.add_argument(
        "spec_id", help="the spec id whose newest task PACKAGE runs against"
    )
    package_parser.add_argument("--repo", type=Path, default=Path.cwd())

    finish_parser = subcommands.add_parser(
        "finish",
        help="run a deferred stack batch's tail: its end review, "
        "follow-ups and finishing commit, read at each branch's own "
        "current head at origin. Pushes nothing itself, so push every "
        "review commit and restack first (b-8a0c9a)",
    )
    finish_parser.add_argument(
        "batch_id", type=int, help="the batch id --defer-end-review deferred"
    )
    finish_parser.add_argument("--repo", type=Path, default=Path.cwd())

    watch_parser = subcommands.add_parser(
        "watch", help="follow one task's event log, or every task's, agent-free"
    )
    watch_parser.add_argument(
        "task",
        nargs="?",
        default=None,
        help="the spec id whose task directory to read, omit to follow "
        "every task directory under the batch tree instead",
    )
    watch_parser.add_argument(
        "--all",
        action="store_true",
        help="keep every line, including the token counter and bare tool "
        "acknowledgements the default view drops",
    )
    watch_parser.add_argument(
        "--interval",
        type=_poll_interval,
        default=1.0,
        help="seconds to wait between polls of the log (default: 1.0)",
    )
    watch_parser.add_argument(
        "--no-follow",
        action="store_true",
        help="print what the log already holds and exit, rather than "
        "following it until interrupted",
    )
    watch_parser.add_argument(
        "--whole-log",
        action="store_true",
        help="render every task recorded in this spec's log, in order, "
        "rather than only the newest",
    )

    fold_parser = subcommands.add_parser(
        "fold", help="rebuild the ledger from the record on refs/saffron/*"
    )
    # Required, not `Path.cwd()`: facts live in the mirror, and a forgotten
    # flag would fold a working checkout with no task refs and print success.
    fold_parser.add_argument("--repo", type=Path, required=True)
    # Named, never defaulted to the home ledger: a rebuild is not a thing to
    # do to the live ledger by forgetting a flag.
    fold_parser.add_argument("--into", type=Path, required=True)
    fold_parser.add_argument(
        "--skip-unreadable",
        action="store_true",
        help="fold the tasks that can be read and skip the ones that cannot, "
        "rather than stopping on the first",
    )

    migrate_parser = subcommands.add_parser(
        "migrate",
        help="write a stored ledger's tasks into the record on "
        "refs/saffron/*, routed and pushed per repo",
    )
    # Required, no default: a ledger to migrate is never assumed, least of
    # all the home one `_migrate` runs before the rest of this function opens.
    migrate_parser.add_argument("--from", dest="from_path", type=Path, required=True)

    subcommands.add_parser(
        "chains",
        help="materialize the projection and compare Q4 with the checked walk "
        "over every merged task, once",
    )

    serve_parser = subcommands.add_parser(
        "serve", help="serve the run record's read-only pages (§6.2, ADR 9)"
    )
    serve_parser.add_argument("--port", type=int, default=8765)

    args = parser.parse_args(argv)
    if args.command == "watch" and args.task is None:
        if args.whole_log:
            watch_parser.error("--whole-log needs a spec id")
        if args.no_follow:
            watch_parser.error("--no-follow needs a spec id")
    if args.command == "batch" and args.defer_end_review and not args.stack:
        batch_parser.error("--defer-end-review needs --stack")
    if args.command == "batch" and args.partial and not args.stack:
        batch_parser.error("--partial needs --stack")
    out_dir_arg = getattr(args, "out", None)
    out_dir = out_dir_arg or (args.home / "batches" / "v0")

    if args.command == "fold":
        # Before the home ledger below, not after: `--into` names the ledger
        # to rebuild, and opening the home one would create what it protects.
        try:
            return _fold(args)
        except Exception as broke:
            print(f"saffron: {type(broke).__name__}: {broke}")
            return 2

    if args.command == "migrate":
        # Before the home ledger below: this command constructs no
        # `Ledger` of its own, and opening the home one would create it.
        try:
            return _migrate(args)
        except Exception as broke:
            print(f"saffron: {type(broke).__name__}: {broke}")
            return 2

    if args.command == "serve":
        # Before the home ledger below: its constructor creates the file
        # this command must report missing, not create.
        return _serve(args)

    if args.command == "next-id":
        # Before the home ledger below: a missing ledger file must stay
        # missing, and this command opens its own only when one is there.
        try:
            return _next_id(args)
        except Exception as broke:
            print(f"saffron: {type(broke).__name__}: {broke}")
            return 2

    if args.command == "mutant":
        # Before the home ledger below: the ref is the only state this
        # command touches, and it opens no `Ledger` at all.
        try:
            return _mutant(args)
        except (mutants.MutantWriteRefused, SpecError) as refused:
            print(f"saffron: {refused}")
            return 1
        except Exception as broke:
            print(f"saffron: {type(broke).__name__}: {broke}")
            return 2

    # Named here, not inline, so the `finally` below can push what it
    # kept. The lambda reads `ledger` only once a write appends.
    record = RoutedRecord(lambda key: ledger.record_home(key))
    ledger = Ledger(
        args.home / "ledger.db", record=record, events=_record_events(out_dir)
    )
    try:
        if args.command == "cell":
            return _locked_dispatch(
                args, lambda: _cell_guarding_sigterm(args, ledger, out_dir)
            )

        if args.command == "batch":
            return _locked_dispatch(
                args, lambda: _guarding_sigterm(lambda: _batch(args, ledger, out_dir))
            )

        if args.command == "draft":
            return _locked_dispatch(args, lambda: _draft(args, ledger, out_dir))

        if args.command == "queue":
            return _queue(args, ledger)

        if args.command == "reconcile":
            return _reconcile(args, ledger)

        if args.command == "regate":
            return _guarding_sigterm(lambda: _regate(args, ledger, out_dir))

        if args.command == "review":
            return _guarding_sigterm(lambda: _review(args, ledger, out_dir))

        if args.command == "adopt":
            return _guarding_sigterm(lambda: _adopt(args, ledger, out_dir))

        if args.command == "package":
            return _locked_dispatch(args, lambda: _package(args, ledger, out_dir))

        if args.command == "finish":
            return _locked_dispatch(
                args, lambda: _guarding_sigterm(lambda: _finish(args, ledger, out_dir))
            )

        if args.command == "watch":
            return _watch(args, out_dir)

        if args.command == "chains":
            return _chains(args, ledger, out_dir)

        line = replay(
            args.repo,
            args.pr,
            ledger=ledger,
            out_dir=out_dir,
            mirrors_dir=args.home / "mirrors",
            spec_path=args.spec,
            timeout_s=args.timeout,
        )
    except Exception as broke:
        # Every one of them, not a named few: an OSError, a sqlite3.Error or a
        # pydantic failure from an SDK shape change is as much an infrastructure
        # abort as a CellRuntimeError, and exiting 1 with a traceback says "the
        # task did not make it" about a task that never got to run. The
        # exception path in `run_one_cell` has already closed the run ABORTED.
        print(f"saffron: {type(broke).__name__}: {broke}")
        return 2
    finally:
        # Nested, so a second Ctrl-C while this loop is still pushing still
        # closes the ledger rather than leaving it open.
        try:
            for key, refused in record.push_unpushed():
                text = " ".join(str(refused).split())
                print(
                    f"saffron: push refused for {key}: {type(refused).__name__}: {text}"
                )
        finally:
            ledger.close()

    print(
        f"{line.repo:<14} {line.spec_id:<10} {line.state:<18} "
        f"+{line.added}/−{line.removed}  {line.note}"
    )
    print(f"→ {out_dir / line.spec_id / 'pr_body.md'}")
    print(f"→ {out_dir / 'index.html'}")
    return 0


def _ceilings(args: argparse.Namespace, spec: Spec) -> ResolvedCeilings:
    """What bounds this run, and where each bound came from.

    The flag wins when it is given; the spec governs otherwise. Both are real
    inputs — the flag is how an operator overrides a spec they are re-running,
    and the spec is how the author states what the task should cost.

    Three labels, not two. Calling a model default "spec" sends the operator
    to grep a spec file for a line that is not in it — the same
    not-given-is-given-the-default conflation this function exists to end,
    moved from argparse to pydantic. `task.spec_ceilings` owns the two that
    do not involve a flag, so the unattended path draws the same distinction
    without an `argparse.Namespace` it has no use for.

    Renders nothing: the line is `events.Ceilings` and `run_task` emits it, so
    the attended and unattended paths cannot say different things about the
    same three numbers.
    """
    declared = spec_ceilings(spec)
    return ResolvedCeilings(
        budget_usd=args.budget if args.budget is not None else declared.budget_usd,
        max_attempts=(
            args.max_attempts
            if args.max_attempts is not None
            else declared.max_attempts
        ),
        max_turns=(
            args.max_turns if args.max_turns is not None else declared.max_turns
        ),
        budget_source="flag" if args.budget is not None else declared.budget_source,
        attempts_source=(
            "flag" if args.max_attempts is not None else declared.attempts_source
        ),
        turns_source="flag" if args.max_turns is not None else declared.turns_source,
    )


def _protected_paths(exported: Path, unread: list[str] | None = None) -> list[str]:
    """`policy.protected` at an already-exported `.saffron` root.

    Best effort about the *value* — a `policy.yaml` that does not parse is a
    broken repo, and diagnosing one is preflight's job, not this cheap early
    read's — but never silent about the *absence*. `_open_prs` is the
    precedent for the shape and `_guarded_gh` is the precedent for this half:
    a scan whose refusals never ran must not print what a scan that ran them
    and found nothing prints (§5.4). The reason is appended to `unread` when
    the caller passes a list to collect it.
    """
    if not (exported / ".saffron" / "policy.yaml").is_file():
        # A repo that declares no policy declares no protected paths, which is
        # the ordinary case for every repo not yet onboarded (§5.6). Absent is
        # a different fact from unreadable and must not print a note.
        return []
    try:
        policy, _policy_sha = load_policy(exported)
    except PolicyError as broke:
        if unread is not None:
            unread.append(str(broke))
        return []
    return policy.protected


def _protected_paths_at(
    mirror: Path, base_sha: str, scratch: Path, unread: list[str] | None = None
) -> list[str]:
    """`_protected_paths`, but for a caller (`_run_cell`) that has not
    exported `.saffron` yet. A `base_sha` this repo has not onboarded — no
    `.saffron` at all — is the same best-effort case: `session.py`'s own
    `export_saffron_dir` call, deeper in preflight, is still there to say so
    properly once a cell actually starts.

    Nothing is collected in this handler, and that is the point: `git archive`
    fails on an unmatched pathspec, so every repo without a `.saffron` at
    `base_sha` reaches it. Reporting that as an unreadable policy is the
    absence-as-unreadability defect `_protected_paths` exists to avoid, one
    function up. A genuinely broken mirror is not lost with it: `session.py`
    calls `export_saffron_dir` unguarded during preflight, *before* the image
    build and before any container exists, so it raises to `main`'s handler
    and exits `2` having spent nothing. (A missing `git` binary raises
    `OSError`, not `GitError`, and never reached this handler at all.)"""
    try:
        exported = git_mirror.export_saffron_dir(mirror, base_sha, scratch)
    except git_mirror.GitError:
        return []
    return _protected_paths(exported, unread)


def _retirement_markers_at(mirror: Path, base_sha: str) -> list[tuple[str, str]]:
    """`git_mirror.retirement_markers`, best-effort the same way
    `_protected_paths_at` is: a mirror this cheap pre-cell read cannot
    actually grep (no such tree, no such mirror) answers `[]` rather than
    aborting a run this check exists to save money on, not gate."""
    try:
        return git_mirror.retirement_markers(mirror, base_sha)
    except git_mirror.GitError:
        return []


def _run_git(mirror: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return git_mirror._run(["git", "-C", str(mirror), *args])


def _own_commit(pinned: PinnedBase, path: str) -> str:
    """The commit that last changed `path` in `pinned.base_sha`'s history
    (`SA-0321`): where a queued spec was written and reviewed, and so
    where its citations were read against the tree."""
    result = _run_git(
        pinned.mirror, "log", "-1", "--format=%H", pinned.base_sha, "--", path
    )
    if result.returncode != 0:
        raise git_mirror.GitError(
            f"git log {pinned.base_sha} -- {path}: {result.stderr.strip()}"
        )
    return result.stdout.strip()


def _pushed_landed(mirror: Path, base_sha: str, pushed_sha: str) -> bool:
    """Whether `pushed_sha` reached `base_sha` in `mirror` (`SA-0131`).

    `rev-parse --verify --quiet` checks existence first, since `merge-base
    --is-ancestor` alone exits 128 for both a missing commit and an
    unreadable mirror. Ancestry is then decided against `base_sha`, never
    `mirror`'s own `HEAD` or default branch ref, which can sit on either
    side of a pin. Any other exit raises `git_mirror.GitError`, propagated
    rather than swallowed the way `_retirement_markers_at` swallows it.
    """
    verify = _run_git(
        mirror, "rev-parse", "--verify", "--quiet", f"{pushed_sha}^{{commit}}"
    )
    if verify.returncode == 1:
        return False
    if verify.returncode != 0:
        raise git_mirror.GitError(
            f"git rev-parse --verify {pushed_sha}: {verify.stderr.strip()}"
        )
    ancestor = _run_git(mirror, "merge-base", "--is-ancestor", pushed_sha, base_sha)
    if ancestor.returncode == 0:
        return True
    if ancestor.returncode == 1:
        return False
    raise git_mirror.GitError(
        f"git merge-base {pushed_sha}..{base_sha}: {ancestor.stderr.strip()}"
    )


def _locked_dispatch(args: argparse.Namespace, run: Callable[[], int]) -> int:
    """Run a command that holds an in-flight row under the home lock
    (`saffron/home_lock.py`): `cell`, `batch`, `draft`, `package` or `finish`.

    A lock already held refuses at once, with one line naming the
    holder's pid and command. It exits `2`, as a setup failure does.
    Only SIGTERM's teardown exits `143`.

    Nothing in `run` executes, so the refused command starts no work and
    writes nothing to the ledger.
    """
    try:
        with home_lock.lock(args.home, f"saffron {args.command}"):
            return run()
    except home_lock.HomeLocked as locked:
        print(f"saffron: {locked}")
        return 2


def _guarding_sigterm(run: Callable[[], int]) -> int:
    """`run`, with SIGTERM made to unwind it the way Ctrl-C does.

    `Popen.__exit__` skips its wait on the child only for that exact class,
    so the handler raises it. It then ignores SIGTERM, so a second one cannot
    cut teardown short.
    """
    sigtermed = False

    def _on_sigterm(_signum: int, _frame: object) -> None:
        nonlocal sigtermed
        sigtermed = True
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        raise KeyboardInterrupt

    previous = signal.signal(signal.SIGTERM, _on_sigterm)
    try:
        return run()
    except KeyboardInterrupt:
        if sigtermed:
            return 143
        raise
    finally:
        signal.signal(signal.SIGTERM, previous)


def _cell_guarding_sigterm(
    args: argparse.Namespace, ledger: Ledger, out_dir: Path
) -> int:
    """`_run_cell`, wrapped by `_guarding_sigterm`."""
    return _guarding_sigterm(lambda: _run_cell(args, ledger, out_dir))


def _run_cell(args: argparse.Namespace, ledger: Ledger, out_dir: Path) -> int:
    # Checked before the image build, not at the cell door: `session` forwards
    # this only if it is set, so a missing one reached the agent as "Not logged
    # in" after a full preflight had already been paid for.
    if not os.environ.get("CLAUDE_CODE_OAUTH_TOKEN", "").strip():
        raise RuntimeError(
            "CLAUDE_CODE_OAUTH_TOKEN is unset; the agent cannot authenticate "
            "(`claude setup-token`)"
        )

    repo = args.repo.resolve()
    spec, spec_sha = load_spec(args.spec)

    digest = hashlib.sha256(str(repo).encode()).hexdigest()[:12]
    # `preflight.prepare_mirror`: the mirror fetch, the non-forge origin
    # refusal (read for its refusal, not its value — `package` needs the slug
    # and only reaches it after the budget is spent, §5.1) and the
    # default-branch pin (the remote's head, not the invoking checkout's,
    # §5.7) — hoisted so a batch can pay for them once per run (§4.2.1),
    # while a single `saffron cell` still pays for them here, per task.
    mirror, url, base_sha = preflight.prepare_mirror(
        repo, args.home / "mirrors" / f"{repo.name}-{digest}.git"
    )
    # The same string `resolve_repo_id`'s own callers already have in hand —
    # this repo's own ledger holds the SSH form (`git@github.com:...`), not
    # the https one, so whatever `real_remote` returned above is the form to
    # read it back with. `None` for a repo the ledger has never seen, which
    # `_resolve_stacked_on` treats as nothing to stack on.
    repo_id = ledger.resolve_repo_id(url)

    # Read before an image is built or a container is started, from `base_sha`
    # — never `repo`, the working copy (item 13, item 15 are both that
    # mistake) — so a spec whose own `touches` collide with `policy.yaml`'s
    # `protected` list is refused for the price of a `git archive`, not a
    # cell, a turn and $0.82 (`SA-0021`, measured, backlog item 28).
    # No task row exists yet, so nothing is left in an in-flight state.
    policy_unread: list[str] = []
    with tempfile.TemporaryDirectory() as scratch:
        protected = _protected_paths_at(
            mirror, base_sha, Path(scratch) / "at-base", policy_unread
        )
    if policy_unread:
        # This is the path that spends: an image build and a preflight suite
        # follow. A check that did not run must say so before the money, which
        # is the whole argument for running it here at all.
        _print_skipped(
            "policy.yaml at this base_sha could not be read",
            "this spec was not checked against the protected list",
        )
    collision = protected_touch_refusal(spec.touches, protected, spec.forbidden)
    if collision is not None:
        print(f"{spec.id:<10} refused  {collision}")
        return 1

    # Same cheap-before-a-cell shape, one check later: a `saffron:retired-by`
    # marker this spec's own `touches` cannot reach (`SA-0027`, backlog
    # item 35) is a `git grep` against the mirror, not a plan checkpoint an
    # agent has to talk its way out of.
    markers = _retirement_markers_at(mirror, base_sha)
    retirement = retirement_refusal(spec, markers)
    if retirement is not None:
        print(f"{spec.id:<10} refused  {retirement}")
        return 1

    # `retired_first` is the operator's own precondition (b-e7898b), read from
    # `done/` at this base, never the working copy. A spec with none skips this.
    if spec.retired_first:
        with tempfile.TemporaryDirectory() as scratch:
            try:
                exported = git_mirror.export_saffron_dir(
                    mirror, base_sha, Path(scratch) / "retired-first"
                )
            except git_mirror.GitError as broke:
                # Its two causes look alike here too (`_protected_paths_at`),
                # so this names only the read that failed, never "not retired".
                print(
                    f"{spec.id:<10} .saffron/specs/{RETIRED_DIRNAME}/ "
                    f"at {base_sha} could not be read, so retired_first could "
                    f"not be checked: {broke}"
                )
                return 2
            retired, retired_failures = scheduler._retired_ids(
                exported / ".saffron" / "specs"
            )
        not_shipped = scheduler.retired_first_refusal(
            spec, retired, len(retired_failures)
        )
        if not_shipped is not None:
            print(f"{spec.id:<10} refused  {not_shipped}")
            return 1

    # Recorded, not merely applied: three ceilings govern a run and only one of
    # them appears in the exit. SA-0005 was stopped by the turn ceiling with
    # more than half its budget left, and nothing on the way in had said what
    # any of the three were. `run_task` emits it, so the unattended path — the
    # one whose stdout is the night's only record — says it too.
    ceilings = _ceilings(args, spec)

    # No scan reconciles ahead of one attended cell. Guarded so a `gh` that
    # cannot start reads as unasked, which the resolver's own line reports.
    gh_failures: list[str] = []
    outcome = run_task(
        spec,
        spec_sha,
        ceilings=ceilings,
        base=PinnedBase(mirror=mirror, url=url, base_sha=base_sha),
        repo_id=repo_id,
        repo=repo,
        ledger=ledger,
        out_dir=out_dir,
        token=os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"),
        gh=_guarded_gh(gh_failures),
    )
    if isinstance(outcome, Refused):
        # `run_task` already printed the refused line, and no task exists
        # for this to add anything more about.
        return 1
    # 1 on purpose: "did not make it" is true of a state nobody classified (item 52).
    return CELL_EXIT.get(outcome.state, 1)


def _batch_runner(
    *,
    pinned: PinnedBase,
    repo_id: Callable[[], int | None],
    repo: Path,
    ledger: Ledger,
    out_dir: Path,
) -> Callable[[Candidate], CellOutcome | Refused]:
    """What turns a candidate into a cell (`run_batch`'s own phrase for the
    callable it takes with no default) — the adapter, and only the adapter:
    `task.run_task` is the driver both this and `_run_cell` go through, so
    the two paths can no longer drift the way they did when each built a
    `CellSpec` of its own.

    Two things differ from the attended path, and only two. The spec comes
    from a candidate the scan already resolved, not a path an operator
    typed — `pinned` is the night's own, shared by every scan. And the
    ceilings come off the spec's own fields: a batch has no per-task flag, so
    there is nothing for `_ceilings` to arbitrate. `repo_id` is read per
    task: on a repo's first night it starts `None`, and a child must stack
    against the row its parent's task minted.
    """

    def run(candidate: Candidate) -> CellOutcome | Refused:
        spec = candidate.spec
        # No flag can reach a batch's task, so the spec's own fields are the
        # whole arbitration — `_ceilings`' other half.
        ceilings = spec_ceilings(spec)
        return run_task(
            spec,
            candidate.spec_sha,
            ceilings=ceilings,
            base=pinned,
            repo_id=repo_id(),
            repo=repo,
            ledger=ledger,
            out_dir=out_dir,
            token=os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"),
        )

    return run


def _seed_branch(
    predecessor: Candidate | None, stack_base: scheduler.StackBase | None
) -> str | None:
    """The branch a cell with no predecessor yet seeds on (ADR 7): the
    predecessor's own branch, else the stack base's, else `None` for the
    pinned `base_sha`. A predecessor always
    outranks the stack base. A later layer is cut from the batch's own
    chain, never from the pull request the whole order stacks on."""
    if predecessor is not None:
        return _branch(predecessor.spec.id)
    if stack_base is not None:
        return stack_base.branch
    return None


def _stack_head(
    pinned: PinnedBase,
    layer: Candidate | None,
    stack_base: scheduler.StackBase | None,
) -> str:
    """The commit a stack spec session seeds its cell at: a layer's branch
    fetched fresh, else the stack base's, else the pinned `base_sha`
    (`_seed_branch`). `_stack_review`, `_stack_revise` and `_stack_cite`
    all read it here, so the resolution exists once."""
    branch = _seed_branch(layer, stack_base)
    if branch is None:
        return pinned.base_sha
    return package_phase.fetch_parent_branch(pinned.mirror, pinned.url, branch)


def _heads_key(candidate: Candidate, layer: Candidate | None) -> tuple[str, str | None]:
    """The key `_stack_cite` stores a commit under and `_stack_review` pops."""
    return (candidate.spec.id, layer.spec.id if layer is not None else None)


def _queued_spec_text(pinned: PinnedBase, candidate: Candidate) -> str:
    """The queued spec file at the pinned base (ADR 7), read before any fetch
    or cell: a spec with no revision yet has no other text."""
    path = f".saffron/specs/{candidate.path.name}"
    queued = git_mirror.file_at(pinned.mirror, pinned.base_sha, path)
    if queued is None:
        raise ValueError(f"{path} not found at {pinned.base_sha}")
    return queued


def _stack_base_alive(pinned: PinnedBase) -> Callable[[str], bool]:
    """`run_stack_batch`'s `stack_base_alive` (ADR 7).

    Whether `branch` is still on the remote, read fresh with `remote_sha`,
    against the pinned base's own mirror and url. An unreachable remote's
    `PackageError` is let through uncaught, the same raise `_drive` already
    counts as an abort."""

    def alive(branch: str) -> bool:
        return package_phase.remote_sha(pinned.url, branch, cwd=pinned.mirror) != ""

    return alive


def _stack_runner(
    *,
    pinned: PinnedBase,
    repo_id: Callable[[], int | None],
    repo: Path,
    ledger: Ledger,
    out_dir: Path,
    stack_base: scheduler.StackBase | None = None,
) -> Callable[[Candidate, Candidate | None], CellOutcome | Refused]:
    """`run_stack_batch`'s adapter. Given a predecessor, it fetches that
    task's branch fresh into the mirror and hands `run_task` a `Handoff`
    built from the fetch, never from `_resolve_stacked_on`. With no
    predecessor, it fetches the stack base's own branch instead, when this
    batch has one (`_seed_branch`). A branch the origin no longer has raises
    `package_phase.ParentGone`, and this never catches it: an unstacked cell
    is not this function's call to make. It hands `run_task` the candidate's
    own `task_id`, never the predecessor's, so a review's task is the one
    this cell runs on."""

    def run(
        candidate: Candidate, predecessor: Candidate | None
    ) -> CellOutcome | Refused:
        spec = candidate.spec
        branch = _seed_branch(predecessor, stack_base)
        if branch is None:
            handoff = Handoff(stacked_on=None, target_branch=None)
        else:
            head = package_phase.fetch_parent_branch(pinned.mirror, pinned.url, branch)
            handoff = Handoff(stacked_on=head, target_branch=branch)
        ceilings = spec_ceilings(spec)
        return run_task(
            spec,
            candidate.spec_sha,
            ceilings=ceilings,
            base=pinned,
            repo_id=repo_id(),
            repo=repo,
            ledger=ledger,
            out_dir=out_dir,
            token=os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"),
            handoff=handoff,
            task_id=candidate.task_id,
        )

    return run


_STACK_END_REVIEW_WRITTEN_LENSES = "SELECT lens FROM end_reviews WHERE task_key = ?"


def _end_review_error_reviews(
    ledger: Ledger, batch_key: str, message: str
) -> end_review.StackReview:
    """Every lens of every layer in `batch_key`, filed `error` at cost 0.

    A lens with a row already skips the write, since a second row for one
    lens raises on the primary key. A layer that already held rows says so
    in every review this returns for it. A write that raises stops every
    later write, prints a line naming both raises, and still returns an
    error review for what is left.
    """
    rows = ledger._db.execute(end_review._BATCH_LAYERS, (batch_key,)).fetchall()
    write_failed = False
    layers: list[end_review.LayerReview] = []
    for row in rows:
        task_key, task_id = row["task_key"], row["task_id"]
        written = {
            r["lens"]
            for r in ledger._db.execute(
                _STACK_END_REVIEW_WRITTEN_LENSES, (task_key,)
            ).fetchall()
        }
        own = written & end_review.END_LENSES.keys()
        note = ", this layer's rows were written first" if own else ""
        lens_error = f"{message}{note}"
        reviews: list[review.LensReview] = []
        for lens in end_review.END_LENSES:
            if not write_failed and lens not in written:
                try:
                    ledger.record_end_review(
                        task_id,
                        lens=lens,
                        status="error",
                        cost_usd=0.0,
                        error=lens_error,
                    )
                except Exception as write_exc:
                    print(f"end review: {message}, then recording failed: {write_exc}")
                    write_failed = True
            reviews.append(review.LensReview(lens, cost_usd=0.0, error=lens_error))
        layers.append(end_review.LayerReview(task_key, reviews))
    return end_review.StackReview(join=None, layers=layers, fields={})


def _stack_end_review(
    *, pinned: PinnedBase, repo: Path, ledger: Ledger, out_dir: Path
) -> Callable[[str, float, Mapping[str, Spec]], object]:
    """`run_stack_batch`'s `end_review` callable: one export per batch key,
    and a fresh critic cell per layer and for the join.

    Every read below, and the review itself, run inside one guard. A raise
    from any of them is recorded as an `error` for every lens of every
    layer, through `_end_review_error_reviews`. That keeps the raise from
    reaching `run_stack_batch`, whose row stays open until the follow-ups end.
    """

    def run(batch_key: str, reserve_usd: float, specs: Mapping[str, Spec]) -> object:
        try:
            exported = git_mirror.export_saffron_dir(
                pinned.mirror, pinned.base_sha, out_dir / "end-review" / batch_key
            )
            policy, _ = load_policy(exported)
            claude_md = git_mirror.file_at(pinned.mirror, pinned.base_sha, "CLAUDE.md")
            context_md = (_SAFFRON_ROOT / "CONTEXT.md").read_text()
            agent = stop_on_rejected(
                partial(
                    implement.run_agent,
                    timeout_s=TURN_TIMEOUT_S,
                    spec_id=f"end-review-{batch_key}",
                )
            )
            open_cell = partial(
                end_review.layer_cell,
                repo=repo,
                mirror=pinned.mirror,
                gates_dir=exported,
                thread_env=policy.thread_env,
            )
            # Built fresh per call, so each end review starts with an empty
            # cache rather than an earlier one's stale branch head.
            resolve = end_review.branch_heads(pinned.mirror, pinned.url)
            return end_review.run_end_review(
                ledger,
                batch_key,
                reserve_usd,
                specs,
                mirror=pinned.mirror,
                open_cell=open_cell,
                context_md=context_md,
                claude_md=claude_md,
                prompts_dir=context.PROMPTS_DIR,
                max_turns=end_review.LENS_MAX_TURNS,
                budget_usd=end_review.LENS_BUDGET_USD,
                agent=agent,
                resolve=resolve,
                emit=_spec_session_emit(out_dir / f"{batch_key}.end-review"),
            )
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"
            print(f"end review: {message}")
            return _end_review_error_reviews(ledger, batch_key, message)

    return run


def _keeping_graded_heads(
    inner: Callable[[str, float, Mapping[str, Spec]], object],
    heads: dict[str, str],
) -> Callable[[str, float, Mapping[str, Spec]], object]:
    """Wraps an `end_review` callable so `heads` holds every graded layer's
    own head once it returns (`SA-0306`, `DESIGN.md` §5.7).

    Calls `inner`, and when its result is a `StackReview`, copies
    `{task_key: fields.head}` for each of its own `fields` entries into
    `heads`. Copies nothing from any other result, and returns `inner`'s
    result unchanged either way.
    """

    def run(batch_key: str, reserve_usd: float, specs: Mapping[str, Spec]) -> object:
        result = inner(batch_key, reserve_usd, specs)
        if isinstance(result, end_review.StackReview):
            for task_key, fields in result.fields.items():
                heads[task_key] = fields.head
        return result

    return run


# What `saffron finish` reads to run a deferred batch's end review (SA-0305).
DEFERRED_NAME = "deferred.json"


def _stack_deferred_end_review(
    *, pinned: PinnedBase, repo: Path, out_dir: Path, writer_usd: float
) -> Callable[[str, float, Mapping[str, Spec]], object]:
    """`run_stack_batch`'s `end_review` callable under `--defer-end-review`
    (backlog item b-8a0c9a). Opens no cell and reviews nothing.

    Writes `deferred.json` into `finish/<batch key>/` under the batch
    tree, the directory `_stack_finish` writes `findings.json` into, then
    prints the `saffron finish` command that reads it. A raise writing the
    file is printed and swallowed, as `_stack_end_review` swallows its own.
    """

    def run(batch_key: str, reserve_usd: float, specs: Mapping[str, Spec]) -> object:
        dest_dir = out_dir / "finish" / batch_key
        dest = dest_dir / DEFERRED_NAME
        try:
            dest_dir.mkdir(parents=True, exist_ok=True)
            payload = {
                "batch_id": int(batch_key),
                "reserve_usd": reserve_usd,
                "writer_usd": writer_usd,
                "base_sha": pinned.base_sha,
                "url": pinned.url,
                "mirror": str(pinned.mirror),
                "repo": str(repo),
                "specs": {
                    spec_id: spec.model_dump(mode="json", exclude_unset=True)
                    for spec_id, spec in specs.items()
                },
            }
            dest.write_text(json.dumps(payload))
        except Exception as exc:
            print(
                f"end review: not deferred, {DEFERRED_NAME} unwritten, "
                f"{type(exc).__name__}: {exc}"
            )
            return None
        print(
            f"end review: deferred, reserve ${reserve_usd:.2f} held, "
            f"run saffron finish {batch_key} --repo {repo}"
        )
        return None

    return run


def _finish_verify(
    *,
    pinned: PinnedBase,
    repo: Path,
    gates_dir: Path,
    only: Collection[str] | None = None,
    verify_dest: Path | None = None,
) -> Callable[[str, str], tuple[NewFailure, ...]]:
    """The `verify` callable `finish.publish_finish` and `finish.judge_draft`
    share, returning each new failure rather than a bare count.

    Exports `.saffron/` from the pinned mirror at the pinned base, builds
    the finishing suite, and runs `package_phase.reverify` in the repo's
    own cell image. `only`, when given, narrows the declared `gates` to
    those names first (`_draft_faults`, SA-0353), though core gates always
    run. `verify_dest`, when given, also records the comparison through
    `finish.write_verify_comparison` (`SA-0368`)."""

    def verify(sha: str, base: str) -> tuple[NewFailure, ...]:
        git_mirror.export_saffron_dir(pinned.mirror, pinned.base_sha, gates_dir)
        policy, _policy_sha = load_policy(gates_dir)
        if only is not None:
            policy = policy.model_copy(
                update={"gates": {name: policy.gates[name] for name in only}}
            )
        spec, finishing_policy = finish.finish_suite(policy)
        comparison = package_phase.reverify(
            mirror=pinned.mirror,
            packaged_sha=sha,
            new_base_sha=base,
            policy=finishing_policy,
            gates_dir=gates_dir,
            image=repo_image.cell_tag(repo),
            spec=spec,
        )
        if verify_dest is not None:
            finish.write_verify_comparison(
                comparison, sha=sha, base=base, mirror=pinned.mirror, dest=verify_dest
            )
        return comparison.new_failures

    return verify


def _draft_faults(
    *,
    pinned: PinnedBase,
    repo: Path,
    policy: Policy,
    head: str,
    workdir: Path,
    path: str | None,
) -> Callable[[str], spec_review.DraftFaults]:
    """A writer session's own `faults` (SA-0353): `spec_review.draft_faults`
    bound to `path` and `emit=print`, with a `judge` for the policy's own
    `form: true` gates, judged atop `head` through `finish.judge_draft`.

    A policy declaring no form gate passes no `judge` at all, so a parsing
    draft gets no fault line from here. The core gates still run either
    way: they sit outside `policy.gates`, which `only` alone narrows.
    """
    form_gates = [name for name, decl in policy.gates.items() if decl.form]
    if not form_gates:
        return partial(spec_review.draft_faults, path=path, judge=None, emit=print)

    verify = _finish_verify(
        pinned=pinned, repo=repo, gates_dir=workdir / "gates", only=form_gates
    )

    def judge(judged_path: str, text: str) -> Sequence[str]:
        return finish.judge_draft(
            pinned.mirror,
            head,
            judged_path,
            text,
            workdir=workdir / "tree",
            verify=verify,
        )

    return partial(spec_review.draft_faults, path=path, judge=judge, emit=print)


# Printed once, in place of a link, on every path that reported no push.
_NOTHING_LINKED = "linked nothing, no line reported a push"


def _finish_gh(slug: str, repo: Path) -> package_phase.GhRunner:
    """`gh`, bound to `repo`'s directory and `slug`'s `GH_REPO` (ADR 7).

    gh-stack names the repository from the working directory's git remote
    and takes no `--repo` flag, and `--repo` can name any path, so `cwd` is
    `repo`. Outside a checkout it exits 4 unless `GH_REPO` is set (measured,
    gh-stack 0.1.1), so `GH_REPO` is `slug`.
    Turns a `gh` that cannot start into exit 127, like `_guarded_gh`.
    """

    def gh(argv: list[str]) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                argv,
                capture_output=True,
                text=True,
                check=False,
                cwd=repo,
                env={**os.environ, "GH_REPO": slug},
            )
        except OSError as exc:
            return subprocess.CompletedProcess(argv, 127, "", str(exc))

    return gh


def _stack_finish(
    *,
    pinned: PinnedBase,
    ledger: Ledger,
    out_dir: Path,
    pooled: Sequence[follow_up.Pooled],
    repo: Path,
    heads: Mapping[str, str],
) -> Callable[[int, list[int]], object]:
    """`run_stack_batch`'s `finish` callable (ADR 7). Reads `heads` on each
    call and hands it to all three calls below. Writes `findings.json`,
    with the same `pooled` `_stack_follow_ups` filled, in its own `try`
    guarding `Exception`. A `GitError` or `ValueError` from
    `finish.commit_finish` is printed and swallowed too. Any other raise
    reaches `main`. A real commit is judged and pushed through
    `finish.publish_finish`, in its own `try` guarding `Exception`, since
    a push can come before a raise. A line reporting a push leads to
    `finish.link_stack`, else nothing is linked.
    """

    def run_finish(batch_id: int, unrun: list[int]) -> object:
        dest = out_dir / "finish" / str(batch_id) / finish.FINDINGS_NAME
        try:
            finish.write_findings(
                ledger, batch_id, unrun, dest, pooled=pooled, heads=heads
            )
        except Exception as exc:
            print(f"finish: {type(exc).__name__}: {exc}")
        else:
            print(f"finish: findings at {dest}")

        workdir = out_dir / "finish" / str(batch_id) / "tree"
        ran_dir = out_dir / "finish" / str(batch_id) / "ran"
        try:
            sha = finish.commit_finish(
                ledger,
                batch_id,
                unrun,
                mirror=pinned.mirror,
                workdir=workdir,
                ran_dir=ran_dir,
                heads=heads,
            )
        except (git_mirror.GitError, ValueError) as exc:
            print(f"finish: {type(exc).__name__}: {exc}")
            print(f"finish: {_NOTHING_LINKED}")
            return None
        if sha is None:
            if ledger.stack_layers(batch_id):
                print("finish: the tree is unchanged, so nothing committed")
            else:
                print("finish: no layer, so nothing committed")
            print(f"finish: {_NOTHING_LINKED}")
            return None

        print(f"finish: committed {sha}")
        try:
            slug = package_phase.github_slug(pinned.url)
            raw_verify = _finish_verify(
                pinned=pinned,
                repo=repo,
                gates_dir=out_dir / "finish" / str(batch_id) / "gates",
                verify_dest=out_dir / "finish" / str(batch_id) / finish.VERIFY_NAME,
            )
            lines = finish.publish_finish(
                ledger,
                batch_id,
                sha,
                mirror=pinned.mirror,
                url=pinned.url,
                slug=slug,
                verify=raw_verify,
                gh=_guarded_gh([]),
                workdir=out_dir / "finish" / str(batch_id) / "push",
                heads=heads,
            )
        except Exception as exc:
            print(f"finish: publish stopped: {type(exc).__name__}: {exc}")
            print(f"finish: {_NOTHING_LINKED}")
        else:
            for line in lines:
                print(f"finish: {line}")
            if any(line.startswith(finish.PUSHED) for line in lines):
                try:
                    linked = finish.link_stack(
                        ledger,
                        batch_id,
                        mirror=pinned.mirror,
                        url=pinned.url,
                        gh=_finish_gh(slug, repo),
                    )
                except Exception as exc:
                    print(f"finish: nothing linked: {type(exc).__name__}: {exc}")
                else:
                    for line in linked:
                        print(f"finish: {line}")
            else:
                print(f"finish: {_NOTHING_LINKED}")
        return sha

    return run_finish


# `SA-0181`'s three account lines, verbatim, with no tool path: ADR 7
# keeps a repo's own tools out of core's spec prompts.
_SPEC_SESSION_ACCOUNT_LINES = (
    "Your Bash runs as an account that can read /work but cannot write it.\n"
    "To run anything that writes, clone the tree first: "
    "git clone -q /work /tmp/w && cd /tmp/w\n"
    "Call a tool by its full path when its name does not resolve.\n"
)


def _spec_review_policy(exported: Path) -> Policy:
    """`load_policy` at a spec review's export, or an empty `Policy` when
    the export holds no `policy.yaml`. The same absence `_protected_paths`
    reads for a repo that declares nothing (§5.6). A `policy.yaml` present
    but broken still raises, so the review is recorded as errored.
    """
    if not (exported / ".saffron" / "policy.yaml").is_file():
        return Policy()
    policy, _policy_sha = load_policy(exported)
    return policy


def _spec_session_emit(log_dir: Path) -> Callable[[Event], None]:
    """A spec review's, spec writer's, end review's or follow-up writer's
    `emit`: the terminal plus an `EventLog(log_dir)`. A later session for
    the same spec, or the same batch key, appends to it.
    """
    return partial(_default_emit, log=EventLog(log_dir))


def _stack_review(
    *,
    pinned: PinnedBase,
    repo: Path,
    out_dir: Path,
    stack_base: scheduler.StackBase | None = None,
    heads: dict[tuple[str, str | None], str] | None = None,
    ledger: Ledger | None = None,
) -> Callable[..., spec_review.SpecReviewSession]:
    """`run_stack_batch`'s `review` adapter (ADR 7). Given a layer, it
    fetches that spec's branch fresh and seeds the cell there. Given
    `None`, it fetches the stack base's own branch instead, when this batch
    has one, else it seeds the cell at the pinned `base_sha` (`_stack_head`).
    The system prompt and gates always come from `base_sha`'s own export,
    never a layer's head. `heads`, shared with `_stack_cite`, can hold
    this candidate's and layer's commit, popped to seed with no fetch,
    else resolved here as it always was. `ledger`, when given with a task
    id, adds `mutants.review_lines`'s report of the ref (`b-216235`).
    """

    def run(
        candidate: Candidate,
        layer: Candidate | None,
        *,
        spec_text: str | None = None,
        sentence: str | None = None,
    ) -> spec_review.SpecReviewSession:
        key = _heads_key(candidate, layer)
        head = heads.pop(key, None) if heads is not None else None
        if head is None:
            head = _stack_head(pinned, layer, stack_base)

        # The export always reads `base_sha`, never a layer's head (ADR 7).
        exported = git_mirror.export_saffron_dir(
            pinned.mirror, pinned.base_sha, out_dir / "spec-review" / candidate.spec.id
        )
        policy = _spec_review_policy(exported)

        fields = end_review.LayerFields(
            spec_id=candidate.spec.id,
            branch=_branch(candidate.spec.id),
            pr_url="",
            base=head,
            head=head,
            known="",
            diff_base=head,
        )
        system_prompt = spec_review.spec_review_system_prompt(
            policy, prompts_dir=context.PROMPTS_DIR
        )
        prompt = (
            f"spec: .saffron/specs/{candidate.path.name}\n"
            f"base: {head}\n"
            "This tree is a snapshot of the base your criteria will run "
            "against.\n"
            f"{_SPEC_SESSION_ACCOUNT_LINES}"
        )
        if ledger is not None and candidate.task_id is not None:
            mutants_text = (
                spec_text
                if spec_text is not None
                else _queued_spec_text(pinned, candidate)
            )
            mutants_commit = ledger.task_mutants_commit(candidate.task_id)
            for line in mutants.review_lines(
                pinned.mirror, mutants_commit, mutants_text, head
            ):
                prompt += line + "\n"
        if spec_text is not None:
            # A draft names its own sentence, with no queued file to replace.
            prompt += (
                sentence
                if sentence is not None
                else "A revision replaces the queued file. The text below is "
                "that revision: review that text, and treat a change "
                "to what the spec is for as a scope blocker.\n"
            ) + f"<spec>\n{spec_text}\n</spec>\n"
        session_dir = out_dir / f"{candidate.spec.id}.spec-review"
        agent = partial(
            implement.run_agent,
            spec_id=candidate.spec.id,
            timeout_s=spec_review.SPEC_REVIEW_TIMEOUT_S,
            emit=_spec_session_emit(session_dir),
        )
        with end_review.layer_cell(
            fields,
            repo=repo,
            mirror=pinned.mirror,
            gates_dir=exported,
            thread_env=policy.thread_env,
            spec_session=True,
        ) as container:
            return spec_review.run_spec_review(
                container,
                system_prompt=system_prompt,
                prompt=prompt,
                agent=agent,
                keep_dir=session_dir,
            )

    return run


def _stack_cite(
    *,
    pinned: PinnedBase,
    stack_base: scheduler.StackBase | None = None,
    heads: dict[tuple[str, str | None], str] | None = None,
) -> Callable[
    [Candidate, Candidate | None, str | None],
    tuple[str, list[CitationDefect], Mapping[int, str]],
]:
    """`run_stack_batch`'s `cite` adapter (`SA-0295`, `SA-0321`). Checks a
    spec's citations at the commit `_stack_review` seeds its cell at
    (`_stack_head`), never at the operator's checkout. A `None` spec text
    reads the queued file at `base_sha`, and a missing one raises
    `ValueError` before any fetch. That text's citations are also held
    at the spec's own commit (`_own_commit`), tokenized by the checked
    tree. A given text holds none. The checked commit sits in `heads`,
    for the review right after this to reuse with no second fetch.
    """

    def run(
        candidate: Candidate, layer: Candidate | None, spec_text: str | None
    ) -> tuple[str, list[CitationDefect], Mapping[int, str]]:
        held: Mapping[int, str] = {}
        queued = spec_text is None
        if spec_text is None:
            spec_text = _queued_spec_text(pinned, candidate)
        head = _stack_head(pinned, layer, stack_base)
        if heads is not None:
            heads[_heads_key(candidate, layer)] = head
        if queued:
            own_commit = _own_commit(pinned, f".saffron/specs/{candidate.path.name}")
            held = citations_held_at(
                pinned.mirror, own_commit, spec_text, tokens_at=head
            )
        defects = citation_defects(pinned.mirror, head, spec_text)
        return spec_text, defects, held

    return run


def _stack_revise(
    *,
    pinned: PinnedBase,
    repo: Path,
    out_dir: Path,
    stack_base: scheduler.StackBase | None = None,
) -> Callable[
    [Candidate, Candidate | None, str | None, str], spec_review.SpecWriterSession
]:
    """`SA-0164`'s revision adapter (ADR 7), built the way
    `_stack_review` is. Given a layer, it fetches that spec's branch fresh
    and seeds the cell there. Given `None`, it fetches the stack base's own
    branch instead, when this batch has one, else it seeds the cell at the
    pinned `base_sha` (`_stack_head`). The prompt and gates always come
    from `base_sha`'s own export, never a layer's head. A `None` spec text
    reads the queued file at `base_sha`, and a missing one raises
    `ValueError` before any cell.
    """

    def run(
        candidate: Candidate,
        layer: Candidate | None,
        spec_text: str | None,
        review_text: str,
    ) -> spec_review.SpecWriterSession:
        if spec_text is None:
            spec_text = _queued_spec_text(pinned, candidate)
        head = _stack_head(pinned, layer, stack_base)

        # The export always reads `base_sha`, never a layer's head (ADR 7).
        exported = git_mirror.export_saffron_dir(
            pinned.mirror, pinned.base_sha, out_dir / "spec-write" / candidate.spec.id
        )
        policy = _spec_review_policy(exported)

        fields = end_review.LayerFields(
            spec_id=candidate.spec.id,
            branch=_branch(candidate.spec.id),
            pr_url="",
            base=head,
            head=head,
            known="",
            diff_base=head,
        )
        system_prompt = spec_review.spec_writer_system_prompt(
            policy, prompts_dir=context.PROMPTS_DIR
        )
        prompt = (
            "review: the spec review between the review tags below.\n"
            f"spec: .saffron/specs/{candidate.path.name}\n"
            f"base: {head}\n"
            f"{_SNAPSHOT_SENTENCE}"
            "The text between the spec tags below is the spec's current "
            "text, and it replaces the file at that path.\n"
            "Keep the spec's id and its exact depends_on.\n"
            "Raise no budget_usd, max_turns or max_attempts.\n"
            "A follow-up's revision keeps its touches within its first "
            "text's touches.\n"
            f"<review>\n{review_text}\n</review>\n"
            f"<spec>\n{spec_text}\n</spec>\n"
        )
        agent = partial(
            implement.run_agent,
            spec_id=candidate.spec.id,
            timeout_s=spec_review.SPEC_WRITER_TIMEOUT_S,
            emit=_spec_session_emit(out_dir / f"{candidate.spec.id}.spec-write"),
        )
        faults = _draft_faults(
            pinned=pinned,
            repo=repo,
            policy=policy,
            head=head,
            workdir=out_dir / "spec-write" / candidate.spec.id / "judge",
            path=f".saffron/specs/{candidate.path.name}",
        )
        with end_review.layer_cell(
            fields,
            repo=repo,
            mirror=pinned.mirror,
            gates_dir=exported,
            thread_env=policy.thread_env,
            spec_session=True,
        ) as container:
            return spec_review.run_spec_writer(
                container,
                system_prompt=system_prompt,
                prompt=prompt,
                agent=agent,
                faults=faults,
                emit=print,
            )

    return run


def _stack_mint(
    *, pinned: PinnedBase, repo: Path, ledger: Ledger
) -> Callable[[Candidate], int]:
    """`run_stack_batch`'s `mint` adapter (ADR 7, `SA-0155`). Every call
    opens a fresh run at the pinned `base_sha` and a fresh task on it,
    whatever `task_id` the candidate already carries. The repo row is
    upserted at the pinned url, never looked up, so a repo's first night
    still gets one.
    """

    def run(candidate: Candidate) -> int:
        repo_id = ledger.upsert_repo(
            repo.name, pinned.url, str(pinned.mirror), policy_sha=None
        )
        # Read before the run and task rows exist, so a broken policy raises
        # here rather than into a half-open run (b-e9153f).
        raw_policy = git_mirror.file_at(
            pinned.mirror, pinned.base_sha, ".saffron/policy.yaml"
        )
        if raw_policy is None:
            thread_pool_uncapped = None
        else:
            policy = parse_policy(raw_policy.encode())
            thread_pool_uncapped = runtime.thread_pool_uncapped(policy.thread_env)
        run_id = ledger.create_run(repo_id, pinned.base_sha)
        # Read fresh on each mint, never cached by `_stack_mint` itself: a
        # writer can move the ref between two specs of the same batch.
        mutants_commit = mutants.ref_commit(pinned.mirror)
        return ledger.create_task(
            run_id,
            candidate.spec.id,
            candidate.spec_sha,
            _branch(candidate.spec.id),
            risk=candidate.spec.declared_risk,
            budget_usd=candidate.spec.budget_usd,
            prompt_sha=context.prompt_sha(),
            thread_pool_uncapped=thread_pool_uncapped,
            mutants_commit=mutants_commit,
        )

    return run


# The sentence a draft's own review round reads in place of `_stack_review`'s own:
# a draft has no queued file at all, so there is nothing for a revision to replace.
_DRAFT_REVIEW_SENTENCE = (
    "No file is queued at this path. The text below is the spec a writer "
    "session just drafted for this task's own review: review that text.\n"
)

# Sent after the `base:` line by `_stack_revise` and by a draft's writer prompt.
_SNAPSHOT_SENTENCE = "The checkout is a snapshot of the base.\n"


def _draft_write_prompt(prompt: str, base_sha: str) -> str:
    """`prompt`, then a `base:` line and `_SNAPSHOT_SENTENCE`, each on its
    own line. A newline goes before the first only when `prompt` lacks one,
    never unconditionally."""
    body = prompt if prompt.endswith("\n") else prompt + "\n"
    return body + f"base: {base_sha}\n" + _SNAPSHOT_SENTENCE


def _draft_candidate(spec_id: str, path: str, text: str) -> Candidate:
    """A throwaway `Candidate` for `_stack_review`/`_stack_revise`.
    Both read only `.spec.id` and `.path.name` off it. `text` is never
    parsed, only hashed, for the field neither adapter reads."""
    return Candidate(
        path=Path(path),
        spec=Spec(id=spec_id, title="draft", type="chore"),
        spec_sha=hashlib.sha256(text.encode()).hexdigest(),
        task_id=None,
    )


def _draft_adapters(
    *, pinned: PinnedBase, repo: Path, out_dir: Path, spec_id: str
) -> tuple[draft.WriteFn, draft.ReviewFn, draft.ReviseFn]:
    """`draft.draft_spec`'s three adapters, each a cell `SA-0227` never
    opens. `review` and `revise` delegate to `_stack_review` and
    `_stack_revise` with no layer, seeding at the pinned `base_sha`.
    `write` shares the follow-up writer's own cell and session calls, seeded
    at the pinned `base_sha` rather than a top layer's head.
    """
    review_run = _stack_review(pinned=pinned, repo=repo, out_dir=out_dir)
    revise_run = _stack_revise(pinned=pinned, repo=repo, out_dir=out_dir)

    def write(prompt: str) -> spec_review.SpecWriterSession:
        exported = git_mirror.export_saffron_dir(
            pinned.mirror, pinned.base_sha, out_dir / "spec-write" / spec_id
        )
        policy = _spec_review_policy(exported)
        system_prompt = spec_review.spec_writer_system_prompt(
            policy, prompts_dir=context.PROMPTS_DIR
        )
        full_prompt = _draft_write_prompt(prompt, pinned.base_sha)
        fields = end_review.LayerFields(
            spec_id=spec_id,
            branch=_branch(spec_id),
            pr_url="",
            base=pinned.base_sha,
            head=pinned.base_sha,
            known="",
            diff_base=pinned.base_sha,
        )
        agent = partial(
            implement.run_agent,
            spec_id=spec_id,
            timeout_s=spec_review.SPEC_WRITER_TIMEOUT_S,
        )
        faults = _draft_faults(
            pinned=pinned,
            repo=repo,
            policy=policy,
            head=pinned.base_sha,
            workdir=out_dir / "spec-write" / spec_id / "judge",
            path=None,
        )
        with end_review.layer_cell(
            fields,
            repo=repo,
            mirror=pinned.mirror,
            gates_dir=exported,
            thread_env=policy.thread_env,
            spec_session=True,
        ) as container:
            return spec_review.run_spec_writer(
                container,
                system_prompt=system_prompt,
                prompt=full_prompt,
                agent=agent,
                faults=faults,
                emit=print,
            )

    def review(path: str, text: str) -> spec_review.SpecReviewSession:
        candidate = _draft_candidate(spec_id, path, text)
        return review_run(
            candidate, None, spec_text=text, sentence=_DRAFT_REVIEW_SENTENCE
        )

    def revise(path: str, text: str, review_text: str) -> spec_review.SpecWriterSession:
        candidate = _draft_candidate(spec_id, path, text)
        return revise_run(candidate, None, text, review_text)

    return write, review, revise


def _draft(args: argparse.Namespace, ledger: Ledger, out_dir: Path) -> int:
    """`saffron draft <item> --repo .`: run the spec chain as a task
    (`DESIGN.md` §3.4), attended.

    Readiness runs first, as `_batch` runs it, but is reported and returned
    here directly. The item is read and decoded once, before any run or
    task exists. A decode error or a bad working tree then reaches `main`
    with nothing left behind. The run and the task mint only once both
    checks pass.
    """
    repo = args.repo.resolve()
    with tempfile.TemporaryDirectory() as scratch:
        readiness = preflight.check_readiness(
            repo,
            _mirror_path(repo, args.home),
            scratch=Path(scratch),
            home=args.home,
            token=os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"),
        )
    if not readiness.ok:
        print(f"draft: readiness failed at {readiness.step}: {readiness.detail}")
        return 2
    assert readiness.mirror is not None
    assert readiness.url is not None
    assert readiness.base_sha is not None
    pinned = PinnedBase(
        mirror=readiness.mirror, url=readiness.url, base_sha=readiness.base_sha
    )

    # Relative to the current directory, as argparse gave it, never
    # joined to `--repo`. Decoded once, so the prompt and `spec_sha` agree.
    item_bytes = args.item.read_bytes()
    item_text = item_bytes.decode("utf-8")

    # The real working tree, never an export: an uncommitted spec still
    # holds its id.
    specs_dir = repo / ".saffron" / "specs"
    seed_id = draft.seed_spec_id(specs_dir)

    repo_id = ledger.upsert_repo(
        repo.name, pinned.url, str(pinned.mirror), policy_sha=None
    )
    spec_id = follow_up.next_spec_id(seed_id, specs_dir, ledger, repo_id)

    run_id = ledger.create_run(repo_id, pinned.base_sha)
    task_id = ledger.create_task(
        run_id,
        spec_id,
        hashlib.sha256(item_bytes).hexdigest(),
        _branch(spec_id),
        prompt_sha=context.prompt_sha(),
    )

    write, review, revise = _draft_adapters(
        pinned=pinned, repo=repo, out_dir=out_dir, spec_id=spec_id
    )
    drafted = draft.draft_spec(
        ledger,
        task_id,
        spec_id=spec_id,
        item=item_text,
        write=write,
        review=review,
        revise=revise,
    )

    print(f"{spec_id:<10} {drafted.state}")
    if drafted.state not in ("SPEC_DRAFTED", "SPEC_WITHHELD"):
        return 2
    assert drafted.path is not None
    assert drafted.text is not None
    dest = repo / drafted.path
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(drafted.text, encoding="utf-8")
    print(f"→ {dest}")
    return 0 if drafted.state == "SPEC_DRAFTED" else 1


def _stack_follow_ups(
    *,
    pinned: PinnedBase,
    repo: Path,
    ledger: Ledger,
    out_dir: Path,
    cap_usd: float,
    pooled: list[follow_up.Pooled],
) -> Callable[[str, end_review.StackReview], list[Candidate]]:
    """`run_stack_batch`'s `follow_ups` adapter (ADR 7, `SA-0165`). Every
    input but the judge's and `cite`'s is read at the pinned base, once, before
    `follow_up.write_follow_ups` runs. A broken policy costs one line and
    no cell. A raise from that call after `qualify` returns still pools
    every unaccepted finding its walk never reached. The top layer, the
    findings and each `write` call's origin read `stack.fields` through
    `qualify.graded_fields`, so a layer graded at a moved head reads that head.
    `verify` loads the policy fresh for each draft at `top.head`. `cite`
    fetches the top layer's branch on each call."""

    def run(batch_key: str, stack: end_review.StackReview) -> list[Candidate]:
        if not stack.layers:
            return []

        kept: qualify.Qualification | None = None
        written: tuple[str, str] | None = None
        minted: dict[tuple[str, str], int] = {}

        def note(step: str, ok: bool, detail: str) -> None:
            print(detail)

        try:
            exported = git_mirror.export_saffron_dir(
                pinned.mirror, pinned.base_sha, out_dir / "follow-ups" / batch_key
            )
            policy, _ = load_policy(exported)
            system_prompt = spec_review.spec_writer_system_prompt(
                policy, prompts_dir=context.PROMPTS_DIR
            )
            repo_id = ledger.resolve_repo_id(pinned.url)
            if repo_id is None:
                raise ValueError(f"no repo recorded for {pinned.url}")
            top = qualify.graded_fields(ledger, stack.fields, stack.layers[0].task_key)

            created: set[str] = set()

            def run_qualify(
                layers: Sequence[end_review.LayerReview],
                join: review.LensReview | None,
            ) -> qualify.Qualification:
                nonlocal kept
                kept = qualify.qualify(
                    ledger,
                    layers,
                    join,
                    fields=stack.fields,
                    mirror=pinned.mirror,
                    repo=repo,
                    gates_dir=exported,
                    thread_env=policy.thread_env,
                    test_paths=policy.integrity.test_paths,
                    gates=policy.gate_executables(Path(worktree.GATES_MOUNT)),
                    created=created,
                    note=note,
                    out_dir=out_dir,
                )
                return kept

            def write(
                group: follow_up.FollowUpGroup, prompt: str
            ) -> spec_review.SpecWriterSession:
                nonlocal written
                written = (group.task_key, group.file)
                origin = qualify.graded_fields(ledger, stack.fields, group.task_key)
                agent = partial(
                    implement.run_agent,
                    spec_id=f"follow-up-{origin.spec_id}",
                    timeout_s=spec_review.SPEC_WRITER_TIMEOUT_S,
                    emit=_spec_session_emit(out_dir / f"{batch_key}.follow-ups"),
                )
                faults = _draft_faults(
                    pinned=pinned,
                    repo=repo,
                    policy=policy,
                    head=top.head,
                    workdir=out_dir / "follow-ups" / batch_key / "write-judge",
                    path=None,
                )
                with end_review.layer_cell(
                    top,
                    repo=repo,
                    mirror=pinned.mirror,
                    gates_dir=exported,
                    thread_env=policy.thread_env,
                    spec_session=True,
                ) as container:
                    return spec_review.run_spec_writer(
                        container,
                        system_prompt=system_prompt,
                        prompt=prompt,
                        agent=agent,
                        faults=faults,
                        emit=print,
                    )

            stack_mint = _stack_mint(pinned=pinned, repo=repo, ledger=ledger)

            def mint(candidate: Candidate) -> int:
                task_id = stack_mint(candidate)
                if written is not None:
                    minted[written] = task_id
                return task_id

            judge_dir = out_dir / "follow-ups" / f"{batch_key}-judge"
            judge_verify = _finish_verify(
                pinned=pinned, repo=repo, gates_dir=judge_dir / "gates"
            )

            def judge(path: str, text: str) -> Sequence[str]:
                return finish.judge_draft(
                    pinned.mirror,
                    top.head,
                    path,
                    text,
                    workdir=judge_dir / "tree",
                    verify=judge_verify,
                )

            def cite(text: str) -> Sequence[str]:
                branch = _branch(top.spec_id)
                head = package_phase.fetch_parent_branch(
                    pinned.mirror, pinned.url, branch
                )
                defects = citation_defects(pinned.mirror, head, text)
                return [str(defect) for defect in defects]

            # A spec merged to the default branch since the batch cut its base
            # holds an id the stack top lacks (b-cbb6e7).
            try:
                _, main_head = package_phase.fetch_default_branch(
                    pinned.mirror, pinned.url
                )
            except package_phase.PackageError as missed:
                main_head = None
                print(f"note: follow-up ids read without the default branch, {missed}")
            return follow_up.write_follow_ups(
                ledger,
                stack,
                batch_key=batch_key,
                qualify=run_qualify,
                write=write,
                judge=judge,
                cite=cite,
                mint=mint,
                mirror=pinned.mirror,
                specs_dir=exported / ".saffron" / "specs",
                repo_id=repo_id,
                test_paths=policy.integrity.test_paths,
                # Revisions this batch ran have already drawn on the share.
                cap_usd=writer_left(ledger, int(batch_key), cap_usd),
                emit=print,
                pooled=pooled,
                main_head=main_head,
            )
        except Exception as exc:
            message = " ".join(f"{type(exc).__name__}: {exc}".split())
            print(f"follow-ups: stopped, {message}")
            if kept is not None:
                accepted = {
                    key
                    for key, task_id in minted.items()
                    if ledger.spec_text(task_id) is not None
                }
                already = [f for p in pooled for f in p.group.findings]
                for group in kept.groups:
                    if (group.task_key, group.file) in accepted:
                        continue
                    remaining = tuple(f for f in group.findings if f not in already)
                    if remaining:
                        pooled.append(
                            follow_up.Pooled(
                                group=replace(group, findings=remaining),
                                reason=message,
                            )
                        )
            return []

    return run


def _stack_open_prs(repo_slug: str | None) -> Callable[[], list[dict]]:
    """`run_stack_batch`'s `open_prs` adapter (ADR 7, `SA-0162`). Reads
    nothing until it is called. Reaches `scheduler._open_prs` through the
    module, and `gh` through `_guarded_gh`, which calls `cli.run_gh` by
    name. Both read fresh, never bound ahead of when the callable runs.
    """

    def run() -> list[dict]:
        gh_failures: list[str] = []
        found = (
            []
            if repo_slug is None
            else scheduler._open_prs(repo_slug, _guarded_gh(gh_failures))
        )
        _print_scan_gaps(repo_slug, gh_failures)
        return found

    return run


@dataclass
class QueueResolution:
    """What resolving one repo's queue over the pinned base produced —
    everything either caller needs, not just what `_print_queue` reads.

    `_queue`'s printer wants `candidates`, `refusals`, `reconciled`,
    `exported` and the two "could not read" lists (`gh_failures`,
    `policy_unread`), plus `repo_slug` for the note about which refusals
    could not run. A batch scan (`SA-0054`) additionally wants `mirror`,
    `base_sha` and `repo_id` — the pinned tree and the ledger identity this
    resolution was computed against — so it is cheaper to carry them here
    than to have that caller re-derive them from a function that already
    had them.

    `exported` is **already deleted** by the time a caller reads it: the
    export is a `TemporaryDirectory` closed before this is returned. It is
    carried for the paths derived from it during the scan, never to be opened
    afterwards — `mirror`, beside it, *is* live, and the two read alike.
    """

    repo_id: int | None
    mirror: Path
    base_sha: str
    repo_slug: str | None
    exported: Path
    candidates: list[Candidate]
    refusals: list[Refusal]
    reconciled: ReconcileResult
    gh_failures: list[str]
    policy_unread: list[str]


def _resolve_queue(
    repo: Path,
    home: Path,
    ledger: Ledger,
    *,
    stamp_orphaned: bool,
    pinned: PinnedBase | None = None,
    stack: bool = False,
) -> QueueResolution:
    """Resolve one repo's queue over its pinned `base_sha` — the mirror, the
    pinned base, the reconcile, the slug, the export, and the scan over that
    export, never the working copy. This is the resolving half of the scan a
    batch would run tonight; printing it is the caller's job.

    `stamp_orphaned` is required, not defaulted, because the callers this
    function exists for disagree about it and a default would decide for
    whichever one forgets to think about it. `True` asserts §4.2.1's
    batch-scan premise — one batch runs at a time, so an in-flight task found
    here is a corpse a dead scan left behind, and `reconcile` records it
    `ORPHANED` before this resolution filters. `False` is what `saffron
    queue` and `saffron batch`'s rescan pass: neither may have a live task
    stamped a corpse for having been looked at.

    `pinned` is optional, and optional is the decision: given one, this uses
    it and derives nothing. Given none — `saffron queue`'s own call, always —
    it derives its own exactly as it always has, because that command runs no
    readiness check and has no pinned base to offer. `saffron batch` is the
    one caller with something to share: it already paid for `ensure_mirror`,
    `real_remote` and `fetch_default_branch` inside `check_readiness`, and
    passing that answer down here is what stops this function from paying for
    them again, seconds later, against the same remote, or on each rescan.

    This writes to the ledger, which a function named for resolving a queue
    does not obviously do: `reconcile`'s pull-request half runs first, so the
    scan filters on current state rather than yesterday's.

    `resolve_repo_id`, never `upsert_repo`: an unseen repo gets `None`, which
    both `build_queue` and `reconcile` treat as nothing to do.
    """
    repo = repo.resolve()

    if pinned is not None:
        mirror, url, base_sha = pinned.mirror, pinned.url, pinned.base_sha
    else:
        digest = hashlib.sha256(str(repo).encode()).hexdigest()[:12]
        mirror = git_mirror.ensure_mirror(
            repo, home / "mirrors" / f"{repo.name}-{digest}.git"
        )
        url = package_phase.real_remote(repo)
        _, base_sha = package_phase.fetch_default_branch(mirror, url)

    repo_id = ledger.resolve_repo_id(url)

    gh_failures: list[str] = []
    policy_unread: list[str] = []
    reconciled = ReconcileResult()
    if repo_id is not None:
        reconciled = reconcile(
            ledger, repo_id, gh=_guarded_gh(gh_failures), stamp_orphaned=stamp_orphaned
        )

    # Unlike `_run_cell`, a slug that cannot be read is not this command's
    # failure — it just means two of `build_queue`'s refusals cannot run, and
    # the printed output below says so on its own line rather than letting an
    # empty refusal list stand in for "these were never checked."
    try:
        repo_slug = package_phase.github_slug(url)
    except package_phase.PackageError:
        repo_slug = None

    with tempfile.TemporaryDirectory() as scratch:
        exported = git_mirror.export_saffron_dir(
            mirror, base_sha, Path(scratch) / "at-base"
        )
        candidates, refusals = build_queue(
            exported / ".saffron" / "specs",
            repo_id,
            ledger,
            # The slug is what makes the open-pull-request and touches-overlap
            # refusals run at all; the runner only decides how a `gh` that
            # cannot start is reported.
            repo_slug=repo_slug,
            # `policy.yaml` sits right beside `specs/` in the same export —
            # no second export, and never the working copy (`SA-0023`).
            protected=_protected_paths(exported, policy_unread),
            # Read from the mirror directly, not the export: a marker is a
            # comment anywhere in the tree, not something `.saffron/`'s own
            # archive carries (`SA-0027`).
            markers=_retirement_markers_at(mirror, base_sha),
            # Bound to this scan's own mirror and pin, never re-derived
            # (`SA-0131`).
            pushed_landed=lambda sha: _pushed_landed(mirror, base_sha, sha),
            gh=_guarded_gh(gh_failures),
            stack=stack,
        )

    return QueueResolution(
        repo_id=repo_id,
        mirror=mirror,
        base_sha=base_sha,
        repo_slug=repo_slug,
        exported=exported,
        candidates=candidates,
        refusals=refusals,
        reconciled=reconciled,
        gh_failures=gh_failures,
        policy_unread=policy_unread,
    )


def _clock_time(value: str) -> str:
    """`--until`, rejected by argparse rather than discovered downstream.

    A malformed value reached `_resolve_until` and died in `int()` — and
    `main`'s catch-all reports that as exit `2`, "infrastructure failed", for
    an operator's typo. Measured: `6:30pm` raised `invalid literal for int()`,
    `06:30:00` "too many values to unpack", `0630` "not enough values". The
    empty string was worse than any of them: `--until ""` is falsy, so it
    silently meant *no deadline at all*, turning an eight-hour night into an
    unbounded one — reachable from a shell variable that went unset in the
    plist.
    """
    try:
        hour, minute = (int(part) for part in value.split(":"))
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected HH:MM, got {value!r}") from None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise argparse.ArgumentTypeError(f"not a time of day: {value!r}")
    return value


def _night_budget(value: str) -> float:
    """`--budget`, likewise. A negative or zero budget opened a `batches` row,
    stopped immediately at `BUDGET`, printed `batch: BUDGET` and exited 0 — a
    night that ran nothing and reported success."""
    try:
        budget = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected a number, got {value!r}") from None
    if budget <= 0:
        raise argparse.ArgumentTypeError(f"must be greater than 0, got {budget:g}")
    return budget


def _resolve_until(until: str, now: datetime) -> datetime:
    """`HH:MM` to its next occurrence from `now` — a time of day, not a
    duration, so `06:30` resolved at 22:00 means tomorrow morning and `23:00`
    resolved at 22:00 means tonight. A time no later than `now` always rolls
    to tomorrow: the case an operator hits every night they ask for the
    morning, since the hour they type is almost always earlier in the day
    than the hour they are typing it."""
    hour, minute = (int(part) for part in until.split(":"))
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= now:
        candidate += timedelta(days=1)
    return candidate


def _mirror_path(repo: Path, home: Path) -> Path:
    """The same digest-named path `_resolve_queue` and `_run_cell` each
    compute inline, factored out for the one caller that needs it a third
    time: `_batch`'s readiness check, which fetches this run's own mirror
    again rather than trusting the loop's default to have one."""
    digest = hashlib.sha256(str(repo).encode()).hexdigest()[:12]
    return home / "mirrors" / f"{repo.name}-{digest}.git"


def _no_candidate_should_run(candidate: Candidate) -> CellOutcome | Refused:
    """The runner a night gets when the loop was never meant to start —
    readiness failed, or readiness passed but the queue itself could not be
    resolved.

    `run_batch` takes the runner before it knows whether it will use one, and
    a night that never reaches the loop has no candidates to give it — so
    reaching this is a bug in the ordering above, not an operator's
    problem."""
    raise AssertionError(
        "readiness failed or the queue could not be resolved, yet "
        f"{candidate.spec.id} was started anyway"
    )


def _no_stack_candidate_should_run(
    candidate: Candidate, predecessor: Candidate | None
) -> CellOutcome | Refused:
    """`_no_candidate_should_run`'s own twin for `--stack`: the runner a
    stack batch gets when the loop was never meant to start.
    `run_stack_batch` takes its runner before it knows whether it will use
    it. Reaching this is a bug in the ordering above, not an operator's
    problem."""
    raise AssertionError(
        "readiness failed or the queue could not be resolved, yet "
        f"{candidate.spec.id} was started anyway"
    )


def _no_candidates_to_rescan() -> list[Candidate]:
    """The rescan `_no_candidate_should_run`'s own night gets: readiness
    failed, or the opening scan itself could not be resolved, so there is no
    pinned base to rescan against and nothing this could offer that the loop
    would ever reach — `_no_candidate_should_run` raises first."""
    return []


def _resume_checks_no_readiness() -> preflight.Readiness:
    """`run_stack_batch`'s `readiness_check` under a `StackResume`
    (`saffron finish`). A resume skips it, since `_finish` already ran
    the probe before any adapter was built. Reaching this is a bug in
    `run_stack_batch`, not an operator's problem."""
    raise AssertionError("a stack batch resume never checks readiness")


def _stack_admission_shares(budget_usd: float) -> tuple[float, float]:
    """The reserve and the writer share of `budget_usd`, read from
    `end_review.RESERVE_SHARE` and `follow_up.WRITER_SHARE` at call time.
    Both `_batch` and `saffron queue --stack`'s own admission arithmetic
    call this, so a patched share moves both or neither.

    Called with `args.budget` for the dollar amounts `_batch` holds back,
    and with `1.0` for the bare fractions `_print_stack_admission` divides
    by. A share is a fraction of the budget, so the two calls are the same
    computation at different scales.
    """
    return (
        budget_usd * end_review.RESERVE_SHARE,
        budget_usd * follow_up.WRITER_SHARE,
    )


def _ceil_cents(amount: float) -> float:
    """`amount` rounded up to the cent, with a tolerance of `1e-9` so a
    float error in the division above adds no cent of its own. A printed
    threshold must never sit below the amount it was computed from."""
    return math.ceil(amount * 100 - 1e-9) / 100


def _format_budget(amount: float) -> str:
    """`amount` to the cent, unless rounding would hide a digit past the
    cent, when it is printed as given, since `f"{107.999:.2f}"` reads
    `108.00` (b-fe3488, §7.1)."""
    rounded = round(amount, 2)
    if abs(amount - rounded) < 1e-9:
        return f"{amount:.2f}"
    return repr(amount)


def _print_stack_admission(candidates: list[Candidate]) -> float:
    """What `--budget` a stack queue's order needs, one line per candidate,
    printed for `_queue` and `_batch`. Returns the total, which `_batch`
    compares with `--budget` (b-0a08bf, §7.1). Candidate `k`'s threshold is
    the least `--budget` from which every larger one starts it: each earlier
    `budget_usd` plus one spec review, plus `k`'s own, over `1 - reserve share
    - writer share` (`_drive`). A smaller budget can start `k` by passing over
    an earlier one (b-f73cd0), and a larger one below the line can lose it
    (b-d1c277). The total adds the last spec review, so draining the order
    leaves both shares whole."""
    if not candidates:
        return 0.0
    reserve_share, writer_share = _stack_admission_shares(1.0)
    denominator = 1.0 - reserve_share - writer_share
    review_usd = spec_review.SPEC_REVIEW_SESSION_USD
    print(
        f"admission: reserve {reserve_share:.0%} and writer {writer_share:.0%} "
        f"of --budget held back, spec review ${review_usd:.2f} per candidate, "
        "no revision round"
    )
    spent_by_earlier = 0.0
    for candidate in candidates:
        threshold = _ceil_cents(
            (candidate.spec.budget_usd + spent_by_earlier) / denominator
        )
        print(
            f"  --budget ${threshold:.2f} admits {candidate.spec.id} "
            f"(budget ${candidate.spec.budget_usd:.2f})"
        )
        spent_by_earlier += candidate.spec.budget_usd + review_usd
    total = _ceil_cents(spent_by_earlier / denominator)
    print(f"  --budget ${total:.2f} runs every candidate and keeps both shares whole")
    return total


def _print_batch_plan(
    resolved: QueueResolution,
    *,
    budget_usd: float,
    until: datetime | None,
    reserve_usd: float | None = None,
    writer_usd: float | None = None,
) -> None:
    """What the night is about to attempt, and what its scan could not check.

    `saffron queue` prints the refusals; this printed only the gaps, so a spec
    refused at gate 0 — a dead `depends_on` parent, protected `touches`, a
    dangling `saffron:retired-by` marker — vanished from the night with no
    line in the log and no ledger row. "An empty queue" and "three specs all
    refused" produced byte-identical output.

    The header is the night's own twin of a task's `ceilings:` line — that
    one is `events.Ceilings` now and both paths emit it; this is the batch
    scoped fact beside it: at 7am the log has to say what the night set out to
    do before it says what became of it.
    """
    deadline = until.strftime("%Y-%m-%d %H:%M") if until is not None else "none"
    # Only a `--stack` night holds a reserve or a writer sub-cap, printed
    # beside its budget.
    reserve = f", reserve ${reserve_usd:.2f}" if reserve_usd is not None else ""
    writer = f", writer ${writer_usd:.2f}" if writer_usd is not None else ""
    print(
        f"batch: {len(resolved.candidates)} candidate(s), "
        f"budget ${budget_usd:.2f}{reserve}{writer}, until {deadline}"
    )
    for candidate in resolved.candidates:
        print(f"  {candidate.spec.id:<10} priority={candidate.spec.priority}")

    print(f"refusals: {len(resolved.refusals)}")
    for refusal in resolved.refusals:
        # The export is already deleted and a dangling marker names a path
        # outside it anyway, so the raw path is the honest answer here —
        # `_print_queue` relativises because it has a root worth relativising
        # against.
        print(f"  {refusal.path}: {refusal.reason}")

    _print_scan_gaps(resolved.repo_slug, resolved.gh_failures, resolved.policy_unread)


def _reclaim_build_cache() -> None:
    """Bound the build cache before readiness reads the disk (b-2bc0d5).
    A refusal is printed, and the night goes on with the cache it has."""
    try:
        done = runtime.reclaim_build_cache()
    except runtime.CellRuntimeError as exc:
        print(f"batch: build cache not reclaimed — {exc}")
        return
    if done is None:
        return
    if done.timed_out:
        print(
            "batch: build cache not reclaimed — timed out after "
            f"{runtime.RECLAIM_BUILD_CACHE_TIMEOUT_S:g}s"
        )
        return
    if done.returncode == 0:
        return
    reason = done.stderr.strip() or f"exit {done.returncode}"
    print(f"batch: build cache not reclaimed — {reason}")


def _batch(args: argparse.Namespace, ledger: Ledger, out_dir: Path) -> int:
    """`saffron batch --repo . --budget 50 --until 06:30` — §4.2.1's night,
    driven. Resolves the queue, asserting the batch-only premise `saffron
    queue` refuses (`stamp_orphaned=True`: one batch runs at a time, so an
    in-flight row found here is a corpse, not live work an operator is
    watching); binds a real readiness check to this run's own paths and
    token, never the loop's "proceed" default; builds the adapter that turns
    a candidate into a cell (`_batch_runner` or `_stack_runner`); and hands them
    to `saffron.batch.run_batch`, or to `run_stack_batch` under `--stack`.
    Both own the loop and are the only things in this module that call
    `ledger.create_batch`/`close_batch` — true whether the night gets past
    readiness or not.

    Exit codes are either loop's own five stop reasons, mapped per §4.2.1:
    `0` for `DRAINED`, `BUDGET` and `UNTIL`, `2` for `INFRASTRUCTURE` and for
    `INCOMPLETE` — never `1`, which is reserved for a task's own failure and
    a batch is not a task. `INCOMPLETE` shares `INFRASTRUCTURE`'s exit code
    but never its line: it is decided and printed before either of
    `INFRASTRUCTURE`'s two lines below are reached, because the machine did
    not break — a task simply came back with no end state — and telling the
    operator "infrastructure failed" would send them to re-check a token and
    a mirror that were fine (backlog item 70). `INFRASTRUCTURE` itself has
    two readable causes: a readiness failure, whose step and detail are read
    back out of the one `Readiness` this call recorded, and a queue that
    raised after readiness passed, whose own text is printed instead — never
    as "readiness failed" (item 95).
    """
    # Before readiness spends a token probe: a runtime that has never started a
    # cell end to end is for an attended task, never a night (backlog item 108).
    refusal = runtime.unattended_refusal()
    if refusal is not None:
        print(f"batch: refused — {refusal}")
        return 2

    interrupt: KeyboardInterrupt | None = None  # held for `_readiness_or_raise` below

    # Dead weight a night does not need to keep (backlog b-2bc0d5), freed
    # before readiness asks about disk headroom.
    try:
        _reclaim_build_cache()
    except KeyboardInterrupt as exc:
        interrupt = exc

    repo = args.repo.resolve()
    until = (
        _resolve_until(args.until, datetime.now()) if args.until is not None else None
    )
    # Bound to `--budget` alone (stack-batch design §3, §4), through the helper
    # `saffron queue --stack` prints its thresholds from.
    reserve_usd, writer_usd = (
        _stack_admission_shares(args.budget) if args.stack else (None, None)
    )

    # Readiness first, and before the scan — §4.4's own order, step 1 ahead of
    # step 4. Run after it, `Readiness`'s `mirror`, `origin` and
    # `default_branch` steps were unreachable from this command: the scan does
    # the same three things unguarded and raises first, `main` prints a
    # traceback, and no `batches` row exists at all for the night that was
    # attempted. Which is the outcome the readiness-close inside `run_batch`
    # was written to prevent.
    if interrupt is not None:
        # The reclaim was stopped: readiness pays no token or disk cost for a
        # night whose row the loop below will open and close on its own.
        readiness = preflight.Readiness(ok=False)
    else:
        try:
            with tempfile.TemporaryDirectory() as scratch:
                readiness = preflight.check_readiness(
                    repo,
                    _mirror_path(repo, args.home),
                    scratch=Path(scratch),
                    home=args.home,
                    token=os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"),
                )
        except KeyboardInterrupt as exc:
            # Wraps the whole `with`: the cleanup below can stop too, after
            # an ok check, and an unrebound `readiness` would still scan.
            interrupt = exc
            readiness = preflight.Readiness(ok=False)

    candidates: list[Candidate] = []
    runner: Callable[[Candidate], CellOutcome | Refused] = _no_candidate_should_run
    # Matches `candidates`' own empty default — nothing reaches it.
    rescan: Callable[[], Sequence[Candidate]] = _no_candidates_to_rescan
    stack_runner: Callable[[Candidate, Candidate | None], CellOutcome | Refused] = (
        _no_stack_candidate_should_run
    )
    # `None` until the scan resolves under `--stack`: a night whose readiness
    # or scan fails runs no end review at all.
    stack_end_review: Callable[[str, float, Mapping[str, Spec]], object] | None = None
    # Same: neither runs a spec review nor mints a task for one until then.
    stack_review: Callable[..., spec_review.SpecReviewSession] | None = None
    # Same: no citation is checked until then.
    stack_cite: (
        Callable[
            [Candidate, Candidate | None, str | None],
            tuple[str, list[CitationDefect], Mapping[int, str]],
        ]
        | None
    ) = None
    stack_mint: Callable[[Candidate], int] | None = None
    # Same: no reviewed spec is revised until then.
    stack_revise: (
        Callable[
            [Candidate, Candidate | None, str | None, str],
            spec_review.SpecWriterSession,
        ]
        | None
    ) = None
    # Same: no finding is turned into a follow-up until then.
    follow_ups: Callable[[str, end_review.StackReview], list[Candidate]] | None = None
    # Same: nothing is refused on an open pull request until then.
    open_prs: Callable[[], list[dict]] | None = None
    # Same: no finishing commit runs until then.
    stack_finish: Callable[[int, list[int]], object] | None = None
    # Same: no spec is ever asked about a stack base, since none is chosen
    # here (`SA-0267` does). The real callable is still built below.
    stack_base_alive: Callable[[str], bool] | None = None
    # Set when the scan raises after readiness passed (item 95), so the raise
    # still reaches the batch loop and its row.
    resolution_error: Exception | None = None
    if readiness.ok:
        # Readiness already paid for these three reads. `Readiness` declares
        # all three optional and enforces nothing; what makes this safe is
        # that `check_readiness`'s only success return sets all three, which
        # `test_a_passing_readiness_carries_the_base_it_pinned` pins. These
        # narrow `Path | None` for the type checker — they are not the check.
        assert readiness.mirror is not None
        assert readiness.url is not None
        assert readiness.base_sha is not None
        pinned = PinnedBase(
            mirror=readiness.mirror, url=readiness.url, base_sha=readiness.base_sha
        )
        try:
            resolved = _resolve_queue(
                repo,
                args.home,
                ledger,
                stamp_orphaned=True,
                pinned=pinned,
                stack=args.stack,
            )
        except KeyboardInterrupt as exc:
            # Held the same way as the reclaim and readiness above, so the
            # `else` below, the stack total's refusal included, never runs.
            interrupt = exc
        except Exception as exc:
            # A discovery refusal (`SA-0065`), a mirror fetch, a reconcile:
            # all real work, none of it readiness.
            resolution_error = exc
        else:
            # The night says what its own scan could not check. `_resolve_queue`
            # leaves reporting to its caller, and the attended caller discharges
            # that by printing all three; unreported here, a night whose `gh`
            # never ran looks identical in the morning to one whose refusals all
            # passed — the scan quietly did less than it appears to have done, on
            # the one path where nobody is awake to notice.
            _print_reconcile_summary(resolved.reconciled)
            _print_batch_plan(
                resolved,
                budget_usd=args.budget,
                until=until,
                reserve_usd=reserve_usd,
                writer_usd=writer_usd,
            )
            candidates = resolved.candidates

            # A failed rewrite never stops the night: the page is not the record.
            # Skipped when nothing was stamped, or the repo is unseen.
            if resolved.reconciled.orphaned and resolved.repo_id is not None:
                try:
                    stamped = set(resolved.reconciled.orphaned)
                    spec_ids = {
                        row["spec_id"]
                        for row in ledger.tasks_by_repo(resolved.repo_id)
                        if row["task_id"] in stamped
                    }
                    orphan_rows(
                        out_dir,
                        repo.name,
                        spec_ids,
                        header=accept_rate_header(ledger),
                    )
                except Exception as exc:
                    print(f"batch: the queue page could not be rewritten: {exc}")

            if args.stack:
                # Printed for every `--stack` night, admitted or not
                # (b-fe3488, §7.1): this refusal reads the same total.
                total = _print_stack_admission(resolved.candidates)
                if args.budget < total and not args.partial:
                    print(
                        f"batch: refused — ${_format_budget(args.budget)} is "
                        f"below ${total:.2f}, the printed total; --partial "
                        "starts the order anyway"
                    )
                    return 2

                # A stack batch never rescans: the order is fixed right here.
                # `repo_id` is still looked up fresh per task, not pinned now.
                stack_base = (
                    resolved.candidates[0].stack_base if resolved.candidates else None
                )
                stack_runner = _stack_runner(
                    pinned=pinned,
                    repo_id=lambda: ledger.resolve_repo_id(pinned.url),
                    repo=repo,
                    ledger=ledger,
                    out_dir=out_dir,
                    stack_base=stack_base,
                )
                # The heads this batch's own end review grades, read later
                # by `_stack_finish` in place of a layer's own `pushed_sha`.
                graded_heads: dict[str, str] = {}
                assert writer_usd is not None  # set whenever `args.stack` is
                stack_end_review = (
                    _stack_deferred_end_review(
                        pinned=pinned,
                        repo=repo,
                        out_dir=out_dir,
                        writer_usd=writer_usd,
                    )
                    if args.defer_end_review
                    else _keeping_graded_heads(
                        _stack_end_review(
                            pinned=pinned, repo=repo, ledger=ledger, out_dir=out_dir
                        ),
                        graded_heads,
                    )
                )
                # One shared commit cache: a cite and the review right
                # after it read the same fetch, never two (`SA-0295`).
                heads: dict[tuple[str, str | None], str] = {}
                stack_review = _stack_review(
                    pinned=pinned,
                    repo=repo,
                    out_dir=out_dir,
                    stack_base=stack_base,
                    heads=heads,
                    ledger=ledger,
                )
                stack_cite = _stack_cite(
                    pinned=pinned, stack_base=stack_base, heads=heads
                )
                stack_revise = _stack_revise(
                    pinned=pinned, repo=repo, out_dir=out_dir, stack_base=stack_base
                )
                stack_mint = _stack_mint(pinned=pinned, repo=repo, ledger=ledger)
                stack_base_alive = _stack_base_alive(pinned)
                pooled: list[follow_up.Pooled] = []
                if not args.defer_end_review:
                    follow_ups = _stack_follow_ups(
                        pinned=pinned,
                        repo=repo,
                        ledger=ledger,
                        out_dir=out_dir,
                        cap_usd=writer_usd,
                        pooled=pooled,
                    )
                open_prs = _stack_open_prs(resolved.repo_slug)
                if not args.defer_end_review:
                    stack_finish = _stack_finish(
                        pinned=pinned,
                        ledger=ledger,
                        out_dir=out_dir,
                        pooled=pooled,
                        repo=repo,
                        heads=graded_heads,
                    )
            else:
                # Updated by every rescan, so `_batch_runner`'s `repo_id`
                # callable reads the latest answer, not the opening one.
                latest_repo_id: list[int | None] = [resolved.repo_id]

                def _rescan() -> list[Candidate]:
                    # `False`: a task left in flight tonight is live, not a
                    # corpse. `pinned`: the same base the opening scan paid for.
                    rescanned = _resolve_queue(
                        repo, args.home, ledger, stamp_orphaned=False, pinned=pinned
                    )
                    latest_repo_id[0] = rescanned.repo_id
                    return rescanned.candidates

                rescan = _rescan
                runner = _batch_runner(
                    pinned=pinned,
                    repo_id=lambda: latest_repo_id[0],
                    repo=repo,
                    ledger=ledger,
                    out_dir=out_dir,
                )

    def _readiness_or_raise() -> preflight.Readiness:
        # Raised inside the batch loop's `try`, so its `finally` closes the
        # row `INFRASTRUCTURE`, the "readiness probe that raised" case it names.
        if interrupt is not None:
            # Reached here from the reclaim, readiness or the scan above,
            # all before this row existed, so it is raised first.
            raise interrupt
        if resolution_error is not None:
            raise resolution_error
        return readiness

    try:
        if args.stack:
            # `run_stack_batch` in place of `run_batch`, and no rescan: the
            # order this batch runs was fixed by the single resolve above.
            stop = run_stack_batch(
                candidates,
                ledger,
                args.budget,
                until,
                stack_runner,
                readiness_check=_readiness_or_raise,
                reserve_usd=reserve_usd or 0.0,
                writer_usd=writer_usd or 0.0,
                end_review=stack_end_review,
                review=stack_review,
                cite=stack_cite,
                mint=stack_mint,
                revise=stack_revise,
                follow_ups=follow_ups,
                open_prs=open_prs,
                finish=stack_finish,
                stack_base_alive=stack_base_alive,
            )
            # The fixed order this batch ran, not every ledger task. A
            # follow-up's spec never joined it, so its layer shows no title.
            write_stack_view(out_dir, ledger, {c.spec.id: c.spec for c in candidates})
        else:
            stop = run_batch(
                candidates,
                ledger,
                args.budget,
                until,
                runner,
                rescan=rescan,
                # The readiness already measured above, or the scan's raise —
                # never a second probe of the same host.
                readiness_check=_readiness_or_raise,
            )
    except Exception as exc:
        if exc is not resolution_error:
            # Identity, not presence: `create_batch` can still raise after a
            # failed scan, and that is `main`'s to narrate, not the queue's.
            raise
        print(f"batch: the queue could not be resolved: {exc}")
        return 2

    if stop == "INCOMPLETE":
        # Decided before either `INFRASTRUCTURE` line below: the queue is
        # resolved and readiness passed, so neither line's step is what went
        # wrong — a task just came back with no end state.
        print("batch: INCOMPLETE")
        return 2

    if stop != "INFRASTRUCTURE":
        print(f"batch: {stop}")
        return 0

    if not readiness.ok:
        print(f"batch: readiness failed at {readiness.step}: {readiness.detail}")
    else:
        print("batch: infrastructure failed")
    return 2


_FINISH_REFUSED = "saffron: finish refused:"


def _finish(args: argparse.Namespace, ledger: Ledger, out_dir: Path) -> int:
    """`saffron finish <batch id> --repo .`: run a deferred stack batch's
    own tail (backlog item b-8a0c9a, ADR 7). It runs the end review, the
    follow-ups and the finishing commit, each against a layer's branch at
    its current head at origin. It pushes nothing itself. Push every
    review commit and restack first, so this grades the right heads.

    It refuses before any cell opens, naming why in one line that starts
    `saffron: finish refused:`, and exits 2. The readiness probe runs
    last, the way `_batch` runs it.
    """
    repo = args.repo.resolve()
    deferred_path = out_dir / "finish" / str(args.batch_id) / DEFERRED_NAME
    if not deferred_path.is_file():
        print(f"{_FINISH_REFUSED} no {DEFERRED_NAME} at {deferred_path}")
        return 2
    try:
        payload = json.loads(deferred_path.read_text())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print(f"{_FINISH_REFUSED} {deferred_path} could not be read: {exc}")
        return 2

    if payload.get("batch_id") != args.batch_id:
        print(
            f"{_FINISH_REFUSED} {deferred_path} names batch "
            f"{payload.get('batch_id')}, not {args.batch_id}"
        )
        return 2
    file_repo = Path(payload["repo"]).resolve()
    if file_repo != repo:
        print(f"{_FINISH_REFUSED} {deferred_path} names repo {file_repo}, not {repo}")
        return 2

    status_row = ledger._db.execute(
        "SELECT status FROM batches WHERE batch_id = ?", (args.batch_id,)
    ).fetchone()
    if status_row is None:
        print(f"{_FINISH_REFUSED} no batch {args.batch_id} in the ledger")
        return 2
    status = status_row["status"]
    if status is None:
        print(f"{_FINISH_REFUSED} batch {args.batch_id} has no status yet")
        return 2

    layers = ledger.stack_layers(args.batch_id)
    if not layers:
        print(f"{_FINISH_REFUSED} batch {args.batch_id} holds no layer")
        return 2
    held_reviews = ledger.end_reviews(args.batch_id)
    if held_reviews:
        row = held_reviews[0]
        print(
            f"{_FINISH_REFUSED} batch {args.batch_id} already holds an end "
            f"review ({row['task_key']} {row['lens']} {row['status']})"
        )
        return 2
    if ledger.stack_finish(args.batch_id) is not None:
        print(
            f"{_FINISH_REFUSED} batch {args.batch_id} already holds a finishing layer"
        )
        return 2

    token = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")
    if not token:
        print(f"{_FINISH_REFUSED} CLAUDE_CODE_OAUTH_TOKEN is unset")
        return 2

    with tempfile.TemporaryDirectory() as scratch:
        readiness = preflight.check_readiness(
            repo,
            _mirror_path(repo, args.home),
            scratch=Path(scratch),
            home=args.home,
            token=token,
        )
    if not readiness.ok:
        print(
            f"{_FINISH_REFUSED} readiness failed at {readiness.step}: "
            f"{readiness.detail}"
        )
        return 2

    pinned = PinnedBase(
        mirror=Path(payload["mirror"]), url=payload["url"], base_sha=payload["base_sha"]
    )
    specs: dict[str, Spec] = {
        spec_id: Spec.model_validate(data) for spec_id, data in payload["specs"].items()
    }

    top_row = layers[-1]
    top_spec_sha_row = ledger._db.execute(
        "SELECT spec_sha FROM tasks WHERE task_id = ?", (top_row["task_id"],)
    ).fetchone()
    top = Candidate(
        path=Path(f"{top_row['spec_id']}.md"),
        spec=specs[top_row["spec_id"]],
        spec_sha=top_spec_sha_row["spec_sha"],
        task_id=top_row["task_id"],
    )
    layer_branches = {_branch(row["spec_id"]) for row in layers}
    bottom = layers[0]
    if bottom["predecessor_key"] is not None:
        # The stack base's own task (ADR 7), read by its record key the
        # way `finish.publish_finish` reads one.
        base_row = ledger._db.execute(
            "SELECT branch FROM tasks WHERE record_key = ?",
            (bottom["predecessor_key"],),
        ).fetchone()
        if base_row is not None:
            layer_branches.add(base_row["branch"])

    resume = StackResume(
        batch_id=args.batch_id,
        budget_usd=cast("float", ledger.batch_budget(args.batch_id)),
        stop_reason=cast("StopReason", status),
        top=top,
        position=top_row["position"],
        layer_branches=frozenset(layer_branches),
        specs=specs,
    )

    stack_runner = _stack_runner(
        pinned=pinned,
        repo_id=lambda: ledger.resolve_repo_id(pinned.url),
        repo=repo,
        ledger=ledger,
        out_dir=out_dir,
    )
    # The heads this tail's own end review grades, read by `_stack_finish`
    # in place of a layer's own `pushed_sha` (`SA-0306`).
    graded_heads: dict[str, str] = {}
    stack_end_review = _keeping_graded_heads(
        _stack_end_review(pinned=pinned, repo=repo, ledger=ledger, out_dir=out_dir),
        graded_heads,
    )
    # One shared commit cache: a cite and the review right after it read
    # the same fetch, never two (`SA-0295`).
    heads: dict[tuple[str, str | None], str] = {}
    stack_review = _stack_review(
        pinned=pinned, repo=repo, out_dir=out_dir, heads=heads, ledger=ledger
    )
    stack_cite = _stack_cite(pinned=pinned, heads=heads)
    stack_revise = _stack_revise(pinned=pinned, repo=repo, out_dir=out_dir)
    stack_mint = _stack_mint(pinned=pinned, repo=repo, ledger=ledger)
    stack_base_alive = _stack_base_alive(pinned)
    pooled: list[follow_up.Pooled] = []
    follow_ups = _stack_follow_ups(
        pinned=pinned,
        repo=repo,
        ledger=ledger,
        out_dir=out_dir,
        cap_usd=payload["writer_usd"],
        pooled=pooled,
    )
    open_prs = _stack_open_prs(package_phase.github_slug(pinned.url))
    stack_finish = _stack_finish(
        pinned=pinned,
        ledger=ledger,
        out_dir=out_dir,
        pooled=pooled,
        repo=repo,
        heads=graded_heads,
    )

    stop = run_stack_batch(
        [],
        ledger,
        resume.budget_usd,
        None,
        stack_runner,
        readiness_check=_resume_checks_no_readiness,
        reserve_usd=payload["reserve_usd"],
        writer_usd=payload["writer_usd"],
        end_review=stack_end_review,
        review=stack_review,
        cite=stack_cite,
        mint=stack_mint,
        revise=stack_revise,
        follow_ups=follow_ups,
        open_prs=open_prs,
        finish=stack_finish,
        stack_base_alive=stack_base_alive,
        resume=resume,
    )
    write_stack_view(out_dir, ledger, specs, batch_id=args.batch_id)

    print(f"finish: {stop}")
    return 2 if stop in ("INCOMPLETE", "INFRASTRUCTURE") else 0


def _fold(args: argparse.Namespace) -> int:
    """Rebuild the ledger from the record. The ledger is deletable, so this
    command is the whole of its recovery story (§4 of the record design,
    not `DESIGN.md` §4)."""
    record = RefsRecord(Path(args.repo))
    ledger = Ledger(Path(args.into))
    try:
        done = fold(record, ledger, strict=not args.skip_unreadable)
    except UnreadableTask as unreadable:
        # Exit 1 here and 1 under `--skip-unreadable`: the same record is
        # unreadable either way, and neither is infrastructure failing.
        print(f"fold: {unreadable}")
        return 1
    finally:
        ledger.close()
    for key, reason in done.skipped:
        print(f"fold: skipped task {key}: {reason}")
    print(f"folded {done.folded} tasks into {args.into}, skipped {len(done.skipped)}")
    # A rebuild short of tasks is not the ledger back. Exit 1, not 2: the
    # tasks did not make it, and no infrastructure broke to stop them.
    return 1 if done.skipped else 0


def _migrate(args: argparse.Namespace) -> int:
    """Write a stored ledger's tasks into the record, routed to each task's
    own repo. Each is pushed to that repo's `origin` (backlog item 170, §3
    of the record design). One line per task as it ends. The caller's own
    `except` wraps this. So a fetch failure, an append failure, or a push
    failure that is neither stale nor declined exits 2. The lines already
    printed are kept."""
    had_trouble = False
    for kind, key, detail in migrate_and_push(args.from_path):
        if kind == "migrated":
            print(f"migrated {key}")
        elif kind == "refused":
            had_trouble = True
            print(f"refused {key}: {detail}")
        else:
            had_trouble = True
            print(f"push failed {key}: {detail}")
    # Exit 1, not 2: every task that reached here was read fine. The record
    # or the origin refused it, which is no infrastructure failure.
    return 1 if had_trouble else 0


def _next_id(args: argparse.Namespace) -> int:
    """`saffron next-id [--repo .]`: the next free spec id for this
    checkout. It reads the checkout's own spec files, and, when the
    home ledger exists, this repo's own ledger tasks too (b-589cf6).

    Opens no `Ledger` when `<home>/ledger.db` is not a file, since the
    constructor would create it. A checkout with no `origin` remote
    contributes no ledger rows either, the same as an origin the ledger
    holds no row for.
    """
    repo = args.repo.resolve()
    specs_dir = repo / ".saffron" / "specs"
    seed_id = draft.seed_spec_id(specs_dir)

    ledger_path = args.home / "ledger.db"
    if not ledger_path.is_file():
        print(follow_up.next_spec_id(seed_id, specs_dir, None, None))
        return 0

    try:
        url = package_phase.real_remote(repo)
    except package_phase.PackageError:
        print(follow_up.next_spec_id(seed_id, specs_dir, None, None))
        return 0

    ledger = Ledger(ledger_path)
    try:
        repo_id = ledger.resolve_repo_id(url)
        print(follow_up.next_spec_id(seed_id, specs_dir, ledger, repo_id))
    finally:
        ledger.close()
    return 0


def _mutant(args: argparse.Namespace) -> int:
    """`saffron mutant <spec id> --from <file> [--repo .]`: write one
    spec's mutants onto `refs/saffron/mutants` and push them to origin
    (item 80). Opens no `Ledger`: the ref is read and written straight
    from `--repo`'s own git, never through a mirror."""
    commit = mutants.write_mutants(args.repo.resolve(), args.spec_id, args.from_file)
    print(commit)
    return 0


def _serve(args: argparse.Namespace) -> int:
    """`saffron serve [--port N]`: serve the run record's read-only pages
    over the home ledger, until interrupted (§6.2, ADR 9).

    Imported here, not at module scope, so a fresh interpreter that only
    imports `saffron.cli` loads no `saffron.view` module (the `view-is-cli-
    only` rule).
    """
    import saffron.view.server as view_server
    from saffron.view.graph import ViewGraphError

    ledger_path = args.home / "ledger.db"
    if not ledger_path.is_file():
        print(f"serve: no ledger at {ledger_path}")
        return 2
    try:
        server = view_server.make_server(ledger_path, port=args.port)
    except ViewGraphError as broke:
        print(str(broke))
        return 2
    host, port = server.server_address[:2]
    # Flushed: under a pipe the line would otherwise wait for exit.
    print(f"serving http://{host}:{port}/ (Ctrl-C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        # The documented way this ends, the way `tail -f` ends.
        pass
    finally:
        server.server_close()
    return 0


def _queue(args: argparse.Namespace, ledger: Ledger) -> int:
    """`saffron queue --repo .` — print what `_resolve_queue` found tonight.

    Still no cell, and never `ORPHANED` — this is not a batch scan; an
    operator can run it at will, mid-phase included. `stamp_orphaned=False`
    asserts exactly that: `_resolve_queue`'s own docstring names the premise
    this passes on.
    """
    resolved = _resolve_queue(
        args.repo, args.home, ledger, stamp_orphaned=False, stack=args.stack
    )

    _print_reconcile_summary(resolved.reconciled)
    _print_queue(
        resolved.candidates,
        resolved.refusals,
        resolved.repo_slug,
        resolved.exported,
        resolved.gh_failures,
        resolved.policy_unread,
    )
    if args.stack:
        _print_stack_admission(resolved.candidates)
    return 0


def _reconcile(args: argparse.Namespace, ledger: Ledger) -> int:
    """`saffron reconcile --repo .` — ask GitHub what happened to every open
    pull request this repo's ledger is waiting on, and write what it says.
    Never `ORPHANED`, for the same reason `queue` never asserts it."""
    repo = args.repo.resolve()
    url = package_phase.real_remote(repo)
    repo_id = ledger.resolve_repo_id(url)
    if repo_id is None:
        print("reconcile: no ledger history for this repo")
        return 0

    gh_failures: list[str] = []
    result = reconcile(ledger, repo_id, gh=_guarded_gh(gh_failures))
    _print_reconcile_summary(result)
    if gh_failures:
        print(f"reconcile: gh could not be run ({gh_failures[0]})")
    return 0


def _regate(args: argparse.Namespace, ledger: Ledger, out_dir: Path) -> int:
    """`saffron regate <task id> --repo .`: `regate.run_regate`'s whole
    body, with `--repo` resolved and the host's ledger, batch tree, mirror
    path and `gh` runner handed down. No agent runs, so this needs no
    token, and a red result moves no task state."""
    repo = args.repo.resolve()
    return regate.run_regate(
        args.task_id,
        repo=repo,
        ledger=ledger,
        out_dir=out_dir,
        mirror_path=_mirror_path(repo, args.home),
        gh=run_gh,
    )


def _review(args: argparse.Namespace, ledger: Ledger, out_dir: Path) -> int:
    """`saffron review <task id> --repo .`: `commit_review.run_commit_review`'s
    whole body, with `--repo` resolved and the host's ledger, batch tree,
    mirror path and `gh` runner handed down. Charges its session to the
    task and changes no task state (backlog item b-549012)."""
    repo = args.repo.resolve()
    return commit_review.run_commit_review(
        args.task_id,
        repo=repo,
        ledger=ledger,
        out_dir=out_dir,
        mirror_path=_mirror_path(repo, args.home),
        gh=run_gh,
    )


# States a by-hand pull request can leave a task in. `REBUTTAL_UNJUDGED`, `ORPHANED`
# and `REVIEW_INCOMPLETE` also re-gate toward `READY_FOR_REVIEW` (b-619b7d, b-4377fa).
_ADOPTABLE_STATES = frozenset(
    {
        "EXHAUSTED",
        "MERGE_FAILED",
        "NOT_IMPLEMENTED",
        "ORPHANED",
        "READY_FOR_REVIEW",
        "REBUTTAL_UNJUDGED",
        "REVIEW_INCOMPLETE",
    }
)

_ADOPT_GH_FIELDS = "url,headRefOid,headRefName"


def _adopted_pull_request(
    gh: GhRunner, slug: str, pr: int
) -> tuple[str, str, str] | None:
    """Everything `gh` must say about `pr` for `_adopt` to use it: its own
    url, its head commit and its head branch, in one call.

    `None` when `gh` fails, prints no JSON, or leaves one of the three
    fields out or empty. The caller then refuses with exit 1 and writes
    nothing, naming only the pull request number."""
    found = gh(
        ["gh", "pr", "view", str(pr), "--repo", slug, "--json", _ADOPT_GH_FIELDS]
    )
    if found.returncode != 0:
        return None
    try:
        info = json.loads(found.stdout)
    except json.JSONDecodeError:
        return None
    url = info.get("url") or ""
    head_sha = info.get("headRefOid") or ""
    head_branch = info.get("headRefName") or ""
    if not url or not head_sha or not head_branch:
        return None
    return url, head_sha, head_branch


def _adopted_stack_layer(ledger: Ledger, task_id: int) -> str | None:
    """Place an adopted task as its stack batch's own top layer, where
    that is safe (b-323c97). Returns `None` when nothing is recorded: no
    stack batch, or an existing layer already. A layer that ran after it
    also records nothing, but still returns a line. A layer cut from an
    older head would be graded against the wrong predecessor."""
    batch_id = ledger.stack_batch_of(task_id)
    if batch_id is None:
        return None
    layers = ledger.stack_layers(batch_id)
    if any(layer["task_id"] == task_id for layer in layers):
        return None
    order = [row["task_id"] for row in ledger.batch_tasks(batch_id)]
    task_index = order.index(task_id)
    for layer in layers:
        if order.index(layer["task_id"]) > task_index:
            return f"no end review, batch {batch_id}"
    top = layers[-1] if layers else None
    position = top["position"] + 1 if top is not None else 1
    predecessor_task_id = top["task_id"] if top is not None else None
    follow_up_ids = {row["task_id"] for row in ledger.batch_follow_ups(batch_id)}
    generation = 1 if task_id in follow_up_ids else 0
    ledger.record_stack_layer(
        task_id,
        position=position,
        predecessor_task_id=predecessor_task_id,
        generation=generation,
    )
    return f"layer {position} of batch {batch_id}"


def _adopt(args: argparse.Namespace, ledger: Ledger, out_dir: Path) -> int:
    """`saffron adopt <spec id> <pr> --repo .`: name a pull request opened
    or fixed by hand as the spec's newest task's own (b-619b7d).

    Refuses before any `gh` call for a missing task or an unadoptable
    state. Otherwise it asks `gh` for the url, the head commit and the
    head branch together. It refuses on a missing field or a mismatched
    head branch. A different carried url refuses too, unless it merged
    off the default branch, which it then names (b-72892c). A refusal
    exits 1 with no write. Re-adopting the same pull request retries,
    and a re-gate's raise exits 2 after the write lands."""
    repo = args.repo.resolve()
    url = package_phase.real_remote(repo)
    repo_id = ledger.resolve_repo_id(url)
    rows = ledger.tasks_by_spec_id(repo_id, args.spec_id) if repo_id is not None else []
    if repo_id is None or not rows:
        print(f"adopt: {args.spec_id} has no task in this repo")
        return 1
    newest = rows[-1]
    state = newest["state"]
    if state not in _ADOPTABLE_STATES:
        print(
            f"adopt: {args.spec_id}'s newest task is {state}, which adopt does not take"
        )
        return 1
    task_id = int(newest["task_id"])
    carried_url = (
        next(
            (
                r["pr_url"]
                for r in ledger.tasks_by_repo(repo_id)
                if r["task_id"] == task_id
            ),
            None,
        )
        or ""
    )

    slug = package_phase.github_slug(url)
    named = _adopted_pull_request(run_gh, slug, args.pr)
    if named is None:
        print(f"adopt: gh named no pull request numbered {args.pr}")
        return 1
    adopted_url, head_sha, head_branch = named
    if head_branch != newest["branch"]:
        print(
            f"adopt: pull request {args.pr} heads {head_branch}, not {newest['branch']}"
        )
        return 1
    if carried_url and carried_url != adopted_url:
        left_base = merged_off_default_branch(carried_url, run_gh)
        if left_base is None:
            print(
                f"adopt: {args.spec_id}'s newest task already carries {carried_url}, "
                f"not {adopted_url}"
            )
            return 1
        print(
            f"adopt: {args.spec_id}'s newest task carried {carried_url}, "
            f"merged off the default branch into {left_base}"
        )

    if state == "READY_FOR_REVIEW":
        # A resolved `pushed_sha` is PACKAGE's own commit, and it stays.
        # The end review and `finish` read it as the layer's diff.
        if not _RESOLVED_SHA.fullmatch(newest["pushed_sha"] or ""):
            ledger.record_push(task_id, head_sha)
        ledger.adopt_pull_request(task_id, adopted_url)
        print(f"adopt: task {task_id} ({args.spec_id}) → {adopted_url}")
        return 0

    # The url's fact trusts whatever push the row holds.
    # A `STALE_PUSH_STATES` state records the head after it instead, untrusted (b-619b7d).
    if state in STALE_PUSH_STATES:
        ledger.adopt_pull_request(task_id, adopted_url)
        ledger.record_push(task_id, head_sha, trusted=False)
    else:
        ledger.record_push(task_id, head_sha)
        ledger.adopt_pull_request(task_id, adopted_url)

    before = ledger.regate(task_id)
    outcome = regate.run_regate(
        task_id,
        repo=repo,
        ledger=ledger,
        out_dir=out_dir,
        mirror_path=_mirror_path(repo, args.home),
        gh=run_gh,
    )
    regated = ledger.regate(task_id)
    if (
        outcome == 0
        and regated is not None
        and regated["head_sha"] == head_sha
        and regated["new_failures"] == 0
    ):
        ledger.set_task_state(task_id, "READY_FOR_REVIEW")
        print(
            f"adopt: task {task_id} ({args.spec_id}) → {adopted_url}, READY_FOR_REVIEW"
        )
        layer_line = _adopted_stack_layer(ledger, task_id)
        if layer_line is not None:
            print(f"adopt: task {task_id} ({args.spec_id}) {layer_line}")
        return 0

    if regated is None:
        why = "its re-gate declined, recording nothing"
    elif outcome != 0 and before is not None and tuple(regated) == tuple(before):
        # A decline writes no row, so adopt cannot tell it from a repeated result.
        why = (
            f"its re-gate wrote no new row; the last one names "
            f"{regated['new_failures']} new failure(s) on {regated['head_sha'][:12]}"
        )
    elif regated["head_sha"] != head_sha:
        why = (
            f"its newest re-gate names {regated['head_sha'][:12]}, not the adopted head"
        )
    else:
        why = f"its re-gate recorded {regated['new_failures']} new failure(s)"
    print(
        f"adopt: task {task_id} ({args.spec_id}) → {adopted_url}, kept {state} ({why})"
    )
    return 0


def _package(args: argparse.Namespace, ledger: Ledger, out_dir: Path) -> int:
    """`saffron package <spec id> --repo .`: run PACKAGE alone, re-
    verification included, on the task `package_ready_task` rebuilds. No
    agent runs here, and `run_one_cell` is never reached (§5.7)."""
    token = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN", "")
    if not token.strip():
        raise RuntimeError(
            "CLAUDE_CODE_OAUTH_TOKEN is unset; PACKAGE's credential scan needs it "
            "(`claude setup-token`)"
        )
    repo = args.repo.resolve()
    url = package_phase.real_remote(repo)
    repo_id = ledger.resolve_repo_id(url)
    mirror_path = _mirror_path(repo, args.home)

    result = package_ready_task(
        args.spec_id,
        repo=repo,
        repo_id=repo_id,
        ledger=ledger,
        out_dir=out_dir,
        mirror_path=mirror_path,
        token=token.strip(),
    )
    if isinstance(result, Refused):
        print(f"package: {result.reason}")
        return 1
    print(f"{args.spec_id:<10} {result.state}  {result.pr_url or result.note}")
    return CELL_EXIT.get(result.state, 1)


def _poll_interval(value: str) -> float:
    """`--interval`, rejected by argparse rather than discovered by `_watch`.

    A negative reaches `time.sleep`, which raises after the whole log has
    already been printed — and `main`'s catch-all reports that as exit `2`,
    infrastructure failed, for a mistyped flag. `0` busy-loops re-reading the
    file at full CPU. Both die here instead, with a usage message, the way
    every other malformed argv already does.
    """
    seconds = float(value)
    if seconds <= 0:
        raise argparse.ArgumentTypeError(f"must be greater than 0, not {value}")
    return seconds


def _watch(args: argparse.Namespace, out_dir: Path) -> int:
    """`saffron watch SY-1` follows one task's `events.jsonl`, rendered as the
    attended terminal printed it. With no spec id it follows every task
    directory under `out_dir` instead, through `follow_every_task`.

    `task_dir` comes from `out_dir`, the batch-tree root `main` already
    computed, read here and nowhere else. By default this opens on the
    newest task a log holds, since a spec driven twice writes both into one
    file. `--whole-log` reaches every task instead (backlog item 64), and
    `--all`, already the noisy-line flag, keeps its one meaning.
    """
    if args.task is None:
        if not out_dir.is_dir():
            print(f"watch: no batch tree at {out_dir}")
            return 1
        try:
            for line in follow_every_task(
                out_dir, verbose=args.all, interval=args.interval
            ):
                # Flushed: stdout is block-buffered off a tty, so a piped
                # follower would show nothing until 8 KB accumulate.
                print(line, flush=True)
        except KeyboardInterrupt:
            # The documented way this ends, the way `tail -f` ends.
            pass
        return 0

    task_dir = out_dir / args.task
    # `--no-follow` is this same loop with a poll that says stop the first
    # time round. Passed as a kwarg rather than a flag through `follow`, so
    # the real default stays bound in `follow`'s own signature.
    poll = {"sleep": once} if args.no_follow else {}
    try:
        for line in follow(
            task_dir,
            verbose=args.all,
            whole_log=args.whole_log,
            interval=args.interval,
            **poll,
        ):
            print(line, flush=True)
    except UnknownTask:
        print(f"watch: no task directory at {task_dir}")
        # `0`/`1`/`2` belong to *running* a task (reviewable, did not make
        # it, infrastructure failed) — watching is not running one. `2`
        # would claim the infrastructure broke when the real cause is a
        # mistyped spec id; `0` would make that typo look like a task that
        # simply has not started yet. `1` is this spec's own choice.
        return 1
    except KeyboardInterrupt:
        # The documented way this ends, the way `tail -f` ends: interrupted,
        # not on a detected finish (out of scope — the teardown event is not
        # a reliable end marker).
        pass
    return 0


_DIFF_LENGTH_CAVEAT = (
    "note: an overwritten diff of the same length as the one it replaced is "
    "not detected (SA-0107) — a zero break count is not stronger than that"
)


def _chains(args: argparse.Namespace, ledger: Ledger, out_dir: Path) -> int:
    """`saffron chains`: materialize the projection over the whole ledger and
    print its comparison with the checked walk. Exits 0 whatever it finds."""
    # deferred so only this command pays the graph libraries' import cost
    import saffron.chain_walk as chain_walk

    output_path = args.home / "projection.ttl"
    comparison = chain_walk.materialize_and_compare(ledger, out_dir, output_path)

    for one_break in comparison.breaks:
        print(f"chains: break task {one_break.task_id} {one_break.spec_id}")
    for reason in sorted(comparison.left_out):
        print(
            f"chains: {comparison.left_out[reason]} merged task(s) left out ({reason})"
        )
    print(
        f"chains: {comparison.compared} merged task(s) compared, "
        f"{len(comparison.breaks)} break(s)"
    )
    print(_DIFF_LENGTH_CAVEAT)
    return 0


def _guarded_gh(failures: list[str]) -> GhRunner:
    """`run_gh`, but a `gh` that cannot start is recorded instead of raised.

    A preview must not exit `2` on a machine with no `gh` (`package.py` guards
    the same case), and a scan whose GitHub refusals never ran must not print
    the same thing as one that ran them and found nothing (§5.4).
    """

    def gh(argv: list[str]) -> subprocess.CompletedProcess[str]:
        try:
            return run_gh(argv)
        except OSError as exc:
            failures.append(str(exc))
            return subprocess.CompletedProcess(argv, 127, "", str(exc))

    return gh


def _print_reconcile_summary(result: ReconcileResult) -> None:
    """What `reconcile` changed, by task id."""
    buckets = (
        ("MERGED", result.merged),
        ("REJECTED", result.rejected),
        ("CHANGES_REQUESTED", result.changes_requested),
        ("APPROVED", result.approved),
        # `orphaned` counted toward "something moved" below while having no
        # line of its own, so a resolution that only orphaned printed nothing
        # at all — not the ids, not "nothing moved". `saffron queue` never
        # orphans, so the only caller that reaches this is the unattended
        # night, which is the one with nobody watching.
        ("ORPHANED", result.orphaned),
    )
    for label, ids in buckets:
        for task_id in ids:
            print(f"reconcile: task {task_id} → {label}")
    for task_id in result.unasked:
        print(f"reconcile: task {task_id} could not be asked about")
    for left in result.left:
        print(
            f"reconcile: task {left.task_id}'s pull request merged off the "
            f"default branch, into {left.base}"
        )
    # Each `Regated` is matched to a head-moved line by task and head
    # together, never by either alone (backlog item 97).
    by_task_head = {(r.task_id, r.head): r for r in result.regated}

    def count(regate: Regated) -> str:
        if regate.new_failures:
            return f"new failures: {regate.new_failures}"
        return "no new failures"

    taken = set()
    for moved in result.head_moved:
        regate = by_task_head.get((moved.task_id, moved.head))
        if regate is not None:
            taken.add((regate.task_id, regate.head))
            ending = f"; re-gated, {count(regate)}"
        else:
            ending = "; no gate judged that tree"
        print(
            f"reconcile: task {moved.task_id}'s pull request head differs from what "
            f"PACKAGE pushed ({moved.packaged[:12]}..{moved.head[:12]}){ending}"
        )
    for regate in result.regated:
        if (regate.task_id, regate.head) in taken:
            continue
        print(
            f"reconcile: task {regate.task_id}'s pull request head "
            f"{regate.head[:12]} re-gated, {count(regate)}"
        )
    # Silence read identically to "there was nothing to ask about". A run
    # that asked and found every answer unchanged now says which it was.
    if not any(
        (
            result.merged,
            result.rejected,
            result.changes_requested,
            result.approved,
            result.orphaned,
            result.unasked,
            result.left,
            result.head_moved,
            result.regated,
        )
    ):
        print("reconcile: nothing moved")


_GH_REFUSALS_SKIPPED = (
    "the open-pull-request and touches-overlap refusals did not run, so the "
    "refusal list above is incomplete"
)


def _print_queue(
    candidates: list[Candidate],
    refusals: list[Refusal],
    repo_slug: str | None,
    root: Path,
    gh_failures: list[str],
    policy_unread: Sequence[str] = (),
) -> None:
    # Paths are printed relative to the export root because the export is a
    # temporary directory already deleted by the time this runs — an absolute
    # one names a file the operator cannot open, and a refusal that failed to
    # parse has no spec id to fall back on.
    print(f"queue: {len(candidates)} candidate(s)")
    for candidate in candidates:
        print(
            f"  {candidate.spec.id:<10} priority={candidate.spec.priority}  "
            f"{candidate.path.relative_to(root)}"
        )
    print(f"refusals: {len(refusals)}")
    for refusal in refusals:
        # A dangling `saffron:retired-by` marker (`SA-0027`) names a
        # repo-relative path from the mirror, never exported under `root` at
        # all — `relative_to` raises on it, and the raw path is still a real
        # answer, not a fallback worth hiding.
        try:
            shown = refusal.path.relative_to(root)
        except ValueError:
            shown = refusal.path
        print(f"  {shown}: {refusal.reason}")
    _print_scan_gaps(repo_slug, gh_failures, policy_unread)


def _print_scan_gaps(
    repo_slug: str | None,
    gh_failures: list[str],
    policy_unread: Sequence[str] = (),
) -> None:
    """Which of the scan's refusals never ran, for either caller.

    Shared by `queue` and `batch` rather than living inside `_print_queue`,
    because the unattended caller is the one that needs it most and prints no
    queue at all. A night whose `gh` could not start never checked the open
    pull request or touches-overlap refusals, and a night whose `policy.yaml`
    could not be read at `base_sha` never checked the protected list — in both
    cases the scan resolved fewer refusals than it appears to have, and in the
    morning there is nothing else to say so.
    """
    if repo_slug is None:
        _print_skipped(
            "no GitHub slug could be read from the remote", _GH_REFUSALS_SKIPPED
        )
    elif gh_failures:
        _print_skipped(f"gh could not be run ({gh_failures[0]})", _GH_REFUSALS_SKIPPED)
    if policy_unread:
        # Not a refusal that found nothing: one that never ran. The same
        # distinction `_print_skipped` draws for a `gh` that could not start.
        # The reason is deliberately not interpolated: it carries the export's
        # own path, which is a temp directory already deleted by the time this
        # prints — the same reason every path above is relativised.
        _print_skipped(
            "policy.yaml at this base_sha could not be read",
            "no spec was checked against the protected list, so the refusal "
            "list above is incomplete",
        )


def _print_skipped(because: str, consequence: str) -> None:
    """One line saying a refusal never ran, and which one.

    The consequence is a required parameter rather than a constant in the
    string: a note that names the wrong refusals is the defect this whole gate
    exists to remove, one level up (§5.4), and a default would hand the next
    caller the `gh` clause without it having read one.
    """
    print(f"note: {because} — {consequence}")


if __name__ == "__main__":
    raise SystemExit(main())
