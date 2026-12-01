"""The operator's only entry point, so it gets at least one end-to-end test."""

import argparse
import ast
import functools
import hashlib
import inspect
import ipaddress
import json
import os
import re
import shutil
import subprocess
import tempfile
import typing
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from saffron import (
    cli,
    end_review,
    follow_up,
    intake,
    preflight,
    qualify,
    spec_review,
    task,
)
from saffron.agents import context
from saffron.agents.findings import Finding
from saffron.batch import StopReason
from saffron.cell import proxy, runtime, session
from saffron.cell.runtimes import apple, podman
from saffron.cell.session import CellOutcome
from saffron.cli import main
from saffron.events import (
    FAMILIES,
    Ceilings,
    PhaseStart,
    Preflight,
    describe,
    read_log,
)
from saffron.intake import RETIRED_DIRNAME
from saffron.ledger import Ledger, TaskState
from saffron.phases import implement, package, review
from saffron.reconcile import HeadMoved, ReconcileResult
from saffron.record.fold import fold
from saffron.record.memory import MemoryRecord
from saffron.record.routed import RoutedRecord
from saffron.repos.mirror import GitError
from saffron.repos.policy import Policy, load_policy
from saffron.scheduler import Candidate, Refusal
from saffron.scheduler import _branch as spec_branch
from tests.conftest import HostToolExecInTest
from tests.test_batch import MintDouble
from tests.test_preflight import _stub_prepare
from tests.test_replay import target  # noqa: F401 — a pytest fixture, used by name


@pytest.fixture(autouse=True)
def a_token(monkeypatch):
    """`_run_cell` refuses without one; only the guard's own test unsets it."""
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "sk-test")


def _git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def _repo_with_commit(path):
    path.mkdir()
    _git(path, "init", "-q")
    (path / "f.txt").write_text("a\n")
    _git(path, "add", "-A")
    _git(path, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "first")
    return path


def _rev_parse(repo, ref):
    return _git(repo, "rev-parse", ref)


def _namespace(repo, tmp_path):
    spec = tmp_path / "SY-1.md"
    spec.write_text(
        "---\nid: SY-1\ntitle: One\ntype: feature\ntouches: ['src/**']\n---\n\n"
        "## Acceptance criteria\n- [ ] it works\n"
    )
    return argparse.Namespace(
        repo=repo,
        spec=spec,
        home=tmp_path / "home",
        budget=None,
        max_attempts=None,
        max_turns=None,
    )


def test_replay_from_the_command_line_lands_everything_under_home(
    target,  # noqa: F811 — the imported fixture, injected by pytest
    tmp_path,
    capsys,
):
    home = tmp_path / "home"

    assert main(["--home", str(home), "replay", str(target), "7"]) == 0

    assert (home / "mirrors").is_dir()
    assert (home / "ledger.db").is_file()
    out_dir = home / "batches" / "v0"
    assert (out_dir / "SY-9001" / "pr_body.md").is_file()
    assert (out_dir / "index.html").is_file()
    assert "SY-9001" in capsys.readouterr().out


def test_the_exit_code_distinguishes_the_terminal_states(monkeypatch, tmp_path):
    """A script reads the exit code and nothing else: 0 reviewable, 2 the
    infrastructure failed, 1 the task did not make it (§3.3)."""
    from saffron import cli

    spec = tmp_path / "SY-1.md"
    spec.write_text(
        "---\nid: SY-1\ntitle: One\ntype: feature\ntouches: ['src/**']\n---\n\n"
        "## Acceptance criteria\n- [ ] it works\n"
    )
    monkeypatch.setattr("saffron.repos.mirror.ensure_mirror", lambda repo, at: at)
    monkeypatch.setattr(
        "saffron.phases.package.real_remote", lambda repo: "https://github.com/o/r.git"
    )
    monkeypatch.setattr(
        "saffron.phases.package.fetch_default_branch",
        lambda mirror, url: ("main", "a" * 40),
    )

    # PACKAGE is wired in behind READY_FOR_REVIEW and has its own tests; what
    # this one asserts is the exit code the wiring produces.
    monkeypatch.setattr(
        cli.package_phase,
        "package",
        lambda outcome, **kwargs: package.PackageResult(
            state="READY_FOR_REVIEW", pr_url="https://github.com/o/r/pull/1"
        ),
    )

    states = iter(["READY_FOR_REVIEW", "EXHAUSTED", "PREFLIGHT_FAILED"])
    monkeypatch.setattr(
        task,
        "run_one_cell",
        lambda *a, **k: session.CellOutcome(
            state=next(states), task_id=1, run_id=1, task_dir=tmp_path
        ),
    )

    argv = ["--home", str(tmp_path / "home"), "cell", str(spec)]
    assert [cli.main(argv), cli.main(argv), cli.main(argv)] == [0, 1, 2]

    # A driver crash is an infrastructure abort too. Without a handler it exits
    # 1 — the code that means "the task did not make it", i.e. the abort reading
    # as an ordinary task outcome.
    def _crash(*_a, **_k):
        raise session.CellSessionError("the turn returned no session_id")

    monkeypatch.setattr(task, "run_one_cell", _crash)
    assert cli.main(argv) == 2


def test_a_provider_that_served_nothing_exits_2_and_a_task_that_failed_exits_1(
    monkeypatch, tmp_path
):
    """`PROVIDER_UNREACHABLE` is an infrastructure failure, not the task's
    (b-031ac2): it exits 2, the same as `PREFLIGHT_FAILED` or `GATE_ERROR`,
    while an ordinary `NOT_IMPLEMENTED` still exits 1."""
    spec = tmp_path / "SY-1.md"
    spec.write_text(
        "---\nid: SY-1\ntitle: One\ntype: feature\ntouches: ['src/**']\n---\n\n"
        "## Acceptance criteria\n- [ ] it works\n"
    )
    monkeypatch.setattr("saffron.repos.mirror.ensure_mirror", lambda repo, at: at)
    monkeypatch.setattr(
        "saffron.phases.package.real_remote", lambda repo: "https://github.com/o/r.git"
    )
    monkeypatch.setattr(
        "saffron.phases.package.fetch_default_branch",
        lambda mirror, url: ("main", "a" * 40),
    )

    states = iter(["PROVIDER_UNREACHABLE", "NOT_IMPLEMENTED"])
    monkeypatch.setattr(
        task,
        "run_one_cell",
        lambda *a, **k: session.CellOutcome(
            state=next(states), task_id=1, run_id=1, task_dir=tmp_path
        ),
    )

    argv = ["--home", str(tmp_path / "home"), "cell", str(spec)]
    assert [cli.main(argv), cli.main(argv)] == [2, 1]


def test_an_unpackaged_task_names_the_branch_its_work_was_pushed_to(
    monkeypatch, tmp_path, capsys
):
    """The operator's only route back to work PACKAGE never packaged is
    knowing the batch tree exists. After `push_unpackaged_work`, it is one
    line of output — and `saffron cell` still exits 1 for it, as it does for
    a push that failed (§3.3)."""
    from saffron import cli

    spec = tmp_path / "SY-3.md"
    spec.write_text(
        "---\nid: SY-3\ntitle: Three\ntype: feature\ntouches: ['src/**']\n---\n\n"
        "## Acceptance criteria\n- [ ] it works\n"
    )
    monkeypatch.setattr("saffron.repos.mirror.ensure_mirror", lambda repo, at: at)
    monkeypatch.setattr(
        "saffron.phases.package.real_remote", lambda repo: "https://github.com/o/r.git"
    )
    monkeypatch.setattr(
        "saffron.phases.package.fetch_default_branch",
        lambda mirror, url: ("main", "a" * 40),
    )
    monkeypatch.setattr(
        cli.package_phase,
        "push_unpackaged_work",
        lambda *a, **k: package.PushResult(
            pushed=True,
            branch="saffron/SY-3",
            pushed_sha="b" * 40,
            note=f"pushed saffron/SY-3 @ {'b' * 12}",
        ),
    )
    monkeypatch.setattr(
        task,
        "run_one_cell",
        lambda *a, **k: session.CellOutcome(
            state="EXHAUSTED", task_id=1, run_id=1, task_dir=tmp_path
        ),
    )

    argv = ["--home", str(tmp_path / "home"), "cell", str(spec)]
    assert cli.main(argv) == 1

    printed = capsys.readouterr().out
    assert "saffron/SY-3" in printed
    assert "b" * 12 in printed
    assert "SY-3" in printed and "EXHAUSTED" in printed


def test_no_signature_in_the_package_still_takes_a_watch():
    """`SA-0031` migrated `cell/session.py`'s own 64 call sites off a bare
    `watch(str)` callback onto `emit(Event)`; this spec finishes the seam for
    the two files that were left behind. No function anywhere in `saffron/`
    may still take a parameter named `watch`, and neither
    `saffron/phases/package.py` nor `saffron/cli.py` may still call one."""
    import ast

    root = Path(cli.__file__).resolve().parent

    for path in root.rglob("*.py"):
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            # `ast.Lambda` is in the walk because this spec's own `emit`
            # defaults are lambdas: a lambda is the shape a `watch` parameter
            # would come back in, and without it one passed this test.
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
                names = {
                    arg.arg
                    for arg in (
                        *node.args.posonlyargs,
                        *node.args.args,
                        *node.args.kwonlyargs,
                    )
                }
                assert "watch" not in names, (
                    f"{path.relative_to(root)}:{getattr(node, 'name', '<lambda>')} "
                    "still takes watch"
                )

    # Calls, parsed — not the substring `watch(`, which a comment recalling
    # "the old `watch(str)` callback" would fail while changing nothing.
    for path in (root / "phases" / "package.py", Path(cli.__file__)):
        for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
            if not isinstance(node, ast.Call):
                continue
            called = node.func
            name = (
                called.id
                if isinstance(called, ast.Name)
                else called.attr
                if isinstance(called, ast.Attribute)
                else ""
            )
            assert name != "watch", f"{path.name}:{node.lineno} still calls watch"


def test_package_events_land_in_the_runs_own_log(monkeypatch, tmp_path):
    """`cli.py` builds one `emit` fan-out and hands the identical object to
    both `run_one_cell` and `package()`, so PACKAGE's own events reach the
    same `events.jsonl` as everything else in the run — not merely the
    terminal, which the old free-string `watch(...)` already reached."""
    spec = tmp_path / "SY-1.md"
    spec.write_text(
        "---\nid: SY-1\ntitle: One\ntype: feature\ntouches: ['src/**']\n---\n\n"
        "## Acceptance criteria\n- [ ] it works\n"
    )
    monkeypatch.setattr("saffron.repos.mirror.ensure_mirror", lambda repo, at: at)
    monkeypatch.setattr(
        "saffron.phases.package.real_remote", lambda repo: "https://github.com/o/r.git"
    )
    monkeypatch.setattr(
        "saffron.phases.package.fetch_default_branch",
        lambda mirror, url: ("main", "a" * 40),
    )

    captured: list = []

    def _fake_run_one_cell(cell_spec, **kwargs):
        emit = kwargs["emit"]
        captured.append(emit)
        emit(
            Preflight(
                timestamp=1.0,
                spec_id=cell_spec.spec_id,
                step="cell_up",
                detail="from run_one_cell",
            )
        )
        return session.CellOutcome(
            state="READY_FOR_REVIEW", task_id=1, run_id=1, task_dir=tmp_path
        )

    def _fake_package(outcome, **kwargs):
        emit = kwargs["emit"]
        captured.append(emit)
        emit(
            PhaseStart(
                timestamp=2.0,
                spec_id=kwargs["spec"].id,
                phase="PACKAGE",
                label="PACKAGE",
                detail="from package",
            )
        )
        return package.PackageResult(
            state="READY_FOR_REVIEW", pr_url="https://github.com/o/r/pull/1"
        )

    monkeypatch.setattr(task, "run_one_cell", _fake_run_one_cell)
    monkeypatch.setattr(cli.package_phase, "package", _fake_package)

    home = tmp_path / "home"
    assert cli.main(["--home", str(home), "cell", str(spec)]) == 0

    # The same object, not two lookalikes: proof it was built once and shared.
    assert len(captured) == 2 and captured[0] is captured[1]

    events = read_log(home / "batches" / "v0" / "SY-1")
    details = [
        event.detail for event in events if isinstance(event, Preflight | PhaseStart)
    ]
    assert "from run_one_cell" in details
    assert "from package" in details


def test_a_setup_failure_before_the_cell_exits_two_as_well(monkeypatch, tmp_path):
    """Everything the setup path raises — an unreadable spec or policy, a mirror
    that will not clone, a repo with no HEAD — happens before a cell exists and
    is the same infrastructure failure. Unhandled it is a traceback and a 1."""
    from saffron import cli
    from saffron.repos.mirror import GitError
    from saffron.repos.policy import PolicyError

    spec = tmp_path / "SY-2.md"
    spec.write_text(
        "---\nid: SY-2\ntitle: Two\ntype: feature\ntouches: ['src/**']\n---\n\n"
        "## Acceptance criteria\n- [ ] it works\n"
    )
    monkeypatch.setattr("saffron.repos.mirror.ensure_mirror", lambda repo, at: at)
    monkeypatch.setattr(
        "saffron.phases.package.real_remote", lambda repo: "https://github.com/o/r.git"
    )
    monkeypatch.setattr(
        "saffron.phases.package.fetch_default_branch",
        lambda mirror, url: ("main", "a" * 40),
    )
    argv = ["--home", str(tmp_path / "home"), "cell", str(spec)]

    for broke in (
        PolicyError("policy.yaml declares a gate that is not executable"),
        GitError("the mirror could not be cloned"),
        subprocess.CalledProcessError(128, "git rev-parse HEAD"),
    ):

        def _raise(*_a, _broke=broke, **_k):
            raise _broke

        monkeypatch.setattr(task, "run_one_cell", _raise)
        assert cli.main(argv) == 2

    # Including the ones no tuple would have named: an OSError, a sqlite3
    # error, a pydantic failure from an SDK shape change.
    for broke in (OSError("no such device"), ValueError("not the shape")):

        def _raise_other(*_a, _broke=broke, **_k):
            raise _broke

        monkeypatch.setattr(task, "run_one_cell", _raise_other)
        assert cli.main(argv) == 2

    # And the spec itself, which is read before `run_one_cell` is ever called.
    bad = tmp_path / "SY-3.md"
    bad.write_text("no frontmatter here\n")
    assert cli.main(["--home", str(tmp_path / "home"), "cell", str(bad)]) == 2


def test_a_package_that_fails_and_one_that_breaks_exit_differently(
    monkeypatch, tmp_path
):
    """MERGE_FAILED is the task's problem (1); a PackageError is the
    toolchain's (2). Collapsing them would send an operator to read a diff
    when the real failure was their credentials."""
    from saffron import cli

    spec = tmp_path / "SY-3.md"
    spec.write_text(
        "---\nid: SY-3\ntitle: Three\ntype: feature\ntouches: ['src/**']\n---\n\n"
        "## Acceptance criteria\n- [ ] it works\n"
    )
    monkeypatch.setattr("saffron.repos.mirror.ensure_mirror", lambda repo, at: at)
    monkeypatch.setattr(
        "saffron.phases.package.real_remote", lambda repo: "https://github.com/o/r.git"
    )
    monkeypatch.setattr(
        "saffron.phases.package.fetch_default_branch",
        lambda mirror, url: ("main", "a" * 40),
    )
    monkeypatch.setattr(
        task,
        "run_one_cell",
        lambda *a, **k: session.CellOutcome(
            state="READY_FOR_REVIEW", task_id=1, run_id=1, task_dir=tmp_path
        ),
    )
    argv = ["--home", str(tmp_path / "home"), "cell", str(spec)]

    monkeypatch.setattr(
        cli.package_phase,
        "package",
        lambda outcome, **kwargs: package.PackageResult(
            state="MERGE_FAILED", note="conflicts with main"
        ),
    )
    assert cli.main(argv) == 1

    def _broke(outcome, **kwargs):
        raise package.PackageError("gh is unavailable")

    monkeypatch.setattr(cli.package_phase, "package", _broke)
    assert cli.main(argv) == 2


def test_a_non_github_origin_fails_before_the_cell_starts(tmp_path, monkeypatch):
    """`package` needs the slug and does not reach it until the budget is
    spent, so the refusal belongs beside the unreachable-remote one (§5.1)."""
    repo = _repo_with_commit(tmp_path / "repo")
    _git(repo, "remote", "add", "origin", "git@gitlab.com:group/owner/repo.git")

    started = False

    def _started(*_a, **_k):
        nonlocal started
        started = True
        raise SystemExit(0)

    monkeypatch.setattr("saffron.task.run_one_cell", _started)
    # Matched, not merely typed: a `fetch_default_branch` that reached gitlab
    # and failed raises the same class, and would pass a bare `raises`.
    with pytest.raises(package.PackageError, match="cannot read owner/repo"):
        cli._run_cell(
            _namespace(repo, tmp_path), Ledger(tmp_path / "l.db"), tmp_path / "out"
        )
    assert not started


def _local_origin(tmp_path):
    """A repo whose origin is a bare clone on disk. `_run_cell` fetches the
    default branch for real, so a github.com URL would reach the network."""
    repo = _repo_with_commit(tmp_path / "repo")
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(repo), str(remote)], check=True)
    _git(repo, "remote", "add", "origin", str(remote))
    return repo


def _push_parent_branch(repo, branch, *, content="the parent's work\n"):
    """A real branch on the real origin, at a real commit. `_resolve_stacked_on`
    fetches the parent rather than trusting the ledger's recorded sha, so a
    parent that exists only as a ledger row is not a parent."""
    was = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    _git(repo, "checkout", "-q", "-b", branch)
    (repo / f"{branch.replace('/', '-')}.txt").write_text(content)
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", branch)
    head = _rev_parse(repo, "HEAD")
    _git(repo, "push", "-q", "origin", branch)
    _git(repo, "checkout", "-q", was)
    return head


def _push_stacked_branch(repo, branch, from_ref, *, content=""):
    """`_push_parent_branch`, cut from `from_ref` rather than the current
    branch. Left checked out, so a caller can cut the next one from this
    branch's own head in turn (b-1572e7)."""
    _git(repo, "checkout", "-q", from_ref)
    _git(repo, "checkout", "-q", "-b", branch)
    (repo / f"{branch.replace('/', '-')}.txt").write_text(content or f"{branch}\n")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", branch)
    head = _rev_parse(repo, "HEAD")
    _git(repo, "push", "-q", "origin", branch)
    return head


def _mirror_of(tmp_path, repo, *, name="resolver.git"):
    """The pair `_resolve_stacked_on` needs, built the way `_run_cell` builds
    them: a real bare mirror and the origin url it fetches from."""
    from saffron.repos import mirror as git_mirror

    return git_mirror.ensure_mirror(repo, tmp_path / name), package.real_remote(repo)


def _local_origin_with_policy(tmp_path, policy_yaml, *, dirname="repo-protected"):
    """`_local_origin`, plus a real `.saffron/policy.yaml` committed *before*
    the bare clone is cut — the same ordering `_repo_with_spec` uses, and for
    the same reason: `base_sha` is the remote's head, so a file added after
    the clone would never reach the export `_run_cell` reads it from."""
    repo = _repo_with_commit(tmp_path / dirname)
    (repo / ".saffron").mkdir()
    (repo / ".saffron" / "policy.yaml").write_text(policy_yaml)
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "policy")
    remote = tmp_path / f"{dirname}-remote.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(repo), str(remote)], check=True)
    _git(repo, "remote", "add", "origin", str(remote))
    # The working copy's policy is then made to disagree with the committed
    # one. Without this the two reads are indistinguishable, and rewriting
    # the export read to a working-copy read — backlog items 13 and 15, the
    # exact mistake `SA-0023`'s own notes name twice — leaves the suite
    # green. Measured: it did, until this line.
    (repo / ".saffron" / "policy.yaml").write_text(
        "gates: {}\nprotected: []\nintegrity:\n  test_paths: ['tests/**']\n"
    )
    return repo


def _local_origin_with_marker(tmp_path, path, spec_id, *, dirname="repo-marked"):
    """`_local_origin_with_policy`'s shape, for a marker instead of a
    policy — committed before the bare clone is cut."""
    repo = _repo_with_commit(tmp_path / dirname)
    marker = repo / path
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(f"# saffron:retired-by {spec_id}\n")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "marker")
    remote = tmp_path / f"{dirname}-remote.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(repo), str(remote)], check=True)
    _git(repo, "remote", "add", "origin", str(remote))
    return repo


def test_a_spec_whose_touches_cannot_reach_its_own_marker_refuses_before_the_cell_starts(
    tmp_path, monkeypatch, capsys
):
    """`SA-0027`'s attended-path witness: a real marker at `base_sha` a real
    spec's `touches` do not cover, driven through the real `cli._run_cell` —
    the defect `SA-0026`'s own review fixed by hand twice (item 35)."""
    repo = _local_origin_with_marker(tmp_path, "tests/test_package.py", "SY-9")
    args = _namespace(repo, tmp_path)
    args.spec = tmp_path / "SY-9.md"
    args.spec.write_text(
        "---\nid: SY-9\ntitle: Nine\ntype: feature\ntouches: ['saffron/x.py']\n"
        "---\n\n## Acceptance criteria\n- [ ] it works\n"
    )
    monkeypatch.setattr("saffron.phases.package.github_slug", lambda _url: "o/r")
    started = False

    def _started(*_a, **_k):
        nonlocal started
        started = True
        raise SystemExit(0)

    monkeypatch.setattr("saffron.task.run_one_cell", _started)
    ledger = Ledger(tmp_path / "l.db")

    result = cli._run_cell(args, ledger, tmp_path / "out")

    assert result == 1
    assert not started  # no cell, no model call
    out = capsys.readouterr().out
    assert "tests/test_package.py" in out
    assert "saffron/x.py" in out
    # No row left behind: the refusal happened before a task ever existed.
    count = ledger._db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
    assert count == 0
    ledger.close()


def _ceiling_spec(tmp_path, **frontmatter):
    spec = tmp_path / "SY-2.md"
    declared = "".join(f"{key}: {value}\n" for key, value in frontmatter.items())
    spec.write_text(
        "---\nid: SY-2\ntitle: Two\ntype: feature\ntouches: ['src/**']\n"
        + declared
        + "---\n\n## Acceptance criteria\n- [ ] it works\n"
    )
    return spec


def _capture_cell_spec(monkeypatch, repo, tmp_path, namespace, capsys, ledger=None):
    """`ledger` is `None` for every caller before `SA-0026` — a fresh, unseeded
    one, same as always. A caller proving `depends_on` resolution needs one
    already carrying a parent's row, so it may pass its own instead."""
    captured: dict = {}

    def _capture(cell_spec, **_kwargs):
        captured["spec"] = cell_spec
        raise SystemExit(0)

    monkeypatch.setattr("saffron.phases.package.github_slug", lambda _url: "o/r")
    monkeypatch.setattr("saffron.task.run_one_cell", _capture)
    with pytest.raises(SystemExit):
        cli._run_cell(namespace, ledger or Ledger(tmp_path / "l.db"), tmp_path / "out")
    return captured["spec"], capsys.readouterr().out


def test_a_specs_own_ceilings_reach_the_cell(tmp_path, monkeypatch, capsys):
    """All three were parsed and validated and then discarded for the flags'
    defaults. `SA-0005` was stopped by the turn ceiling it could not raise,
    with more than half of the budget it *had* declared unspent."""
    repo = _local_origin(tmp_path)
    args = _namespace(repo, tmp_path)
    args.spec = _ceiling_spec(tmp_path, budget_usd=31.5, max_attempts=7, max_turns=120)

    cell_spec, printed = _capture_cell_spec(monkeypatch, repo, tmp_path, args, capsys)

    assert (cell_spec.budget_usd, cell_spec.max_attempts, cell_spec.max_turns) == (
        31.5,
        7,
        120,
    )
    assert "budget_usd=31.5 (spec)" in printed
    assert "max_turns=120 (spec)" in printed


def test_a_ceiling_the_spec_never_stated_is_not_labelled_as_the_specs(
    tmp_path, monkeypatch, capsys
):
    """A pydantic default is not a declaration. Calling it `(spec)` sends the
    operator to grep a spec file for a line that is not in it — the same
    conflation, one layer down from the argparse one."""
    repo = _local_origin(tmp_path)
    args = _namespace(repo, tmp_path)  # its spec declares no ceiling at all

    cell_spec, printed = _capture_cell_spec(monkeypatch, repo, tmp_path, args, capsys)

    assert cell_spec.max_turns == 60
    assert "max_turns=60 (default)" in printed
    assert "(spec)" not in printed


def test_a_flag_overrides_the_spec_and_says_which_it_was(tmp_path, monkeypatch, capsys):
    """The flag is how an operator re-runs a spec under a different ceiling, so
    it still wins — but which one is in force has to be visible on the way in,
    not inferred from an exit code on the way out."""
    repo = _local_origin(tmp_path)
    args = _namespace(repo, tmp_path)
    args.spec = _ceiling_spec(tmp_path, budget_usd=31.5, max_attempts=7, max_turns=120)
    args.max_turns = 40

    cell_spec, printed = _capture_cell_spec(monkeypatch, repo, tmp_path, args, capsys)

    assert cell_spec.max_turns == 40
    assert cell_spec.budget_usd == 31.5  # untouched by the one flag given
    assert "max_turns=40 (flag)" in printed
    assert "budget_usd=31.5 (spec)" in printed


def test_a_specs_declared_risk_reaches_the_cell(tmp_path, monkeypatch, capsys):
    """`SA-0005` computed `effective_risk` from `CellSpec.risk`, but nothing
    ever set it, so `effective_risk`'s first clause — set explicitly in the
    spec — could only ever see the pydantic default `standard`. The spec here
    declares `elevated`; the cell must be handed exactly that, not the field's
    default."""
    repo = _local_origin(tmp_path)
    args = _namespace(repo, tmp_path)
    args.spec = _ceiling_spec(tmp_path, risk="elevated")

    cell_spec, _printed = _capture_cell_spec(monkeypatch, repo, tmp_path, args, capsys)

    assert cell_spec.risk == "elevated"


def test_a_specs_declared_renames_reach_the_cell(tmp_path, monkeypatch, capsys):
    """`saffron cell` hands the cell the renames its spec declares."""
    repo = _local_origin(tmp_path)
    args = _namespace(repo, tmp_path)
    renames = {
        "tests/test_a.py::test_one[1]": "tests/test_a.py::test_two[1]",
        "tests/test_b.py::test_three": "tests/test_b.py::test_four",
    }
    renames_yaml = "{" + ", ".join(f"'{k}': '{v}'" for k, v in renames.items()) + "}"
    args.spec = _ceiling_spec(tmp_path, renames=renames_yaml)

    cell_spec, _printed = _capture_cell_spec(monkeypatch, repo, tmp_path, args, capsys)

    assert cell_spec.renames == renames


def test_a_specs_declared_depends_on_reaches_the_cell(tmp_path, monkeypatch, capsys):
    """`saffron cell` hands the cell `depends_on` in the spec's own declared
    order, for `parent_versions.parent_version_pairs` to read (`SA-0402`)."""
    repo = _local_origin(tmp_path)
    args = _namespace(repo, tmp_path)
    args.spec = _ceiling_spec(tmp_path, depends_on="[SA-0002, SA-0001]")

    cell_spec, _printed = _capture_cell_spec(monkeypatch, repo, tmp_path, args, capsys)

    assert cell_spec.depends_on == ["SA-0002", "SA-0001"]


def test_a_depends_on_reaches_the_cell_unstacked(tmp_path, monkeypatch, capsys):
    """`_run_cell` does consult `depends_on` now (`SA-0026`,
    `_resolve_stacked_on`) — but this repo's fresh `Ledger` has never seen
    this origin, so `resolve_repo_id` finds nothing and resolution falls
    through to unstacked, the correct answer for a repo the ledger has no
    history for. `test_a_resolvable_parent_reaches_the_cell_stacked` below is
    the seeded-ledger case this one is not."""
    repo = _local_origin(tmp_path)
    args = _namespace(repo, tmp_path)
    args.spec = _ceiling_spec(tmp_path, depends_on="[SA-0001]")

    cell_spec, _printed = _capture_cell_spec(monkeypatch, repo, tmp_path, args, capsys)

    # The `depends_on` half of the claim, not just the `stacked_on` half:
    # a field silently dropped at intake would leave this green.
    assert intake.load_spec(args.spec)[0].depends_on == ["SA-0001"]
    assert cell_spec.stacked_on is None


def test_a_resolvable_parent_reaches_the_cell_stacked(tmp_path, monkeypatch, capsys):
    """The seeded-ledger half of the claim above: a parent recorded
    `READY_FOR_REVIEW`, with its branch really pushed, resolves to a real
    `CellSpec.stacked_on` — read back through the whole of `_run_cell` from a
    ledger row and a git ref the test did not hand the resolver.

    The recorded `pushed_sha` is deliberately a commit no repository holds:
    the ledger says *which branch*, and the branch says which commit."""
    repo = _local_origin(tmp_path)
    head = _push_parent_branch(repo, "saffron/SY-9000")
    args = _namespace(repo, tmp_path)
    args.spec = _ceiling_spec(tmp_path, depends_on="[SY-9000]")

    ledger = Ledger(tmp_path / "seeded.db")
    repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
    parent = _seed_task(ledger, repo_id, spec_id="SY-9000", state="READY_FOR_REVIEW")
    ledger.record_push(parent, "d" * 40)

    cell_spec, printed = _capture_cell_spec(
        monkeypatch, repo, tmp_path, args, capsys, ledger=ledger
    )

    assert cell_spec.stacked_on == head != "d" * 40
    # Which tree a run was cut from is not in the exit code.
    assert f"stacked on saffron/SY-9000 @ {head[:12]}" in printed


def test_a_parent_branch_the_mirror_cannot_reach_is_an_unstacked_cell(
    tmp_path, monkeypatch, capsys
):
    """`ensure_mirror` fetches `+refs/*:refs/*` from the operator's local
    checkout with `--prune`, so a parent branch they do not happen to have
    locally is deleted from the mirror — this repo's own mirror had already
    lost `saffron/SA-0025` that way. The resolver fetches the branch itself;
    when there is none to fetch, the answer is an ordinary unstacked cell and
    a line saying so, never a dead run."""
    repo = _local_origin(tmp_path)
    args = _namespace(repo, tmp_path)
    args.spec = _ceiling_spec(tmp_path, depends_on="[SY-9000]")

    # Everything the ledger can say is right; the branch is simply not there.
    ledger = Ledger(tmp_path / "seeded.db")
    repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
    parent = _seed_task(ledger, repo_id, spec_id="SY-9000", state="READY_FOR_REVIEW")
    ledger.record_push(parent, "d" * 40)

    cell_spec, printed = _capture_cell_spec(
        monkeypatch, repo, tmp_path, args, capsys, ledger=ledger
    )

    assert cell_spec.stacked_on is None
    assert "unstacked: parent branch saffron/SY-9000 is gone" in printed


def _gh_by_url(urls_asked, answers):
    """A `gh` double keyed by the exact pull request url in `argv`, the shape
    `b-877e93`'s three witnesses share: each records every `gh pr view` url
    it is asked about and answers only the ones a caller declared, defaulting
    every other one to `OPEN`. `gh repo view` always answers `main`, and is
    not logged to `urls_asked` (b-72892c)."""

    def fake_gh(argv):
        if argv[:3] == ["gh", "repo", "view"]:
            return subprocess.CompletedProcess(
                argv, 0, json.dumps({"defaultBranchRef": {"name": "main"}}), ""
            )
        url = argv[3]
        urls_asked.append(url)
        answer = answers.get(url, {"state": "OPEN", "reviewDecision": None})
        return subprocess.CompletedProcess(argv, 0, json.dumps(answer), "")

    return fake_gh


def _new_parent_preflights(out_dir, spec_id, parent_id, before):
    """The `Preflight` events one `_capture_cell_spec` call added, naming
    `parent_id`. Never the ones an earlier call in the same test already
    wrote to the same `events.jsonl`."""
    events = read_log(out_dir / spec_id)[before:]
    return [
        event
        for event in events
        if isinstance(event, Preflight) and parent_id in event.detail
    ]


def test_saffron_cell_cuts_from_the_default_branch_once_its_parents_newest_task_merged_or_closed(
    tmp_path, monkeypatch, capsys
):
    """`b-877e93`: `saffron cell` reconciles the parent it stacks on, so a
    merge or a close nobody scanned for yet still cuts the child loose.
    The newest task decides, even over an older row still waiting. Only
    the parent's own tasks are ever asked about."""
    repo = _local_origin(tmp_path)
    head = _push_parent_branch(repo, "saffron/SY-9000")
    args = _namespace(repo, tmp_path)
    args.spec = _ceiling_spec(tmp_path, depends_on="[SY-9000]")

    ledger = Ledger(tmp_path / "seeded.db")
    repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
    older_pr = "https://github.com/o/r/pull/1"
    newer_pr = "https://github.com/o/r/pull/2"
    sibling_pr = "https://github.com/o/r/pull/3"
    older = _seed_task(
        ledger, repo_id, spec_id="SY-9000", state="ORPHANED", pr_url=older_pr
    )
    ledger.record_push(older, "1" * 40)
    newer = _seed_task(
        ledger, repo_id, spec_id="SY-9000", state="READY_FOR_REVIEW", pr_url=newer_pr
    )
    # A different spec whose id starts with the parent's: the filter must
    # match `SY-9000` exactly, never by prefix.
    sibling = _seed_task(
        ledger, repo_id, spec_id="SY-90001", state="READY_FOR_REVIEW", pr_url=sibling_pr
    )

    urls_asked: list[str] = []
    answers: dict[str, dict] = {}
    monkeypatch.setattr("saffron.cli.run_gh", _gh_by_url(urls_asked, answers))

    def state_of(task_id):
        row = ledger._db.execute(
            "SELECT state FROM tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
        return row["state"]

    def run_and_check(expected_state, expected_urls):
        urls_asked.clear()
        before = len(read_log(tmp_path / "out" / "SY-2"))
        cell_spec, _printed = _capture_cell_spec(
            monkeypatch, repo, tmp_path, args, capsys, ledger=ledger
        )
        assert cell_spec.stacked_on is None
        assert urls_asked == expected_urls
        assert state_of(newer) == expected_state
        lines = _new_parent_preflights(tmp_path / "out", "SY-2", "SY-9000", before)
        assert len(lines) == 1
        assert lines[0].step == "unstacked"
        assert expected_state in lines[0].detail
        for other in {"MERGED", "REJECTED", "CHANGES_REQUESTED"} - {expected_state}:
            assert other not in lines[0].detail

    # `older` stays ORPHANED through cases 1-4, asked every scan now (b-72892c).
    # 1. The newer task is READY_FOR_REVIEW, and gh answers merged.
    answers[newer_pr] = {
        "state": "MERGED",
        "reviewDecision": None,
        "baseRefName": "main",
    }
    run_and_check("MERGED", [older_pr, newer_pr])

    # 2. Nothing is reset, so the newer task is already MERGED, not asked.
    # The older one, still ORPHANED, is asked again regardless.
    run_and_check("MERGED", [older_pr])

    # 3. The newer task is APPROVED, and gh answers merged.
    ledger.set_task_state(newer, "APPROVED")
    run_and_check("MERGED", [older_pr, newer_pr])

    # 4. The newer task is READY_FOR_REVIEW, and gh answers CLOSED.
    ledger.set_task_state(newer, "READY_FOR_REVIEW")
    answers[newer_pr] = {"state": "CLOSED", "reviewDecision": None}
    run_and_check("REJECTED", [older_pr, newer_pr])

    # 5. Both tasks are READY_FOR_REVIEW. gh answers open for the older
    # one and merged for the newer one.
    ledger.set_task_state(older, "READY_FOR_REVIEW")
    ledger.set_task_state(newer, "READY_FOR_REVIEW")
    answers[older_pr] = {"state": "OPEN", "reviewDecision": None}
    answers[newer_pr] = {
        "state": "MERGED",
        "reviewDecision": None,
        "baseRefName": "main",
    }
    run_and_check("MERGED", [older_pr, newer_pr])

    assert state_of(older) == "READY_FOR_REVIEW"
    assert state_of(sibling) == "READY_FOR_REVIEW"

    # 6. A dead newest task does not decide. The older waiting task stacks.
    # The ORPHANED newer row is asked too, and here answers open (b-72892c).
    ledger.set_task_state(newer, "ORPHANED")
    answers[newer_pr] = {"state": "OPEN", "reviewDecision": None}
    urls_asked.clear()
    before = len(read_log(tmp_path / "out" / "SY-2"))
    cell_spec, _printed = _capture_cell_spec(
        monkeypatch, repo, tmp_path, args, capsys, ledger=ledger
    )
    assert cell_spec.stacked_on == head
    assert urls_asked == [older_pr, newer_pr]
    assert state_of(older) == "READY_FOR_REVIEW"
    lines = _new_parent_preflights(tmp_path / "out", "SY-2", "SY-9000", before)
    assert all(line.step != "unstacked" for line in lines)
    ledger.close()


def test_saffron_cell_stacks_on_a_parent_it_could_not_ask_about_and_says_so_once(
    tmp_path, monkeypatch, capsys
):
    """`b-877e93`: a `gh` that cannot answer must not refuse an attended run.
    It leaves the parent's task exactly as it was, and says, once, that
    GitHub could not be asked, whatever state that row keeps."""
    repo = _local_origin(tmp_path)
    head = _push_parent_branch(repo, "saffron/SY-9000")
    args = _namespace(repo, tmp_path)
    args.spec = _ceiling_spec(tmp_path, depends_on="[SY-9000]")

    ledger = Ledger(tmp_path / "seeded.db")
    repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
    older_pr = "https://github.com/o/r/pull/1"
    newer_pr = "https://github.com/o/r/pull/2"
    older = _seed_task(
        ledger, repo_id, spec_id="SY-9000", state="READY_FOR_REVIEW", pr_url=older_pr
    )
    newer = _seed_task(
        ledger, repo_id, spec_id="SY-9000", state="READY_FOR_REVIEW", pr_url=newer_pr
    )
    ledger.record_push(older, "1" * 40)
    ledger.record_push(newer, "2" * 40)

    def run_once(before):
        cell_spec, _printed = _capture_cell_spec(
            monkeypatch, repo, tmp_path, args, capsys, ledger=ledger
        )
        assert cell_spec.stacked_on == head
        return _new_parent_preflights(tmp_path / "out", "SY-2", "SY-9000", before)

    def assert_gh_line(line):
        assert line.step == "gh_unreachable"
        assert "GitHub could not be asked" in line.detail
        assert "SY-9000" in line.detail
        assert any(describe(line).startswith(f.prefix) for f in FAMILIES)

    def exit_one(_argv):
        return subprocess.CompletedProcess(_argv, 1, "", "boom")

    def cannot_start(_argv):
        raise FileNotFoundError("gh")

    def answers_undecided(_argv):
        return subprocess.CompletedProcess(
            _argv, 0, '{"state": "OPEN", "reviewDecision": "REVIEW_REQUIRED"}', ""
        )

    before = len(read_log(tmp_path / "out" / "SY-2"))
    monkeypatch.setattr("saffron.cli.run_gh", exit_one)
    lines = run_once(before)
    assert len(lines) == 1
    assert lines[0].step != "unstacked"
    assert_gh_line(lines[0])

    before = len(read_log(tmp_path / "out" / "SY-2"))
    monkeypatch.setattr("saffron.cli.run_gh", cannot_start)
    lines = run_once(before)
    assert len(lines) == 1
    assert lines[0].step != "unstacked"
    assert_gh_line(lines[0])

    before = len(read_log(tmp_path / "out" / "SY-2"))
    monkeypatch.setattr("saffron.cli.run_gh", answers_undecided)
    lines = run_once(before)
    assert lines == []

    ledger.set_task_state(newer, "CHANGES_REQUESTED")
    before = len(read_log(tmp_path / "out" / "SY-2"))
    monkeypatch.setattr("saffron.cli.run_gh", exit_one)
    lines = run_once(before)
    assert len(lines) == 2
    assert all(line.step != "unstacked" for line in lines)
    assert sum("CHANGES_REQUESTED" in line.detail for line in lines) == 1
    assert_gh_line(lines[0])
    ledger.close()


def test_saffron_cell_stacks_on_a_changes_requested_parent_and_names_the_state(
    tmp_path, monkeypatch, capsys
):
    """`b-877e93`: a `CHANGES_REQUESTED` parent still keeps its child
    stacked on the parent's branch, where the review fixes land. It says so
    once, whether this reconcile moved the task there or the ledger
    already held it there."""
    repo = _local_origin(tmp_path)
    head = _push_parent_branch(repo, "saffron/SY-9000")
    args = _namespace(repo, tmp_path)
    args.spec = _ceiling_spec(tmp_path, depends_on="[SY-9000]")

    ledger = Ledger(tmp_path / "seeded.db")
    repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
    parent_pr = "https://github.com/o/r/pull/1"
    parent = _seed_task(
        ledger, repo_id, spec_id="SY-9000", state="READY_FOR_REVIEW", pr_url=parent_pr
    )
    ledger.record_push(parent, "1" * 40)

    def fake_gh(_argv):
        return subprocess.CompletedProcess(
            _argv, 0, '{"state": "OPEN", "reviewDecision": "CHANGES_REQUESTED"}', ""
        )

    monkeypatch.setattr("saffron.cli.run_gh", fake_gh)

    for _ in range(2):
        before = len(read_log(tmp_path / "out" / "SY-2"))
        cell_spec, _printed = _capture_cell_spec(
            monkeypatch, repo, tmp_path, args, capsys, ledger=ledger
        )
        assert cell_spec.stacked_on == head
        row = ledger._db.execute(
            "SELECT state FROM tasks WHERE task_id = ?", (parent,)
        ).fetchone()
        assert row["state"] == "CHANGES_REQUESTED"
        lines = _new_parent_preflights(tmp_path / "out", "SY-2", "SY-9000", before)
        assert len(lines) == 1
        assert lines[0].step != "unstacked"
        assert "CHANGES_REQUESTED" in lines[0].detail

    ledger.close()


def test_the_cell_is_cut_from_the_branchs_head_not_the_ledgers_recorded_sha(
    tmp_path, monkeypatch, capsys
):
    """`pushed_sha` is written by PACKAGE — or, since `SA-0069`, by a push of
    unpackaged work when PACKAGE never ran. Every review fix an operator
    commits by hand moves the branch past it, so the recorded sha is a tree
    the parent's pull request no longer shows — measured on this repository:
    task 26's `pushed_sha` was a commit behind `saffron/SA-0026`'s head while
    that pull request was open. A child cut from the recorded sha spends a
    whole cell on code the operator has already amended."""
    repo = _local_origin(tmp_path)
    packaged = _push_parent_branch(repo, "saffron/SY-9000")

    args = _namespace(repo, tmp_path)
    args.spec = _ceiling_spec(tmp_path, depends_on="[SY-9000]")

    ledger = Ledger(tmp_path / "seeded.db")
    repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
    parent = _seed_task(ledger, repo_id, spec_id="SY-9000", state="READY_FOR_REVIEW")
    ledger.record_push(parent, packaged)

    # The operator's review fix, after PACKAGE recorded the push.
    _git(repo, "checkout", "-q", "saffron/SY-9000")
    (repo / "fix.txt").write_text("the operator's review fix\n")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "fix")
    reviewed = _rev_parse(repo, "HEAD")
    _git(repo, "push", "-q", "origin", "saffron/SY-9000")
    _git(repo, "checkout", "-q", "-")

    cell_spec, _printed = _capture_cell_spec(
        monkeypatch, repo, tmp_path, args, capsys, ledger=ledger
    )

    assert cell_spec.stacked_on == reviewed != packaged


def test_a_stacked_worktree_passes_its_parents_branch_to_package(
    tmp_path, monkeypatch, capsys
):
    """Criterion 4: a task whose worktree was stacked must not reach a pull
    request that is not — `parent_branch` has to travel the same path as
    `stacked_on`, all the way to the `package()` call."""
    repo = _local_origin(tmp_path)
    _push_parent_branch(repo, "saffron/SY-9000")
    args = _namespace(repo, tmp_path)
    args.spec = _ceiling_spec(tmp_path, depends_on="[SY-9000]")

    ledger = Ledger(tmp_path / "seeded.db")
    repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
    parent = _seed_task(ledger, repo_id, spec_id="SY-9000", state="READY_FOR_REVIEW")
    ledger.record_push(parent, "d" * 40)

    monkeypatch.setattr("saffron.phases.package.github_slug", lambda _url: "o/r")
    monkeypatch.setattr(
        "saffron.task.run_one_cell",
        lambda cell_spec, **k: session.CellOutcome(
            state="READY_FOR_REVIEW", task_id=1, run_id=1, task_dir=tmp_path
        ),
    )
    captured: dict = {}

    def _fake_package(outcome, **kwargs):
        captured.update(kwargs)
        return package.PackageResult(
            state="READY_FOR_REVIEW", pr_url="https://github.com/o/r/pull/1"
        )

    monkeypatch.setattr(cli.package_phase, "package", _fake_package)

    assert cli._run_cell(args, ledger, tmp_path / "out") == 0

    assert captured["parent_branch"] == "saffron/SY-9000"


def test_an_unstacked_worktree_passes_no_parent_branch_to_package(
    tmp_path, monkeypatch, capsys
):
    """The converse, and what `SA-0025`'s deleted text-search guard was
    reaching for: the parent branch is `None` on the path an operator takes
    for a spec with nothing to stack on. Asserted on the call `package()`
    actually received, so a keyword spelled some other way cannot satisfy it.
    """
    repo = _local_origin(tmp_path)
    args = _namespace(repo, tmp_path)
    args.spec = _ceiling_spec(tmp_path, depends_on="[SY-9000]")

    # Seeded, so the repo row exists and resolution genuinely runs — the
    # parent's task is `MERGED`, which needs no stacking.
    ledger = Ledger(tmp_path / "seeded.db")
    repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
    parent = _seed_task(ledger, repo_id, spec_id="SY-9000", state="MERGED")
    ledger.record_push(parent, "d" * 40)

    monkeypatch.setattr("saffron.phases.package.github_slug", lambda _url: "o/r")
    monkeypatch.setattr(
        "saffron.task.run_one_cell",
        lambda cell_spec, **k: session.CellOutcome(
            state="READY_FOR_REVIEW", task_id=1, run_id=1, task_dir=tmp_path
        ),
    )
    captured: dict = {}

    def _fake_package(outcome, **kwargs):
        captured.update(kwargs)
        return package.PackageResult(
            state="READY_FOR_REVIEW", pr_url="https://github.com/o/r/pull/1"
        )

    monkeypatch.setattr(cli.package_phase, "package", _fake_package)

    assert cli._run_cell(args, ledger, tmp_path / "out") == 0

    assert "parent_branch" in captured and captured["parent_branch"] is None


def test_only_the_first_depends_on_entry_is_a_stacking_candidate(tmp_path):
    """A parent with no task at all counts for nothing (b-1572e7): the
    first entry names one, so the resolver stacks on the second entry's
    own real, pushed head instead of staying unstacked."""
    repo = _local_origin(tmp_path)
    (repo / ".saffron" / "specs").mkdir(parents=True)
    (repo / ".saffron" / "specs" / "README.md").write_text("specs live here\n")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "saffron")
    head = _push_parent_branch(repo, "saffron/SY-2")
    base_sha = _rev_parse(repo, "HEAD")
    mirror, url = _mirror_of(tmp_path, repo)
    ledger = Ledger(tmp_path / "l.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    second = _seed_task(ledger, repo_id, spec_id="SY-2", state="READY_FOR_REVIEW")
    ledger.record_push(second, "b" * 40)

    stacked_on, parent_branch = task._resolve_stacked_on(
        ledger,
        repo_id,
        ["SY-1-parent", "SY-2"],
        mirror=mirror,
        url=url,
        base_sha=base_sha,
        spec_id="SY-1",
        emit=lambda _: None,
    )

    assert (stacked_on, parent_branch) == (head, "saffron/SY-2")
    ledger.close()


def test_which_of_a_parents_rows_supplies_the_sha_is_the_newest_waiting_one(
    tmp_path,
):
    """This repo's own ledger holds ten tasks at one `spec_id`, mixing
    `READY_FOR_REVIEW` with three `ORPHANED` (`SA-0013`) — "the parent's
    task" is not a thing that exists until this states which row wins."""
    repo = _local_origin(tmp_path)
    head = _push_parent_branch(repo, "saffron/SA-0013")
    mirror, url = _mirror_of(tmp_path, repo)
    ledger = Ledger(tmp_path / "l.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    states = [
        "QUEUED",
        "ORPHANED",
        "REJECTED",
        "ORPHANED",
        "EXHAUSTED",
        "CHANGES_REQUESTED",
        "ORPHANED",
        "GATE_ERROR",
        "READY_FOR_REVIEW",
        "NOT_IMPLEMENTED",
    ]
    assert len(states) == 10
    assert states.count("ORPHANED") == 3
    waiting_row = None
    for i, state in enumerate(states):
        task_id = _seed_task(
            ledger, repo_id, spec_id="SA-0013", state=state, spec_sha=f"{i}" * 40
        )
        ledger.record_push(task_id, str(i) * 40)
        if state == "READY_FOR_REVIEW":
            waiting_row = task_id

    stacked_on, parent_branch = task._resolve_stacked_on(
        ledger,
        repo_id,
        ["SA-0013"],
        mirror=mirror,
        url=url,
        spec_id="SA-0013",
        emit=lambda _: None,
    )

    # The only READY_FOR_REVIEW row is index 8, and it is what admits the
    # parent at all. The sha is the branch's, not that row's `pushed_sha`
    # (which is `8` * 40, a commit no repository holds).
    assert (stacked_on, parent_branch) == (head, "saffron/SA-0013")

    # ...and with that one row's state changed, the same ten rows and the
    # same real branch resolve to nothing: it is the state that decides.
    assert waiting_row is not None
    ledger.set_task_state(waiting_row, "ORPHANED")
    assert task._resolve_stacked_on(
        ledger,
        repo_id,
        ["SA-0013"],
        mirror=mirror,
        url=url,
        spec_id="SA-0013",
        emit=lambda _: None,
    ) == (None, None)
    ledger.close()


def test_the_newest_of_several_waiting_rows_wins_not_the_first(tmp_path):
    """Waiting outranks dead whatever the row order, the same precedence
    `scheduler._dependency_refusal` gives it — proven here by a row that
    would win under "first waiting" losing to a later, still-waiting one.

    The rows carry *different* branches, which a task's rows normally do not:
    since the sha is now fetched from the branch, rows sharing one branch
    resolve to one sha whichever wins, and the choice would be unobservable."""
    repo = _local_origin(tmp_path)
    first = _push_parent_branch(repo, "saffron/SY-9-first")
    newest = _push_parent_branch(repo, "saffron/SY-9-newest")
    assert first != newest
    mirror, url = _mirror_of(tmp_path, repo)

    ledger = Ledger(tmp_path / "l.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    for state, branch in [
        ("READY_FOR_REVIEW", "saffron/SY-9-first"),
        ("ORPHANED", "saffron/SY-9-orphan"),
        ("APPROVED", "saffron/SY-9-newest"),
    ]:
        task_id = _seed_task(
            ledger, repo_id, spec_id="SY-9", state=state, branch=branch
        )
        ledger.record_push(task_id, "1" * 40)

    stacked_on, branch = task._resolve_stacked_on(
        ledger,
        repo_id,
        ["SY-9"],
        mirror=mirror,
        url=url,
        spec_id="SY-9",
        emit=lambda _: None,
    )

    assert (stacked_on, branch) == (newest, "saffron/SY-9-newest")
    ledger.close()


@pytest.mark.parametrize(
    "bad_sha",
    [None, "", "not-a-sha", "abc123", "g" * 40, "a" * 40 + " ; rm -rf /"],
    ids=["absent", "empty", "short-non-hex", "too-short", "non-hex-40", "trailing"],
)
def test_an_unresolved_pushed_sha_yields_an_unstacked_cell_not_a_construction_error(
    tmp_path, bad_sha
):
    """`CellSpec.__post_init__` (`SA-0022`) raises `ValueError` on anything
    that is not `None` or a resolved sha — an operator's `saffron cell` must
    not die on a parent row this attended path cannot fully trust."""
    repo = _local_origin(tmp_path)
    # Pushed for real, so the fetch below would succeed: the only thing that
    # can refuse this row is the recorded push it does not evidence.
    _push_parent_branch(repo, "saffron/SY-9")
    mirror, url = _mirror_of(tmp_path, repo)

    ledger = Ledger(tmp_path / "l.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    task_id = _seed_task(ledger, repo_id, spec_id="SY-9", state="READY_FOR_REVIEW")
    if bad_sha is not None:
        ledger.record_push(task_id, bad_sha)

    stacked_on, parent_branch = task._resolve_stacked_on(
        ledger,
        repo_id,
        ["SY-9"],
        mirror=mirror,
        url=url,
        spec_id="SY-9",
        emit=lambda _: None,
    )

    assert (stacked_on, parent_branch) == (None, None)
    ledger.close()


def test_a_row_with_no_branch_recorded_resolves_unstacked(tmp_path):
    """`tasks.branch` is nullable (`ledger.py`), and the branch is the half
    the ledger actually contributes now — a row without one cannot name a
    parent to fetch, however good its `pushed_sha` looks."""
    repo = _local_origin(tmp_path)
    _push_parent_branch(repo, "saffron/SY-9")
    mirror, url = _mirror_of(tmp_path, repo)

    ledger = Ledger(tmp_path / "l.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    task_id = _seed_task(ledger, repo_id, spec_id="SY-9", state="READY_FOR_REVIEW")
    ledger.record_push(task_id, "1" * 40)
    ledger._db.execute("UPDATE tasks SET branch = NULL WHERE task_id = ?", (task_id,))
    ledger._db.commit()

    seen = []
    assert task._resolve_stacked_on(
        ledger,
        repo_id,
        ["SY-9"],
        mirror=mirror,
        url=url,
        spec_id="SY-9",
        emit=seen.append,
    ) == (None, None)
    # The row, not a ref that was never looked for.
    assert [describe(event) for event in seen] == [
        "unstacked: SY-9's newest waiting task records no pushed branch"
    ]
    ledger.close()


def test_a_parent_branch_that_is_gone_says_so_through_emit(tmp_path):
    """The second of the resolver's two `unstacked:` lines, and the one no
    test drove: a parent branch deleted between PACKAGE and this run. It is
    not a failure — a deleted branch has merged or been abandoned, and either
    way the default branch is the right cut — but an operator reading the
    morning's log has to be able to see why a spec with `depends_on` came out
    unstacked, which a line that only ever reached the terminal cannot tell
    them."""
    # No `_push_parent_branch`: the origin really has no `saffron/SY-9`, so
    # the fetch fails for git's own reason rather than a patched one. The
    # ledger row still looks perfect — a recorded branch and a resolved sha —
    # which is exactly the state a merged-and-deleted parent leaves behind.
    repo = _local_origin(tmp_path)
    mirror, url = _mirror_of(tmp_path, repo)

    ledger = Ledger(tmp_path / "l.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    task_id = _seed_task(ledger, repo_id, spec_id="SY-9", state="READY_FOR_REVIEW")
    ledger.record_push(task_id, "1" * 40)

    seen = []
    assert task._resolve_stacked_on(
        ledger,
        repo_id,
        ["SY-9"],
        mirror=mirror,
        url=url,
        spec_id="SY-9",
        emit=seen.append,
    ) == (None, None)
    # git's own stderr rides along in the detail, so the line is matched by
    # its head rather than whole — the branch name is the part an operator
    # needs, and the part a demotion to `print` takes away.
    assert len(seen) == 1
    assert describe(seen[0]).startswith("unstacked: parent branch saffron/SY-9 is gone")
    ledger.close()


def _chain_spec_text(spec_id, depends_on=()):
    lines = ["---", f"id: {spec_id}", "title: t", "type: chore", "priority: 3"]
    if depends_on:
        lines.append("depends_on:")
        lines += [f"  - {d}" for d in depends_on]
    lines += ["---", "", "body"]
    return "\n".join(lines) + "\n"


def _fake_gh_unreachable_for(unreachable_urls):
    """A `gh pr view` fake that fails for `unreachable_urls` and otherwise
    answers an undecided open pull request, so no row's state moves."""

    def gh(argv):
        if argv[3] in unreachable_urls:
            return subprocess.CompletedProcess(argv, 1, "", "boom")
        payload = json.dumps(
            {
                "state": "OPEN",
                "reviewDecision": None,
                "isDraft": True,
                "headRefOid": None,
            }
        )
        return subprocess.CompletedProcess(argv, 0, payload, "")

    return gh


def test_an_attended_cell_stacks_on_its_deepest_open_parent_read_at_base(tmp_path):
    """`_resolve_stacked_on` applies the scan's deepest-open-parent rule
    once a spec names two or more parents (b-1572e7). `TE-72` depends on
    `TE-73`, on `TE-71`, so `TE-72` is deepest, with neither the lowest id
    nor the highest. `TE-74` merged, `TE-75` is retired though its task
    waits, and `TE-76`'s push landed in `base_sha`. Driven both orders,
    from the ledger alone and through a `gh` blind to two parents. Then
    the deepest parent has no push, or a dead newest row. A shallower
    parent has no push. A merged parent sits beside a retired one."""
    repo = _local_origin(tmp_path)
    landed_sha = _push_parent_branch(repo, "pre-landed", content="already shipped\n")
    _git(repo, "merge", "-q", "--ff-only", "pre-landed")
    assert _rev_parse(repo, "HEAD") == landed_sha

    specs_dir = repo / ".saffron" / "specs"
    specs_dir.mkdir(parents=True)
    (specs_dir / "README.md").write_text("specs live here\n")
    (specs_dir / "p71.md").write_text(_chain_spec_text("TE-71"))
    (specs_dir / "p73.md").write_text(_chain_spec_text("TE-73", depends_on=["TE-71"]))
    (specs_dir / "p72.md").write_text(_chain_spec_text("TE-72", depends_on=["TE-73"]))
    done = specs_dir / "done"
    done.mkdir()
    (done / "p75.md").write_text(_chain_spec_text("TE-75"))
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "saffron")
    base_sha = _rev_parse(repo, "HEAD")

    # A real stack, not three siblings: each branch is cut from the
    # one before it, so the ancestor check later has something to pass.
    main_branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    heads = {}
    heads["TE-71"] = _push_stacked_branch(repo, "saffron/TE-71", main_branch)
    heads["TE-73"] = _push_stacked_branch(repo, "saffron/TE-73", "saffron/TE-71")
    heads["TE-72"] = _push_stacked_branch(repo, "saffron/TE-72", "saffron/TE-73")
    heads["TE-75"] = _push_stacked_branch(repo, "saffron/TE-75", main_branch)
    _git(repo, "checkout", "-q", main_branch)
    mirror, url = _mirror_of(tmp_path, repo)

    for order in (
        ["TE-71", "TE-72", "TE-73", "TE-74", "TE-75", "TE-76"],
        ["TE-76", "TE-75", "TE-74", "TE-73", "TE-72", "TE-71"],
    ):
        for use_gh in (False, True):
            ledger = Ledger(tmp_path / f"l-{'-'.join(order)}-{use_gh}.db")
            repo_id = _seed_repo(tmp_path, ledger, "/o")
            pr_urls = {
                spec_id: f"https://example.invalid/pull/{spec_id}"
                for spec_id in ("TE-71", "TE-72", "TE-73", "TE-76")
            }
            for spec_id in ("TE-71", "TE-72", "TE-73"):
                task_id = _seed_task(
                    ledger,
                    repo_id,
                    spec_id=spec_id,
                    state="READY_FOR_REVIEW",
                    pr_url=pr_urls[spec_id],
                    branch=f"saffron/{spec_id}",
                )
                ledger.record_push(task_id, heads[spec_id])
            _seed_task(ledger, repo_id, spec_id="TE-74", state="MERGED")
            _seed_task(ledger, repo_id, spec_id="TE-75", state="READY_FOR_REVIEW")
            landed_task = _seed_task(
                ledger,
                repo_id,
                spec_id="TE-76",
                state="READY_FOR_REVIEW",
                pr_url=pr_urls["TE-76"],
            )
            ledger.record_push(landed_task, landed_sha)

            seen = []
            gh = (
                _fake_gh_unreachable_for({pr_urls["TE-71"], pr_urls["TE-76"]})
                if use_gh
                else None
            )
            stacked_on, branch = task._resolve_stacked_on(
                ledger,
                repo_id,
                order,
                mirror=mirror,
                url=url,
                base_sha=base_sha,
                spec_id="SY-1",
                emit=seen.append,
                gh=gh,
            )

            assert (stacked_on, branch) == (heads["TE-72"], "saffron/TE-72")
            assert [e for e in seen if e.step == "unstacked"] == []
            if use_gh:
                unreachable = [e for e in seen if e.step == "gh_unreachable"]
                assert {e.detail.split("'")[0].split()[-1] for e in unreachable} == {
                    "TE-71",
                    "TE-76",
                }
            ledger.close()

    def _waiting(ledger, repo_id, spec_id, *, pushed=True, state="READY_FOR_REVIEW"):
        task_id = _seed_task(ledger, repo_id, spec_id=spec_id, state=state)
        if pushed:
            ledger.record_push(task_id, heads[spec_id])

    def _deepest_has_no_push(ledger, repo_id):
        _waiting(ledger, repo_id, "TE-71")
        _waiting(ledger, repo_id, "TE-72", pushed=False)

    def _merged_beside_retired(ledger, repo_id):
        _seed_task(ledger, repo_id, spec_id="TE-74", state="MERGED")
        _waiting(ledger, repo_id, "TE-75")

    def _shallower_has_no_push(ledger, repo_id):
        _waiting(ledger, repo_id, "TE-71", pushed=False)
        _waiting(ledger, repo_id, "TE-72")

    def _deepest_newest_row_dead(ledger, repo_id):
        _waiting(ledger, repo_id, "TE-71")
        _waiting(ledger, repo_id, "TE-72")
        _waiting(ledger, repo_id, "TE-72", pushed=False, state="EXHAUSTED")

    arrangements = (
        ("d", ["TE-72", "TE-71"], _deepest_has_no_push, (None, None)),
        ("e", ["TE-74", "TE-75"], _merged_beside_retired, (None, None)),
        (
            "f",
            ["TE-71", "TE-72"],
            _shallower_has_no_push,
            (heads["TE-72"], "saffron/TE-72"),
        ),
        (
            "g",
            ["TE-71", "TE-72"],
            _deepest_newest_row_dead,
            (heads["TE-72"], "saffron/TE-72"),
        ),
    )
    for name, order, seed, expected in arrangements:
        for use_gh in (False, True):
            ledger = Ledger(tmp_path / f"l-{name}-{use_gh}.db")
            repo_id = _seed_repo(tmp_path, ledger, "/o")
            seed(ledger, repo_id)
            seen = []
            stacked_on, branch = task._resolve_stacked_on(
                ledger,
                repo_id,
                order,
                mirror=mirror,
                url=url,
                base_sha=base_sha,
                spec_id="SY-1",
                emit=seen.append,
                gh=_fake_gh_unreachable_for(set()) if use_gh else None,
            )

            assert (stacked_on, branch) == expected, name
            unstacked = [describe(e) for e in seen if e.step == "unstacked"]
            if name == "d":
                assert unstacked == [
                    "unstacked: TE-72's newest waiting task records no pushed branch"
                ]
            else:
                assert unstacked == [], name
            ledger.close()


def _pushed_saffron_repo(tmp_path, dirname, live_specs, retired_specs=()):
    """A `_local_origin`-shaped repo whose `.saffron/specs/` is committed
    and pushed to its own origin, so `preflight.prepare_mirror`'s fetched
    default-branch head sees it too (b-1572e7). Returns `(repo,
    main_branch)`. The caller still fetches `base_sha` itself, since every
    caller here wants it only after its own further pushes."""
    repo = _repo_with_commit(tmp_path / dirname)
    remote = tmp_path / f"{dirname}-remote.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(repo), str(remote)], check=True)
    _git(repo, "remote", "add", "origin", str(remote))
    main_branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    specs_dir = repo / ".saffron" / "specs"
    specs_dir.mkdir(parents=True)
    (specs_dir / "README.md").write_text("specs live here\n")
    (repo / ".saffron" / "policy.yaml").write_text("protected: []\n")
    for name, text in live_specs:
        (specs_dir / name).write_text(text)
    if retired_specs:
        done = specs_dir / "done"
        done.mkdir()
        for name, text in retired_specs:
            (done / name).write_text(text)
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "saffron")
    _git(repo, "push", "-q", "origin", main_branch)
    return repo, main_branch


def test_an_attended_cell_whose_open_parents_lie_on_no_one_chain_is_refused_before_any_cell(
    tmp_path, monkeypatch, capsys
):
    """`run_task` with no handoff returns `Refused` before any cell
    starts in two cases (b-1572e7). Its open parents lie on no one
    chain, or an on-chain parent's fetched head is not contained in the
    deepest parent's. A parent whose recorded push is stale, but whose
    fetched head is still contained, stacks anyway. Driven from the
    ledger alone and through a `gh`."""
    monkeypatch.setattr("saffron.phases.package.github_slug", lambda _url: "o/r")

    def _no_cell(*_a, **_k):
        raise AssertionError("run_one_cell must not run for a refused task")

    # Arrangement A: `TE-91`, on `TE-90`, and `TE-92` lie on no one chain.
    # `TE-92` waits with no push and no branch.
    for use_gh in (False, True):
        repo, main_branch = _pushed_saffron_repo(
            tmp_path,
            f"repo-a-{use_gh}",
            [
                ("p90.md", _chain_spec_text("TE-90")),
                ("p91.md", _chain_spec_text("TE-91", depends_on=["TE-90"])),
            ],
        )
        head90 = _push_stacked_branch(repo, "saffron/TE-90", main_branch)
        head91 = _push_stacked_branch(repo, "saffron/TE-91", "saffron/TE-90")
        _git(repo, "checkout", "-q", main_branch)
        args = _namespace(repo, tmp_path)
        args.spec = _ceiling_spec(tmp_path, depends_on="[TE-90, TE-91, TE-92]")

        ledger = Ledger(tmp_path / f"a-{use_gh}.db")
        repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
        task91 = _seed_task(
            ledger,
            repo_id,
            spec_id="TE-91",
            state="READY_FOR_REVIEW",
            branch="saffron/TE-91",
            pr_url="https://example.invalid/pull/91",
        )
        ledger.record_push(task91, head91)
        task90 = _seed_task(ledger, repo_id, spec_id="TE-90", state="READY_FOR_REVIEW")
        ledger.record_push(task90, head90)
        _seed_task(ledger, repo_id, spec_id="TE-92", state="READY_FOR_REVIEW")

        monkeypatch.setattr("saffron.task.run_one_cell", _no_cell)
        if use_gh:
            gh = _fake_gh_unreachable_for({"https://example.invalid/pull/91"})
            monkeypatch.setattr("saffron.cli.run_gh", gh)
        else:
            monkeypatch.setattr(
                "saffron.cli.run_gh",
                lambda _argv: subprocess.CompletedProcess(_argv, 1, "", "no gh"),
            )

        assert cli._run_cell(args, ledger, tmp_path / "out") == 1
        printed = capsys.readouterr().out
        assert "refused" in printed
        assert "depends_on TE-92 is outside TE-91's depends_on chain" in printed
        ledger.close()

    # Arrangement B: `TE-93`'s branch was rebased after PACKAGE pushed,
    # so its fetched head is no longer contained in `TE-94`'s, the deepest.
    repo, main_branch = _pushed_saffron_repo(
        tmp_path,
        "repo-b",
        [
            ("p93.md", _chain_spec_text("TE-93")),
            ("p94.md", _chain_spec_text("TE-94", depends_on=["TE-93"])),
        ],
    )
    head93 = _push_stacked_branch(repo, "saffron/TE-93", main_branch)
    head94 = _push_stacked_branch(repo, "saffron/TE-94", "saffron/TE-93")
    # Rebase `TE-93` onto its own later commit, off the stack entirely.
    _git(repo, "checkout", "-q", "saffron/TE-93")
    (repo / "rebased.txt").write_text("rebased away\n")
    _git(repo, "add", "-A")
    _git(
        repo,
        "-c",
        "user.email=t@t",
        "-c",
        "user.name=T",
        "commit",
        "--amend",
        "-qm",
        "rebased",
    )
    rebased_head93 = _rev_parse(repo, "HEAD")
    assert rebased_head93 != head93
    _git(repo, "push", "-q", "--force", "origin", "saffron/TE-93")
    _git(repo, "checkout", "-q", main_branch)
    args = _namespace(repo, tmp_path)
    args.spec = _ceiling_spec(tmp_path, depends_on="[TE-93, TE-94]")

    ledger = Ledger(tmp_path / "b.db")
    repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
    task93 = _seed_task(
        ledger,
        repo_id,
        spec_id="TE-93",
        state="READY_FOR_REVIEW",
        branch="saffron/TE-93",
    )
    ledger.record_push(task93, head93)
    task94 = _seed_task(
        ledger,
        repo_id,
        spec_id="TE-94",
        state="READY_FOR_REVIEW",
        branch="saffron/TE-94",
    )
    ledger.record_push(task94, head94)
    monkeypatch.setattr("saffron.task.run_one_cell", _no_cell)
    monkeypatch.setattr(
        "saffron.cli.run_gh",
        lambda _argv: subprocess.CompletedProcess(_argv, 1, "", "no gh"),
    )

    assert cli._run_cell(args, ledger, tmp_path / "out") == 1
    printed = capsys.readouterr().out
    assert "refused" in printed
    assert "TE-93" in printed
    ledger.close()

    # Arrangement C: `TE-96`'s recorded `pushed_sha` is stale, but its
    # fetched head is still an ancestor of `TE-95`'s, cut after the fix.
    repo, main_branch = _pushed_saffron_repo(
        tmp_path,
        "repo-c",
        [
            ("p96.md", _chain_spec_text("TE-96")),
            ("p95.md", _chain_spec_text("TE-95", depends_on=["TE-96"])),
        ],
    )
    stale_head96 = _push_stacked_branch(repo, "saffron/TE-96", main_branch)
    _git(repo, "checkout", "-q", "saffron/TE-96")
    (repo / "more.txt").write_text("more review work\n")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "more")
    fresh_head96 = _rev_parse(repo, "HEAD")
    _git(repo, "push", "-q", "origin", "saffron/TE-96")
    head95 = _push_stacked_branch(repo, "saffron/TE-95", "saffron/TE-96")
    _git(repo, "checkout", "-q", main_branch)
    base_sha = _rev_parse(repo, "HEAD")
    mirror, url = _mirror_of(tmp_path, repo, name="repo-c-mirror.git")

    ledger = Ledger(tmp_path / "c.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    task96 = _seed_task(
        ledger,
        repo_id,
        spec_id="TE-96",
        state="READY_FOR_REVIEW",
        branch="saffron/TE-96",
    )
    ledger.record_push(task96, stale_head96)
    task95 = _seed_task(
        ledger,
        repo_id,
        spec_id="TE-95",
        state="READY_FOR_REVIEW",
        branch="saffron/TE-95",
    )
    ledger.record_push(task95, head95)

    stacked_on, branch = task._resolve_stacked_on(
        ledger,
        repo_id,
        ["TE-96", "TE-95"],
        mirror=mirror,
        url=url,
        base_sha=base_sha,
        spec_id="SY-1",
        emit=lambda _: None,
        gh=None,
    )

    assert (stacked_on, branch) == (head95, "saffron/TE-95")
    assert fresh_head96 != stale_head96
    ledger.close()


def _gh_open(argv):
    return subprocess.CompletedProcess(
        argv, 0, '{"state": "OPEN", "reviewDecision": null}', ""
    )


def test_a_child_of_a_rebuttal_unjudged_parent_stacks_only_on_its_latest_runs_push(
    tmp_path, monkeypatch, capsys
):
    """`SA-0330`: a parent whose chosen row is `REBUTTAL_UNJUDGED` refuses
    the child before any cell starts. The exception is a parent whose
    latest run pushed in that state, or one that already landed by
    another row. Driven through `cli._run_cell` with a `gh`, and through
    `cli._batch_runner` with none.
    """
    monkeypatch.setattr("saffron.phases.package.github_slug", lambda _url: "o/r")

    def _no_cell(*_a, **_k):
        raise AssertionError("run_one_cell must not run for a refused task")

    def _task_count(ledger):
        return ledger._db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]

    def _resolve_one_row(db, pushed, state, *, base_sha, mirror, url, gh):
        """One SY-9000 row that pushed, if at all, while `READY_FOR_REVIEW`."""
        ledger = Ledger(tmp_path / db)
        repo_id = _seed_repo(tmp_path, ledger, "/o")
        row = _seed_task(
            ledger,
            repo_id,
            spec_id="SY-9000",
            state="READY_FOR_REVIEW",
            branch="saffron/SY-9000",
        )
        if pushed is not None:
            ledger.record_push(row, pushed)
        ledger.set_task_state(row, state)
        try:
            return task._resolve_stacked_on(
                ledger,
                repo_id,
                ["SY-9000"],
                mirror=mirror,
                url=url,
                base_sha=base_sha,
                spec_id="SY-2",
                emit=lambda _: None,
                gh=gh,
            )
        finally:
            ledger.close()

    # Case 1: no push at all, carrying a pull request. Refused in both `gh`
    # modes, and no queue row is written on the unattended path.
    for use_gh in (False, True):
        repo, main_branch = _pushed_saffron_repo(
            tmp_path,
            f"repo-nopush-{use_gh}",
            [("p9000.md", _chain_spec_text("SY-9000"))],
        )
        ledger = Ledger(tmp_path / f"nopush-{use_gh}.db")
        repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
        _seed_task(
            ledger,
            repo_id,
            spec_id="SY-9000",
            state="REBUTTAL_UNJUDGED",
            pr_url="https://example.invalid/pull/nopush",
        )
        before = _task_count(ledger)
        monkeypatch.setattr("saffron.task.run_one_cell", _no_cell)

        if use_gh:
            args = _namespace(repo, tmp_path)
            args.spec = _ceiling_spec(tmp_path, depends_on="[SY-9000]")
            monkeypatch.setattr("saffron.cli.run_gh", _gh_open)
            result = cli._run_cell(args, ledger, tmp_path / "out")
            printed = capsys.readouterr().out
            assert result == 1
        else:
            from saffron.batch import run_batch
            from tests.test_batch import _ready

            mirror, url = _mirror_of(tmp_path, repo, name="nopush-mirror.git")
            base_sha = _rev_parse(repo, main_branch)
            candidate = Candidate(
                path=Path("SY-2.md"),
                spec=intake.Spec(
                    id="SY-2",
                    title="t",
                    type="feature",
                    touches=["src/**"],
                    depends_on=["SY-9000"],
                ),
                spec_sha="s" * 64,
                task_id=None,
            )
            runner = cli._batch_runner(
                pinned=task.PinnedBase(mirror=mirror, url=url, base_sha=base_sha),
                repo_id=lambda rid=repo_id: rid,
                repo=repo,
                ledger=ledger,
                out_dir=tmp_path / "out",
            )
            returned = runner(candidate)
            assert isinstance(returned, task.Refused)
            printed = returned.reason

            reason = run_batch(
                [candidate],
                ledger,
                budget_usd=50.0,
                until=None,
                runner=runner,
                rescan=lambda: [],
                readiness_check=_ready,
            )
            assert reason == "DRAINED"

        assert "SY-9000 is REBUTTAL_UNJUDGED" in printed
        assert "its latest run pushed nothing" in printed
        assert "push was refused" not in printed
        assert "unstacked" not in printed
        assert _task_count(ledger) == before
        ledger.close()

    # Case 2: a stale push, pushed while `READY_FOR_REVIEW` then moved to
    # `REBUTTAL_UNJUDGED` with no further push. Refused whether `gh` answers or cannot be reached.
    for reachable in (True, False):
        repo, main_branch = _pushed_saffron_repo(
            tmp_path,
            f"repo-stale-{reachable}",
            [("p9000.md", _chain_spec_text("SY-9000"))],
        )
        head = _push_stacked_branch(repo, "saffron/SY-9000", main_branch)
        _git(repo, "checkout", "-q", main_branch)
        args = _namespace(repo, tmp_path)
        args.spec = _ceiling_spec(tmp_path, depends_on="[SY-9000]")

        ledger = Ledger(tmp_path / f"stale-{reachable}.db")
        repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
        pr_url = "https://example.invalid/pull/stale"
        parent = _seed_task(
            ledger,
            repo_id,
            spec_id="SY-9000",
            state="READY_FOR_REVIEW",
            branch="saffron/SY-9000",
            pr_url=pr_url,
        )
        ledger.record_push(parent, head)
        ledger.set_task_state(parent, "REBUTTAL_UNJUDGED")
        before = _task_count(ledger)

        monkeypatch.setattr("saffron.task.run_one_cell", _no_cell)
        if reachable:
            monkeypatch.setattr("saffron.cli.run_gh", _gh_open)
        else:
            monkeypatch.setattr(
                "saffron.cli.run_gh", _fake_gh_unreachable_for({pr_url})
            )

        result = cli._run_cell(args, ledger, tmp_path / "out")
        printed = capsys.readouterr().out

        assert result == 1
        assert "SY-9000 is REBUTTAL_UNJUDGED" in printed
        assert "its latest run pushed nothing" in printed
        assert "push was refused" not in printed
        assert "unstacked" not in printed
        assert _task_count(ledger) == before
        ledger.close()

    # Case 2b: the same stale push, but a review fix has since moved the
    # branch further. Still refused in both `gh` modes.
    for reachable in (True, False):
        repo, main_branch = _pushed_saffron_repo(
            tmp_path,
            f"repo-stalemoved-{reachable}",
            [("p9000.md", _chain_spec_text("SY-9000"))],
        )
        recorded_head = _push_stacked_branch(repo, "saffron/SY-9000", main_branch)
        _git(repo, "checkout", "-q", "saffron/SY-9000")
        (repo / "review-fix.txt").write_text("a later review fix\n")
        _git(repo, "add", "-A")
        _git(repo, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "fix")
        _git(repo, "push", "-q", "origin", "saffron/SY-9000")
        _git(repo, "checkout", "-q", main_branch)
        args = _namespace(repo, tmp_path)
        args.spec = _ceiling_spec(tmp_path, depends_on="[SY-9000]")

        ledger = Ledger(tmp_path / f"stalemoved-{reachable}.db")
        repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
        pr_url = "https://example.invalid/pull/stalemoved"
        parent = _seed_task(
            ledger,
            repo_id,
            spec_id="SY-9000",
            state="READY_FOR_REVIEW",
            branch="saffron/SY-9000",
            pr_url=pr_url,
        )
        ledger.record_push(parent, recorded_head)
        ledger.set_task_state(parent, "REBUTTAL_UNJUDGED")

        monkeypatch.setattr("saffron.task.run_one_cell", _no_cell)
        if reachable:
            monkeypatch.setattr("saffron.cli.run_gh", _gh_open)
        else:
            monkeypatch.setattr(
                "saffron.cli.run_gh", _fake_gh_unreachable_for({pr_url})
            )

        result = cli._run_cell(args, ledger, tmp_path / "out")
        printed = capsys.readouterr().out

        assert result == 1
        assert "SY-9000 is REBUTTAL_UNJUDGED" in printed
        assert "its latest run pushed nothing" in printed
        ledger.close()

    # Case 2c: an older row fully qualifies, but a newer waiting row with
    # no push hides it. The newest waiting row must decide.
    repo, main_branch = _pushed_saffron_repo(
        tmp_path, "repo-newestnopush", [("p9000.md", _chain_spec_text("SY-9000"))]
    )
    older_head = _push_stacked_branch(repo, "saffron/SY-9000", main_branch)
    _git(repo, "checkout", "-q", main_branch)
    args = _namespace(repo, tmp_path)
    args.spec = _ceiling_spec(tmp_path, depends_on="[SY-9000]")

    ledger = Ledger(tmp_path / "newestnopush.db")
    repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
    older = _seed_task(
        ledger,
        repo_id,
        spec_id="SY-9000",
        spec_sha="older",
        state="READY_FOR_REVIEW",
        branch="saffron/SY-9000",
        pr_url="https://example.invalid/pull/older",
    )
    ledger.record_push(older, older_head)
    _seed_task(
        ledger,
        repo_id,
        spec_id="SY-9000",
        spec_sha="newer",
        state="REBUTTAL_UNJUDGED",
        pr_url="https://example.invalid/pull/newer",
    )
    monkeypatch.setattr("saffron.task.run_one_cell", _no_cell)
    monkeypatch.setattr("saffron.cli.run_gh", _gh_open)

    result = cli._run_cell(args, ledger, tmp_path / "out")
    printed = capsys.readouterr().out
    assert result == 1
    assert "SY-9000 is REBUTTAL_UNJUDGED" in printed
    assert "its latest run pushed nothing" in printed
    ledger.close()

    # Case 2e: Case 2c with no `gh`, where the waiting rows alone choose. The
    # newest waiting row must decide on that path too.
    repo, main_branch = _pushed_saffron_repo(
        tmp_path, "repo-newestnopush-nogh", [("p9000.md", _chain_spec_text("SY-9000"))]
    )
    older_head = _push_stacked_branch(repo, "saffron/SY-9000", main_branch)
    _git(repo, "checkout", "-q", main_branch)
    base_sha = _rev_parse(repo, main_branch)
    mirror, url = _mirror_of(tmp_path, repo, name="newestnopush-nogh-mirror.git")

    ledger = Ledger(tmp_path / "newestnopush-nogh.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    older = _seed_task(
        ledger,
        repo_id,
        spec_id="SY-9000",
        spec_sha="older",
        state="READY_FOR_REVIEW",
        branch="saffron/SY-9000",
    )
    ledger.record_push(older, older_head)
    _seed_task(
        ledger, repo_id, spec_id="SY-9000", spec_sha="newer", state="REBUTTAL_UNJUDGED"
    )
    with pytest.raises(task._StackingRefused, match="its latest run pushed nothing"):
        task._resolve_stacked_on(
            ledger,
            repo_id,
            ["SY-9000"],
            mirror=mirror,
            url=url,
            base_sha=base_sha,
            spec_id="SY-2",
            emit=lambda _: None,
            gh=None,
        )
    ledger.close()

    # Case 2d: a stale push with no `base_sha` at all, so landedness
    # cannot be checked. Still refused, never treated as landed by default.
    repo, main_branch = _pushed_saffron_repo(
        tmp_path, "repo-nobase", [("p9000.md", _chain_spec_text("SY-9000"))]
    )
    head = _push_stacked_branch(repo, "saffron/SY-9000", main_branch)
    _git(repo, "checkout", "-q", main_branch)
    mirror, url = _mirror_of(tmp_path, repo, name="nobase-mirror.git")

    ledger = Ledger(tmp_path / "nobase.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    parent = _seed_task(
        ledger,
        repo_id,
        spec_id="SY-9000",
        state="READY_FOR_REVIEW",
        branch="saffron/SY-9000",
    )
    ledger.record_push(parent, head)
    ledger.set_task_state(parent, "REBUTTAL_UNJUDGED")

    with pytest.raises(task._StackingRefused) as excinfo:
        task._resolve_stacked_on(
            ledger,
            repo_id,
            ["SY-9000"],
            mirror=mirror,
            url=url,
            spec_id="SY-2",
            emit=lambda _: None,
            gh=None,
        )
    assert "SY-9000 is REBUTTAL_UNJUDGED" in excinfo.value.reason
    assert "its latest run pushed nothing" in excinfo.value.reason
    ledger.close()

    # Case 3: a landed parent, another row for the same spec merged, keeps
    # the path it takes, even though the chosen row's push is stale.
    repo, main_branch = _pushed_saffron_repo(
        tmp_path, "repo-landed", [("p9000.md", _chain_spec_text("SY-9000"))]
    )
    head = _push_stacked_branch(repo, "saffron/SY-9000", main_branch)
    _git(repo, "checkout", "-q", main_branch)
    args = _namespace(repo, tmp_path)
    args.spec = _ceiling_spec(tmp_path, depends_on="[SY-9000]")

    ledger = Ledger(tmp_path / "landed.db")
    repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
    _seed_task(ledger, repo_id, spec_id="SY-9000", state="MERGED")
    stale = _seed_task(
        ledger,
        repo_id,
        spec_id="SY-9000",
        state="READY_FOR_REVIEW",
        branch="saffron/SY-9000",
        pr_url="https://example.invalid/pull/landed",
    )
    ledger.record_push(stale, head)
    ledger.set_task_state(stale, "REBUTTAL_UNJUDGED")
    monkeypatch.setattr("saffron.cli.run_gh", _gh_open)

    cell_spec, printed = _capture_cell_spec(
        monkeypatch, repo, tmp_path, args, capsys, ledger=ledger
    )
    assert cell_spec.stacked_on == head
    assert "refused" not in printed
    ledger.close()

    # Case 3b: the same landed-by-another-row parent, read with no `gh` at
    # all, through `_resolve_stacked_on` directly.
    repo, main_branch = _pushed_saffron_repo(
        tmp_path, "repo-landed-nogh", [("p9000.md", _chain_spec_text("SY-9000"))]
    )
    head = _push_stacked_branch(repo, "saffron/SY-9000", main_branch)
    _git(repo, "checkout", "-q", main_branch)
    base_sha = _rev_parse(repo, main_branch)
    mirror, url = _mirror_of(tmp_path, repo, name="landed-nogh-mirror.git")

    ledger = Ledger(tmp_path / "landed-nogh.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    _seed_task(ledger, repo_id, spec_id="SY-9000", state="MERGED")
    stale = _seed_task(
        ledger,
        repo_id,
        spec_id="SY-9000",
        state="READY_FOR_REVIEW",
        branch="saffron/SY-9000",
    )
    ledger.record_push(stale, head)
    ledger.set_task_state(stale, "REBUTTAL_UNJUDGED")

    stacked_on, branch = task._resolve_stacked_on(
        ledger,
        repo_id,
        ["SY-9000"],
        mirror=mirror,
        url=url,
        base_sha=base_sha,
        spec_id="SY-2",
        emit=lambda _: None,
        gh=None,
    )
    assert (stacked_on, branch) == (head, "saffron/SY-9000")
    ledger.close()

    # Case 3c: landed by a retirement marker at `base_sha`, instead of a
    # `MERGED` row.
    repo, main_branch = _pushed_saffron_repo(
        tmp_path,
        "repo-retired",
        [],
        retired_specs=[("p9000.md", _chain_spec_text("SY-9000"))],
    )
    head = _push_stacked_branch(repo, "saffron/SY-9000", main_branch)
    _git(repo, "checkout", "-q", main_branch)
    base_sha = _rev_parse(repo, main_branch)
    mirror, url = _mirror_of(tmp_path, repo, name="retired-mirror.git")

    ledger = Ledger(tmp_path / "retired.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    stale = _seed_task(
        ledger,
        repo_id,
        spec_id="SY-9000",
        state="READY_FOR_REVIEW",
        branch="saffron/SY-9000",
    )
    ledger.record_push(stale, head)
    ledger.set_task_state(stale, "REBUTTAL_UNJUDGED")

    stacked_on, branch = task._resolve_stacked_on(
        ledger,
        repo_id,
        ["SY-9000"],
        mirror=mirror,
        url=url,
        base_sha=base_sha,
        spec_id="SY-2",
        emit=lambda _: None,
        gh=None,
    )
    assert (stacked_on, branch) == (head, "saffron/SY-9000")
    ledger.close()
    # The same retirement read with a `gh`.
    landed = _resolve_one_row(
        "retired-gh.db",
        head,
        "REBUTTAL_UNJUDGED",
        base_sha=base_sha,
        mirror=mirror,
        url=url,
        gh=_gh_open,
    )
    assert landed == (head, "saffron/SY-9000")

    # Case 3d: landed by a push already an ancestor of `base_sha`, merged
    # by hand, outside any cell.
    repo = _repo_with_commit(tmp_path / "repo-handmerged")
    remote = tmp_path / "repo-handmerged-remote.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(repo), str(remote)], check=True)
    _git(repo, "remote", "add", "origin", str(remote))
    landed_sha = _push_parent_branch(
        repo, "saffron/SY-9000", content="shipped by hand\n"
    )
    _git(repo, "merge", "-q", "--ff-only", "saffron/SY-9000")
    (repo / ".saffron" / "specs").mkdir(parents=True)
    (repo / ".saffron" / "specs" / "README.md").write_text("specs live here\n")
    (repo / ".saffron" / "specs" / "p9000.md").write_text(_chain_spec_text("SY-9000"))
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "saffron")
    main_branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    _git(repo, "push", "-q", "origin", main_branch)
    base_sha = _rev_parse(repo, main_branch)
    mirror, url = _mirror_of(tmp_path, repo, name="handmerged-mirror.git")

    ledger = Ledger(tmp_path / "handmerged.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    stale = _seed_task(
        ledger,
        repo_id,
        spec_id="SY-9000",
        state="READY_FOR_REVIEW",
        branch="saffron/SY-9000",
    )
    ledger.record_push(stale, landed_sha)
    ledger.set_task_state(stale, "REBUTTAL_UNJUDGED")

    stacked_on, branch = task._resolve_stacked_on(
        ledger,
        repo_id,
        ["SY-9000"],
        mirror=mirror,
        url=url,
        base_sha=base_sha,
        spec_id="SY-2",
        emit=lambda _: None,
        gh=None,
    )
    assert (stacked_on, branch) == (landed_sha, "saffron/SY-9000")
    ledger.close()
    # The same push in `base_sha` read with a `gh`.
    landed = _resolve_one_row(
        "handmerged-gh.db",
        landed_sha,
        "REBUTTAL_UNJUDGED",
        base_sha=base_sha,
        mirror=mirror,
        url=url,
        gh=_gh_open,
    )
    assert landed == (landed_sha, "saffron/SY-9000")

    # Case 3e: every other waiting state still stacks on an older push,
    # since the new rule reads only `STALE_PUSH_STATES`.
    repo, main_branch = _pushed_saffron_repo(
        tmp_path, "repo-otherstates", [("p9000.md", _chain_spec_text("SY-9000"))]
    )
    head = _push_stacked_branch(repo, "saffron/SY-9000", main_branch)
    _git(repo, "checkout", "-q", main_branch)
    base_sha = _rev_parse(repo, main_branch)
    mirror, url = _mirror_of(tmp_path, repo, name="otherstates-mirror.git")

    # In both `gh` modes, with a stale push and with none. With a `gh`, so
    # does a stale `CHANGES_REQUESTED` row.
    others = ("READY_FOR_REVIEW", "APPROVED", "MERGE_TRAIN")
    for gh in (None, _gh_open):
        states = others + ("CHANGES_REQUESTED",) if gh else others
        for state in states:
            for pushed, want in (
                (head, (head, "saffron/SY-9000")),
                (None, (None, None)),
            ):
                db = f"otherstates-{state}-{gh is None}-{pushed is None}.db"
                resolved = _resolve_one_row(
                    db, pushed, state, base_sha=base_sha, mirror=mirror, url=url, gh=gh
                )
                assert resolved == want, (state, gh, pushed)

    # Case 3f: a reconcile moves the older row to `MERGED`, so the rule reads
    # the rows after it and the stale newest row refuses nothing.
    repo, main_branch = _pushed_saffron_repo(
        tmp_path, "repo-reconciled", [("p9000.md", _chain_spec_text("SY-9000"))]
    )
    head = _push_stacked_branch(repo, "saffron/SY-9000", main_branch)
    _git(repo, "checkout", "-q", main_branch)
    base_sha = _rev_parse(repo, main_branch)
    mirror, url = _mirror_of(tmp_path, repo, name="reconciled-mirror.git")

    ledger = Ledger(tmp_path / "reconciled.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    _seed_task(
        ledger,
        repo_id,
        spec_id="SY-9000",
        spec_sha="older",
        state="READY_FOR_REVIEW",
        branch="saffron/SY-9000",
        pr_url="https://example.invalid/o/r/pull/201",
    )
    stale = _seed_task(
        ledger,
        repo_id,
        spec_id="SY-9000",
        spec_sha="newer",
        state="READY_FOR_REVIEW",
        branch="saffron/SY-9000",
    )
    ledger.record_push(stale, head)
    ledger.set_task_state(stale, "REBUTTAL_UNJUDGED")

    stacked_on, branch = task._resolve_stacked_on(
        ledger,
        repo_id,
        ["SY-9000"],
        mirror=mirror,
        url=url,
        base_sha=base_sha,
        spec_id="SY-2",
        emit=lambda _: None,
        gh=_fake_gh_says_merged,
    )
    assert (stacked_on, branch) == (head, "saffron/SY-9000")
    ledger.close()

    # Case 4: resumed and pushed again. The second push lands in the row's
    # later state, so it qualifies and stacks on that push.
    repo, main_branch = _pushed_saffron_repo(
        tmp_path, "repo-resumed", [("p9000.md", _chain_spec_text("SY-9000"))]
    )
    stale_head = _push_stacked_branch(repo, "saffron/SY-9000", main_branch)
    _git(repo, "checkout", "-q", "saffron/SY-9000")
    (repo / "again.txt").write_text("pushed again\n")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "again")
    fresh_head = _rev_parse(repo, "HEAD")
    _git(repo, "push", "-q", "origin", "saffron/SY-9000")
    _git(repo, "checkout", "-q", main_branch)
    args = _namespace(repo, tmp_path)
    args.spec = _ceiling_spec(tmp_path, depends_on="[SY-9000]")

    ledger = Ledger(tmp_path / "resumed.db")
    repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
    resumed = _seed_task(
        ledger,
        repo_id,
        spec_id="SY-9000",
        state="READY_FOR_REVIEW",
        branch="saffron/SY-9000",
        pr_url="https://example.invalid/pull/resumed",
    )
    ledger.record_push(resumed, stale_head)
    ledger.set_task_state(resumed, "REBUTTING")
    ledger.set_task_state(resumed, "REBUTTAL_UNJUDGED")
    ledger.record_push(resumed, fresh_head)
    monkeypatch.setattr("saffron.cli.run_gh", _gh_open)

    cell_spec, printed = _capture_cell_spec(
        monkeypatch, repo, tmp_path, args, capsys, ledger=ledger
    )
    assert cell_spec.stacked_on == fresh_head
    assert "refused" not in printed
    ledger.close()


def test_a_multi_parent_child_is_refused_for_any_open_parent_whose_latest_run_pushed_nothing(
    tmp_path, monkeypatch, capsys
):
    """`SA-0330`: with two or more `depends_on` entries, `_resolve_multi_parent`
    refuses for any open parent whose chosen row is `REBUTTAL_UNJUDGED`
    with no push after that state. This holds whatever its place among
    the open parents, and runs ahead of the off-chain check. Driven
    through `cli._run_cell` with a `gh`, and through `cli._batch_runner`
    with none.
    """
    monkeypatch.setattr("saffron.phases.package.github_slug", lambda _url: "o/r")

    def _no_cell(*_a, **_k):
        raise AssertionError("run_one_cell must not run for a refused task")

    # The deepest parent, TE-B, is `REBUTTAL_UNJUDGED` with no push. Refused
    # through `cli._run_cell` with a `gh`, and through `cli._batch_runner` with none.
    for use_gh in (False, True):
        repo, main_branch = _pushed_saffron_repo(
            tmp_path,
            f"repo-deepest-{use_gh}",
            [
                ("pa.md", _chain_spec_text("TE-A")),
                ("pb.md", _chain_spec_text("TE-B", depends_on=["TE-A"])),
            ],
        )
        head_a = _push_stacked_branch(repo, "saffron/TE-A", main_branch)
        _git(repo, "checkout", "-q", main_branch)

        ledger = Ledger(tmp_path / f"deepest-{use_gh}.db")
        repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
        parent_a = _seed_task(
            ledger,
            repo_id,
            spec_id="TE-A",
            state="READY_FOR_REVIEW",
            branch="saffron/TE-A",
        )
        ledger.record_push(parent_a, head_a)
        _seed_task(
            ledger,
            repo_id,
            spec_id="TE-B",
            state="REBUTTAL_UNJUDGED",
            pr_url="https://example.invalid/pull/b",
        )

        monkeypatch.setattr("saffron.task.run_one_cell", _no_cell)
        if use_gh:
            args = _namespace(repo, tmp_path)
            args.spec = _ceiling_spec(tmp_path, depends_on="[TE-A, TE-B]")
            monkeypatch.setattr("saffron.cli.run_gh", _gh_open)
            result = cli._run_cell(args, ledger, tmp_path / "out")
            printed = capsys.readouterr().out
            assert result == 1
        else:
            mirror, url = _mirror_of(tmp_path, repo, name="deepest-mirror.git")
            base_sha = _rev_parse(repo, main_branch)
            candidate = Candidate(
                path=Path("SY-2.md"),
                spec=intake.Spec(
                    id="SY-2",
                    title="t",
                    type="feature",
                    touches=["src/**"],
                    depends_on=["TE-A", "TE-B"],
                ),
                spec_sha="s" * 64,
                task_id=None,
            )
            runner = cli._batch_runner(
                pinned=task.PinnedBase(mirror=mirror, url=url, base_sha=base_sha),
                repo_id=lambda rid=repo_id: rid,
                repo=repo,
                ledger=ledger,
                out_dir=tmp_path / "out",
            )
            returned = runner(candidate)
            assert isinstance(returned, task.Refused)
            printed = returned.reason

        assert "depends_on TE-B is REBUTTAL_UNJUDGED" in printed
        assert "its latest run pushed nothing" in printed
        assert "push was refused" not in printed
        assert "TE-A" not in printed.replace("depends_on TE-B", "", 1)
        ledger.close()

    # A real stack, and the deepest-parent resolution read directly:
    # TE-72 depends on TE-73, on TE-71.
    repo, main_branch = _pushed_saffron_repo(
        tmp_path,
        "repo-chain",
        [
            ("p71.md", _chain_spec_text("TE-71")),
            ("p73.md", _chain_spec_text("TE-73", depends_on=["TE-71"])),
        ],
    )
    head71 = _push_stacked_branch(repo, "saffron/TE-71", main_branch)
    head73 = _push_stacked_branch(repo, "saffron/TE-73", "saffron/TE-71")
    _git(repo, "checkout", "-q", main_branch)
    base_sha = _rev_parse(repo, main_branch)
    mirror, url = _mirror_of(tmp_path, repo, name="chain-mirror.git")

    def _seed_chain(ledger, repo_id):
        t71 = _seed_task(
            ledger,
            repo_id,
            spec_id="TE-71",
            state="READY_FOR_REVIEW",
            branch="saffron/TE-71",
        )
        ledger.record_push(t71, head71)
        t73 = _seed_task(
            ledger,
            repo_id,
            spec_id="TE-73",
            state="READY_FOR_REVIEW",
            branch="saffron/TE-73",
        )
        ledger.record_push(t73, head73)
        return t71, t73

    # A shallower parent (TE-71) is stale, while the deepest (TE-73) is
    # fine. Only TE-71 is named.
    ledger = Ledger(tmp_path / "shallow.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    t71, _t73 = _seed_chain(ledger, repo_id)
    ledger.set_task_state(t71, "REBUTTAL_UNJUDGED")
    with pytest.raises(task._StackingRefused) as excinfo:
        task._resolve_stacked_on(
            ledger,
            repo_id,
            ["TE-71", "TE-73"],
            mirror=mirror,
            url=url,
            base_sha=base_sha,
            spec_id="SY-1",
            emit=lambda _: None,
            gh=None,
        )
    assert "TE-71 is REBUTTAL_UNJUDGED" in excinfo.value.reason
    assert "TE-73" not in excinfo.value.reason
    ledger.close()

    # TE-73 and TE-71 are both fine, but a third, off-chain parent, TE-90,
    # is stale. Its own reason is named, never the chain conflict.
    repo2, main2 = _pushed_saffron_repo(
        tmp_path,
        "repo-offchain",
        [
            ("p71.md", _chain_spec_text("TE-71")),
            ("p73.md", _chain_spec_text("TE-73", depends_on=["TE-71"])),
            ("p90.md", _chain_spec_text("TE-90")),
        ],
    )
    o_head71 = _push_stacked_branch(repo2, "saffron/TE-71", main2)
    o_head73 = _push_stacked_branch(repo2, "saffron/TE-73", "saffron/TE-71")
    _git(repo2, "checkout", "-q", main2)
    o_base_sha = _rev_parse(repo2, main2)
    o_mirror, o_url = _mirror_of(tmp_path, repo2, name="offchain-mirror.git")

    ledger = Ledger(tmp_path / "offchain.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    t71 = _seed_task(
        ledger,
        repo_id,
        spec_id="TE-71",
        state="READY_FOR_REVIEW",
        branch="saffron/TE-71",
    )
    ledger.record_push(t71, o_head71)
    t73 = _seed_task(
        ledger,
        repo_id,
        spec_id="TE-73",
        state="READY_FOR_REVIEW",
        branch="saffron/TE-73",
    )
    ledger.record_push(t73, o_head73)
    _seed_task(
        ledger,
        repo_id,
        spec_id="TE-90",
        state="REBUTTAL_UNJUDGED",
        pr_url="https://example.invalid/pull/90",
    )
    with pytest.raises(task._StackingRefused) as excinfo:
        task._resolve_stacked_on(
            ledger,
            repo_id,
            ["TE-73", "TE-90"],
            mirror=o_mirror,
            url=o_url,
            base_sha=o_base_sha,
            spec_id="SY-1",
            emit=lambda _: None,
            gh=None,
        )
    assert "TE-90 is REBUTTAL_UNJUDGED" in excinfo.value.reason
    assert "outside" not in excinfo.value.reason
    assert "chain" not in excinfo.value.reason
    ledger.close()

    # Two parents at once, TE-73 and TE-90, are both stale. Both are named.
    ledger = Ledger(tmp_path / "both.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    t71 = _seed_task(
        ledger,
        repo_id,
        spec_id="TE-71",
        state="READY_FOR_REVIEW",
        branch="saffron/TE-71",
    )
    ledger.record_push(t71, o_head71)
    t73 = _seed_task(
        ledger,
        repo_id,
        spec_id="TE-73",
        state="READY_FOR_REVIEW",
        branch="saffron/TE-73",
    )
    ledger.record_push(t73, o_head73)
    ledger.set_task_state(t73, "REBUTTAL_UNJUDGED")
    _seed_task(
        ledger,
        repo_id,
        spec_id="TE-90",
        state="REBUTTAL_UNJUDGED",
        pr_url="https://example.invalid/pull/90",
    )
    with pytest.raises(task._StackingRefused) as excinfo:
        task._resolve_stacked_on(
            ledger,
            repo_id,
            ["TE-73", "TE-90"],
            mirror=o_mirror,
            url=o_url,
            base_sha=o_base_sha,
            spec_id="SY-1",
            emit=lambda _: None,
            gh=None,
        )
    assert "TE-73" in excinfo.value.reason
    assert "TE-90" in excinfo.value.reason
    assert "its latest run pushed nothing" not in excinfo.value.reason
    assert "their latest run pushed nothing" in excinfo.value.reason
    ledger.close()

    # TE-73 pushed again while `REBUTTAL_UNJUDGED` still stacks on its new
    # head, and so does a resumed TE-73 pushed a second time.
    for second_push in ("in_state", "resumed"):
        ledger = Ledger(tmp_path / f"qualifies-{second_push}.db")
        repo_id = _seed_repo(tmp_path, ledger, "/o")
        t71 = _seed_task(
            ledger,
            repo_id,
            spec_id="TE-71",
            state="READY_FOR_REVIEW",
            branch="saffron/TE-71",
        )
        ledger.record_push(t71, head71)
        t73 = _seed_task(
            ledger,
            repo_id,
            spec_id="TE-73",
            state="READY_FOR_REVIEW",
            branch="saffron/TE-73",
        )
        ledger.record_push(t73, head73)
        if second_push == "resumed":
            ledger.set_task_state(t73, "REBUTTING")
        ledger.set_task_state(t73, "REBUTTAL_UNJUDGED")
        ledger.record_push(t73, head73)

        stacked_on, branch = task._resolve_stacked_on(
            ledger,
            repo_id,
            ["TE-71", "TE-73"],
            mirror=mirror,
            url=url,
            base_sha=base_sha,
            spec_id="SY-1",
            emit=lambda _: None,
            gh=None,
        )
        assert (stacked_on, branch) == (head73, "saffron/TE-73"), second_push
        ledger.close()

    # An older row for TE-73 is `REBUTTAL_UNJUDGED` and stale, but a newer
    # row fully qualifies. The newest row decides, so TE-73 is not refused.
    ledger = Ledger(tmp_path / "newest-decides.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    t71 = _seed_task(
        ledger,
        repo_id,
        spec_id="TE-71",
        state="READY_FOR_REVIEW",
        branch="saffron/TE-71",
    )
    ledger.record_push(t71, head71)
    older73 = _seed_task(
        ledger,
        repo_id,
        spec_id="TE-73",
        spec_sha="older",
        state="READY_FOR_REVIEW",
        branch="saffron/TE-73",
    )
    ledger.record_push(older73, head73)
    ledger.set_task_state(older73, "REBUTTAL_UNJUDGED")
    newer73 = _seed_task(
        ledger,
        repo_id,
        spec_id="TE-73",
        spec_sha="newer",
        state="READY_FOR_REVIEW",
        branch="saffron/TE-73",
    )
    ledger.record_push(newer73, head73)

    stacked_on, branch = task._resolve_stacked_on(
        ledger,
        repo_id,
        ["TE-71", "TE-73"],
        mirror=mirror,
        url=url,
        base_sha=base_sha,
        spec_id="SY-1",
        emit=lambda _: None,
        gh=None,
    )
    assert (stacked_on, branch) == (head73, "saffron/TE-73")
    ledger.close()

    # TE-73 has a `MERGED` row, and also a stale `REBUTTAL_UNJUDGED` one. The
    # merged row still lands it, whatever its other rows look like.
    ledger = Ledger(tmp_path / "landed-with-stale-sibling.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    t71 = _seed_task(
        ledger,
        repo_id,
        spec_id="TE-71",
        state="READY_FOR_REVIEW",
        branch="saffron/TE-71",
    )
    ledger.record_push(t71, head71)
    merged73 = _seed_task(
        ledger, repo_id, spec_id="TE-73", spec_sha="m", state="MERGED"
    )
    ledger.record_push(merged73, head73)
    stale73 = _seed_task(
        ledger,
        repo_id,
        spec_id="TE-73",
        spec_sha="s",
        state="READY_FOR_REVIEW",
        branch="saffron/TE-73",
    )
    ledger.record_push(stale73, head73)
    ledger.set_task_state(stale73, "REBUTTAL_UNJUDGED")

    stacked_on, branch = task._resolve_stacked_on(
        ledger,
        repo_id,
        ["TE-71", "TE-73"],
        mirror=mirror,
        url=url,
        base_sha=base_sha,
        spec_id="SY-1",
        emit=lambda _: None,
        gh=None,
    )
    assert (stacked_on, branch) == (head71, "saffron/TE-71")
    ledger.close()

    # A parent with a `MERGED` row is not open, so it is never named by the
    # new rule, whatever its other rows look like.
    ledger = Ledger(tmp_path / "landed-not-open.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    t71 = _seed_task(
        ledger,
        repo_id,
        spec_id="TE-71",
        state="READY_FOR_REVIEW",
        branch="saffron/TE-71",
    )
    ledger.record_push(t71, head71)
    _seed_task(ledger, repo_id, spec_id="TE-73", state="MERGED")
    stacked_on, branch = task._resolve_stacked_on(
        ledger,
        repo_id,
        ["TE-71", "TE-73"],
        mirror=mirror,
        url=url,
        base_sha=base_sha,
        spec_id="SY-1",
        emit=lambda _: None,
        gh=None,
    )
    assert (stacked_on, branch) == (head71, "saffron/TE-71")
    ledger.close()

    # TE-73 is retired at `base_sha`, so it is not open, and its stale row
    # with no push refuses nothing.
    repo, main_branch = _pushed_saffron_repo(
        tmp_path,
        "repo-multi-retired",
        [("p71.md", _chain_spec_text("TE-71"))],
        retired_specs=[("p73.md", _chain_spec_text("TE-73"))],
    )
    head71 = _push_stacked_branch(repo, "saffron/TE-71", main_branch)
    _git(repo, "checkout", "-q", main_branch)
    base_sha = _rev_parse(repo, main_branch)
    mirror, url = _mirror_of(tmp_path, repo, name="multi-retired-mirror.git")

    ledger = Ledger(tmp_path / "multi-retired.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    t71 = _seed_task(
        ledger,
        repo_id,
        spec_id="TE-71",
        state="READY_FOR_REVIEW",
        branch="saffron/TE-71",
    )
    ledger.record_push(t71, head71)
    _seed_task(ledger, repo_id, spec_id="TE-73", state="REBUTTAL_UNJUDGED")
    stacked_on, branch = task._resolve_stacked_on(
        ledger,
        repo_id,
        ["TE-71", "TE-73"],
        mirror=mirror,
        url=url,
        base_sha=base_sha,
        spec_id="SY-1",
        emit=lambda _: None,
        gh=None,
    )
    assert (stacked_on, branch) == (head71, "saffron/TE-71")
    ledger.close()

    # TE-73's stale push is already in `base_sha`, merged by hand, so it is
    # not open and refuses nothing.
    repo, main_branch = _pushed_saffron_repo(
        tmp_path, "repo-multi-handmerged", [("p71.md", _chain_spec_text("TE-71"))]
    )
    landed73 = _push_parent_branch(repo, "saffron/TE-73", content="shipped by hand\n")
    _git(repo, "checkout", "-q", main_branch)
    _git(repo, "merge", "-q", "--ff-only", "saffron/TE-73")
    _git(repo, "push", "-q", "origin", main_branch)
    head71 = _push_stacked_branch(repo, "saffron/TE-71", main_branch)
    _git(repo, "checkout", "-q", main_branch)
    base_sha = _rev_parse(repo, main_branch)
    mirror, url = _mirror_of(tmp_path, repo, name="multi-handmerged-mirror.git")

    ledger = Ledger(tmp_path / "multi-handmerged.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    t71 = _seed_task(
        ledger,
        repo_id,
        spec_id="TE-71",
        state="READY_FOR_REVIEW",
        branch="saffron/TE-71",
    )
    ledger.record_push(t71, head71)
    stale73 = _seed_task(
        ledger,
        repo_id,
        spec_id="TE-73",
        state="READY_FOR_REVIEW",
        branch="saffron/TE-73",
    )
    ledger.record_push(stale73, landed73)
    ledger.set_task_state(stale73, "REBUTTAL_UNJUDGED")
    stacked_on, branch = task._resolve_stacked_on(
        ledger,
        repo_id,
        ["TE-71", "TE-73"],
        mirror=mirror,
        url=url,
        base_sha=base_sha,
        spec_id="SY-1",
        emit=lambda _: None,
        gh=None,
    )
    assert (stacked_on, branch) == (head71, "saffron/TE-71")
    ledger.close()


def test_a_child_of_a_review_incomplete_parent_stacks_only_on_its_latest_runs_push(
    tmp_path, monkeypatch, capsys
):
    """`SA-0330`, `b-e9dd4c`: a parent whose chosen row is `REVIEW_INCOMPLETE`
    refuses the child before any cell starts, the same rule `REBUTTAL_UNJUDGED`
    gets. The exception is a parent whose latest run pushed in that state, or
    one that already landed by another row. Driven through `cli._run_cell`
    with a `gh`, and through `cli._batch_runner` with none.
    """
    monkeypatch.setattr("saffron.phases.package.github_slug", lambda _url: "o/r")

    def _no_cell(*_a, **_k):
        raise AssertionError("run_one_cell must not run for a refused task")

    def _task_count(ledger):
        return ledger._db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]

    def _refuse(repo, ledger, repo_id, use_gh, mirror, url, base_sha):
        """Either refusing path, for one `SY-9100` row already seeded."""
        monkeypatch.setattr("saffron.task.run_one_cell", _no_cell)
        before = _task_count(ledger)
        if use_gh:
            args = _namespace(repo, tmp_path)
            args.spec = _ceiling_spec(tmp_path, depends_on="[SY-9100]")
            monkeypatch.setattr("saffron.cli.run_gh", _gh_open)
            result = cli._run_cell(args, ledger, tmp_path / "out")
            printed = capsys.readouterr().out
            assert result == 1
        else:
            candidate = Candidate(
                path=Path("SY-2.md"),
                spec=intake.Spec(
                    id="SY-2",
                    title="t",
                    type="feature",
                    touches=["src/**"],
                    depends_on=["SY-9100"],
                ),
                spec_sha="s" * 64,
                task_id=None,
            )
            runner = cli._batch_runner(
                pinned=task.PinnedBase(mirror=mirror, url=url, base_sha=base_sha),
                repo_id=lambda rid=repo_id: rid,
                repo=repo,
                ledger=ledger,
                out_dir=tmp_path / "out",
            )
            returned = runner(candidate)
            assert isinstance(returned, task.Refused)
            printed = returned.reason
        return printed, before

    # Case 1: no push at all, carrying a pull request. Refused in both `gh`
    # modes, with no `unstacked` line and no queue row on the unattended path.
    for use_gh in (False, True):
        repo, main_branch = _pushed_saffron_repo(
            tmp_path,
            f"repo-rev-nopush-{use_gh}",
            [("p9100.md", _chain_spec_text("SY-9100"))],
        )
        ledger = Ledger(tmp_path / f"rev-nopush-{use_gh}.db")
        repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
        _seed_task(
            ledger,
            repo_id,
            spec_id="SY-9100",
            state="REVIEW_INCOMPLETE",
            pr_url="https://example.invalid/pull/rev-nopush",
        )
        mirror, url = _mirror_of(tmp_path, repo, name=f"rev-nopush-{use_gh}-mirror.git")
        base_sha = _rev_parse(repo, main_branch)
        printed, before = _refuse(repo, ledger, repo_id, use_gh, mirror, url, base_sha)
        assert "SY-9100 is REVIEW_INCOMPLETE" in printed
        assert "its latest run pushed nothing" in printed
        assert "REBUTTAL_UNJUDGED" not in printed
        assert "unstacked" not in printed
        assert _task_count(ledger) == before
        ledger.close()

    # Case 2: a stale push, pushed once while `READY_FOR_REVIEW` then moved to `REVIEW_INCOMPLETE`, with no further push.
    # Refused in both `gh` modes, and whether a `gh` answers open or cannot be reached.
    for use_gh in (False, True):
        repo, main_branch = _pushed_saffron_repo(
            tmp_path,
            f"repo-rev-stale-{use_gh}",
            [("p9100.md", _chain_spec_text("SY-9100"))],
        )
        head = _push_stacked_branch(repo, "saffron/SY-9100", main_branch)
        _git(repo, "checkout", "-q", main_branch)

        ledger = Ledger(tmp_path / f"rev-stale-{use_gh}.db")
        repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
        pr_url = "https://example.invalid/pull/rev-stale"
        parent = _seed_task(
            ledger,
            repo_id,
            spec_id="SY-9100",
            state="READY_FOR_REVIEW",
            branch="saffron/SY-9100",
            pr_url=pr_url,
        )
        ledger.record_push(parent, head)
        ledger.set_task_state(parent, "REVIEW_INCOMPLETE")
        mirror, url = _mirror_of(tmp_path, repo, name=f"rev-stale-{use_gh}-mirror.git")
        base_sha = _rev_parse(repo, main_branch)
        printed, _before = _refuse(repo, ledger, repo_id, use_gh, mirror, url, base_sha)
        assert "SY-9100 is REVIEW_INCOMPLETE" in printed
        assert "its latest run pushed nothing" in printed
        assert "unstacked" not in printed
        ledger.close()

    for reachable in (True, False):
        repo, main_branch = _pushed_saffron_repo(
            tmp_path,
            f"repo-rev-stale-reach-{reachable}",
            [("p9100.md", _chain_spec_text("SY-9100"))],
        )
        head = _push_stacked_branch(repo, "saffron/SY-9100", main_branch)
        _git(repo, "checkout", "-q", main_branch)
        args = _namespace(repo, tmp_path)
        args.spec = _ceiling_spec(tmp_path, depends_on="[SY-9100]")

        ledger = Ledger(tmp_path / f"rev-stale-reach-{reachable}.db")
        repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
        pr_url = "https://example.invalid/pull/rev-stale-reach"
        parent = _seed_task(
            ledger,
            repo_id,
            spec_id="SY-9100",
            state="READY_FOR_REVIEW",
            branch="saffron/SY-9100",
            pr_url=pr_url,
        )
        ledger.record_push(parent, head)
        ledger.set_task_state(parent, "REVIEW_INCOMPLETE")

        monkeypatch.setattr("saffron.task.run_one_cell", _no_cell)
        if reachable:
            monkeypatch.setattr("saffron.cli.run_gh", _gh_open)
        else:
            monkeypatch.setattr(
                "saffron.cli.run_gh", _fake_gh_unreachable_for({pr_url})
            )

        result = cli._run_cell(args, ledger, tmp_path / "out")
        printed = capsys.readouterr().out
        assert result == 1
        assert "SY-9100 is REVIEW_INCOMPLETE" in printed
        assert "its latest run pushed nothing" in printed
        ledger.close()

    # Case 3: an older row fully qualifies, but a newer waiting row with no
    # push hides it, in both `gh` modes. The newest waiting row decides.
    for use_gh in (False, True):
        repo, main_branch = _pushed_saffron_repo(
            tmp_path,
            f"repo-rev-newestnopush-{use_gh}",
            [("p9100.md", _chain_spec_text("SY-9100"))],
        )
        older_head = _push_stacked_branch(repo, "saffron/SY-9100", main_branch)
        _git(repo, "checkout", "-q", main_branch)

        ledger = Ledger(tmp_path / f"rev-newestnopush-{use_gh}.db")
        repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
        older = _seed_task(
            ledger,
            repo_id,
            spec_id="SY-9100",
            spec_sha="older",
            state="READY_FOR_REVIEW",
            branch="saffron/SY-9100",
            pr_url="https://example.invalid/pull/rev-older",
        )
        ledger.record_push(older, older_head)
        _seed_task(
            ledger,
            repo_id,
            spec_id="SY-9100",
            spec_sha="newer",
            state="REVIEW_INCOMPLETE",
            pr_url="https://example.invalid/pull/rev-newer",
        )
        mirror, url = _mirror_of(
            tmp_path, repo, name=f"rev-newestnopush-{use_gh}-mirror.git"
        )
        base_sha = _rev_parse(repo, main_branch)
        printed, _before = _refuse(repo, ledger, repo_id, use_gh, mirror, url, base_sha)
        assert "SY-9100 is REVIEW_INCOMPLETE" in printed
        assert "its latest run pushed nothing" in printed
        ledger.close()

    # Case 4: a row pushed in the state, with its branch later moved by a
    # review fix. It stacks on the fetched head, in both `gh` modes.
    for use_gh in (False, True):
        repo, main_branch = _pushed_saffron_repo(
            tmp_path,
            f"repo-rev-fixed-{use_gh}",
            [("p9100.md", _chain_spec_text("SY-9100"))],
        )
        pushed_head = _push_stacked_branch(repo, "saffron/SY-9100", main_branch)
        _git(repo, "checkout", "-q", "saffron/SY-9100")
        (repo / "review-fix.txt").write_text("a later review fix\n")
        _git(repo, "add", "-A")
        _git(repo, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "fix")
        fixed_head = _rev_parse(repo, "HEAD")
        _git(repo, "push", "-q", "origin", "saffron/SY-9100")
        _git(repo, "checkout", "-q", main_branch)

        ledger = Ledger(tmp_path / f"rev-fixed-{use_gh}.db")
        repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
        parent = _seed_task(
            ledger,
            repo_id,
            spec_id="SY-9100",
            state="READY_FOR_REVIEW",
            branch="saffron/SY-9100",
            pr_url="https://example.invalid/pull/rev-fixed",
        )
        ledger.set_task_state(parent, "REVIEWING")
        ledger.set_task_state(parent, "REVIEW_INCOMPLETE")
        ledger.record_push(parent, pushed_head)

        if use_gh:
            args = _namespace(repo, tmp_path)
            args.spec = _ceiling_spec(tmp_path, depends_on="[SY-9100]")
            monkeypatch.setattr("saffron.cli.run_gh", _gh_open)
            cell_spec, printed = _capture_cell_spec(
                monkeypatch, repo, tmp_path, args, capsys, ledger=ledger
            )
            assert cell_spec.stacked_on == fixed_head
            assert "refused" not in printed
        else:
            mirror, url = _mirror_of(
                tmp_path, repo, name=f"rev-fixed-{use_gh}-mirror.git"
            )
            base_sha = _rev_parse(repo, main_branch)
            stacked_on, branch = task._resolve_stacked_on(
                ledger,
                repo_id,
                ["SY-9100"],
                mirror=mirror,
                url=url,
                base_sha=base_sha,
                spec_id="SY-2",
                emit=lambda _: None,
                gh=None,
            )
            assert (stacked_on, branch) == (fixed_head, "saffron/SY-9100")
        ledger.close()

    # Case 5: a newer `READY_FOR_REVIEW` row pushed over an older stale
    # `REVIEW_INCOMPLETE` row. The newest row decides, and it is not stale.
    for use_gh in (False, True):
        repo, main_branch = _pushed_saffron_repo(
            tmp_path,
            f"repo-rev-newerok-{use_gh}",
            [("p9100.md", _chain_spec_text("SY-9100"))],
        )
        stale_head = _push_stacked_branch(repo, "saffron/SY-9100", main_branch)
        _git(repo, "checkout", "-q", "saffron/SY-9100")
        (repo / "newer-push.txt").write_text("a newer push\n")
        _git(repo, "add", "-A")
        _git(
            repo, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "newer"
        )
        newer_head = _rev_parse(repo, "HEAD")
        _git(repo, "push", "-q", "origin", "saffron/SY-9100")
        _git(repo, "checkout", "-q", main_branch)

        ledger = Ledger(tmp_path / f"rev-newerok-{use_gh}.db")
        repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
        older = _seed_task(
            ledger,
            repo_id,
            spec_id="SY-9100",
            spec_sha="older",
            state="READY_FOR_REVIEW",
            branch="saffron/SY-9100",
            pr_url="https://example.invalid/pull/rev-newerok-older",
        )
        ledger.record_push(older, stale_head)
        ledger.set_task_state(older, "REVIEW_INCOMPLETE")
        newer = _seed_task(
            ledger,
            repo_id,
            spec_id="SY-9100",
            spec_sha="newer",
            state="READY_FOR_REVIEW",
            branch="saffron/SY-9100",
            pr_url="https://example.invalid/pull/rev-newerok-newer",
        )
        ledger.record_push(newer, newer_head)

        if use_gh:
            args = _namespace(repo, tmp_path)
            args.spec = _ceiling_spec(tmp_path, depends_on="[SY-9100]")
            monkeypatch.setattr("saffron.cli.run_gh", _gh_open)
            cell_spec, printed = _capture_cell_spec(
                monkeypatch, repo, tmp_path, args, capsys, ledger=ledger
            )
            assert cell_spec.stacked_on == newer_head
            assert "refused" not in printed
        else:
            mirror, url = _mirror_of(
                tmp_path, repo, name=f"rev-newerok-{use_gh}-mirror.git"
            )
            base_sha = _rev_parse(repo, main_branch)
            stacked_on, branch = task._resolve_stacked_on(
                ledger,
                repo_id,
                ["SY-9100"],
                mirror=mirror,
                url=url,
                base_sha=base_sha,
                spec_id="SY-2",
                emit=lambda _: None,
                gh=None,
            )
            assert (stacked_on, branch) == (newer_head, "saffron/SY-9100")
        ledger.close()

    # Case 6: with no `gh`, a stale row beside a `MERGED` row for the same
    # spec still lands it.
    repo, main_branch = _pushed_saffron_repo(
        tmp_path, "repo-rev-landed", [("p9100.md", _chain_spec_text("SY-9100"))]
    )
    head = _push_stacked_branch(repo, "saffron/SY-9100", main_branch)
    _git(repo, "checkout", "-q", main_branch)
    base_sha = _rev_parse(repo, main_branch)
    mirror, url = _mirror_of(tmp_path, repo, name="rev-landed-mirror.git")

    ledger = Ledger(tmp_path / "rev-landed.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    _seed_task(ledger, repo_id, spec_id="SY-9100", state="MERGED")
    stale = _seed_task(
        ledger,
        repo_id,
        spec_id="SY-9100",
        state="READY_FOR_REVIEW",
        branch="saffron/SY-9100",
    )
    ledger.record_push(stale, head)
    ledger.set_task_state(stale, "REVIEW_INCOMPLETE")

    stacked_on, branch = task._resolve_stacked_on(
        ledger,
        repo_id,
        ["SY-9100"],
        mirror=mirror,
        url=url,
        base_sha=base_sha,
        spec_id="SY-2",
        emit=lambda _: None,
        gh=None,
    )
    assert (stacked_on, branch) == (head, "saffron/SY-9100")
    ledger.close()

    # Case 7: with no `gh`, a stale row whose push already reached
    # `base_sha`, merged by hand outside any cell, is landed too.
    repo = _repo_with_commit(tmp_path / "repo-rev-handmerged")
    remote = tmp_path / "repo-rev-handmerged-remote.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(repo), str(remote)], check=True)
    _git(repo, "remote", "add", "origin", str(remote))
    landed_sha = _push_parent_branch(
        repo, "saffron/SY-9100", content="shipped by hand\n"
    )
    _git(repo, "merge", "-q", "--ff-only", "saffron/SY-9100")
    (repo / ".saffron" / "specs").mkdir(parents=True)
    (repo / ".saffron" / "specs" / "README.md").write_text("specs live here\n")
    (repo / ".saffron" / "specs" / "p9100.md").write_text(_chain_spec_text("SY-9100"))
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "saffron")
    main_branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    _git(repo, "push", "-q", "origin", main_branch)
    base_sha = _rev_parse(repo, main_branch)
    mirror, url = _mirror_of(tmp_path, repo, name="rev-handmerged-mirror.git")

    ledger = Ledger(tmp_path / "rev-handmerged.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    stale = _seed_task(
        ledger,
        repo_id,
        spec_id="SY-9100",
        state="READY_FOR_REVIEW",
        branch="saffron/SY-9100",
    )
    ledger.record_push(stale, landed_sha)
    ledger.set_task_state(stale, "REVIEW_INCOMPLETE")

    stacked_on, branch = task._resolve_stacked_on(
        ledger,
        repo_id,
        ["SY-9100"],
        mirror=mirror,
        url=url,
        base_sha=base_sha,
        spec_id="SY-2",
        emit=lambda _: None,
        gh=None,
    )
    assert (stacked_on, branch) == (landed_sha, "saffron/SY-9100")
    ledger.close()

    # An older row pushed what reached `base_sha`, and a newer stale row pushed past it.
    # The older row still lands the parent, so the child stacks on the newer push.
    _git(repo, "checkout", "-q", "saffron/SY-9100")
    (repo / "later.txt").write_text("a later run\n")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "later")
    later_sha = _rev_parse(repo, "HEAD")
    _git(repo, "push", "-q", "origin", "saffron/SY-9100")
    _git(repo, "checkout", "-q", main_branch)
    mirror, url = _mirror_of(tmp_path, repo, name="rev-handmerged-older-mirror.git")

    ledger = Ledger(tmp_path / "rev-handmerged-older.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    older = _seed_task(
        ledger,
        repo_id,
        spec_id="SY-9100",
        spec_sha="older",
        state="READY_FOR_REVIEW",
        branch="saffron/SY-9100",
    )
    ledger.record_push(older, landed_sha)
    newer = _seed_task(
        ledger,
        repo_id,
        spec_id="SY-9100",
        spec_sha="newer",
        state="READY_FOR_REVIEW",
        branch="saffron/SY-9100",
    )
    ledger.record_push(newer, later_sha)
    ledger.set_task_state(newer, "REVIEW_INCOMPLETE")

    try:
        stacked_on, branch = task._resolve_stacked_on(
            ledger,
            repo_id,
            ["SY-9100"],
            mirror=mirror,
            url=url,
            base_sha=base_sha,
            spec_id="SY-2",
            emit=lambda _: None,
            gh=None,
        )
    except task._StackingRefused as refused:
        raise AssertionError(
            f"the older row lands SY-9100: {refused.reason}"
        ) from refused
    assert (stacked_on, branch) == (later_sha, "saffron/SY-9100")
    ledger.close()

    # Case 8: with no `gh`, retired at `base_sha` instead of a `MERGED` row.
    repo, main_branch = _pushed_saffron_repo(
        tmp_path,
        "repo-rev-retired",
        [],
        retired_specs=[("p9100.md", _chain_spec_text("SY-9100"))],
    )
    head = _push_stacked_branch(repo, "saffron/SY-9100", main_branch)
    _git(repo, "checkout", "-q", main_branch)
    base_sha = _rev_parse(repo, main_branch)
    mirror, url = _mirror_of(tmp_path, repo, name="rev-retired-mirror.git")

    ledger = Ledger(tmp_path / "rev-retired.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    stale = _seed_task(
        ledger,
        repo_id,
        spec_id="SY-9100",
        state="READY_FOR_REVIEW",
        branch="saffron/SY-9100",
    )
    ledger.record_push(stale, head)
    ledger.set_task_state(stale, "REVIEW_INCOMPLETE")

    stacked_on, branch = task._resolve_stacked_on(
        ledger,
        repo_id,
        ["SY-9100"],
        mirror=mirror,
        url=url,
        base_sha=base_sha,
        spec_id="SY-2",
        emit=lambda _: None,
        gh=None,
    )
    assert (stacked_on, branch) == (head, "saffron/SY-9100")
    ledger.close()

    # Case 9: the row's own pull request is reported merged. `reconcile`
    # moves it to `MERGED`, and the child starts unstacked.
    repo, main_branch = _pushed_saffron_repo(
        tmp_path, "repo-rev-selfmerged", [("p9100.md", _chain_spec_text("SY-9100"))]
    )
    head = _push_stacked_branch(repo, "saffron/SY-9100", main_branch)
    _git(repo, "checkout", "-q", main_branch)
    base_sha = _rev_parse(repo, main_branch)
    mirror, url = _mirror_of(tmp_path, repo, name="rev-selfmerged-mirror.git")

    ledger = Ledger(tmp_path / "rev-selfmerged.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    parent = _seed_task(
        ledger,
        repo_id,
        spec_id="SY-9100",
        state="READY_FOR_REVIEW",
        branch="saffron/SY-9100",
        pr_url="https://example.invalid/o/r/pull/202",
    )
    ledger.record_push(parent, head)
    ledger.set_task_state(parent, "REVIEW_INCOMPLETE")

    seen = []
    stacked_on, branch = task._resolve_stacked_on(
        ledger,
        repo_id,
        ["SY-9100"],
        mirror=mirror,
        url=url,
        base_sha=base_sha,
        spec_id="SY-2",
        emit=seen.append,
        gh=_fake_gh_says_merged,
    )
    assert (stacked_on, branch) == (None, None)
    assert [e for e in seen if e.step == "unstacked"]
    ledger.close()


def test_a_multi_parent_child_is_refused_for_any_open_review_incomplete_parent_that_pushed_nothing(
    tmp_path, monkeypatch, capsys
):
    """`SA-0330`, `b-e9dd4c`: with two or more `depends_on` entries,
    `_resolve_multi_parent` refuses for any open parent whose chosen row is
    `REVIEW_INCOMPLETE` with no push after that state. This runs before it
    picks the deepest. The reason names each refused parent beside its own
    state and no other parent. Driven through `cli._run_cell` with a `gh`,
    and through `cli._batch_runner` with none.
    """
    monkeypatch.setattr("saffron.phases.package.github_slug", lambda _url: "o/r")

    def _no_cell(*_a, **_k):
        raise AssertionError("run_one_cell must not run for a refused task")

    # The deepest parent, TF-97, is `REVIEW_INCOMPLETE` with no push, refused through `cli._run_cell` with a `gh`.
    # The unattended path refuses it the same way. Numeric ids make TF-97 the chain's deepest parent.
    for use_gh in (False, True):
        repo, main_branch = _pushed_saffron_repo(
            tmp_path,
            f"repo-rev-deepest-{use_gh}",
            [
                ("pa.md", _chain_spec_text("TF-96")),
                ("pb.md", _chain_spec_text("TF-97", depends_on=["TF-96"])),
            ],
        )
        head_a = _push_stacked_branch(repo, "saffron/TF-96", main_branch)
        _git(repo, "checkout", "-q", main_branch)

        ledger = Ledger(tmp_path / f"rev-deepest-{use_gh}.db")
        repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
        parent_a = _seed_task(
            ledger,
            repo_id,
            spec_id="TF-96",
            state="READY_FOR_REVIEW",
            branch="saffron/TF-96",
        )
        ledger.record_push(parent_a, head_a)
        _seed_task(
            ledger,
            repo_id,
            spec_id="TF-97",
            state="REVIEW_INCOMPLETE",
            pr_url="https://example.invalid/pull/revb",
        )

        monkeypatch.setattr("saffron.task.run_one_cell", _no_cell)
        if use_gh:
            args = _namespace(repo, tmp_path)
            args.spec = _ceiling_spec(tmp_path, depends_on="[TF-96, TF-97]")
            monkeypatch.setattr("saffron.cli.run_gh", _gh_open)
            result = cli._run_cell(args, ledger, tmp_path / "out")
            printed = capsys.readouterr().out
            assert result == 1
        else:
            mirror, url = _mirror_of(
                tmp_path, repo, name=f"rev-deepest-{use_gh}-mirror.git"
            )
            base_sha = _rev_parse(repo, main_branch)
            candidate = Candidate(
                path=Path("SY-2.md"),
                spec=intake.Spec(
                    id="SY-2",
                    title="t",
                    type="feature",
                    touches=["src/**"],
                    depends_on=["TF-96", "TF-97"],
                ),
                spec_sha="s" * 64,
                task_id=None,
            )
            runner = cli._batch_runner(
                pinned=task.PinnedBase(mirror=mirror, url=url, base_sha=base_sha),
                repo_id=lambda rid=repo_id: rid,
                repo=repo,
                ledger=ledger,
                out_dir=tmp_path / "out",
            )
            returned = runner(candidate)
            assert isinstance(returned, task.Refused)
            printed = returned.reason

        assert "depends_on TF-97 is REVIEW_INCOMPLETE" in printed
        assert "its latest run pushed nothing" in printed
        assert "REBUTTAL_UNJUDGED" not in printed
        assert "TF-96" not in printed.replace("depends_on TF-97", "", 1)
        ledger.close()

    # A real stack: TF-72 depends on TF-73, on TF-71.
    repo, main_branch = _pushed_saffron_repo(
        tmp_path,
        "repo-rev-chain",
        [
            ("p71.md", _chain_spec_text("TF-71")),
            ("p73.md", _chain_spec_text("TF-73", depends_on=["TF-71"])),
        ],
    )
    head71 = _push_stacked_branch(repo, "saffron/TF-71", main_branch)
    head73 = _push_stacked_branch(repo, "saffron/TF-73", "saffron/TF-71")
    _git(repo, "checkout", "-q", main_branch)
    base_sha = _rev_parse(repo, main_branch)
    mirror, url = _mirror_of(tmp_path, repo, name="rev-chain-mirror.git")

    def _seed_chain(ledger, repo_id):
        t71 = _seed_task(
            ledger,
            repo_id,
            spec_id="TF-71",
            state="READY_FOR_REVIEW",
            branch="saffron/TF-71",
        )
        ledger.record_push(t71, head71)
        t73 = _seed_task(
            ledger,
            repo_id,
            spec_id="TF-73",
            state="READY_FOR_REVIEW",
            branch="saffron/TF-73",
        )
        ledger.record_push(t73, head73)
        return t71, t73

    # A shallower parent (TF-71) is stale, while the deepest (TF-73) is
    # fine. Only TF-71 is named.
    for gh in (None, _gh_open):
        ledger = Ledger(tmp_path / f"rev-shallow-{gh is None}.db")
        repo_id = _seed_repo(tmp_path, ledger, "/o")
        t71, _t73 = _seed_chain(ledger, repo_id)
        ledger.set_task_state(t71, "REVIEW_INCOMPLETE")
        with pytest.raises(task._StackingRefused) as excinfo:
            task._resolve_stacked_on(
                ledger,
                repo_id,
                ["TF-71", "TF-73"],
                mirror=mirror,
                url=url,
                base_sha=base_sha,
                spec_id="SY-1",
                emit=lambda _: None,
                gh=gh,
            )
        assert "TF-71 is REVIEW_INCOMPLETE" in excinfo.value.reason
        assert "TF-73" not in excinfo.value.reason
        assert "REBUTTAL_UNJUDGED" not in excinfo.value.reason
        ledger.close()

    # TF-73 and TF-71 are both fine, but a third, off-chain parent, TF-90,
    # is stale. Its own reason is named, never the chain conflict.
    repo2, main2 = _pushed_saffron_repo(
        tmp_path,
        "repo-rev-offchain",
        [
            ("p71.md", _chain_spec_text("TF-71")),
            ("p73.md", _chain_spec_text("TF-73", depends_on=["TF-71"])),
            ("p90.md", _chain_spec_text("TF-90")),
        ],
    )
    o_head71 = _push_stacked_branch(repo2, "saffron/TF-71", main2)
    o_head73 = _push_stacked_branch(repo2, "saffron/TF-73", "saffron/TF-71")
    _git(repo2, "checkout", "-q", main2)
    o_base_sha = _rev_parse(repo2, main2)
    o_mirror, o_url = _mirror_of(tmp_path, repo2, name="rev-offchain-mirror.git")

    for gh in (None, _gh_open):
        ledger = Ledger(tmp_path / f"rev-offchain-{gh is None}.db")
        repo_id = _seed_repo(tmp_path, ledger, "/o")
        t71 = _seed_task(
            ledger,
            repo_id,
            spec_id="TF-71",
            state="READY_FOR_REVIEW",
            branch="saffron/TF-71",
        )
        ledger.record_push(t71, o_head71)
        t73 = _seed_task(
            ledger,
            repo_id,
            spec_id="TF-73",
            state="READY_FOR_REVIEW",
            branch="saffron/TF-73",
        )
        ledger.record_push(t73, o_head73)
        _seed_task(
            ledger,
            repo_id,
            spec_id="TF-90",
            state="REVIEW_INCOMPLETE",
            pr_url="https://example.invalid/pull/rev90",
        )
        with pytest.raises(task._StackingRefused) as excinfo:
            task._resolve_stacked_on(
                ledger,
                repo_id,
                ["TF-73", "TF-90"],
                mirror=o_mirror,
                url=o_url,
                base_sha=o_base_sha,
                spec_id="SY-1",
                emit=lambda _: None,
                gh=gh,
            )
        assert "TF-90 is REVIEW_INCOMPLETE" in excinfo.value.reason
        assert "outside" not in excinfo.value.reason
        assert "chain" not in excinfo.value.reason
        ledger.close()

    # TF-73 is `REBUTTAL_UNJUDGED` with a stale push, and TF-90 is
    # `REVIEW_INCOMPLETE` with none. Both are named in their own state.
    for gh in (None, _gh_open):
        ledger = Ledger(tmp_path / f"rev-both-{gh is None}.db")
        repo_id = _seed_repo(tmp_path, ledger, "/o")
        t71 = _seed_task(
            ledger,
            repo_id,
            spec_id="TF-71",
            state="READY_FOR_REVIEW",
            branch="saffron/TF-71",
        )
        ledger.record_push(t71, o_head71)
        t73 = _seed_task(
            ledger,
            repo_id,
            spec_id="TF-73",
            state="READY_FOR_REVIEW",
            branch="saffron/TF-73",
        )
        ledger.record_push(t73, o_head73)
        ledger.set_task_state(t73, "REBUTTAL_UNJUDGED")
        _seed_task(
            ledger,
            repo_id,
            spec_id="TF-90",
            state="REVIEW_INCOMPLETE",
            pr_url="https://example.invalid/pull/rev90b",
        )
        with pytest.raises(task._StackingRefused) as excinfo:
            task._resolve_stacked_on(
                ledger,
                repo_id,
                ["TF-73", "TF-90"],
                mirror=o_mirror,
                url=o_url,
                base_sha=o_base_sha,
                spec_id="SY-1",
                emit=lambda _: None,
                gh=gh,
            )
        assert "TF-73 is REBUTTAL_UNJUDGED" in excinfo.value.reason
        assert "TF-90 is REVIEW_INCOMPLETE" in excinfo.value.reason
        assert "its latest run pushed nothing" not in excinfo.value.reason
        assert "their latest run pushed nothing" in excinfo.value.reason
        ledger.close()

    # A deepest parent that pushed in `REVIEW_INCOMPLETE` stacks on its head, in both `gh` modes.
    # Numeric ids, unlike TF-A/TF-B above: nothing here is stale, so the chain check runs and must parse.
    for use_gh in (False, True):
        repo3, main3 = _pushed_saffron_repo(
            tmp_path,
            f"repo-rev-deepok-{use_gh}",
            [
                ("pa.md", _chain_spec_text("TF-94")),
                ("pb.md", _chain_spec_text("TF-95", depends_on=["TF-94"])),
            ],
        )
        head_a2 = _push_stacked_branch(repo3, "saffron/TF-94", main3)
        head_b2 = _push_stacked_branch(repo3, "saffron/TF-95", "saffron/TF-94")
        _git(repo3, "checkout", "-q", main3)

        ledger = Ledger(tmp_path / f"rev-deepok-{use_gh}.db")
        repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo3))
        parent_a2 = _seed_task(
            ledger,
            repo_id,
            spec_id="TF-94",
            state="READY_FOR_REVIEW",
            branch="saffron/TF-94",
        )
        ledger.record_push(parent_a2, head_a2)
        parent_b2 = _seed_task(
            ledger,
            repo_id,
            spec_id="TF-95",
            state="READY_FOR_REVIEW",
            branch="saffron/TF-95",
            pr_url="https://example.invalid/pull/revbok",
        )
        ledger.set_task_state(parent_b2, "REVIEWING")
        ledger.set_task_state(parent_b2, "REVIEW_INCOMPLETE")
        ledger.record_push(parent_b2, head_b2)

        if use_gh:
            args = _namespace(repo3, tmp_path)
            args.spec = _ceiling_spec(tmp_path, depends_on="[TF-94, TF-95]")
            monkeypatch.setattr("saffron.cli.run_gh", _gh_open)
            cell_spec, printed = _capture_cell_spec(
                monkeypatch, repo3, tmp_path, args, capsys, ledger=ledger
            )
            assert cell_spec.stacked_on == head_b2
            assert "refused" not in printed
        else:
            mirror3, url3 = _mirror_of(
                tmp_path, repo3, name=f"rev-deepok-{use_gh}-mirror.git"
            )
            base_sha3 = _rev_parse(repo3, main3)
            stacked_on, branch = task._resolve_stacked_on(
                ledger,
                repo_id,
                ["TF-94", "TF-95"],
                mirror=mirror3,
                url=url3,
                base_sha=base_sha3,
                spec_id="SY-2",
                emit=lambda _: None,
                gh=None,
            )
            assert (stacked_on, branch) == (head_b2, "saffron/TF-95")
        ledger.close()


def test_no_repo_id_or_no_depends_on_resolves_unstacked(tmp_path):
    """A repo the ledger has never seen and a spec naming no parent are both
    the ordinary case, not an edge one — neither should need a task row to
    answer `(None, None)`."""
    repo = _local_origin(tmp_path)
    _push_parent_branch(repo, "saffron/SY-9")
    mirror, url = _mirror_of(tmp_path, repo)

    ledger = Ledger(tmp_path / "l.db")
    repo_id = _seed_repo(tmp_path, ledger, "/o")
    task_id = _seed_task(ledger, repo_id, spec_id="SY-9", state="READY_FOR_REVIEW")
    ledger.record_push(task_id, "1" * 40)

    resolve = functools.partial(
        task._resolve_stacked_on,
        mirror=mirror,
        url=url,
        spec_id="SY-9",
        emit=lambda _: None,
    )
    assert resolve(ledger, None, ["SY-9"]) == (None, None)
    assert resolve(ledger, repo_id, []) == (None, None)
    ledger.close()


def test_a_specs_declared_witnesses_reach_the_cell(tmp_path, monkeypatch, capsys):
    """`cli.load_spec` parses the operator's host-side copy before the cell
    starts, so the witnesses the gate checks were never in `/work` — that, and
    `.saffron/**` being outside `touches`, is what stops the cell relaxing one.
    Parsed and then discarded would leave the gate with nothing to check."""
    repo = _local_origin(tmp_path)
    args = _namespace(repo, tmp_path)
    spec = tmp_path / "SY-3.md"
    spec.write_text(
        "---\nid: SY-3\ntitle: Three\ntype: feature\ntouches: ['src/**']\n"
        "acceptance:\n"
        "  - claim: it works\n"
        "    witness: tests/test_x.py::test_it_works\n"
        "---\n\nbody\n"
    )
    args.spec = spec

    cell_spec, _printed = _capture_cell_spec(monkeypatch, repo, tmp_path, args, capsys)

    assert [c.witness for c in cell_spec.acceptance] == [
        "tests/test_x.py::test_it_works"
    ]


def test_the_base_is_the_remote_default_branch_not_the_checkout(tmp_path, monkeypatch):
    """A task started from a feature branch is still cut from the default branch.

    The property §4.2 needs: a task's base must not depend on where the
    operator was standing.
    """
    repo = _repo_with_commit(tmp_path / "repo")
    default_head = _rev_parse(repo, "HEAD")
    # The bare clone MUST be taken before the branch switch: `git clone --bare`
    # copies the source's HEAD, and `default_branch` reads that symref.
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(repo), str(remote)], check=True)
    _git(repo, "remote", "add", "origin", str(remote))

    _git(repo, "checkout", "-q", "-b", "joel/feature")
    (repo / "extra.txt").write_text("local only\n")
    _git(repo, "add", "-A")
    _git(
        repo, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "local only"
    )
    assert _rev_parse(repo, "HEAD") != default_head

    captured: dict[str, str] = {}

    def _capture(cell_spec, **kwargs):
        captured["base_sha"] = cell_spec.base_sha
        raise SystemExit(0)

    # A local-path origin, not shaped like a forge remote, so the preflight
    # slug is faked rather than the fixture contorted into a github.com URL.
    monkeypatch.setattr("saffron.phases.package.github_slug", lambda _url: "o/r")
    monkeypatch.setattr("saffron.task.run_one_cell", _capture)
    with pytest.raises(SystemExit):
        cli._run_cell(
            _namespace(repo, tmp_path), Ledger(tmp_path / "l.db"), tmp_path / "out"
        )

    assert captured["base_sha"] == default_head


def test_a_missing_token_fails_before_the_image_is_built(tmp_path, monkeypatch):
    """`session` forwards the token only if it is set, so an unset one bought a
    full preflight and then reached the agent as "Not logged in"."""
    repo = _repo_with_commit(tmp_path / "repo")
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)

    reached = False

    def _reached(*_a, **_k):
        nonlocal reached
        reached = True
        raise SystemExit(0)

    # The mirror is the first thing `_run_cell` touches; nothing may run.
    # Patched at the canonical module, not through `cli`'s own namespace:
    # the hoist into `preflight.prepare_mirror` moved the call site, and a
    # dotted string through `saffron.cli` would have to keep tracking where
    # the call lives rather than what it calls.
    monkeypatch.setattr("saffron.repos.mirror.ensure_mirror", _reached)
    with pytest.raises(RuntimeError, match="CLAUDE_CODE_OAUTH_TOKEN is unset"):
        cli._run_cell(
            _namespace(repo, tmp_path), Ledger(tmp_path / "l.db"), tmp_path / "out"
        )
    assert not reached


def test_one_cell_still_prepares_itself_in_order_after_the_hoist(tmp_path, monkeypatch):
    """`_run_cell`'s own preparation, unchanged in order by the hoist into
    `preflight.prepare_mirror`: the token refusal still fires before the
    mirror is ever touched, and the mirror fetch, the non-forge origin
    refusal and the default-branch pin all still happen before a cell
    starts (`SA-0048`) — asserted on the order calls land in, not on the
    exit code alone."""
    order: list[str] = []

    def _mk(name, result):
        def _fn(*_a, **_k):
            order.append(name)
            return result

        return _fn

    monkeypatch.setattr(
        preflight.git_mirror, "ensure_mirror", _mk("mirror", tmp_path / "m")
    )
    monkeypatch.setattr(
        preflight.package_phase,
        "real_remote",
        _mk("real_remote", "https://github.com/o/r.git"),
    )
    monkeypatch.setattr(preflight.package_phase, "github_slug", _mk("origin", "o/r"))
    monkeypatch.setattr(
        preflight.package_phase,
        "fetch_default_branch",
        _mk("default_branch", ("main", "a" * 40)),
    )

    def _started(*_a, **_k):
        order.append("cell")
        raise SystemExit(0)

    monkeypatch.setattr(task, "run_one_cell", _started)

    repo = _repo_with_commit(tmp_path / "repo")
    with pytest.raises(SystemExit):
        cli._run_cell(
            _namespace(repo, tmp_path), Ledger(tmp_path / "l.db"), tmp_path / "out"
        )

    assert order == ["mirror", "real_remote", "origin", "default_branch", "cell"]

    # And the token refusal still fires before any of it: nothing above ran.
    order.clear()
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="CLAUDE_CODE_OAUTH_TOKEN is unset"):
        cli._run_cell(
            _namespace(repo, tmp_path), Ledger(tmp_path / "l2.db"), tmp_path / "out"
        )
    assert order == []


def test_a_spec_whose_touches_are_protected_refuses_before_the_cell_starts(
    tmp_path, monkeypatch, capsys
):
    """`SA-0023`'s attended-path witness, end to end: a real `.saffron/
    policy.yaml` at `base_sha`, a real spec whose `touches` collide with one
    of its literal entries, driven through the real `cli._run_cell` — not a
    refusal reason handed to an assertion. `SA-0021`'s own shape: `DESIGN.md`
    declared in `touches`."""
    repo = _local_origin_with_policy(
        tmp_path, "protected:\n  - DESIGN.md\n  - CONTEXT.md\n"
    )
    args = _namespace(repo, tmp_path)
    args.spec = tmp_path / "SY-9.md"
    args.spec.write_text(
        "---\nid: SY-9\ntitle: Nine\ntype: docs\ntouches: ['DESIGN.md']\n---\n\n"
        "## Acceptance criteria\n- [ ] it works\n"
    )
    monkeypatch.setattr("saffron.phases.package.github_slug", lambda _url: "o/r")
    started = False

    def _started(*_a, **_k):
        nonlocal started
        started = True
        raise SystemExit(0)

    monkeypatch.setattr("saffron.task.run_one_cell", _started)
    ledger = Ledger(tmp_path / "l.db")

    result = cli._run_cell(args, ledger, tmp_path / "out")

    assert result == 1
    assert not started  # no cell, no model call
    out = capsys.readouterr().out
    assert "DESIGN.md" in out
    assert "protected" in out
    assert "forbidden" in out
    # No row left behind: the refusal happened before a task ever existed.
    count = ledger._db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
    assert count == 0
    ledger.close()


def test_a_spec_touching_claude_refuses_before_the_cell_starts(
    tmp_path, monkeypatch, capsys
):
    """`SA-0279`'s own witness (backlog item b-e471bd), end to end: a real
    `policy.yaml` protecting nothing, and a real spec whose `touches` reach
    `.claude/`, driven through the real `cli._run_cell`."""
    repo = _local_origin_with_policy(tmp_path, "protected: []\n")
    args = _namespace(repo, tmp_path)
    args.spec = tmp_path / "SY-9.md"
    args.spec.write_text(
        "---\nid: SY-9\ntitle: Nine\ntype: feature\n"
        "touches: ['.claude/skills/x/SKILL.md', 'src/**']\n---\n\n"
        "## Acceptance criteria\n- [ ] it works\n"
    )
    monkeypatch.setattr("saffron.phases.package.github_slug", lambda _url: "o/r")
    started = False

    def _started(*_a, **_k):
        nonlocal started
        started = True
        raise SystemExit(0)

    monkeypatch.setattr("saffron.task.run_one_cell", _started)
    ledger = Ledger(tmp_path / "l.db")

    result = cli._run_cell(args, ledger, tmp_path / "out")

    assert result == 1
    assert not started  # no cell, no model call
    out = capsys.readouterr().out
    assert out.startswith("SY-9")
    assert "'.claude/skills/x/SKILL.md'" in out
    assert "lands by hand" in out
    # No row left behind: the refusal happened before a task ever existed.
    count = ledger._db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
    assert count == 0
    ledger.close()


def _repo_with_spec(
    tmp_path,
    *,
    spec_text,
    dirname="repo",
    extra_specs=None,
    policy_yaml=None,
    markers=None,
):
    """A repo whose `origin` is a local bare clone, cut *after* the spec is
    committed — so the remote's default-branch head, which is what `_queue`
    (like `_run_cell`) exports `.saffron/` from, actually contains it. A
    local-path origin, not a forge remote, so `github_slug` genuinely fails on
    it rather than needing to be faked.

    `policy_yaml` is `None` by default — every caller before `SA-0023` gets a
    repo with no `.saffron/policy.yaml` at all, exactly as before, since
    `_protected_paths` is best-effort about that (`cli.py`).

    `markers` is `{path: spec_id}` — real `saffron:retired-by` markers
    (`SA-0027`) committed at the same sha as the specs, `None` by default so
    every caller before `SA-0027` gets exactly the repo it already had."""
    repo = tmp_path / dirname
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "f.txt").write_text("a\n")
    specs = repo / ".saffron" / "specs"
    specs.mkdir(parents=True)
    (specs / "SY-1.md").write_text(spec_text)
    for name, text in (extra_specs or {}).items():
        # `name` can nest under `done/` (b-e7898b). A plain `specs/<name>`
        # write before this needed no directory of its own to create.
        path = specs / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    if policy_yaml is not None:
        (repo / ".saffron" / "policy.yaml").write_text(policy_yaml)
    for path, spec_id in (markers or {}).items():
        marker = repo / path
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(f"# saffron:retired-by {spec_id}\n")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "first")
    remote = tmp_path / f"{dirname}-remote.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(repo), str(remote)], check=True)
    _git(repo, "remote", "add", "origin", str(remote))
    if policy_yaml is not None:
        # Same reason as `_local_origin_with_policy`: with the committed
        # and working-copy policies identical, a read of either passes and
        # the export-not-working-copy property has no witness.
        (repo / ".saffron" / "policy.yaml").write_text("protected: []\n")
    return repo


_A_SPEC = (
    "---\nid: SY-1\ntitle: One\ntype: chore\n---\n\n"
    "## Acceptance criteria\n- [ ] it works\n"
)

_A_QUEUED_SPEC = "---\nid: TE-2\ntitle: queued\ntype: chore\n---\n\nbody\n"


def test_a_spec_whose_retired_first_is_queued_at_base_refuses_before_the_cell_starts(
    tmp_path, monkeypatch, capsys
):
    """`saffron cell`'s own `retired_first` witness (backlog item b-e7898b):
    a real `done/` at `base_sha`, read through the real `cli._run_cell`, the
    same shape as the protected-touch witness,
    `test_a_spec_whose_touches_are_protected_refuses_before_the_cell_starts`."""
    repo = _repo_with_spec(
        tmp_path,
        spec_text=_A_SPEC,
        extra_specs={
            "queued.md": _A_QUEUED_SPEC,
            "done/broken.md": "no frontmatter here\n",
        },
    )
    args = _namespace(repo, tmp_path)
    args.spec = tmp_path / "SY-9.md"
    args.spec.write_text(
        "---\nid: SY-9\ntitle: Nine\ntype: feature\n"
        "touches: ['src/**']\nretired_first: ['TE-2']\n---\n\n"
        "## Acceptance criteria\n- [ ] it works\n"
    )
    # Moved in the working copy only, after `_repo_with_spec` cloned it:
    # `base_sha`, not that copy, is what gets read.
    (repo / ".saffron" / "specs" / "done").mkdir(exist_ok=True)
    (repo / ".saffron" / "specs" / "queued.md").rename(
        repo / ".saffron" / "specs" / "done" / "queued.md"
    )
    monkeypatch.setattr("saffron.phases.package.github_slug", lambda _url: "o/r")
    started = False

    def _started(*_a, **_k):
        nonlocal started
        started = True
        raise SystemExit(0)

    monkeypatch.setattr("saffron.task.run_one_cell", _started)
    ledger = Ledger(tmp_path / "l.db")

    result = cli._run_cell(args, ledger, tmp_path / "out")

    assert result == 1
    assert not started  # no cell, no model call
    out = capsys.readouterr().out
    assert out.startswith("SY-9")
    assert "refused" in out
    assert "retired_first" in out
    assert "TE-2" in out
    assert "not retired" in out
    assert "1 file in done/ could not be read as a spec" in out
    count = ledger._db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
    assert count == 0
    ledger.close()

    # The same precondition met: retired at `base_sha`, queued again only in
    # the working copy. The cell is reached despite that reversal.
    repo2 = _repo_with_spec(
        tmp_path,
        spec_text=_A_SPEC,
        dirname="repo2",
        extra_specs={"done/queued.md": _A_QUEUED_SPEC},
    )
    args2 = _namespace(repo2, tmp_path)
    args2.spec = tmp_path / "SY-10.md"
    args2.spec.write_text(
        "---\nid: SY-10\ntitle: Ten\ntype: feature\n"
        "touches: ['src/**']\nretired_first: ['TE-2']\n---\n\n"
        "## Acceptance criteria\n- [ ] it works\n"
    )
    (repo2 / ".saffron" / "specs" / "done" / "queued.md").rename(
        repo2 / ".saffron" / "specs" / "queued.md"
    )

    cell_spec, _printed = _capture_cell_spec(
        monkeypatch, repo2, tmp_path, args2, capsys
    )

    assert cell_spec.spec_id == "SY-10"

    # A third repo with no `.saffron` at `base_sha` at all. The line names
    # the failed read, never "not retired", and the exit is 2, not 1.
    third = tmp_path / "third"
    third.mkdir()
    repo3 = _local_origin(third)
    base_sha3 = _rev_parse(repo3, "HEAD")
    args3 = _namespace(repo3, tmp_path)
    args3.spec = tmp_path / "SY-11.md"
    args3.spec.write_text(
        "---\nid: SY-11\ntitle: Eleven\ntype: feature\n"
        "touches: ['src/**']\nretired_first: ['TE-2']\n---\n\n"
        "## Acceptance criteria\n- [ ] it works\n"
    )

    result3 = cli._run_cell(args3, Ledger(tmp_path / "l3.db"), tmp_path / "out3")

    assert result3 == 2
    out3 = capsys.readouterr().out
    assert out3.startswith("SY-11")
    assert "done/" in out3
    assert base_sha3 in out3
    assert "not retired" not in out3
    assert "refused" not in out3


def test_queue_prints_the_real_scheduler_queue_and_writes_nothing_to_the_ledger(
    tmp_path, capsys
):
    """The queue printed has to come from `saffron/scheduler.py`'s real
    `build_queue` reading real files, not a value the test hands the CLI and
    then asserts back — that defect shipped `SA-0005` green and was caught in
    `SA-0007`'s review. And a repo this ledger has never seen must stay
    unseen: an unseen repo resolves to no `repo_id`, so the reconcile
    `queue` now runs before it scans has nothing to ask about and writes
    nothing. `queue` does write, on a repo the ledger knows."""
    repo = _repo_with_spec(tmp_path, spec_text=_A_SPEC)
    home = tmp_path / "home"

    assert cli.main(["--home", str(home), "queue", "--repo", str(repo)]) == 0

    out = capsys.readouterr().out
    assert "SY-1" in out
    assert "queue: 1 candidate(s)" in out

    ledger = Ledger(home / "ledger.db")
    for table in ("repos", "runs", "tasks"):
        count = ledger._db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        assert count == 0, f"{table} should be empty against an unseen repo"
    ledger.close()


def test_the_attended_run_says_the_protected_check_did_not_run(
    tmp_path, monkeypatch, capsys
):
    """The attended path is the one that spends — an image build and a
    preflight suite follow. A check that could not run must say so before the
    money, which is the whole argument for running it here rather than at the
    plan checkpoint."""
    repo = _local_origin_with_policy(
        tmp_path, "protected: [oh: no: unbalanced\n", dirname="repo-attended-bad"
    )
    args = _namespace(repo, tmp_path)
    args.spec = tmp_path / "SY-9.md"
    args.spec.write_text(
        "---\nid: SY-9\ntitle: Nine\ntype: docs\ntouches: ['DESIGN.md']\n---\n\n"
        "## Acceptance criteria\n- [ ] it works\n"
    )
    monkeypatch.setattr("saffron.phases.package.github_slug", lambda _url: "o/r")
    monkeypatch.setattr(
        "saffron.task.run_one_cell",
        lambda *_a, **_k: (_ for _ in ()).throw(SystemExit(0)),
    )
    ledger = Ledger(tmp_path / "l.db")

    with pytest.raises(SystemExit):
        cli._run_cell(args, ledger, tmp_path / "out")

    out = capsys.readouterr().out
    # Unreadable, so nothing was refused — and the operator is told which
    # check did not run rather than being left to read `refusals: 0`.
    assert "policy.yaml at this base_sha could not be read" in out
    assert "this spec was not checked against the protected list" in out
    ledger.close()


def test_a_repo_with_no_saffron_dir_is_absence_and_says_nothing(
    tmp_path, monkeypatch, capsys
):
    """`git archive` fails on an unmatched pathspec, so every repo not yet
    onboarded reaches `_protected_paths_at`'s error handler — the ordinary
    case, not a broken one. Reporting it as an unreadable policy is the same
    absence-as-unreadability defect `_protected_paths` was fixed for, and the
    note would then print on every first run against a new repo."""
    repo = _local_origin(tmp_path)
    args = _namespace(repo, tmp_path)
    monkeypatch.setattr("saffron.phases.package.github_slug", lambda _url: "o/r")
    monkeypatch.setattr(
        "saffron.task.run_one_cell",
        lambda *_a, **_k: (_ for _ in ()).throw(SystemExit(0)),
    )
    ledger = Ledger(tmp_path / "l.db")

    with pytest.raises(SystemExit):
        cli._run_cell(args, ledger, tmp_path / "out")

    out = capsys.readouterr().out
    assert "could not be read" not in out
    assert "protected list" not in out
    ledger.close()


def test_the_attended_run_does_not_refuse_a_path_its_own_forbidden_bars(
    tmp_path, monkeypatch, capsys
):
    """The false-refusal direction, on the path that has shipped every spec in
    this repository — `_run_cell` never calls `build_queue`, so the gate-0
    witness does not cover it. A `protected` path the spec's own `forbidden`
    already bars is barred twice over (`validate_plan`, and `scope` against
    the diff since `SA-0024`), so refusing here costs a night for nothing."""
    repo = _local_origin_with_policy(
        tmp_path,
        "gates: {}\nprotected: ['DESIGN.md']\nintegrity:\n  test_paths: ['tests/**']\n",
        dirname="repo-attended-forbidden",
    )
    args = _namespace(repo, tmp_path)
    args.spec = tmp_path / "SY-8.md"
    args.spec.write_text(
        "---\nid: SY-8\ntitle: Eight\ntype: docs\ntouches: ['**']\n"
        "forbidden: ['DESIGN.md']\n---\n\n"
        "## Acceptance criteria\n- [ ] it works\n"
    )
    monkeypatch.setattr("saffron.phases.package.github_slug", lambda _url: "o/r")
    reached = []
    monkeypatch.setattr(
        "saffron.task.run_one_cell",
        lambda *_a, **_k: (reached.append(True), (_ for _ in ()).throw(SystemExit(0)))[
            0
        ],
    )
    ledger = Ledger(tmp_path / "l.db")

    with pytest.raises(SystemExit):
        cli._run_cell(args, ledger, tmp_path / "out")

    out = capsys.readouterr().out
    assert "refused" not in out, out
    assert reached, "the run was refused before it reached a cell"
    ledger.close()


def test_queue_says_the_protected_check_did_not_run_when_policy_is_unreadable(
    tmp_path, capsys
):
    """A scan that could not read `policy.yaml` must not print what a scan
    that read it and found no collision prints (§5.4) — and it must not claim
    the *other* refusals were the ones that did not run, which is the defect
    this whole gate removes one level up."""
    spec_text = (
        "---\nid: SY-1\ntitle: One\ntype: docs\ntouches: ['DESIGN.md']\n---\n\n"
        "## Acceptance criteria\n- [ ] it works\n"
    )
    repo = _repo_with_spec(
        tmp_path,
        spec_text=spec_text,
        dirname="repo-badpolicy",
        policy_yaml="protected: [oh: no: unbalanced\n",
    )
    home = tmp_path / "home"

    assert cli.main(["--home", str(home), "queue", "--repo", str(repo)]) == 0

    out = capsys.readouterr().out
    # This repo's origin is a local bare clone, so no slug resolves and the
    # `gh` note legitimately prints too. The property is per-line: the policy
    # note must carry its own consequence, not borrow the `gh` one.
    policy_line = next(
        line for line in out.splitlines() if "policy.yaml at this base_sha" in line
    )
    assert "no spec was checked against the protected list" in policy_line
    assert "open-pull-request" not in policy_line


def test_queue_says_nothing_when_a_repo_simply_declares_no_policy(tmp_path, capsys):
    """Absent is not unreadable. Every repo not yet onboarded has no
    `policy.yaml`, and that is the ordinary case, not a skipped check."""
    spec_text = (
        "---\nid: SY-1\ntitle: One\ntype: docs\ntouches: ['src/**']\n---\n\n"
        "## Acceptance criteria\n- [ ] it works\n"
    )
    repo = _repo_with_spec(tmp_path, spec_text=spec_text, dirname="repo-nopolicy")
    home = tmp_path / "home"

    assert cli.main(["--home", str(home), "queue", "--repo", str(repo)]) == 0

    assert "protected list" not in capsys.readouterr().out


def test_queue_refuses_a_spec_whose_touches_match_a_protected_path(tmp_path, capsys):
    """`SA-0023`'s scan-side witness: a real `.saffron/policy.yaml` declaring
    `protected:`, and a real spec whose `touches` collide with one of its
    literal entries, driven through the real `saffron queue` — not a
    refusal reason handed to an assertion."""
    spec_text = (
        "---\nid: SY-1\ntitle: One\ntype: docs\ntouches: ['DESIGN.md']\n---\n\n"
        "## Acceptance criteria\n- [ ] it works\n"
    )
    repo = _repo_with_spec(
        tmp_path,
        spec_text=spec_text,
        dirname="repo-protected",
        policy_yaml="protected:\n  - DESIGN.md\n  - CONTEXT.md\n",
    )
    home = tmp_path / "home"

    assert cli.main(["--home", str(home), "queue", "--repo", str(repo)]) == 0

    out = capsys.readouterr().out
    assert "queue: 0 candidate(s)" in out
    assert "refusals: 1" in out
    assert "SY-1.md" in out
    assert "DESIGN.md" in out
    assert "protected" in out
    assert "forbidden" in out


def test_queue_refuses_a_spec_whose_touches_cannot_reach_its_own_marker(
    tmp_path, capsys
):
    """`SA-0027`'s scan-side witness: a real `saffron:retired-by` marker
    committed alongside the spec, and a real spec whose `touches` do not
    cover it, driven through the real `saffron queue`."""
    spec_text = (
        "---\nid: SY-1\ntitle: One\ntype: feature\ntouches: ['saffron/x.py']\n"
        "---\n\n## Acceptance criteria\n- [ ] it works\n"
    )
    repo = _repo_with_spec(
        tmp_path,
        spec_text=spec_text,
        dirname="repo-marker",
        markers={"tests/test_package.py": "SY-1"},
    )
    home = tmp_path / "home"

    assert cli.main(["--home", str(home), "queue", "--repo", str(repo)]) == 0

    out = capsys.readouterr().out
    assert "queue: 0 candidate(s)" in out
    assert "refusals: 1" in out
    assert "tests/test_package.py" in out
    assert "saffron/x.py" in out


def test_queue_prints_a_dangling_marker_by_its_own_repo_relative_path(tmp_path, capsys):
    """A marker naming a spec id nothing in the specs directory declares gets
    its own line — `SA-0024`'s `done/` rule applied to a marker instead of a
    `depends_on` — and it names a path the export never held, so `_print_queue`
    must not raise trying to make it relative to the export root."""
    repo = _repo_with_spec(
        tmp_path,
        spec_text=_A_SPEC,
        dirname="repo-ghost",
        markers={"saffron/ghost.py": "ZZ-404"},
    )
    home = tmp_path / "home"

    assert cli.main(["--home", str(home), "queue", "--repo", str(repo)]) == 0

    out = capsys.readouterr().out
    # SY-1 is unrelated to the dangling marker and is still queued.
    assert "queue: 1 candidate(s)" in out
    assert "refusals: 1" in out
    assert "saffron/ghost.py" in out
    assert "ZZ-404" in out


def test_queue_says_which_refusals_did_not_run_when_no_slug_resolves(tmp_path, capsys):
    """A local-path origin has no GitHub slug. The two refusals that need one
    must not silently no-op — an empty refusal list from a scan that could not
    check GitHub must not read the same as a clean one."""
    repo = _repo_with_spec(tmp_path, spec_text=_A_SPEC, dirname="repo-noslug")
    home = tmp_path / "home"

    assert cli.main(["--home", str(home), "queue", "--repo", str(repo)]) == 0

    out = capsys.readouterr().out
    assert "did not run" in out
    assert "open-pull-request" in out
    assert "touches-overlap" in out


def test_queue_hands_build_queue_a_real_gh_invoking_runner_once_a_slug_resolves(
    tmp_path, monkeypatch
):
    """The CLI, not a test double, has to hand `build_queue` a runner that
    *really* invokes `gh` once a slug resolves — only `github_slug` is faked
    here, exactly as `test_the_base_is_the_remote_default_branch_not_the_checkout`
    fakes it, for the same reason (a local-path origin is not shaped like a
    forge remote). Proof, the same way `test_build_queue_touches_no_network_and_no_cell`
    proves the opposite case in `tests/test_scheduler.py`: `tests/conftest.py`'s
    `no_host_tool_exec` guard raises the moment anything unmarked actually
    execs `gh`, and it fires here — this repo has no `gh` binary to call for
    real, so the guard firing is the only honest way to show the wiring reaches
    it rather than a `gh=` mock that would prove nothing about `cli.py`."""
    repo = _repo_with_spec(tmp_path, spec_text=_A_SPEC, dirname="repo-slug")
    home = tmp_path / "home"
    monkeypatch.setattr("saffron.cli.package_phase.github_slug", lambda _url: "o/r")

    with pytest.raises(HostToolExecInTest):
        cli.main(["--home", str(home), "queue", "--repo", str(repo)])


def test_queue_exits_two_when_the_repo_cannot_be_read(tmp_path):
    """No `origin` remote at all: the same infrastructure failure `_run_cell`
    treats as exit 2, not the slug-unresolved case `queue` tolerates."""
    repo = _repo_with_commit(tmp_path / "repo-no-origin")
    home = tmp_path / "home"

    assert cli.main(["--home", str(home), "queue", "--repo", str(repo)]) == 2


def test_queue_prints_paths_the_operator_can_open(tmp_path, capsys):
    """`build_queue` reads the specs out of a temporary export that is deleted
    before anything is printed, so an absolute path names a file that is
    already gone — and a spec that failed to parse has no id to fall back on,
    which leaves the path as the only thing identifying it."""
    repo = _repo_with_spec(
        tmp_path,
        spec_text=_A_SPEC,
        dirname="repo-paths",
        extra_specs={"SY-3.md": "no frontmatter at all\n"},
    )
    home = tmp_path / "home"

    assert cli.main(["--home", str(home), "queue", "--repo", str(repo)]) == 0

    out = capsys.readouterr().out
    assert "refusals: 1" in out
    assert ".saffron/specs/SY-3.md:" in out
    assert ".saffron/specs/SY-1.md" in out
    assert tempfile.gettempdir() not in out


def test_queue_reads_the_specs_at_base_sha_not_the_working_copy(tmp_path, capsys):
    """The fixture commits its spec before cutting the remote, so a `_queue`
    that read `repo/.saffron/specs` straight from the working copy would pass
    every other test here. A spec committed locally and never pushed is the
    witness: `base_sha` is the remote's default-branch head, so it must not
    reach the queue."""
    repo = _repo_with_spec(tmp_path, spec_text=_A_SPEC, dirname="repo-basesha")
    (repo / ".saffron" / "specs" / "SY-2.md").write_text(
        _A_SPEC.replace("SY-1", "SY-2")
    )
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "unpushed")
    home = tmp_path / "home"

    assert cli.main(["--home", str(home), "queue", "--repo", str(repo)]) == 0

    out = capsys.readouterr().out
    assert "queue: 1 candidate(s)" in out
    assert "SY-1" in out
    assert "SY-2" not in out


def _bare(path: Path) -> Path:
    """A real bare repository at `path`, so a `RoutedRecord` resolving it
    as a mirror can append to it (item 170)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "--bare", str(path)], check=True)
    return path


def _routed_ledger(path: Path) -> Ledger:
    """A `Ledger` built with a `RoutedRecord`, the way every `saffron`
    command's own shared `Ledger` is (item 170): a task seeded through it
    writes its facts to its own mirror, where a later command's fresh
    `RoutedRecord` over the same mirror then finds them."""
    ledger = Ledger(path, record=RoutedRecord(lambda key: ledger.record_home(key)))
    return ledger


def _seed_repo(tmp_path, ledger, origin, *, name="repo"):
    mirror = _bare(Path(tempfile.mkdtemp(dir=tmp_path)) / "mirror.git")
    return ledger.upsert_repo(name, origin, str(mirror), policy_sha="p" * 64)


def _seed_task(
    ledger, repo_id, *, spec_id, state, pr_url=None, spec_sha="s" * 40, branch=None
):
    run_id = ledger.create_run(repo_id, base_sha="a" * 40)
    task_id = ledger.create_task(
        run_id,
        spec_id=spec_id,
        spec_sha=spec_sha,
        branch=branch or f"saffron/{spec_id}",
    )
    ledger.set_task_state(task_id, state)
    if pr_url is not None:
        ledger._db.execute(
            "UPDATE tasks SET pr_url = ? WHERE task_id = ?", (pr_url, task_id)
        )
        ledger._db.commit()
    return task_id


def _task_state(home, task_id):
    ledger = Ledger(home / "ledger.db")
    row = ledger._db.execute(
        "SELECT state FROM tasks WHERE task_id = ?", (task_id,)
    ).fetchone()
    ledger.close()
    return row["state"]


def _checkout_with_origin(tmp_path, url, *, dirname="checkout"):
    """A `git init` directory with no commit and no fetch, whose `origin`
    is a GitHub URL added by hand. `real_remote` reads it and `adopt`
    fetches nothing, so this is enough to resolve a slug without reaching
    any forge."""
    repo = tmp_path / dirname
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "remote", "add", "origin", url)
    return repo


def _redirect_push(tmp_path: Path, url: str, destination: Path) -> Path:
    """A `GIT_CONFIG_GLOBAL` file whose `pushInsteadOf` sends a push to
    `url` onto `destination` instead. `git remote get-url` still reads
    `url`, so `real_remote` and `github_slug` see it unchanged. The push
    itself lands on a real bare repo under `GIT_ALLOW_PROTOCOL=file`,
    measured on git 2.54.0 and git 2.47.3."""
    config = tmp_path / "push-redirect-gitconfig"
    config.write_text(f'[url "{destination}"]\n\tpushInsteadOf = {url}\n')
    return config


def _task_row(ledger, task_id):
    return dict(
        ledger._db.execute(
            "SELECT * FROM tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
    )


def _dump_tasks(ledger):
    return [
        dict(row) for row in ledger._db.execute("SELECT * FROM tasks ORDER BY task_id")
    ]


def _fake_gh_says_merged(argv):
    """A `gh` double where every pull request merged into `main`, the
    base `gh repo view` always answers. No `gh api compare` call is
    needed, since a base equal to the default branch lands outright."""
    if argv[:3] == ["gh", "repo", "view"]:
        return subprocess.CompletedProcess(
            argv, 0, '{"defaultBranchRef": {"name": "main"}}', ""
        )
    return subprocess.CompletedProcess(
        argv,
        0,
        '{"state": "MERGED", "reviewDecision": null, "baseRefName": "main"}',
        "",
    )


def _fake_gh_says_changes_requested(argv):
    return subprocess.CompletedProcess(
        argv, 0, '{"state": "OPEN", "reviewDecision": "CHANGES_REQUESTED"}', ""
    )


def _no_gh(_argv):
    raise FileNotFoundError("gh")


@pytest.mark.parametrize(
    "fake_gh, expect_state, expect_substring",
    [
        (_fake_gh_says_merged, "MERGED", "MERGED"),
        (_no_gh, "READY_FOR_REVIEW", "could not be run"),
    ],
    ids=["gh-answers", "gh-missing"],
)
def test_reconcile_writes_what_gh_says_or_withholds_when_it_cannot_answer(
    tmp_path, monkeypatch, capsys, fake_gh, expect_state, expect_substring
):
    """`saffron reconcile --repo .`, end to end: seed the ledger the way a
    prior night would have, drive the real command through `cli.main`, and
    check the row rather than handing `set_task_state` the value under test.
    A `gh` that cannot run leaves it exactly as it found it."""
    repo = _repo_with_spec(tmp_path, spec_text=_A_SPEC, dirname="repo-reconcile")
    home = tmp_path / "home"
    home.mkdir()
    ledger = _routed_ledger(home / "ledger.db")
    repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
    task_id = _seed_task(
        ledger,
        repo_id,
        spec_id="SY-9",
        state="READY_FOR_REVIEW",
        pr_url="https://github.com/o/r/pull/9",
    )
    ledger.close()
    monkeypatch.setattr("saffron.cli.run_gh", fake_gh)

    assert cli.main(["--home", str(home), "reconcile", "--repo", str(repo)]) == 0

    assert expect_substring in capsys.readouterr().out
    assert _task_state(home, task_id) == expect_state


def test_reconcile_names_the_base_a_pull_request_merged_into_off_the_default_branch(
    tmp_path, monkeypatch, capsys
):
    """`saffron reconcile` prints one line for a task whose pull request
    merged off the default branch, naming the task and the base it merged
    into. The row stays as it was, gets no `→ MERGED` line, and a scan
    whose only news is this task does not print `nothing moved` (b-72892c)."""
    repo = _repo_with_spec(tmp_path, spec_text=_A_SPEC, dirname="repo-left")
    home = tmp_path / "home"
    home.mkdir()
    ledger = _routed_ledger(home / "ledger.db")
    repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
    url = "https://github.com/o/r/pull/44"
    task_id = _seed_task(
        ledger, repo_id, spec_id="SY-44", state="READY_FOR_REVIEW", pr_url=url
    )
    landed_url = "https://github.com/o/r/pull/45"
    landed_id = _seed_task(
        ledger, repo_id, spec_id="SY-45", state="READY_FOR_REVIEW", pr_url=landed_url
    )
    ledger.close()

    def fake_gh(argv):
        if argv[:3] == ["gh", "repo", "view"]:
            return subprocess.CompletedProcess(
                argv, 0, json.dumps({"defaultBranchRef": {"name": "main"}}), ""
            )
        if argv[:2] == ["gh", "api"]:
            return subprocess.CompletedProcess(argv, 0, "ahead", "")
        assert argv[:3] == ["gh", "pr", "view"]
        base = "main" if argv[3] == landed_url else "saffron/SY-0445"
        body = {
            "state": "MERGED",
            "reviewDecision": None,
            "baseRefName": base,
            "mergeCommit": {"oid": "e" * 40},
        }
        return subprocess.CompletedProcess(argv, 0, json.dumps(body), "")

    monkeypatch.setattr("saffron.cli.run_gh", fake_gh)

    # Beside a landed layer that moves to `MERGED`.
    assert cli.main(["--home", str(home), "reconcile", "--repo", str(repo)]) == 0
    out = capsys.readouterr().out
    assert f"reconcile: task {landed_id} → MERGED" in out
    left_lines = [line for line in out.splitlines() if f"task {task_id}'s " in line]
    assert len(left_lines) == 1 and "saffron/SY-0445" in left_lines[0]
    assert "→ MERGED" not in left_lines[0]
    assert _task_state(home, task_id) == "READY_FOR_REVIEW"

    # Again with the left task as the scan's only news.
    assert cli.main(["--home", str(home), "reconcile", "--repo", str(repo)]) == 0
    out = capsys.readouterr().out
    assert f"task {task_id}'s " in out and "saffron/SY-0445" in out
    assert "→ MERGED" not in out
    assert "nothing moved" not in out
    assert _task_state(home, task_id) == "READY_FOR_REVIEW"


def test_a_command_files_each_fact_it_writes_in_the_tasks_own_mirror(
    tmp_path, monkeypatch
):
    """The `Ledger` every `saffron` command shares is built with a
    `RoutedRecord` (item 170). `saffron reconcile` writes a `task_state`
    fact that lands on the seeded task's own ref, in its repo's own
    mirror."""
    isolated = tmp_path / "git-home"
    isolated.mkdir()
    monkeypatch.setenv("HOME", str(isolated))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(isolated))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    from saffron.record.refs import RefsRecord

    repo = _repo_with_spec(tmp_path, spec_text=_A_SPEC, dirname="repo-routed-cli")
    home = tmp_path / "home"
    home.mkdir()
    ledger = _routed_ledger(home / "ledger.db")
    repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
    mirror_path = Path(
        dict(
            ledger._db.execute(
                "SELECT mirror_path FROM repos WHERE repo_id = ?", (repo_id,)
            ).fetchone()
        )["mirror_path"]
    )
    task_id = _seed_task(
        ledger,
        repo_id,
        spec_id="SY-9",
        state="READY_FOR_REVIEW",
        pr_url="https://github.com/o/r/pull/9",
    )
    key = ledger.record_key(task_id)
    assert key is not None
    ledger.close()
    monkeypatch.setattr("saffron.cli.run_gh", _fake_gh_says_merged)

    assert cli.main(["--home", str(home), "reconcile", "--repo", str(repo)]) == 0

    facts = RefsRecord(mirror_path).read(key)
    states = [f.payload.get("state") for f in facts if f.kind == "task_state"]
    assert "MERGED" in states


_ADOPT_PR_NUMBER = "123"


def _fake_gh_names_a_pull_request(
    url, *, head_branch, number=_ADOPT_PR_NUMBER, slug="owner/repo", head_sha="c" * 40
):
    """A `gh pr view <number> --repo <slug> --json url,headRefOid,headRefName`
    fake. Its answer can differ in case from the origin's slug, so a version
    that builds the URL itself rather than asking fails against it.
    `head_branch` is required: every caller must say which branch the pull
    request heads, since `_adopt` now refuses on a mismatch.

    A call about a carried url, asked before that refusal, answers plain
    `OPEN` (b-72892c): `argv[3]` is then a url, never `number`."""

    def fake(argv):
        assert argv[:3] == ["gh", "pr", "view"]
        if argv[3] != number and argv[3].startswith("https://"):
            return subprocess.CompletedProcess(
                argv, 0, '{"state": "OPEN", "reviewDecision": null}', ""
            )
        assert argv[argv.index("--repo") + 1] == slug
        assert argv[-2:] == ["--json", "url,headRefOid,headRefName"]
        payload = {"url": url, "headRefOid": head_sha, "headRefName": head_branch}
        return subprocess.CompletedProcess(argv, 0, json.dumps(payload), "")

    return fake


class _FakeRegate:
    """A `regate.run_regate` double keyed by task id (b-619b7d).

    Each value in `outcomes` is a bare int, the decline shape, returned
    as given and writing no row. Or it is a `(head_sha, new_failures)`
    pair, recorded with `ledger.record_regate` before answering `0` for
    zero new failures and `1` otherwise, the contract `saffron/regate.py`
    returns. Every call asserts the task already carries a url. `_adopt`
    must record it before re-gating. `calls` names every task
    id this double was asked about, in order."""

    def __init__(self, outcomes: dict[int, typing.Any]) -> None:
        self.outcomes = outcomes
        self.calls: list[int] = []

    def __call__(self, task_id, *, repo, ledger, out_dir, mirror_path, gh):
        self.calls.append(task_id)
        carried = ledger._db.execute(
            "SELECT pr_url FROM tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
        assert carried is not None and carried["pr_url"]
        outcome = self.outcomes[task_id]
        if isinstance(outcome, int):
            return outcome
        head_sha, new_failures = outcome
        ledger.record_regate(
            task_id, head_sha=head_sha, baseline_sha="b" * 40, new_failures=new_failures
        )
        return 0 if new_failures == 0 else 1


def test_adopt_writes_the_url_gh_names_onto_the_specs_newest_task(
    tmp_path, monkeypatch, capsys
):
    """One task per state `adopt` takes. `EXHAUSTED` carries an empty
    `pr_url` beside a diff stat, and `NOT_IMPLEMENTED` a NULL one.
    `READY_FOR_REVIEW` carries a NULL one and is adopted with no re-gate.

    Every column but `pr_url` and `pushed_sha` reads back unchanged, and
    an older task of the same spec is untouched. `gh`'s answer differs
    in case from the slug, so a URL built from the slug and the number
    fails this. `NOT_IMPLEMENTED` and `EXHAUSTED` are each declined by
    their own re-gate, which has no row to keep. Neither moves state.
    Only the adopted head and url land."""
    repo = _checkout_with_origin(tmp_path, "https://github.com/owner/repo.git")
    home = tmp_path / "home"
    home.mkdir()
    adopted_url = "https://github.com/OWNER/REPO/pull/123"
    adopted_head = "c" * 40

    ledger = _routed_ledger(home / "ledger.db")
    repo_id = _seed_repo(tmp_path, ledger, "https://github.com/owner/repo.git")

    older = _seed_task(
        ledger,
        repo_id,
        spec_id="SY-OLD",
        state="MERGED",
        pr_url="https://github.com/o/r/pull/1",
    )
    older_before = _task_row(ledger, older)

    # A rejected, unadoptable older sibling of each spec, so `adopt` must
    # pick the newest row rather than the first one for that spec id.
    older_ni = _seed_task(ledger, repo_id, spec_id="SY-NI", state="REJECTED")
    not_implemented = _seed_task(
        ledger, repo_id, spec_id="SY-NI", state="NOT_IMPLEMENTED"
    )

    older_rfr = _seed_task(ledger, repo_id, spec_id="SY-RFR", state="REJECTED")
    ready = _seed_task(ledger, repo_id, spec_id="SY-RFR", state="DIAGNOSING")
    ledger.record_push(ready, "a" * 40)
    ledger.set_task_state(ready, "READY_FOR_REVIEW")

    older_ex = _seed_task(ledger, repo_id, spec_id="SY-EX", state="REJECTED")
    exhausted = _seed_task(ledger, repo_id, spec_id="SY-EX", state="DIAGNOSING")
    ledger.set_task_package(
        exhausted,
        "EXHAUSTED",
        branch="saffron/SY-EX",
        pushed_sha="",
        pr_url="",
        added=5,
        removed=2,
    )

    siblings = (older_ni, older_rfr, older_ex)
    befores = {
        task_id: _task_row(ledger, task_id)
        for task_id in (not_implemented, ready, exhausted, *siblings)
    }
    ledger.close()

    declines = _FakeRegate({not_implemented: 1, exhausted: 1})
    monkeypatch.setattr(cli.regate, "run_regate", declines)

    for spec_id, task_id, branch in (
        ("SY-NI", not_implemented, "saffron/SY-NI"),
        ("SY-RFR", ready, "saffron/SY-RFR"),
        ("SY-EX", exhausted, "saffron/SY-EX"),
    ):
        monkeypatch.setattr(
            cli,
            "run_gh",
            _fake_gh_names_a_pull_request(
                adopted_url, head_branch=branch, head_sha=adopted_head
            ),
        )
        assert (
            cli.main(
                [
                    "--home",
                    str(home),
                    "adopt",
                    spec_id,
                    _ADOPT_PR_NUMBER,
                    "--repo",
                    str(repo),
                ]
            )
            == 0
        )
        assert adopted_url in capsys.readouterr().out

        check = Ledger(home / "ledger.db")
        after = _task_row(check, task_id)
        check.close()
        before = befores[task_id]
        assert after["pr_url"] == adopted_url
        if task_id == ready:
            # Already resolved, as PACKAGE leaves it: it stays.
            assert after["pushed_sha"] == before["pushed_sha"]
        else:
            assert after["pushed_sha"] == adopted_head
        for column in ("state", "branch", "added", "removed"):
            assert after[column] == before[column], column

    assert sorted(declines.calls) == sorted([not_implemented, exhausted])

    check = Ledger(home / "ledger.db")
    assert _task_row(check, older) == older_before
    for sibling in siblings:
        assert _task_row(check, sibling) == befores[sibling]
    check.close()


def test_adopt_refuses_with_exit_one_and_writes_nothing(tmp_path, monkeypatch, capsys):
    """Every refusal path read from the ledger alone still refuses before
    any `gh` call. A missing ledger row or spec refuses. So does a newest
    task in a state adopt does not take. So does a dead newest task
    shadowing an older live one.

    A newest task that already carries a `pr_url` now asks `gh` too, and
    refuses only once `gh` names a different one, naming both urls. None
    of the ledger-only cases call `gh`. The last two cases ask `gh` once
    each, about a number it names nothing for. The whole table reads the
    same once every case above finishes."""
    repo = _checkout_with_origin(tmp_path, "https://github.com/owner/repo.git")
    no_history = _checkout_with_origin(
        tmp_path, "https://github.com/owner/none.git", dirname="checkout-none"
    )
    home = tmp_path / "home"
    home.mkdir()
    ledger = Ledger(home / "ledger.db")
    repo_id = _seed_repo(tmp_path, ledger, "https://github.com/owner/repo.git")

    takes = {
        "NOT_IMPLEMENTED",
        "READY_FOR_REVIEW",
        "EXHAUSTED",
        "MERGE_FAILED",
        "ORPHANED",
        "REBUTTAL_UNJUDGED",
        "REVIEW_INCOMPLETE",
    }
    others = sorted(state for state in typing.get_args(TaskState) if state not in takes)
    assert len(others) == 21

    carried = {}
    for i, state in enumerate(sorted(takes)):
        url = f"https://github.com/owner/repo/pull/{900 + i}"
        spec_id = f"SY-CARRIED-{i}"
        carried[spec_id] = url
        _seed_task(ledger, repo_id, spec_id=spec_id, state=state, pr_url=url)

    other_states = {}
    for i, state in enumerate(others):
        spec_id = f"SY-OTHER-{i}"
        other_states[spec_id] = state
        _seed_task(ledger, repo_id, spec_id=spec_id, state=state)

    _seed_task(ledger, repo_id, spec_id="SY-STACK", state="NOT_IMPLEMENTED")
    _seed_task(ledger, repo_id, spec_id="SY-STACK", state="MERGED")

    before = _dump_tasks(ledger)
    ledger.close()

    calls = []

    def unexpected_gh(argv):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 1, "", "unexpected")

    monkeypatch.setattr(cli, "run_gh", unexpected_gh)

    assert (
        cli.main(
            ["--home", str(home), "adopt", "SY-NOROW", "1", "--repo", str(no_history)]
        )
        == 1
    )
    assert "SY-NOROW" in capsys.readouterr().out

    assert (
        cli.main(["--home", str(home), "adopt", "SY-NOTASK", "1", "--repo", str(repo)])
        == 1
    )
    assert "SY-NOTASK" in capsys.readouterr().out

    for spec_id, state in other_states.items():
        assert (
            cli.main(["--home", str(home), "adopt", spec_id, "1", "--repo", str(repo)])
            == 1
        )
        assert state in capsys.readouterr().out

    assert (
        cli.main(["--home", str(home), "adopt", "SY-STACK", "1", "--repo", str(repo)])
        == 1
    )
    assert "MERGED" in capsys.readouterr().out

    assert calls == []

    # Each now asks `gh`, which names a different url. The refusal still
    # exits 1 and writes nothing, but only once `gh` answers.
    for spec_id, carried_url in carried.items():
        different_url = carried_url + "-different"
        monkeypatch.setattr(
            cli,
            "run_gh",
            _fake_gh_names_a_pull_request(
                different_url, head_branch=f"saffron/{spec_id}", number="1"
            ),
        )
        assert (
            cli.main(["--home", str(home), "adopt", spec_id, "1", "--repo", str(repo)])
            == 1
        )
        out = capsys.readouterr().out
        assert carried_url in out
        assert different_url in out

    def gh_returns_nonzero(argv):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 1, "", "no such pr")

    monkeypatch.setattr(cli, "run_gh", gh_returns_nonzero)
    seed_more = Ledger(home / "ledger.db")
    _seed_task(seed_more, repo_id, spec_id="SY-NOPR1", state="NOT_IMPLEMENTED")
    seed_more.close()
    assert (
        cli.main(["--home", str(home), "adopt", "SY-NOPR1", "404", "--repo", str(repo)])
        == 1
    )
    assert "404" in capsys.readouterr().out

    def gh_returns_blank(argv):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(cli, "run_gh", gh_returns_blank)
    seed_more = Ledger(home / "ledger.db")
    _seed_task(seed_more, repo_id, spec_id="SY-NOPR2", state="NOT_IMPLEMENTED")
    seed_more.close()
    assert (
        cli.main(["--home", str(home), "adopt", "SY-NOPR2", "405", "--repo", str(repo)])
        == 1
    )
    assert "405" in capsys.readouterr().out

    final_ledger = Ledger(home / "ledger.db")
    after = _dump_tasks(final_ledger)
    final_ledger.close()
    assert after[: len(before)] == before


def test_an_adopted_pull_request_is_a_fact_the_fold_keeps(tmp_path, monkeypatch):
    """An adoption's url and head are facts, not a bare `UPDATE`. Folding
    the record they are appended to rebuilds both.

    Every other column stands exactly as it did before the adoption.
    This holds for a `NOT_IMPLEMENTED` row and for an `EXHAUSTED` row
    with a recorded push and diff stat. Each is declined by its own
    re-gate, so neither moves state."""
    repo = _checkout_with_origin(tmp_path, "https://github.com/owner/repo.git")
    home = tmp_path / "home"
    home.mkdir()
    record = MemoryRecord()
    # `main` now passes its own `record` keyword. This fake ignores it and
    # keeps using the `MemoryRecord` above.
    monkeypatch.setattr(cli, "Ledger", lambda path, **_: Ledger(path, record=record))

    seed = Ledger(home / "ledger.db", record=record)
    repo_id = _seed_repo(tmp_path, seed, "https://github.com/owner/repo.git")
    not_implemented = _seed_task(
        seed, repo_id, spec_id="SY-FOLD-NI", state="NOT_IMPLEMENTED"
    )

    run_id = seed.create_run(repo_id, base_sha="a" * 40)
    exhausted = seed.create_task(
        run_id, spec_id="SY-FOLD-EX", spec_sha="s" * 40, branch="saffron/SY-FOLD-EX"
    )
    seed.set_task_package(
        exhausted,
        "EXHAUSTED",
        branch="saffron/SY-FOLD-EX",
        pushed_sha="p" * 40,
        pr_url="",
        added=9,
        removed=4,
    )

    befores = {
        "SY-FOLD-NI": _task_row(seed, not_implemented),
        "SY-FOLD-EX": _task_row(seed, exhausted),
    }
    seed.close()

    adopted_url = "https://github.com/owner/repo/pull/77"
    adopted_head = "f" * 40
    monkeypatch.setattr(
        cli.regate,
        "run_regate",
        _FakeRegate({not_implemented: 1, exhausted: 1}),
    )
    for spec_id, branch in (
        ("SY-FOLD-NI", "saffron/SY-FOLD-NI"),
        ("SY-FOLD-EX", "saffron/SY-FOLD-EX"),
    ):
        monkeypatch.setattr(
            cli,
            "run_gh",
            _fake_gh_names_a_pull_request(
                adopted_url, head_branch=branch, number="77", head_sha=adopted_head
            ),
        )
        assert (
            cli.main(["--home", str(home), "adopt", spec_id, "77", "--repo", str(repo)])
            == 0
        )

    folded = Ledger(tmp_path / "folded.db")
    outcome = fold(record, folded)
    assert outcome.skipped == []

    for spec_id, before in befores.items():
        row = dict(
            folded._db.execute(
                "SELECT * FROM tasks WHERE spec_id = ?", (spec_id,)
            ).fetchone()
        )
        assert row["pr_url"] == adopted_url
        assert row["pushed_sha"] == adopted_head
        for column in ("state", "branch", "added", "removed"):
            assert row[column] == before[column], column
    folded.close()


def test_a_merged_adopted_pull_request_admits_the_child_of_a_not_implemented_parent(
    tmp_path, monkeypatch, capsys
):
    """A parent whose only task ended `NOT_IMPLEMENTED`, with no push and
    no pull request, refuses its child, naming `NOT_IMPLEMENTED`. `adopt`
    with a red re-gate changes nothing about that but the recorded head.
    Only `reconcile` reading a merge moves the state, and the same
    `build_queue` scan then admits the child."""
    from saffron.scheduler import build_queue

    specs_dir = tmp_path / "specs"
    specs_dir.mkdir()
    parent_id, child_id = "SA-9901", "SA-9902"
    (specs_dir / "parent.md").write_text(
        f"---\nid: {parent_id}\ntitle: Parent\ntype: chore\n---\n\nParent body.\n"
    )
    (specs_dir / "child.md").write_text(
        f"---\nid: {child_id}\ntitle: Child\ntype: chore\n"
        f"depends_on: [{parent_id}]\n---\n\nChild body.\n"
    )
    parent_spec, parent_sha = intake.load_spec(specs_dir / "parent.md")

    repo = _checkout_with_origin(tmp_path, "https://github.com/owner/repo.git")
    home = tmp_path / "home"
    home.mkdir()

    def open_ledger():
        return _routed_ledger(home / "ledger.db")

    seed = open_ledger()
    repo_id = _seed_repo(tmp_path, seed, "https://github.com/owner/repo.git")
    parent_task = _seed_task(
        seed,
        repo_id,
        spec_id=parent_spec.id,
        state="NOT_IMPLEMENTED",
        spec_sha=parent_sha,
    )
    seed.close()

    check = open_ledger()
    before_candidates, before_refusals = build_queue(specs_dir, repo_id, check)
    check.close()
    assert [c.spec.id for c in before_candidates] == []
    assert len(before_refusals) == 1
    assert before_refusals[0].path == specs_dir / "child.md"
    assert "NOT_IMPLEMENTED" in before_refusals[0].reason

    adopted_url = "https://github.com/owner/repo/pull/55"
    adopted_head = "5" * 40
    monkeypatch.setattr(
        cli.regate, "run_regate", _FakeRegate({parent_task: (adopted_head, 3)})
    )
    monkeypatch.setattr(
        cli,
        "run_gh",
        _fake_gh_names_a_pull_request(
            adopted_url,
            head_branch=f"saffron/{parent_id}",
            number="55",
            head_sha=adopted_head,
        ),
    )
    assert (
        cli.main(["--home", str(home), "adopt", parent_id, "55", "--repo", str(repo)])
        == 0
    )
    capsys.readouterr()

    check = open_ledger()
    mid_candidates, mid_refusals = build_queue(specs_dir, repo_id, check)
    check.close()
    assert [c.spec.id for c in mid_candidates] == []
    assert len(mid_refusals) == 1
    assert "NOT_IMPLEMENTED" in mid_refusals[0].reason

    def fake_gh_merged(argv):
        if argv[:3] == ["gh", "repo", "view"]:
            return subprocess.CompletedProcess(
                argv, 0, json.dumps({"defaultBranchRef": {"name": "main"}}), ""
            )
        assert argv[:3] == ["gh", "pr", "view"]
        assert argv[3] == adopted_url
        return subprocess.CompletedProcess(
            argv,
            0,
            json.dumps(
                {"state": "MERGED", "reviewDecision": None, "baseRefName": "main"}
            ),
            "",
        )

    monkeypatch.setattr(cli, "run_gh", fake_gh_merged)
    assert cli.main(["--home", str(home), "reconcile", "--repo", str(repo)]) == 0
    capsys.readouterr()

    check = open_ledger()
    after_row = dict(
        check._db.execute(
            "SELECT state, pushed_sha FROM tasks WHERE task_id = ?", (parent_task,)
        ).fetchone()
    )
    assert after_row["state"] == "MERGED"
    # `adopt`'s red re-gate already recorded the adopted head.
    # `reconcile` never clears `pushed_sha` on a merge.
    assert after_row["pushed_sha"] == adopted_head

    candidates, refusals = build_queue(specs_dir, repo_id, check)
    check.close()
    assert [c.spec.id for c in candidates] == [child_id]
    assert refusals == []


def test_adopt_moves_a_task_whose_regate_is_green_on_the_adopted_head_to_ready_for_review(
    tmp_path, monkeypatch
):
    """For a newest task in `EXHAUSTED`, `NOT_IMPLEMENTED` or
    `MERGE_FAILED`, `adopt` records the url and the head, then re-gates
    once. A green re-gate naming the adopted head moves the task to
    `READY_FOR_REVIEW`, exiting 0.

    A child that both a plain and a `stack=True` scan refused before
    then becomes a candidate. The `stack=True` one names the adopted
    task and its branch as the child's `stack_base`."""
    from saffron.scheduler import StackBase, build_queue

    for i, parent_state in enumerate(("EXHAUSTED", "NOT_IMPLEMENTED", "MERGE_FAILED")):
        specs_dir = tmp_path / f"specs-{parent_state}"
        specs_dir.mkdir()
        parent_id = f"SA-98{i}0"
        child_id = f"SA-98{i}1"
        (specs_dir / "parent.md").write_text(
            f"---\nid: {parent_id}\ntitle: Parent\ntype: chore\n---\n\nBody.\n"
        )
        (specs_dir / "child.md").write_text(
            f"---\nid: {child_id}\ntitle: Child\ntype: chore\n"
            f"depends_on: [{parent_id}]\n---\n\nBody.\n"
        )
        parent_spec, parent_sha = intake.load_spec(specs_dir / "parent.md")

        repo = _checkout_with_origin(
            tmp_path, "https://github.com/owner/repo.git", dirname=f"co-{parent_state}"
        )
        home = tmp_path / f"home-{parent_state}"
        home.mkdir()
        ledger_path = home / "ledger.db"

        seed = _routed_ledger(ledger_path)
        repo_id = _seed_repo(tmp_path, seed, "https://github.com/owner/repo.git")
        # A rejected, no-url older sibling at the same spec_sha, so both
        # scans still refuse the child before the adopt (`SA-0026`).
        _seed_task(
            seed, repo_id, spec_id=parent_id, state="REJECTED", spec_sha=parent_sha
        )
        parent_task = _seed_task(
            seed, repo_id, spec_id=parent_id, state="DIAGNOSING", spec_sha=parent_sha
        )
        seed.set_task_package(
            parent_task,
            parent_state,
            branch=f"saffron/{parent_id}",
            pushed_sha="",
            pr_url="",
            added=3,
            removed=1,
        )
        seed.close()

        check = Ledger(ledger_path)
        plain_before, _ = build_queue(specs_dir, repo_id, check)
        stack_before, _ = build_queue(specs_dir, repo_id, check, stack=True)
        check.close()
        assert [c.spec.id for c in plain_before] == []
        assert [c.spec.id for c in stack_before] == []

        adopted_url = "https://github.com/owner/repo/pull/61"
        adopted_head = "6" * 40
        fake = _FakeRegate({parent_task: (adopted_head, 0)})
        monkeypatch.setattr(cli.regate, "run_regate", fake)
        monkeypatch.setattr(
            cli,
            "run_gh",
            _fake_gh_names_a_pull_request(
                adopted_url,
                head_branch=f"saffron/{parent_id}",
                number="61",
                head_sha=adopted_head,
            ),
        )
        assert (
            cli.main(
                ["--home", str(home), "adopt", parent_id, "61", "--repo", str(repo)]
            )
            == 0
        )
        assert fake.calls == [parent_task]

        check = Ledger(ledger_path)
        after_row = _task_row(check, parent_task)
        assert after_row["state"] == "READY_FOR_REVIEW"
        assert after_row["pr_url"] == adopted_url
        assert after_row["pushed_sha"] == adopted_head
        regated = check.regate(parent_task)
        assert regated is not None
        assert regated["head_sha"] == adopted_head

        plain_after, plain_refusals_after = build_queue(specs_dir, repo_id, check)
        stack_after, stack_refusals_after = build_queue(
            specs_dir, repo_id, check, stack=True
        )
        check.close()

        assert [c.spec.id for c in plain_after] == [child_id]
        assert plain_refusals_after == []
        assert [c.spec.id for c in stack_after] == [child_id]
        assert stack_refusals_after == []
        assert stack_after[0].stack_base == StackBase(
            spec_id=parent_id, task_id=parent_task, branch=f"saffron/{parent_id}"
        )


def test_adopt_keeps_the_state_of_a_task_whose_regate_is_red_declined_or_on_another_head(
    tmp_path, monkeypatch, capsys
):
    """For each of the three re-gated states, adopt keeps the task's
    state and exits 0. One re-gate names new failures on the adopted
    head. One declines with no row. One names zero new failures on a
    head other than the adopted one.

    The url and the head are recorded all the same, and the line
    printed names the kept state. Run again on the same pull request
    after the red result, a fresh head and a green re-gate move the
    task on."""
    repo = _checkout_with_origin(tmp_path, "https://github.com/owner/repo.git")
    home = tmp_path / "home"
    home.mkdir()
    ledger = _routed_ledger(home / "ledger.db")
    repo_id = _seed_repo(tmp_path, ledger, "https://github.com/owner/repo.git")

    def _seed(spec_id, state):
        task_id = _seed_task(ledger, repo_id, spec_id=spec_id, state="DIAGNOSING")
        ledger.set_task_package(
            task_id,
            state,
            branch=f"saffron/{spec_id}",
            pushed_sha="",
            pr_url="",
            added=1,
            removed=1,
        )
        return task_id

    red_task = _seed("SY-RED", "EXHAUSTED")
    declined_task = _seed("SY-DECLINED", "NOT_IMPLEMENTED")
    other_head_task = _seed("SY-OTHERHEAD", "MERGE_FAILED")
    ledger.close()

    cases = (
        ("SY-RED", red_task, 91, "r" * 40, {red_task: ("r" * 40, 2)}, "EXHAUSTED"),
        (
            "SY-DECLINED",
            declined_task,
            92,
            "d" * 40,
            {declined_task: 1},
            "NOT_IMPLEMENTED",
        ),
        (
            "SY-OTHERHEAD",
            other_head_task,
            93,
            "o" * 40,
            {other_head_task: ("x" * 40, 0)},
            "MERGE_FAILED",
        ),
    )
    for spec_id, task_id, pr_number, head_sha, outcomes, state in cases:
        url = f"https://github.com/owner/repo/pull/{pr_number}"
        monkeypatch.setattr(
            cli,
            "run_gh",
            _fake_gh_names_a_pull_request(
                url,
                head_branch=f"saffron/{spec_id}",
                number=str(pr_number),
                head_sha=head_sha,
            ),
        )
        monkeypatch.setattr(cli.regate, "run_regate", _FakeRegate(outcomes))
        assert (
            cli.main(
                [
                    "--home",
                    str(home),
                    "adopt",
                    spec_id,
                    str(pr_number),
                    "--repo",
                    str(repo),
                ]
            )
            == 0
        )
        out = capsys.readouterr().out
        assert state in out

        check = Ledger(home / "ledger.db")
        row = _task_row(check, task_id)
        check.close()
        assert row["state"] == state
        assert row["pr_url"] == url
        assert row["pushed_sha"] == head_sha

    # A retry whose re-gate declines names the last row as the last row.
    monkeypatch.setattr(
        cli,
        "run_gh",
        _fake_gh_names_a_pull_request(
            "https://github.com/owner/repo/pull/91",
            head_branch="saffron/SY-RED",
            number="91",
            head_sha="r" * 40,
        ),
    )
    monkeypatch.setattr(cli.regate, "run_regate", _FakeRegate({red_task: 1}))
    assert (
        cli.main(["--home", str(home), "adopt", "SY-RED", "91", "--repo", str(repo)])
        == 0
    )
    out = capsys.readouterr().out
    assert "kept EXHAUSTED (its re-gate wrote no new row" in out

    # Re-run on the same pull request after the red result: a fresh head
    # and a green re-gate move the task on.
    retry_head = "g" * 40
    monkeypatch.setattr(
        cli,
        "run_gh",
        _fake_gh_names_a_pull_request(
            "https://github.com/owner/repo/pull/91",
            head_branch="saffron/SY-RED",
            number="91",
            head_sha=retry_head,
        ),
    )
    monkeypatch.setattr(
        cli.regate, "run_regate", _FakeRegate({red_task: (retry_head, 0)})
    )
    assert (
        cli.main(["--home", str(home), "adopt", "SY-RED", "91", "--repo", str(repo)])
        == 0
    )
    capsys.readouterr()

    check = Ledger(home / "ledger.db")
    row = _task_row(check, red_task)
    check.close()
    assert row["state"] == "READY_FOR_REVIEW"
    assert row["pushed_sha"] == retry_head


def _write_parent_and_child(specs_dir, parent_id, child_id):
    """Named by spec id, so a `Refusal.path.stem` names the spec it is
    about (`discover_specs` globs `*.md` by no particular filename)."""
    (specs_dir / f"{parent_id}.md").write_text(
        f"---\nid: {parent_id}\ntitle: Parent\ntype: chore\n---\n\nBody.\n"
    )
    (specs_dir / f"{child_id}.md").write_text(
        f"---\nid: {child_id}\ntitle: Child\ntype: chore\n"
        f"depends_on: [{parent_id}]\n---\n\nBody.\n"
    )


def _adopt_once(
    monkeypatch,
    *,
    home,
    repo,
    parent_id,
    pr_number,
    branch,
    adopted_url,
    parent_task,
    head_sha,
    outcome,
):
    """One `saffron adopt` call, every loop-dependent value passed in
    rather than closed over, so no nested function binds a loop variable."""
    monkeypatch.setattr(
        cli,
        "run_gh",
        _fake_gh_names_a_pull_request(
            adopted_url, head_branch=branch, number=pr_number, head_sha=head_sha
        ),
    )
    monkeypatch.setattr(cli.regate, "run_regate", _FakeRegate({parent_task: outcome}))
    return cli.main(
        ["--home", str(home), "adopt", parent_id, pr_number, "--repo", str(repo)]
    )


def test_adopt_admits_a_rebuttal_unjudged_or_orphaned_tasks_child_only_after_a_green_regate(
    tmp_path, monkeypatch
):
    """Both newly-adoptable states re-gate like `EXHAUSTED` does. A kept
    `REBUTTAL_UNJUDGED` row's head lands untrusted, so a `stack=True` scan
    and the one-parent resolver refuse its child as stale. The plain scan
    still takes it, as it does at base for any waiting parent.

    A kept `ORPHANED` row carries no such distrust, but `SA-0430` refuses
    it beside its adopted url in both scans, and the child too. A green
    re-gate moves either row to `READY_FOR_REVIEW`, where both scans take
    the child alone and the resolver reaches a real fetch."""
    from saffron.scheduler import StackBase, build_queue

    fetch_calls: list[str] = []

    def _fake_fetch_parent_head(branch_arg, pushed_sha, **_kwargs):
        fetch_calls.append(branch_arg)
        return (f"fetched-{branch_arg}", branch_arg)

    monkeypatch.setattr(task, "_fetch_parent_head", _fake_fetch_parent_head)

    scenarios = (
        ("pushed", "REBUTTAL_UNJUDGED", "trusted"),
        ("stale", "REBUTTAL_UNJUDGED", "stale"),
        ("nopush", "REBUTTAL_UNJUDGED", "none"),
        ("orphan", "ORPHANED", "none"),
    )

    for i, (suffix, state, push_shape) in enumerate(scenarios):
        specs_dir = tmp_path / f"specs-{suffix}"
        specs_dir.mkdir()
        parent_id, child_id = f"SA-910{i}", f"SA-911{i}"
        _write_parent_and_child(specs_dir, parent_id, child_id)
        _, parent_sha = intake.load_spec(specs_dir / f"{parent_id}.md")

        repo = _checkout_with_origin(
            tmp_path, "https://github.com/owner/repo.git", dirname=f"co-{suffix}"
        )
        home = tmp_path / f"home-{suffix}"
        home.mkdir()
        ledger_path = home / "ledger.db"
        ledger = _routed_ledger(ledger_path)
        repo_id = _seed_repo(tmp_path, ledger, "https://github.com/owner/repo.git")
        # An unrelated sibling task carrying its own url, so `carried_url`
        # reading the wrong row's `pr_url` would not go unnoticed.
        _seed_task(
            ledger,
            repo_id,
            spec_id=f"SY-SIB-{i}",
            state="MERGED",
            pr_url=f"https://github.com/owner/repo/pull/{800 + i}",
        )
        branch = f"saffron/{parent_id}"
        # The stale shape pushes in `REVIEWING` first, then moves on.
        parent_task = _seed_task(
            ledger,
            repo_id,
            spec_id=parent_id,
            state="REVIEWING" if push_shape == "stale" else state,
            spec_sha=parent_sha,
            branch=branch,
        )
        if push_shape == "trusted":
            ledger.record_push(parent_task, "1" * 40)
        elif push_shape == "stale":
            ledger.record_push(parent_task, "2" * 40)
            ledger.set_task_state(parent_task, state)
        ledger.close()

        kept_head = f"{i}a" * 20
        pr_number = str(600 + i)
        adopted_url = f"https://github.com/owner/repo/pull/{600 + i}"
        adopt_kwargs = dict(
            home=home,
            repo=repo,
            parent_id=parent_id,
            pr_number=pr_number,
            branch=branch,
            adopted_url=adopted_url,
            parent_task=parent_task,
        )

        assert (
            _adopt_once(
                monkeypatch, head_sha=kept_head, outcome=(kept_head, 3), **adopt_kwargs
            )
            == 0
        )

        check = Ledger(ledger_path)
        row = _task_row(check, parent_task)
        assert row["state"] == state
        assert row["pr_url"] == adopted_url
        assert row["pushed_sha"] == kept_head
        if state == "REBUTTAL_UNJUDGED":
            assert row["pushed_in_state"] is None
        else:
            assert row["pushed_in_state"] == state

        plain, plain_refusals = build_queue(specs_dir, repo_id, check)
        stack, stack_refusals = build_queue(specs_dir, repo_id, check, stack=True)

        if state == "REBUTTAL_UNJUDGED":
            assert [c.spec.id for c in plain] == [child_id]
            assert plain_refusals == []
            assert [c.spec.id for c in stack] == []
            stack_reasons = {r.path.stem: (r.kind, r.reason) for r in stack_refusals}
            assert set(stack_reasons) == {child_id}
            kind, reason = stack_reasons[child_id]
            assert kind == "depends_on"
            assert parent_id in reason
            with pytest.raises(task._StackingRefused):
                task._resolve_stacked_on(
                    check,
                    repo_id,
                    [parent_id],
                    mirror=tmp_path,
                    url="https://github.com/owner/repo",
                    spec_id=child_id,
                    gh=None,
                )
        else:
            assert plain == []
            assert stack == []
            plain_reasons = {r.path.stem: (r.kind, r.reason) for r in plain_refusals}
            stack_reasons = {r.path.stem: (r.kind, r.reason) for r in stack_refusals}
            assert set(plain_reasons) == {parent_id, child_id}
            assert set(stack_reasons) == {parent_id, child_id}
            for reasons in (plain_reasons, stack_reasons):
                kind, reason = reasons[parent_id]
                assert kind == "open_pr_on_spec"
                assert adopted_url in reason
                kind, reason = reasons[child_id]
                assert kind == "depends_on"
                assert parent_id in reason
        check.close()

        if suffix == "pushed":
            # A second red adopt of the same carried url and head writes no
            # new row and still leaves the child refused (b-619b7d).
            assert (
                _adopt_once(
                    monkeypatch,
                    head_sha=kept_head,
                    outcome=(kept_head, 3),
                    **adopt_kwargs,
                )
                == 0
            )
            check = Ledger(ledger_path)
            out_row = _task_row(check, parent_task)
            assert out_row["pr_url"] == adopted_url
            assert out_row["pushed_sha"] == kept_head
            _, still_refused = build_queue(specs_dir, repo_id, check, stack=True)
            assert {r.path.stem for r in still_refused} == {child_id}
            check.close()

        if suffix == "stale":
            # Zero new failures on a head other than the one adopted is
            # the third kept outcome, and keeps the state too.
            other_head = f"{i}e" * 20
            assert (
                _adopt_once(
                    monkeypatch,
                    head_sha=other_head,
                    outcome=("9" * 40, 0),
                    **adopt_kwargs,
                )
                == 0
            )
            check = Ledger(ledger_path)
            out_row = _task_row(check, parent_task)
            assert out_row["state"] == state
            assert out_row["pr_url"] == adopted_url
            assert out_row["pushed_sha"] == other_head
            check.close()

        green_head = f"{i}f" * 20
        assert (
            _adopt_once(
                monkeypatch,
                head_sha=green_head,
                outcome=(green_head, 0),
                **adopt_kwargs,
            )
            == 0
        )

        check = Ledger(ledger_path)
        row = _task_row(check, parent_task)
        assert row["state"] == "READY_FOR_REVIEW"
        assert row["pr_url"] == adopted_url
        assert row["pushed_sha"] == green_head

        plain, plain_refusals = build_queue(specs_dir, repo_id, check)
        stack, stack_refusals = build_queue(specs_dir, repo_id, check, stack=True)
        assert [c.spec.id for c in plain] == [child_id]
        assert plain_refusals == []
        assert [c.spec.id for c in stack] == [child_id]
        assert stack_refusals == []
        assert stack[0].stack_base == StackBase(
            spec_id=parent_id, task_id=parent_task, branch=branch
        )

        resolved = task._resolve_stacked_on(
            check,
            repo_id,
            [parent_id],
            mirror=tmp_path,
            url="https://github.com/owner/repo",
            spec_id=child_id,
            gh=None,
        )
        assert resolved == (f"fetched-{branch}", branch)
        assert branch in fetch_calls
        check.close()


def test_adopt_takes_a_review_incomplete_task_and_admits_its_child_only_after_a_green_regate(
    tmp_path, monkeypatch, capsys
):
    """`REVIEW_INCOMPLETE` now re-gates like `REBUTTAL_UNJUDGED` and
    `ORPHANED` (b-4377fa). An untrusted head keeps a `stack=True` scan
    and the resolver from taking its child, until a green re-gate moves
    the row to `READY_FOR_REVIEW`. The plain scan takes the child the
    whole time. Three parent rows drive three kept outcomes. One pushed
    in `REVIEW_INCOMPLETE` itself is kept by new failures. One pushed
    earlier is kept by a decline. One with no push is kept by a
    zero-failure re-gate of another head. A fresh green re-gate then
    moves each row to `READY_FOR_REVIEW`."""
    from saffron.scheduler import StackBase, build_queue

    fetch_calls: list[str] = []

    def _fake_fetch_parent_head(branch_arg, pushed_sha, **_kwargs):
        fetch_calls.append(branch_arg)
        return (f"fetched-{branch_arg}", branch_arg)

    monkeypatch.setattr(task, "_fetch_parent_head", _fake_fetch_parent_head)

    scenarios = (
        ("pushed", "trusted", (None, 3)),
        ("stale", "stale", (1, None)),
        ("nopush", "none", (("9" * 40, 0), None)),
    )

    for i, (suffix, push_shape, (kept_outcome, failures)) in enumerate(scenarios):
        specs_dir = tmp_path / f"specs-ri-{suffix}"
        specs_dir.mkdir()
        parent_id, child_id = f"SA-920{i}", f"SA-921{i}"
        _write_parent_and_child(specs_dir, parent_id, child_id)
        _, parent_sha = intake.load_spec(specs_dir / f"{parent_id}.md")

        repo = _checkout_with_origin(
            tmp_path, "https://github.com/owner/repo.git", dirname=f"co-ri-{suffix}"
        )
        home = tmp_path / f"home-ri-{suffix}"
        home.mkdir()
        ledger_path = home / "ledger.db"
        ledger = _routed_ledger(ledger_path)
        repo_id = _seed_repo(tmp_path, ledger, "https://github.com/owner/repo.git")
        # An unrelated sibling task carrying its own url, so `carried_url`
        # reading the wrong row's `pr_url` would not go unnoticed.
        _seed_task(
            ledger,
            repo_id,
            spec_id=f"SY-SIB-RI-{i}",
            state="MERGED",
            pr_url=f"https://github.com/owner/repo/pull/{810 + i}",
        )
        branch = f"saffron/{parent_id}"
        # The stale shape pushes in `REVIEWING` first, then moves on.
        parent_task = _seed_task(
            ledger,
            repo_id,
            spec_id=parent_id,
            state="REVIEWING" if push_shape == "stale" else "REVIEW_INCOMPLETE",
            spec_sha=parent_sha,
            branch=branch,
        )
        if push_shape == "trusted":
            ledger.record_push(parent_task, "1" * 40)
        elif push_shape == "stale":
            ledger.record_push(parent_task, "2" * 40)
            ledger.set_task_state(parent_task, "REVIEW_INCOMPLETE")
        ledger.close()

        kept_head = f"{i}a" * 20
        pr_number = str(620 + i)
        adopted_url = f"https://github.com/owner/repo/pull/{620 + i}"

        monkeypatch.setattr(
            cli,
            "run_gh",
            _fake_gh_names_a_pull_request(
                adopted_url, head_branch=branch, number=pr_number, head_sha=kept_head
            ),
        )
        kept_fake = _FakeRegate(
            {parent_task: kept_outcome if failures is None else (kept_head, failures)}
        )
        monkeypatch.setattr(cli.regate, "run_regate", kept_fake)
        assert (
            cli.main(
                [
                    "--home",
                    str(home),
                    "adopt",
                    parent_id,
                    pr_number,
                    "--repo",
                    str(repo),
                ]
            )
            == 0
        )
        assert kept_fake.calls == [parent_task]
        assert "kept REVIEW_INCOMPLETE" in capsys.readouterr().out

        check = Ledger(ledger_path)
        row = _task_row(check, parent_task)
        assert row["state"] == "REVIEW_INCOMPLETE"
        assert row["pr_url"] == adopted_url
        assert row["pushed_sha"] == kept_head
        assert row["pushed_in_state"] is None

        plain, plain_refusals = build_queue(specs_dir, repo_id, check)
        stack, stack_refusals = build_queue(specs_dir, repo_id, check, stack=True)
        assert [c.spec.id for c in plain] == [child_id]
        assert plain_refusals == []
        assert [c.spec.id for c in stack] == []
        stack_reasons = {r.path.stem: (r.kind, r.reason) for r in stack_refusals}
        assert set(stack_reasons) == {child_id}
        kind, reason = stack_reasons[child_id]
        assert kind == "depends_on"
        assert parent_id in reason
        with pytest.raises(task._StackingRefused):
            task._resolve_stacked_on(
                check,
                repo_id,
                [parent_id],
                mirror=tmp_path,
                url="https://github.com/owner/repo",
                spec_id=child_id,
                gh=None,
            )
        check.close()

        green_head = f"{i}f" * 20
        monkeypatch.setattr(
            cli,
            "run_gh",
            _fake_gh_names_a_pull_request(
                adopted_url, head_branch=branch, number=pr_number, head_sha=green_head
            ),
        )
        green_fake = _FakeRegate({parent_task: (green_head, 0)})
        monkeypatch.setattr(cli.regate, "run_regate", green_fake)
        assert (
            cli.main(
                [
                    "--home",
                    str(home),
                    "adopt",
                    parent_id,
                    pr_number,
                    "--repo",
                    str(repo),
                ]
            )
            == 0
        )
        assert green_fake.calls == [parent_task]

        check = Ledger(ledger_path)
        row = _task_row(check, parent_task)
        assert row["state"] == "READY_FOR_REVIEW"
        assert row["pr_url"] == adopted_url
        assert row["pushed_sha"] == green_head

        plain, plain_refusals = build_queue(specs_dir, repo_id, check)
        stack, stack_refusals = build_queue(specs_dir, repo_id, check, stack=True)
        assert [c.spec.id for c in plain] == [child_id]
        assert plain_refusals == []
        assert [c.spec.id for c in stack] == [child_id]
        assert stack_refusals == []
        assert stack[0].stack_base == StackBase(
            spec_id=parent_id, task_id=parent_task, branch=branch
        )

        resolved = task._resolve_stacked_on(
            check,
            repo_id,
            [parent_id],
            mirror=tmp_path,
            url="https://github.com/owner/repo",
            spec_id=child_id,
            gh=None,
        )
        assert resolved == (f"fetched-{branch}", branch)
        assert branch in fetch_calls
        check.close()


def test_adopt_keeps_a_rebuttal_unjudged_or_orphaned_task_whose_regate_is_red_declined_or_on_another_head(
    tmp_path, monkeypatch, capsys
):
    """For each newly-adoptable state, and an `EXHAUSTED` control, adopt
    keeps the state and exits 0 after a red, a declined and an other-head
    re-gate. The url and the head are recorded all the same, and the
    printed line names the state kept. A `REBUTTAL_UNJUDGED` task's head
    is recorded in no state, so its `pushed_in_state` reads `None`. An
    `ORPHANED` task's head and the control's land in their own state, as
    at base. Adopted again with a fresh head that re-gates green, each
    red task moves to `READY_FOR_REVIEW`."""
    repo = _checkout_with_origin(tmp_path, "https://github.com/owner/repo.git")
    home = tmp_path / "home"
    home.mkdir()
    ledger = _routed_ledger(home / "ledger.db")
    repo_id = _seed_repo(tmp_path, ledger, "https://github.com/owner/repo.git")

    def _seed(spec_id, state):
        task_id = _seed_task(ledger, repo_id, spec_id=spec_id, state="DIAGNOSING")
        if state == "EXHAUSTED":
            ledger.set_task_package(
                task_id,
                state,
                branch=f"saffron/{spec_id}",
                pushed_sha="",
                pr_url="",
                added=1,
                removed=1,
            )
        else:
            ledger.set_task_state(task_id, state)
        return task_id

    red_task = _seed("SY-UJRED", "REBUTTAL_UNJUDGED")
    declined_task = _seed("SY-UJDECL", "REBUTTAL_UNJUDGED")
    other_head_task = _seed("SY-ORPHOTHER", "ORPHANED")
    control_task = _seed("SY-EXCTRL", "EXHAUSTED")
    ledger.close()

    cases = (
        (
            "SY-UJRED",
            red_task,
            91,
            "r" * 40,
            {red_task: ("r" * 40, 2)},
            "REBUTTAL_UNJUDGED",
        ),
        (
            "SY-UJDECL",
            declined_task,
            92,
            "d" * 40,
            {declined_task: 1},
            "REBUTTAL_UNJUDGED",
        ),
        (
            "SY-ORPHOTHER",
            other_head_task,
            93,
            "o" * 40,
            {other_head_task: ("x" * 40, 0)},
            "ORPHANED",
        ),
        (
            "SY-EXCTRL",
            control_task,
            94,
            "e" * 40,
            {control_task: ("e" * 40, 2)},
            "EXHAUSTED",
        ),
    )
    for spec_id, task_id, pr_number, head_sha, outcomes, state in cases:
        url = f"https://github.com/owner/repo/pull/{pr_number}"
        monkeypatch.setattr(
            cli,
            "run_gh",
            _fake_gh_names_a_pull_request(
                url,
                head_branch=f"saffron/{spec_id}",
                number=str(pr_number),
                head_sha=head_sha,
            ),
        )
        monkeypatch.setattr(cli.regate, "run_regate", _FakeRegate(outcomes))
        assert (
            cli.main(
                [
                    "--home",
                    str(home),
                    "adopt",
                    spec_id,
                    str(pr_number),
                    "--repo",
                    str(repo),
                ]
            )
            == 0
        )
        out = capsys.readouterr().out
        assert state in out

        check = Ledger(home / "ledger.db")
        row = _task_row(check, task_id)
        check.close()
        assert row["state"] == state
        assert row["pr_url"] == url
        assert row["pushed_sha"] == head_sha
        if state == "REBUTTAL_UNJUDGED":
            assert row["pushed_in_state"] is None
        else:
            assert row["pushed_in_state"] == state

    # A fresh head that re-gates green moves each red/declined task on.
    pr_number_by_spec = {c[0]: c[2] for c in cases}
    for spec_id, task_id in (
        ("SY-UJRED", red_task),
        ("SY-UJDECL", declined_task),
    ):
        retry_head = "9" * 40
        pr_number = pr_number_by_spec[spec_id]
        monkeypatch.setattr(
            cli,
            "run_gh",
            _fake_gh_names_a_pull_request(
                f"https://github.com/owner/repo/pull/{pr_number}",
                head_branch=f"saffron/{spec_id}",
                number=str(pr_number),
                head_sha=retry_head,
            ),
        )
        monkeypatch.setattr(
            cli.regate, "run_regate", _FakeRegate({task_id: (retry_head, 0)})
        )
        assert (
            cli.main(
                [
                    "--home",
                    str(home),
                    "adopt",
                    spec_id,
                    str(pr_number),
                    "--repo",
                    str(repo),
                ]
            )
            == 0
        )
        check = Ledger(home / "ledger.db")
        row = _task_row(check, task_id)
        check.close()
        assert row["state"] == "READY_FOR_REVIEW"
        assert row["pushed_sha"] == retry_head


def test_adopt_of_a_ready_task_records_the_url_and_runs_no_regate(
    tmp_path, monkeypatch
):
    """For a newest task already `READY_FOR_REVIEW`, adopt records the
    url, runs no re-gate and exits 0. A row with no resolved `pushed_sha`
    takes the adopted head as its own, and a `stack=True` scan then names
    that task as its child's `stack_base`. A row with a resolved
    `pushed_sha` keeps it."""
    from saffron.scheduler import StackBase, build_queue

    repo = _checkout_with_origin(tmp_path, "https://github.com/owner/repo.git")
    home = tmp_path / "home"
    home.mkdir()
    ledger = _routed_ledger(home / "ledger.db")
    repo_id = _seed_repo(tmp_path, ledger, "https://github.com/owner/repo.git")

    unresolved = _seed_task(ledger, repo_id, spec_id="SY-7001", state="DIAGNOSING")
    ledger.set_task_state(unresolved, "READY_FOR_REVIEW")

    resolved = _seed_task(ledger, repo_id, spec_id="SY-7002", state="DIAGNOSING")
    ledger.record_push(resolved, "a" * 40)
    ledger.set_task_state(resolved, "READY_FOR_REVIEW")
    ledger.close()

    calls = []
    monkeypatch.setattr(cli.regate, "run_regate", lambda *a, **k: calls.append(a) or 0)

    adopted_url_1 = "https://github.com/owner/repo/pull/71"
    adopted_head_1 = "7" * 40
    monkeypatch.setattr(
        cli,
        "run_gh",
        _fake_gh_names_a_pull_request(
            adopted_url_1,
            head_branch="saffron/SY-7001",
            number="71",
            head_sha=adopted_head_1,
        ),
    )
    assert (
        cli.main(["--home", str(home), "adopt", "SY-7001", "71", "--repo", str(repo)])
        == 0
    )

    adopted_url_2 = "https://github.com/owner/repo/pull/72"
    monkeypatch.setattr(
        cli,
        "run_gh",
        _fake_gh_names_a_pull_request(
            adopted_url_2,
            head_branch="saffron/SY-7002",
            number="72",
            head_sha="9" * 40,
        ),
    )
    assert (
        cli.main(["--home", str(home), "adopt", "SY-7002", "72", "--repo", str(repo)])
        == 0
    )

    assert calls == []

    check = Ledger(home / "ledger.db")
    unresolved_row = _task_row(check, unresolved)
    resolved_row = _task_row(check, resolved)
    assert unresolved_row["pr_url"] == adopted_url_1
    assert unresolved_row["pushed_sha"] == adopted_head_1
    assert resolved_row["pr_url"] == adopted_url_2
    assert resolved_row["pushed_sha"] == "a" * 40

    specs_dir = tmp_path / "specs"
    specs_dir.mkdir()
    # `SY-7001` names no file here: it is external to this order, read
    # by `_resolve_stack_base` purely from the ledger (`TB-QUALIFIES`).
    (specs_dir / "child.md").write_text(
        "---\nid: SY-7003\ntitle: Child\ntype: chore\n"
        "depends_on: [SY-7001]\n---\n\nBody.\n"
    )
    candidates, refusals = build_queue(specs_dir, repo_id, check, stack=True)
    check.close()
    assert refusals == []
    by_id = {c.spec.id: c for c in candidates}
    assert by_id["SY-7003"].stack_base == StackBase(
        spec_id="SY-7001", task_id=unresolved, branch="saffron/SY-7001"
    )


def test_adopt_refuses_a_pull_request_gh_cannot_describe_or_whose_head_is_another_branch(
    tmp_path, monkeypatch, capsys
):
    """Adopt exits 1, writes nothing and runs no re-gate in seven cases.
    `gh` exits non-zero. It prints no JSON. Its JSON lacks the url, the
    head commit or the head branch. The head branch is not the task's
    `branch`. Or the task already carries a url other than the one `gh`
    names.

    Every line names the pull request number. A branch mismatch also
    names both branches, and a url mismatch both urls."""
    repo = _checkout_with_origin(tmp_path, "https://github.com/owner/repo.git")
    home = tmp_path / "home"
    home.mkdir()
    ledger = Ledger(home / "ledger.db")
    repo_id = _seed_repo(tmp_path, ledger, "https://github.com/owner/repo.git")

    regate_calls = []
    monkeypatch.setattr(
        cli.regate, "run_regate", lambda *a, **k: regate_calls.append(a) or 0
    )

    def _fresh(spec_id, pr_url=None):
        return _seed_task(
            ledger, repo_id, spec_id=spec_id, state="NOT_IMPLEMENTED", pr_url=pr_url
        )

    missing_field_cases = {
        "SY-NONZERO": lambda argv: subprocess.CompletedProcess(argv, 1, "", "boom"),
        "SY-NOJSON": lambda argv: subprocess.CompletedProcess(argv, 0, "not json", ""),
        "SY-NOURL": lambda argv: subprocess.CompletedProcess(
            argv,
            0,
            json.dumps({"headRefOid": "a" * 40, "headRefName": "saffron/SY-NOURL"}),
            "",
        ),
        "SY-NOHEAD": lambda argv: subprocess.CompletedProcess(
            argv,
            0,
            json.dumps(
                {
                    "url": "https://github.com/owner/repo/pull/5",
                    "headRefName": "saffron/SY-NOHEAD",
                }
            ),
            "",
        ),
        "SY-NOBRANCHFIELD": lambda argv: subprocess.CompletedProcess(
            argv,
            0,
            json.dumps(
                {"url": "https://github.com/owner/repo/pull/6", "headRefOid": "a" * 40}
            ),
            "",
        ),
    }
    for spec_id, fake in missing_field_cases.items():
        task_id = _fresh(spec_id)
        monkeypatch.setattr(cli, "run_gh", fake)
        assert (
            cli.main(["--home", str(home), "adopt", spec_id, "9", "--repo", str(repo)])
            == 1
        )
        out = capsys.readouterr().out
        assert "9" in out
        row = _task_row(ledger, task_id)
        assert not row["pr_url"]
        assert row["state"] == "NOT_IMPLEMENTED"

    branch_task = _fresh("SY-WRONGBRANCH")
    monkeypatch.setattr(
        cli,
        "run_gh",
        _fake_gh_names_a_pull_request(
            "https://github.com/owner/repo/pull/12",
            head_branch="some/other-branch",
            number="12",
        ),
    )
    assert (
        cli.main(
            ["--home", str(home), "adopt", "SY-WRONGBRANCH", "12", "--repo", str(repo)]
        )
        == 1
    )
    out = capsys.readouterr().out
    assert "pull request 12" in out
    assert "some/other-branch" in out
    assert "saffron/SY-WRONGBRANCH" in out
    assert not _task_row(ledger, branch_task)["pr_url"]

    carried_url = "https://github.com/owner/repo/pull/13"
    url_task = _fresh("SY-WRONGURL", pr_url=carried_url)
    different_url = "https://github.com/owner/repo/pull/14"
    monkeypatch.setattr(
        cli,
        "run_gh",
        _fake_gh_names_a_pull_request(
            different_url, head_branch="saffron/SY-WRONGURL", number="14"
        ),
    )
    assert (
        cli.main(
            ["--home", str(home), "adopt", "SY-WRONGURL", "14", "--repo", str(repo)]
        )
        == 1
    )
    out = capsys.readouterr().out
    assert carried_url in out
    assert different_url in out
    assert _task_row(ledger, url_task)["pr_url"] == carried_url

    assert regate_calls == []
    ledger.close()


def _adopt_landing_gh(
    adopted_url,
    *,
    head_branch,
    number,
    carried_body,
    carried_url,
    repo_view=None,
    compare=None,
    head_sha="c" * 40,
):
    """A `gh` double for an adopt call whose carried url needs the
    landing check: `number`'s own lookup, the carried url's `gh pr view`,
    `gh repo view`, and `gh api compare`. `repo_view`/`compare` of `None`
    fails that call outright (b-72892c)."""

    def gh(argv):
        if argv[:3] == ["gh", "repo", "view"]:
            if repo_view is None:
                return subprocess.CompletedProcess(argv, 1, "", "not found")
            return subprocess.CompletedProcess(argv, 0, repo_view, "")
        if argv[:2] == ["gh", "api"]:
            if compare is None:
                return subprocess.CompletedProcess(argv, 1, "", "no such commit")
            return subprocess.CompletedProcess(argv, 0, compare, "")
        assert argv[:3] == ["gh", "pr", "view"]
        if argv[3] == number:
            payload = {
                "url": adopted_url,
                "headRefOid": head_sha,
                "headRefName": head_branch,
            }
            return subprocess.CompletedProcess(argv, 0, json.dumps(payload), "")
        if argv[3] != carried_url:
            return subprocess.CompletedProcess(argv, 1, "", "no such pr")
        asked = argv[argv.index("--json") + 1].split(",")
        shown = {k: v for k, v in carried_body.items() if k in asked}
        return subprocess.CompletedProcess(argv, 0, json.dumps(shown), "")

    return gh


_LEFT_REPO_VIEW = json.dumps({"defaultBranchRef": {"name": "main"}})

# Every adoptable state the "moves" half below drives, crossed with both
# compare answers that confirm a merge left off the default branch.
_LEFT_MOVES = [
    (state, status)
    for state in sorted(cli._ADOPTABLE_STATES)
    for status in ("ahead", "diverged")
]

# Every other answer about a carried pull request, which keeps today's
# refusal: `(carried_body, repo_view, compare)`, `None` failing that call.
_LEFT_REFUSALS = [
    ({"state": "OPEN"}, None, None),
    (
        {
            "state": "CLOSED",
            "baseRefName": "saffron/SA-0445",
            "mergeCommit": {"oid": "e" * 40},
        },
        _LEFT_REPO_VIEW,
        "ahead",
    ),
    ({"state": "MERGED", "baseRefName": "main"}, _LEFT_REPO_VIEW, None),
    (
        {
            "state": "MERGED",
            "baseRefName": "saffron/SA-0445",
            "mergeCommit": {"oid": "e" * 40},
        },
        _LEFT_REPO_VIEW,
        "behind",
    ),
    (
        {
            "state": "MERGED",
            "baseRefName": "saffron/SA-0445",
            "mergeCommit": {"oid": "e" * 40},
        },
        _LEFT_REPO_VIEW,
        "identical",
    ),
    (None, None, None),
    (
        {
            "state": "MERGED",
            "baseRefName": "saffron/SA-0445",
            "mergeCommit": {"oid": "e" * 40},
        },
        _LEFT_REPO_VIEW,
        None,
    ),
    (
        {
            "state": "MERGED",
            "baseRefName": "saffron/SA-0445",
            "mergeCommit": {"oid": "e" * 40},
        },
        None,
        "ahead",
    ),
]
_LEFT_REFUSAL_IDS = [
    "open",
    "closed",
    "merged-into-default",
    "landed-stack-layer",
    "identical",
    "gh-cannot-describe",
    "failed-compare",
    "unnamed-default-branch",
]


def _refusal_gh(adopted_url, spec_id, carried_body, repo_view, compare):
    def gh(argv):
        if argv[:3] == ["gh", "repo", "view"]:
            if repo_view is None:
                return subprocess.CompletedProcess(argv, 1, "", "not found")
            return subprocess.CompletedProcess(argv, 0, repo_view, "")
        if argv[:2] == ["gh", "api"]:
            if compare is None:
                return subprocess.CompletedProcess(argv, 1, "", "no such commit")
            return subprocess.CompletedProcess(argv, 0, compare, "")
        assert argv[:3] == ["gh", "pr", "view"]
        if argv[3] == "911":
            payload = {
                "url": adopted_url,
                "headRefOid": "c" * 40,
                "headRefName": f"saffron/{spec_id}",
            }
            return subprocess.CompletedProcess(argv, 0, json.dumps(payload), "")
        if carried_body is None:
            return subprocess.CompletedProcess(argv, 1, "", "no such pr")
        asked = argv[argv.index("--json") + 1].split(",")
        shown = {k: v for k, v in carried_body.items() if k in asked}
        return subprocess.CompletedProcess(argv, 0, json.dumps(shown), "")

    return gh


def test_adopt_moves_a_task_off_a_pull_request_merged_off_the_default_branch(
    tmp_path, monkeypatch, capsys
):
    """`saffron adopt` moves a task off a carried pull request GitHub
    reports `MERGED` into a branch whose merge commit the default branch
    lacks. It prints a line naming the carried url and its base, then
    goes on exactly as it does for any other carried url: no re-gate for
    `READY_FOR_REVIEW`, one re-gate for every other adoptable state. Every
    other answer about the carried url keeps today's refusal: exit 1,
    both urls, no write, no re-gate (b-72892c)."""
    repo = _checkout_with_origin(tmp_path, "https://github.com/owner/repo.git")
    home = tmp_path / "home"
    home.mkdir()
    ledger = _routed_ledger(home / "ledger.db")
    repo_id = _seed_repo(tmp_path, ledger, "https://github.com/owner/repo.git")

    for i, (state, compare_status) in enumerate(_LEFT_MOVES):
        spec_id = f"SY-LEFT-{i}"
        branch = f"saffron/{spec_id}"
        carried_url = f"https://github.com/owner/repo/pull/{800 + i}"
        task_id = _seed_task(
            ledger,
            repo_id,
            spec_id=spec_id,
            state=state,
            pr_url=carried_url,
            branch=branch,
        )
        if state == "READY_FOR_REVIEW":
            ledger.record_push(task_id, "d" * 40)

        adopted_url = f"https://github.com/owner/repo/pull/{900 + i}"
        head_sha = "9" * 40
        gh = _adopt_landing_gh(
            adopted_url,
            head_branch=branch,
            number=str(900 + i),
            carried_body={
                "state": "MERGED",
                "baseRefName": "saffron/SA-0445",
                "mergeCommit": {"oid": "e" * 40},
            },
            carried_url=carried_url,
            repo_view=_LEFT_REPO_VIEW,
            compare=compare_status,
            head_sha=head_sha,
        )
        monkeypatch.setattr(cli, "run_gh", gh)
        outcomes = {} if state == "READY_FOR_REVIEW" else {task_id: (head_sha, 0)}
        monkeypatch.setattr(cli.regate, "run_regate", _FakeRegate(outcomes))

        exit_code = cli.main(
            ["--home", str(home), "adopt", spec_id, str(900 + i), "--repo", str(repo)]
        )

        out = capsys.readouterr().out
        case = f"{state}-{compare_status}"
        assert carried_url in out, case
        assert "saffron/SA-0445" in out, case
        assert exit_code == 0, case
        check = Ledger(home / "ledger.db")
        row = _task_row(check, task_id)
        check.close()
        assert row["pr_url"] == adopted_url, case
        assert row["state"] == "READY_FOR_REVIEW", case

    # Re-adopting the url a task already carries asks `gh` nothing but
    # the named pull request: the carried url equals the adopted one.
    retry_spec = "SY-LEFT-RETRY"
    retry_url = "https://github.com/owner/repo/pull/950"
    retry_task = _seed_task(
        ledger, repo_id, spec_id=retry_spec, state="READY_FOR_REVIEW", pr_url=retry_url
    )
    ledger.record_push(retry_task, "d" * 40)

    def retry_gh(argv):
        assert argv[:3] == ["gh", "pr", "view"]
        assert argv[3] == "950"
        payload = {
            "url": retry_url,
            "headRefOid": "d" * 40,
            "headRefName": f"saffron/{retry_spec}",
        }
        return subprocess.CompletedProcess(argv, 0, json.dumps(payload), "")

    monkeypatch.setattr(cli, "run_gh", retry_gh)
    assert (
        cli.main(["--home", str(home), "adopt", retry_spec, "950", "--repo", str(repo)])
        == 0
    )

    for j, (carried_body, repo_view, compare) in enumerate(_LEFT_REFUSALS):
        case = _LEFT_REFUSAL_IDS[j]
        spec_id = f"SY-KEEP-{j}"
        carried_url = f"https://github.com/owner/repo/pull/{1000 + j}"
        task_id = _seed_task(
            ledger,
            repo_id,
            spec_id=spec_id,
            state="NOT_IMPLEMENTED",
            pr_url=carried_url,
        )
        adopted_url = "https://github.com/owner/repo/pull/911"
        monkeypatch.setattr(
            cli,
            "run_gh",
            _refusal_gh(adopted_url, spec_id, carried_body, repo_view, compare),
        )
        regate_calls = []
        monkeypatch.setattr(
            cli.regate,
            "run_regate",
            lambda *a, _calls=regate_calls, **k: _calls.append(a) or 0,
        )

        exit_code = cli.main(
            ["--home", str(home), "adopt", spec_id, "911", "--repo", str(repo)]
        )

        out = capsys.readouterr().out
        assert exit_code == 1, case
        assert carried_url in out, case
        assert adopted_url in out, case
        check = Ledger(home / "ledger.db")
        row = _task_row(check, task_id)
        check.close()
        assert row["pr_url"] == carried_url, case
        assert row["state"] == "NOT_IMPLEMENTED", case
        assert regate_calls == [], case

    ledger.close()


def test_adopt_whose_regate_raises_exits_two_with_the_pull_request_recorded(
    tmp_path, monkeypatch, capsys
):
    """For each of the three states adopt re-gates, a re-gate that raises
    makes `saffron adopt` exit 2. The task keeps its state, and the url
    and the head stay recorded, since both were written before the raise."""
    repo = _checkout_with_origin(tmp_path, "https://github.com/owner/repo.git")
    home = tmp_path / "home"
    home.mkdir()
    ledger = _routed_ledger(home / "ledger.db")
    repo_id = _seed_repo(tmp_path, ledger, "https://github.com/owner/repo.git")

    tasks = {}
    for state in ("EXHAUSTED", "NOT_IMPLEMENTED", "MERGE_FAILED"):
        spec_id = f"SY-RAISE-{state}"
        task_id = _seed_task(ledger, repo_id, spec_id=spec_id, state="DIAGNOSING")
        ledger.set_task_package(
            task_id,
            state,
            branch=f"saffron/{spec_id}",
            pushed_sha="",
            pr_url="",
            added=2,
            removed=0,
        )
        tasks[spec_id] = (task_id, state)
    ledger.close()

    def _raising_regate(task_id, **_kwargs):
        raise RuntimeError("regate: toolchain missing")

    monkeypatch.setattr(cli.regate, "run_regate", _raising_regate)

    pr_number = 200
    for spec_id, (task_id, state) in tasks.items():
        pr_number += 1
        url = f"https://github.com/owner/repo/pull/{pr_number}"
        head_sha = "a" * 40
        monkeypatch.setattr(
            cli,
            "run_gh",
            _fake_gh_names_a_pull_request(
                url,
                head_branch=f"saffron/{spec_id}",
                number=str(pr_number),
                head_sha=head_sha,
            ),
        )
        exit_code = cli.main(
            ["--home", str(home), "adopt", spec_id, str(pr_number), "--repo", str(repo)]
        )
        assert exit_code == 2
        capsys.readouterr()

        check = Ledger(home / "ledger.db")
        row = _task_row(check, task_id)
        check.close()
        assert row["state"] == state
        assert row["pr_url"] == url
        assert row["pushed_sha"] == head_sha


def test_an_adopted_head_and_state_move_are_facts_the_fold_keeps(tmp_path, monkeypatch):
    """Folding the record rebuilds an adopted task's url and head. An
    `EXHAUSTED` task adopt moved to `READY_FOR_REVIEW` folds to
    `READY_FOR_REVIEW`, and a `NOT_IMPLEMENTED` task whose re-gate was red
    folds to `NOT_IMPLEMENTED`."""
    repo = _checkout_with_origin(tmp_path, "https://github.com/owner/repo.git")
    home = tmp_path / "home"
    home.mkdir()
    record = MemoryRecord()
    monkeypatch.setattr(cli, "Ledger", lambda path, **_: Ledger(path, record=record))

    seed = Ledger(home / "ledger.db", record=record)
    repo_id = _seed_repo(tmp_path, seed, "https://github.com/owner/repo.git")

    moved = _seed_task(seed, repo_id, spec_id="SY-FOLD-MOVE", state="DIAGNOSING")
    seed.set_task_package(
        moved,
        "EXHAUSTED",
        branch="saffron/SY-FOLD-MOVE",
        pushed_sha="",
        pr_url="",
        added=1,
        removed=1,
    )
    stayed = _seed_task(seed, repo_id, spec_id="SY-FOLD-STAY", state="DIAGNOSING")
    seed.set_task_package(
        stayed,
        "NOT_IMPLEMENTED",
        branch="saffron/SY-FOLD-STAY",
        pushed_sha="",
        pr_url="",
        added=1,
        removed=1,
    )
    seed.close()

    green_head = "9" * 40
    red_head = "z" * 40
    monkeypatch.setattr(
        cli.regate,
        "run_regate",
        _FakeRegate({moved: (green_head, 0), stayed: (red_head, 5)}),
    )

    for spec_id, branch, number, head_sha in (
        ("SY-FOLD-MOVE", "saffron/SY-FOLD-MOVE", "81", green_head),
        ("SY-FOLD-STAY", "saffron/SY-FOLD-STAY", "82", red_head),
    ):
        url = f"https://github.com/owner/repo/pull/{number}"
        monkeypatch.setattr(
            cli,
            "run_gh",
            _fake_gh_names_a_pull_request(
                url, head_branch=branch, number=number, head_sha=head_sha
            ),
        )
        assert (
            cli.main(
                ["--home", str(home), "adopt", spec_id, number, "--repo", str(repo)]
            )
            == 0
        )

    # `adopt_pull_request`'s own fact also carries `pushed_sha`, masking
    # a bare `UPDATE`. Read the record for the `task_push` fact itself.
    direct = Ledger(home / "ledger.db")
    for task_id, head_sha in ((moved, green_head), (stayed, red_head)):
        key = direct.record_key(task_id)
        assert key is not None
        pushes = [f for f in record.read(key) if f.kind == "task_push"]
        assert any(f.payload.get("pushed_sha") == head_sha for f in pushes), pushes
    direct.close()

    folded = Ledger(tmp_path / "folded.db")
    outcome = fold(record, folded)
    assert outcome.skipped == []

    moved_row = dict(
        folded._db.execute(
            "SELECT * FROM tasks WHERE spec_id = ?", ("SY-FOLD-MOVE",)
        ).fetchone()
    )
    stayed_row = dict(
        folded._db.execute(
            "SELECT * FROM tasks WHERE spec_id = ?", ("SY-FOLD-STAY",)
        ).fetchone()
    )
    assert moved_row["state"] == "READY_FOR_REVIEW"
    assert moved_row["pushed_sha"] == green_head
    assert stayed_row["state"] == "NOT_IMPLEMENTED"
    assert stayed_row["pushed_sha"] == red_head
    folded.close()


def test_package_probes_the_host_then_runs_package_on_the_rebuilt_task(
    tmp_path, monkeypatch, capsys
):
    """`saffron package <spec id> --repo <path>` rebuilds the task with
    `ready_task`, probes the host itself in its own network, and calls
    `package()` once with every value that rebuild carried. The probe
    tolerates one listener, and `--repo` is resolved from a relative
    path."""
    from saffron.cell import runtime
    from saffron.repos import image as repo_image

    checkout = _checkout_with_origin(tmp_path, "https://github.com/owner/repo.git")
    monkeypatch.chdir(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "a-token")

    ledger = Ledger(home / "ledger.db")
    repo_id = _seed_repo(tmp_path, ledger, "https://github.com/owner/repo.git")
    task_id = _seed_task(ledger, repo_id, spec_id="SY-PKG", state="READY_FOR_REVIEW")
    ledger.close()

    resolved_repo = checkout.resolve()
    spec = intake.parse_spec(_A_SPEC).model_copy(update={"id": "SY-PKG"})
    outcome = CellOutcome(
        state="READY_FOR_REVIEW",
        task_id=task_id,
        run_id=7,
        task_dir=tmp_path / "taskdir",
    )
    ready = task.ReadyTask(
        outcome=outcome, spec=spec, parent_branch="saffron/SY-PARENT"
    )

    calls = []

    def fake_ready_task(spec_id, *, repo, repo_id, ledger, out_dir, mirror_path):
        calls.append(("ready_task", spec_id, repo, repo_id, mirror_path))
        return ready

    monkeypatch.setattr(task, "ready_task", fake_ready_task)

    mirror = tmp_path / "mirror.git"

    def fake_prepare_mirror(repo_arg, mirror_path):
        calls.append(("prepare_mirror", repo_arg, mirror_path))
        return mirror, "https://github.com/owner/repo.git", "b" * 40

    monkeypatch.setattr(preflight, "prepare_mirror", fake_prepare_mirror)

    def fake_build_cell_image(repo_arg):
        calls.append(("build_cell_image", repo_arg))
        return "saffron/cell:repo"

    monkeypatch.setattr(repo_image, "build_cell_image", fake_build_cell_image)

    def fake_remove_network(name):
        calls.append(("remove_network", name))
        return subprocess.CompletedProcess([name], 0, "", "")

    def fake_create_network(name, *args, **kwargs):
        calls.append(("create_network", name, args, kwargs))

    monkeypatch.setattr(runtime, "remove_network", fake_remove_network)
    monkeypatch.setattr(runtime, "create_network", fake_create_network)

    sockets = [("Tailscale", 8000), ("Postgres", 5432)]

    def fake_host_probe_ports():
        calls.append(("host_probe_ports",))
        return [5432], ["Tailscale"], sockets

    monkeypatch.setattr(preflight, "host_probe_ports", fake_host_probe_ports)
    monkeypatch.setattr(
        preflight, "probe_addresses", lambda gateway: [gateway, "192.168.1.9"]
    )

    def fake_assert_unreachable(image_tag, network, gateway, ports=None, sockets=()):
        calls.append(
            (
                "assert_host_is_unreachable",
                image_tag,
                network,
                ports,
                gateway,
                sockets,
            )
        )

    monkeypatch.setattr(
        preflight, "assert_host_is_unreachable", fake_assert_unreachable
    )

    pr_url = "https://github.com/owner/repo/pull/42"

    def fake_package(outcome_arg, **kwargs):
        # Read while open: `main` closes the ledger once the command returns.
        db_file = kwargs["ledger"]._db.execute("PRAGMA database_list").fetchone()[2]
        calls.append(("package", outcome_arg, {**kwargs, "db_file": db_file}))
        return package.PackageResult(
            state="READY_FOR_REVIEW", pr_url=pr_url, branch="saffron/SY-PKG"
        )

    monkeypatch.setattr(package, "package", fake_package)

    def must_not_run(*args, **kwargs):
        raise AssertionError("run_one_cell must not run")

    monkeypatch.setattr(task, "run_one_cell", must_not_run)

    code = cli.main(["--home", str(home), "package", "SY-PKG", "--repo", checkout.name])

    assert code == 0
    out = capsys.readouterr().out
    assert pr_url in out
    assert "tolerating Tailscale" in out
    assert "probing 1 host ports" in out
    # Nothing else is live, so the probe's own claim lands on the pool's
    # first /24.
    claimed_subnet = str(
        next(ipaddress.ip_network(runtime.SUBNETS["pool"]).subnets(new_prefix=24))
    )
    claimed_gateway = runtime.gateway(claimed_subnet)
    # Not a substring alone: the two addresses the probe covered must
    # both appear, so a dropped address cannot hide behind this check.
    assert claimed_gateway in out
    assert "192.168.1.9" in out

    names = [c[0] for c in calls]
    assert names == [
        "ready_task",
        "prepare_mirror",
        "build_cell_image",
        "remove_network",
        "create_network",
        "host_probe_ports",
        "assert_host_is_unreachable",
        "remove_network",
        "package",
    ]

    network_name = "saffron-hostprobe-sy-pkg"
    expected_mirror_path = cli._mirror_path(resolved_repo, home)
    assert calls[0][1:] == ("SY-PKG", resolved_repo, repo_id, expected_mirror_path)
    assert calls[1][1:] == (resolved_repo, expected_mirror_path)
    assert calls[2][1] == resolved_repo
    assert calls[3][1] == network_name
    assert calls[4][1:] == (network_name, (), {"subnet": claimed_subnet})
    assert calls[7][1] == network_name

    _, image_tag, assert_network, assert_ports, assert_gateway, assert_sockets = calls[
        6
    ]
    assert image_tag == repo_image.BASE_TAG
    assert assert_network == network_name
    assert assert_ports == [5432]
    assert assert_gateway == claimed_gateway
    assert assert_sockets == sockets

    package_outcome, package_kwargs = calls[8][1], calls[8][2]
    assert package_outcome is outcome
    # Equality, not identity: it is now the attached copy (`b-c5da95`).
    assert package_kwargs["spec"] == spec
    assert package_kwargs["repo"] == resolved_repo
    assert package_kwargs["mirror"] == mirror
    assert package_kwargs["image"] == "saffron/cell:repo"
    assert package_kwargs["out_dir"] == home / "batches" / "v0"
    assert package_kwargs["token"] == "a-token"
    assert package_kwargs["parent_branch"] == "saffron/SY-PARENT"
    assert package_kwargs["db_file"] == str(home / "ledger.db")


def test_package_refused_by_ready_task_exits_one_and_takes_no_host_step(
    tmp_path, monkeypatch, capsys
):
    """A `Refused` from `ready_task` prints `package:` and the reason and
    exits 1, before the mirror, the image, the network or `package()`."""
    from saffron.cell import runtime
    from saffron.repos import image as repo_image

    checkout = _checkout_with_origin(tmp_path, "https://github.com/owner/repo.git")
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "a-token")

    monkeypatch.setattr(
        task, "ready_task", lambda *a, **k: task.Refused(reason="no such task")
    )

    def must_not_run(*args, **kwargs):
        raise AssertionError("no host step runs after a refusal")

    monkeypatch.setattr(preflight, "prepare_mirror", must_not_run)
    monkeypatch.setattr(repo_image, "build_cell_image", must_not_run)
    monkeypatch.setattr(runtime, "create_network", must_not_run)
    monkeypatch.setattr(runtime, "remove_network", must_not_run)
    monkeypatch.setattr(package, "package", must_not_run)
    monkeypatch.setattr(task, "run_one_cell", must_not_run)

    code = cli.main(
        ["--home", str(home), "package", "SY-REFUSED", "--repo", str(checkout)]
    )

    assert code == 1
    assert "package: no such task" in capsys.readouterr().out


def test_package_exits_by_the_token_and_by_what_package_returned_or_raised(
    tmp_path, monkeypatch, capsys
):
    """An unset, empty or blank token exits 2 before `ready_task` runs. A
    `package()` returning `MERGE_FAILED` exits 1 and prints its note. A
    `package()` that raises exits 2 and leaves the task untouched, so the
    command can take it again."""
    from saffron.cell import runtime
    from saffron.repos import image as repo_image

    checkout = _checkout_with_origin(tmp_path, "https://github.com/owner/repo.git")
    home = tmp_path / "home"
    home.mkdir()

    ledger = Ledger(home / "ledger.db")
    repo_id = _seed_repo(tmp_path, ledger, "https://github.com/owner/repo.git")
    task_id = _seed_task(ledger, repo_id, spec_id="SY-TOKEN", state="READY_FOR_REVIEW")
    ledger.close()

    reached = []
    monkeypatch.setattr(task, "ready_task", lambda *a, **k: reached.append(True))
    monkeypatch.setattr(
        task,
        "run_one_cell",
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("run_one_cell must not run")
        ),
    )

    for blank in ("", "   "):
        monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", blank)
        assert (
            cli.main(
                ["--home", str(home), "package", "SY-TOKEN", "--repo", str(checkout)]
            )
            == 2
        )
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    assert (
        cli.main(["--home", str(home), "package", "SY-TOKEN", "--repo", str(checkout)])
        == 2
    )
    assert reached == []

    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "a-token")

    spec = intake.parse_spec(_A_SPEC).model_copy(update={"id": "SY-TOKEN"})
    outcome = CellOutcome(
        state="READY_FOR_REVIEW", task_id=task_id, run_id=1, task_dir=tmp_path / "td"
    )
    ready = task.ReadyTask(outcome=outcome, spec=spec, parent_branch=None)
    monkeypatch.setattr(task, "ready_task", lambda *a, **k: ready)
    monkeypatch.setattr(
        preflight,
        "prepare_mirror",
        lambda repo, mp: (tmp_path / "m.git", "u", "b" * 40),
    )
    monkeypatch.setattr(repo_image, "build_cell_image", lambda repo: "img")
    monkeypatch.setattr(runtime, "create_network", lambda *a, **k: None)
    monkeypatch.setattr(
        runtime,
        "remove_network",
        lambda name: subprocess.CompletedProcess([name], 0, "", ""),
    )
    monkeypatch.setattr(preflight, "host_probe_ports", lambda: ([], [], []))
    monkeypatch.setattr(preflight, "probe_addresses", lambda gateway: [gateway])
    monkeypatch.setattr(preflight, "assert_host_is_unreachable", lambda *a, **k: None)

    monkeypatch.setattr(
        package,
        "package",
        lambda *a, **k: package.PackageResult(
            state="MERGE_FAILED", note="lease rejected"
        ),
    )
    assert (
        cli.main(["--home", str(home), "package", "SY-TOKEN", "--repo", str(checkout)])
        == 1
    )
    assert "lease rejected" in capsys.readouterr().out

    def raises_package(*a, **k):
        raise package.PackageError("gate broke")

    monkeypatch.setattr(package, "package", raises_package)
    check = Ledger(home / "ledger.db")
    before = _task_row(check, task_id)
    check.close()

    assert (
        cli.main(["--home", str(home), "package", "SY-TOKEN", "--repo", str(checkout)])
        == 2
    )

    check = Ledger(home / "ledger.db")
    after = _task_row(check, task_id)
    check.close()
    assert after == before
    assert after["state"] == "READY_FOR_REVIEW"
    assert after["pr_url"] is None


def test_package_probes_the_host_before_package_and_exits_two_on_a_refusal(
    tmp_path, monkeypatch, capsys
):
    """A `PreflightFailed` from `host_probe_ports` or from
    `assert_host_is_unreachable` exits 2. A leftover network is removed
    first, the scratch network is claimed on a pool /24, and it is
    removed again. `package()` is never called. The witness drives both."""
    from saffron.cell import runtime
    from saffron.repos import image as repo_image

    claimed_subnet = str(
        next(ipaddress.ip_network(runtime.SUBNETS["pool"]).subnets(new_prefix=24))
    )

    def one_trial(break_step, spec_id, dirname):
        checkout = _checkout_with_origin(
            tmp_path, "https://github.com/owner/repo.git", dirname=dirname
        )
        home = tmp_path / f"home-{dirname}"
        home.mkdir()
        monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "a-token")

        ledger = Ledger(home / "ledger.db")
        repo_id = _seed_repo(tmp_path, ledger, "https://github.com/owner/repo.git")
        task_id = _seed_task(ledger, repo_id, spec_id=spec_id, state="READY_FOR_REVIEW")
        ledger.close()

        spec = intake.parse_spec(_A_SPEC).model_copy(update={"id": spec_id})
        outcome = CellOutcome(
            state="READY_FOR_REVIEW",
            task_id=task_id,
            run_id=1,
            task_dir=tmp_path / "td",
        )
        ready = task.ReadyTask(outcome=outcome, spec=spec, parent_branch=None)
        monkeypatch.setattr(task, "ready_task", lambda *a, **k: ready)
        monkeypatch.setattr(
            preflight,
            "prepare_mirror",
            lambda repo, mp: (tmp_path / "m.git", "u", "b" * 40),
        )
        monkeypatch.setattr(repo_image, "build_cell_image", lambda repo: "img")

        calls = []

        def fake_remove_network(name):
            calls.append(("remove_network", name))
            return subprocess.CompletedProcess([name], 0, "", "")

        def fake_create_network(name, *args, **kwargs):
            calls.append(("create_network", name, args, kwargs))

        monkeypatch.setattr(runtime, "remove_network", fake_remove_network)
        monkeypatch.setattr(runtime, "create_network", fake_create_network)

        if break_step == "host_probe_ports":

            def fake_host_probe_ports():
                calls.append(("host_probe_ports",))
                raise preflight.PreflightFailed("lsof missing")

            monkeypatch.setattr(preflight, "host_probe_ports", fake_host_probe_ports)
            expected_names = [
                "remove_network",
                "create_network",
                "host_probe_ports",
                "remove_network",
            ]
        else:

            def fake_host_probe_ports():
                calls.append(("host_probe_ports",))
                return [5432], [], []

            def fake_assert_unreachable(*a, **k):
                calls.append(("assert_host_is_unreachable",))
                raise preflight.PreflightFailed("host answered")

            monkeypatch.setattr(preflight, "host_probe_ports", fake_host_probe_ports)
            monkeypatch.setattr(preflight, "probe_addresses", lambda gateway: [gateway])
            monkeypatch.setattr(
                preflight, "assert_host_is_unreachable", fake_assert_unreachable
            )
            expected_names = [
                "remove_network",
                "create_network",
                "host_probe_ports",
                "assert_host_is_unreachable",
                "remove_network",
            ]

        def fake_package(*a, **k):
            calls.append(("package",))
            raise AssertionError("package() must not run after a probe refusal")

        monkeypatch.setattr(package, "package", fake_package)

        def must_not_run(*a, **k):
            raise AssertionError("run_one_cell must not run")

        monkeypatch.setattr(task, "run_one_cell", must_not_run)

        code = cli.main(
            ["--home", str(home), "package", spec_id, "--repo", str(checkout)]
        )

        assert code == 2
        if break_step == "assert_host_is_unreachable":
            assert "tolerating nothing" in capsys.readouterr().out
        names = [c[0] for c in calls]
        # Exact, not a subset: a skipped probe still removes and recreates
        # the network, so only the sequence catches package() running instead.
        assert names == expected_names
        network_name = f"saffron-hostprobe-{spec_id.lower()}"
        assert calls[0][1] == network_name
        assert calls[1][1:] == (network_name, (), {"subnet": claimed_subnet})
        assert calls[-1][1] == network_name

    one_trial("host_probe_ports", "SY-PROBE-A", "checkout-probe-a")
    one_trial("assert_host_is_unreachable", "SY-PROBE-B", "checkout-probe-b")


def test_package_probe_claims_its_network_from_the_pool_and_probes_its_gateway(
    tmp_path, monkeypatch, capsys, network_model
):
    """`saffron package`'s host probe claims its network from the pool. The
    probe in `package_ready_task` claims `saffron-hostprobe-<spec id>` with
    `allocate_network`, and the subnet it gets lies inside `SUBNETS["pool"]`.
    It passes that subnet's gateway to `probe_addresses` and to
    `assert_host_is_unreachable`, both by keyword. A leftover under its own
    name is still removed before the claim, and its `finally` removes its
    network before `package()` runs. Another spec's live network on the
    pool survives the probe."""

    from saffron.cell import runtime
    from saffron.repos import image as repo_image

    checkout = _checkout_with_origin(tmp_path, "https://github.com/owner/repo.git")
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "a-token")

    ledger = Ledger(home / "ledger.db")
    repo_id = _seed_repo(tmp_path, ledger, "https://github.com/owner/repo.git")
    task_id = _seed_task(
        ledger, repo_id, spec_id="SY-PROBE-POOL", state="READY_FOR_REVIEW"
    )
    ledger.close()

    spec = intake.parse_spec(_A_SPEC).model_copy(update={"id": "SY-PROBE-POOL"})
    outcome = CellOutcome(
        state="READY_FOR_REVIEW", task_id=task_id, run_id=1, task_dir=tmp_path / "td"
    )
    ready = task.ReadyTask(outcome=outcome, spec=spec, parent_branch=None)
    monkeypatch.setattr(task, "ready_task", lambda *a, **k: ready)
    monkeypatch.setattr(
        preflight,
        "prepare_mirror",
        lambda repo, mp: (tmp_path / "m.git", "u", "b" * 40),
    )
    monkeypatch.setattr(repo_image, "build_cell_image", lambda repo: "img")
    monkeypatch.setattr(preflight, "host_probe_ports", lambda: ([], [], []))

    pool = ipaddress.ip_network(runtime.SUBNETS["pool"])
    pool_subnets = list(pool.subnets(new_prefix=24))
    held_subnet = str(pool_subnets[0])
    held_network = "saffron-other-spec-net"
    runtime.create_network(held_network, subnet=held_subnet)

    network_name = "saffron-hostprobe-sy-probe-pool"
    leftover_subnet = str(pool_subnets[1])
    runtime.create_network(network_name, subnet=leftover_subnet)

    claimed: dict[str, str] = {}
    real_allocate = runtime.allocate_network

    def recording_allocate(name):
        subnet = real_allocate(name)
        claimed[name] = subnet
        return subnet

    monkeypatch.setattr(runtime, "allocate_network", recording_allocate)

    addresses_seen = []
    unreachable_seen = []
    real_probe_addresses = preflight.probe_addresses
    real_assert_unreachable = preflight.assert_host_is_unreachable

    def recording_probe_addresses(gateway):
        addresses_seen.append(gateway)
        return real_probe_addresses(gateway)

    def recording_assert_unreachable(image_tag, network, **kwargs):
        unreachable_seen.append(kwargs.get("gateway"))
        return real_assert_unreachable(image_tag, network, **kwargs)

    monkeypatch.setattr(preflight, "probe_addresses", recording_probe_addresses)
    monkeypatch.setattr(
        preflight, "assert_host_is_unreachable", recording_assert_unreachable
    )

    package_calls = []

    def fake_package(outcome_arg, **kwargs):
        package_calls.append(outcome_arg)
        return package.PackageResult(
            state="READY_FOR_REVIEW",
            pr_url="https://github.com/owner/repo/pull/1",
            branch="saffron/SY-PROBE-POOL",
        )

    monkeypatch.setattr(package, "package", fake_package)

    def must_not_run(*a, **k):
        raise AssertionError("run_one_cell must not run")

    monkeypatch.setattr(task, "run_one_cell", must_not_run)

    code = cli.main(
        ["--home", str(home), "package", "SY-PROBE-POOL", "--repo", str(checkout)]
    )

    assert code == 0
    # `assert_host_is_unreachable` runs once. Its own body reaches
    # `probe_addresses` again, so every call is checked by value.
    assert len(unreachable_seen) == 1
    assert len(package_calls) == 1

    assert network_name in claimed, "the probe never claimed its network"
    probe_subnet = claimed[network_name]
    assert pool.overlaps(ipaddress.ip_network(probe_subnet))
    assert probe_subnet != held_subnet
    probe_gateway = runtime.gateway(probe_subnet)
    assert addresses_seen == [probe_gateway, probe_gateway]
    assert unreachable_seen == [probe_gateway]

    assert held_network in network_model
    assert network_name not in network_model


def test_watch_reads_the_batch_tree_the_cli_already_computes(tmp_path, monkeypatch):
    """The task directory `watch` reads is `out_dir / task` — the same
    batch-tree root `main` already computes from `--home` for every other
    subcommand, never a second reading of it. `follow` itself is stubbed:
    this witness is about which path reaches it, not about following."""
    seen = {}

    def fake_follow(task_dir, *, verbose=False, whole_log=False, interval=1.0):
        seen["task_dir"] = task_dir
        return iter(())

    monkeypatch.setattr(cli, "follow", fake_follow)

    assert cli.main(["--home", str(tmp_path), "watch", "SY-1"]) == 0

    assert seen["task_dir"] == tmp_path / "batches" / "v0" / "SY-1"


def test_watch_exits_one_and_names_the_directory_for_an_unknown_task(tmp_path, capsys):
    """A mistyped spec id exits 1, and the message says where it looked.

    Driven through the command rather than through `follow`, because the whole
    content of the decision is the exit code an operator sees. Delete the
    handler in `_watch` and `UnknownTask` reaches `main`'s catch-all, which
    returns 2 — infrastructure failed — for what is a typo. A module-level
    test of the exception leaves that edit invisible.
    """
    assert cli.main(["--home", str(tmp_path), "watch", "SA-9999"]) == 1

    printed = capsys.readouterr().out
    assert str(tmp_path / "batches" / "v0" / "SA-9999") in printed


def test_watch_passes_its_flags_through_to_the_follower(tmp_path, monkeypatch):
    """Both flags reach `follow`. Without this, dropping `verbose=args.all`
    and `interval=args.interval` from the call leaves every other test in the
    suite green — the flags parse, print in `--help`, and change nothing,
    which is a CLI wearing the same defect item 18 found in a dataclass.
    """
    seen = {}

    def fake_follow(task_dir, *, verbose=False, whole_log=False, interval=1.0):
        seen.update(verbose=verbose, interval=interval)
        return iter(())

    monkeypatch.setattr(cli, "follow", fake_follow)

    assert (
        cli.main(
            ["--home", str(tmp_path), "watch", "SY-1", "--all", "--interval", "0.25"]
        )
        == 0
    )

    assert seen == {"verbose": True, "interval": 0.25}


def test_watch_passes_the_whole_log_flag_through_to_the_follower(tmp_path, monkeypatch):
    """`--whole-log` reaches `follow` as `whole_log=True`; its absence is
    `whole_log=False`, never omitted — `--all` already means something else,
    so this is a second flag, not a second meaning for the first."""
    seen = {}

    # No default for `whole_log`: a `_watch` that omitted it would raise here.
    def fake_follow(task_dir, *, verbose=False, whole_log, interval=1.0):
        seen["whole_log"] = whole_log
        return iter(())

    monkeypatch.setattr(cli, "follow", fake_follow)

    assert cli.main(["--home", str(tmp_path), "watch", "SY-1", "--whole-log"]) == 0
    assert seen["whole_log"] is True

    assert cli.main(["--home", str(tmp_path), "watch", "SY-1"]) == 0
    assert seen["whole_log"] is False


def test_watch_no_follow_hands_the_follower_a_poll_that_stops(tmp_path, monkeypatch):
    """`--no-follow` reaches `follow` as the poll that ends it, and without
    the flag nothing is passed at all — the real default stays bound in
    `follow`'s own signature rather than being respelled here.

    Stubbed deliberately, beside the end-to-end witness below: unwire this
    and that one does not fail, it *hangs*, following a finished log for
    ever. This says which line broke.
    """
    from saffron import watch

    seen = {}

    def fake_follow(
        task_dir, *, verbose=False, whole_log=False, interval=1.0, sleep=None
    ):
        seen["sleep"] = sleep
        return iter(())

    monkeypatch.setattr(cli, "follow", fake_follow)

    assert cli.main(["--home", str(tmp_path), "watch", "SY-1", "--no-follow"]) == 0
    assert seen["sleep"] is watch.once

    assert cli.main(["--home", str(tmp_path), "watch", "SY-1"]) == 0
    assert seen["sleep"] is None


def test_watch_prints_the_lines_the_follower_yields(tmp_path, capsys):
    """The rendered lines actually reach stdout.

    Nothing else asserts this: both witnesses above stub `follow` with an
    empty iterator, so `print(line)` in `_watch` can be deleted outright with
    the whole suite still green — the one thing an operator runs this command
    for, untested. Driven end to end through the real `follow` and the real
    `EventLog`, with `--no-follow` for a finite run.
    """
    from saffron.events import EventLog, Teardown, describe

    task_dir = tmp_path / "batches" / "v0" / "SY-1"
    log = EventLog(task_dir)
    events = [
        Teardown(timestamp=1.0, spec_id="SY-1", step="start", ok=True),
        Teardown(timestamp=2.0, spec_id="SY-1", step="network", ok=True),
    ]
    for event in events:
        log.append(event)

    assert cli.main(["--home", str(tmp_path), "watch", "SY-1", "--no-follow"]) == 0

    printed = capsys.readouterr().out.splitlines()
    assert printed == [describe(event) for event in events]


@pytest.mark.parametrize("interval", ["0", "-1"])
def test_watch_refuses_a_poll_interval_that_never_waits(tmp_path, interval, capsys):
    """A poll interval that is not a wait dies at parse time, with a usage
    message and before a single line is printed.

    `0` busy-loops re-reading the log at full CPU; a negative reaches
    `time.sleep`, which raises only *after* the whole log has been rendered —
    and `main`'s catch-all turns that into exit `2`, infrastructure failed,
    for what is a mistyped flag. Argparse's own usage exit is the same one
    every other malformed argv already gets.
    """
    with pytest.raises(SystemExit):
        cli.main(["--home", str(tmp_path), "watch", "SY-1", "--interval", interval])

    assert "--interval" in capsys.readouterr().err


def test_watch_with_no_spec_id_follows_the_batch_tree_with_its_flags(
    tmp_path, monkeypatch, capsys
):
    """With no spec id, `saffron watch` follows `out_dir` through
    `follow_every_task`, passing `--all` as `verbose` and `--interval` as
    `interval`, and prints every line it yields.
    """
    out_dir = tmp_path / "batches" / "v0"
    out_dir.mkdir(parents=True)
    seen = []

    def fake_follow_every_task(root, verbose, interval):
        seen.append((root, verbose, interval))
        yield "SY-1 line one"
        yield "SY-2 line two"
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "follow_every_task", fake_follow_every_task)

    try:
        exit_code = cli.main(
            ["--home", str(tmp_path), "watch", "--all", "--interval", "0.25"]
        )
    except KeyboardInterrupt:
        pytest.fail("KeyboardInterrupt reached main's own caller")
    assert exit_code == 0
    assert capsys.readouterr().out.splitlines() == ["SY-1 line one", "SY-2 line two"]

    try:
        exit_code = cli.main(["--home", str(tmp_path), "watch"])
    except KeyboardInterrupt:
        pytest.fail("KeyboardInterrupt reached main's own caller")
    assert exit_code == 0
    assert capsys.readouterr().out.splitlines() == ["SY-1 line one", "SY-2 line two"]

    assert seen == [(out_dir, True, 0.25), (out_dir, False, 1.0)]


def test_watch_with_no_spec_id_exits_one_without_a_batch_tree(
    tmp_path, monkeypatch, capsys
):
    """With no spec id, `saffron watch` exits 1 and names `out_dir` when that
    path is not a directory, never reaching the follower. Both a missing
    path and a plain file there are refused."""
    calls = []

    def fake_follow_every_task(*args, **kwargs):
        calls.append((args, kwargs))
        return iter(())

    monkeypatch.setattr(cli, "follow_every_task", fake_follow_every_task)

    assert cli.main(["--home", str(tmp_path), "watch"]) == 1

    out_dir = tmp_path / "batches" / "v0"
    assert capsys.readouterr().out == f"watch: no batch tree at {out_dir}\n"

    out_dir.parent.mkdir(parents=True)
    out_dir.write_text("")
    assert cli.main(["--home", str(tmp_path), "watch"]) == 1
    assert capsys.readouterr().out == f"watch: no batch tree at {out_dir}\n"
    assert calls == []


def test_watch_with_no_spec_id_refuses_the_flags_that_read_one_log(
    tmp_path, monkeypatch, capsys
):
    """`--whole-log` and `--no-follow` each need a spec id and are refused
    at parse time. Argparse's own usage exit names the flag on the last
    line of stderr, and the follower is never reached."""
    calls = []

    def fake_follow_every_task(*args, **kwargs):
        calls.append((args, kwargs))
        return iter(())

    monkeypatch.setattr(cli, "follow_every_task", fake_follow_every_task)

    for flag in ("--whole-log", "--no-follow"):
        with pytest.raises(SystemExit) as exited:
            cli.main(["--home", str(tmp_path), "watch", flag])

        # Argparse's usage exit is 2. A hand-rolled refusal exiting 1 or 0 is not it.
        assert exited.value.code == 2
        assert flag in capsys.readouterr().err.splitlines()[-1]

    assert calls == []


@pytest.mark.parametrize("command", ["queue", "reconcile"])
def test_an_in_flight_task_survives_being_looked_at(tmp_path, command):
    """`ORPHANED` is in `scheduler.REQUEUE_STATES`, so a row stamped while
    its cell is alive is handed back out as resumable — a second cell on the
    same branch. Driven through the CLI, not the stamping function, because
    which command an operator runs is the property that matters."""
    repo = _repo_with_spec(
        tmp_path, spec_text=_A_SPEC, dirname=f"repo-inflight-{command}"
    )
    home = tmp_path / "home"
    home.mkdir()
    ledger = Ledger(home / "ledger.db")
    repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
    task_id = _seed_task(ledger, repo_id, spec_id="SY-11", state="IMPLEMENTING")
    ledger.close()

    assert cli.main(["--home", str(home), command, "--repo", str(repo)]) == 0

    assert _task_state(home, task_id) == "IMPLEMENTING"


def test_queue_reconciles_before_it_scans_so_the_refusal_gate_sees_current_state(
    tmp_path, monkeypatch, capsys
):
    """`queue` must see the state that is true *today*, not whatever PACKAGE
    wrote once."""
    repo = _repo_with_spec(tmp_path, spec_text=_A_SPEC, dirname="repo-queue-reconciles")
    home = tmp_path / "home"
    home.mkdir()
    ledger = _routed_ledger(home / "ledger.db")
    repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
    _seed_task(
        ledger,
        repo_id,
        spec_id="SY-1",
        state="READY_FOR_REVIEW",
        pr_url="https://github.com/o/r/pull/11",
        spec_sha=hashlib.sha256(_A_SPEC.encode()).hexdigest(),
    )
    ledger.close()
    monkeypatch.setattr("saffron.cli.run_gh", _fake_gh_says_merged)

    assert cli.main(["--home", str(home), "queue", "--repo", str(repo)]) == 0

    out = capsys.readouterr().out
    assert "MERGED" in out
    # SY-1's task just became MERGED, one of `scheduler.DONE_STATES`.
    assert "queue: 0 candidate(s)" in out


def _dep_spec(spec_id, depends_on=None):
    dep = f"depends_on:\n  - {depends_on}\n" if depends_on else ""
    return (
        f"---\nid: {spec_id}\ntitle: t\ntype: chore\n{dep}---\n\n"
        "## Acceptance criteria\n- [ ] it works\n"
    )


def _budget_spec(spec_id, budget_usd, depends_on=None):
    """`_dep_spec`'s own twin for the admission witnesses: a `budget_usd`
    line beside the optional `depends_on` one, since the admission block's
    arithmetic is read straight off each candidate's own budget."""
    dep = f"depends_on:\n  - {depends_on}\n" if depends_on else ""
    return (
        f"---\nid: {spec_id}\ntitle: t\ntype: chore\nbudget_usd: {budget_usd}\n"
        f"{dep}---\n\n"
        "## Acceptance criteria\n- [ ] it works\n"
    )


def _stack_admission_repo(tmp_path, dirname="repo-queue-admission"):
    """The one fixture both admission witnesses drive. SY-1 has budget 10
    and no parent. SY-2 has budget 14 and depends on SY-1. SY-3 has budget
    6 and depends on SY-2. SY-4 has budget 40 and depends on SY-9, which no
    spec here declares, so it is refused. The stack order is SY-1, SY-2,
    SY-3."""
    sy1 = _budget_spec("SY-1", 10)
    sy2 = _budget_spec("SY-2", 14, depends_on="SY-1")
    sy3 = _budget_spec("SY-3", 6, depends_on="SY-2")
    sy4 = _budget_spec("SY-4", 40, depends_on="SY-9")
    return _repo_with_spec(
        tmp_path,
        spec_text=sy1,
        dirname=dirname,
        extra_specs={"SY-2.md": sy2, "SY-3.md": sy3, "SY-4.md": sy4},
    )


_ID = ("-c", "user.email=t@t", "-c", "user.name=T")


def _pushed_branch(repo, branch, filename):
    """A commit on its own branch, pushed. Returns that commit's sha."""
    _git(repo, "checkout", "-q", "-b", branch)
    (repo / filename).write_text("x\n")
    _git(repo, "add", "-A")
    _git(repo, *_ID, "commit", "-qm", branch)
    sha = _git(repo, "rev-parse", "HEAD")
    _git(repo, "push", "-q", "origin", branch)
    return sha


def test_queue_admits_a_child_whose_exhausted_parent_merged_by_hand(tmp_path, capsys):
    """`SA-0131`: a parent's task ends `EXHAUSTED`, and the operator opens a
    pull request from its branch by hand and merges it with a merge commit.
    The child is admitted anyway, because its parent's recorded push reached
    the default branch, whatever the ledger row still says."""
    sy3_text, sy5_text = _dep_spec("SY-3"), _dep_spec("SY-5")
    repo = _repo_with_spec(
        tmp_path,
        spec_text=_A_SPEC,
        dirname="repo-pushed-landed",
        extra_specs={
            "SY-2.md": _dep_spec("SY-2", "SY-1"),
            "SY-3.md": sy3_text,
            "SY-4.md": _dep_spec("SY-4", "SY-3"),
            "SY-5.md": sy5_text,
            "SY-6.md": _dep_spec("SY-6", "SY-5"),
        },
    )
    default_name = _git(repo, "symbolic-ref", "--short", "HEAD")
    pre_merge_head = _git(repo, "rev-parse", "HEAD")
    remote = tmp_path / "repo-pushed-landed-remote.git"

    # SY-1's branch, merged by hand on a second clone with a merge commit.
    parent1_sha = _pushed_branch(repo, "saffron/SY-1", "p1.txt")
    _git(repo, "checkout", "-q", default_name)
    merge_clone = tmp_path / "repo-pushed-landed-merge-clone"
    subprocess.run(["git", "clone", "-q", str(remote), str(merge_clone)], check=True)
    _git(merge_clone, "fetch", "-q", "origin", "saffron/SY-1")
    _git(merge_clone, *_ID, "merge", "--no-ff", "-q", "-m", "m", "origin/saffron/SY-1")
    merge_sha = _git(merge_clone, "rev-parse", "HEAD")
    _git(merge_clone, "push", "-q", "origin", default_name)

    # SY-3's branch, pushed and never merged. SY-5's pushed sha never exists.
    parent2_sha = _pushed_branch(repo, "saffron/SY-3", "p2.txt")
    _git(repo, "checkout", "-q", default_name)
    parent3_sha = "b" * 40

    home = tmp_path / "home"
    home.mkdir()
    ledger = Ledger(home / "ledger.db")
    url = package.real_remote(repo)
    repo_id = _seed_repo(tmp_path, ledger, url)
    for spec_id, text, pushed_sha in (
        ("SY-1", _A_SPEC, parent1_sha),
        ("SY-3", sy3_text, parent2_sha),
        ("SY-5", sy5_text, parent3_sha),
    ):
        task_id = _seed_task(
            ledger,
            repo_id,
            spec_id=spec_id,
            state="EXHAUSTED",
            spec_sha=hashlib.sha256(text.encode()).hexdigest(),
        )
        ledger.record_push(task_id, pushed_sha)
    ledger.close()

    assert cli.main(["--home", str(home), "queue", "--repo", str(repo)]) == 0

    out = capsys.readouterr().out
    assert out.index("SY-2") < out.index("refusals:")
    sy4_reason = next(line for line in out.splitlines() if "SY-4.md:" in line)
    assert "SY-3" in sy4_reason and "EXHAUSTED" in sy4_reason
    sy6_reason = next(line for line in out.splitlines() if "SY-6.md:" in line)
    assert "SY-5" in sy6_reason and "EXHAUSTED" in sy6_reason

    # The pinned path, driven on either side of the merge.
    ledger = Ledger(home / "ledger.db")
    mirror = cli._mirror_path(repo, home)
    assert _git(mirror, "rev-parse", f"refs/heads/{default_name}") == merge_sha
    assert _git(mirror, "rev-parse", "HEAD") == merge_sha
    assert _git(mirror, "rev-parse", "FETCH_HEAD") == merge_sha

    ahead = task.PinnedBase(mirror=mirror, url=url, base_sha=pre_merge_head)
    resolved_ahead = cli._resolve_queue(
        repo, home, ledger, stamp_orphaned=False, pinned=ahead
    )
    assert resolved_ahead.candidates == []
    ahead_reason = next(
        r.reason for r in resolved_ahead.refusals if r.path.name == "SY-2.md"
    )
    assert "SY-1" in ahead_reason and "EXHAUSTED" in ahead_reason

    _git(mirror, "update-ref", f"refs/heads/{default_name}", pre_merge_head)
    behind = task.PinnedBase(mirror=mirror, url=url, base_sha=merge_sha)
    resolved_behind = cli._resolve_queue(
        repo, home, ledger, stamp_orphaned=False, pinned=behind
    )
    assert [c.spec.id for c in resolved_behind.candidates] == ["SY-2"]
    assert {r.path.name for r in resolved_behind.refusals} == {"SY-4.md", "SY-6.md"}
    ledger.close()

    with pytest.raises(cli.git_mirror.GitError):
        cli._pushed_landed(tmp_path / "no-such-mirror", merge_sha, parent1_sha)
    with pytest.raises(cli.git_mirror.GitError):
        cli._pushed_landed(mirror, "c" * 40, parent1_sha)
    assert cli._pushed_landed(mirror, merge_sha, "b" * 40) is False


def test_queue_schedules_a_task_reconcile_moved_into_a_requeue_state(
    tmp_path, monkeypatch, capsys
):
    """The case that proves the wiring rather than merely reaching it.

    A seeded `READY_FOR_REVIEW` is already in `DONE_STATES`, so a queue of
    zero holds whether reconcile ran or not — the test above witnesses the
    call, not its effect. `CHANGES_REQUESTED` is in `REQUEUE_STATES`, so a
    task reconcile moves there has to *appear* as a candidate it was not.
    """
    repo = _repo_with_spec(tmp_path, spec_text=_A_SPEC, dirname="repo-queue-requeues")
    home = tmp_path / "home"
    home.mkdir()
    ledger = _routed_ledger(home / "ledger.db")
    repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
    _seed_task(
        ledger,
        repo_id,
        spec_id="SY-1",
        state="READY_FOR_REVIEW",
        pr_url="https://github.com/o/r/pull/12",
        spec_sha=hashlib.sha256(_A_SPEC.encode()).hexdigest(),
    )
    ledger.close()

    # Unasked, the same spec is filtered out as done — the before half.
    monkeypatch.setattr("saffron.cli.run_gh", _no_gh)
    assert cli.main(["--home", str(home), "queue", "--repo", str(repo)]) == 0
    assert "queue: 0 candidate(s)" in capsys.readouterr().out

    monkeypatch.setattr("saffron.cli.run_gh", _fake_gh_says_changes_requested)
    assert cli.main(["--home", str(home), "queue", "--repo", str(repo)]) == 0

    out = capsys.readouterr().out
    assert "CHANGES_REQUESTED" in out
    assert "queue: 1 candidate(s)" in out
    assert "SY-1" in out


def test_queue_says_the_refusals_did_not_run_when_gh_is_not_installed(
    tmp_path, monkeypatch, capsys
):
    """A machine with no `gh` binary must not turn a readable repo into exit 2.
    And `_open_prs` treats a `gh` that failed as "nothing found" by design, so
    without the guard the two GitHub refusals go quiet exactly the way an
    unresolved slug would — with nothing on the output saying so."""
    repo = _repo_with_spec(tmp_path, spec_text=_A_SPEC, dirname="repo-nogh")
    home = tmp_path / "home"
    monkeypatch.setattr("saffron.cli.package_phase.github_slug", lambda _url: "o/r")

    def _no_gh(_argv):
        raise FileNotFoundError("gh")

    monkeypatch.setattr("saffron.cli.run_gh", _no_gh)

    assert cli.main(["--home", str(home), "queue", "--repo", str(repo)]) == 0

    out = capsys.readouterr().out
    assert "gh could not be run" in out
    assert "did not run" in out


def test_resolving_a_queue_is_one_function_over_the_pinned_base(tmp_path, monkeypatch):
    """`_resolve_queue` does what `_queue` did inline, and in the same order:
    the mirror, the pinned base, the reconcile, the slug, the export, and the
    scan over that export — never the working copy, which is what makes an
    unpushed spec a draft rather than tonight's work."""
    repo = _repo_with_spec(tmp_path, spec_text=_A_SPEC, dirname="repo-resolve-order")
    # Committed, never pushed — the pinned-base witness. A `_resolve_queue`
    # that scanned the working copy would see this too.
    (repo / ".saffron" / "specs" / "SY-2.md").write_text(
        _A_SPEC.replace("SY-1", "SY-2")
    )
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "unpushed")
    home = tmp_path / "home"
    home.mkdir()
    ledger = Ledger(home / "ledger.db")
    repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
    # A task at a spec id the queue's own directory need not carry — reconcile
    # scans every row in the repo, not just this scan's candidates, so this is
    # a clean witness that reconcile ran without disturbing SY-1's own status.
    task_id = _seed_task(
        ledger,
        repo_id,
        spec_id="SY-9",
        state="READY_FOR_REVIEW",
        pr_url="https://github.com/o/r/pull/1",
    )

    order = []
    real_ensure = cli.git_mirror.ensure_mirror
    real_fetch = cli.package_phase.fetch_default_branch
    real_reconcile = cli.reconcile
    real_slug = cli.package_phase.github_slug
    real_export = cli.git_mirror.export_saffron_dir
    real_build = cli.build_queue

    def _ensure(*a, **k):
        order.append("mirror")
        return real_ensure(*a, **k)

    def _fetch(*a, **k):
        order.append("base")
        return real_fetch(*a, **k)

    def _reconcile(*a, **k):
        order.append("reconcile")
        return real_reconcile(*a, **k)

    def _slug(*a, **k):
        order.append("slug")
        return real_slug(*a, **k)

    def _export(*a, **k):
        order.append("export")
        return real_export(*a, **k)

    def _build(*a, **k):
        order.append("scan")
        return real_build(*a, **k)

    monkeypatch.setattr(cli.git_mirror, "ensure_mirror", _ensure)
    monkeypatch.setattr(cli.package_phase, "fetch_default_branch", _fetch)
    monkeypatch.setattr(cli, "reconcile", _reconcile)
    monkeypatch.setattr(cli.package_phase, "github_slug", _slug)
    monkeypatch.setattr(cli.git_mirror, "export_saffron_dir", _export)
    monkeypatch.setattr(cli, "build_queue", _build)
    monkeypatch.setattr(cli, "run_gh", _fake_gh_says_merged)

    resolved = cli._resolve_queue(repo, home, ledger, stamp_orphaned=False)

    assert order == ["mirror", "base", "reconcile", "slug", "export", "scan"]
    assert resolved.repo_id == repo_id
    assert [c.spec.id for c in resolved.candidates] == ["SY-1"]
    assert resolved.reconciled.merged == [task_id]
    # The local origin here has no GitHub slug to resolve.
    assert resolved.repo_slug is None
    ledger.close()


def test_a_resolution_given_a_pinned_base_does_not_derive_one(tmp_path, monkeypatch):
    """Handed the mirror, the origin and the base a night's readiness already
    found, `_resolve_queue` uses them and reaches for none of the three
    functions that would derive them again — the fix itself, asserted by
    counting rather than by the returned fields happening to match."""
    repo = _repo_with_spec(tmp_path, spec_text=_A_SPEC, dirname="repo-pinned-given")
    home = tmp_path / "home"
    home.mkdir()
    ledger = Ledger(home / "ledger.db")

    # Derived once, for real, before the counters go on — the answer a
    # night's readiness would already have handed in.
    digest = hashlib.sha256(str(repo.resolve()).encode()).hexdigest()[:12]
    mirror = cli.git_mirror.ensure_mirror(
        repo, home / "mirrors" / f"{repo.name}-{digest}.git"
    )
    url = cli.package_phase.real_remote(repo)
    _, base_sha = cli.package_phase.fetch_default_branch(mirror, url)

    counts = {"mirror": 0, "remote": 0, "fetch": 0}

    def _ensure(*a, **k):
        counts["mirror"] += 1
        return mirror

    def _remote(*a, **k):
        counts["remote"] += 1
        return url

    def _fetch(*a, **k):
        counts["fetch"] += 1
        return ("main", base_sha)

    monkeypatch.setattr(cli.git_mirror, "ensure_mirror", _ensure)
    monkeypatch.setattr(cli.package_phase, "real_remote", _remote)
    monkeypatch.setattr(cli.package_phase, "fetch_default_branch", _fetch)

    resolved = cli._resolve_queue(
        repo,
        home,
        ledger,
        stamp_orphaned=False,
        pinned=task.PinnedBase(mirror=mirror, url=url, base_sha=base_sha),
    )

    assert counts == {"mirror": 0, "remote": 0, "fetch": 0}
    # A sanity check that the resolution still ran the scan over the pinned
    # tree, not the main assertion above.
    assert [c.spec.id for c in resolved.candidates] == ["SY-1"]
    ledger.close()


def test_a_resolution_given_no_pinned_base_still_derives_its_own(tmp_path, monkeypatch):
    """Handed nothing, `_resolve_queue` derives the base itself exactly as it
    does today — `saffron queue`'s own path, and the reason the argument is
    optional rather than required: the default is the full derivation, not a
    stub that returns something empty."""
    # `pinned` exists and defaults to `None` — the shape this whole witness is
    # about. A `_resolve_queue` with no such parameter at all (as it read
    # before this change) has nothing here to be optional about.
    assert inspect.signature(cli._resolve_queue).parameters["pinned"].default is None

    repo = _repo_with_spec(tmp_path, spec_text=_A_SPEC, dirname="repo-pinned-none")
    home = tmp_path / "home"
    home.mkdir()
    ledger = Ledger(home / "ledger.db")

    real_ensure = cli.git_mirror.ensure_mirror
    real_remote = cli.package_phase.real_remote
    real_fetch = cli.package_phase.fetch_default_branch
    counts = {"mirror": 0, "remote": 0, "fetch": 0}

    def _ensure(*a, **k):
        counts["mirror"] += 1
        return real_ensure(*a, **k)

    def _remote(*a, **k):
        counts["remote"] += 1
        return real_remote(*a, **k)

    def _fetch(*a, **k):
        counts["fetch"] += 1
        return real_fetch(*a, **k)

    monkeypatch.setattr(cli.git_mirror, "ensure_mirror", _ensure)
    monkeypatch.setattr(cli.package_phase, "real_remote", _remote)
    monkeypatch.setattr(cli.package_phase, "fetch_default_branch", _fetch)

    resolved = cli._resolve_queue(repo, home, ledger, stamp_orphaned=False)

    assert counts == {"mirror": 1, "remote": 1, "fetch": 1}
    assert [c.spec.id for c in resolved.candidates] == ["SY-1"]
    ledger.close()


def test_the_stamping_premise_is_a_required_argument(tmp_path):
    """A default here would decide the premise for whichever caller forgets
    to think about it — so there is no default to fall back on."""
    repo = _repo_with_spec(tmp_path, spec_text=_A_SPEC, dirname="repo-stamp-required")
    home = tmp_path / "home"
    home.mkdir()
    ledger = Ledger(home / "ledger.db")

    # `getattr` with a name built at runtime, not a direct call: a static
    # type checker would catch a missing required keyword argument at the
    # call site, but the whole point of this witness is that the *runtime*
    # enforces it too — there is no default `stamp_orphaned` value for a
    # caller to fall back on.
    attr = "_resolve" + "_queue"
    resolve_queue = getattr(cli, attr)
    with pytest.raises(TypeError):
        resolve_queue(repo, home, ledger)  # no stamp_orphaned given

    ledger.close()


def test_told_to_stamp_it_orphans_an_in_flight_task_and_re_queues_it(tmp_path):
    """Told to stamp, it stamps: a task left in an in-flight state is
    recorded orphaned and re-queues by the ordinary rule (`ORPHANED` is in
    `scheduler.REQUEUE_STATES`)."""
    repo = _repo_with_spec(tmp_path, spec_text=_A_SPEC, dirname="repo-stamp-yes")
    home = tmp_path / "home"
    home.mkdir()
    ledger = Ledger(home / "ledger.db")
    repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
    task_id = _seed_task(
        ledger,
        repo_id,
        spec_id="SY-1",
        state="IMPLEMENTING",
        spec_sha=hashlib.sha256(_A_SPEC.encode()).hexdigest(),
    )

    resolved = cli._resolve_queue(repo, home, ledger, stamp_orphaned=True)

    row = ledger._db.execute(
        "SELECT state FROM tasks WHERE task_id = ?", (task_id,)
    ).fetchone()
    assert row["state"] == "ORPHANED"
    assert task_id in resolved.reconciled.orphaned
    assert len(resolved.candidates) == 1
    assert resolved.candidates[0].task_id == task_id
    ledger.close()


def test_told_not_to_stamp_it_leaves_an_in_flight_task_alone(tmp_path):
    """Told not to stamp, it leaves an in-flight task exactly as it found
    it — the existing behaviour of the attended command, and the reason the
    argument exists rather than a constant."""
    repo = _repo_with_spec(tmp_path, spec_text=_A_SPEC, dirname="repo-stamp-no")
    home = tmp_path / "home"
    home.mkdir()
    ledger = Ledger(home / "ledger.db")
    repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
    task_id = _seed_task(
        ledger,
        repo_id,
        spec_id="SY-1",
        state="IMPLEMENTING",
        spec_sha=hashlib.sha256(_A_SPEC.encode()).hexdigest(),
    )

    resolved = cli._resolve_queue(repo, home, ledger, stamp_orphaned=False)

    row = ledger._db.execute(
        "SELECT state FROM tasks WHERE task_id = ?", (task_id,)
    ).fetchone()
    assert row["state"] == "IMPLEMENTING"
    assert resolved.reconciled.orphaned == []
    assert len(resolved.candidates) == 1
    assert resolved.candidates[0].task_id is None
    ledger.close()


def _source_calls(fn, name, *, keyword=None, value=None, present=False):
    """Whether `fn`'s body contains a call to `name` — and, if a `keyword` is
    given, a literal keyword argument matching `value` (in any matching call).

    `present=True` asks a different question: is the keyword passed *at all*,
    whatever the node. The `value` form matches only an `ast.Constant`, so
    `f(pinned=None)` is seen and `f(pinned=derived)` is not — which inverts
    the usual intent, since a variable is exactly what a regression would
    pass. Use `present` to assert a call site does not route through an
    argument; use `value` to assert which literal it routes with.

    AST over `inspect.getsource`, not a substring search — a comment or a
    docstring merely naming `name` must not satisfy this — and not a call
    into the real function either: this is a structural check that a
    *caller* still routes through the named function, precisely so that
    reverting that routing (and nothing else) makes it false. This file's own
    `test_no_signature_in_the_package_still_takes_a_watch` is the precedent
    for reading source this way rather than importing and calling it."""
    tree = ast.parse(inspect.getsource(fn))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        called = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
        if called != name:
            continue
        if keyword is None:
            return True
        for kw in node.keywords:
            if kw.arg != keyword:
                continue
            if present:
                return True
            if isinstance(kw.value, ast.Constant) and kw.value.value == value:
                return True
    return False


def _queue_calls(name, *, keyword=None, value=None, present=False):
    return _source_calls(
        cli._queue, name, keyword=keyword, value=value, present=present
    )


def test_the_printed_queue_is_unchanged_by_the_extraction(tmp_path, capsys):
    """The attended command prints what it printed before — the candidates,
    the refusals, the reconcile summary, and the two lines that say a slug or
    a policy could not be read — asserted against the current output rather
    than against the fact that output happened. And it prints it by way of
    the extraction, not a second, inline copy of the same sequence — the
    defect a copy would eventually drift into."""
    repo = _repo_with_spec(
        tmp_path,
        spec_text=_A_SPEC,
        dirname="repo-unchanged-output",
        extra_specs={"SY-3.md": "no frontmatter at all\n"},
    )
    home = tmp_path / "home"

    assert cli.main(["--home", str(home), "queue", "--repo", str(repo)]) == 0

    out = capsys.readouterr().out
    assert out == (
        "reconcile: nothing moved\n"
        "queue: 1 candidate(s)\n"
        "  SY-1       priority=3  .saffron/specs/SY-1.md\n"
        "refusals: 1\n"
        "  .saffron/specs/SY-3.md: spec has no YAML frontmatter block\n"
        "note: no GitHub slug could be read from the remote — the "
        "open-pull-request and touches-overlap refusals did not run, so the "
        "refusal list above is incomplete\n"
    )
    assert _queue_calls("_resolve_queue"), (
        "the printed queue must come from `_resolve_queue`, not a second "
        "copy of its sequence"
    )


def test_the_printed_queue_is_unchanged_by_sharing_the_base(tmp_path, capsys):
    """`saffron queue` prints exactly what it printed before — it is the
    caller that gains nothing from sharing the pinned base with `saffron
    batch`, and must lose nothing to it either. `_queue` never has a pinned
    base to offer, so this is the same full derivation, producing the same
    output, byte for byte."""
    # The sharing mechanism exists — `_resolve_queue` now has a `pinned`
    # parameter to *not* use — and `_queue` still never reaches for it.
    #
    # `present=`, not `value=`: the literal form only sees an `ast.Constant`,
    # so it caught the harmless `pinned=None` and missed `pinned=derived`,
    # which is the regression this line is here for. Measured — a `_queue`
    # that derived its own base and passed it down left this assertion green
    # and the output byte-identical.
    assert inspect.signature(cli._resolve_queue).parameters["pinned"].default is None
    assert not _queue_calls("_resolve_queue", keyword="pinned", present=True)

    repo = _repo_with_spec(
        tmp_path,
        spec_text=_A_SPEC,
        dirname="repo-unchanged-by-sharing",
        extra_specs={"SY-3.md": "no frontmatter at all\n"},
    )
    home = tmp_path / "home"

    assert cli.main(["--home", str(home), "queue", "--repo", str(repo)]) == 0

    out = capsys.readouterr().out
    assert out == (
        "reconcile: nothing moved\n"
        "queue: 1 candidate(s)\n"
        "  SY-1       priority=3  .saffron/specs/SY-1.md\n"
        "refusals: 1\n"
        "  .saffron/specs/SY-3.md: spec has no YAML frontmatter block\n"
        "note: no GitHub slug could be read from the remote — the "
        "open-pull-request and touches-overlap refusals did not run, so the "
        "refusal list above is incomplete\n"
    )

    # A real `depends_on` edge, where the stack order (`SA-0142`) admits
    # both specs. This checks that `--stack` truly defaults to `False`.
    parent = _dep_spec("SY-5")
    child = _dep_spec("SY-6", "SY-5")
    stack_default_repo = _repo_with_spec(
        tmp_path,
        spec_text=parent,
        dirname="repo-unchanged-by-sharing-stack-default",
        extra_specs={"SY-6.md": child},
    )
    stack_default_home = tmp_path / "home-stack-default"

    assert (
        cli.main(
            [
                "--home",
                str(stack_default_home),
                "queue",
                "--repo",
                str(stack_default_repo),
            ]
        )
        == 0
    )

    without_stack = capsys.readouterr().out
    assert "queue: 1 candidate(s)" in without_stack
    admitted = without_stack.split("refusals:")[0]
    assert "SY-5" in admitted
    assert "SY-6" not in admitted


def test_queue_stack_prints_the_stack_order(tmp_path, capsys):
    """`saffron queue --stack` prints `build_queue`'s stack order
    (`SA-0142`): SY-1 depends on SY-2, so it runs after SY-2 although its
    own priority is higher. SY-3 depends on SY-9, which no spec here
    declares, and stays refused either way. Without `--stack` the same repo
    admits SY-2 alone and refuses SY-1, since no task recorded it merged."""
    sy2 = _dep_spec("SY-2")
    sy1 = (
        "---\nid: SY-1\ntitle: t\ntype: chore\npriority: 1\n"
        "depends_on:\n  - SY-2\n---\n\n"
        "## Acceptance criteria\n- [ ] it works\n"
    )
    sy3 = _dep_spec("SY-3", "SY-9")
    repo = _repo_with_spec(
        tmp_path,
        spec_text=sy1,
        dirname="repo-queue-stack",
        extra_specs={"SY-2.md": sy2, "SY-3.md": sy3},
    )
    home = tmp_path / "home"

    assert cli.main(["--home", str(home), "queue", "--repo", str(repo), "--stack"]) == 0

    stacked = capsys.readouterr().out
    assert "queue: 2 candidate(s)" in stacked
    ordered = [line for line in stacked.splitlines() if line.startswith("  SY-")]
    assert [line.split()[0] for line in ordered] == ["SY-2", "SY-1"]
    assert any(
        "SY-3.md" in line and "SY-9" in line
        for line in stacked.splitlines()
        if line.startswith("  ")
    )

    assert cli.main(["--home", str(home), "queue", "--repo", str(repo)]) == 0

    plain = capsys.readouterr().out
    assert "queue: 1 candidate(s)" in plain
    plain_candidates = [line for line in plain.splitlines() if line.startswith("  SY-")]
    assert [line.split()[0] for line in plain_candidates] == ["SY-2"]
    assert any(
        "SY-1.md" in line and "SY-2" in line
        for line in plain.splitlines()
        if line.startswith("  ")
    )


def test_queue_stack_prints_each_layers_admission_threshold_and_the_total(
    tmp_path, capsys, monkeypatch
):
    """`saffron queue --stack` ends with an admission block over its own
    stack order (backlog item b-0a08bf, `DESIGN.md` §7.1). A header names
    both shares a stack batch holds back and the spec review cap. One line
    per candidate gives the least `--budget` that admits it. A last line
    gives the `--budget` that also pays the last layer's own spec review.
    SY-4 depends on SY-9, which no spec here declares, and stays refused.
    It adds no admission line. Without `--stack`, and under
    `--stack` with no candidate at all, no admission line is printed."""
    monkeypatch.setattr(spec_review, "SPEC_REVIEW_SESSION_USD", 8.0)
    repo = _stack_admission_repo(tmp_path)
    home = tmp_path / "home"

    assert cli.main(["--home", str(home), "queue", "--repo", str(repo), "--stack"]) == 0

    stacked = capsys.readouterr().out
    block = stacked[stacked.index("admission:") :]
    assert block.splitlines() == [
        "admission: reserve 25% and writer 25% of --budget held back, "
        "spec review $8.00 per candidate, no revision round",
        "  --budget $20.00 admits SY-1 (budget $10.00)",
        "  --budget $64.00 admits SY-2 (budget $14.00)",
        "  --budget $92.00 admits SY-3 (budget $6.00)",
        "  --budget $108.00 runs every candidate and keeps both shares whole",
    ]

    assert cli.main(["--home", str(home), "queue", "--repo", str(repo)]) == 0

    plain = capsys.readouterr().out
    assert "admission" not in plain

    refused_only = _budget_spec("SY-1", 10, depends_on="SY-9")
    lone_repo = _repo_with_spec(
        tmp_path, spec_text=refused_only, dirname="repo-queue-admission-refused"
    )
    lone_home = tmp_path / "home-refused"

    assert (
        cli.main(
            ["--home", str(lone_home), "queue", "--repo", str(lone_repo), "--stack"]
        )
        == 0
    )

    refused_out = capsys.readouterr().out
    assert "queue: 0 candidate(s)" in refused_out
    assert "admission" not in refused_out


def _review_double(candidate, predecessor=None, **_kwargs):
    """A `review` that always routes `run`. It costs
    `spec_review.SPEC_REVIEW_SESSION_USD`, read fresh from the module at
    call time, so a test that patches the constant mid-run sees the
    patched cost."""
    return spec_review.SpecReviewSession(
        text='```json\n{"findings": []}\n```',
        cost_usd=spec_review.SPEC_REVIEW_SESSION_USD,
        error=None,
    )


class _AdmissionRunner:
    """The `runner` double `run_stack_batch` calls once a layer is admitted.
    Records the spec id, then closes one `IMPLEMENT` attempt on the task
    `mint` already opened for it, costing the layer's own `budget_usd`, and
    returns `READY_FOR_REVIEW`."""

    def __init__(self, ledger):
        self._ledger = ledger
        self.started: list[str] = []

    def __call__(self, candidate, predecessor=None):
        self.started.append(candidate.spec.id)
        assert candidate.task_id is not None
        run_id = self._ledger.task_run(candidate.task_id)
        attempt_id = self._ledger.open_attempt(candidate.task_id, phase="IMPLEMENT")
        self._ledger.close_attempt(
            attempt_id,
            session_id="sess",
            subtype="success",
            terminal_reason=None,
            num_turns=1,
            cost_usd_est=candidate.spec.budget_usd,
        )
        return CellOutcome(
            state="READY_FOR_REVIEW",
            task_id=candidate.task_id,
            run_id=run_id,
            task_dir=Path("/tmp/nonexistent-task-dir"),
        )


def _drive_fake_stack_batch(order, budget, home, monkeypatch):
    """`saffron batch --stack --budget {budget}` over `order`, three
    `Candidate`s and no real repo scan. `_resolve_queue` is faked to hand
    back exactly `order`. `cli.run_stack_batch` is replaced by a wrapper.
    The wrapper forwards the order, ledger, budget and readiness check it
    was given, plus the `reserve_usd`/`writer_usd` `_batch` computed, to
    the real `saffron.batch.run_stack_batch`. It substitutes its own
    runner, review and mint, and passes no end review, follow-ups or
    finish. Passes `--partial`, so a budget below the printed total still
    starts what it covers. Returns the started spec ids and the closed
    batch row."""
    real_run_stack_batch = cli.run_stack_batch
    runners: list[_AdmissionRunner] = []

    def _fake_resolve_queue(
        repo, home_arg, ledger, *, stamp_orphaned, pinned=None, stack=False
    ):
        return _fake_batch_resolution(home, repo_id=None, candidates=list(order))

    def _fake_run_stack_batch(
        candidates,
        ledger,
        budget_usd,
        until,
        _runner,
        *,
        readiness_check,
        reserve_usd=0.0,
        writer_usd=0.0,
        **_ignored,
    ):
        repo_id = ledger.upsert_repo(
            "r",
            "https://github.com/o/r.git",
            str(_bare(Path(tempfile.mkdtemp(dir=home.parent)) / "mirror.git")),
            policy_sha=None,
        )
        mint = MintDouble(ledger, repo_id)
        runner = _AdmissionRunner(ledger)
        runners.append(runner)
        return real_run_stack_batch(
            candidates,
            ledger,
            budget_usd,
            until,
            runner,
            readiness_check=readiness_check,
            reserve_usd=reserve_usd,
            writer_usd=writer_usd,
            review=_review_double,
            mint=mint,
        )

    with monkeypatch.context() as m:
        _readiness_passes(m, home.parent)
        m.setattr(cli, "_resolve_queue", _fake_resolve_queue)
        m.setattr(cli, "run_stack_batch", _fake_run_stack_batch)
        repo_dir = home.parent / f"{home.name}-repo"
        repo_dir.mkdir(parents=True, exist_ok=True)
        exit_code = cli.main(
            [
                "--home",
                str(home),
                "batch",
                "--repo",
                str(repo_dir),
                "--stack",
                "--partial",
                "--budget",
                str(budget),
            ]
        )

    ledger = Ledger(home / "ledger.db")
    row = ledger._db.execute(
        "SELECT status FROM batches ORDER BY batch_id DESC LIMIT 1"
    ).fetchone()
    spend = ledger.batch_spend(ledger.latest_batch_id())
    ledger.close()
    started = runners[0].started if runners else []
    return exit_code, started, row["status"], spend


_ADMISSION_LINE = re.compile(r"--budget \$(?P<amount>[0-9.]+) admits (?P<id>\S+)")
_TOTAL_LINE = re.compile(r"--budget \$(?P<amount>[0-9.]+) runs every candidate")


def _parse_admission_block(tmp_path, capsys, dirname):
    """Runs `saffron queue --stack` over `_stack_admission_repo` and parses
    the printed block's own header line, its four amounts (SY-1's, SY-2's
    and SY-3's thresholds, in order, and the total). None of this is
    hand-computed. A patched share or cap changes what the amounts read
    back. The header is asserted against the same two share constants and
    the review cap, so a header that stops reading them is caught here."""
    repo = _stack_admission_repo(tmp_path, dirname=dirname)
    home = tmp_path / f"{dirname}-home"
    # A prior `batch --stack` call leaves its own block in the buffer.
    # Drop it before reading this one.
    capsys.readouterr()
    assert cli.main(["--home", str(home), "queue", "--repo", str(repo), "--stack"]) == 0
    out = capsys.readouterr().out
    block = out[out.index("admission:") :]
    lines = block.splitlines()
    reserve_usd, writer_usd = cli._stack_admission_shares(1.0)
    expected_header = (
        f"admission: reserve {reserve_usd:.0%} and writer {writer_usd:.0%} "
        f"of --budget held back, spec review "
        f"${spec_review.SPEC_REVIEW_SESSION_USD:.2f} per candidate, "
        "no revision round"
    )
    assert lines[0] == expected_header
    thresholds = [_matched_amount(_ADMISSION_LINE, line) for line in lines[1:4]]
    total = _matched_amount(_TOTAL_LINE, lines[4])
    return thresholds, total


def _matched_amount(pattern: re.Pattern[str], line: str) -> float:
    """`pattern`'s own `amount` group in `line`, as a `float`. A `None`
    match here is this test's own fixture wrong, not a case to tolerate."""
    match = pattern.search(line)
    assert match is not None, f"{pattern.pattern!r} did not match {line!r}"
    return float(match["amount"])


def test_each_stack_layers_threshold_agrees_with_what_run_stack_batch_admits(
    tmp_path, monkeypatch, capsys
):
    """Each printed threshold is the least `--budget` at which `saffron
    batch --stack` starts that layer. A cent above it starts every layer up
    to and including it. A cent below it stops `BUDGET` before it. At the
    printed total the batch drains every layer, and `ledger.batch_spend`
    equals `--budget` less both shares `_batch` passed. Driven under the
    real shares and spec review cap, then again with all three patched, so
    a copied constant fails either run."""
    monkeypatch.setattr(spec_review, "SPEC_REVIEW_SESSION_USD", 8.0)
    thresholds, total = _parse_admission_block(
        tmp_path, capsys, dirname="repo-admission-real"
    )
    assert thresholds == [20.0, 64.0, 92.0]
    assert total == 108.0

    _order = _fe3488_order

    def _run_case(case_label, thresholds, total):
        spec_ids = ["SY-1", "SY-2", "SY-3"]
        for k, threshold in enumerate(thresholds, start=1):
            home_at = tmp_path / f"home-{case_label}-at-{k}"
            _, started_at, _, _ = _drive_fake_stack_batch(
                _order(), threshold, home_at, monkeypatch
            )
            assert started_at[:k] == spec_ids[:k]

            home_above = tmp_path / f"home-{case_label}-above-{k}"
            _, started_above, status_above, _ = _drive_fake_stack_batch(
                _order(), round(threshold + 0.01, 2), home_above, monkeypatch
            )
            assert started_above == spec_ids[:k]

            home_below = tmp_path / f"home-{case_label}-below-{k}"
            _, started_below, status_below, _ = _drive_fake_stack_batch(
                _order(), round(threshold - 0.01, 2), home_below, monkeypatch
            )
            assert started_below == spec_ids[: k - 1]
            assert status_below == "BUDGET"

        home_total = tmp_path / f"home-{case_label}-total"
        _, started_total, status_total, spend_total = _drive_fake_stack_batch(
            _order(), total, home_total, monkeypatch
        )
        assert started_total == spec_ids
        assert status_total == "DRAINED"
        reserve_usd, writer_usd = cli._stack_admission_shares(total)
        assert abs(spend_total - (total - reserve_usd - writer_usd)) < 0.005

    _run_case("real", thresholds, total)

    with monkeypatch.context() as m:
        m.setattr(end_review, "RESERVE_SHARE", 0.375)
        m.setattr(follow_up, "WRITER_SHARE", 0.375)
        m.setattr(spec_review, "SPEC_REVIEW_SESSION_USD", 3.0)

        patched_thresholds, patched_total = _parse_admission_block(
            tmp_path, capsys, dirname="repo-admission-patched"
        )
        assert patched_thresholds == [40.0, 108.0, 144.0]
        assert patched_total == 156.0

        _run_case("patched", patched_thresholds, patched_total)

    # Shares that leave a remainder, so the round-up to the cent decides.
    with monkeypatch.context() as m:
        m.setattr(end_review, "RESERVE_SHARE", 0.2)
        m.setattr(follow_up, "WRITER_SHARE", 0.2)

        uneven_thresholds, uneven_total = _parse_admission_block(
            tmp_path, capsys, dirname="repo-admission-uneven"
        )
        assert uneven_thresholds == [16.67, 53.34, 76.67]
        assert uneven_total == 90.0

        _run_case("uneven", uneven_thresholds, uneven_total)

    assert cli._ceil_cents(0.07 / 0.5) == 0.14


def test_a_sibling_threshold_is_the_least_budget_every_larger_one_admits(
    tmp_path, monkeypatch, capsys
):
    """Three siblings: `SY-3`'s printed threshold starts it, and so does
    every larger budget tried. A cent below starts the other two and passes
    `SY-3` over. $60 starts `SY-3` too, by passing over `SY-2`, so a lower
    budget can admit a layer the line does not price (b-d1c277)."""
    monkeypatch.setattr(spec_review, "SPEC_REVIEW_SESSION_USD", 8.0)

    def _sibling(i, budget_usd):
        return Candidate(
            path=Path(f"SY-{i}.md"),
            spec=intake.Spec(
                id=f"SY-{i}", title="t", type="chore", budget_usd=budget_usd
            ),
            spec_sha=str(i) * 64,
            task_id=None,
        )

    def _order():
        return [_sibling(1, 10.0), _sibling(2, 50.0), _sibling(3, 5.0)]

    cli._print_stack_admission(_order())
    lines = capsys.readouterr().out.splitlines()
    thresholds = [
        float(line.split()[1].lstrip("$")) for line in lines if " admits SY-" in line
    ]
    assert thresholds == [20.0, 136.0, 162.0]

    def _started(budget):
        _, started, _, _ = _drive_fake_stack_batch(
            _order(), budget, tmp_path / f"home-{budget}", monkeypatch
        )
        return started

    for budget in (162.0, 162.01, 200.0, 400.0):
        assert "SY-3" in _started(budget)
    assert _started(161.99) == ["SY-1", "SY-2"]
    assert _started(60.0) == ["SY-1", "SY-3"]


def _fe3488_order():
    """`SY-1` at $10, `SY-2` at $14 on `SY-1`, `SY-3` at $6 on `SY-2`.
    Thresholds $20/$64/$92, total $108 under the real shares and cap,
    the same figures `_stack_admission_repo` pins (b-fe3488)."""
    return [
        Candidate(
            path=Path("SY-1.md"),
            spec=intake.Spec(id="SY-1", title="t", type="chore", budget_usd=10.0),
            spec_sha="a" * 64,
            task_id=None,
        ),
        Candidate(
            path=Path("SY-2.md"),
            spec=intake.Spec(
                id="SY-2",
                title="t",
                type="chore",
                budget_usd=14.0,
                depends_on=["SY-1"],
            ),
            spec_sha="b" * 64,
            task_id=None,
        ),
        Candidate(
            path=Path("SY-3.md"),
            spec=intake.Spec(
                id="SY-3",
                title="t",
                type="chore",
                budget_usd=6.0,
                depends_on=["SY-2"],
            ),
            spec_sha="c" * 64,
            task_id=None,
        ),
    ]


def _drive_stack_admission_batch(
    order, budget, home, monkeypatch, capsys, *, partial=False, corpse=False
):
    """`saffron batch --stack --budget {budget}` over `order`, instrumented
    for the refusal witnesses: like `_drive_fake_stack_batch`, but also
    spies `cli.write_stack_view` and `cli.orphan_rows`, and can ask for a
    stamped corpse via `ReconcileResult(orphaned=[1])`. Returns a
    `SimpleNamespace` holding the exit code, the stdout, each spy's call
    count and the started spec ids. It also holds the `batches` row
    count, the closed row's `status` (`None` with no row), every stop line
    and every `batch: refused` line. A missing `batches` row is no error."""
    real_run_stack_batch = cli.run_stack_batch
    real_write_stack_view = cli.write_stack_view
    real_orphan_rows = cli.orphan_rows
    runners: list[_AdmissionRunner] = []
    write_stack_view_calls: list[tuple] = []
    orphan_rows_calls: list[tuple] = []

    def _fake_resolve_queue(
        repo, home_arg, ledger, *, stamp_orphaned, pinned=None, stack=False
    ):
        reconciled = ReconcileResult(orphaned=[1]) if corpse else ReconcileResult()
        return replace(
            _fake_batch_resolution(home, repo_id=1, candidates=list(order)),
            reconciled=reconciled,
        )

    def _fake_run_stack_batch(
        candidates,
        ledger,
        budget_usd,
        until,
        _runner,
        *,
        readiness_check,
        reserve_usd=0.0,
        writer_usd=0.0,
        **_ignored,
    ):
        repo_id = ledger.upsert_repo(
            "r",
            "https://github.com/o/r.git",
            str(_bare(Path(tempfile.mkdtemp(dir=home.parent)) / "mirror.git")),
            policy_sha=None,
        )
        mint = MintDouble(ledger, repo_id)
        runner = _AdmissionRunner(ledger)
        runners.append(runner)
        return real_run_stack_batch(
            candidates,
            ledger,
            budget_usd,
            until,
            runner,
            readiness_check=readiness_check,
            reserve_usd=reserve_usd,
            writer_usd=writer_usd,
            review=_review_double,
            mint=mint,
        )

    def _spy_write_stack_view(*a, **k):
        write_stack_view_calls.append((a, k))
        return real_write_stack_view(*a, **k)

    def _spy_orphan_rows(*a, **k):
        orphan_rows_calls.append((a, k))
        return real_orphan_rows(*a, **k)

    with monkeypatch.context() as m:
        _readiness_passes(m, home.parent)
        m.setattr(cli, "_resolve_queue", _fake_resolve_queue)
        m.setattr(cli, "run_stack_batch", _fake_run_stack_batch)
        m.setattr(cli, "write_stack_view", _spy_write_stack_view)
        m.setattr(cli, "orphan_rows", _spy_orphan_rows)
        m.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")
        repo_dir = home.parent / f"{home.name}-repo"
        repo_dir.mkdir(parents=True, exist_ok=True)
        argv = [
            "--home",
            str(home),
            "batch",
            "--repo",
            str(repo_dir),
            "--stack",
        ]
        # `None` gives no `--budget`, so the parser's default is the budget.
        if budget is not None:
            argv += ["--budget", str(budget)]
        if partial:
            argv.append("--partial")
        exit_code = cli.main(argv)
        stdout = capsys.readouterr().out

    ledger = Ledger(home / "ledger.db")
    row = ledger._db.execute(
        "SELECT status FROM batches ORDER BY batch_id DESC LIMIT 1"
    ).fetchone()
    batch_row_count = ledger._db.execute(
        "SELECT COUNT(*) AS n FROM batches"
    ).fetchone()["n"]
    ledger.close()
    started = runners[0].started if runners else []
    stop_lines = [
        line
        for line in stdout.splitlines()
        if line.startswith(tuple(f"batch: {r}" for r in typing.get_args(StopReason)))
    ]
    refusal_lines = [
        line for line in stdout.splitlines() if line.startswith("batch: refused")
    ]
    return SimpleNamespace(
        exit_code=exit_code,
        stdout=stdout,
        write_stack_view_calls=len(write_stack_view_calls),
        orphan_rows_calls=len(orphan_rows_calls),
        started=started,
        batch_row_count=batch_row_count,
        status=row["status"] if row is not None else None,
        stop_lines=stop_lines,
        refusal_lines=refusal_lines,
    )


def test_a_stack_batch_prints_the_admission_block_saffron_queue_prints(
    tmp_path, monkeypatch, capsys
):
    """`saffron batch --stack` prints `_print_stack_admission`'s block for
    the order it hands `run_stack_batch`, below `_print_batch_plan`'s own
    `refusals:` line. It matches `saffron queue --stack`'s own block at
    the printed total, below it with `--partial`, and below it when the
    batch is refused. It matches again under patched shares and a
    patched spec review cap. An empty order and a plain `saffron batch`
    print none."""
    monkeypatch.setattr(spec_review, "SPEC_REVIEW_SESSION_USD", 8.0)

    def _block_from(home, budget, *, partial):
        result = _drive_stack_admission_batch(
            _fe3488_order(), budget, home, monkeypatch, capsys, partial=partial
        )
        out = result.stdout
        start = out.index("admission:")
        plan_index = out.index("refusals:")
        assert plan_index < start
        return out[start:].splitlines()[:5], result

    def _queue_block(dirname):
        capsys.readouterr()
        repo = _stack_admission_repo(tmp_path, dirname=dirname)
        qhome = tmp_path / f"{dirname}-home"
        assert (
            cli.main(["--home", str(qhome), "queue", "--repo", str(repo), "--stack"])
            == 0
        )
        out = capsys.readouterr().out
        return out[out.index("admission:") :].splitlines()[:5]

    expected = _queue_block("fe3488-queue-at-total")

    at_total, at_result = _block_from(
        tmp_path / "home-fe3488-total", 108.0, partial=False
    )
    assert at_total == expected
    assert at_result.exit_code == 0

    below_partial, below_result = _block_from(
        tmp_path / "home-fe3488-partial", 91.99, partial=True
    )
    assert below_partial == expected
    assert below_result.exit_code == 0

    below_refused, refused_result = _block_from(
        tmp_path / "home-fe3488-refused", 107.99, partial=False
    )
    assert below_refused == expected
    assert refused_result.exit_code == 2
    assert refused_result.refusal_lines

    with monkeypatch.context() as m:
        m.setattr(end_review, "RESERVE_SHARE", 0.375)
        m.setattr(follow_up, "WRITER_SHARE", 0.375)
        m.setattr(spec_review, "SPEC_REVIEW_SESSION_USD", 3.0)
        patched_expected = _queue_block("fe3488-queue-patched")
        patched_block, patched_result = _block_from(
            tmp_path / "home-fe3488-patched", 156.0, partial=False
        )
        assert patched_block == patched_expected
        assert patched_result.exit_code == 0

    capsys.readouterr()
    assert cli._print_stack_admission([]) == 0.0
    assert capsys.readouterr().out == ""

    def _fake_run_batch(candidates, ledger, budget_usd, until, runner, **kwargs):
        return "DRAINED"

    with monkeypatch.context() as m:
        _readiness_passes(m, tmp_path)
        m.setattr(
            cli,
            "_resolve_queue",
            lambda *a, **k: _fake_batch_resolution(
                tmp_path, repo_id=None, candidates=_fe3488_order()
            ),
        )
        m.setattr(cli, "run_batch", _fake_run_batch)
        m.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")
        home_plain = tmp_path / "home-fe3488-plain"
        assert cli.main(["--home", str(home_plain), "batch"]) == 0
    plain_out = capsys.readouterr().out
    assert "admission" not in plain_out


def test_a_stack_batch_below_its_total_is_refused_before_any_batch_row(
    tmp_path, monkeypatch, capsys
):
    """A `--budget` strictly below the printed total, with no `--partial`,
    refuses the batch: one `batch: refused` line naming the total and the
    budget, exit 2, no `batches` row, no layer, no stop line and no
    stack view. The page is still rewritten for a stamped corpse, since
    reconcile already ran. At the total the batch is admitted: one page
    rewrite, one `batches` row, every layer started, `batch: DRAINED` and
    one stack view."""
    monkeypatch.setattr(spec_review, "SPEC_REVIEW_SESSION_USD", 8.0)
    order = _fe3488_order()

    with_corpse = _drive_stack_admission_batch(
        order,
        107.99,
        tmp_path / "home-fe3488-corpse",
        monkeypatch,
        capsys,
        corpse=True,
    )
    assert with_corpse.exit_code == 2
    assert len(with_corpse.refusal_lines) == 1
    refusal = with_corpse.refusal_lines[0]
    assert refusal.startswith("batch: refused")
    assert "$107.99" in refusal
    assert "$108.00" in refusal
    assert "--partial" in refusal
    assert with_corpse.started == []
    assert with_corpse.batch_row_count == 0
    assert with_corpse.status is None
    assert with_corpse.stop_lines == []
    assert with_corpse.write_stack_view_calls == 0
    assert with_corpse.orphan_rows_calls == 1

    no_corpse_default = _drive_stack_admission_batch(
        order, None, tmp_path / "home-fe3488-default", monkeypatch, capsys
    )
    assert no_corpse_default.exit_code == 2
    assert "$50.00" in no_corpse_default.refusal_lines[0]
    assert "$108.00" in no_corpse_default.refusal_lines[0]
    assert no_corpse_default.orphan_rows_calls == 0
    assert no_corpse_default.batch_row_count == 0

    no_corpse_subcent = _drive_stack_admission_batch(
        order, 107.999, tmp_path / "home-fe3488-subcent", monkeypatch, capsys
    )
    assert no_corpse_subcent.exit_code == 2
    refusal_subcent = no_corpse_subcent.refusal_lines[0]
    assert "$107.999" in refusal_subcent
    assert "$108.00" in refusal_subcent

    # Past six significant digits too: never rounded.
    many_digits = _drive_stack_admission_batch(
        order, 100.1234, tmp_path / "home-fe3488-digits", monkeypatch, capsys
    )
    assert "$100.1234 " in many_digits.refusal_lines[0]
    assert no_corpse_subcent.orphan_rows_calls == 0
    assert no_corpse_subcent.batch_row_count == 0

    at_total = _drive_stack_admission_batch(
        order,
        108.0,
        tmp_path / "home-fe3488-at-total",
        monkeypatch,
        capsys,
        corpse=True,
    )
    assert at_total.exit_code == 0
    assert at_total.refusal_lines == []
    assert at_total.orphan_rows_calls == 1
    assert at_total.batch_row_count == 1
    assert at_total.started == ["SY-1", "SY-2", "SY-3"]
    assert at_total.stop_lines == ["batch: DRAINED"]
    assert at_total.write_stack_view_calls == 1


def test_partial_runs_a_stack_order_below_its_total(tmp_path, monkeypatch, capsys):
    """`--partial` starts the order at a budget below the total, as a
    stack batch did before this change. It admits what the budget covers
    and passes the rest over. At the total no flag is needed."""
    monkeypatch.setattr(spec_review, "SPEC_REVIEW_SESSION_USD", 8.0)
    order = _fe3488_order()

    below = _drive_stack_admission_batch(
        order,
        91.99,
        tmp_path / "home-fe3488-partial-below",
        monkeypatch,
        capsys,
        partial=True,
    )
    assert below.exit_code == 0
    assert below.refusal_lines == []
    assert below.started == ["SY-1", "SY-2"]
    assert below.stop_lines == ["batch: BUDGET"]

    at_total = _drive_stack_admission_batch(
        order, 108.0, tmp_path / "home-fe3488-partial-at-total", monkeypatch, capsys
    )
    assert at_total.exit_code == 0
    assert at_total.started == ["SY-1", "SY-2", "SY-3"]
    assert at_total.stop_lines == ["batch: DRAINED"]


def test_partial_without_stack_is_refused_before_readiness(
    tmp_path, monkeypatch, capsys
):
    """`saffron batch --partial` without `--stack` exits 2 at parse time,
    naming both flags, before any readiness probe or ledger row. The same
    double sees `saffron batch --stack --partial` reach readiness and
    open the ledger."""
    readiness_calls: list[tuple] = []
    monkeypatch.setattr(
        cli.preflight,
        "check_readiness",
        lambda *a, **k: (
            readiness_calls.append((a, k))
            or preflight.Readiness(False, "auth", "token invalid")
        ),
    )

    home = tmp_path / "home-no-stack"
    with pytest.raises(SystemExit) as exited:
        main(["--home", str(home), "batch", "--partial"])

    assert exited.value.code == 2
    error_line = capsys.readouterr().err.strip().splitlines()[-1]
    assert "error:" in error_line
    assert "--partial" in error_line
    assert "--stack" in error_line
    assert readiness_calls == []
    assert not (home / "ledger.db").exists()

    home_with_stack = tmp_path / "home-with-stack"
    assert main(["--home", str(home_with_stack), "batch", "--stack", "--partial"]) == 2

    assert len(readiness_calls) == 1
    assert (home_with_stack / "ledger.db").exists()


def test_looking_at_the_queue_still_never_stamps_a_corpse(tmp_path):
    """The existing guarantee, re-asserted at the level where it could
    regress: the extraction is what put a stamping switch within reach of
    this path for the first time, and `queue` must still never flip it —
    which means passing `stamp_orphaned=False` at the call site, not relying
    on a default that does not exist."""
    repo = _repo_with_spec(
        tmp_path, spec_text=_A_SPEC, dirname="repo-queue-never-stamps"
    )
    home = tmp_path / "home"
    home.mkdir()
    ledger = Ledger(home / "ledger.db")
    repo_id = _seed_repo(tmp_path, ledger, package.real_remote(repo))
    task_id = _seed_task(ledger, repo_id, spec_id="SY-1", state="IMPLEMENTING")
    ledger.close()

    assert cli.main(["--home", str(home), "queue", "--repo", str(repo)]) == 0

    assert _task_state(home, task_id) == "IMPLEMENTING"
    assert _queue_calls("_resolve_queue", keyword="stamp_orphaned", value=False), (
        "`saffron queue` must pass `stamp_orphaned=False` explicitly — the "
        "switch the extraction put within `_queue`'s reach"
    )


def test_the_plan_checkpoint_still_rejects_what_the_refusal_could_not_decide(
    tmp_path,
):
    """`SA-0023`'s fifth acceptance criterion: the plan checkpoint's own
    protected-path rejection stays exactly as it is, and it is still the
    backstop for the case `protected_touch_refusal` deliberately leaves
    undecided (its own `ponytail:`) — a `protected` entry that is itself a
    glob. `.saffron/**` is this repo's own such entry."""
    from saffron.agents.artifacts import PlanRejected, validate_plan
    from saffron.scheduler import protected_touch_refusal

    touches = [".saffron/**"]
    protected = [".saffron/**"]

    # The refusal cannot decide a glob against a glob — this is the gap the
    # plan checkpoint exists to close.
    assert protected_touch_refusal(touches, protected, []) is None

    raw = (
        "<output>"
        + json.dumps(
            {
                "understanding": "u",
                "approach": "a",
                "files_to_change": [".saffron/policy.yaml"],
                "test_strategy": "t",
                "risks": [],
                "blocking_questions": [],
                "estimated_lines": 5,
                "estimated_test_lines": 0,
            }
        )
        + "</output>"
    )

    with pytest.raises(PlanRejected, match="protected"):
        validate_plan(
            raw, touches=touches, forbidden=[], protected=protected, spec_type="docs"
        )


def test_an_orphan_only_resolution_names_the_rows_it_stamped(capsys):
    """`orphaned` counted toward "something moved" — suppressing the "nothing
    moved" line — while having no bucket of its own, so a resolution that only
    orphaned printed nothing whatsoever. `ReconcileResult`'s own docstring
    promises "task ids, not bare counts, so an operator can trace exactly
    which row moved and why", and this was the one bucket that did not.

    `saffron queue` never orphans, so the only caller that reaches this line
    is the unattended night — the one with nobody watching it happen."""
    cli._print_reconcile_summary(ReconcileResult(orphaned=[7, 9]))

    printed = capsys.readouterr().out
    assert "reconcile: task 7 → ORPHANED" in printed
    assert "reconcile: task 9 → ORPHANED" in printed
    assert "nothing moved" not in printed


def test_a_moved_head_is_named_with_both_shas(capsys):
    """Item 97: the line names the task and both commits, so an operator can
    `git log packaged..head` the commits no gate judged — and it is not
    followed by "nothing moved", which would read as nothing to look at."""
    cli._print_reconcile_summary(
        ReconcileResult(head_moved=[HeadMoved(7, "a" * 40, "b" * 40)])
    )

    printed = capsys.readouterr().out
    assert "reconcile: task 7" in printed
    assert "aaaaaaaaaaaa..bbbbbbbbbbbb" in printed
    assert "nothing moved" not in printed


def test_a_regated_head_prints_its_new_failures_in_place_of_no_gate_judged(capsys):
    """Item 97: a head-moved line whose task and head match a re-gate ends
    with that re-gate's count instead of "no gate judged that tree". A
    re-gate with no matching head-moved line prints a line of its own. A
    match is never by head alone: that would put task 10's count on task
    7's line, since the two share a head."""
    from saffron.reconcile import Regated

    cli._print_reconcile_summary(
        ReconcileResult(
            head_moved=[
                HeadMoved(7, "a" * 40, "b" * 40),
                HeadMoved(8, "a" * 40, "c" * 40),
                HeadMoved(9, "a" * 40, "d" * 40),
            ],
            regated=[
                Regated(7, "b" * 40, 2),
                Regated(8, "c" * 40, 0),
                Regated(9, "f" * 40, 1),
                Regated(10, "b" * 40, 3),
            ],
        )
    )

    lines = sorted(
        line for line in capsys.readouterr().out.splitlines() if line.strip()
    )
    assert lines == sorted(
        [
            "reconcile: task 7's pull request head differs from what PACKAGE "
            "pushed (aaaaaaaaaaaa..bbbbbbbbbbbb); re-gated, new failures: 2",
            "reconcile: task 8's pull request head differs from what PACKAGE "
            "pushed (aaaaaaaaaaaa..cccccccccccc); re-gated, no new failures",
            "reconcile: task 9's pull request head differs from what PACKAGE "
            "pushed (aaaaaaaaaaaa..dddddddddddd); no gate judged that tree",
            "reconcile: task 9's pull request head ffffffffffff re-gated, "
            "new failures: 1",
            "reconcile: task 10's pull request head bbbbbbbbbbbb re-gated, "
            "new failures: 3",
        ]
    )

    cli._print_reconcile_summary(ReconcileResult(regated=[Regated(1, "e" * 40, 0)]))
    printed = capsys.readouterr().out
    assert printed == (
        "reconcile: task 1's pull request head eeeeeeeeeeee re-gated, no new failures\n"
    )


def test_a_resolution_that_changed_nothing_still_says_so(capsys):
    """The other half: silence must not read as "there was nothing to ask
    about"."""
    cli._print_reconcile_summary(ReconcileResult())

    assert "reconcile: nothing moved" in capsys.readouterr().out


def _readiness_passes(monkeypatch, tmp_path):
    """Readiness now runs *before* the scan (§4.4 step 1 ahead of step 4), so
    a test that fakes `_resolve_queue` and not this one never reaches the
    scan at all.

    Carries real-shaped `mirror`/`url`/`base_sha` dummy values, not the bare
    `ok=True` this once was: `_batch` now reads and shares them with
    `_resolve_queue`, and a passing `Readiness` with none set is not a shape
    `check_readiness` itself ever returns. The mirror is a real bare
    repository, so a command that mints a task can append to it."""
    monkeypatch.setattr(
        cli.preflight,
        "check_readiness",
        lambda *a, **k: preflight.Readiness(
            True,
            mirror=_bare(tmp_path / "pinned-mirror.git"),
            url="https://github.com/o/r.git",
            base_sha="a" * 40,
        ),
    )


def _fake_batch_resolution(tmp_path, *, repo_id=None, candidates=None):
    """The empty-queue `QueueResolution` every `saffron batch` witness below
    needs when it fakes `_resolve_queue` out entirely — real fields, no real
    scan, so `run_batch` (real or faked in turn) has something to iterate
    over that is never more than the caller asked for."""
    return cli.QueueResolution(
        repo_id=repo_id,
        mirror=tmp_path / "m.git",
        base_sha="a" * 40,
        repo_slug=None,
        exported=tmp_path,
        candidates=candidates or [],
        refusals=[],
        reconciled=cli.ReconcileResult(),
        gh_failures=[],
        policy_unread=[],
    )


_REAL_CHECK_READINESS = preflight.check_readiness


def _real_readiness_with_a_valid_token(repo, mirror_path, *, scratch, home, token):
    """The real `check_readiness`, bound before any patch, with a
    `validate_token` that never reaches the network."""
    return _REAL_CHECK_READINESS(
        repo,
        mirror_path,
        scratch=scratch,
        home=home,
        token=token,
        validate_token=lambda _t: preflight.TokenCheck(preflight.TokenVerdict.VALID),
    )


def _tasks_and_latest_batch_status(home):
    ledger = Ledger(home / "ledger.db")
    tasks = ledger._db.execute("SELECT COUNT(*) AS n FROM tasks").fetchone()["n"]
    status = ledger._db.execute(
        "SELECT status FROM batches ORDER BY batch_id DESC LIMIT 1"
    ).fetchone()["status"]
    ledger.close()
    return tasks, status


def test_a_batch_whose_store_lacks_the_proxy_is_refused_and_mints_no_task_row(
    tmp_path, monkeypatch, capsys
):
    """Batch 23's own failure: a store missing the proxy image, reproduced
    on both batch forms. The queue holds one spec, whose review and task
    are stubbed to raise `CellRuntimeError` after minting a row, as the
    real ones did. Readiness refuses first, so neither stub runs: each
    form exits 2, closes `INFRASTRUCTURE`, prints the build command, and
    leaves no `tasks` row behind."""
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "tok")
    monkeypatch.setattr(
        cli.preflight, "check_readiness", _real_readiness_with_a_valid_token
    )
    _stub_prepare(monkeypatch, exported=tmp_path / "exported")
    monkeypatch.setattr(cli.preflight, "disk_headroom_ok", lambda home: True)
    monkeypatch.setattr(runtime, "_selected", apple.DIALECT)

    def _fake_call(argv, timeout_s):
        tag = argv[-1]
        if tag == proxy.PROXY_TAG:
            return runtime.Completed(1, "", f"Error: image not found: {tag}\n")
        return runtime.Completed(0, '{"ok": true}', "")

    monkeypatch.setattr(runtime, "_call", _fake_call)

    candidate = Candidate(
        path=Path("SY-1.md"),
        spec=intake.Spec(id="SY-1", title="t", type="chore"),
        spec_sha="s" * 64,
        task_id=None,
    )
    monkeypatch.setattr(
        cli,
        "_resolve_queue",
        lambda *a, **k: _fake_batch_resolution(tmp_path, candidates=[candidate]),
    )
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")

    def _raise_stack_review(**_kwargs):
        def _review(candidate, pred, **_kw):
            raise runtime.CellRuntimeError("the proxy could not be started")

        return _review

    monkeypatch.setattr(cli, "_stack_review", _raise_stack_review)

    home_stack = tmp_path / "home-stack"
    out = main(["--home", str(home_stack), "batch", "--stack", "--repo", str(tmp_path)])
    printed = capsys.readouterr().out
    assert out == 2
    assert _tasks_and_latest_batch_status(home_stack) == (0, "INFRASTRUCTURE")
    assert f"build -t {proxy.PROXY_TAG}" in printed

    def _mint_then_raise(spec, spec_sha, *, base, repo, ledger, out_dir, **_kw):
        rid = ledger.upsert_repo(repo.name, base.url, str(base.mirror), policy_sha=None)
        run_id = ledger.create_run(rid, base.base_sha)
        ledger.create_task(run_id, spec.id, spec_sha, f"saffron/{spec.id}")
        raise runtime.CellRuntimeError("the proxy could not be started")

    monkeypatch.setattr(cli, "run_task", _mint_then_raise)

    home_plain = tmp_path / "home-plain"
    out = main(["--home", str(home_plain), "batch", "--repo", str(tmp_path)])
    printed = capsys.readouterr().out
    assert out == 2
    assert _tasks_and_latest_batch_status(home_plain) == (0, "INFRASTRUCTURE")
    assert f"build -t {proxy.PROXY_TAG}" in printed


def test_saffron_batch_exits_2_and_names_the_package_command_when_package_raised(
    tmp_path, monkeypatch, capsys
):
    """Unlike the proxy-image failure above, readiness here passes.
    `cli.run_task` mints a task row, then raises a `CellRuntimeError`
    `mark_raised_in_package` marks. That is the same mark `run_task` itself
    sets on a raise escaping its own PACKAGE call on a `READY_FOR_REVIEW`
    cell. `saffron batch` exits 2, prints `saffron package SY-1`, and the
    batch row closes `INFRASTRUCTURE` (`b-066901`)."""
    # Imported here, not at module scope, as the comment in this test explains:
    # test_task.py::test_a_raise_that_escapes_run_task_from_package_is_marked_and_kept
    from saffron.task import mark_raised_in_package

    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "tok")
    _readiness_passes(monkeypatch, tmp_path)

    candidate = Candidate(
        path=Path("SY-1.md"),
        spec=intake.Spec(id="SY-1", title="t", type="chore"),
        spec_sha="s" * 64,
        task_id=None,
    )
    monkeypatch.setattr(
        cli,
        "_resolve_queue",
        lambda *a, **k: _fake_batch_resolution(tmp_path, candidates=[candidate]),
    )

    def _mint_then_raise_marked(spec, spec_sha, *, base, repo, ledger, out_dir, **_kw):
        rid = ledger.upsert_repo(repo.name, base.url, str(base.mirror), policy_sha=None)
        run_id = ledger.create_run(rid, base.base_sha)
        ledger.create_task(run_id, spec.id, spec_sha, f"saffron/{spec.id}")
        exc = runtime.CellRuntimeError("the proxy could not be started")
        mark_raised_in_package(exc)
        raise exc

    monkeypatch.setattr(cli, "run_task", _mint_then_raise_marked)

    home = tmp_path / "home"
    out = main(["--home", str(home), "batch", "--repo", str(tmp_path)])
    printed = capsys.readouterr().out

    assert out == 2
    assert "saffron package SY-1" in printed
    assert _tasks_and_latest_batch_status(home) == (1, "INFRASTRUCTURE")


def test_saffron_batch_runs_a_night_with_the_defaults_4_2_1_fixes(
    tmp_path, monkeypatch
):
    """The command runs a night against one repo, resolving its queue
    through `_resolve_queue` — the function `SA-0051` extracted — and
    handing it to `run_batch`. Its two defaults are the ones §4.2.1 fixes:
    `--repo` defaults to the working directory, matching the attended
    `saffron cell` beside it, and `--budget` defaults to 50, sized against
    the queue rather than against capacity."""
    home = tmp_path / "home"
    monkeypatch.chdir(tmp_path)

    captured: dict = {}

    def _fake_resolve_queue(
        repo, home_arg, ledger, *, stamp_orphaned, pinned=None, stack=False
    ):
        captured["repo"] = repo
        return _fake_batch_resolution(tmp_path)

    def _fake_run_batch(candidates, ledger, budget_usd, until, runner, **kwargs):
        captured["candidates"] = candidates
        captured["budget_usd"] = budget_usd
        captured["until"] = until
        return "DRAINED"

    _readiness_passes(monkeypatch, tmp_path)
    monkeypatch.setattr(cli, "_resolve_queue", _fake_resolve_queue)
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")
    monkeypatch.setattr(cli, "run_batch", _fake_run_batch)

    assert main(["--home", str(home), "batch"]) == 0

    assert captured["repo"] == tmp_path.resolve()
    assert captured["budget_usd"] == 50.0
    assert captured["until"] is None


def test_the_batch_scan_asks_for_the_stamping_the_attended_one_refuses():
    """§4.2.1's batch-scan premise: one batch runs at a time, so an
    in-flight row found while scanning tonight's queue is a corpse a dead
    scan left behind, not live work an operator is watching, and is stamped
    `ORPHANED` before the queue is filtered — `stamp_orphaned=True`.
    `saffron queue` asserts the opposite argument for the opposite reason
    (`test_looking_at_the_queue_still_never_stamps_a_corpse`); the behaviour
    itself was proven where `_resolve_queue` was built, not here."""
    assert _source_calls(
        cli._batch, "_resolve_queue", keyword="stamp_orphaned", value=True
    )


def test_the_batch_rescans_through_the_pinned_base_without_stamping_orphans(
    tmp_path, monkeypatch
):
    """`saffron batch` rescans through `_resolve_queue`, against the exact
    `PinnedBase` the opening call used, with `stamp_orphaned=False` — a task
    this same night left in flight is live, not a corpse. A task started
    after that rescan receives the `repo_id` the rescan resolved, not the
    opening scan's, which matters on a repo's first night when the opening
    `repo_id` is `None` (backlog item b-d6bff7)."""
    home = tmp_path / "home"
    monkeypatch.chdir(tmp_path)

    resolve_calls: list[dict] = []
    recorded_repo_ids: list[int | None] = []
    candidate = Candidate(
        path=Path("SY-1.md"),
        spec=intake.Spec(id="SY-1", title="t", type="chore"),
        spec_sha="s" * 64,
        task_id=None,
    )
    rescanned = Candidate(
        path=Path("SY-2.md"),
        spec=intake.Spec(id="SY-2", title="t", type="chore"),
        spec_sha="r" * 64,
        task_id=None,
    )

    def _fake_resolve_queue(
        repo, home_arg, ledger, *, stamp_orphaned, pinned=None, stack=False
    ):
        resolve_calls.append(
            {"stamp_orphaned": stamp_orphaned, "pinned": pinned, "stack": stack}
        )
        # The opening call: `None`, no candidates. The rescan: an id, its own list.
        if len(resolve_calls) == 1:
            return _fake_batch_resolution(tmp_path, repo_id=None)
        return _fake_batch_resolution(tmp_path, repo_id=99, candidates=[rescanned])

    def _fake_run_batch(
        candidates, ledger, budget_usd, until, runner, *, rescan, **kwargs
    ):
        # The rescan's own list, not the opening one or an empty one.
        assert list(rescan()) == [rescanned]
        runner(candidate)
        return "DRAINED"

    def _recording_run_task(spec, spec_sha, *, repo_id, **kwargs):
        recorded_repo_ids.append(repo_id)
        return CellOutcome(
            state="READY_FOR_REVIEW", task_id=1, run_id=1, task_dir=tmp_path
        )

    _readiness_passes(monkeypatch, tmp_path)
    monkeypatch.setattr(cli, "_resolve_queue", _fake_resolve_queue)
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")
    monkeypatch.setattr(cli, "run_batch", _fake_run_batch)
    monkeypatch.setattr(cli, "run_task", _recording_run_task)

    assert main(["--home", str(home), "batch"]) == 0

    assert len(resolve_calls) == 2
    assert resolve_calls[0]["stamp_orphaned"] is True
    assert resolve_calls[1]["stamp_orphaned"] is False
    assert resolve_calls[0]["pinned"] is not None
    assert resolve_calls[1]["pinned"] is resolve_calls[0]["pinned"]
    assert [call["stack"] for call in resolve_calls] == [False, False]
    assert recorded_repo_ids == [99]


def test_the_batch_scan_orphans_the_queue_row_of_each_task_it_stamps(
    tmp_path, monkeypatch, capsys
):
    """`saffron batch`, in both forms, rewrites the queue page for every
    task the opening scan stamps `ORPHANED`, before the night's loop runs
    (DESIGN.md §6). A failed rewrite prints its own line and never stops
    the night."""
    from saffron.report import index as index_report

    monkeypatch.chdir(tmp_path)
    repo_name = tmp_path.resolve().name
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")
    _readiness_passes(monkeypatch, tmp_path)

    def _seed_night(home: Path):
        ledger = _routed_ledger(home / "ledger.db")
        repo_id = _seed_repo(tmp_path, ledger, "https://github.com/o/r.git")
        first = _seed_task(ledger, repo_id, spec_id="SY-1", state="REVIEWING")
        _seed_task(ledger, repo_id, spec_id="SY-2", state="REVIEWING")
        _seed_task(ledger, repo_id, spec_id="SY-3", state="MERGED")
        ledger.close()

        out_dir = home / "batches" / "v0"
        for spec_id in ("SY-1", "SY-2"):
            index_report.append_queue_line(
                out_dir,
                index_report.QueueLine(
                    repo=repo_name,
                    spec_id=spec_id,
                    state="REVIEWING",
                    attempts=0,
                    cost_usd_est=None,
                    concerns=0,
                    added=0,
                    removed=0,
                    link="",
                ),
                header={},
            )
        return repo_id, first, out_dir

    def _states(out_dir: Path) -> dict[str, str]:
        rows = json.loads((out_dir / "queue.json").read_text())
        return {row["spec_id"]: row["state"] for row in rows}

    def _run_night(label: str, *, stack: bool, raising_orphan: bool) -> Path:
        home = tmp_path / f"home-{label}"
        home.mkdir()
        repo_id, first, out_dir = _seed_night(home)
        sentinel = (out_dir / "index.html").read_bytes()

        def _fake_resolve_queue(
            repo, home_arg, ledger, *, stamp_orphaned, pinned=None, stack=False
        ):
            if stamp_orphaned:
                ledger.set_task_state(first, "ORPHANED")
                reconciled = cli.ReconcileResult(orphaned=[first])
            else:
                reconciled = cli.ReconcileResult()
            return cli.QueueResolution(
                repo_id=repo_id,
                mirror=tmp_path / "m.git",
                base_sha="a" * 40,
                repo_slug=None,
                exported=tmp_path,
                candidates=[],
                refusals=[],
                reconciled=reconciled,
                gh_failures=[],
                policy_unread=[],
            )

        ran = {"value": False}

        def _fake_loop(candidates, ledger, budget_usd, until, runner, **kwargs):
            kwargs["readiness_check"]()
            ran["value"] = True
            states = _states(out_dir)
            if raising_orphan:
                assert states == {"SY-1": "REVIEWING", "SY-2": "REVIEWING"}
                assert (out_dir / "index.html").read_bytes() == sentinel
            else:
                assert states == {"SY-1": "ORPHANED", "SY-2": "REVIEWING"}
                page = (out_dir / "index.html").read_text()
                assert "trailing accept rate <strong>100% of 1</strong>" in page
            return "DRAINED"

        monkeypatch.setattr(cli, "_resolve_queue", _fake_resolve_queue)
        monkeypatch.setattr(cli, "run_batch", _fake_loop)
        monkeypatch.setattr(cli, "run_stack_batch", _fake_loop)
        if raising_orphan:
            # Not an `OSError`, so a catch narrowed to one fails this test.
            def _raising_orphan(*a, **k):
                raise ValueError("disk full")

            monkeypatch.setattr(cli, "orphan_rows", _raising_orphan)

        args = ["--home", str(home), "batch"]
        if stack:
            args.append("--stack")
        assert main(args) == 0
        assert ran["value"] is True
        return out_dir

    _run_night("plain", stack=False, raising_orphan=False)
    _run_night("stack", stack=True, raising_orphan=False)
    _run_night("raising", stack=False, raising_orphan=True)

    printed = capsys.readouterr().out
    assert "batch: the queue page could not be rewritten:" in printed
    assert "batch: the queue could not be resolved:" not in printed


def test_saffron_batch_stack_plans_once_and_runs_that_order(
    tmp_path, monkeypatch, capsys
):
    """`saffron batch --stack` resolves the queue once, with `stack=True` and
    `stamp_orphaned=True`, against the pinned base. It never calls
    `run_batch`. It hands the resolved order to `run_stack_batch`, with the
    runner `_stack_runner` builds. That runner looks up `repo_id` fresh per
    task, so a repo recorded after the opening scan still reaches the
    first candidate. A readiness failure and a queue that raises both still reach
    the real `run_stack_batch`, so both still close the batch row
    `INFRASTRUCTURE`."""
    real_stack_runner = cli._stack_runner
    real_run_stack_batch = cli.run_stack_batch
    sentinel_runner = object()

    def _run_batch_must_not_run(*_a, **_k):
        pytest.fail("cli.run_batch was called on the --stack path")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "run_batch", _run_batch_must_not_run)

    # Case 1: readiness passes.
    sy2 = Candidate(
        path=Path("SY-2.md"),
        spec=intake.Spec(id="SY-2", title="t", type="chore", priority=3),
        spec_sha="s" * 64,
        task_id=None,
    )
    sy1 = Candidate(
        path=Path("SY-1.md"),
        spec=intake.Spec(
            id="SY-1", title="t", type="chore", priority=1, depends_on=["SY-2"]
        ),
        spec_sha="r" * 64,
        task_id=None,
    )
    resolve_calls: list[dict] = []
    stack_runner_calls: list[dict] = []
    recorded: dict = {}

    def _fake_resolve_queue(
        repo, home_arg, ledger, *, stamp_orphaned, pinned=None, stack=False
    ):
        resolve_calls.append(
            {"stamp_orphaned": stamp_orphaned, "pinned": pinned, "stack": stack}
        )
        return _fake_batch_resolution(tmp_path, repo_id=None, candidates=[sy2, sy1])

    def _fake_stack_runner(**kwargs):
        stack_runner_calls.append(kwargs)
        return sentinel_runner

    def _recording_run_task(
        spec, spec_sha, *, repo_id, handoff, repo, out_dir, ledger, base, **kwargs
    ):
        recorded["repo_id"] = repo_id
        recorded["handoff"] = handoff
        recorded["repo"] = repo
        recorded["out_dir"] = out_dir
        recorded["ledger"] = ledger
        recorded["base"] = base
        return CellOutcome(
            state="READY_FOR_REVIEW", task_id=1, run_id=1, task_dir=tmp_path
        )

    def _fake_run_stack_batch(
        candidates, ledger, budget_usd, until, runner, *, readiness_check, **kwargs
    ):
        recorded["candidates"] = candidates
        recorded["runner"] = runner
        recorded["upserted_repo_id"] = ledger.upsert_repo(
            "r",
            "https://github.com/o/r.git",
            str(_bare(Path(tempfile.mkdtemp(dir=tmp_path)) / "mirror.git")),
            policy_sha=None,
        )
        built = real_stack_runner(**stack_runner_calls[0])
        built(candidates[0], None)
        return "DRAINED"

    _readiness_passes(monkeypatch, tmp_path)
    monkeypatch.setattr(cli, "_resolve_queue", _fake_resolve_queue)
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")
    monkeypatch.setattr(cli, "_stack_runner", _fake_stack_runner)
    monkeypatch.setattr(cli, "run_task", _recording_run_task)
    monkeypatch.setattr(cli, "run_stack_batch", _fake_run_stack_batch)

    home_pass = tmp_path / "home-pass"
    assert main(["--home", str(home_pass), "batch", "--stack", "--partial"]) == 0

    assert len(resolve_calls) == 1
    assert resolve_calls[0]["stack"] is True
    assert resolve_calls[0]["stamp_orphaned"] is True
    assert resolve_calls[0]["pinned"] is not None
    assert [c.spec.id for c in recorded["candidates"]] == ["SY-2", "SY-1"]
    assert recorded["runner"] is sentinel_runner
    assert recorded["repo_id"] == recorded["upserted_repo_id"]
    assert recorded["handoff"] == task.Handoff(stacked_on=None, target_branch=None)
    assert recorded["repo"] == tmp_path.resolve()
    assert recorded["out_dir"] == home_pass / "batches" / "v0"
    assert recorded["repo"] != recorded["out_dir"]

    # Case 2: readiness fails, with the real `run_stack_batch`.
    monkeypatch.setattr(cli, "run_stack_batch", real_run_stack_batch)
    monkeypatch.setattr(
        cli.preflight,
        "check_readiness",
        lambda *a, **k: preflight.Readiness(False, "auth", "token invalid"),
    )

    home_fails = tmp_path / "home-fails"
    assert main(["--home", str(home_fails), "batch", "--stack"]) == 2

    out = capsys.readouterr().out
    assert "auth" in out
    assert "token invalid" in out

    ledger = Ledger(home_fails / "ledger.db")
    row = ledger._db.execute(
        "SELECT status, ended_at FROM batches ORDER BY batch_id DESC LIMIT 1"
    ).fetchone()
    ledger.close()
    assert row["status"] == "INFRASTRUCTURE"
    assert row["ended_at"] is not None

    # Case 3: `_resolve_queue` raises, with the real `run_stack_batch`.
    _readiness_passes(monkeypatch, tmp_path)

    def _raise(*a, **k):
        raise RuntimeError("the mirror could not be fetched mid-scan")

    monkeypatch.setattr(cli, "_resolve_queue", _raise)

    home_raises = tmp_path / "home-raises"
    assert main(["--home", str(home_raises), "batch", "--stack"]) == 2

    out = capsys.readouterr().out
    batch_lines = [line for line in out.splitlines() if line.startswith("batch:")]
    assert any(
        "the queue could not be resolved" in line and "mid-scan" in line
        for line in batch_lines
    )
    assert "readiness failed" not in out

    ledger = Ledger(home_raises / "ledger.db")
    row = ledger._db.execute(
        "SELECT status, ended_at FROM batches ORDER BY batch_id DESC LIMIT 1"
    ).fetchone()
    ledger.close()
    assert row["status"] == "INFRASTRUCTURE"
    assert row["ended_at"] is not None


def test_a_stack_batch_writes_its_stack_view_into_the_queue_page(
    tmp_path, monkeypatch, capsys
):
    """`saffron batch --stack` writes the stack view of the batch it ran
    into the queue page, after `run_stack_batch` returns any of the five
    stop reasons. `saffron batch` without `--stack` writes no stack view."""
    sy2_spec = intake.Spec(
        id="SY-2", title="Second layer", type="chore", priority=3, max_turns=77
    )
    sy1_spec = intake.Spec(
        id="SY-1", title="t", type="chore", priority=1, depends_on=["SY-2"]
    )
    sy2 = Candidate(
        path=Path("SY-2.md"), spec=sy2_spec, spec_sha="s" * 64, task_id=None
    )
    sy1 = Candidate(
        path=Path("SY-1.md"), spec=sy1_spec, spec_sha="r" * 64, task_id=None
    )

    def _fake_resolve_queue(
        repo, home_arg, ledger, *, stamp_orphaned, pinned=None, stack=False
    ):
        return _fake_batch_resolution(tmp_path, repo_id=None, candidates=[sy2, sy1])

    recorded: dict = {}

    def _make_fake_run_stack_batch(stop_reason):
        def _fake_run_stack_batch(
            candidates, ledger, budget_usd, until, runner, **kwargs
        ):
            batch_id = ledger.create_batch(budget_usd)
            repo_id = ledger.upsert_repo(
                "r",
                "https://github.com/o/r.git",
                str(_bare(Path(tempfile.mkdtemp(dir=tmp_path)) / "mirror.git")),
                policy_sha=None,
            )
            run_id = ledger.create_run(repo_id, base_sha="a" * 40, batch_id=batch_id)
            task_id = ledger.create_task(
                run_id, spec_id="SY-2", spec_sha="s" * 64, branch="saffron/SY-2"
            )
            ledger.set_task_package(
                task_id,
                "READY_FOR_REVIEW",
                "saffron/SY-2",
                "c" * 40,
                "https://github.com/o/r/pull/501",
            )
            ledger.record_stack_layer(
                task_id, position=1, predecessor_task_id=None, generation=0
            )
            recorded["batch_id"] = batch_id
            return stop_reason

        return _fake_run_stack_batch

    exit_for = {
        "DRAINED": 0,
        "BUDGET": 0,
        "UNTIL": 0,
        "INFRASTRUCTURE": 2,
        "INCOMPLETE": 2,
    }
    for stop_reason, expected_exit in exit_for.items():
        from saffron.ledger import Ledger as _Ledger
        from saffron.report.stack import render_stack, stack_view

        monkeypatch.setattr(cli, "_resolve_queue", _fake_resolve_queue)
        monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")
        monkeypatch.setattr(
            cli, "run_stack_batch", _make_fake_run_stack_batch(stop_reason)
        )
        _readiness_passes(monkeypatch, tmp_path)
        home = tmp_path / f"home-{stop_reason}"
        assert (
            main(["--home", str(home), "batch", "--stack", "--partial"])
            == expected_exit
        )

        reopened = _Ledger(home / "ledger.db")
        view = stack_view(
            reopened, recorded["batch_id"], {"SY-2": sy2_spec, "SY-1": sy1_spec}
        )
        assert view is not None
        page = (home / "batches" / "v0" / "index.html").read_text()
        assert render_stack(view) in page
        reopened.close()

    def _fake_run_batch(
        candidates, ledger, budget_usd, until, runner, *, rescan, **kwargs
    ):
        batch_id = ledger.create_batch(budget_usd)
        repo_id = ledger.upsert_repo(
            "r",
            "https://github.com/o/r.git",
            str(_bare(Path(tempfile.mkdtemp(dir=tmp_path)) / "mirror.git")),
            policy_sha=None,
        )
        run_id = ledger.create_run(repo_id, base_sha="a" * 40, batch_id=batch_id)
        task_id = ledger.create_task(
            run_id, spec_id="SY-2", spec_sha="s" * 64, branch="saffron/SY-2"
        )
        ledger.set_task_package(
            task_id,
            "READY_FOR_REVIEW",
            "saffron/SY-2",
            "c" * 40,
            "https://github.com/o/r/pull/501",
        )
        ledger.record_stack_layer(
            task_id, position=1, predecessor_task_id=None, generation=0
        )
        return "DRAINED"

    monkeypatch.setattr(cli, "_resolve_queue", _fake_resolve_queue)
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")
    monkeypatch.setattr(cli, "run_batch", _fake_run_batch)
    _readiness_passes(monkeypatch, tmp_path)
    home_plain = tmp_path / "home-plain"
    assert main(["--home", str(home_plain), "batch"]) == 0
    assert not (home_plain / "batches" / "v0" / "index.html").exists()

    monkeypatch.setattr(cli, "run_stack_batch", _make_fake_run_stack_batch("DRAINED"))
    monkeypatch.setattr(
        cli,
        "write_stack_view",
        lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")),
    )
    _readiness_passes(monkeypatch, tmp_path)
    home_raise = tmp_path / "home-write-raises"
    assert main(["--home", str(home_raise), "batch", "--stack", "--partial"]) == 2
    printed = capsys.readouterr().out
    assert "saffron: OSError: disk full" in printed


def _raises(exc):
    def _raise(*_a, **_k):
        raise exc

    return _raise


def test_a_stack_batch_holds_a_quarter_of_its_budget_and_reads_its_stack_at_the_pinned_base(
    tmp_path, monkeypatch, capsys
):
    """`saffron batch --stack --budget N` reserves `N` times
    `end_review.RESERVE_SHARE` and hands `run_stack_batch` an
    `end_review` callable built by `cli._stack_end_review`. It reads
    `CLAUDE.md`, `.saffron/` and `CONTEXT.md` at the pinned base, never
    from the operator's own checkout.

    A raise from any of its reads, or from `run_end_review` itself,
    records every layer as an error, never twice for one lens and
    never silently.
    """
    mirror = tmp_path / "end-review-mirror"
    mirror.mkdir()
    _git(mirror, "init", "-q")
    (mirror / ".saffron").mkdir()
    (mirror / ".saffron" / "policy.yaml").write_text(
        "gates: {}\nthread_env:\n  X: base\n"
    )
    (mirror / "CLAUDE.md").write_text("claude at base\n")
    _git(mirror, "add", "-A")
    _git(mirror, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "base")
    base_sha = _rev_parse(mirror, "HEAD")
    (mirror / ".saffron" / "policy.yaml").write_text(
        "gates: {}\nthread_env:\n  X: head\n"
    )
    (mirror / "CLAUDE.md").write_text("claude at head\n")
    _git(mirror, "add", "-A")
    _git(mirror, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "head")

    repo = tmp_path / "operator-repo"
    repo.mkdir()
    (repo / "CLAUDE.md").write_text("the operator's own CLAUDE.md, unread here\n")
    (repo / "CONTEXT.md").write_text("the operator's own CONTEXT.md, unread here\n")
    monkeypatch.chdir(repo)

    monkeypatch.setattr(
        cli.preflight,
        "check_readiness",
        lambda *a, **k: preflight.Readiness(
            True, mirror=mirror, url="https://github.com/o/r.git", base_sha=base_sha
        ),
    )

    spec = intake.Spec(id="SY-1", title="t", type="chore")
    candidate = Candidate(
        path=Path("SY-1.md"), spec=spec, spec_sha="s" * 64, task_id=None
    )
    resolved = cli.QueueResolution(
        repo_id=None,
        mirror=mirror,
        base_sha=base_sha,
        repo_slug=None,
        exported=tmp_path,
        candidates=[candidate],
        refusals=[],
        reconciled=cli.ReconcileResult(),
        gh_failures=[],
        policy_unread=[],
    )
    monkeypatch.setattr(cli, "_resolve_queue", lambda *a, **k: resolved)

    run_captured: dict = {}
    sentinel = object()

    def _fake_run_stack_batch(
        candidates, ledger, budget_usd, until, runner, *, readiness_check, **kwargs
    ):
        run_captured["budget_usd"] = budget_usd
        run_captured["reserve_usd"] = kwargs["reserve_usd"]
        run_captured["end_review_result"] = kwargs["end_review"](
            "7", 10.5, {spec.id: spec}
        )
        return "DRAINED"

    monkeypatch.setattr(cli, "run_stack_batch", _fake_run_stack_batch)

    review_captured: dict = {}

    def _fake_run_end_review(ledger_arg, batch_key, reserve_usd, specs, **kwargs):
        review_captured["ledger"] = ledger_arg
        review_captured["batch_key"] = batch_key
        review_captured["reserve_usd"] = reserve_usd
        review_captured["specs"] = specs
        review_captured.update(kwargs)
        return sentinel

    monkeypatch.setattr(cli.end_review, "run_end_review", _fake_run_end_review)

    agent_calls: list[dict] = []

    def _fake_run_agent(
        container,
        *,
        prompt,
        options,
        spec_id,
        resume=None,
        emit=lambda event: None,
        last_cost_usd=0.0,
        timeout_s=3600,
        **kwargs,
    ):
        agent_calls.append({"spec_id": spec_id, "timeout_s": timeout_s})
        return implement.AttemptResult(
            session_id=None,
            subtype="success",
            terminal_reason=None,
            num_turns=1,
            cost_usd_est=0.0,
            rate_limit_status="rejected",
        )

    monkeypatch.setattr(cli.implement, "run_agent", _fake_run_agent)

    cell_up_calls: list[dict] = []
    cell_down_calls: list[dict] = []

    def _fake_cell_up(
        *,
        repo,
        mirror,
        tree_base,
        branch,
        network,
        critic_network,
        proxy_name,
        volume,
        state,
        container,
        gates_dir,
        thread_env,
        created,
        note,
    ):
        cell_up_calls.append(
            {
                "repo": repo,
                "mirror": mirror,
                "tree_base": tree_base,
                "gates_dir": gates_dir,
                "thread_env": dict(thread_env),
            }
        )
        note("cell_up", "cell up")

    def _fake_cell_down(
        *, network, critic_network, proxy_name, volume, state, container, created, note
    ):
        cell_down_calls.append({"container": container})
        note("cell_down", True, "cell down")

    monkeypatch.setattr(session, "cell_up", _fake_cell_up)
    monkeypatch.setattr(session, "cell_down", _fake_cell_down)
    monkeypatch.setattr(cli.runtime, "remove_container", lambda _container: None)

    home = tmp_path / "home"
    assert main(["--home", str(home), "batch", "--stack", "--budget", "42"]) == 0

    printed = capsys.readouterr().out
    assert "budget $42.00, reserve $10.50, writer $10.50, until none" in printed

    assert run_captured["budget_usd"] == 42.0
    assert run_captured["reserve_usd"] == 10.5
    assert run_captured["end_review_result"] is sentinel

    assert review_captured["batch_key"] == "7"
    assert review_captured["reserve_usd"] == 10.5
    assert review_captured["specs"] == {spec.id: spec}
    assert review_captured["mirror"] == mirror
    assert review_captured["claude_md"] == "claude at base\n"
    assert (
        review_captured["context_md"] == (cli._SAFFRON_ROOT / "CONTEXT.md").read_text()
    )
    assert review_captured["prompts_dir"] == cli.context.PROMPTS_DIR
    assert review_captured["max_turns"] == end_review.LENS_MAX_TURNS
    assert review_captured["budget_usd"] == end_review.LENS_BUDGET_USD
    assert callable(review_captured["resolve"])

    fields = end_review.LayerFields(
        spec_id="SY-1",
        branch="b",
        pr_url="",
        base="base",
        head="h" * 40,
        known="",
        diff_base="base",
    )
    with review_captured["open_cell"](fields) as container:
        assert isinstance(container, str)
    assert len(cell_up_calls) == 1
    assert cell_up_calls[0]["thread_env"] == {"X": "base"}
    assert cell_up_calls[0]["repo"] == repo
    assert cell_up_calls[0]["mirror"] == mirror
    assert cell_up_calls[0]["tree_base"] == "h" * 40
    policy_text = (
        cell_up_calls[0]["gates_dir"] / ".saffron" / "policy.yaml"
    ).read_text()
    assert "X: base" in policy_text
    assert len(cell_down_calls) == 1

    with pytest.raises(session.RateLimited):
        review_captured["agent"](
            "some-container", prompt="hi", options={}, emit=lambda event: None
        )
    assert agent_calls[-1]["spec_id"] == "end-review-7"
    assert agent_calls[-1]["timeout_s"] == session.TURN_TIMEOUT_S

    # Second half: `_stack_end_review` built directly, over its own ledger,
    # against five batches whose two layers are created in mixed order.
    memory = MemoryRecord()
    ledger2 = Ledger(tmp_path / "l2.db", record=memory)
    repo_id = ledger2.upsert_repo("r", "https://github.com/o/r2.git", "/m2.git", None)

    batch_keys: dict[int, str] = {}
    layer_keys: dict[int, tuple[str, str]] = {}
    layer_task_ids: dict[int, tuple[int, int]] = {}

    def _build_batch(number: int, *, top_first: bool) -> None:
        batch_id = ledger2.create_batch(budget_usd=100.0)
        run_id = ledger2.create_run(repo_id, base_sha, batch_id=batch_id)

        def _top() -> int:
            return ledger2.create_task(
                run_id, f"SY-TOP-{number}", "t" * 64, f"top-{number}"
            )

        def _bottom() -> int:
            return ledger2.create_task(
                run_id, f"SY-BOTTOM-{number}", "b" * 64, f"bottom-{number}"
            )

        if top_first:
            top_id = _top()
            ledger2.record_stack_layer(
                top_id, position=2, predecessor_task_id=None, generation=0
            )
            bottom_id = _bottom()
            ledger2.record_stack_layer(
                bottom_id, position=1, predecessor_task_id=None, generation=0
            )
        else:
            bottom_id = _bottom()
            ledger2.record_stack_layer(
                bottom_id, position=1, predecessor_task_id=None, generation=0
            )
            top_id = _top()
            ledger2.record_stack_layer(
                top_id, position=2, predecessor_task_id=None, generation=0
            )
        if number == 2:
            ledger2.create_task(run_id, "SY-EXTRA-2", "e" * 64, "extra-2")

        top_key = ledger2.record_key(top_id)
        bottom_key = ledger2.record_key(bottom_id)
        assert top_key is not None
        assert bottom_key is not None
        batch_keys[number] = str(batch_id)
        layer_keys[number] = (top_key, bottom_key)
        layer_task_ids[number] = (top_id, bottom_id)

    _build_batch(1, top_first=True)
    _build_batch(2, top_first=False)
    _build_batch(3, top_first=True)
    _build_batch(4, top_first=False)
    _build_batch(5, top_first=False)

    callable_ = cli._stack_end_review(
        pinned=task.PinnedBase(
            mirror=mirror, url="https://github.com/o/r.git", base_sha=base_sha
        ),
        repo=repo,
        ledger=ledger2,
        out_dir=tmp_path / "out2",
    )

    def _end_review_rows(keys: tuple[str, str]) -> list:
        return ledger2._db.execute(
            "SELECT task_key, lens, status, cost_usd, error FROM end_reviews "
            "WHERE task_key IN (?, ?) ORDER BY task_key, lens",
            keys,
        ).fetchall()

    def _end_review_facts(keys: tuple[str, str]) -> list:
        return [
            fact
            for key in keys
            for fact in memory.read(key)
            if fact.kind == "end_review"
        ]

    def _assert_all_error(result: object, keys: tuple[str, str], text: str) -> None:
        assert isinstance(result, end_review.StackReview)
        assert result.join is None
        assert [layer.task_key for layer in result.layers] == list(keys)
        for layer in result.layers:
            assert [lr.lens for lr in layer.reviews] == list(end_review.END_LENSES)
            for lr in layer.reviews:
                assert lr.cost_usd == 0.0
                assert lr.error is not None
                assert text in lr.error

    with monkeypatch.context() as m:
        m.setattr(cli.git_mirror, "export_saffron_dir", _raises(GitError("unreadable")))
        result1 = callable_(batch_keys[1], 10.5, {})
    _assert_all_error(result1, layer_keys[1], "unreadable")
    rows1 = _end_review_rows(layer_keys[1])
    assert len(rows1) == 4
    assert all(row["status"] == "error" and row["cost_usd"] == 0.0 for row in rows1)
    assert all("unreadable" in row["error"] for row in rows1)
    assert len(_end_review_facts(layer_keys[1])) == 4

    with monkeypatch.context() as m:
        m.setattr(cli, "load_policy", _raises(cli.PolicyError("unreadable")))
        result2 = callable_(batch_keys[2], 10.5, {})
    _assert_all_error(result2, layer_keys[2], "unreadable")
    rows2 = _end_review_rows(layer_keys[2])
    assert len(rows2) == 4
    assert len(_end_review_facts(layer_keys[2])) == 4

    with monkeypatch.context() as m:
        m.setattr(cli.git_mirror, "file_at", _raises(GitError("unreadable")))
        result3 = callable_(batch_keys[3], 10.5, {})
    _assert_all_error(result3, layer_keys[3], "unreadable")
    rows3 = _end_review_rows(layer_keys[3])
    assert len(rows3) == 4
    assert len(_end_review_facts(layer_keys[3])) == 4

    top_id_4, _bottom_id_4 = layer_task_ids[4]

    def _fake_run_end_review_case4(ledger_arg, batch_key, reserve_usd, specs, **kwargs):
        ledger_arg.record_end_review(
            top_id_4, lens="spec", status="reviewed", cost_usd=0.5, error=None
        )
        # A join row is no lens row of the layer's own: its note stays off.
        ledger_arg.record_end_review(
            _bottom_id_4, lens="join", status="not_reached", cost_usd=0.0, error=None
        )
        raise RuntimeError("review broke")

    with monkeypatch.context() as m:
        m.setattr(cli.end_review, "run_end_review", _fake_run_end_review_case4)
        result4 = callable_(batch_keys[4], 10.5, {})
    assert isinstance(result4, end_review.StackReview)
    top_key_4, bottom_key_4 = layer_keys[4]
    assert result4.join is None
    assert [layer.task_key for layer in result4.layers] == [top_key_4, bottom_key_4]
    top_layer_4, bottom_layer_4 = result4.layers
    assert [lr.lens for lr in top_layer_4.reviews] == list(end_review.END_LENSES)
    for lr in top_layer_4.reviews:
        assert lr.cost_usd == 0.0
        assert lr.error is not None
        assert "review broke" in lr.error
        assert "written first" in lr.error
    for lr in bottom_layer_4.reviews:
        assert lr.cost_usd == 0.0
        assert lr.error is not None
        assert "review broke" in lr.error
        assert "written first" not in lr.error
    rows4 = _end_review_rows(layer_keys[4])
    assert len(rows4) == 5
    reviewed = [row for row in rows4 if row["status"] == "reviewed"]
    assert len(reviewed) == 1
    assert reviewed[0]["lens"] == "spec"
    assert reviewed[0]["task_key"] == top_key_4
    assert reviewed[0]["cost_usd"] == 0.5
    errored = [row for row in rows4 if row["status"] == "error"]
    assert len(errored) == 3
    assert all("review broke" in row["error"] for row in errored)
    assert len(_end_review_facts(layer_keys[4])) == 5

    def _fake_run_end_review_case5(ledger_arg, batch_key, reserve_usd, specs, **kwargs):
        raise RuntimeError("review broke")

    with monkeypatch.context() as m:
        m.setattr(cli.end_review, "run_end_review", _fake_run_end_review_case5)
        m.setattr(ledger2, "record_end_review", _raises(OSError("record broke")))
        result5 = callable_(batch_keys[5], 10.5, {})
    _assert_all_error(result5, layer_keys[5], "review broke")
    rows5 = _end_review_rows(layer_keys[5])
    assert len(rows5) == 0
    assert len(_end_review_facts(layer_keys[5])) == 0

    printed2 = capsys.readouterr().out
    end_review_lines = [
        line for line in printed2.splitlines() if line.startswith("end review:")
    ]
    assert len(end_review_lines) == 6
    assert sum("unreadable" in line for line in end_review_lines) == 3
    assert sum("review broke" in line for line in end_review_lines) == 3
    assert sum("record broke" in line for line in end_review_lines) == 1
    assert all(
        "unreadable" in line or "review broke" in line for line in end_review_lines
    )


def test_a_stack_batchs_end_review_reads_each_layer_at_its_fetched_branch_head(
    tmp_path, monkeypatch
):
    """`_stack_end_review` hands `run_end_review` the resolver
    `end_review.branch_heads` builds on the pinned mirror and url. It
    builds this fresh inside `run`, so each end review starts with an
    empty cache. Asked for a layer, it fetches that layer's branch there
    and grades the fetched head."""
    mirror = tmp_path / "mirror"
    mirror.mkdir()
    _git(mirror, "init", "-q")
    (mirror / ".saffron").mkdir()
    (mirror / ".saffron" / "policy.yaml").write_text(
        "gates: {}\nthread_env:\n  X: base\n"
    )
    (mirror / "CLAUDE.md").write_text("claude at base\n")
    _git(mirror, "add", "-A")
    _git(mirror, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "base")
    base_sha = _rev_parse(mirror, "HEAD")
    (mirror / "layer.txt").write_text("push one\n")
    _git(mirror, "add", "-A")
    _git(mirror, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "push1")
    push1 = _rev_parse(mirror, "HEAD")
    (mirror / "layer.txt").write_text("push one\npush two\n")
    _git(mirror, "add", "-A")
    _git(mirror, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "push2")
    push2 = _rev_parse(mirror, "HEAD")

    pinned_url = "https://example.invalid/o/r.git"
    pinned = task.PinnedBase(mirror=mirror, url=pinned_url, base_sha=base_sha)
    repo = tmp_path / "operator-repo"
    repo.mkdir()

    ledger = Ledger(tmp_path / "ledger.db")
    repo_id = ledger.upsert_repo("r", pinned_url, str(mirror), policy_sha=None)
    batch_id = ledger.create_batch(100.0)
    run_id = ledger.create_run(repo_id, pinned.base_sha, batch_id=batch_id)
    task_id = ledger.create_task(
        run_id, spec_id="SY-1", spec_sha="s" * 64, branch="saffron/SY-1"
    )
    ledger.set_task_package(
        task_id, "READY_FOR_REVIEW", "saffron/SY-1", push1, "https://h/pull/1"
    )
    ledger.record_stack_layer(
        task_id, position=1, predecessor_task_id=None, generation=0
    )
    layer_key = ledger.record_key(task_id)
    assert layer_key is not None

    fetch_calls: list[tuple[Path, str, str]] = []
    heads = {"saffron/SY-1": push1}

    def fake_fetch_parent_branch(mirror_arg, url_arg, branch):
        fetch_calls.append((mirror_arg, url_arg, branch))
        return heads[branch]

    def fake_fetch_default_branch(mirror_arg, url_arg):
        return "main", base_sha

    monkeypatch.setattr(
        cli.package_phase, "fetch_parent_branch", fake_fetch_parent_branch
    )
    monkeypatch.setattr(
        cli.package_phase, "fetch_default_branch", fake_fetch_default_branch
    )

    def fake_run_gh(argv):
        assert argv[:3] == ["gh", "pr", "view"]
        return subprocess.CompletedProcess(argv, 0, "main\n", "")

    monkeypatch.setattr(cli.package_phase, "run_gh", fake_run_gh)

    captured_resolves: list = []
    resolved: list = []

    def fake_run_end_review(ledger_arg, batch_key, reserve_usd, specs_arg, **kwargs):
        resolve = kwargs["resolve"]
        captured_resolves.append(resolve)
        resolved.append(resolve(ledger_arg, layer_key))
        return "sentinel"

    monkeypatch.setattr(cli.end_review, "run_end_review", fake_run_end_review)

    run = cli._stack_end_review(
        pinned=pinned, repo=repo, ledger=ledger, out_dir=tmp_path / "out"
    )

    spec = intake.Spec(id="SY-1", title="t", type="chore")
    result1 = run(str(batch_id), 10.0, {"SY-1": spec})
    assert result1 == "sentinel"

    # The branch moves between the two end reviews: each must grade the
    # head it fetches, not one kept from the first review's cache.
    heads["saffron/SY-1"] = push2
    result2 = run(str(batch_id), 10.0, {"SY-1": spec})
    assert result2 == "sentinel"

    assert len(resolved) == 2
    assert resolved[0].head == push1
    assert resolved[1].head == push2
    assert captured_resolves[0] is not captured_resolves[1]
    for mirror_arg, url_arg, _branch in fetch_calls:
        assert mirror_arg == pinned.mirror
        assert url_arg == pinned.url

    ledger.close()


def test_a_deadline_earlier_than_now_resolves_to_tomorrow():
    """`06:30` is a time of day, not a duration: resolved at 22:00 the same
    night it means 06:30 *tomorrow*, not a window that closed sixteen hours
    ago. The case an operator hits every night they ask for the morning.
    `23:00` resolved at the same 22:00 is still tonight, the other half of
    the same rule."""
    now = datetime(2026, 9, 5, 22, 0)

    assert cli._resolve_until("06:30", now) == datetime(2026, 9, 6, 6, 30)
    assert cli._resolve_until("23:00", now) == datetime(2026, 9, 5, 23, 0)


def test_the_batch_command_offers_no_concurrency_or_multi_repo_flag(capsys):
    """Neither a concurrency flag nor a multi-repo flag exists on `batch`
    itself. §4.2.1 refuses both by name — a flag for a knob with one
    position is the same defect in a command that item 18 found in a
    dataclass.

    Read off `batch --help`'s own usage line, not off a generic "unknown
    argument" `SystemExit` — that `SystemExit` fires just as readily for an
    unrecognized *subcommand*, so it would pass just as green if `batch`
    did not exist at all. `--help` exits `0` only when `batch` is a real
    subcommand parsed by its own parser (an unknown subcommand exits `2`
    instead, `saffron: error: argument command: invalid choice`), so the
    zero here is itself proof that `batch`'s own argument set — not some
    other command's — was read.
    """
    with pytest.raises(SystemExit) as excinfo:
        main(["batch", "--help"])
    assert excinfo.value.code == 0

    out = capsys.readouterr().out
    assert "--concurrency" not in out
    assert "--repos" not in out
    # The positive control: the three flags §4.2.1 does name are there.
    assert "--repo" in out
    assert "--budget" in out
    assert "--until" in out


def test_the_three_ordinary_stop_reasons_all_exit_zero(tmp_path, monkeypatch, capsys):
    """Draining, running out of budget, and reaching the deadline are the
    same answer to "did the night make it": a batch that drains with three
    failed tasks still did its job, and the individual outcomes are the
    morning queue's business, not this exit code's.

    The printed line is asserted alongside the code. An exit status is not
    what an operator reads at 7am — it is gone by then, and `launchd` keeps
    only the log. Replacing `print(f"batch: {stop}")` with `pass` left the
    whole suite green, so the one line that says how the night ended was
    guarded by nothing."""
    home = tmp_path / "home"

    monkeypatch.setattr(
        cli, "_resolve_queue", lambda *a, **k: _fake_batch_resolution(tmp_path)
    )
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")

    for reason in ("DRAINED", "BUDGET", "UNTIL"):
        monkeypatch.setattr(cli, "run_batch", lambda *a, _r=reason, **k: _r)
        assert main(["--home", str(home), "batch", "--repo", str(tmp_path)]) == 0
        assert f"batch: {reason}" in capsys.readouterr().out


def test_infrastructure_and_a_failed_readiness_both_exit_two(tmp_path, monkeypatch):
    """The breaker firing and a readiness failure that takes the whole
    night are the same exit code — both say the infrastructure failed,
    which is what an unattended caller reads to decide whether tomorrow is
    worth attempting."""
    home = tmp_path / "home"

    monkeypatch.setattr(
        cli, "_resolve_queue", lambda *a, **k: _fake_batch_resolution(tmp_path)
    )
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")

    # The breaker: `run_batch` itself says `INFRASTRUCTURE`, no readiness
    # check ever recorded.
    with monkeypatch.context() as m:
        m.setattr(cli, "run_batch", lambda *a, **k: "INFRASTRUCTURE")
        assert main(["--home", str(home), "batch", "--repo", str(tmp_path)]) == 2

    # A readiness failure: the real `run_batch` runs, calls the real
    # readiness check, and stops before any candidate.
    with monkeypatch.context() as m:
        m.setattr(
            cli.preflight,
            "check_readiness",
            lambda *a, **k: preflight.Readiness(False, "auth", "boom"),
        )
        assert (
            main(["--home", str(home / "two"), "batch", "--repo", str(tmp_path)]) == 2
        )


def test_a_night_that_left_a_task_in_flight_exits_two(tmp_path, monkeypatch, capsys):
    """`saffron batch` exits 2 for an INCOMPLETE night and prints
    `batch: INCOMPLETE`, not the infrastructure line. `0` means the night
    made it, and this one did not, but the machine did not break either, and
    a line saying it did sends the operator to the wrong place. It still
    never exits `1`, which is reserved for a task's own failure (§4.2.1)."""
    home = tmp_path / "home"

    monkeypatch.setattr(
        cli, "_resolve_queue", lambda *a, **k: _fake_batch_resolution(tmp_path)
    )
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")
    monkeypatch.setattr(cli, "run_batch", lambda *a, **k: "INCOMPLETE")

    assert main(["--home", str(home), "batch", "--repo", str(tmp_path)]) == 2

    printed = capsys.readouterr().out
    assert "batch: INCOMPLETE" in printed
    assert "infrastructure failed" not in printed
    assert "readiness failed" not in printed


def test_a_batch_never_exits_one_whatever_stopped_it(tmp_path, monkeypatch):
    """§4.2.1 reserves `1` rather than reusing it: a batch is not a task, and
    letting `1` mean something here would merge two vocabularies that answer
    different questions. Walked across all five stop reasons."""
    home = tmp_path / "home"

    monkeypatch.setattr(
        cli, "_resolve_queue", lambda *a, **k: _fake_batch_resolution(tmp_path)
    )
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")

    for reason in ("DRAINED", "BUDGET", "UNTIL", "INFRASTRUCTURE", "INCOMPLETE"):
        monkeypatch.setattr(cli, "run_batch", lambda *a, _r=reason, **k: _r)
        assert main(["--home", str(home), "batch", "--repo", str(tmp_path)]) != 1


def test_a_batch_on_a_runtime_never_proven_end_to_end_is_refused(
    tmp_path, monkeypatch, capsys
):
    """podman has not started a cell end to end, so a night on it is refused
    before readiness spends anything — and refused as infrastructure, 2."""
    from saffron.cell import runtime
    from saffron.cell.runtimes import podman

    monkeypatch.setattr(runtime, "_selected", podman.DIALECT)

    def _no_readiness(*a, **k):
        raise AssertionError("readiness ran for a refused night")

    monkeypatch.setattr(cli.preflight, "check_readiness", _no_readiness)
    assert main(["--home", str(tmp_path / "h"), "batch", "--repo", str(tmp_path)]) == 2
    assert "batch: refused" in capsys.readouterr().out


def test_an_unknown_runtime_name_exits_two_not_one(tmp_path, monkeypatch, capsys):
    """A typo in `SAFFRON_CELL_RUNTIME` is the operator's infrastructure, not a
    task that did not make it. Under launchd, 1 reads as a night that ran."""
    from saffron.cell import runtime

    monkeypatch.setattr(runtime, "_selected", None)
    monkeypatch.setenv(runtime.RUNTIME_ENV, "bogus")
    assert main(["--home", str(tmp_path / "h"), "batch", "--repo", str(tmp_path)]) == 2
    assert "bogus" in capsys.readouterr().out


def test_the_night_is_given_a_real_readiness_check_not_the_loops_default(
    tmp_path, monkeypatch
):
    """`run_batch`'s own default is to proceed — the right default for a
    loop that cannot know a repo's paths or hold its token, and the wrong
    one for a night. `saffron batch` passes a real callable, bound to this
    run's own repo, mirror path, home and token, so an expired token at
    22:00 does not buy a night of clean-looking nothing."""
    home = tmp_path / "home"
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "sk-real")
    repo = tmp_path / "repo"
    repo.mkdir()

    monkeypatch.setattr(
        cli, "_resolve_queue", lambda *a, **k: _fake_batch_resolution(tmp_path)
    )

    seen: dict = {}

    def _fake_check_readiness(repo_arg, mirror_path, *, scratch, home, token):
        seen.update(repo=repo_arg, mirror_path=mirror_path, home=home, token=token)
        return preflight.Readiness(
            True,
            mirror=Path("/tmp/pinned-mirror.git"),
            url="https://github.com/o/r.git",
            base_sha="a" * 40,
        )

    monkeypatch.setattr(cli.preflight, "check_readiness", _fake_check_readiness)

    captured: dict = {}

    def _fake_run_batch(candidates, ledger, budget_usd, until, runner, **kwargs):
        captured.update(kwargs)
        return "DRAINED"

    monkeypatch.setattr(cli, "run_batch", _fake_run_batch)

    assert main(["--home", str(home), "batch", "--repo", str(repo)]) == 0

    readiness_check = captured["readiness_check"]
    # There is no longer a permissive default to be "not" — `run_batch`
    # requires the argument, so a caller that forgot cannot start a night at
    # all. What is left to check is that the one supplied is bound to this
    # run's own paths and token, which is what makes it a gate rather than a
    # formality.
    readiness_check()

    assert seen["repo"] == repo.resolve()
    assert seen["token"] == "sk-real"
    assert Path(seen["home"]) == home
    assert seen["mirror_path"] == cli._mirror_path(repo.resolve(), home)


def test_a_readiness_failure_names_the_step_that_failed(tmp_path, monkeypatch, capsys):
    """An expired token and a full disk are the same exit code and
    different mornings — the result carries the step precisely so a caller
    need not guess which."""
    home = tmp_path / "home"

    monkeypatch.setattr(
        cli, "_resolve_queue", lambda *a, **k: _fake_batch_resolution(tmp_path)
    )
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")
    monkeypatch.setattr(
        cli.preflight,
        "check_readiness",
        lambda *a, **k: preflight.Readiness(False, "auth", "token invalid"),
    )

    result = main(["--home", str(home), "batch", "--repo", str(tmp_path)])

    assert result == 2
    out = capsys.readouterr().out
    assert "auth" in out
    assert "token invalid" in out


def test_the_adapter_packages_a_ready_task_and_reports_what_packaging_made_of_it(
    tmp_path, monkeypatch, capsys
):
    """`run_one_cell` stops at `READY_FOR_REVIEW`; the branch is pushed and the
    pull request opened by `package_phase.package`, which the attended path
    calls afterwards and the loop cannot call at all. Without this the night
    runs to completion and opens nothing — backlog item 45's failure mode by
    construction rather than by accident.

    And the outcome handed back carries what packaging made of the task, not
    what the cell left behind: `run_batch` reads `outcome.state` to drive the
    breaker and the batch record, so a `MERGE_FAILED` reported as
    `READY_FOR_REVIEW` misstates the night in the one column that says why it
    ended.
    """
    repo = _local_origin(tmp_path)
    mirror, url = _mirror_of(tmp_path, repo)
    ledger = Ledger(tmp_path / "l.db")
    repo_id = _seed_repo(tmp_path, ledger, url)

    runner = cli._batch_runner(
        pinned=task.PinnedBase(mirror=mirror, url=url, base_sha="a" * 40),
        repo_id=lambda: repo_id,
        repo=repo,
        ledger=ledger,
        out_dir=tmp_path / "out",
    )

    task_id = _seed_task(ledger, repo_id, spec_id="SY-1", state="READY_FOR_REVIEW")
    outcome = CellOutcome(
        state="READY_FOR_REVIEW",
        task_id=task_id,
        run_id=1,
        task_dir=tmp_path / "out" / "SY-1",
    )
    monkeypatch.setattr(task, "run_one_cell", lambda *a, **k: outcome)

    packaged: dict = {}

    def _package(*args, **kwargs):
        packaged["called"] = True
        packaged.update(kwargs)
        return SimpleNamespace(state="MERGE_FAILED", pr_url=None, note="pushed, no PR")

    monkeypatch.setattr(cli.package_phase, "package", _package)

    candidate = Candidate(
        path=Path("SY-1.md"),
        spec=intake.Spec(id="SY-1", title="t", type="chore", touches=["src/**"]),
        spec_sha="s" * 64,
        task_id=task_id,
    )

    returned = runner(candidate)

    assert packaged.get("called") is True
    # This candidate declares no `consumes`, so the runner never refuses it.
    assert isinstance(returned, CellOutcome)
    assert returned.state == "MERGE_FAILED"
    # The line the operator reads. Replacing it with `pass` left the suite
    # green, and this is the only place a task's fate is rendered at all.
    printed = capsys.readouterr().out
    assert "SY-1" in printed
    assert "MERGE_FAILED" in printed
    assert "pushed, no PR" in printed
    ledger.close()


def test_a_night_says_what_its_own_scan_could_not_check(tmp_path, monkeypatch, capsys):
    """A `gh` that could not start means the open-pull-request and
    touches-overlap refusals never ran, and an unreadable `policy.yaml` at
    `base_sha` means the protected-path refusal never ran. The attended
    command says so; unsaid here, a degraded night is indistinguishable in the
    morning from one whose refusals all passed, on the one path where nobody
    is awake to notice.
    """
    resolved = cli.QueueResolution(
        repo_id=1,
        mirror=tmp_path / "m.git",
        base_sha="a" * 40,
        repo_slug="jtmcn/saffron",
        exported=tmp_path,
        candidates=[],
        refusals=[],
        reconciled=cli.ReconcileResult(),
        gh_failures=["gh: command not found"],
        policy_unread=["policy.yaml: no such file"],
    )
    _readiness_passes(monkeypatch, tmp_path)
    monkeypatch.setattr(cli, "_resolve_queue", lambda *a, **k: resolved)
    monkeypatch.setattr(cli.package_phase, "real_remote", lambda _repo: "u")
    monkeypatch.setattr(cli, "_batch_runner", lambda *a, **k: lambda _c: None)
    monkeypatch.setattr(cli, "run_batch", lambda *a, **k: "DRAINED")

    args = argparse.Namespace(
        repo=tmp_path, home=tmp_path / "home", budget=50.0, until=None, stack=False
    )
    ledger = Ledger(tmp_path / "l.db")
    assert cli._batch(args, ledger, tmp_path / "out") == 0
    ledger.close()

    printed = capsys.readouterr().out
    assert "gh could not be run" in printed
    assert "policy.yaml at this base_sha could not be read" in printed


def test_the_unattended_path_records_the_ceilings_that_bound_each_task(
    tmp_path, monkeypatch, capsys
):
    """A night keeps no record of what bounded each of its tasks.

    `_run_cell` prints all three on the way in, for the reason `_ceilings`
    exists: `SA-0005` died at the turn ceiling with more than half its budget
    left and nothing said what any of the three were. The unattended path
    never resolved them — it read the spec's fields straight into `CellSpec`,
    correctly, and said nothing — so the one path whose stdout *is* the
    night's only human-readable record was the one that kept no record.

    `budget_usd` survives in `tasks.budget_usd`; `max_attempts` and
    `max_turns` are in no column and in no event, and the `Budget` event
    carries a `limit` only for the ceiling that actually fired. So a task
    that ended any other way left both unrecoverable.
    """
    repo = _local_origin(tmp_path)
    mirror, url = _mirror_of(tmp_path, repo)
    ledger = Ledger(tmp_path / "l.db")
    repo_id = _seed_repo(tmp_path, ledger, url)

    runner = cli._batch_runner(
        pinned=task.PinnedBase(mirror=mirror, url=url, base_sha="a" * 40),
        repo_id=lambda: repo_id,
        repo=repo,
        ledger=ledger,
        out_dir=tmp_path / "out",
    )

    task_id = _seed_task(ledger, repo_id, spec_id="SY-1", state="EXHAUSTED")
    monkeypatch.setattr(
        task,
        "run_one_cell",
        lambda *a, **k: CellOutcome(
            state="EXHAUSTED",
            task_id=task_id,
            run_id=1,
            task_dir=tmp_path / "out" / "SY-1",
        ),
    )

    # `max_turns` declared, the other two left to their model defaults: the
    # three-label distinction `_ceilings` draws is the whole point of the
    # record, so a fixture that declares all three or none would not show it.
    candidate = Candidate(
        path=Path("SY-1.md"),
        spec=intake.Spec(
            id="SY-1", title="t", type="chore", touches=["src/**"], max_turns=42
        ),
        spec_sha="s" * 64,
        task_id=task_id,
    )
    runner(candidate)
    ledger.close()

    printed = capsys.readouterr().out
    assert "ceilings:" in printed, "the night says nothing about what bound the task"
    assert "max_turns=42 (spec)" in printed
    assert "max_attempts=" in printed and "(default)" in printed

    # Both halves of the record, not just the one a terminal scrolls away:
    # `saffron watch` and any morning report read `events.jsonl`, so a line
    # that printed and did not persist would leave the night's durable record
    # exactly as empty as it was.
    logged = [e for e in read_log(tmp_path / "out" / "SY-1") if isinstance(e, Ceilings)]
    assert [(e.max_turns, e.turns_source) for e in logged] == [(42, "spec")]


def test_the_adapter_stacks_a_child_on_its_parents_branch(tmp_path, monkeypatch):
    """The adapter this command hands the loop resolves what each candidate
    stacks on, exactly as the attended path already does: a child runs cut
    from its parent's real branch head, never the pinned `base_sha`."""
    repo = _local_origin(tmp_path)
    head = _push_parent_branch(repo, "saffron/SY-9000")
    mirror, url = _mirror_of(tmp_path, repo)

    ledger = Ledger(tmp_path / "l.db")
    repo_id = _seed_repo(tmp_path, ledger, url)
    parent = _seed_task(ledger, repo_id, spec_id="SY-9000", state="READY_FOR_REVIEW")
    ledger.record_push(parent, "d" * 40)

    runner = cli._batch_runner(
        pinned=task.PinnedBase(mirror=mirror, url=url, base_sha="a" * 40),
        repo_id=lambda: repo_id,
        repo=repo,
        ledger=ledger,
        out_dir=tmp_path / "out",
    )

    captured: dict = {}

    def _capture(cell_spec, **_kwargs):
        captured["spec"] = cell_spec
        raise SystemExit(0)

    monkeypatch.setattr(task, "run_one_cell", _capture)

    candidate = Candidate(
        path=Path("SY-1.md"),
        spec=intake.Spec(
            id="SY-1",
            title="t",
            type="chore",
            touches=["src/**"],
            depends_on=["SY-9000"],
        ),
        spec_sha="s" * 64,
        task_id=None,
    )

    with pytest.raises(SystemExit):
        runner(candidate)

    assert captured["spec"].stacked_on == head != "d" * 40
    ledger.close()


def test_the_adapter_stacks_on_the_first_dependency_only(tmp_path, monkeypatch):
    """A parent with no task at all counts for nothing (b-1572e7): the
    first entry names one, so the adapter stacks on the second entry's
    own real, pushed head instead of staying unstacked."""
    repo = _local_origin(tmp_path)
    (repo / ".saffron" / "specs").mkdir(parents=True)
    (repo / ".saffron" / "specs" / "README.md").write_text("specs live here\n")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "saffron")
    head = _push_parent_branch(repo, "saffron/SY-2")
    base_sha = _rev_parse(repo, "HEAD")
    mirror, url = _mirror_of(tmp_path, repo)

    ledger = Ledger(tmp_path / "l.db")
    repo_id = _seed_repo(tmp_path, ledger, url)
    second = _seed_task(ledger, repo_id, spec_id="SY-2", state="READY_FOR_REVIEW")
    ledger.record_push(second, "b" * 40)

    runner = cli._batch_runner(
        pinned=task.PinnedBase(mirror=mirror, url=url, base_sha=base_sha),
        repo_id=lambda: repo_id,
        repo=repo,
        ledger=ledger,
        out_dir=tmp_path / "out",
    )

    captured: dict = {}

    def _capture(cell_spec, **_kwargs):
        captured["spec"] = cell_spec
        raise SystemExit(0)

    monkeypatch.setattr(task, "run_one_cell", _capture)

    candidate = Candidate(
        path=Path("SY-1.md"),
        spec=intake.Spec(
            id="SY-1",
            title="t",
            type="chore",
            touches=["src/**"],
            depends_on=["SY-1-parent", "SY-2"],
        ),
        spec_sha="s" * 64,
        task_id=None,
    )

    with pytest.raises(SystemExit):
        runner(candidate)

    assert captured["spec"].stacked_on == head != "b" * 40
    ledger.close()


def test_the_stack_runner_hands_each_task_its_predecessors_fetched_branch(
    tmp_path, monkeypatch
):
    """`_stack_runner` fetches the predecessor's branch fresh into the
    mirror rather than reading the ledger, and never falls back to
    `_resolve_stacked_on`."""
    from saffron.task import Handoff

    repo = _local_origin(tmp_path)
    head = _push_parent_branch(repo, "saffron/SY-9000")
    _push_parent_branch(repo, "saffron/SY-5555")
    _git(repo, "branch", "-D", "saffron/SY-9000")
    mirror, url = _mirror_of(tmp_path, repo)

    with pytest.raises(subprocess.CalledProcessError):
        _rev_parse(mirror, "refs/heads/saffron/SY-9000")

    ledger = Ledger(tmp_path / "l.db")
    repo_id = _seed_repo(tmp_path, ledger, url)
    parent = _seed_task(ledger, repo_id, spec_id="SY-5555", state="READY_FOR_REVIEW")
    ledger.record_push(parent, "d" * 40)

    runner = cli._stack_runner(
        pinned=task.PinnedBase(mirror=mirror, url=url, base_sha="a" * 40),
        repo_id=lambda: repo_id,
        repo=repo,
        ledger=ledger,
        out_dir=tmp_path / "out",
    )

    captured: dict = {}

    def _run_task(*_a, **kwargs):
        captured["handoff"] = kwargs["handoff"]
        return CellOutcome(
            state="READY_FOR_REVIEW",
            task_id=1,
            run_id=1,
            task_dir=tmp_path / "out" / "SY-1",
        )

    monkeypatch.setattr(cli, "run_task", _run_task)

    def _as_candidate(spec_id, *, depends_on=None):
        return Candidate(
            path=Path(f"{spec_id}.md"),
            spec=intake.Spec(
                id=spec_id,
                title="t",
                type="chore",
                touches=["src/**"],
                depends_on=depends_on or [],
            ),
            spec_sha="s" * 64,
            task_id=None,
        )

    candidate = _as_candidate("SY-1", depends_on=["SY-5555"])

    runner(candidate, _as_candidate("SY-9000"))
    assert captured["handoff"] == Handoff(
        stacked_on=head, target_branch="saffron/SY-9000"
    )
    assert _rev_parse(mirror, "refs/heads/saffron/SY-9000") == head

    runner(candidate, None)
    assert captured["handoff"] == Handoff(stacked_on=None, target_branch=None)

    captured.clear()
    with pytest.raises(package.ParentGone):
        runner(candidate, _as_candidate("SY-7777"))
    assert "handoff" not in captured
    ledger.close()


def test_only_the_stack_runner_hands_run_task_the_candidates_task(
    tmp_path, monkeypatch
):
    """`_stack_runner` forwards each candidate's own `task_id`, never a
    predecessor's, so its cell runs on the task its own review opened.
    `_batch_runner` forwards none: that departure is its own backlog item."""
    monkeypatch.setattr(package, "fetch_parent_branch", lambda *_a, **_k: "d" * 40)

    recorded: list[int | None] = []

    def _recording_run_task(
        spec,
        spec_sha,
        *,
        ceilings,
        base,
        repo_id,
        repo,
        ledger,
        out_dir,
        token,
        handoff=None,
        task_id=None,
        emit=None,
    ):
        recorded.append(task_id)
        return CellOutcome(
            state="READY_FOR_REVIEW", task_id=1, run_id=1, task_dir=tmp_path
        )

    monkeypatch.setattr(cli, "run_task", _recording_run_task)

    def _candidate(spec_id, task_id):
        return Candidate(
            path=Path(f"{spec_id}.md"),
            spec=intake.Spec(id=spec_id, title="t", type="chore"),
            spec_sha="s" * 64,
            task_id=task_id,
        )

    pinned = task.PinnedBase(
        mirror=tmp_path / "m.git", url="https://github.com/o/r.git", base_sha="a" * 40
    )
    ledger = Ledger(tmp_path / "l.db")

    stack_runner = cli._stack_runner(
        pinned=pinned,
        repo_id=lambda: 1,
        repo=tmp_path / "repo",
        ledger=ledger,
        out_dir=tmp_path / "out",
    )
    stack_runner(_candidate("SY-1", 7), None)
    stack_runner(_candidate("SY-2", 8), _candidate("SY-1", 3))

    batch_runner = cli._batch_runner(
        pinned=pinned,
        repo_id=lambda: 1,
        repo=tmp_path / "repo",
        ledger=ledger,
        out_dir=tmp_path / "out",
    )
    batch_runner(_candidate("SY-5", 5))
    ledger.close()

    assert recorded == [7, 8, None]


def test_a_stack_batchs_spec_with_no_predecessor_is_seeded_on_the_pull_request_its_order_stacks_on(
    tmp_path, monkeypatch
):
    """Given no predecessor, `_stack_runner`, `_stack_review` and
    `_stack_revise` each fetch the branch of the candidate's stack base and
    seed there. The runner's `Handoff` names that branch and its fetched
    head. Each spec session's cell starts at that head. A predecessor still
    outranks the stack base, and a spec with neither seeds at `base_sha` as
    before."""
    from saffron.scheduler import StackBase
    from saffron.task import Handoff

    stack_base = StackBase(spec_id="SY-9", task_id=42, branch="saffron/SY-9")

    # --- the runner's own `Handoff` ---
    runner_fetches: list[tuple] = []

    def _fake_fetch_for_runner(mirror, url, branch):
        runner_fetches.append((mirror, url, branch))
        return f"{branch}-head"

    monkeypatch.setattr(package, "fetch_parent_branch", _fake_fetch_for_runner)

    def _plain_candidate(spec_id):
        return Candidate(
            path=Path(f"{spec_id}.md"),
            spec=intake.Spec(id=spec_id, title="t", type="chore"),
            spec_sha="s" * 64,
            task_id=None,
        )

    pinned = task.PinnedBase(
        mirror=tmp_path / "m.git", url="https://github.com/o/r.git", base_sha="a" * 40
    )
    ledger = Ledger(tmp_path / "l.db")
    handoffs: list[Handoff] = []

    def _fake_run_task(
        spec,
        spec_sha,
        *,
        ceilings,
        base,
        repo_id,
        repo,
        ledger,
        out_dir,
        token,
        handoff: Handoff | None = None,
        task_id=None,
        emit=None,
    ):
        assert handoff is not None
        handoffs.append(handoff)
        return CellOutcome(
            state="READY_FOR_REVIEW", task_id=1, run_id=1, task_dir=tmp_path
        )

    monkeypatch.setattr(cli, "run_task", _fake_run_task)

    with_base = cli._stack_runner(
        pinned=pinned,
        repo_id=lambda: 1,
        repo=tmp_path / "repo",
        ledger=ledger,
        out_dir=tmp_path / "out",
        stack_base=stack_base,
    )
    with_base(_plain_candidate("SY-1"), None)
    assert handoffs[-1] == Handoff(
        stacked_on="saffron/SY-9-head", target_branch="saffron/SY-9"
    )

    with_base(_plain_candidate("SY-1"), _plain_candidate("SY-7"))
    assert handoffs[-1] == Handoff(
        stacked_on="saffron/SY-7-head", target_branch="saffron/SY-7"
    )

    without_base = cli._stack_runner(
        pinned=pinned,
        repo_id=lambda: 1,
        repo=tmp_path / "repo",
        ledger=ledger,
        out_dir=tmp_path / "out",
    )
    without_base(_plain_candidate("SY-1"), None)
    assert handoffs[-1] == Handoff(stacked_on=None, target_branch=None)

    assert runner_fetches == [
        (pinned.mirror, pinned.url, "saffron/SY-9"),
        (pinned.mirror, pinned.url, "saffron/SY-7"),
    ]
    ledger.close()

    # --- the spec review's and the spec writer's own seed ---
    rig = _spec_session_rig(tmp_path, monkeypatch, ".saffron/specs/SY-1-x.md")
    mirror, base_sha = rig.mirror, rig.base_sha
    repo, out_dir, _candidate = rig.repo, rig.out_dir, rig.candidate
    fetch_calls, cell_up_calls = rig.fetch_calls, rig.cell_up_calls

    def _fake_run_agent(
        container,
        *,
        prompt,
        options,
        spec_id,
        timeout_s,
        resume=None,
        emit=None,
        last_cost_usd=0.0,
    ):
        return implement.AttemptResult(
            session_id="sid",
            subtype="success",
            terminal_reason=None,
            num_turns=1,
            cost_usd_est=0.0,
            rate_limit_status="rejected",
        )

    monkeypatch.setattr(implement, "run_agent", _fake_run_agent)

    def _fake_run_spec_review(container, *, system_prompt, prompt, agent, **kwargs):
        agent(container, prompt="x", options={})
        return object()

    monkeypatch.setattr(spec_review, "run_spec_review", _fake_run_spec_review)

    def _fake_run_spec_writer(container, *, system_prompt, prompt, agent, faults, emit):
        return spec_review.SpecWriterSession(
            text="",
            cost_usd=0.0,
            error=None,
            resets_at=None,
            session_id="s",
            num_turns=0,
            spec_sha="x" * 64,
        )

    monkeypatch.setattr(spec_review, "run_spec_writer", _fake_run_spec_writer)

    pinned2 = task.PinnedBase(
        mirror=mirror, url="https://github.com/o/r.git", base_sha=base_sha
    )

    review_with_base = cli._stack_review(
        pinned=pinned2, repo=repo, out_dir=out_dir, stack_base=stack_base
    )
    review_with_base(_candidate("SY-1"), None)
    assert fetch_calls[-1] == (mirror, pinned2.url, "saffron/SY-9")
    assert cell_up_calls[-1]["tree_base"] == "d" * 40

    review_with_base(_candidate("SY-2"), _candidate("SY-7"))
    assert fetch_calls[-1] == (mirror, pinned2.url, "saffron/SY-7")
    assert cell_up_calls[-1]["tree_base"] == "d" * 40

    review_without_base = cli._stack_review(pinned=pinned2, repo=repo, out_dir=out_dir)
    review_without_base(_candidate("SY-3"), None)
    assert cell_up_calls[-1]["tree_base"] == base_sha
    assert len(fetch_calls) == 2

    revise_with_base = cli._stack_revise(
        pinned=pinned2, repo=repo, out_dir=out_dir, stack_base=stack_base
    )
    revise_with_base(_candidate("SY-4"), None, "spec text", "review text")
    assert fetch_calls[-1] == (mirror, pinned2.url, "saffron/SY-9")
    assert cell_up_calls[-1]["tree_base"] == "d" * 40

    revise_with_base(_candidate("SY-5"), _candidate("SY-7"), "spec text", "review text")
    assert fetch_calls[-1] == (mirror, pinned2.url, "saffron/SY-7")
    assert cell_up_calls[-1]["tree_base"] == "d" * 40

    revise_without_base = cli._stack_revise(pinned=pinned2, repo=repo, out_dir=out_dir)
    revise_without_base(_candidate("SY-6"), None, "spec text", "review text")
    assert cell_up_calls[-1]["tree_base"] == base_sha
    assert len(fetch_calls) == 4


def test_the_night_cannot_start_without_a_readiness_gate():
    """The loop used to bind a permissive stub, so a caller who simply forgot
    the argument got a vacuous §4.4 step 1 and a night that could start on an
    expired token. It is now required, which is a stronger guarantee than any
    assertion about which callable was passed: forgetting is a TypeError."""
    import inspect

    from saffron.batch import run_batch

    parameter = inspect.signature(run_batch).parameters["readiness_check"]
    assert parameter.default is inspect.Parameter.empty
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY


def test_the_adapter_packages_a_stacked_child_against_its_parents_branch(
    tmp_path, monkeypatch
):
    """`SA-0026`'s whole point: the sha and the branch travel together or
    neither does. The stacking witness above pins `CellSpec.stacked_on` — the
    sha — and nothing pinned `parent_branch`, the half that decides what the
    pull request targets. Mutating it to `None` left all of `test_cli.py`
    green while every night silently opened its stacked children against
    `main`."""
    repo = _local_origin(tmp_path)
    head = _push_parent_branch(repo, "saffron/SY-9000")
    mirror, url = _mirror_of(tmp_path, repo)

    ledger = Ledger(tmp_path / "l.db")
    repo_id = _seed_repo(tmp_path, ledger, url)
    parent = _seed_task(ledger, repo_id, spec_id="SY-9000", state="READY_FOR_REVIEW")
    ledger.record_push(parent, "d" * 40)

    runner = cli._batch_runner(
        pinned=task.PinnedBase(mirror=mirror, url=url, base_sha="a" * 40),
        repo_id=lambda: repo_id,
        repo=repo,
        ledger=ledger,
        out_dir=tmp_path / "out",
    )

    task_id = _seed_task(ledger, repo_id, spec_id="SY-1", state="READY_FOR_REVIEW")
    monkeypatch.setattr(
        task,
        "run_one_cell",
        lambda *a, **k: CellOutcome(
            state="READY_FOR_REVIEW",
            task_id=task_id,
            run_id=1,
            task_dir=tmp_path / "out" / "SY-1",
        ),
    )

    packaged: dict = {}

    def _package(*args, **kwargs):
        packaged.update(kwargs)
        return SimpleNamespace(state="READY_FOR_REVIEW", pr_url="u", note=None)

    monkeypatch.setattr(cli.package_phase, "package", _package)

    candidate = Candidate(
        path=Path("SY-1.md"),
        spec=intake.Spec(
            id="SY-1",
            title="t",
            type="chore",
            touches=["src/**"],
            depends_on=["SY-9000"],
        ),
        spec_sha="s" * 64,
        task_id=task_id,
    )
    runner(candidate)

    assert packaged["parent_branch"] == "saffron/SY-9000"
    assert head  # the parent's branch really exists, so this is not a typo
    ledger.close()


def test_an_unstacked_task_is_packaged_against_no_parent(tmp_path, monkeypatch):
    """The other half: a candidate with no `depends_on` must target the
    default branch, so `parent_branch` has to be `None` rather than a stale
    value carried from a previous candidate."""
    repo = _local_origin(tmp_path)
    mirror, url = _mirror_of(tmp_path, repo)
    ledger = Ledger(tmp_path / "l.db")
    repo_id = _seed_repo(tmp_path, ledger, url)

    runner = cli._batch_runner(
        pinned=task.PinnedBase(mirror=mirror, url=url, base_sha="a" * 40),
        repo_id=lambda: repo_id,
        repo=repo,
        ledger=ledger,
        out_dir=tmp_path / "out",
    )

    task_id = _seed_task(ledger, repo_id, spec_id="SY-2", state="READY_FOR_REVIEW")
    monkeypatch.setattr(
        task,
        "run_one_cell",
        lambda *a, **k: CellOutcome(
            state="READY_FOR_REVIEW",
            task_id=task_id,
            run_id=1,
            task_dir=tmp_path / "out" / "SY-2",
        ),
    )

    packaged: dict = {}

    def _package(*args, **kwargs):
        packaged.update(kwargs)
        return SimpleNamespace(state="READY_FOR_REVIEW", pr_url="u", note=None)

    monkeypatch.setattr(cli.package_phase, "package", _package)

    runner(
        Candidate(
            path=Path("SY-2.md"),
            spec=intake.Spec(id="SY-2", title="t", type="chore", touches=["src/**"]),
            spec_sha="s" * 64,
            task_id=task_id,
        )
    )

    assert packaged["parent_branch"] is None
    ledger.close()


def test_readiness_is_probed_before_the_scan_that_depends_on_it(tmp_path, monkeypatch):
    """§4.4's order, step 1 ahead of step 4. Run after the scan, `Readiness`'s
    `mirror`, `origin` and `default_branch` steps were unreachable from this
    command: the scan does those same three things unguarded and raises
    first, so `main` printed a traceback and no `batches` row existed at all
    for the night that was attempted — the outcome `run_batch`'s
    readiness-close was written to prevent."""
    home = tmp_path / "home"
    order: list[str] = []

    def _readiness(*_a, **_k):
        order.append("readiness")
        return preflight.Readiness(False, "mirror", "could not fetch")

    def _scan(*_a, **_k):
        order.append("scan")
        raise AssertionError("the scan ran despite readiness failing")

    monkeypatch.setattr(cli.preflight, "check_readiness", _readiness)
    monkeypatch.setattr(cli, "_resolve_queue", _scan)

    assert main(["--home", str(home), "batch", "--repo", str(tmp_path)]) == 2
    assert order == ["readiness"]


def test_readiness_still_runs_before_the_scan_it_now_feeds(tmp_path, monkeypatch):
    """The order is not traded away for the sharing: readiness still runs
    first, and what it found is exactly what `_resolve_queue` receives — the
    pinned base travels downward, from readiness into the scan, never
    upward."""
    home = tmp_path / "home"
    order: list[str] = []
    found = preflight.Readiness(
        True,
        mirror=Path("/tmp/pinned-mirror.git"),
        url="https://github.com/o/r.git",
        base_sha="b" * 40,
    )

    def _readiness(*_a, **_k):
        order.append("readiness")
        return found

    seen: dict = {}

    def _resolve(repo, home_arg, ledger, *, stamp_orphaned, pinned=None, stack=False):
        order.append("resolve")
        seen["pinned"] = pinned
        return _fake_batch_resolution(tmp_path)

    monkeypatch.setattr(cli.preflight, "check_readiness", _readiness)
    monkeypatch.setattr(cli, "_resolve_queue", _resolve)
    monkeypatch.setattr(cli, "run_batch", lambda *a, **k: "DRAINED")

    assert main(["--home", str(home), "batch", "--repo", str(tmp_path)]) == 0

    assert order == ["readiness", "resolve"]
    pinned = seen["pinned"]
    assert pinned is not None
    assert pinned.mirror == found.mirror
    assert pinned.url == found.url
    assert pinned.base_sha == found.base_sha


def test_a_failed_readiness_still_scans_nothing(tmp_path, monkeypatch, capsys):
    """A readiness failure still means no scan at all — not a scan given a
    half-built base. The three derivation calls run once, for readiness, and
    `_resolve_queue` never runs at all."""
    repo = _repo_with_spec(tmp_path, spec_text=_A_SPEC, dirname="repo-failed-readiness")
    home = tmp_path / "home"

    real_ensure = cli.git_mirror.ensure_mirror
    real_remote = cli.package_phase.real_remote
    counts = {"mirror": 0, "remote": 0, "fetch": 0}

    def _ensure(*a, **k):
        counts["mirror"] += 1
        return real_ensure(*a, **k)

    def _remote(*a, **k):
        counts["remote"] += 1
        return real_remote(*a, **k)

    def _fetch(*a, **k):
        counts["fetch"] += 1
        raise package.PackageError("no default branch could be fetched")

    monkeypatch.setattr(cli.git_mirror, "ensure_mirror", _ensure)
    monkeypatch.setattr(cli.package_phase, "real_remote", _remote)
    monkeypatch.setattr(cli.package_phase, "fetch_default_branch", _fetch)

    def _fake_check_readiness(repo_arg, mirror_path, *, scratch, home, token):
        mirror = cli.git_mirror.ensure_mirror(repo_arg, mirror_path)
        url = cli.package_phase.real_remote(repo_arg)
        try:
            cli.package_phase.fetch_default_branch(mirror, url)
        except package.PackageError as exc:
            return preflight.Readiness(False, "default_branch", str(exc))
        raise AssertionError("fetch_default_branch should have raised")

    monkeypatch.setattr(cli.preflight, "check_readiness", _fake_check_readiness)
    monkeypatch.setattr(
        cli, "_resolve_queue", lambda *a, **k: pytest.fail("the scan ran")
    )
    # Not a scan given a half-built base: on a failed readiness, `_batch`
    # must not even build the `PinnedBase` it would otherwise share —
    # asserted by making its construction fail loudly if reached at all.
    monkeypatch.setattr(
        cli,
        "PinnedBase",
        lambda *a, **k: pytest.fail(
            "PinnedBase must not be built when readiness failed"
        ),
    )

    assert main(["--home", str(home), "batch", "--repo", str(repo)]) == 2
    assert counts == {"mirror": 1, "remote": 1, "fetch": 1}
    # The exit code alone does not distinguish "readiness stopped the night"
    # from "something raised on the way to the scan": deleting the `readiness
    # .ok` guard makes the narrowing assert below it raise, which `main` also
    # reports as 2, with the scan still unreached. Measured — without this
    # line the test survived the mutant of the property it names. The printed
    # reason is what says *which* stop happened, and it is also the only
    # account an operator gets at 7am.
    assert "readiness failed at default_branch" in capsys.readouterr().out


def test_a_night_pins_its_base_once(tmp_path, monkeypatch):
    """One night fetches the mirror once. `ensure_mirror`, `real_remote` and
    `fetch_default_branch` each run exactly once — the defect itself, and the
    only witness that measures it.

    Across `_batch` and the scan, with readiness stood in for: the stand-in
    makes the three calls the real `check_readiness` makes, so the readiness
    half of each count comes from the fake and the scan half comes from the
    production `_resolve_queue`. That is the half this spec can move —
    `saffron/preflight.py` is `forbidden` here — but it means a second
    derivation added *inside* `check_readiness` would not be seen. Said
    plainly rather than left as "end to end", which claimed more."""
    repo = _repo_with_spec(tmp_path, spec_text=_A_SPEC, dirname="repo-one-night")
    home = tmp_path / "home"

    real_ensure = cli.git_mirror.ensure_mirror
    real_remote = cli.package_phase.real_remote
    real_fetch = cli.package_phase.fetch_default_branch
    counts = {"mirror": 0, "remote": 0, "fetch": 0}

    def _ensure(*a, **k):
        counts["mirror"] += 1
        return real_ensure(*a, **k)

    def _remote(*a, **k):
        counts["remote"] += 1
        return real_remote(*a, **k)

    def _fetch(*a, **k):
        counts["fetch"] += 1
        return real_fetch(*a, **k)

    monkeypatch.setattr(cli.git_mirror, "ensure_mirror", _ensure)
    monkeypatch.setattr(cli.package_phase, "real_remote", _remote)
    monkeypatch.setattr(cli.package_phase, "fetch_default_branch", _fetch)

    def _fake_check_readiness(repo_arg, mirror_path, *, scratch, home, token):
        mirror = cli.git_mirror.ensure_mirror(repo_arg, mirror_path)
        url = cli.package_phase.real_remote(repo_arg)
        _, base_sha = cli.package_phase.fetch_default_branch(mirror, url)
        return preflight.Readiness(True, mirror=mirror, url=url, base_sha=base_sha)

    monkeypatch.setattr(cli.preflight, "check_readiness", _fake_check_readiness)
    monkeypatch.setattr(cli, "run_batch", lambda *a, **k: "DRAINED")

    assert main(["--home", str(home), "batch", "--repo", str(repo)]) == 0

    assert counts == {"mirror": 1, "remote": 1, "fetch": 1}


def test_an_unready_night_still_leaves_a_row_saying_it_was_attempted(
    tmp_path, monkeypatch, capsys
):
    """A readiness failure before the scan must still reach `run_batch`, which
    is what opens and closes the `batches` row. Otherwise the night that could
    not start is a night with no record it was tried."""
    home = tmp_path / "home"
    monkeypatch.setattr(
        cli.preflight,
        "check_readiness",
        lambda *a, **k: preflight.Readiness(False, "auth", "token expired"),
    )
    monkeypatch.setattr(cli, "_resolve_queue", lambda *a, **k: pytest.fail("scanned"))

    ledger_path = home / "ledger.db"
    assert main(["--home", str(home), "batch", "--repo", str(tmp_path)]) == 2

    ledger = Ledger(ledger_path)
    row = ledger._db.execute(
        "SELECT status, ended_at FROM batches ORDER BY batch_id DESC LIMIT 1"
    ).fetchone()
    ledger.close()
    assert row["status"] == "INFRASTRUCTURE"
    assert row["ended_at"] is not None
    assert "readiness failed at auth: token expired" in capsys.readouterr().out


def test_a_queue_discovery_refuses_still_leaves_a_closed_batch_row(
    tmp_path, monkeypatch
):
    """A spec directory `discover_specs` refuses — absent, or not a
    directory (`SA-0065`) — while readiness has already passed still leaves
    a `batches` row behind, closed `INFRASTRUCTURE`, and no task started.
    Before this, the `SpecError` reached `main`'s catch-all straight past
    `run_batch`, and no row existed at all for the night that was
    attempted."""
    home = tmp_path / "home"
    _readiness_passes(monkeypatch, tmp_path)

    def _raise(*a, **k):
        raise intake.SpecError("spec directory does not exist")

    monkeypatch.setattr(cli, "_resolve_queue", _raise)

    assert main(["--home", str(home), "batch", "--repo", str(tmp_path)]) == 2

    ledger = Ledger(home / "ledger.db")
    row = ledger._db.execute(
        "SELECT status, ended_at FROM batches ORDER BY batch_id DESC LIMIT 1"
    ).fetchone()
    tasks = ledger._db.execute("SELECT task_id FROM tasks").fetchall()
    ledger.close()

    assert row["status"] == "INFRASTRUCTURE"
    assert row["ended_at"] is not None
    assert tasks == []


def test_any_raise_resolving_the_queue_still_closes_the_batch_row(
    tmp_path, monkeypatch
):
    """Not only a `SpecError`: resolving the queue is real work — a mirror
    fetch, a reconcile, a `git archive` — and any exception it raises, after
    readiness has already passed, must still reach the same close. A
    `SpecError` from discovery is only the case that was measured."""
    home = tmp_path / "home"
    _readiness_passes(monkeypatch, tmp_path)

    def _raise(*a, **k):
        raise RuntimeError("the mirror could not be fetched mid-scan")

    monkeypatch.setattr(cli, "_resolve_queue", _raise)

    assert main(["--home", str(home), "batch", "--repo", str(tmp_path)]) == 2

    ledger = Ledger(home / "ledger.db")
    row = ledger._db.execute(
        "SELECT status, ended_at FROM batches ORDER BY batch_id DESC LIMIT 1"
    ).fetchone()
    tasks = ledger._db.execute("SELECT task_id FROM tasks").fetchall()
    ledger.close()

    assert row["status"] == "INFRASTRUCTURE"
    assert row["ended_at"] is not None
    assert tasks == []


def test_a_queue_that_cannot_be_resolved_says_so_on_the_batch_line(
    tmp_path, monkeypatch, capsys
):
    """The printed line must say resolution failed, carrying the
    exception's own text — and must not say readiness failed, since
    readiness passed. A line naming the wrong step sends the operator to
    re-check a token and a mirror that were fine."""
    home = tmp_path / "home"
    _readiness_passes(monkeypatch, tmp_path)

    def _raise(*a, **k):
        raise RuntimeError("spec directory /nowhere does not exist")

    monkeypatch.setattr(cli, "_resolve_queue", _raise)

    assert main(["--home", str(home), "batch", "--repo", str(tmp_path)]) == 2

    printed = capsys.readouterr().out
    batch_lines = [line for line in printed.splitlines() if line.startswith("batch:")]
    assert batch_lines, printed
    assert any("spec directory /nowhere does not exist" in line for line in batch_lines)
    assert "readiness failed" not in printed


def test_a_raise_from_the_loop_itself_is_not_blamed_on_the_queue(
    tmp_path, monkeypatch, capsys
):
    """The queue resolved; `run_batch` is what raised. That must reach `main`'s
    catch-all as itself, not be relabelled "the queue could not be resolved"
    — a line naming the wrong step is what the resolution line exists to stop."""
    home = tmp_path / "home"
    _readiness_passes(monkeypatch, tmp_path)
    monkeypatch.setattr(
        cli, "_resolve_queue", lambda *a, **k: _fake_batch_resolution(tmp_path)
    )
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")

    def _raise(*a, **k):
        raise RuntimeError("the ledger went away mid-night")

    monkeypatch.setattr(cli, "run_batch", _raise)

    assert main(["--home", str(home), "batch", "--repo", str(tmp_path)]) == 2

    printed = capsys.readouterr().out
    assert "saffron: RuntimeError: the ledger went away mid-night" in printed
    assert "could not be resolved" not in printed


def test_a_ledger_failure_after_a_failed_scan_is_not_blamed_on_the_queue(
    tmp_path, monkeypatch, capsys
):
    """The scan raised, then `create_batch` raised before the row existed. The
    line must name the ledger's failure, not send the operator to the specs."""
    home = tmp_path / "home"
    _readiness_passes(monkeypatch, tmp_path)

    def _scan(*a, **k):
        raise intake.SpecError("spec directory does not exist")

    def _create(*a, **k):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(cli, "_resolve_queue", _scan)
    monkeypatch.setattr(Ledger, "create_batch", _create)

    assert main(["--home", str(home), "batch", "--repo", str(tmp_path)]) == 2

    printed = capsys.readouterr().out
    assert "saffron: RuntimeError: database is locked" in printed
    assert "could not be resolved" not in printed


def test_a_night_names_the_specs_its_scan_refused(tmp_path, monkeypatch, capsys):
    """`saffron queue` prints refusals; this printed only the gaps, so a spec
    refused at gate 0 — a dead `depends_on` parent, protected `touches`, a
    dangling `saffron:retired-by` marker — vanished with no line in the log
    and no ledger row. "An empty queue" and "three specs all refused" produced
    byte-identical output at 7am."""
    resolved = cli.QueueResolution(
        repo_id=1,
        mirror=tmp_path / "m.git",
        base_sha="a" * 40,
        repo_slug="jtmcn/saffron",
        exported=tmp_path,
        candidates=[],
        refusals=[
            Refusal(
                path=tmp_path / "SY-7.md",
                reason="depends_on SY-9000 is unknown",
                kind="depends_on",
            )
        ],
        reconciled=cli.ReconcileResult(),
        gh_failures=[],
        policy_unread=[],
    )
    _readiness_passes(monkeypatch, tmp_path)
    monkeypatch.setattr(cli, "_resolve_queue", lambda *a, **k: resolved)
    monkeypatch.setattr(cli.package_phase, "real_remote", lambda _repo: "u")
    monkeypatch.setattr(cli, "_batch_runner", lambda *a, **k: lambda _c: None)
    monkeypatch.setattr(cli, "run_batch", lambda *a, **k: "DRAINED")

    args = argparse.Namespace(
        repo=tmp_path, home=tmp_path / "home", budget=50.0, until=None, stack=False
    )
    ledger = Ledger(tmp_path / "l.db")
    assert cli._batch(args, ledger, tmp_path / "out") == 0
    ledger.close()

    printed = capsys.readouterr().out
    assert "refusals: 1" in printed
    assert "depends_on SY-9000 is unknown" in printed


def test_a_night_says_what_it_set_out_to_do_before_what_became_of_it(
    tmp_path, monkeypatch, capsys
):
    """The unattended twin of `_run_cell`'s `ceilings:` line. Without it the
    log's first word about the night is its last."""
    _readiness_passes(monkeypatch, tmp_path)
    monkeypatch.setattr(
        cli,
        "_resolve_queue",
        lambda *a, **k: _fake_batch_resolution(tmp_path),
    )
    monkeypatch.setattr(cli.package_phase, "real_remote", lambda _repo: "u")
    monkeypatch.setattr(cli, "_batch_runner", lambda *a, **k: lambda _c: None)
    monkeypatch.setattr(cli, "run_batch", lambda *a, **k: "DRAINED")

    args = argparse.Namespace(
        repo=tmp_path,
        home=tmp_path / "home",
        budget=25.0,
        until=None,
        stack=False,
    )
    ledger = Ledger(tmp_path / "l.db")
    assert cli._batch(args, ledger, tmp_path / "out") == 0
    ledger.close()

    printed = capsys.readouterr().out
    assert "budget $25.00" in printed
    assert "until none" in printed


def test_the_printed_night_is_unchanged_by_sharing_the_base(
    tmp_path, monkeypatch, capsys
):
    """`saffron batch` prints exactly what it printed before — the plan
    header, the reconcile summary, the refusals and the scan gaps. The
    night's log is its only human-readable record, so a refactor that
    quietly drops a line from it is not a refactor."""
    refusal_path = tmp_path / "SY-7.md"
    resolved = cli.QueueResolution(
        repo_id=1,
        mirror=tmp_path / "m.git",
        base_sha="a" * 40,
        repo_slug="o/r",
        exported=tmp_path,
        candidates=[
            Candidate(
                path=Path("SY-1.md"),
                spec=intake.Spec(
                    id="SY-1", title="t", type="chore", touches=["src/**"]
                ),
                spec_sha="s" * 64,
                task_id=None,
            )
        ],
        refusals=[
            Refusal(
                path=refusal_path,
                reason="depends_on SY-9000 is unknown",
                kind="depends_on",
            )
        ],
        reconciled=cli.ReconcileResult(merged=[3]),
        gh_failures=["gh: command not found"],
        policy_unread=["policy.yaml: no such file"],
    )
    _readiness_passes(monkeypatch, tmp_path)
    monkeypatch.setattr(cli, "_resolve_queue", lambda *a, **k: resolved)
    monkeypatch.setattr(cli, "_batch_runner", lambda *a, **k: lambda _c: None)
    monkeypatch.setattr(cli, "run_batch", lambda *a, **k: "DRAINED")

    args = argparse.Namespace(
        repo=tmp_path, home=tmp_path / "home", budget=50.0, until=None, stack=False
    )
    ledger = Ledger(tmp_path / "l.db")
    assert cli._batch(args, ledger, tmp_path / "out") == 0
    ledger.close()

    printed = capsys.readouterr().out
    assert printed == (
        "reconcile: task 3 → MERGED\n"
        "batch: 1 candidate(s), budget $50.00, until none\n"
        f"  {'SY-1':<10} priority=3\n"
        "refusals: 1\n"
        f"  {refusal_path}: depends_on SY-9000 is unknown\n"
        "note: gh could not be run (gh: command not found) — the "
        "open-pull-request and touches-overlap refusals did not run, so the "
        "refusal list above is incomplete\n"
        "note: policy.yaml at this base_sha could not be read — no spec "
        "was checked against the protected list, so the refusal list "
        "above is incomplete\n"
        "batch: DRAINED\n"
    )


@pytest.mark.parametrize("value", ["6:30pm", "06:30:00", "0630", "", "25:00", "06:99"])
def test_a_malformed_until_is_a_usage_error_not_an_infrastructure_failure(value):
    """These all reached `_resolve_until` and died in `int()`, which `main`
    reports as exit 2 — "infrastructure failed" — for an operator's typo. The
    empty string was worse: falsy, so `--until ""` silently meant no deadline
    at all, turning an eight-hour night unbounded. Reachable from a shell
    variable that went unset in the plist."""
    with pytest.raises(SystemExit) as exit_info:
        main(["batch", "--until", value])
    assert exit_info.value.code == 2  # argparse's usage exit, not main's catch-all


@pytest.mark.parametrize("value", ["-50", "0"])
def test_a_budget_that_can_buy_nothing_is_refused(value):
    """`--budget -50` opened a `batches` row, stopped at `BUDGET` immediately,
    printed `batch: BUDGET` and exited 0 — a night that ran nothing and
    reported success."""
    with pytest.raises(SystemExit):
        main(["batch", "--budget", value])


def test_the_stack_mint_opens_a_run_at_the_pinned_base_and_a_task_per_call(tmp_path):
    """`cli._stack_mint` mints a fresh run and task on every call, at the
    pinned base, whatever `task_id` the candidate already carries. The
    repo row is upserted at the pinned url, and an older task's run and
    state are left alone."""
    ledger = Ledger(tmp_path / "l.db")
    # Another repo first, so the upserted one's id is not 1.
    ledger.upsert_repo("other", "https://github.com/o/other.git", "/other.git", None)
    repo_id = ledger.upsert_repo(
        "old", "https://github.com/o/r.git", "/old.git", policy_sha="p" * 64
    )
    older_run = ledger.create_run(repo_id, "e" * 40)
    older_task = ledger.create_task(older_run, "SY-1", "s" * 64, "saffron/SY-1")
    ledger.set_task_state(older_task, "RATE_LIMITED")

    mirror = _repo_with_commit(tmp_path / "m")
    base_sha = _rev_parse(mirror, "HEAD")
    pinned = task.PinnedBase(
        mirror=mirror, url="https://github.com/o/r.git", base_sha=base_sha
    )
    mint = cli._stack_mint(pinned=pinned, repo=tmp_path / "checkout", ledger=ledger)

    sy1 = intake.Spec(
        id="SY-1", title="t", type="chore", budget_usd=7.5, risk="elevated"
    )
    sy2 = intake.Spec(id="SY-2", title="t", type="chore")

    def _candidate(spec, task_id):
        return Candidate(
            path=Path(f"{spec.id}.md"), spec=spec, spec_sha="c" * 64, task_id=task_id
        )

    minted_1 = mint(_candidate(sy1, older_task))
    minted_2 = mint(_candidate(sy1, None))
    minted_3 = mint(_candidate(sy2, None))

    assert len({minted_1, minted_2, minted_3}) == 3
    assert older_task not in {minted_1, minted_2, minted_3}

    def _row(task_id):
        return ledger._db.execute(
            "SELECT t.spec_id, t.spec_sha, t.branch, t.state, t.risk, "
            "t.budget_usd, t.policy_sha, t.prompt_sha, t.run_id, "
            "r.base_sha, r.batch_id, r.repo_id FROM tasks t "
            "JOIN runs r ON r.run_id = t.run_id WHERE t.task_id = ?",
            (task_id,),
        ).fetchone()

    row1, row2, row3 = _row(minted_1), _row(minted_2), _row(minted_3)
    for row, spec_id in ((row1, "SY-1"), (row2, "SY-1"), (row3, "SY-2")):
        assert row["spec_id"] == spec_id
        assert row["spec_sha"] == "c" * 64
        assert row["branch"] == f"saffron/{spec_id}"
        assert row["state"] == "QUEUED"
        assert row["policy_sha"] is None
        assert row["prompt_sha"] == context.prompt_sha()
        assert row["base_sha"] == base_sha
        assert row["batch_id"] is None
        assert row["repo_id"] == repo_id
    assert row1["budget_usd"] == 7.5 and row1["risk"] == "elevated"
    assert row2["budget_usd"] == 7.5 and row2["risk"] == "elevated"
    assert row3["budget_usd"] == 12.0 and row3["risk"] == "standard"
    assert row1["run_id"] != row2["run_id"]

    older_row = ledger._db.execute(
        "SELECT state, run_id FROM tasks WHERE task_id = ?", (older_task,)
    ).fetchone()
    assert older_row["state"] == "RATE_LIMITED"
    assert older_row["run_id"] == older_run

    repo_row = ledger._db.execute(
        "SELECT name, mirror_path, policy_sha FROM repos WHERE repo_id = ?",
        (repo_id,),
    ).fetchone()
    assert repo_row["name"] == "checkout"
    assert repo_row["mirror_path"] == str(pinned.mirror)
    assert repo_row["policy_sha"] == "p" * 64
    ledger.close()

    fresh_ledger = Ledger(tmp_path / "l2.db")
    fresh_mint = cli._stack_mint(
        pinned=pinned, repo=tmp_path / "checkout2", ledger=fresh_ledger
    )
    fresh_task = fresh_mint(_candidate(sy1, None))
    fresh_row = fresh_ledger._db.execute(
        "SELECT r.repo_id FROM tasks t JOIN runs r ON r.run_id = t.run_id "
        "WHERE t.task_id = ?",
        (fresh_task,),
    ).fetchone()
    fresh_repo = fresh_ledger._db.execute(
        "SELECT origin, policy_sha FROM repos WHERE repo_id = ?",
        (fresh_row["repo_id"],),
    ).fetchone()
    assert fresh_repo["origin"] == pinned.url
    assert fresh_repo["policy_sha"] is None
    fresh_ledger.close()


def test_the_stack_mint_records_the_declared_tier_and_null_where_none(tmp_path):
    """`cli._stack_mint` files the candidate's `declared_risk` on the
    `task_created` fact, never its `risk`. The `tasks.risk` column reads
    `standard` for a null tier in the live ledger. A fresh ledger the same
    record folds into reads the same (item 170)."""
    record = MemoryRecord()
    ledger = Ledger(tmp_path / "l.db", record=record)
    mirror = _repo_with_commit(tmp_path / "m")
    pinned = task.PinnedBase(
        mirror=mirror,
        url="https://github.com/o/r.git",
        base_sha=_rev_parse(mirror, "HEAD"),
    )
    mint = cli._stack_mint(pinned=pinned, repo=tmp_path / "checkout", ledger=ledger)

    head = "---\nid: {id}\ntitle: t\ntype: chore\n"
    cases = [
        ("SY-1", head.format(id="SY-1") + "---\n", None),
        ("SY-2", head.format(id="SY-2") + "risk:\n---\n", None),
        ("SY-3", head.format(id="SY-3") + "risk: standard\n---\n", "standard"),
        ("SY-4", head.format(id="SY-4") + "risk: elevated\n---\n", "elevated"),
    ]

    minted: dict[str, int] = {}
    for spec_id, text, _declared in cases:
        spec = intake.parse_spec(text)
        candidate = Candidate(
            path=Path(f"{spec_id}.md"), spec=spec, spec_sha="c" * 64, task_id=None
        )
        minted[spec_id] = mint(candidate)

    for spec_id, _text, declared in cases:
        task_id = minted[spec_id]
        key = ledger.record_key(task_id)
        assert key is not None
        facts = record.read(key)
        created = next(f for f in facts if f.kind == "task_created")
        assert created.payload["risk"] == declared

        (row,) = ledger._db.execute(
            "SELECT risk FROM tasks WHERE task_id = ?", (task_id,)
        ).fetchall()
        assert row["risk"] == (declared if declared is not None else "standard")

    ledger.close()

    fresh = Ledger(tmp_path / "l2.db")
    fold(record, fresh)
    for spec_id, _text, declared in cases:
        (row,) = fresh._db.execute(
            "SELECT risk FROM tasks WHERE spec_id = ?", (spec_id,)
        ).fetchall()
        assert row["risk"] == (declared if declared is not None else "standard")
    fresh.close()


def _mutants_file_commit(mirror, content: str) -> str:
    """A root commit over one `SY-1.yaml`, on `mirror`'s own object store."""
    blob = subprocess.run(
        ["git", "-C", str(mirror), "hash-object", "-w", "--stdin"],
        input=content,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    tree = subprocess.run(
        ["git", "-C", str(mirror), "mktree"],
        input=f"100644 blob {blob}\tSY-1.yaml\n",
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    return subprocess.run(
        [
            "git",
            "-C",
            str(mirror),
            "-c",
            "user.email=t@t",
            "-c",
            "user.name=T",
            "commit-tree",
            tree,
            "-m",
            "mutants",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def test_the_stack_mint_records_the_mutants_refs_commit_and_null_without_one(tmp_path):
    """`cli._stack_mint` reads `refs/saffron/mutants` fresh inside its own
    minting closure, so a move between two mints of the same batch reaches
    the next one. A mirror with no such ref mints with `None`."""
    record = MemoryRecord()
    ledger = Ledger(tmp_path / "l.db", record=record)
    mirror = tmp_path / "m.git"
    subprocess.run(
        ["git", "init", "-q", "--bare", str(mirror)], check=True, capture_output=True
    )
    empty_tree = subprocess.run(
        ["git", "-C", str(mirror), "mktree"],
        input="",
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    base_sha = _git(
        mirror,
        "-c",
        "user.email=t@t",
        "-c",
        "user.name=T",
        "commit-tree",
        empty_tree,
        "-m",
        "base",
    )
    pinned = task.PinnedBase(
        mirror=mirror, url="https://github.com/o/r.git", base_sha=base_sha
    )
    mint = cli._stack_mint(pinned=pinned, repo=tmp_path / "checkout", ledger=ledger)

    def _mint_one(spec_id):
        text = f"---\nid: {spec_id}\ntitle: t\ntype: chore\n---\n"
        candidate = Candidate(
            path=Path(f"{spec_id}.md"),
            spec=intake.parse_spec(text),
            spec_sha="c" * 64,
            task_id=None,
        )
        return mint(candidate)

    def _recorded_commit(task_id):
        key = ledger.record_key(task_id)
        assert key is not None
        created = next(f for f in record.read(key) if f.kind == "task_created")
        row_commit = ledger._db.execute(
            "SELECT mutants_commit FROM tasks WHERE task_id = ?", (task_id,)
        ).fetchone()["mutants_commit"]
        assert created.payload["mutants_commit"] == row_commit
        return row_commit

    task_no_ref = _mint_one("SY-1")
    assert _recorded_commit(task_no_ref) is None

    commit_1 = _mutants_file_commit(
        mirror, "tests/test_a.py::test_one:\n  file: a.py\n  find: x\n"
    )
    _git(mirror, "update-ref", "refs/saffron/mutants", commit_1)
    task_first = _mint_one("SY-2")
    assert _recorded_commit(task_first) == commit_1

    commit_2 = _mutants_file_commit(
        mirror, "tests/test_a.py::test_one:\n  file: a.py\n  find: y\n"
    )
    _git(mirror, "update-ref", "refs/saffron/mutants", commit_2)
    task_second = _mint_one("SY-3")
    assert _recorded_commit(task_second) == commit_2

    ledger.close()


@dataclass(frozen=True)
class _UnprovenVM(apple.Apple):
    """apple/container's own spellings, with unattended never proven."""

    @property
    def unattended(self) -> bool:
        return False


@dataclass(frozen=True)
class _OtherSharedKernel(podman.Podman):
    """podman's dialect under another binary."""

    @property
    def binary(self) -> str:
        return "other"


def _policy_commits(repo_dir: Path, texts: list[str | None]) -> list[str]:
    """One commit per entry of `texts`, each returning the new HEAD sha.

    `None` leaves `.saffron/policy.yaml` absent for that commit. A
    `marker.txt` counter keeps every commit non-empty even when the
    policy text repeats across commits or a removal leaves nothing
    else to stage."""
    repo_dir.mkdir()
    _git(repo_dir, "init", "-q")
    policy_dir = repo_dir / ".saffron"
    policy_dir.mkdir()
    policy_path = policy_dir / "policy.yaml"
    shas = []
    for i, text in enumerate(texts):
        (repo_dir / "marker.txt").write_text(str(i))
        if text is None:
            policy_path.unlink(missing_ok=True)
        else:
            policy_path.write_text(text)
        _git(repo_dir, "add", "-A")
        _git(
            repo_dir,
            "-c",
            "user.email=t@t",
            "-c",
            "user.name=T",
            "commit",
            "-qm",
            f"c{i}",
        )
        shas.append(_rev_parse(repo_dir, "HEAD"))
    return shas


# `_THREAD_POOL_CASES` pairs each dialect with a pinned policy and the policy
# its three other commits hold, apart wherever the dialect lets a policy count.
_ENTRY_POLICY = 'gates: {}\nthread_env:\n  OMP_NUM_THREADS: "1"\n'
_EMPTY_ENV_POLICY = "gates: {}\n"
_EXPLICIT_EMPTY_ENV_POLICY = "thread_env: {}\n"
_EMPTY_FILE_POLICY = ""

_THREAD_POOL_CASES = [
    (apple.Apple(), _EMPTY_ENV_POLICY, _EMPTY_ENV_POLICY, False),
    (_UnprovenVM(), _EMPTY_ENV_POLICY, _EMPTY_ENV_POLICY, False),
    (podman.Podman(), _ENTRY_POLICY, _EMPTY_ENV_POLICY, False),
    (podman.Podman(), _EMPTY_ENV_POLICY, _ENTRY_POLICY, True),
    (_OtherSharedKernel(), _EMPTY_ENV_POLICY, _ENTRY_POLICY, True),
    (podman.Podman(), _EXPLICIT_EMPTY_ENV_POLICY, _ENTRY_POLICY, True),
    (podman.Podman(), _EMPTY_FILE_POLICY, _ENTRY_POLICY, True),
    (_OtherSharedKernel(), _EXPLICIT_EMPTY_ENV_POLICY, _ENTRY_POLICY, True),
    (podman.Podman(), None, _EMPTY_ENV_POLICY, None),
    (apple.Apple(), None, _EMPTY_ENV_POLICY, None),
]

_BROKEN_POLICIES = [
    "gates: [\n",
    "gates: {}\nthread_env: [1]\n",
    "nope: 1\n",
]


def test_the_stack_mint_records_whether_the_thread_pool_is_uncapped_from_the_policy_at_the_pinned_base(
    tmp_path, monkeypatch
):
    """`cli._stack_mint` files `thread_pool_uncapped` on its own
    `task_created` fact, read from `.saffron/policy.yaml` at the pinned
    `base_sha`, never from the mirror's `HEAD` or that commit's parent.
    A policy that does not validate raises `cli.PolicyError` out of the
    mint before any run or task row exists."""
    record = MemoryRecord()
    ledger = Ledger(tmp_path / "l.db", record=record)

    def _counts():
        runs = ledger._db.execute("SELECT COUNT(*) AS n FROM runs").fetchone()["n"]
        tasks = ledger._db.execute("SELECT COUNT(*) AS n FROM tasks").fetchone()["n"]
        return runs, tasks

    for i, (dialect, pinned_text, other_text, expected) in enumerate(
        _THREAD_POOL_CASES
    ):
        monkeypatch.setattr(runtime, "_selected", dialect)
        monkeypatch.setattr(runtime, "_admitted", True)
        mirror = tmp_path / f"case-{i}"
        shas = _policy_commits(
            mirror, [other_text, other_text, pinned_text, other_text]
        )
        pinned = task.PinnedBase(
            mirror=mirror, url="https://github.com/o/r.git", base_sha=shas[2]
        )
        mint = cli._stack_mint(
            pinned=pinned, repo=tmp_path / f"checkout-{i}", ledger=ledger
        )
        spec_id = f"SY-{i}"
        candidate = Candidate(
            path=Path(f"{spec_id}.md"),
            spec=intake.parse_spec(f"---\nid: {spec_id}\ntitle: t\ntype: chore\n---\n"),
            spec_sha="c" * 64,
            task_id=None,
        )

        before = _counts()
        task_id = mint(candidate)
        after = _counts()
        assert after[0] == before[0] + 1, i
        assert after[1] == before[1] + 1, i

        key = ledger.record_key(task_id)
        assert key is not None
        created = next(f for f in record.read(key) if f.kind == "task_created")
        assert created.payload["thread_pool_uncapped"] is expected, i

    for d, dialect in enumerate((podman.Podman(), apple.Apple())):
        for b, broken_policy in enumerate(_BROKEN_POLICIES):
            monkeypatch.setattr(runtime, "_selected", dialect)
            monkeypatch.setattr(runtime, "_admitted", True)
            mirror = tmp_path / f"broken-{d}-{b}"
            shas = _policy_commits(
                mirror,
                [
                    _EMPTY_ENV_POLICY,
                    _EMPTY_ENV_POLICY,
                    broken_policy,
                    _EMPTY_ENV_POLICY,
                ],
            )
            pinned = task.PinnedBase(
                mirror=mirror, url="https://github.com/o/r.git", base_sha=shas[2]
            )
            mint = cli._stack_mint(
                pinned=pinned, repo=tmp_path / f"broken-checkout-{d}-{b}", ledger=ledger
            )
            spec_id = f"SB-{d * len(_BROKEN_POLICIES) + b}"
            candidate = Candidate(
                path=Path(f"{spec_id}.md"),
                spec=intake.parse_spec(
                    f"---\nid: {spec_id}\ntitle: t\ntype: chore\n---\n"
                ),
                spec_sha="c" * 64,
                task_id=None,
            )

            before = _counts()
            with pytest.raises(cli.PolicyError):
                mint(candidate)
            after = _counts()
            assert after == before, (d, b)

    ledger.close()


def test_a_spec_review_fills_cores_prompt_from_its_base_policy_in_a_cell_at_its_predecessors_head(
    tmp_path, monkeypatch
):
    """`cli._stack_review` seeds its cell at a layer's fetched head, or at
    the pinned `base_sha` with no layer. It always reads its prompt and
    gates from the pinned `base_sha`'s own export, never a layer's head,
    the operator's checkout, or the mirror's `HEAD`."""
    rig = _spec_session_rig(tmp_path, monkeypatch)
    mirror, bare_sha, base_sha = rig.mirror, rig.bare_sha, rig.base_sha
    repo, out_dir, _candidate = rig.repo, rig.out_dir, rig.candidate
    fetch_calls, cell_up_calls = rig.fetch_calls, rig.cell_up_calls
    cell_down_calls, unpriv_calls = rig.cell_down_calls, rig.unpriv_calls
    layer_cell_calls = rig.layer_cell_calls

    agent_calls: list[dict] = []

    def _fake_run_agent(
        container,
        *,
        prompt,
        options,
        spec_id,
        timeout_s,
        resume=None,
        emit=None,
        last_cost_usd=0.0,
    ):
        agent_calls.append({"spec_id": spec_id, "timeout_s": timeout_s})
        return implement.AttemptResult(
            session_id="sid",
            subtype="success",
            terminal_reason=None,
            num_turns=1,
            cost_usd_est=0.0,
            rate_limit_status="rejected",
        )

    monkeypatch.setattr(implement, "run_agent", _fake_run_agent)

    review_calls: list[dict] = []
    sentinels: list[object] = []

    def _fake_run_spec_review(container, *, system_prompt, prompt, agent, **kwargs):
        agent(container, prompt="x", options={})
        sentinel = object()
        sentinels.append(sentinel)
        review_calls.append(
            {"container": container, "system_prompt": system_prompt, "prompt": prompt}
        )
        return sentinel

    monkeypatch.setattr(spec_review, "run_spec_review", _fake_run_spec_review)

    pinned = task.PinnedBase(
        mirror=mirror, url="https://github.com/o/r.git", base_sha=base_sha
    )
    review = cli._stack_review(pinned=pinned, repo=repo, out_dir=out_dir)

    assert not (out_dir / "spec-review").exists()

    sy1 = _candidate("SY-1")
    sy2 = _candidate("SY-2", depends_on=["SY-9"])
    layer7 = _candidate("SY-7")
    layer8 = _candidate("SY-8")

    result1 = review(sy1, None)
    result2 = review(sy2, layer7)
    with pytest.raises(package.ParentGone):
        review(_candidate("SY-3"), layer8)

    assert result1 is sentinels[0]
    assert result2 is sentinels[1]

    assert fetch_calls == [
        (mirror, pinned.url, "saffron/SY-7"),
        (mirror, pinned.url, "saffron/SY-8"),
    ]

    assert len(cell_up_calls) == 2
    assert len(cell_down_calls) == 2
    assert [c["tree_base"] for c in cell_up_calls] == [base_sha, "d" * 40]
    for c in cell_up_calls:
        assert c["repo"] == repo
        assert c["mirror"] == mirror
        assert c["thread_env"] == {"X": "base"}
        assert c["cap_add"] == implement.UNPRIVILEGED_BASH_CAPS
    assert cell_up_calls[0]["gates_dir"] == out_dir / "spec-review" / "SY-1"
    assert cell_up_calls[1]["gates_dir"] == out_dir / "spec-review" / "SY-2"
    for c in cell_up_calls:
        policy_text = (c["gates_dir"] / ".saffron" / "policy.yaml").read_text()
        assert "X: base" in policy_text

    assert len(unpriv_calls) == 2
    assert unpriv_calls == [c["container"] for c in cell_up_calls]

    assert len(layer_cell_calls) == 2
    assert all(call["kwargs"]["spec_session"] is True for call in layer_cell_calls)
    assert [call["fields"].branch for call in layer_cell_calls] == [
        "saffron/SY-1",
        "saffron/SY-2",
    ]

    assert len(review_calls) == 2
    for i, spec_id in enumerate(("SY-1", "SY-2")):
        exported = out_dir / "spec-review" / spec_id
        policy, _ = load_policy(exported)
        expected_prompt = spec_review.spec_review_system_prompt(
            policy, prompts_dir=context.PROMPTS_DIR
        )
        assert review_calls[i]["system_prompt"] == expected_prompt
        assert "`base/**`" in expected_prompt
        assert "head/**" not in expected_prompt
        assert "checkout/**" not in expected_prompt
        prompt = review_calls[i]["prompt"]
        assert f".saffron/specs/{spec_id}-x.md" in prompt
        # The seeded tree, not the pinned `base_sha`. The two differ for
        # SY-2, whose layer's fetched head is `"d" * 40`.
        assert f"base: {cell_up_calls[i]['tree_base']}" in prompt
        assert "is a snapshot of the base" in prompt
        assert str(tmp_path) not in prompt
        for banned in ("/opt/", "pytest", "uv run", "make check", ".claude", "://"):
            assert banned not in prompt
        for line in (
            "Your Bash runs as an account that can read /work but cannot write it.",
            "To run anything that writes, clone the tree first: "
            "git clone -q /work /tmp/w && cd /tmp/w",
            "Call a tool by its full path when its name does not resolve.",
        ):
            assert line in prompt.splitlines()
        assert review_calls[i]["container"] == cell_up_calls[i]["container"]

    assert len(agent_calls) == 2
    assert [c["spec_id"] for c in agent_calls] == ["SY-1", "SY-2"]
    assert spec_review.SPEC_REVIEW_TIMEOUT_S == 1800
    assert all(c["timeout_s"] == spec_review.SPEC_REVIEW_TIMEOUT_S for c in agent_calls)

    pinned_bare = task.PinnedBase(
        mirror=mirror, url="https://github.com/o/r.git", base_sha=bare_sha
    )
    review_bare = cli._stack_review(pinned=pinned_bare, repo=repo, out_dir=out_dir)
    review_bare(_candidate("SY-4"), None)

    expected_bare_prompt = spec_review.spec_review_system_prompt(
        Policy(), prompts_dir=context.PROMPTS_DIR
    )
    assert review_calls[-1]["system_prompt"] == expected_bare_prompt
    assert cell_up_calls[-1]["thread_env"] == {}


def _spec_session_rig(tmp_path, monkeypatch, spec_file=None):
    """The mirror, checkout and cell fakes a spec session callable runs over:
    `bare`, `base` and `head` commits, and a spy on `layer_cell`."""
    mirror = tmp_path / "mirror"
    mirror.mkdir()
    _git(mirror, "init", "-q")
    (mirror / ".saffron").mkdir()
    (mirror / ".saffron" / "README").write_text("bare\n")
    _git(mirror, "add", "-A")
    _git(mirror, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "bare")
    bare_sha = _rev_parse(mirror, "HEAD")

    (mirror / ".saffron" / "policy.yaml").write_text(
        "gates: {}\nthread_env:\n  X: base\nprotected:\n  - base/**\n"
    )
    # A named spec file differs in all three trees, so a read shows which.
    if spec_file:
        (mirror / spec_file).parent.mkdir(parents=True, exist_ok=True)
        (mirror / spec_file).write_text("queued at base\n")
    _git(mirror, "add", "-A")
    _git(mirror, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "base")
    base_sha = _rev_parse(mirror, "HEAD")

    (mirror / ".saffron" / "policy.yaml").write_text(
        "gates: {}\nthread_env:\n  X: head\nprotected:\n  - head/**\n"
    )
    if spec_file:
        (mirror / spec_file).write_text("at head\n")
    _git(mirror, "add", "-A")
    _git(mirror, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "head")

    repo = tmp_path / "checkout"
    (repo / ".saffron").mkdir(parents=True)
    (repo / ".saffron" / "policy.yaml").write_text(
        "gates: {}\nthread_env:\n  X: checkout\nprotected:\n  - checkout/**\n"
    )
    if spec_file:
        (repo / spec_file).parent.mkdir(parents=True, exist_ok=True)
        (repo / spec_file).write_text("in the checkout\n")

    out_dir = tmp_path / "out"

    fetch_calls: list[tuple] = []

    def _fake_fetch(mirror_arg, url_arg, branch):
        fetch_calls.append((mirror_arg, url_arg, branch))
        if branch == "saffron/SY-8":
            raise package.ParentGone("gone")
        return "d" * 40

    monkeypatch.setattr(package, "fetch_parent_branch", _fake_fetch)

    cell_up_calls: list[dict] = []

    def _fake_cell_up(
        *,
        repo,
        mirror,
        tree_base,
        branch,
        network,
        critic_network,
        proxy_name,
        volume,
        state,
        container,
        gates_dir,
        thread_env,
        created,
        note,
        cap_add=None,
    ):
        cell_up_calls.append(
            {
                "repo": repo,
                "mirror": mirror,
                "tree_base": tree_base,
                "branch": branch,
                "gates_dir": gates_dir,
                "thread_env": dict(thread_env),
                "container": container,
                "cap_add": cap_add,
            }
        )
        created.add(container)
        note("cell_up", "cell up")

    cell_down_calls: list[dict] = []

    def _fake_cell_down(
        *,
        network,
        critic_network,
        proxy_name,
        volume,
        state,
        container,
        created,
        note,
    ):
        cell_down_calls.append({"container": container})
        note("cell_down", True, "cell down")

    monkeypatch.setattr(session, "cell_up", _fake_cell_up)
    monkeypatch.setattr(session, "cell_down", _fake_cell_down)
    monkeypatch.setattr(cli.runtime, "remove_container", lambda _container: None)

    unpriv_calls: list[str] = []
    monkeypatch.setattr(
        session,
        "assert_bash_is_unprivileged",
        lambda container: unpriv_calls.append(container),
    )

    real_layer_cell = end_review.layer_cell
    layer_cell_calls: list[dict] = []

    @contextmanager
    def _spy_layer_cell(fields, **kwargs):
        layer_cell_calls.append({"fields": fields, "kwargs": kwargs})
        with real_layer_cell(fields, **kwargs) as container:
            yield container

    monkeypatch.setattr(end_review, "layer_cell", _spy_layer_cell)

    def _spec_path(spec_id):
        return tmp_path / "export" / ".saffron" / "specs" / f"{spec_id}-x.md"

    def _candidate(spec_id, *, depends_on=None):
        return Candidate(
            path=_spec_path(spec_id),
            spec=intake.Spec(
                id=spec_id, title="t", type="chore", depends_on=depends_on or []
            ),
            spec_sha="s" * 64,
            task_id=None,
        )

    return SimpleNamespace(
        mirror=mirror,
        bare_sha=bare_sha,
        base_sha=base_sha,
        repo=repo,
        out_dir=out_dir,
        fetch_calls=fetch_calls,
        cell_up_calls=cell_up_calls,
        cell_down_calls=cell_down_calls,
        unpriv_calls=unpriv_calls,
        layer_cell_calls=layer_cell_calls,
        candidate=_candidate,
    )


def test_a_spec_revision_fills_cores_writer_prompt_from_its_base_policy_in_a_cell_at_its_predecessors_head(
    tmp_path, monkeypatch
):
    """`cli._stack_revise` seeds its cell at a layer's fetched head, or at
    the pinned `base_sha` with no layer. It always reads its prompt and
    gates from the pinned `base_sha`'s own export, never a layer's head,
    the operator's checkout, or the mirror's `HEAD`."""
    from saffron.agents.artifacts import hash_artifact

    monkeypatch.setattr(
        spec_review,
        "draft_faults",
        lambda text, **kwargs: spec_review.DraftFaults(parsed=True, lines=()),
    )

    rig = _spec_session_rig(tmp_path, monkeypatch)
    mirror, bare_sha, base_sha = rig.mirror, rig.bare_sha, rig.base_sha
    repo, out_dir, _candidate = rig.repo, rig.out_dir, rig.candidate
    fetch_calls, cell_up_calls = rig.fetch_calls, rig.cell_up_calls
    cell_down_calls, unpriv_calls = rig.cell_down_calls, rig.unpriv_calls
    layer_cell_calls = rig.layer_cell_calls

    def _turn(text="t", **fields):
        # Unannotated like test_spec_review's `_attempt`, so a str reset type-checks.
        return implement.AttemptResult(
            subtype="success", terminal_reason=None, text=text, **fields
        )

    agent_calls: list[dict] = []

    def _fake_run_agent(
        container,
        *,
        prompt,
        options,
        spec_id,
        timeout_s,
        resume=None,
        emit=None,
        last_cost_usd=0.0,
    ):
        agent_calls.append(
            {
                "container": container,
                "prompt": prompt,
                "options": options,
                "spec_id": spec_id,
                "timeout_s": timeout_s,
                "resume": resume,
                "last_cost_usd": last_cost_usd,
            }
        )
        if spec_id == "SY-2":
            return _turn(
                session_id="s-2",
                num_turns=1,
                cost_usd_est=0.25,
                rate_limit_status="rejected",
                rate_limit_resets_at="soon",
            )
        if resume is not None:
            return _turn(
                session_id="s-1",
                num_turns=1,
                cost_usd_est=0.25,
                structured_output={"spec": "---\nid: SY-1\n---\nrevised"},
            )
        return _turn(session_id="s-1", num_turns=7, cost_usd_est=0.5, text="report")

    monkeypatch.setattr(implement, "run_agent", _fake_run_agent)

    pinned = task.PinnedBase(
        mirror=mirror, url="https://github.com/o/r.git", base_sha=base_sha
    )
    revise = cli._stack_revise(pinned=pinned, repo=repo, out_dir=out_dir)

    assert not (out_dir / "spec-write").exists()

    sy1 = _candidate("SY-1")
    sy2 = _candidate("SY-2", depends_on=["SY-9"])
    layer7 = _candidate("SY-7")
    layer8 = _candidate("SY-8")

    result1 = revise(sy1, None, "spec one\n", "review one")
    result2 = revise(sy2, layer7, "spec two\n", "review two")
    with pytest.raises(package.ParentGone):
        revise(_candidate("SY-3"), layer8, "spec three\n", "review three")

    revised_text = "---\nid: SY-1\n---\nrevised\n"
    assert result1 == spec_review.SpecWriterSession(
        text=revised_text,
        cost_usd=0.75,
        error=None,
        resets_at=None,
        session_id="s-1",
        num_turns=8,
        spec_sha=hash_artifact(revised_text),
    )
    assert result2.text == ""
    assert result2.error is None
    assert result2.resets_at == 1
    assert result2.cost_usd == 0.25

    assert fetch_calls == [
        (mirror, pinned.url, "saffron/SY-7"),
        (mirror, pinned.url, "saffron/SY-8"),
    ]

    assert len(cell_up_calls) == 2
    assert len(cell_down_calls) == 2
    assert [c["tree_base"] for c in cell_up_calls] == [base_sha, "d" * 40]
    for c in cell_up_calls:
        assert c["repo"] == repo
        assert c["mirror"] == mirror
        assert c["thread_env"] == {"X": "base"}
    assert cell_up_calls[0]["gates_dir"] == out_dir / "spec-write" / "SY-1"
    assert cell_up_calls[1]["gates_dir"] == out_dir / "spec-write" / "SY-2"
    for c in cell_up_calls:
        policy_text = (c["gates_dir"] / ".saffron" / "policy.yaml").read_text()
        assert "X: base" in policy_text

    assert len(unpriv_calls) == 2
    assert unpriv_calls == [c["container"] for c in cell_up_calls]

    assert len(layer_cell_calls) == 2
    assert all(call["kwargs"]["spec_session"] is True for call in layer_cell_calls)
    assert [call["fields"].branch for call in layer_cell_calls] == [
        "saffron/SY-1",
        "saffron/SY-2",
    ]

    assert len(agent_calls) == 3
    assert [c["spec_id"] for c in agent_calls] == ["SY-1", "SY-1", "SY-2"]
    assert spec_review.SPEC_WRITER_TIMEOUT_S == 3600
    assert all(c["timeout_s"] == spec_review.SPEC_WRITER_TIMEOUT_S for c in agent_calls)
    assert agent_calls[0]["container"] == cell_up_calls[0]["container"]
    assert agent_calls[1]["container"] == cell_up_calls[0]["container"]
    assert agent_calls[2]["container"] == cell_up_calls[1]["container"]

    assert agent_calls[1]["resume"] == "s-1"
    assert agent_calls[1]["last_cost_usd"] == 0.5
    assert agent_calls[1]["prompt"] == spec_review.SPEC_WRITER_EXTRACT_PROMPT
    assert agent_calls[1]["options"]["output_format"] == spec_review.SPEC_WRITER_FORMAT
    assert agent_calls[0]["resume"] is None
    assert agent_calls[2]["resume"] is None

    for spec_id in ("SY-1", "SY-2"):
        exported = out_dir / "spec-write" / spec_id
        policy, _ = load_policy(exported)
        expected_prompt = spec_review.spec_writer_system_prompt(
            policy, prompts_dir=context.PROMPTS_DIR
        )
        first_call = agent_calls[0] if spec_id == "SY-1" else agent_calls[2]
        assert first_call["options"]["system_prompt"] == expected_prompt
        assert "`base/**`" in expected_prompt
        assert "head/**" not in expected_prompt
        assert "checkout/**" not in expected_prompt
        prompt = first_call["prompt"]
        review_text = "review one" if spec_id == "SY-1" else "review two"
        spec_text = "spec one\n" if spec_id == "SY-1" else "spec two\n"
        tree = base_sha if spec_id == "SY-1" else "d" * 40
        expected_lines = [
            "review: the spec review between the review tags below.",
            f"spec: .saffron/specs/{spec_id}-x.md",
            f"base: {tree}",
            "The checkout is a snapshot of the base.",
            "The text between the spec tags below is the spec's current "
            "text, and it replaces the file at that path.",
            "Keep the spec's id and its exact depends_on.",
            "Raise no budget_usd, max_turns or max_attempts.",
            "A follow-up's revision keeps its touches within its first text's touches.",
        ]
        assert prompt.splitlines()[:8] == expected_lines
        assert prompt.index("<review>") < prompt.index(review_text)
        assert prompt.index(review_text) < prompt.index("</review>")
        assert prompt.index("</review>") < prompt.index("<spec>")
        assert prompt.index("<spec>") < prompt.index(spec_text)
        assert prompt.index(spec_text) < prompt.index("</spec>")
        assert str(tmp_path) not in prompt

    pinned_bare = task.PinnedBase(
        mirror=mirror, url="https://github.com/o/r.git", base_sha=bare_sha
    )
    revise_bare = cli._stack_revise(pinned=pinned_bare, repo=repo, out_dir=out_dir)
    revise_bare(_candidate("SY-4"), None, "spec four\n", "review four")

    expected_bare_prompt = spec_review.spec_writer_system_prompt(
        Policy(), prompts_dir=context.PROMPTS_DIR
    )
    assert agent_calls[-1]["options"]["system_prompt"] == expected_bare_prompt
    assert cell_up_calls[-1]["thread_env"] == {}


def test_a_batch_or_draft_spec_review_keeps_its_text_beside_its_event_log(
    tmp_path, monkeypatch
):
    """A batch's spec review and a draft's spec review both keep a
    failed extraction's text in the directory the spec's event log is
    written to: `<out_dir>/<spec id>.spec-review`. `_stack_review`
    passes that directory to `run_spec_review` as `keep_dir`, and the
    draft's `review` adapter reaches it through `_stack_review`. The
    error `read_spec_review` reads from that session names the kept
    file relative to `out_dir`."""
    rig = _spec_session_rig(tmp_path, monkeypatch)
    mirror, base_sha = rig.mirror, rig.base_sha
    repo, out_dir, _candidate = rig.repo, rig.out_dir, rig.candidate

    def _turn(**fields):
        return implement.AttemptResult(
            subtype="success", terminal_reason=None, text="", **fields
        )

    def _fake_run_agent(
        container,
        *,
        prompt,
        options,
        spec_id,
        timeout_s,
        resume=None,
        emit=None,
        last_cost_usd=0.0,
    ):
        if resume is None:
            return _turn(session_id="s-1", num_turns=7, cost_usd_est=0.5)
        # Both the first extraction turn and its re-ask lack a structured
        # output, so the extraction is refused each time.
        return _turn(
            session_id="s-2", num_turns=2, cost_usd_est=0.25, structured_output=None
        )

    monkeypatch.setattr(implement, "run_agent", _fake_run_agent)

    pinned = task.PinnedBase(
        mirror=mirror, url="https://github.com/o/r.git", base_sha=base_sha
    )
    review = cli._stack_review(pinned=pinned, repo=repo, out_dir=out_dir)

    session = review(_candidate("SY-1"), None)
    read = spec_review.read_spec_review(session)
    assert read.error is not None

    kept_dir = out_dir / "SY-1.spec-review"
    kept_files = list(kept_dir.glob("review-*.md"))
    assert len(kept_files) == 1
    rel = f"SY-1.spec-review/{kept_files[0].name}"
    assert (
        read.error
        == f"not the schema: the turn returned no structured output; review text kept at {rel}"
    )
    assert str(out_dir) not in read.error

    write, draft_review, revise = cli._draft_adapters(
        pinned=pinned, repo=repo, out_dir=out_dir, spec_id="SY-2"
    )
    draft_session = draft_review(".saffron/specs/SY-2.md", "draft text\n")
    draft_read = spec_review.read_spec_review(draft_session)
    assert draft_read.error is not None

    draft_dir = out_dir / "SY-2.spec-review"
    draft_files = list(draft_dir.glob("review-*.md"))
    assert len(draft_files) == 1
    draft_rel = f"SY-2.spec-review/{draft_files[0].name}"
    assert draft_read.error == (
        f"not the schema: the turn returned no structured output; "
        f"review text kept at {draft_rel}"
    )
    assert str(out_dir) not in draft_read.error


def test_a_stack_batch_wires_its_spec_review_and_mint_once_readiness_passes(
    tmp_path, monkeypatch
):
    """`saffron batch --stack` builds `cli._stack_review` and
    `cli._stack_mint` once each, only after readiness pins a base, and
    passes them to `run_stack_batch` as `review` and `mint`. Neither is
    built when readiness fails or `--stack` is absent."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")

    review_calls: list[dict] = []
    mint_calls: list[dict] = []
    review_sentinel = object()
    mint_sentinel = object()

    def _fake_stack_review(**kwargs):
        review_calls.append(kwargs)
        return review_sentinel

    def _fake_stack_mint(**kwargs):
        mint_calls.append(kwargs)
        return mint_sentinel

    monkeypatch.setattr(cli, "_stack_review", _fake_stack_review)
    monkeypatch.setattr(cli, "_stack_mint", _fake_stack_mint)
    monkeypatch.setattr(
        cli, "_resolve_queue", lambda *a, **k: _fake_batch_resolution(tmp_path)
    )

    export_calls: list[tuple] = []

    def _fake_export(mirror, sha, dest):
        export_calls.append((mirror, sha, dest))
        return dest

    monkeypatch.setattr(cli.git_mirror, "export_saffron_dir", _fake_export)

    stack_batch_calls: list[dict] = []

    def _fake_run_stack_batch(candidates, ledger, budget_usd, until, runner, **kwargs):
        stack_batch_calls.append({"ledger": ledger, **kwargs})
        return "DRAINED"

    plain_batch_calls: list[dict] = []

    def _fake_run_batch(candidates, ledger, budget_usd, until, runner, **kwargs):
        plain_batch_calls.append({"ledger": ledger, **kwargs})
        return "DRAINED"

    monkeypatch.setattr(cli, "run_stack_batch", _fake_run_stack_batch)
    monkeypatch.setattr(cli, "run_batch", _fake_run_batch)

    # Case 1: readiness passes, `--stack`.
    _readiness_passes(monkeypatch, tmp_path)
    home1 = tmp_path / "home1"
    assert main(["--home", str(home1), "batch", "--stack"]) == 0

    assert len(review_calls) == 1
    assert len(mint_calls) == 1
    pinned = task.PinnedBase(
        mirror=tmp_path / "pinned-mirror.git",
        url="https://github.com/o/r.git",
        base_sha="a" * 40,
    )
    assert review_calls[0]["pinned"] == pinned
    assert mint_calls[0]["pinned"] == pinned
    assert review_calls[0]["repo"] == tmp_path.resolve()
    assert mint_calls[0]["repo"] == tmp_path.resolve()
    assert review_calls[0]["out_dir"] == home1 / "batches" / "v0"
    assert len(stack_batch_calls) == 1
    assert stack_batch_calls[0]["ledger"] is mint_calls[0]["ledger"]
    assert stack_batch_calls[0]["review"] is review_sentinel
    assert stack_batch_calls[0]["mint"] is mint_sentinel
    assert export_calls == []
    assert plain_batch_calls == []

    # Case 2: readiness fails.
    review_calls.clear()
    mint_calls.clear()
    stack_batch_calls.clear()
    monkeypatch.setattr(
        cli.preflight,
        "check_readiness",
        lambda *a, **k: preflight.Readiness(False, "auth", "token invalid"),
    )
    home2 = tmp_path / "home2"
    main(["--home", str(home2), "batch", "--stack"])

    assert review_calls == []
    assert mint_calls == []
    assert len(stack_batch_calls) == 1
    assert stack_batch_calls[0]["review"] is None
    assert stack_batch_calls[0]["mint"] is None

    # Case 3: `batch` without `--stack`.
    review_calls.clear()
    mint_calls.clear()
    plain_batch_calls.clear()
    _readiness_passes(monkeypatch, tmp_path)
    home3 = tmp_path / "home3"
    assert main(["--home", str(home3), "batch"]) == 0

    assert review_calls == []
    assert mint_calls == []
    assert len(plain_batch_calls) == 1


def test_a_stack_batch_passes_run_stack_batch_its_spec_revision(tmp_path, monkeypatch):
    """`saffron batch --stack` builds `cli._stack_revise` once, with the
    pinned base, the resolved `--repo` and `main`'s `out_dir`, and passes
    it to `run_stack_batch` as `revise`. Readiness failing builds none and
    passes `revise=None`, the way `_stack_review` and `_stack_mint` do."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")

    revise_calls: list[dict] = []
    revise_sentinel = object()

    def _fake_stack_revise(**kwargs):
        revise_calls.append(kwargs)
        return revise_sentinel

    monkeypatch.setattr(cli, "_stack_revise", _fake_stack_revise)
    monkeypatch.setattr(
        cli, "_resolve_queue", lambda *a, **k: _fake_batch_resolution(tmp_path)
    )

    stack_batch_calls: list[dict] = []

    def _fake_run_stack_batch(candidates, ledger, budget_usd, until, runner, **kwargs):
        stack_batch_calls.append({"ledger": ledger, **kwargs})
        return "DRAINED"

    monkeypatch.setattr(cli, "run_stack_batch", _fake_run_stack_batch)

    # Case 1: readiness passes, `--stack`.
    _readiness_passes(monkeypatch, tmp_path)
    home1 = tmp_path / "home1"
    assert main(["--home", str(home1), "batch", "--stack", "--repo", "."]) == 0

    assert len(revise_calls) == 1
    pinned = task.PinnedBase(
        mirror=tmp_path / "pinned-mirror.git",
        url="https://github.com/o/r.git",
        base_sha="a" * 40,
    )
    assert revise_calls[0]["pinned"] == pinned
    assert revise_calls[0]["repo"] == tmp_path.resolve()
    assert revise_calls[0]["out_dir"] == home1 / "batches" / "v0"
    assert len(stack_batch_calls) == 1
    assert stack_batch_calls[0]["revise"] is revise_sentinel

    # Case 2: readiness fails.
    revise_calls.clear()
    stack_batch_calls.clear()
    monkeypatch.setattr(
        cli.preflight,
        "check_readiness",
        lambda *a, **k: preflight.Readiness(False, "auth", "token invalid"),
    )
    home2 = tmp_path / "home2"
    main(["--home", str(home2), "batch", "--stack"])

    assert revise_calls == []
    assert len(stack_batch_calls) == 1
    assert stack_batch_calls[0]["revise"] is None


def test_a_stack_batch_reads_its_stack_base_as_gone_only_when_its_ref_is_missing(
    tmp_path, monkeypatch
):
    """`saffron batch --stack` hands `run_stack_batch` the `stack_base_alive`
    that `cli._stack_base_alive` builds on the pinned base. That callable
    reads the stack base's branch on the remote with `remote_sha`. A
    present branch is true and a missing ref is false. An unreachable
    remote raises `PackageError`, which `_drive` counts as an abort."""
    alive_calls: list[task.PinnedBase] = []
    alive_sentinel = object()

    def _fake_stack_base_alive(pinned_arg):
        alive_calls.append(pinned_arg)
        return alive_sentinel

    stack_batch_calls: list[dict] = []

    def _fake_run_stack_batch(candidates, ledger, budget_usd, until, runner, **kwargs):
        stack_batch_calls.append(kwargs)
        return "DRAINED"

    from saffron import intake
    from saffron.scheduler import StackBase

    pinned = task.PinnedBase(
        mirror=tmp_path / "pinned-mirror.git",
        url="https://github.com/o/r.git",
        base_sha="a" * 40,
    )
    stack_base = StackBase(spec_id="SY-9", task_id=42, branch="saffron/SY-9")
    first = Candidate(
        path=Path("SY-1.md"),
        spec=intake.Spec(id="SY-1", title="t", type="chore", priority=1),
        spec_sha="r" * 64,
        task_id=None,
        stack_base=stack_base,
    )
    seeded: dict[str, object] = {}

    def _capturing(name):
        def _factory(**kwargs):
            seeded[name] = kwargs["stack_base"]
            return object()

        return _factory

    with monkeypatch.context() as m:
        m.chdir(tmp_path)
        m.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")
        m.setattr(cli, "_stack_base_alive", _fake_stack_base_alive)
        m.setattr(
            cli,
            "_resolve_queue",
            lambda *a, **k: _fake_batch_resolution(tmp_path, candidates=[first]),
        )
        m.setattr(cli, "run_stack_batch", _fake_run_stack_batch)
        for name in ("_stack_runner", "_stack_review", "_stack_revise"):
            m.setattr(cli, name, _capturing(name))

        # Case 1: readiness passes, `--stack`. Built once, on the pinned base,
        # and the order's stack base reaches the three seeding callables.
        _readiness_passes(m, tmp_path)
        home1 = tmp_path / "home1"
        assert main(["--home", str(home1), "batch", "--stack"]) == 0

        assert alive_calls == [pinned]
        assert len(stack_batch_calls) == 1
        assert stack_batch_calls[0]["stack_base_alive"] is alive_sentinel
        assert seeded == {
            "_stack_runner": stack_base,
            "_stack_review": stack_base,
            "_stack_revise": stack_base,
        }

        # Case 2: readiness fails. Never built, and `None` reaches the batch.
        alive_calls.clear()
        stack_batch_calls.clear()
        m.setattr(
            cli.preflight,
            "check_readiness",
            lambda *a, **k: preflight.Readiness(False, "auth", "token invalid"),
        )
        home2 = tmp_path / "home2"
        main(["--home", str(home2), "batch", "--stack"])

        assert alive_calls == []
        assert len(stack_batch_calls) == 1
        assert stack_batch_calls[0]["stack_base_alive"] is None

        # Case 3: `batch` without `--stack`. Never built either.
        alive_calls.clear()
        stack_batch_calls.clear()
        _readiness_passes(m, tmp_path)
        home3 = tmp_path / "home3"
        m.setattr(cli, "run_batch", lambda *a, **k: "DRAINED")
        assert main(["--home", str(home3), "batch"]) == 0

        assert alive_calls == []

    # The real one, driven against real git. Unaffected by the faked
    # `real_remote` above, which this block never enters.
    repo = _local_origin(tmp_path)
    present_head = _push_parent_branch(repo, "saffron/SY-9000")
    mirror, url = _mirror_of(tmp_path, repo)
    real_pinned = task.PinnedBase(mirror=mirror, url=url, base_sha="a" * 40)
    real_alive = cli._stack_base_alive(real_pinned)

    assert real_alive("saffron/SY-9000") is True
    assert real_alive("saffron/SY-missing") is False
    assert _rev_parse(repo, "saffron/SY-9000") == present_head

    unreachable = task.PinnedBase(
        mirror=mirror,
        url=str(tmp_path / "no-such-remote.git"),
        base_sha="a" * 40,
    )
    unreachable_alive = cli._stack_base_alive(unreachable)
    with pytest.raises(package.PackageError):
        unreachable_alive("saffron/SY-9000")


def test_a_stack_batch_passes_run_stack_batch_its_citation_check(tmp_path, monkeypatch):
    """`saffron batch --stack` builds `cli._stack_cite` once readiness
    pins a base. It passes the pinned base and the order's stack base,
    and hands it and `cli._stack_review` one shared `heads` object. It
    passes the adapter to `run_stack_batch` as `cite`. A failed readiness
    builds none and passes `cite=None`. A batch without `--stack` never
    builds it."""
    from saffron import intake
    from saffron.scheduler import StackBase

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")

    review_calls: list[dict] = []
    cite_calls: list[dict] = []
    review_sentinel = object()
    cite_sentinel = object()

    def _fake_stack_review(**kwargs):
        review_calls.append(kwargs)
        return review_sentinel

    def _fake_stack_cite(**kwargs):
        cite_calls.append(kwargs)
        return cite_sentinel

    monkeypatch.setattr(cli, "_stack_review", _fake_stack_review)
    monkeypatch.setattr(cli, "_stack_cite", _fake_stack_cite)

    stack_base = StackBase(spec_id="SY-9", task_id=42, branch="saffron/SY-9")
    first = Candidate(
        path=Path("SY-1.md"),
        spec=intake.Spec(id="SY-1", title="t", type="chore", priority=1),
        spec_sha="r" * 64,
        task_id=None,
        stack_base=stack_base,
    )
    monkeypatch.setattr(
        cli,
        "_resolve_queue",
        lambda *a, **k: _fake_batch_resolution(tmp_path, candidates=[first]),
    )

    stack_batch_calls: list[dict] = []

    def _fake_run_stack_batch(candidates, ledger, budget_usd, until, runner, **kwargs):
        stack_batch_calls.append({"ledger": ledger, **kwargs})
        return "DRAINED"

    plain_batch_calls: list[dict] = []

    def _fake_run_batch(candidates, ledger, budget_usd, until, runner, **kwargs):
        plain_batch_calls.append({"ledger": ledger, **kwargs})
        return "DRAINED"

    monkeypatch.setattr(cli, "run_stack_batch", _fake_run_stack_batch)
    monkeypatch.setattr(cli, "run_batch", _fake_run_batch)

    # Case 1: readiness passes, `--stack`.
    _readiness_passes(monkeypatch, tmp_path)
    home1 = tmp_path / "home1"
    assert main(["--home", str(home1), "batch", "--stack"]) == 0

    assert len(cite_calls) == 1
    pinned = task.PinnedBase(
        mirror=tmp_path / "pinned-mirror.git",
        url="https://github.com/o/r.git",
        base_sha="a" * 40,
    )
    assert cite_calls[0]["pinned"] == pinned
    assert cite_calls[0]["stack_base"] == stack_base
    assert len(stack_batch_calls) == 1
    assert stack_batch_calls[0]["cite"] is cite_sentinel

    heads = cite_calls[0]["heads"]
    assert isinstance(heads, dict)
    assert len(review_calls) == 1
    assert review_calls[0]["heads"] is heads
    assert plain_batch_calls == []

    # Case 2: readiness fails.
    cite_calls.clear()
    review_calls.clear()
    stack_batch_calls.clear()
    monkeypatch.setattr(
        cli.preflight,
        "check_readiness",
        lambda *a, **k: preflight.Readiness(False, "auth", "token invalid"),
    )
    home2 = tmp_path / "home2"
    main(["--home", str(home2), "batch", "--stack"])

    assert cite_calls == []
    assert len(stack_batch_calls) == 1
    assert stack_batch_calls[0]["cite"] is None

    # Case 3: `batch` without `--stack`.
    cite_calls.clear()
    stack_batch_calls.clear()
    plain_batch_calls.clear()
    _readiness_passes(monkeypatch, tmp_path)
    home3 = tmp_path / "home3"
    assert main(["--home", str(home3), "batch"]) == 0

    assert cite_calls == []
    assert len(plain_batch_calls) == 1


def test_a_review_reads_a_recorded_text_and_a_revision_starts_from_the_queued_file(
    tmp_path, monkeypatch
):
    """`cli._stack_review`'s callable takes an optional keyword
    `spec_text`, adding it in `<spec>` tags beside a sentence naming a
    scope blocker. `cli._stack_revise`, handed `None`, reads
    `.saffron/specs/` at the pinned base through `git_mirror.file_at`,
    never a layer's head or the checkout. It raises `ValueError` before
    any cell for a path absent there."""
    monkeypatch.setattr(
        spec_review,
        "draft_faults",
        lambda text, **kwargs: spec_review.DraftFaults(parsed=True, lines=()),
    )

    rig = _spec_session_rig(tmp_path, monkeypatch, ".saffron/specs/SY-1-x.md")
    prompts: list[str] = []

    def _fake_run_agent(
        container,
        *,
        prompt,
        options,
        spec_id,
        timeout_s,
        resume=None,
        emit=None,
        last_cost_usd=0.0,
    ):
        prompts.append(prompt)
        if resume is None:
            structured = None
        elif options.get("output_format") is spec_review.SPEC_REVIEW_FORMAT:
            structured = {"findings": []}
        else:
            structured = {"spec": "ignored"}
        return implement.AttemptResult(
            subtype="success",
            terminal_reason=None,
            text="",
            session_id=f"s-{len(prompts)}",
            num_turns=1,
            cost_usd_est=0.1,
            is_error=False,
            bound="",
            rate_limit_status=None,
            rate_limit_resets_at=None,
            structured_output=structured,
        )

    monkeypatch.setattr(implement, "run_agent", _fake_run_agent)

    pinned = task.PinnedBase(
        mirror=rig.mirror, url="https://github.com/o/r.git", base_sha=rig.base_sha
    )
    review = cli._stack_review(pinned=pinned, repo=rig.repo, out_dir=rig.out_dir)
    revise = cli._stack_revise(pinned=pinned, repo=rig.repo, out_dir=rig.out_dir)

    sy1 = rig.candidate("SY-1")
    layer7 = rig.candidate("SY-7")
    sy5 = rig.candidate("SY-5")

    review(sy1, None)
    review(sy1, None, spec_text="revised\n")

    revise(sy1, None, None, "rt")
    revise(sy1, layer7, None, "rt")
    revise(sy1, None, "given\n", "rt")

    first_review_prompt, second_review_prompt = prompts[0], prompts[2]
    assert second_review_prompt.startswith(first_review_prompt)
    assert "<spec>\nrevised\n\n</spec>" in second_review_prompt
    assert "review that text" in second_review_prompt
    assert "scope blocker" in second_review_prompt
    assert "<spec>" not in first_review_prompt
    assert "review that text" not in first_review_prompt
    assert "scope blocker" not in first_review_prompt

    writer_prompts = [prompts[4], prompts[6], prompts[8]]
    for prompt in writer_prompts[:2]:
        assert "<spec>\nqueued at base\n\n</spec>" in prompt
    assert "<spec>\ngiven\n\n</spec>" in writer_prompts[2]
    for prompt in writer_prompts:
        assert "at head" not in prompt
        assert "in the checkout" not in prompt
        assert "None" not in prompt

    before = len(rig.cell_up_calls)
    with pytest.raises(ValueError, match=r"\.saffron/specs/SY-5-x\.md"):
        revise(sy5, None, None, "rt")
    assert len(rig.cell_up_calls) == before


def test_a_stack_batchs_citation_check_resolves_at_the_commit_its_review_reads(
    tmp_path, monkeypatch
):
    """`cli._stack_cite`'s callable resolves the same commit `_stack_review`
    would seed its cell at: a layer's branch fetched fresh, else the stack
    base's, else the pinned `base_sha` with no fetch at all. The text it
    hands the check is the recorded `spec_text` when given, else the
    queued file read at `base_sha`. It is never a fetched head and never
    read from the operator's checkout. A queued file absent there raises
    `ValueError` naming the path, before the check runs."""
    from saffron.scheduler import StackBase

    rig = _spec_session_rig(tmp_path, monkeypatch, ".saffron/specs/SY-1-x.md")
    mirror, base_sha = rig.mirror, rig.base_sha
    fetch_calls = rig.fetch_calls

    real_head = _rev_parse(mirror, "HEAD")

    def _fake_fetch(mirror_arg, url_arg, branch):
        fetch_calls.append((mirror_arg, url_arg, branch))
        if branch == "saffron/SY-8":
            raise package.ParentGone("gone")
        return real_head

    monkeypatch.setattr(package, "fetch_parent_branch", _fake_fetch)

    check_calls: list[tuple] = []

    def _fake_citation_defects(mirror_arg, commit, text):
        check_calls.append((mirror_arg, commit, text))
        return []

    monkeypatch.setattr(cli, "citation_defects", _fake_citation_defects)

    stack_base = StackBase(spec_id="SY-9", task_id=42, branch="saffron/SY-9")
    pinned = task.PinnedBase(
        mirror=mirror, url="https://github.com/o/r.git", base_sha=base_sha
    )

    sy1 = rig.candidate("SY-1")
    layer7 = rig.candidate("SY-7")

    monkeypatch.chdir(rig.repo)

    cite_with_base = cli._stack_cite(pinned=pinned, stack_base=stack_base)
    cite_without_base = cli._stack_cite(pinned=pinned)

    # A layer, with a stack base built in too: the layer still outranks it.
    cite_with_base(sy1, layer7, None)
    assert fetch_calls[-1] == (mirror, pinned.url, "saffron/SY-7")
    assert check_calls[-1] == (mirror, real_head, "queued at base\n")

    # A layer, no stack base built in: the same layer branch is fetched.
    cite_without_base(sy1, layer7, None)
    assert fetch_calls[-1] == (mirror, pinned.url, "saffron/SY-7")
    assert check_calls[-1] == (mirror, real_head, "queued at base\n")

    # No layer, a stack base: its own branch is fetched instead.
    cite_with_base(sy1, None, None)
    assert fetch_calls[-1] == (mirror, pinned.url, "saffron/SY-9")
    assert check_calls[-1] == (mirror, real_head, "queued at base\n")

    # No layer, no stack base: the pinned base, with no fetch at all.
    before = len(fetch_calls)
    cite_without_base(sy1, None, None)
    assert len(fetch_calls) == before
    assert check_calls[-1] == (mirror, base_sha, "queued at base\n")

    # A queued file absent at `base_sha` raises before the check runs.
    sy5 = rig.candidate("SY-5")
    before_checks = len(check_calls)
    with pytest.raises(ValueError, match=r"\.saffron/specs/SY-5-x\.md"):
        cite_without_base(sy5, None, None)
    assert len(check_calls) == before_checks

    # The same candidate, with a recorded text, reaches the check with no raise.
    cite_without_base(sy5, None, "recorded text\n")
    assert check_calls[-1] == (mirror, base_sha, "recorded text\n")

    # The raise still comes first even with a layer whose own fetch would
    # raise: the missing file is checked before any fetch is attempted.
    layer8 = rig.candidate("SY-8")
    before_fetches = len(fetch_calls)
    with pytest.raises(ValueError, match=r"\.saffron/specs/SY-5-x\.md"):
        cite_without_base(sy5, layer8, None)
    assert len(fetch_calls) == before_fetches


def test_a_stack_batchs_citation_check_returns_the_text_it_checked(
    tmp_path, monkeypatch
):
    """`cli._stack_cite`'s callable returns the text it checked, the
    defects `citation_defects` returned for it unchanged, and the held
    map. Handed `None`, the held map comes from `citations_held_at`, at
    the commit that last changed the spec file. That commit is read in
    the rig's original `base_sha`'s own history, never in a later
    `base_sha` that leaves the file alone. Handed a text, it never calls
    `citations_held_at`, and returns an empty held map."""
    rig = _spec_session_rig(tmp_path, monkeypatch, ".saffron/specs/SY-1-x.md")
    mirror, own_base_sha = rig.mirror, rig.base_sha

    _git(mirror, "checkout", "-q", own_base_sha)
    (mirror / "other.txt").write_text("extra\n")
    _git(mirror, "add", "-A")
    _git(mirror, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "extra")
    later_base_sha = _rev_parse(mirror, "HEAD")

    from saffron.spec_citations import CitationDefect

    real_citation_defects = cli.citation_defects
    defects_calls: list[tuple] = []

    def _spy_citation_defects(mirror_arg, commit, text):
        defects_calls.append((mirror_arg, commit, text))
        return real_citation_defects(mirror_arg, commit, text)

    held_calls: list[tuple] = []

    def _fake_citations_held_at(mirror_arg, commit, text, *, tokens_at=None):
        held_calls.append((mirror_arg, commit, text, tokens_at))
        return {7: "sentinel"}

    monkeypatch.setattr(cli, "citation_defects", _spy_citation_defects)
    monkeypatch.setattr(cli, "citations_held_at", _fake_citations_held_at)

    pinned = task.PinnedBase(
        mirror=mirror, url="https://github.com/o/r.git", base_sha=later_base_sha
    )
    sy1 = rig.candidate("SY-1")
    cite = cli._stack_cite(pinned=pinned)

    text, defects, held = cite(sy1, None, None)
    assert text == "queued at base\n"
    assert defects == []
    assert held == {7: "sentinel"}
    assert defects_calls == [(mirror, later_base_sha, "queued at base\n")]
    assert held_calls == [(mirror, own_base_sha, "queued at base\n", later_base_sha)]

    # ".md" is a suffix the rig's tree already carries (the spec file
    # itself), so this backtick is read as a path, never as plain prose.
    cited_text = "See `gone.md:1` here.\n"
    text, defects, held = cite(sy1, None, cited_text)
    assert text == cited_text
    assert len(defects) == 1
    assert isinstance(defects[0], CitationDefect)
    assert defects[0].line == f"gone.md:1: no such file at {later_base_sha}"
    assert held == {}
    assert len(held_calls) == 1


def test_a_stack_batchs_citation_check_and_spec_review_read_one_fetch(
    tmp_path, monkeypatch
):
    """A cite and the review right after it, for the same candidate and
    layer, share one fetch: the cite adapter fetches, and the review reads
    that commit with no fetch of its own. A review whose layer or candidate
    differs, or a second review with no cite between them, fetches again."""
    from saffron.scheduler import StackBase

    rig = _spec_session_rig(tmp_path, monkeypatch)
    mirror, base_sha = rig.mirror, rig.base_sha
    repo, out_dir = rig.repo, rig.out_dir
    fetch_calls, cell_up_calls = rig.fetch_calls, rig.cell_up_calls

    def _fake_fetch(mirror_arg, url_arg, branch):
        fetch_calls.append((mirror_arg, url_arg, branch))
        return f"{branch}-head"

    monkeypatch.setattr(package, "fetch_parent_branch", _fake_fetch)

    def _fake_run_agent(
        container,
        *,
        prompt,
        options,
        spec_id,
        timeout_s,
        resume=None,
        emit=None,
        last_cost_usd=0.0,
    ):
        return implement.AttemptResult(
            session_id="sid",
            subtype="success",
            terminal_reason=None,
            num_turns=1,
            cost_usd_est=0.0,
            rate_limit_status="rejected",
        )

    monkeypatch.setattr(implement, "run_agent", _fake_run_agent)

    def _fake_run_spec_review(container, *, system_prompt, prompt, agent, **kwargs):
        agent(container, prompt="x", options={})
        return object()

    monkeypatch.setattr(spec_review, "run_spec_review", _fake_run_spec_review)

    def _fake_citation_defects(mirror_arg, commit, text):
        return []

    monkeypatch.setattr(cli, "citation_defects", _fake_citation_defects)

    pinned = task.PinnedBase(
        mirror=mirror, url="https://github.com/o/r.git", base_sha=base_sha
    )
    c = rig.candidate("SY-2")
    d = rig.candidate("SY-3")
    layer_a = rig.candidate("SY-7")
    layer_b = rig.candidate("SY-8")
    stack_base = StackBase(spec_id="SY-9", task_id=42, branch="saffron/SY-9")

    def _pair(sb=None):
        heads: dict = {}
        cite = cli._stack_cite(pinned=pinned, stack_base=sb, heads=heads)
        review = cli._stack_review(
            pinned=pinned,
            repo=repo,
            out_dir=out_dir,
            stack_base=sb,
            heads=heads,
        )
        return cite, review

    # A layer, no stack base: one fetch, and the cell starts where the
    # check was handed.
    fetch_calls.clear()
    cite, review = _pair()
    cite(c, layer_a, "t\n")
    review(c, layer_a)
    assert fetch_calls == [(mirror, pinned.url, "saffron/SY-7")]
    assert cell_up_calls[-1]["tree_base"] == "saffron/SY-7-head"

    # No layer, a stack base: one fetch of its branch instead, same sharing.
    fetch_calls.clear()
    cite, review = _pair(stack_base)
    cite(c, None, "t\n")
    review(c, None)
    assert fetch_calls == [(mirror, pinned.url, "saffron/SY-9")]
    assert cell_up_calls[-1]["tree_base"] == "saffron/SY-9-head"

    # Another layer: the review's own branch is fetched too.
    fetch_calls.clear()
    cite, review = _pair()
    cite(c, layer_a, "t\n")
    review(c, layer_b)
    assert fetch_calls == [
        (mirror, pinned.url, "saffron/SY-7"),
        (mirror, pinned.url, "saffron/SY-8"),
    ]

    # Another candidate, same layer: the sharing does not cross candidates.
    fetch_calls.clear()
    cite, review = _pair()
    cite(c, layer_a, "t\n")
    review(d, layer_a)
    assert fetch_calls == [
        (mirror, pinned.url, "saffron/SY-7"),
        (mirror, pinned.url, "saffron/SY-7"),
    ]

    # A second review, with no cite between them: it fetches again.
    fetch_calls.clear()
    cite, review = _pair()
    cite(c, layer_a, "t\n")
    review(c, layer_a)
    review(c, layer_a)
    assert fetch_calls == [
        (mirror, pinned.url, "saffron/SY-7"),
        (mirror, pinned.url, "saffron/SY-7"),
    ]


def _default_spec_session_emit(event):
    """`run_agent`'s own default `emit`, reproduced for the fake below. It
    prints `describe(event)` and writes no log, so a call this test leaves
    unpatched still only prints, the shape `b-4e1b6d` names as wrong."""
    print(describe(event))


def test_a_stack_batchs_spec_sessions_reach_the_follower_by_phase_across_rounds(
    tmp_path, monkeypatch, capsys
):
    """`cli._stack_review` and `cli._stack_revise` each pass their
    `partial(implement.run_agent, ...)` an `emit` built from
    `cli._spec_session_emit`. Every event of a spec review or spec writer
    session lands directly under `out_dir`, in `<spec id>.spec-review` or
    `<spec id>.spec-write`, as well as on stdout. A later session appends to
    the same log rather than replacing it, and `watch.follow_every_task`
    follows both across sessions, prefixed by directory name (`b-4e1b6d`)."""
    from saffron import watch
    from saffron.events import Agent

    rig = _spec_session_rig(tmp_path, monkeypatch, ".saffron/specs/SY-1-x.md")
    rig.out_dir.mkdir()

    spec_ids: list[str] = []

    def _fake_run_agent(
        container,
        *,
        prompt,
        options,
        spec_id,
        timeout_s,
        resume=None,
        emit=_default_spec_session_emit,
        last_cost_usd=0.0,
    ):
        n = len(spec_ids) + 1
        spec_ids.append(spec_id)
        for letter in ("a", "b"):
            emit(
                Agent(
                    timestamp=0.0,
                    spec_id=spec_id,
                    raw=False,
                    event={"type": "text", "text": f"call {n}{letter}"},
                )
            )
        return implement.AttemptResult(
            session_id=f"s-{n}",
            subtype="success",
            terminal_reason=None,
            num_turns=1,
            cost_usd_est=0.1,
            rate_limit_status="rejected",
            rate_limit_resets_at=None,
        )

    monkeypatch.setattr(implement, "run_agent", _fake_run_agent)

    pinned = task.PinnedBase(
        mirror=rig.mirror, url="https://github.com/o/r.git", base_sha=rig.base_sha
    )
    review = cli._stack_review(pinned=pinned, repo=rig.repo, out_dir=rig.out_dir)
    revise = cli._stack_revise(pinned=pinned, repo=rig.repo, out_dir=rig.out_dir)

    sy1 = rig.candidate("SY-1")
    sy2 = rig.candidate("SY-2")
    layer7 = rig.candidate("SY-7")

    sleeps: list[int] = []

    def _sleep(_interval):
        sleeps.append(1)
        poll = len(sleeps)
        if poll == 1:
            review(sy1, None)
            revise(sy1, None, None, "rt")
            review(sy1, None, spec_text="revised\n")
            return True
        if poll == 2:
            revise(sy1, layer7, "given\n", "rt")
            review(sy2, layer7)
            return True
        return False

    lines = list(watch.follow_every_task(rig.out_dir, sleep=_sleep))

    assert spec_ids == ["SY-1", "SY-1", "SY-1", "SY-1", "SY-2"]

    assert lines == [
        "SY-1.spec-review agent: call 1a",
        "SY-1.spec-review agent: call 1b",
        "SY-1.spec-review agent: call 3a",
        "SY-1.spec-review agent: call 3b",
        "SY-1.spec-write agent: call 2a",
        "SY-1.spec-write agent: call 2b",
        "SY-1.spec-write agent: call 4a",
        "SY-1.spec-write agent: call 4b",
        "SY-2.spec-review agent: call 5a",
        "SY-2.spec-review agent: call 5b",
    ]

    printed = capsys.readouterr().out
    agent_lines = [line for line in printed.splitlines() if line.startswith("agent: ")]
    assert agent_lines == [
        "agent: call 1a",
        "agent: call 1b",
        "agent: call 2a",
        "agent: call 2b",
        "agent: call 3a",
        "agent: call 3b",
        "agent: call 4a",
        "agent: call 4b",
        "agent: call 5a",
        "agent: call 5b",
    ]


def test_a_stack_batchs_end_review_and_follow_up_writer_reach_the_follower_by_batch(
    tmp_path, monkeypatch, capsys
):
    """`cli._stack_end_review` passes its `emit` straight to
    `end_review.run_end_review`, never bound into the agent's `partial`:
    `review.run_lens` always passes its own `emit` at the call site. The
    follow-up writer binds `emit` into its agent's `partial` instead, since
    `run_spec_writer` calls agent with no `emit` keyword. Both reuse
    `cli._spec_session_emit`, so every event lands in `<batch key>.end-review`
    or `<batch key>.follow-ups` under `out_dir`, and on stdout too. A later
    pass for the same batch key appends to the same log. `watch.follow_every_task`
    follows both, prefixed by directory name (`b-e7b6a2`)."""
    from saffron import watch
    from saffron.events import Agent

    rig = _spec_session_rig(tmp_path, monkeypatch)
    rig.out_dir.mkdir()

    ledger = Ledger(tmp_path / "ledger.db")
    pinned_url = "https://github.com/o/r.git"
    ledger.upsert_repo("r", pinned_url, str(rig.mirror), policy_sha=None)

    pinned = task.PinnedBase(mirror=rig.mirror, url=pinned_url, base_sha=rig.base_sha)

    spec_ids: list[str] = []

    def _fake_run_agent(
        container,
        *,
        prompt,
        options,
        spec_id,
        timeout_s,
        resume=None,
        emit=_default_spec_session_emit,
        last_cost_usd=0.0,
    ):
        n = len(spec_ids) + 1
        spec_ids.append(spec_id)
        emit(
            Agent(
                timestamp=0.0,
                spec_id=spec_id,
                raw=False,
                event={"type": "text", "text": f"call {n}"},
            )
        )
        return implement.AttemptResult(
            session_id=f"s-{n}",
            subtype="success",
            terminal_reason=None,
            num_turns=1,
            cost_usd_est=0.1,
            rate_limit_status="rejected",
            rate_limit_resets_at=None,
        )

    monkeypatch.setattr(implement, "run_agent", _fake_run_agent)

    def _fake_run_end_review(
        ledger_arg,
        batch_key,
        reserve_usd,
        specs,
        *,
        mirror,
        open_cell,
        context_md,
        claude_md,
        prompts_dir,
        max_turns,
        budget_usd,
        agent,
        resolve,
        emit=_default_spec_session_emit,
    ):
        for lens in ("join", *end_review.END_LENSES):
            with pytest.raises(session.RateLimited):
                review.run_lens(
                    "container",
                    lens=lens,
                    system_prompt="p",
                    max_turns=1,
                    budget_usd=1.0,
                    agent=agent,
                    spec_id=f"end-review-{batch_key}",
                    emit=emit,
                )
        return end_review.StackReview(join=None, layers=[], fields={})

    monkeypatch.setattr(end_review, "run_end_review", _fake_run_end_review)

    def _fake_write_follow_ups(ledger_arg, stack, *, write, **kwargs):
        write(_follow_up_group("k-top", "src/a.py", ["one"]), "prompt")
        return []

    monkeypatch.setattr(follow_up, "write_follow_ups", _fake_write_follow_ups)
    monkeypatch.setattr(cli, "writer_left", lambda *a, **k: 5.0)

    end_review_fn = cli._stack_end_review(
        pinned=pinned, repo=rig.repo, ledger=ledger, out_dir=rig.out_dir
    )
    follow_ups_fn = cli._stack_follow_ups(
        pinned=pinned,
        repo=rig.repo,
        ledger=ledger,
        out_dir=rig.out_dir,
        cap_usd=5.0,
        pooled=[],
    )

    def _stack_for_follow_ups() -> end_review.StackReview:
        return end_review.StackReview(
            join=None,
            layers=[end_review.LayerReview("k-top", [])],
            fields={
                "k-top": end_review.LayerFields(
                    spec_id="SY-1",
                    branch="saffron/SY-1",
                    pr_url="",
                    base=rig.base_sha,
                    head=rig.base_sha,
                    known="",
                    diff_base=rig.base_sha,
                )
            },
        )

    sleeps: list[int] = []

    def _sleep(_interval):
        sleeps.append(1)
        poll = len(sleeps)
        if poll == 1:
            end_review_fn("7", 10.0, {})
            follow_ups_fn("7", _stack_for_follow_ups())
            return True
        if poll == 2:
            end_review_fn("7", 10.0, {})
            follow_ups_fn("7", _stack_for_follow_ups())
            end_review_fn("8", 10.0, {})
            follow_ups_fn("8", _stack_for_follow_ups())
            return True
        return False

    lines = list(watch.follow_every_task(rig.out_dir, sleep=_sleep))

    assert spec_ids == [
        "end-review-7",
        "end-review-7",
        "end-review-7",
        "follow-up-SY-1",
        "end-review-7",
        "end-review-7",
        "end-review-7",
        "follow-up-SY-1",
        "end-review-8",
        "end-review-8",
        "end-review-8",
        "follow-up-SY-1",
    ]

    assert lines == [
        "7.end-review agent: call 1",
        "7.end-review agent: call 2",
        "7.end-review agent: call 3",
        "7.follow-ups agent: call 4",
        "7.end-review agent: call 5",
        "7.end-review agent: call 6",
        "7.end-review agent: call 7",
        "7.follow-ups agent: call 8",
        "8.end-review agent: call 9",
        "8.end-review agent: call 10",
        "8.end-review agent: call 11",
        "8.follow-ups agent: call 12",
    ]

    printed = capsys.readouterr().out
    agent_lines = [line for line in printed.splitlines() if line.startswith("agent: ")]
    assert agent_lines == [f"agent: call {n}" for n in range(1, 13)]


def test_a_stack_batch_holds_the_writer_share_and_passes_its_follow_up_writer(
    tmp_path, monkeypatch, capsys
):
    """`saffron batch --stack --budget N` holds `N * follow_up.WRITER_SHARE`
    back for the spec writer, beside the reserve. It builds `_stack_follow_ups`
    once, only once readiness and the scan both pass, and passes it and
    `writer_usd` to `run_stack_batch`. Readiness failing builds no callable
    and still passes the same `writer_usd`."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(follow_up, "WRITER_SHARE", 0.125)
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")
    monkeypatch.setattr(
        cli, "_resolve_queue", lambda *a, **k: _fake_batch_resolution(tmp_path)
    )

    sentinel = object()
    follow_ups_builds: list[dict] = []

    def _fake_stack_follow_ups(**kwargs):
        follow_ups_builds.append(kwargs)
        return sentinel

    monkeypatch.setattr(cli, "_stack_follow_ups", _fake_stack_follow_ups)

    end_review_sentinel = object()
    end_review_builds: list[dict] = []

    def _fake_stack_end_review(**kwargs):
        end_review_builds.append(kwargs)
        return end_review_sentinel

    monkeypatch.setattr(cli, "_stack_end_review", _fake_stack_end_review)

    run_stack_batch_calls: list[dict] = []

    def _fake_run_stack_batch(candidates, ledger, budget_usd, until, runner, **kwargs):
        run_stack_batch_calls.append(
            {"ledger": ledger, "budget_usd": budget_usd, **kwargs}
        )
        return "DRAINED"

    monkeypatch.setattr(cli, "run_stack_batch", _fake_run_stack_batch)

    # Case 1: readiness passes.
    _readiness_passes(monkeypatch, tmp_path)
    home1 = tmp_path / "home1"
    assert main(["--home", str(home1), "batch", "--stack", "--budget", "42"]) == 0

    printed = capsys.readouterr().out
    assert "budget $42.00, reserve $10.50, writer $5.25, until none" in printed

    assert len(run_stack_batch_calls) == 1
    call = run_stack_batch_calls[0]
    assert call["budget_usd"] == 42.0
    assert call["reserve_usd"] == 10.5
    assert call["writer_usd"] == 5.25
    assert call["follow_ups"] is sentinel

    assert len(follow_ups_builds) == 1
    built = follow_ups_builds[0]
    pinned = task.PinnedBase(
        mirror=tmp_path / "pinned-mirror.git",
        url="https://github.com/o/r.git",
        base_sha="a" * 40,
    )
    assert built["pinned"] == pinned
    assert built["repo"] == tmp_path.resolve()
    assert built["ledger"] is call["ledger"]
    assert built["out_dir"] == home1 / "batches" / "v0"
    assert built["cap_usd"] == 5.25
    assert built["pooled"] == []

    assert len(end_review_builds) == 1
    assert end_review_builds[0]["out_dir"] == home1 / "batches" / "v0"

    # Case 2: readiness fails.
    follow_ups_builds.clear()
    run_stack_batch_calls.clear()
    monkeypatch.setattr(
        cli.preflight,
        "check_readiness",
        lambda *a, **k: preflight.Readiness(False, "auth", "token invalid"),
    )
    home2 = tmp_path / "home2"
    main(["--home", str(home2), "batch", "--stack", "--budget", "42"])

    assert follow_ups_builds == []
    assert len(run_stack_batch_calls) == 1
    assert run_stack_batch_calls[0]["follow_ups"] is None
    assert run_stack_batch_calls[0]["writer_usd"] == 5.25


def test_a_deferred_stack_batch_hands_run_stack_batch_no_end_review_follow_ups_or_finish(
    tmp_path, monkeypatch, capsys
):
    """`saffron batch --stack --defer-end-review` hands `run_stack_batch` a
    deferring `end_review` built beside `_stack_end_review`, never that
    callable itself, and opens no cell. `follow_ups` and `finish` are
    `None`. Every other keyword stays exactly as a batch without the flag
    holds it, over the same reserve and writer shares. Readiness failing
    hands `end_review=None` and writes no deferral file."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(follow_up, "WRITER_SHARE", 0.125)
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")
    monkeypatch.setattr(
        cli, "_resolve_queue", lambda *a, **k: _fake_batch_resolution(tmp_path)
    )

    end_review_calls: list[dict] = []
    run_end_review_calls: list[tuple] = []
    monkeypatch.setattr(
        cli,
        "_stack_end_review",
        lambda **kwargs: end_review_calls.append(kwargs) or (lambda *a: None),
    )
    monkeypatch.setattr(
        cli.end_review,
        "run_end_review",
        lambda *a, **k: run_end_review_calls.append((a, k)),
    )

    run_stack_batch_calls: list[dict] = []

    def _fake_run_stack_batch(candidates, ledger, budget_usd, until, runner, **kwargs):
        run_stack_batch_calls.append(kwargs)
        if kwargs["end_review"] is not None:
            kwargs["end_review"]("7", 10.5, {})
        return "DRAINED"

    monkeypatch.setattr(cli, "run_stack_batch", _fake_run_stack_batch)

    # Case 1: readiness passes.
    _readiness_passes(monkeypatch, tmp_path)
    home1 = tmp_path / "home1"
    assert (
        main(
            [
                "--home",
                str(home1),
                "batch",
                "--stack",
                "--defer-end-review",
                "--budget",
                "42",
            ]
        )
        == 0
    )

    assert end_review_calls == []
    assert run_end_review_calls == []
    assert len(run_stack_batch_calls) == 1
    call = run_stack_batch_calls[0]
    assert call["follow_ups"] is None
    assert call["finish"] is None
    assert call["review"] is not None
    assert call["cite"] is not None
    assert call["mint"] is not None
    assert call["revise"] is not None
    assert call["open_prs"] is not None
    assert call["stack_base_alive"] is not None
    assert call["reserve_usd"] == 10.5
    assert call["writer_usd"] == 5.25

    # Case 2: readiness fails.
    run_stack_batch_calls.clear()
    monkeypatch.setattr(
        cli.preflight,
        "check_readiness",
        lambda *a, **k: preflight.Readiness(False, "auth", "token invalid"),
    )
    home2 = tmp_path / "home2"
    main(
        [
            "--home",
            str(home2),
            "batch",
            "--stack",
            "--defer-end-review",
            "--budget",
            "42",
        ]
    )

    assert len(run_stack_batch_calls) == 1
    assert run_stack_batch_calls[0]["end_review"] is None
    assert list(home2.rglob("deferred.json")) == []


def test_a_deferred_end_review_writes_what_saffron_finish_reads_and_names_the_command(
    tmp_path, monkeypatch, capsys
):
    """The deferring callable writes `deferred.json` into the batch tree's
    `finish/<batch key>/`, the directory `_stack_finish` writes
    `findings.json` into, with exactly the eight keys `SA-0305` reads. Each
    spec round-trips through `Spec.model_validate` to an equal `Spec` with
    the same `model_fields_set`. It then prints a line naming the batch id,
    the reserve and the `saffron finish` command."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(follow_up, "WRITER_SHARE", 0.125)
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")
    monkeypatch.setattr(
        cli, "_resolve_queue", lambda *a, **k: _fake_batch_resolution(tmp_path)
    )

    spec_a = intake.Spec(
        id="SY-1",
        title="t",
        type="chore",
        acceptance=[intake.Criterion(claim="c", witness="tests/test_a.py::test_a")],
    )
    spec_b = intake.Spec(id="SY-2", title="t2", type="chore", priority=3)

    def _fake_run_stack_batch(candidates, ledger, budget_usd, until, runner, **kwargs):
        kwargs["end_review"]("7", 3.25, {spec_a.id: spec_a, spec_b.id: spec_b})
        return "DRAINED"

    monkeypatch.setattr(cli, "run_stack_batch", _fake_run_stack_batch)

    _readiness_passes(monkeypatch, tmp_path)
    home = tmp_path / "home"
    assert (
        main(
            [
                "--home",
                str(home),
                "batch",
                "--stack",
                "--defer-end-review",
                "--budget",
                "42",
            ]
        )
        == 0
    )

    dest = home / "batches" / "v0" / "finish" / "7" / "deferred.json"
    data = json.loads(dest.read_text())

    assert set(data) == {
        "batch_id",
        "reserve_usd",
        "writer_usd",
        "base_sha",
        "url",
        "mirror",
        "repo",
        "specs",
    }
    assert data["batch_id"] == 7
    assert data["reserve_usd"] == 3.25
    assert data["writer_usd"] == 5.25
    assert data["base_sha"] == "a" * 40
    assert data["url"] == "https://github.com/o/r.git"
    assert data["mirror"] == str(tmp_path / "pinned-mirror.git")
    assert data["repo"] == str(tmp_path.resolve())

    for spec in (spec_a, spec_b):
        validated = intake.Spec.model_validate(data["specs"][spec.id])
        assert validated == spec
        assert validated.model_fields_set == spec.model_fields_set

    printed = capsys.readouterr().out
    assert "7" in printed
    assert "3.25" in printed
    assert f"saffron finish 7 --repo {tmp_path.resolve()}" in printed


def test_defer_end_review_without_stack_is_refused_before_readiness(
    tmp_path, monkeypatch, capsys
):
    """`saffron batch --defer-end-review` without `--stack` exits 2 at parse
    time, naming both flags, before any readiness probe or ledger row."""
    readiness_calls: list[tuple] = []
    monkeypatch.setattr(
        cli.preflight,
        "check_readiness",
        lambda *a, **k: readiness_calls.append((a, k)),
    )

    home = tmp_path / "home"
    with pytest.raises(SystemExit) as exited:
        main(["--home", str(home), "batch", "--defer-end-review"])

    assert exited.value.code == 2
    # The usage line names both flags, so read the error line alone.
    error_line = capsys.readouterr().err.strip().splitlines()[-1]
    assert "error:" in error_line
    assert "--defer-end-review" in error_line
    assert "--stack" in error_line
    assert readiness_calls == []
    assert not (home / "ledger.db").exists()


def test_a_deferral_file_that_cannot_be_written_is_named_and_the_batch_ends_on_its_own_stop(
    tmp_path, monkeypatch, capsys
):
    """A `deferred.json` that cannot be written never ends the batch
    `INFRASTRUCTURE`. Three raises are each caught, named and swallowed.
    One `OSError` fires creating `finish/<key>/`. A second `OSError`
    fires writing where a directory already sits in its place. A
    `ValueError` fires encoding the JSON. The night still closes on its
    own stop reason, with no `saffron finish` line printed."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")
    monkeypatch.setattr(
        cli, "_resolve_queue", lambda *a, **k: _fake_batch_resolution(tmp_path)
    )

    def _fake_run_stack_batch(candidates, ledger, budget_usd, until, runner, **kwargs):
        kwargs["end_review"]("7", 1.0, {})
        return "DRAINED"

    def _fake_run_stack_batch_value_error(
        candidates, ledger, budget_usd, until, runner, **kwargs
    ):
        def _raise(*_a, **_k):
            raise ValueError("boom")

        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(json, "dump", _raise)
            mp.setattr(json, "dumps", _raise)
            kwargs["end_review"]("7", 1.0, {})
        return "DRAINED"

    # Arrangement 1: a plain file blocks creating the `finish` directory.
    home1 = tmp_path / "home1"
    out_dir1 = home1 / "batches" / "v0"
    out_dir1.mkdir(parents=True)
    (out_dir1 / "finish").write_text("not a directory")
    monkeypatch.setattr(cli, "run_stack_batch", _fake_run_stack_batch)
    _readiness_passes(monkeypatch, tmp_path)
    out = main(["--home", str(home1), "batch", "--stack", "--defer-end-review"])
    printed = capsys.readouterr().out
    assert out == 0
    assert "batch: DRAINED" in printed
    assert any(
        line.startswith("end review: not deferred,") and "Error" in line
        for line in printed.splitlines()
    )
    assert "saffron finish" not in printed

    # Arrangement 2: the destination exists as a directory, so the write itself raises.
    home2 = tmp_path / "home2"
    out_dir2 = home2 / "batches" / "v0"
    (out_dir2 / "finish" / "7" / "deferred.json").mkdir(parents=True)
    _readiness_passes(monkeypatch, tmp_path)
    out = main(["--home", str(home2), "batch", "--stack", "--defer-end-review"])
    printed = capsys.readouterr().out
    assert out == 0
    assert "batch: DRAINED" in printed
    assert any(
        line.startswith("end review: not deferred,") and "Error" in line
        for line in printed.splitlines()
    )
    assert "saffron finish" not in printed

    # Arrangement 3: `json.dump`/`json.dumps` raise a `ValueError` while encoding.
    monkeypatch.setattr(cli, "run_stack_batch", _fake_run_stack_batch_value_error)
    home3 = tmp_path / "home3"
    _readiness_passes(monkeypatch, tmp_path)
    out = main(["--home", str(home3), "batch", "--stack", "--defer-end-review"])
    printed = capsys.readouterr().out
    assert out == 0
    assert "batch: DRAINED" in printed
    assert any("ValueError" in line for line in printed.splitlines())
    assert "saffron finish" not in printed


_SA0162_PR = {
    "number": 1,
    "headRefName": "saffron/SY-1",
    "url": "https://example.invalid/pull/1",
    "files": [],
}


def test_a_stack_batch_reads_the_open_pull_requests_a_follow_up_meets(
    tmp_path, monkeypatch, capsys
):
    """`saffron batch --stack` passes `run_stack_batch` an `open_prs`
    callable once readiness passed and the queue resolved, and `None`
    where readiness failed. The callable reads nothing until it is called.
    Called, it returns `scheduler._open_prs` of the resolved slug, through
    `_guarded_gh`, so a `gh` that cannot start reads as no open pull
    request. With no slug it returns an empty list and runs no `gh`. Either
    way it prints the `note:` line `_print_skipped` prints, with
    `_GH_REFUSALS_SKIPPED`, as `_print_scan_gaps` does for the plan."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")

    run_stack_batch_calls: list[dict] = []

    def _fake_run_stack_batch(candidates, ledger, budget_usd, until, runner, **kwargs):
        run_stack_batch_calls.append(kwargs)
        return "DRAINED"

    monkeypatch.setattr(cli, "run_stack_batch", _fake_run_stack_batch)

    gh_calls: list[list[str]] = []

    def _fake_run_gh(argv):
        gh_calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, json.dumps([_SA0162_PR]), "")

    def _raising_gh(argv):
        raise OSError("no gh")

    # Case 1: slug `o/r`, a working `gh`.
    _readiness_passes(monkeypatch, tmp_path)
    monkeypatch.setattr(
        cli,
        "_resolve_queue",
        lambda *a, **k: replace(_fake_batch_resolution(tmp_path), repo_slug="o/r"),
    )
    monkeypatch.setattr("saffron.cli.run_gh", _fake_run_gh)
    home1 = tmp_path / "home1"
    assert main(["--home", str(home1), "batch", "--stack", "--budget", "40"]) == 0
    capsys.readouterr()

    assert len(run_stack_batch_calls) == 1
    open_prs1 = run_stack_batch_calls[0]["open_prs"]
    assert gh_calls == []  # nothing read until the callable itself is called
    result1 = open_prs1()
    assert result1 == [_SA0162_PR]
    assert len(gh_calls) == 1
    argv1 = gh_calls[0]
    assert argv1[argv1.index("--repo") + 1] == "o/r"
    out1 = capsys.readouterr().out
    assert "note:" not in out1

    # Case 2: slug `o/r`, `cli.run_gh` cannot start.
    run_stack_batch_calls.clear()
    gh_calls.clear()
    monkeypatch.setattr("saffron.cli.run_gh", _raising_gh)
    home2 = tmp_path / "home2"
    assert main(["--home", str(home2), "batch", "--stack", "--budget", "40"]) == 0
    capsys.readouterr()

    open_prs2 = run_stack_batch_calls[0]["open_prs"]
    result2 = open_prs2()
    assert result2 == []
    out2 = capsys.readouterr().out
    assert out2.count("note:") == 1
    assert "gh could not be run" in out2
    assert cli._GH_REFUSALS_SKIPPED in out2

    # Case 3: no slug.
    run_stack_batch_calls.clear()
    gh_calls.clear()
    monkeypatch.setattr(
        cli, "_resolve_queue", lambda *a, **k: _fake_batch_resolution(tmp_path)
    )
    monkeypatch.setattr("saffron.cli.run_gh", _fake_run_gh)
    home3 = tmp_path / "home3"
    assert main(["--home", str(home3), "batch", "--stack", "--budget", "40"]) == 0
    capsys.readouterr()

    open_prs3 = run_stack_batch_calls[0]["open_prs"]
    result3 = open_prs3()
    assert result3 == []
    assert gh_calls == []
    out3 = capsys.readouterr().out
    assert out3.count("note:") == 1
    assert "no GitHub slug could be read" in out3
    assert cli._GH_REFUSALS_SKIPPED in out3

    # Case 4: readiness fails. No callable is built at all.
    run_stack_batch_calls.clear()
    monkeypatch.setattr(
        cli.preflight,
        "check_readiness",
        lambda *a, **k: preflight.Readiness(False, "auth", "token invalid"),
    )
    home4 = tmp_path / "home4"
    main(["--home", str(home4), "batch", "--stack", "--budget", "40"])
    assert len(run_stack_batch_calls) == 1
    assert run_stack_batch_calls[0]["open_prs"] is None


def _exec_file(path, text="#!/bin/sh\nexit 0\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


def _follow_ups_mirror(tmp_path):
    """`broken`, `base` and `head`: three commits of one mirror. Each has
    its own `.saffron/gates/tests` executable. A read at any sha but the
    pinned one then shows in what the callable gets."""
    mirror = tmp_path / "follow-ups-mirror"
    mirror.mkdir()
    _git(mirror, "init", "-q")

    _exec_file(mirror / ".saffron" / "gates" / "tests")
    (mirror / ".saffron" / "policy.yaml").write_text(
        "gates:\n  tests: {}\n"
        "integrity:\n  test_paths: ['tests/**']\n"
        "thread_env:\n  X: broken\n"
        "protected: ['broken/**']\n"
        "nope: 1\n"
    )
    _git(mirror, "add", "-A")
    _git(mirror, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "broken")
    broken_sha = _rev_parse(mirror, "HEAD")

    _exec_file(mirror / ".saffron" / "gates" / "tests")
    (mirror / ".saffron" / "policy.yaml").write_text(
        "gates:\n  tests: {}\n"
        "integrity:\n  test_paths: ['tests/**']\n"
        "thread_env:\n  X: base\n"
        "protected: ['base/**']\n"
    )
    specs_dir = mirror / ".saffron" / "specs"
    specs_dir.mkdir(parents=True, exist_ok=True)
    (specs_dir / "SY-1-x.md").write_text("at base\n")
    _git(mirror, "add", "-A")
    _git(mirror, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "base")
    base_sha = _rev_parse(mirror, "HEAD")

    _exec_file(mirror / ".saffron" / "gates" / "tests")
    _exec_file(mirror / ".saffron" / "gates" / "lint")
    (mirror / ".saffron" / "policy.yaml").write_text(
        "gates:\n  lint: {}\n"
        "integrity:\n  test_paths: ['spec/**']\n"
        "thread_env:\n  X: head\n"
        "protected: ['head/**']\n"
    )
    (specs_dir / "SY-1-x.md").write_text("at head\n")
    _git(mirror, "add", "-A")
    _git(mirror, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "head")

    return SimpleNamespace(mirror=mirror, broken_sha=broken_sha, base_sha=base_sha)


def _follow_up_group(task_key, file, claims):
    findings = tuple(
        qualify.Qualified(
            task_key=task_key,
            finding=Finding(
                lens="adequacy",
                severity="blocker",
                file=file,
                line=i + 1,
                claim=claim,
            ),
            outcome="qualified",
            reason="",
        )
        for i, claim in enumerate(claims)
    )
    return qualify.FollowUpGroup(task_key=task_key, file=file, findings=findings)


def test_a_stack_batchs_follow_ups_are_qualified_and_written_from_the_pinned_base_at_the_stacks_top(
    tmp_path, monkeypatch, capsys
):
    """`cli._stack_follow_ups` reads every input at the pinned base, not the
    mirror's own `HEAD` and not `repo`'s own policy, before it writes
    anything. A raise after `qualify` returns still pools each unaccepted
    finding its walk never reached."""
    rig = _follow_ups_mirror(tmp_path)
    mirror, broken_sha, base_sha = rig.mirror, rig.broken_sha, rig.base_sha
    # b-cbb6e7: the finish reads the default branch's head for follow-up ids.
    monkeypatch.setattr(
        cli.package_phase, "fetch_default_branch", lambda _m, _u: ("main", base_sha)
    )

    checkout = tmp_path / "checkout"
    (checkout / ".saffron").mkdir(parents=True)
    (checkout / ".saffron" / "policy.yaml").write_text(
        "gates: {}\nthread_env:\n  X: checkout\nprotected:\n  - checkout/**\n"
    )

    out_dir = tmp_path / "out"
    pinned_url = "https://github.com/o/r.git"

    ledger = Ledger(tmp_path / "ledger.db")
    ledger.upsert_repo(
        "other", "https://github.com/o/other.git", "/other.git", policy_sha=None
    )
    repo_id = ledger.upsert_repo("r", pinned_url, str(mirror), policy_sha=None)
    assert repo_id == 2

    pinned = task.PinnedBase(mirror=mirror, url=pinned_url, base_sha=base_sha)

    top_fields = end_review.LayerFields(
        spec_id="SY-2",
        branch="saffron/SY-2",
        pr_url="",
        base="z" * 40,
        head="2" * 40,
        known="",
        diff_base="z" * 40,
    )
    bot_fields = end_review.LayerFields(
        spec_id="SY-1",
        branch="saffron/SY-1",
        pr_url="",
        base="y" * 40,
        head="1" * 40,
        known="",
        diff_base="y" * 40,
    )

    log: list[str] = []
    cell_up_calls: list[dict] = []
    cell_down_calls: list[dict] = []
    unpriv_calls: list[str] = []

    def _fake_cell_up(
        *,
        repo,
        mirror,
        tree_base,
        branch,
        network,
        critic_network,
        proxy_name,
        volume,
        state,
        container,
        gates_dir,
        thread_env,
        created,
        note,
        cap_add=None,
    ):
        log.append("up")
        created.add(container)
        cell_up_calls.append(
            {
                "repo": repo,
                "mirror": mirror,
                "tree_base": tree_base,
                "branch": branch,
                "container": container,
                "gates_dir": gates_dir,
                "thread_env": dict(thread_env),
                "cap_add": cap_add,
            }
        )
        note("cell_up", "cell up")

    def _fake_cell_down(
        *,
        network,
        critic_network,
        proxy_name,
        volume,
        state,
        container,
        created,
        note,
    ):
        log.append("down")
        cell_down_calls.append({"container": container})
        note("cell_down", True, "cell down")

    def _fake_unpriv(container):
        log.append("check")
        unpriv_calls.append(container)

    monkeypatch.setattr(session, "cell_up", _fake_cell_up)
    monkeypatch.setattr(session, "cell_down", _fake_cell_down)
    monkeypatch.setattr(session, "assert_bash_is_unprivileged", _fake_unpriv)
    monkeypatch.setattr(cli.runtime, "remove_container", lambda _container: None)

    real_layer_cell = end_review.layer_cell
    layer_cell_calls: list[dict] = []

    @contextmanager
    def _spy_layer_cell(fields, **kwargs):
        layer_cell_calls.append({"fields": fields, **kwargs})
        with real_layer_cell(fields, **kwargs) as container:
            yield container

    monkeypatch.setattr(cli.end_review, "layer_cell", _spy_layer_cell)

    real_stack_mint = cli._stack_mint
    stack_mint_builds: list[dict] = []

    def _spy_stack_mint(**kwargs):
        stack_mint_builds.append(kwargs)
        return real_stack_mint(**kwargs)

    monkeypatch.setattr(cli, "_stack_mint", _spy_stack_mint)

    agent_calls: list[dict] = []

    def _fake_run_agent(container, *, spec_id, timeout_s, **kwargs):
        log.append("agent")
        agent_calls.append({"spec_id": spec_id, "timeout_s": timeout_s})
        return implement.AttemptResult(
            session_id="s",
            subtype="success",
            terminal_reason=None,
            num_turns=1,
            cost_usd_est=0.0,
            rate_limit_status="rejected",
        )

    monkeypatch.setattr(cli.implement, "run_agent", _fake_run_agent)

    writer_calls: list[dict] = []
    writer_counter = [0]

    def _fake_run_spec_writer(container, *, system_prompt, prompt, agent, faults, emit):
        log.append("writer")
        writer_calls.append(
            {"container": container, "system_prompt": system_prompt, "prompt": prompt}
        )
        agent(container, prompt=prompt)
        writer_counter[0] += 1
        made = spec_review.SpecWriterSession(
            text="draft\n",
            cost_usd=0.0,
            error=None,
            resets_at=None,
            session_id=f"w{writer_counter[0]}",
            num_turns=1,
            spec_sha="s" * 64,
        )
        writer_calls[-1]["session"] = made
        return made

    monkeypatch.setattr(cli.spec_review, "run_spec_writer", _fake_run_spec_writer)

    kbot_group = _follow_up_group("k-bot", "src/a.py", ["bot one", "bot two"])
    ktop_group = _follow_up_group("k-top", "src/a.py", ["top one", "top two"])

    qualify_calls: list[dict] = []

    def _fake_qualify(ledger_arg, layers, join, **kwargs):
        qualify_calls.append(
            {"ledger": ledger_arg, "layers": layers, "join": join, **kwargs}
        )
        kwargs["note"]("survived", False, "volume v survived")
        return qualify.Qualification(groups=[kbot_group, ktop_group], pool=[])

    monkeypatch.setattr(cli.qualify, "qualify", _fake_qualify)

    write_follow_ups_calls: list[dict] = []
    written_sessions: list = []

    def _fake_write_follow_ups(
        ledger_arg,
        stack_arg,
        *,
        batch_key,
        qualify,
        write,
        judge,
        mint,
        mirror,
        specs_dir,
        repo_id,
        test_paths,
        cap_usd,
        emit,
        pooled,
        main_head=None,
        cite=None,
    ):
        write_follow_ups_calls.append(
            {
                "ledger": ledger_arg,
                "stack": stack_arg,
                "batch_key": batch_key,
                "mirror": mirror,
                "specs_dir": specs_dir,
                "repo_id": repo_id,
                "test_paths": test_paths,
                "cap_usd": cap_usd,
                "pooled": pooled,
                "main_head": main_head,
            }
        )
        qualification = qualify(stack_arg.layers, stack_arg.join)
        kbot, ktop = qualification.groups
        pooled.append(follow_up.Pooled(group=kbot, reason="p1"))
        written_sessions.append(write(kbot, "prompt k-bot"))
        written_sessions.append(write(ktop, "prompt k-top"))
        candidate = Candidate(
            path=Path(".saffron/specs/SY-3-x.md"),
            spec=intake.Spec(
                id="SY-3", title="t", type="feature", touches=["src/a.py"]
            ),
            spec_sha="c" * 64,
            task_id=None,
        )
        minted_id = mint(candidate)
        emit("pooled line")
        return [replace(candidate, task_id=minted_id)]

    monkeypatch.setattr(cli.follow_up, "write_follow_ups", _fake_write_follow_ups)

    p0_group = _follow_up_group("k-old", "src/z.py", ["old"])
    pooled: list[follow_up.Pooled] = [
        follow_up.Pooled(group=p0_group, reason="pre-existing")
    ]

    join_sentinel = review.LensReview(lens="join")
    stack = end_review.StackReview(
        join=join_sentinel,
        layers=[
            end_review.LayerReview("k-top", []),
            end_review.LayerReview("k-bot", []),
        ],
        fields={"k-top": top_fields, "k-bot": bot_fields},
    )

    # The writer's cap is what revisions left of the share, read at call time.
    left_calls: list = []

    def _writer_left(ledger_arg, batch_id, writer_usd):
        left_calls.append((ledger_arg, batch_id, writer_usd))
        return 2.25

    monkeypatch.setattr(cli, "writer_left", _writer_left)

    make = cli._stack_follow_ups(
        pinned=pinned,
        repo=checkout,
        ledger=ledger,
        out_dir=out_dir,
        cap_usd=6.5,
        pooled=pooled,
    )
    result = make("7", stack)

    printed = capsys.readouterr().out

    # --- the success path ---
    assert len(result) == 1
    assert write_follow_ups_calls[0]["pooled"] is pooled
    assert write_follow_ups_calls[0]["main_head"] == base_sha
    assert [p.reason for p in pooled] == ["pre-existing", "p1"]
    assert "pooled line" in printed

    call = write_follow_ups_calls[0]
    assert call["ledger"] is ledger
    assert call["stack"] is stack
    assert call["batch_key"] == "7"
    assert call["mirror"] == mirror
    assert call["repo_id"] == 2
    assert call["test_paths"] == ["tests/**"]
    assert call["cap_usd"] == 2.25
    assert left_calls == [(ledger, 7, 6.5)]
    specs_dir = call["specs_dir"]
    assert out_dir in specs_dir.parents
    assert (specs_dir / "SY-1-x.md").read_text() == "at base\n"

    minted_task_id = result[0].task_id
    row = ledger._db.execute(
        "SELECT spec_id, run_id FROM tasks WHERE task_id = ?", (minted_task_id,)
    ).fetchone()
    assert row["spec_id"] == "SY-3"
    run_row = ledger._db.execute(
        "SELECT base_sha FROM runs WHERE run_id = ?", (row["run_id"],)
    ).fetchone()
    assert run_row["base_sha"] == base_sha

    assert len(stack_mint_builds) == 1
    assert stack_mint_builds[0] == {
        "pinned": pinned,
        "repo": checkout,
        "ledger": ledger,
    }

    assert len(qualify_calls) == 1
    qcall = qualify_calls[0]
    assert qcall["ledger"] is ledger
    assert qcall["layers"] == stack.layers
    assert qcall["join"] is join_sentinel
    assert qcall["fields"] is stack.fields
    assert qcall["mirror"] == mirror
    assert qcall["repo"] == checkout
    assert qcall["thread_env"] == {"X": "base"}
    assert qcall["test_paths"] == ["tests/**"]
    assert qcall["gates"] == {"tests": Path("/gates/.saffron/gates/tests")}
    assert qcall["gates_dir"] == out_dir / "follow-ups" / "7"
    assert isinstance(qcall["created"], set)
    assert "volume v survived" in printed
    gates_policy_text = (qcall["gates_dir"] / ".saffron" / "policy.yaml").read_text()
    assert "X: base" in gates_policy_text

    assert log == ["up", "check", "writer", "agent", "down"] * 2
    assert all(c["spec_session"] is True for c in layer_cell_calls)
    assert unpriv_calls == [
        cell_up_calls[0]["container"],
        cell_up_calls[1]["container"],
    ]
    assert cell_up_calls[0]["container"] == "saffron-endreview-SY-2"
    assert cell_up_calls[1]["container"] == "saffron-endreview-SY-2"
    for c in cell_up_calls:
        assert c["tree_base"] == "2" * 40
        assert c["branch"] == "saffron/SY-2"
        assert c["repo"] == checkout
        assert c["mirror"] == mirror
        assert c["thread_env"] == {"X": "base"}
        assert "X: base" in (c["gates_dir"] / ".saffron" / "policy.yaml").read_text()

    assert [c["prompt"] for c in writer_calls] == ["prompt k-bot", "prompt k-top"]
    assert [c["container"] for c in writer_calls] == [
        u["container"] for u in cell_up_calls
    ]
    assert len(written_sessions) == 2
    assert all(
        got is c["session"]
        for got, c in zip(written_sessions, writer_calls, strict=True)
    )
    exported_policy, _ = load_policy(qcall["gates_dir"])
    expected_prompt = spec_review.spec_writer_system_prompt(
        exported_policy, prompts_dir=context.PROMPTS_DIR
    )
    for c in writer_calls:
        assert c["system_prompt"] == expected_prompt
    assert "base/**" in expected_prompt
    assert "head/**" not in expected_prompt
    assert "checkout/**" not in expected_prompt

    assert [c["spec_id"] for c in agent_calls] == ["follow-up-SY-1", "follow-up-SY-2"]
    assert all(c["timeout_s"] == spec_review.SPEC_WRITER_TIMEOUT_S for c in agent_calls)

    # --- the single-line "stopped" cases ---
    log.clear()
    cell_up_calls.clear()
    cell_down_calls.clear()
    unpriv_calls.clear()
    qualify_calls.clear()
    writer_calls.clear()
    agent_calls.clear()
    write_follow_ups_calls.clear()
    monkeypatch.setattr(cli.follow_up, "write_follow_ups", _fake_write_follow_ups)

    def _fresh_pooled():
        return [follow_up.Pooled(group=p0_group, reason="pre-existing")]

    def _run_case(pinned_case, stack_case):
        pooled_case = _fresh_pooled()
        made = cli._stack_follow_ups(
            pinned=pinned_case,
            repo=checkout,
            ledger=ledger,
            out_dir=out_dir,
            cap_usd=6.5,
            pooled=pooled_case,
        )
        outcome = made("7", stack_case)
        lines = capsys.readouterr().out.splitlines()
        return outcome, pooled_case, lines

    bad_sha_pinned = task.PinnedBase(mirror=mirror, url=pinned_url, base_sha="f" * 40)
    bad_url_pinned = task.PinnedBase(
        mirror=mirror, url="https://github.com/o/none.git", base_sha=base_sha
    )
    broken_pinned = task.PinnedBase(mirror=mirror, url=pinned_url, base_sha=broken_sha)
    gone_stack = end_review.StackReview(
        join=None, layers=[end_review.LayerReview("k-gone", [])]
    )

    for pinned_case, stack_case, needle in (
        (broken_pinned, stack, "nope"),
        (bad_sha_pinned, stack, "ffffffffffff"),
        (bad_url_pinned, stack, "o/none"),
        (pinned, gone_stack, "k-gone"),
    ):
        outcome, pooled_case, lines = _run_case(pinned_case, stack_case)
        assert outcome == []
        assert [p.reason for p in pooled_case] == ["pre-existing"]
        assert len(lines) == 1
        assert lines[0].startswith("follow-ups: stopped, ")
        assert needle in lines[0]

    assert cell_up_calls == []
    assert qualify_calls == []
    assert writer_calls == []

    def _raising_write_follow_ups(*_a, **_k):
        raise RuntimeError("mint broke")

    monkeypatch.setattr(cli.follow_up, "write_follow_ups", _raising_write_follow_ups)
    outcome, pooled_case, lines = _run_case(pinned, stack)
    assert outcome == []
    assert [p.reason for p in pooled_case] == ["pre-existing"]
    assert len(lines) == 1
    assert lines[0].startswith("follow-ups: stopped, ")
    assert "mint broke" in lines[0]
    assert cell_up_calls == []
    assert qualify_calls == []
    assert writer_calls == []

    # --- a raise part-way through qualify's groups, twice ---
    a_group = _follow_up_group("k-top", "src/a.py", ["a0", "a1"])
    b_group = _follow_up_group("k-bot", "src/b.py", ["b0", "b1"])
    c_group = _follow_up_group("k-bot", "src/c.py", ["c0", "c1"])
    d_group = _follow_up_group("k-top", "src/d.py", ["d0", "d1"])
    e_group = _follow_up_group("k-top", "src/b.py", ["e0", "e1"])

    def _fake_qualify_5(ledger_arg, layers, join, **kwargs):
        return qualify.Qualification(
            groups=[a_group, b_group, c_group, d_group, e_group], pool=[]
        )

    def _make_partial_double(round_no):
        def _double(
            ledger_arg,
            stack_arg,
            *,
            batch_key,
            qualify,
            write,
            judge,
            mint,
            mirror,
            specs_dir,
            repo_id,
            test_paths,
            cap_usd,
            emit,
            pooled,
            main_head=None,
            cite=None,
        ):
            qualification = qualify(stack_arg.layers, stack_arg.join)
            a, b, c, d, _e = qualification.groups
            pooled.append(
                follow_up.Pooled(
                    group=replace(a, findings=(a.findings[0],)), reason="own a"
                )
            )
            pooled.append(
                follow_up.Pooled(
                    group=replace(b, findings=(b.findings[0],)), reason="moved"
                )
            )
            write(replace(b, findings=(b.findings[1],)), "prompt b1")
            minted = mint(
                Candidate(
                    path=Path(".saffron/specs/SY-9-x.md"),
                    spec=intake.Spec(
                        id="SY-9", title="t", type="feature", touches=["src/b.py"]
                    ),
                    spec_sha="d" * 64,
                    task_id=None,
                )
            )
            ledger_arg.record_spec_text(
                minted,
                origin="follow_up",
                spec_id="SY-9",
                path=".saffron/specs/SY-9-x.md",
                text="draft\n",
            )
            pooled.append(
                follow_up.Pooled(
                    group=replace(c, findings=(c.findings[0],)), reason="own c"
                )
            )
            if round_no == 1:
                write(d, "prompt d")
                mint(
                    Candidate(
                        path=Path(".saffron/specs/SY-10-x.md"),
                        spec=intake.Spec(
                            id="SY-10",
                            title="t",
                            type="feature",
                            touches=["src/d.py"],
                        ),
                        spec_sha="e" * 64,
                        task_id=None,
                    )
                )
            raise RuntimeError("record broke")

        return _double

    for round_no in (1, 2):
        monkeypatch.setattr(cli.qualify, "qualify", _fake_qualify_5)
        monkeypatch.setattr(
            cli.follow_up, "write_follow_ups", _make_partial_double(round_no)
        )
        pooled_case = _fresh_pooled()
        made = cli._stack_follow_ups(
            pinned=pinned,
            repo=checkout,
            ledger=ledger,
            out_dir=out_dir,
            cap_usd=6.5,
            pooled=pooled_case,
        )
        outcome = made("7", stack)
        printed = capsys.readouterr().out

        assert outcome == []
        reasons = [p.reason for p in pooled_case]
        assert reasons[:4] == ["pre-existing", "own a", "moved", "own c"]
        assert reasons[4:] == ["RuntimeError: record broke"] * 4
        assert [
            tuple(f.finding.claim for f in p.group.findings) for p in pooled_case[4:]
        ] == [("a1",), ("c1",), ("d0", "d1"), ("e0", "e1")]
        assert "follow-ups: stopped, RuntimeError: record broke" in printed

    # --- an empty stack short-circuits before any export ---
    shutil.rmtree(out_dir)
    monkeypatch.setattr(cli.follow_up, "write_follow_ups", _fake_write_follow_ups)
    monkeypatch.setattr(cli.qualify, "qualify", _fake_qualify)
    empty_stack = end_review.StackReview(join=None, layers=[])
    made = cli._stack_follow_ups(
        pinned=pinned,
        repo=checkout,
        ledger=ledger,
        out_dir=out_dir,
        cap_usd=6.5,
        pooled=_fresh_pooled(),
    )
    assert made("7", empty_stack) == []
    assert capsys.readouterr().out == ""
    assert not out_dir.exists()

    ledger.close()


def test_a_stack_batchs_follow_up_writer_is_seeded_at_the_top_head_the_end_review_graded(
    tmp_path, monkeypatch
):
    """`_stack_follow_ups` resolves the top layer through
    `qualify.graded_fields`. Each writer cell then opens at the head the
    end review graded it at. It opens at `end_review.layer_fields`'s own
    packaged head instead when `stack.fields` holds none for it."""
    rig = _follow_ups_mirror(tmp_path)
    mirror, base_sha = rig.mirror, rig.base_sha
    pinned_url = "https://github.com/o/r.git"

    ledger = Ledger(tmp_path / "ledger.db")
    repo_id = ledger.upsert_repo("r", pinned_url, str(mirror), policy_sha=None)
    pinned = task.PinnedBase(mirror=mirror, url=pinned_url, base_sha=base_sha)

    run_id = ledger.create_run(repo_id, base_sha)
    task_id = ledger.create_task(run_id, "SY-1", "s" * 64, "saffron/SY-1")
    ledger.set_task_package(
        task_id, "READY_FOR_REVIEW", "saffron/SY-1", "2" * 40, "https://pr/1"
    )
    ledger.record_stack_layer(
        task_id, position=1, predecessor_task_id=None, generation=1
    )
    key = ledger.record_key(task_id)
    assert key is not None

    monkeypatch.setattr(cli.runtime, "remove_container", lambda _container: None)

    seeds: list[str] = []

    @contextmanager
    def _fake_layer_cell(fields, **kwargs):
        seeds.append(fields.head)
        yield "fake-container"

    monkeypatch.setattr(cli.end_review, "layer_cell", _fake_layer_cell)

    def _fake_run_spec_writer(container, *, system_prompt, prompt, agent, faults, emit):
        return spec_review.SpecWriterSession(
            text="",
            cost_usd=0.0,
            error="stub, never written",
            resets_at=None,
            session_id="s",
            num_turns=0,
            spec_sha=None,
        )

    monkeypatch.setattr(cli.spec_review, "run_spec_writer", _fake_run_spec_writer)

    qualify_fields_calls: list = []

    def _fake_qualify(ledger_arg, layers, join, **kwargs):
        qualify_fields_calls.append(kwargs["fields"])
        return qualify.Qualification(groups=[], pool=[])

    monkeypatch.setattr(cli.qualify, "qualify", _fake_qualify)

    def _fake_write_follow_ups(ledger_arg, stack_arg, *, qualify, write, **kwargs):
        qualify(stack_arg.layers, stack_arg.join)
        group = _follow_up_group(key, "src/a.py", ["c"])
        write(group, "prompt")
        return []

    monkeypatch.setattr(cli.follow_up, "write_follow_ups", _fake_write_follow_ups)

    graded_head = "3" * 40
    graded = replace(
        end_review.layer_fields(ledger, key), head=graded_head, diff_base=graded_head
    )
    stack_graded = end_review.StackReview(
        join=None,
        layers=[end_review.LayerReview(key, [])],
        fields={key: graded},
    )
    make = cli._stack_follow_ups(
        pinned=pinned,
        repo=Path("/repo-sentinel"),
        ledger=ledger,
        out_dir=tmp_path / "out-graded",
        cap_usd=1.0,
        pooled=[],
    )
    make("7", stack_graded)
    assert seeds == [graded_head]
    # `qualify.qualify` is handed the stack's own `fields`, not an empty
    # mapping: a graded entry here must still reach it.
    assert qualify_fields_calls == [{key: graded}]

    stack_ungraded = end_review.StackReview(
        join=None, layers=[end_review.LayerReview(key, [])]
    )
    make2 = cli._stack_follow_ups(
        pinned=pinned,
        repo=Path("/repo-sentinel"),
        ledger=ledger,
        out_dir=tmp_path / "out-packaged",
        cap_usd=1.0,
        pooled=[],
    )
    make2("7", stack_ungraded)
    assert seeds == [graded_head, "2" * 40]
    assert qualify_fields_calls == [{key: graded}, stack_ungraded.fields]
    assert qualify_fields_calls[1] is stack_ungraded.fields

    ledger.close()


def test_a_stack_batchs_qualify_reads_task_directories_under_the_batch_tree(
    tmp_path, monkeypatch
):
    """`_stack_follow_ups` hands `qualify.qualify` its own `out_dir`, the
    batch tree's root where each task keeps its own directory. Never a
    follow-ups subdirectory, where no task directory lives."""
    rig = _follow_ups_mirror(tmp_path)
    mirror, base_sha = rig.mirror, rig.base_sha
    pinned_url = "https://github.com/o/r.git"

    ledger = Ledger(tmp_path / "ledger.db")
    repo_id = ledger.upsert_repo("r", pinned_url, str(mirror), policy_sha=None)
    pinned = task.PinnedBase(mirror=mirror, url=pinned_url, base_sha=base_sha)

    run_id = ledger.create_run(repo_id, base_sha)
    task_id = ledger.create_task(run_id, "SY-1", "s" * 64, "saffron/SY-1")
    ledger.set_task_package(
        task_id, "READY_FOR_REVIEW", "saffron/SY-1", "2" * 40, "https://pr/1"
    )
    ledger.record_stack_layer(
        task_id, position=1, predecessor_task_id=None, generation=1
    )
    key = ledger.record_key(task_id)
    assert key is not None

    monkeypatch.setattr(cli.runtime, "remove_container", lambda _container: None)
    monkeypatch.setattr(
        cli.package_phase, "fetch_default_branch", lambda _m, _u: ("main", base_sha)
    )

    @contextmanager
    def _fake_layer_cell(fields, **kwargs):
        yield "fake-container"

    monkeypatch.setattr(cli.end_review, "layer_cell", _fake_layer_cell)

    def _fake_run_spec_writer(container, *, system_prompt, prompt, agent, faults, emit):
        return spec_review.SpecWriterSession(
            text="",
            cost_usd=0.0,
            error="stub, never written",
            resets_at=None,
            session_id="s",
            num_turns=0,
            spec_sha=None,
        )

    monkeypatch.setattr(cli.spec_review, "run_spec_writer", _fake_run_spec_writer)

    qualify_out_dirs: list = []

    def _fake_qualify(ledger_arg, layers, join, **kwargs):
        qualify_out_dirs.append(kwargs["out_dir"])
        return qualify.Qualification(groups=[], pool=[])

    monkeypatch.setattr(cli.qualify, "qualify", _fake_qualify)

    def _fake_write_follow_ups(ledger_arg, stack_arg, *, qualify, write, **kwargs):
        qualify(stack_arg.layers, stack_arg.join)
        return []

    monkeypatch.setattr(cli.follow_up, "write_follow_ups", _fake_write_follow_ups)

    stack = end_review.StackReview(join=None, layers=[end_review.LayerReview(key, [])])
    out_dir = tmp_path / "out"
    make = cli._stack_follow_ups(
        pinned=pinned,
        repo=Path("/repo-sentinel"),
        ledger=ledger,
        out_dir=out_dir,
        cap_usd=1.0,
        pooled=[],
    )
    make("7", stack)

    assert qualify_out_dirs == [out_dir]
    assert qualify_out_dirs[0] != out_dir / "follow-ups" / "7"

    ledger.close()


def test_a_stack_batchs_follow_up_cite_reads_the_head_its_batchs_own_cite_reads(
    tmp_path, monkeypatch
):
    """`cli._stack_follow_ups` passes `follow_up.write_follow_ups` a `cite`
    that fetches the top layer's branch fresh, with
    `package_phase.fetch_parent_branch`, then reads `citation_defects` at
    that head. Its lines must equal `cli._stack_cite`'s own defects for a
    follow-up atop the same layer. They must never equal the lines at
    the packaged head or at the pinned base."""
    from saffron.spec_citations import citation_defects

    remote = tmp_path / "remote"
    remote.mkdir()
    _git(remote, "init", "-q")
    trunk_branch = _git(remote, "symbolic-ref", "--short", "HEAD")

    (remote / ".saffron").mkdir()
    (remote / ".saffron" / "policy.yaml").write_text(
        "gates: {}\nintegrity:\n  test_paths: ['tests/**']\nthread_env: {}\n"
    )
    (remote / "lib").mkdir()
    (remote / "lib" / "mod.py").write_text(
        "\n".join(f"line {i}" for i in range(1, 6)) + "\n"
    )
    _git(remote, "add", "-A")
    _git(remote, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "trunk")
    base_sha = _rev_parse(remote, "HEAD")

    _git(remote, "checkout", "-q", "-b", "saffron/SY-1")
    (remote / "lib" / "mod.py").write_text(
        "\n".join(f"line {i}" for i in range(1, 11)) + "\n"
    )
    _git(remote, "add", "-A")
    _git(
        remote, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "packaged"
    )
    packaged_sha = _rev_parse(remote, "HEAD")
    _git(remote, "checkout", "-q", trunk_branch)

    mirror = tmp_path / "mirror.git"
    subprocess.run(
        ["git", "clone", "-q", "--bare", str(remote), str(mirror)], check=True
    )

    _git(remote, "checkout", "-q", "saffron/SY-1")
    (remote / "lib" / "mod.py").write_text(
        "\n".join(f"line {i}" for i in range(1, 31)) + "\n"
    )
    _git(remote, "add", "-A")
    _git(remote, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "review")
    review_sha = _rev_parse(remote, "HEAD")
    _git(remote, "checkout", "-q", trunk_branch)

    ledger = Ledger(tmp_path / "ledger.db")
    repo_id = ledger.upsert_repo("r", str(remote), str(mirror), policy_sha=None)
    run_id = ledger.create_run(repo_id, base_sha)
    task_id = ledger.create_task(run_id, "SY-1", "s" * 64, "saffron/SY-1")
    ledger.set_task_package(
        task_id, "READY_FOR_REVIEW", "saffron/SY-1", packaged_sha, "https://pr/1"
    )
    ledger.record_stack_layer(
        task_id, position=1, predecessor_task_id=None, generation=1
    )
    key = ledger.record_key(task_id)
    assert key is not None

    pinned = task.PinnedBase(mirror=mirror, url=str(remote), base_sha=base_sha)

    text = (
        "See `lib/mod.py:7-9` and `lib/mod.py:20-25` and "
        "`lib/mod.py:40-41` and `lib/mod.py:50-52`.\n"
    )

    cite_results: list = []

    def _fake_write_follow_ups(ledger_arg, stack_arg, *, cite, **kwargs):
        cite_results.append(cite(text))
        return []

    monkeypatch.setattr(cli.follow_up, "write_follow_ups", _fake_write_follow_ups)

    stack = end_review.StackReview(join=None, layers=[end_review.LayerReview(key, [])])
    make = cli._stack_follow_ups(
        pinned=pinned,
        repo=Path("/repo-sentinel"),
        ledger=ledger,
        out_dir=tmp_path / "out",
        cap_usd=1.0,
        pooled=[],
    )
    result = make("9", stack)
    assert result == []
    assert len(cite_results) == 1
    follow_up_lines = cite_results[0]

    layer_candidate = Candidate(
        path=Path(".saffron/specs/SY-1-x.md"),
        spec=intake.Spec(id="SY-1", title="t", type="feature"),
        spec_sha="l" * 64,
        task_id=task_id,
    )
    follow_candidate = Candidate(
        path=Path(".saffron/specs/SA-0200-x.md"),
        spec=intake.Spec(
            id="SA-0200", title="f", type="feature", touches=["lib/mod.py"]
        ),
        spec_sha="f" * 64,
        task_id=None,
    )
    _, expected_defects, _ = cli._stack_cite(pinned=pinned)(
        follow_candidate, layer_candidate, text
    )
    assert follow_up_lines == [str(defect) for defect in expected_defects]
    # Only the two citations no head could ever satisfy are left: the
    # other two resolve once the review commit is fetched.
    assert len(follow_up_lines) == 2
    assert all("40-41" in line or "50-52" in line for line in follow_up_lines)

    packaged_lines = [
        str(defect) for defect in citation_defects(mirror, packaged_sha, text)
    ]
    base_lines = [str(defect) for defect in citation_defects(mirror, base_sha, text)]
    assert follow_up_lines != packaged_lines
    assert follow_up_lines != base_lines

    assert _rev_parse(mirror, "saffron/SY-1") == review_sha

    ledger.close()


def test_a_stack_batch_commits_its_finish_and_survives_a_raise(
    tmp_path, monkeypatch, capsys
):
    """`saffron batch --stack` passes `run_stack_batch` the `finish` closure
    `cli._stack_finish` builds. It calls `finish.commit_finish` through the
    module, with the pinned mirror and a workdir under `out_dir`. It prints
    one line naming the outcome, and never lets a raise out of it reach
    `main`."""
    from saffron import finish as finish_module

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")
    monkeypatch.setattr(
        cli, "_resolve_queue", lambda *a, **k: _fake_batch_resolution(tmp_path)
    )

    captured_finish = {}

    def _fake_run_stack_batch(candidates, ledger, budget_usd, until, runner, **kwargs):
        captured_finish["finish"] = kwargs["finish"]
        kwargs["finish"](3, [5, 6])
        return "UNTIL"

    monkeypatch.setattr(cli, "run_stack_batch", _fake_run_stack_batch)

    commit_calls = []

    def _recording_commit_finish(ledger, batch_id, unrun, *, mirror, workdir, **kw):
        commit_calls.append(
            {
                "ledger": ledger,
                "batch_id": batch_id,
                "unrun": unrun,
                "mirror": mirror,
                "workdir": workdir,
            }
        )
        return "c" * 40

    monkeypatch.setattr(finish_module, "commit_finish", _recording_commit_finish)
    monkeypatch.setattr(finish_module, "publish_finish", lambda *a, **k: [])

    _readiness_passes(monkeypatch, tmp_path)
    home = tmp_path / "home"
    assert main(["--home", str(home), "batch", "--stack"]) == 0

    assert len(commit_calls) == 1
    call = commit_calls[0]
    assert call["batch_id"] == 3
    assert call["unrun"] == [5, 6]
    assert call["mirror"] == tmp_path / "pinned-mirror.git"
    assert call["workdir"] == home / "batches" / "v0" / "finish" / "3" / "tree"
    printed = capsys.readouterr().out
    assert f"finish: committed {'c' * 40}" in printed.splitlines()
    assert "finish: linked nothing, no line reported a push" in printed.splitlines()

    # A `GitError`, then a `ValueError`, from `commit_finish`. Each prints
    # its own line and the night still exits 0.
    with monkeypatch.context() as m:
        m.setattr(
            finish_module,
            "commit_finish",
            lambda *a, **k: (_ for _ in ()).throw(GitError("mirror gone")),
        )
        assert main(["--home", str(tmp_path / "home-git"), "batch", "--stack"]) == 0
        printed = capsys.readouterr().out
        assert "finish: GitError: mirror gone" in printed

    with monkeypatch.context() as m:
        m.setattr(
            finish_module,
            "commit_finish",
            lambda *a, **k: (_ for _ in ()).throw(ValueError("path off")),
        )
        assert main(["--home", str(tmp_path / "home-value"), "batch", "--stack"]) == 0
        printed = capsys.readouterr().out
        assert "finish: ValueError: path off" in printed

    # `None` with no layer, then `None` with one. Each prints its own line.
    with monkeypatch.context() as m:
        m.setattr(finish_module, "commit_finish", lambda *a, **k: None)
        m.setattr(Ledger, "stack_layers", lambda self, batch_id: [])
        assert main(["--home", str(tmp_path / "home-nolayer"), "batch", "--stack"]) == 0
        printed = capsys.readouterr().out
        assert "finish: no layer, so nothing committed" in printed

    with monkeypatch.context() as m:
        m.setattr(finish_module, "commit_finish", lambda *a, **k: None)
        m.setattr(Ledger, "stack_layers", lambda self, batch_id: [{"position": 1}])
        # `stack_view` would raise `KeyError` on that bare row: this test is
        # about `commit_finish`'s own outcome, not the queue page.
        m.setattr(cli, "write_stack_view", lambda *a, **k: None)
        assert (
            main(["--home", str(tmp_path / "home-unchanged"), "batch", "--stack"]) == 0
        )
        printed = capsys.readouterr().out
        assert "finish: the tree is unchanged, so nothing committed" in printed


def test_a_stack_finish_hands_commit_finish_a_ran_directory_beside_its_tree(
    tmp_path, monkeypatch
):
    """`cli._stack_finish` passes `finish.commit_finish` a `ran_dir` named
    `ran`, beside the `tree` workdir, in the batch's own finish directory."""
    from saffron import finish as finish_module

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")
    monkeypatch.setattr(
        cli, "_resolve_queue", lambda *a, **k: _fake_batch_resolution(tmp_path)
    )

    def _fake_run_stack_batch(candidates, ledger, budget_usd, until, runner, **kwargs):
        kwargs["finish"](3, [5, 6])
        return "UNTIL"

    monkeypatch.setattr(cli, "run_stack_batch", _fake_run_stack_batch)

    commit_calls = []

    def _recording_commit_finish(
        ledger, batch_id, unrun, *, mirror, workdir, ran_dir, heads=()
    ):
        commit_calls.append({"workdir": workdir, "ran_dir": ran_dir})
        return "c" * 40

    monkeypatch.setattr(finish_module, "commit_finish", _recording_commit_finish)
    monkeypatch.setattr(finish_module, "publish_finish", lambda *a, **k: [])

    _readiness_passes(monkeypatch, tmp_path)
    home = tmp_path / "home"
    assert main(["--home", str(home), "batch", "--stack"]) == 0

    assert len(commit_calls) == 1
    call = commit_calls[0]
    assert call["workdir"] == home / "batches" / "v0" / "finish" / "3" / "tree"
    assert call["ran_dir"] == home / "batches" / "v0" / "finish" / "3" / "ran"


def test_a_stack_batch_writes_its_findings_from_the_pooled_list_its_writer_filled(
    tmp_path, monkeypatch, capsys
):
    """`cli._stack_finish` takes `pooled`, and `saffron batch --stack` passes
    it the same list it passes `_stack_follow_ups`. The findings call runs
    in its own `try`, guarding `Exception`, before the commit's own guard
    on `GitError` and `ValueError`."""
    from saffron import finish as finish_module

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")
    monkeypatch.setattr(
        cli, "_resolve_queue", lambda *a, **k: _fake_batch_resolution(tmp_path)
    )

    sentinel = follow_up.Pooled(
        group=qualify.FollowUpGroup(task_key="k", file="f.py", findings=()),
        reason="sentinel",
    )
    seen_pooled: dict[str, list] = {}
    real_follow_ups = cli._stack_follow_ups
    real_finish = cli._stack_finish

    def _spy_follow_ups(**kwargs):
        seen_pooled["follow_ups"] = kwargs["pooled"]
        return real_follow_ups(**kwargs)

    def _spy_finish(**kwargs):
        seen_pooled["finish"] = kwargs["pooled"]
        return real_finish(**kwargs)

    monkeypatch.setattr(cli, "_stack_follow_ups", _spy_follow_ups)
    monkeypatch.setattr(cli, "_stack_finish", _spy_finish)

    def _fake_run_stack_batch(candidates, ledger, budget_usd, until, runner, **kwargs):
        seen_pooled["follow_ups"].append(sentinel)
        kwargs["finish"](3, [5, 6])
        return "UNTIL"

    monkeypatch.setattr(cli, "run_stack_batch", _fake_run_stack_batch)

    calls: list[tuple] = []

    def _recording_write_findings(
        ledger, batch_id, unrun, dest, *, pooled=(), heads=()
    ):
        calls.append(("findings", batch_id, unrun, dest, list(pooled)))

    def _recording_commit_finish(ledger, batch_id, unrun, *, mirror, workdir, **kw):
        calls.append(("commit", batch_id, unrun))
        return "c" * 40

    monkeypatch.setattr(finish_module, "write_findings", _recording_write_findings)
    monkeypatch.setattr(finish_module, "commit_finish", _recording_commit_finish)
    monkeypatch.setattr(finish_module, "publish_finish", lambda *a, **k: [])

    _readiness_passes(monkeypatch, tmp_path)
    home = tmp_path / "home"
    assert main(["--home", str(home), "batch", "--stack"]) == 0

    assert seen_pooled["follow_ups"] is seen_pooled["finish"]
    expected_dest = (
        home / "batches" / "v0" / "finish" / "3" / finish_module.FINDINGS_NAME
    )
    assert calls == [
        ("findings", 3, [5, 6], expected_dest, [sentinel]),
        ("commit", 3, [5, 6]),
    ]
    printed = capsys.readouterr().out
    assert f"finish: findings at {expected_dest}" in printed
    assert "finish: linked nothing, no line reported a push" in printed.splitlines()

    # A `GitError`, then a `ValueError`, then a `KeyError` from
    # `write_findings`. Each prints its own line, and the commit still runs.
    for exc, label in [
        (GitError("disk"), "GitError: disk"),
        (ValueError("bad row"), "ValueError: bad row"),
        (KeyError("task_id"), "KeyError: 'task_id'"),
    ]:
        calls.clear()
        with monkeypatch.context() as m:
            m.setattr(
                finish_module,
                "write_findings",
                lambda *a, _exc=exc, **k: (_ for _ in ()).throw(_exc),
            )
            home_i = tmp_path / f"home-{type(exc).__name__}"
            assert main(["--home", str(home_i), "batch", "--stack"]) == 0
            printed = capsys.readouterr().out
            assert f"finish: {label}" in printed
            assert calls == [("commit", 3, [5, 6])]

    # `commit_finish` raising still leaves the findings call recorded.
    calls.clear()
    with monkeypatch.context() as m:
        m.setattr(finish_module, "write_findings", _recording_write_findings)
        m.setattr(
            finish_module,
            "commit_finish",
            lambda *a, **k: (_ for _ in ()).throw(GitError("gone")),
        )
        home_commit = tmp_path / "home-commit-raise"
        assert main(["--home", str(home_commit), "batch", "--stack"]) == 0
        printed = capsys.readouterr().out
        assert "finish: GitError: gone" in printed
    assert calls[0][0] == "findings"


def test_a_stack_batch_publishes_its_finish_through_the_finishing_suite(
    tmp_path, monkeypatch, capsys
):
    """`cli._stack_finish` judges a real commit with `_finish_verify` and
    publishes it through `finish.publish_finish`, inside its own `try`
    guarding `Exception`. A raise from `publish_finish`, or from
    `package_phase.github_slug` before it, prints one line and keeps the
    night's own exit code."""
    import shutil

    from saffron import finish as finish_module
    from saffron.phases import package as package_phase
    from saffron.repos import image as repo_image

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")
    monkeypatch.setattr(
        cli, "_resolve_queue", lambda *a, **k: _fake_batch_resolution(tmp_path)
    )

    def _fake_run_stack_batch(candidates, ledger, budget_usd, until, runner, **kwargs):
        kwargs["finish"](3, [5, 6])
        return "UNTIL"

    monkeypatch.setattr(cli, "run_stack_batch", _fake_run_stack_batch)
    monkeypatch.setattr(finish_module, "write_findings", lambda *a, **k: Path("x"))
    monkeypatch.setattr(finish_module, "commit_finish", lambda *a, **k: "c" * 40)

    repo_root = Path(__file__).resolve().parents[1]
    export_calls: list[tuple] = []

    def _fake_export(mirror, sha, dest):
        export_calls.append((mirror, sha, dest))
        dest_saffron = dest / ".saffron"
        dest_saffron.mkdir(parents=True, exist_ok=True)
        shutil.copy(
            repo_root / ".saffron" / "policy.yaml", dest_saffron / "policy.yaml"
        )
        shutil.copytree(repo_root / ".saffron" / "gates", dest_saffron / "gates")
        return dest

    monkeypatch.setattr(cli.git_mirror, "export_saffron_dir", _fake_export)

    from saffron.gates.baseline import NewFailure
    from saffron.gates.contract import Failure, GateResult
    from saffron.gates.suite import SuiteRun

    reverify_calls: list[dict] = []

    _failure_a = NewFailure(
        gate="tests", failure=Failure(file="a.py", line=1, code="E1", message="m")
    )
    _failure_b = NewFailure(
        gate="lint", failure=Failure(file="b.py", line=2, code="E2", message="n")
    )

    class _Comparison:
        new_failures = (_failure_a, _failure_b)
        run = SuiteRun(
            results=[
                GateResult(
                    gate="tests",
                    status="fail",
                    tool="pytest 1",
                    failures=[_failure_a.failure],
                ),
                GateResult(
                    gate="lint",
                    status="fail",
                    tool="ruff 1",
                    failures=[_failure_b.failure],
                ),
            ],
            effective_risk="standard",
            advisory_gates=frozenset(),
        )

    def _fake_reverify(**kwargs):
        reverify_calls.append(kwargs)
        return _Comparison()

    monkeypatch.setattr(package_phase, "reverify", _fake_reverify)

    publish_calls: list[dict] = []
    verify_result: dict[str, tuple] = {}

    def _fake_publish_finish(
        ledger, batch_id, sha, *, mirror, url, slug, verify, gh, workdir, heads=()
    ):
        publish_calls.append(
            {
                "ledger": ledger,
                "batch_id": batch_id,
                "sha": sha,
                "mirror": mirror,
                "url": url,
                "slug": slug,
                "gh": gh,
                "workdir": workdir,
            }
        )
        verify_result["value"] = verify("c" * 40, "d" * 40)
        return ["a published line"]

    monkeypatch.setattr(finish_module, "publish_finish", _fake_publish_finish)

    _readiness_passes(monkeypatch, tmp_path)
    home = tmp_path / "home"
    assert main(["--home", str(home), "batch", "--stack"]) == 0

    printed = capsys.readouterr().out.splitlines()
    assert f"finish: committed {'c' * 40}" in printed
    assert "finish: a published line" in printed
    assert "finish: linked nothing, no line reported a push" in printed

    assert len(publish_calls) == 1
    call = publish_calls[0]
    gates_dir = home / "batches" / "v0" / "finish" / "3" / "gates"
    assert call["batch_id"] == 3
    assert call["sha"] == "c" * 40
    assert call["mirror"] == tmp_path / "pinned-mirror.git"
    assert call["url"] == "https://github.com/o/r.git"
    assert call["slug"] == "o/r"
    assert call["workdir"] == home / "batches" / "v0" / "finish" / "3" / "push"
    assert verify_result["value"] == (_failure_a, _failure_b)
    assert export_calls == [(tmp_path / "pinned-mirror.git", "a" * 40, gates_dir)]

    assert len(reverify_calls) == 1
    rcall = reverify_calls[0]
    assert rcall["mirror"] == tmp_path / "pinned-mirror.git"
    assert rcall["packaged_sha"] == "c" * 40
    assert rcall["new_base_sha"] == "d" * 40
    assert rcall["gates_dir"] == gates_dir
    assert rcall["image"] == repo_image.cell_tag(tmp_path)

    export_policy, _policy_sha = load_policy(gates_dir)
    expected_spec, expected_policy = finish_module.finish_suite(export_policy)
    assert rcall["policy"].model_dump() == expected_policy.model_dump()
    assert rcall["spec"] == expected_spec

    # `gh` cannot start, so the guarded callable it was handed still answers.
    with monkeypatch.context() as m:
        m.setattr(cli, "run_gh", lambda argv: (_ for _ in ()).throw(OSError("no gh")))
        assert main(["--home", str(tmp_path / "home-gh127"), "batch", "--stack"]) == 0
        assert publish_calls[-1]["gh"](["gh", "--version"]).returncode == 127

    # `publish_finish` raising `GitError`, then `KeyError`: each prints its
    # own line, and the night still exits 0.
    for exc, label in [
        (GitError("gone"), "GitError: gone"),
        (KeyError("x"), "KeyError: 'x'"),
    ]:
        with monkeypatch.context() as m:
            m.setattr(
                finish_module,
                "publish_finish",
                lambda *a, _exc=exc, **k: (_ for _ in ()).throw(_exc),
            )
            home_i = tmp_path / f"home-{type(exc).__name__}"
            assert main(["--home", str(home_i), "batch", "--stack"]) == 0
            printed = capsys.readouterr().out
            assert f"finish: publish stopped: {label}" in printed.splitlines()

    # `github_slug` raising before `publish_finish` is ever reached.
    before = len(publish_calls)
    with monkeypatch.context() as m:
        m.setattr(
            package_phase,
            "github_slug",
            lambda *a, **k: (_ for _ in ()).throw(
                package_phase.PackageError("no slug")
            ),
        )
        home_slug = tmp_path / "home-slug"
        assert main(["--home", str(home_slug), "batch", "--stack"]) == 0
        printed = capsys.readouterr().out
        assert "finish: publish stopped: PackageError: no slug" in printed
    assert len(publish_calls) == before

    # A `None` commit calls no publish.
    before = len(publish_calls)
    with monkeypatch.context() as m:
        m.setattr(finish_module, "commit_finish", lambda *a, **k: None)
        m.setattr(Ledger, "stack_layers", lambda self, batch_id: [])
        home_none = tmp_path / "home-none"
        assert main(["--home", str(home_none), "batch", "--stack"]) == 0
        printed = capsys.readouterr().out
        assert "finish: no layer, so nothing committed" in printed
    assert len(publish_calls) == before


def test_a_finish_writes_its_suite_comparison_beside_its_findings(
    tmp_path, monkeypatch, capsys
):
    """`cli._stack_finish` writes the finishing suite's comparison to
    `verify.json`, beside `findings.json`, on every comparison `verify`
    returns. The file names the commit judged, the base it was judged
    against, and the mirror that holds it. It also carries each new
    failure's own fields, and each head gate result that carries one of
    them (`SA-0368`). A head gate result that only passed, or that
    failed with nothing new, is left out, and a green comparison still
    writes both lists empty."""
    import shutil

    from saffron import finish as finish_module
    from saffron.gates.baseline import NewFailure
    from saffron.gates.contract import Failure, GateResult
    from saffron.gates.suite import SuiteComparison, SuiteRun
    from saffron.phases import package as package_phase

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")
    monkeypatch.setattr(
        cli, "_resolve_queue", lambda *a, **k: _fake_batch_resolution(tmp_path)
    )

    def _fake_run_stack_batch(candidates, ledger, budget_usd, until, runner, **kwargs):
        kwargs["finish"](3, [5, 6])
        return "UNTIL"

    monkeypatch.setattr(cli, "run_stack_batch", _fake_run_stack_batch)
    monkeypatch.setattr(finish_module, "write_findings", lambda *a, **k: Path("x"))
    monkeypatch.setattr(finish_module, "commit_finish", lambda *a, **k: "c" * 40)

    repo_root = Path(__file__).resolve().parents[1]

    def _fake_export(mirror, sha, dest):
        dest_saffron = dest / ".saffron"
        dest_saffron.mkdir(parents=True, exist_ok=True)
        shutil.copy(
            repo_root / ".saffron" / "policy.yaml", dest_saffron / "policy.yaml"
        )
        shutil.copytree(repo_root / ".saffron" / "gates", dest_saffron / "gates")
        return dest

    monkeypatch.setattr(cli.git_mirror, "export_saffron_dir", _fake_export)

    returned: list[object] = []

    def _fake_publish_finish(
        ledger, batch_id, sha, *, mirror, url, slug, verify, gh, workdir, heads=()
    ):
        returned.append(verify("c" * 40, "d" * 40))
        return ["a published line"]

    monkeypatch.setattr(finish_module, "publish_finish", _fake_publish_finish)
    _readiness_passes(monkeypatch, tmp_path)

    def _run(name: str, comparison: SuiteComparison) -> Path:
        monkeypatch.setattr(package_phase, "reverify", lambda **_k: comparison)
        home = tmp_path / name
        assert main(["--home", str(home), "batch", "--stack"]) == 0
        assert "finish: a published line" in capsys.readouterr().out
        return home / "batches" / "v0" / "finish" / "3" / "verify.json"

    failure_a = NewFailure(
        gate="tests", failure=Failure(file="a.py", line=1, code="E1", message="m")
    )
    failure_b = NewFailure(
        gate="lint", failure=Failure(file="", line=None, code="E2", message="n")
    )
    red = SuiteComparison(
        run=SuiteRun(
            results=[
                GateResult(
                    gate="tests",
                    status="fail",
                    tool="pytest 1",
                    failures=[failure_a.failure],
                ),
                GateResult(
                    gate="lint",
                    status="fail",
                    tool="ruff 1",
                    failures=[failure_b.failure],
                ),
                GateResult(gate="format", status="pass", tool="ruff 1"),
                GateResult(
                    gate="types",
                    status="fail",
                    tool="ty 1",
                    failures=[Failure(file="b.py", line=2, code="T1", message="old")],
                ),
            ],
            effective_risk="standard",
            advisory_gates=frozenset(),
        ),
        new_failures=(failure_a, failure_b),
    )
    red_dest = _run("red", red)
    assert returned == [(failure_a, failure_b)]
    red_payload = json.loads(red_dest.read_text())
    assert red_payload["commit"] == "c" * 40
    assert red_payload["base"] == "d" * 40
    assert red_payload["mirror"] == str(tmp_path / "pinned-mirror.git")
    assert red_payload["new_failures"] == [
        {"gate": "tests", "file": "a.py", "line": 1, "code": "E1", "message": "m"},
        {"gate": "lint", "file": "", "line": None, "code": "E2", "message": "n"},
    ]
    assert [GateResult.model_validate(g) for g in red_payload["gates"]] == [
        GateResult(
            gate="tests", status="fail", tool="pytest 1", failures=[failure_a.failure]
        ),
        GateResult(
            gate="lint", status="fail", tool="ruff 1", failures=[failure_b.failure]
        ),
    ]

    green = SuiteComparison(
        run=SuiteRun(
            results=[GateResult(gate="tests", status="pass", tool="pytest 1")],
            effective_risk="standard",
            advisory_gates=frozenset(),
        ),
        new_failures=(),
    )
    green_dest = _run("green", green)
    assert returned[-1] == ()
    green_payload = json.loads(green_dest.read_text())
    assert green_payload["commit"] == "c" * 40
    assert green_payload["base"] == "d" * 40
    assert green_payload["new_failures"] == []
    assert green_payload["gates"] == []


def test_a_stack_batchs_follow_up_judge_runs_the_finishing_suite_on_each_draft_atop_the_top_head(
    tmp_path, monkeypatch
):
    """`cli._stack_follow_ups` hands `follow_up.write_follow_ups` a `judge`
    that calls `finish.judge_draft` atop the top layer's graded head. Its
    `verify` is built from the finishing suite over its own judge
    directory, beside the follow-ups export."""
    from saffron import finish as finish_module
    from saffron.phases import package as package_phase

    rig = _follow_ups_mirror(tmp_path)
    mirror, base_sha = rig.mirror, rig.base_sha

    checkout = tmp_path / "checkout"
    (checkout / ".saffron").mkdir(parents=True)
    (checkout / ".saffron" / "policy.yaml").write_text("gates: {}\n")

    out_dir = tmp_path / "out"
    pinned_url = "https://github.com/o/r.git"

    ledger = Ledger(tmp_path / "ledger.db")
    ledger.upsert_repo("r", pinned_url, str(mirror), policy_sha=None)

    pinned = task.PinnedBase(mirror=mirror, url=pinned_url, base_sha=base_sha)

    top_fields = end_review.LayerFields(
        spec_id="SY-2",
        branch="saffron/SY-2",
        pr_url="",
        base="z" * 40,
        head="2" * 40,
        known="",
        diff_base="z" * 40,
    )
    stack = end_review.StackReview(
        join=None,
        layers=[end_review.LayerReview("k-top", [])],
        fields={"k-top": top_fields},
    )

    monkeypatch.setattr(
        cli, "writer_left", lambda ledger_arg, batch_id, writer_usd: writer_usd
    )

    judge_calls: list[dict] = []

    def _fake_write_follow_ups(ledger_arg, stack_arg, *, judge, **kwargs):
        judge_calls.append({"result": judge(".saffron/specs/SY-3-x.md", "draft text")})
        return []

    monkeypatch.setattr(cli.follow_up, "write_follow_ups", _fake_write_follow_ups)

    draft_calls: list[dict] = []

    def _fake_judge_draft(mirror_, head, path, text, *, workdir, verify):
        result = verify("c" * 40, "d" * 40)
        draft_calls.append(
            {
                "mirror": mirror_,
                "head": head,
                "path": path,
                "text": text,
                "workdir": workdir,
                "result": result,
            }
        )
        return ["a rendered line"]

    monkeypatch.setattr(finish_module, "judge_draft", _fake_judge_draft)

    export_calls: list[tuple] = []

    def _fake_export(mirror_, sha, dest):
        export_calls.append((mirror_, sha, dest))
        dest_saffron = dest / ".saffron"
        dest_saffron.mkdir(parents=True, exist_ok=True)
        # `protected` is non-empty so the finishing policy (which empties
        # it) is distinguishable from the declared one the judge must not use.
        (dest_saffron / "policy.yaml").write_text(
            "gates: {}\nprotected: ['secret/**']\n"
        )
        (dest_saffron / "gates").mkdir(exist_ok=True)
        return dest

    monkeypatch.setattr(cli.git_mirror, "export_saffron_dir", _fake_export)

    reverify_calls: list[dict] = []

    class _Comparison:
        new_failures = ("a", "b")

    def _fake_reverify(**kwargs):
        reverify_calls.append(kwargs)
        return _Comparison()

    monkeypatch.setattr(package_phase, "reverify", _fake_reverify)

    make = cli._stack_follow_ups(
        pinned=pinned,
        repo=checkout,
        ledger=ledger,
        out_dir=out_dir,
        cap_usd=5.0,
        pooled=[],
    )
    result = make("3", stack)

    assert result == []
    assert judge_calls == [{"result": ["a rendered line"]}]

    judge_dir = out_dir / "follow-ups" / "3-judge"
    assert len(draft_calls) == 1
    call = draft_calls[0]
    assert call["mirror"] == mirror
    assert call["head"] == top_fields.head
    assert call["path"] == ".saffron/specs/SY-3-x.md"
    assert call["text"] == "draft text"
    assert call["workdir"] == judge_dir / "tree"
    # The judge's own `verify` returns the suite's new failures, not a count.
    assert call["result"] == ("a", "b")

    assert (mirror, base_sha, judge_dir / "gates") in export_calls
    assert len(reverify_calls) == 1
    rcall = reverify_calls[0]
    # The judge's `verify` runs the finishing suite's own spec and policy,
    # never the repo's declared one (whose `protected` stays non-empty).
    declared_policy, _ = load_policy(judge_dir / "gates")
    expected_spec, expected_policy = finish_module.finish_suite(declared_policy)
    assert rcall["policy"].model_dump() == expected_policy.model_dump()
    assert rcall["policy"].protected == []
    assert rcall["spec"] == expected_spec
    assert rcall["packaged_sha"] == "c" * 40
    assert rcall["new_base_sha"] == "d" * 40


def test_a_stack_batchs_finish_reads_the_heads_its_end_review_graded(
    tmp_path, monkeypatch
):
    """`cli._keeping_graded_heads` wraps the in-batch `_stack_end_review`
    callable. When its result is a `StackReview`, each `fields` entry's
    `head` is copied by task key into the mapping `_stack_finish` reads
    on every call. `run_stack_batch` gets back the review unchanged,
    whether or not `fields` holds anything."""
    from saffron import end_review as end_review_module
    from saffron import finish as finish_module

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")
    monkeypatch.setattr(
        cli, "_resolve_queue", lambda *a, **k: _fake_batch_resolution(tmp_path)
    )

    def _fields(spec_id: str, head: str) -> end_review_module.LayerFields:
        return end_review_module.LayerFields(
            spec_id=spec_id,
            branch=f"saffron/{spec_id}",
            pr_url=f"https://example.invalid/pr/{spec_id}",
            base="b" * 40,
            head=head,
            known="",
            diff_base="c" * 40,
        )

    graded = end_review_module.StackReview(
        join=None,
        layers=[],
        fields={"k1": _fields("TE-1", "1" * 40), "k2": _fields("TE-2", "2" * 40)},
    )

    captured: dict = {}

    def _fake_run_stack_batch(candidates, ledger, budget_usd, until, runner, **kwargs):
        captured["result"] = kwargs["end_review"]("7", 10.5, {})
        kwargs["finish"](3, [5, 6])
        return "DRAINED"

    monkeypatch.setattr(cli, "run_stack_batch", _fake_run_stack_batch)

    finish_heads: dict[str, dict] = {}

    def _fake_write_findings(ledger, batch_id, unrun, dest, *, pooled=(), heads):
        finish_heads["findings"] = dict(heads)
        return dest

    def _fake_commit_finish(
        ledger, batch_id, unrun, *, mirror, workdir, ran_dir, heads
    ):
        finish_heads["commit"] = dict(heads)
        return "c" * 40

    def _fake_publish_finish(
        ledger, batch_id, sha, *, mirror, url, slug, verify, gh, workdir, heads
    ):
        finish_heads["publish"] = dict(heads)
        return []

    monkeypatch.setattr(finish_module, "write_findings", _fake_write_findings)
    monkeypatch.setattr(finish_module, "commit_finish", _fake_commit_finish)
    monkeypatch.setattr(finish_module, "publish_finish", _fake_publish_finish)

    with monkeypatch.context() as m:
        m.setattr(cli, "_stack_end_review", lambda **kwargs: lambda *a: graded)
        _readiness_passes(m, tmp_path)
        home = tmp_path / "home"
        assert main(["--home", str(home), "batch", "--stack"]) == 0

    assert captured["result"] is graded
    expected = {"k1": "1" * 40, "k2": "2" * 40}
    assert finish_heads == {
        "findings": expected,
        "commit": expected,
        "publish": expected,
    }

    # No `fields`: every call still reads `heads`, left empty.
    finish_heads.clear()
    bare = end_review_module.StackReview(join=None, layers=[])
    with monkeypatch.context() as m:
        m.setattr(cli, "_stack_end_review", lambda **kwargs: lambda *a: bare)
        _readiness_passes(m, tmp_path)
        home2 = tmp_path / "home2"
        assert main(["--home", str(home2), "batch", "--stack"]) == 0

    assert captured["result"] is bare
    assert finish_heads == {"findings": {}, "commit": {}, "publish": {}}


def test_a_stack_batch_links_its_pushed_stack_through_a_repo_bound_gh(
    tmp_path, monkeypatch, capsys
):
    """`cli._stack_finish` links its pushed stack only once some published
    line starts with `pushed `. The runner it hands `link_stack` carries
    the batch's own repository and `GH_REPO`, and turns a `gh` that
    cannot start into exit 127. Every other path prints one line saying
    no push was reported, and calls no link."""
    from saffron import finish as finish_module

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")
    monkeypatch.setattr(
        cli, "_resolve_queue", lambda *a, **k: _fake_batch_resolution(tmp_path)
    )

    def _fake_run_stack_batch(candidates, ledger, budget_usd, until, runner, **kwargs):
        kwargs["finish"](3, [5, 6])
        return "UNTIL"

    monkeypatch.setattr(cli, "run_stack_batch", _fake_run_stack_batch)
    monkeypatch.setattr(finish_module, "write_findings", lambda *a, **k: Path("x"))
    monkeypatch.setattr(finish_module, "commit_finish", lambda *a, **k: "c" * 40)

    pushed_lines = [
        "pushed cccccccccccc to saffron/batch-3-finish, draft pull request "
        "https://github.com/o/r/pull/200",
        "worktree left at /p: GitError: busy",
    ]
    monkeypatch.setattr(
        finish_module, "publish_finish", lambda *a, **k: list(pushed_lines)
    )

    link_calls: list[dict] = []

    def _fake_link_stack(ledger, batch_id, *, mirror, url, gh):
        link_calls.append(
            {
                "ledger": ledger,
                "batch_id": batch_id,
                "mirror": mirror,
                "url": url,
                "gh": gh,
            }
        )
        return ["linked line one", "linked line two"]

    monkeypatch.setattr(finish_module, "link_stack", _fake_link_stack)

    _readiness_passes(monkeypatch, tmp_path)
    home = tmp_path / "home"
    # A `--repo` apart from the process's own directory, so a runner that
    # reads `Path.cwd()` in place of the repository fails.
    repo_dir = tmp_path / "target"
    repo_dir.mkdir()
    argv = ["--home", str(home), "batch", "--stack", "--repo", str(repo_dir)]
    assert main(argv) == 0

    printed = capsys.readouterr().out.splitlines()
    expected = [
        f"finish: {pushed_lines[0]}",
        f"finish: {pushed_lines[1]}",
        "finish: linked line one",
        "finish: linked line two",
    ]
    start = printed.index(expected[0])
    assert printed[start : start + 4] == expected
    assert "finish: linked nothing, no line reported a push" not in printed

    assert len(link_calls) == 1
    call = link_calls[0]
    assert call["batch_id"] == 3
    assert call["mirror"] == tmp_path / "pinned-mirror.git"
    assert call["url"] == "https://github.com/o/r.git"

    gh = call["gh"]
    with monkeypatch.context() as m:
        recorded: dict = {}

        def _recorder(argv, **kwargs):
            recorded["argv"] = list(argv)
            recorded.update(kwargs)
            return subprocess.CompletedProcess(argv, 0, "linked\n", "")

        m.setattr(cli.subprocess, "run", _recorder)
        result = gh(["gh", "stack", "link", "--base", "trunk"])
    assert recorded["argv"] == ["gh", "stack", "link", "--base", "trunk"]
    assert recorded["cwd"] == repo_dir.resolve()
    assert recorded["env"]["GH_REPO"] == "o/r"
    assert recorded["env"]["PATH"] == os.environ.get("PATH")
    assert result.returncode == 0

    with monkeypatch.context() as m:

        def _raiser(argv, **kwargs):
            raise OSError("no gh")

        m.setattr(cli.subprocess, "run", _raiser)
        result = gh(["gh", "stack", "link"])
    assert result.returncode == 127

    # The worktree line first, the pushed line second: a link still runs
    # once, since every line is checked, not only the first.
    link_calls.clear()
    with monkeypatch.context() as m:
        m.setattr(
            finish_module,
            "publish_finish",
            lambda *a, **k: [pushed_lines[1], pushed_lines[0]],
        )
        home_i = tmp_path / "home-worktree-first"
        assert main(["--home", str(home_i), "batch", "--stack"]) == 0
    printed = capsys.readouterr().out.splitlines()
    assert len(link_calls) == 1
    assert "finish: linked nothing, no line reported a push" not in printed

    # An escalation line holding `pushed` as a substring, never at its
    # start, calls no link.
    link_calls.clear()
    with monkeypatch.context() as m:
        m.setattr(
            finish_module,
            "publish_finish",
            lambda *a, **k: ["escalate: nothing pushed to x"],
        )
        home_i = tmp_path / "home-escalate"
        assert main(["--home", str(home_i), "batch", "--stack"]) == 0
    printed = capsys.readouterr().out.splitlines()
    assert link_calls == []
    assert printed.count("finish: linked nothing, no line reported a push") == 1

    # A raising publish calls no link.
    link_calls.clear()
    with monkeypatch.context() as m:
        m.setattr(
            finish_module,
            "publish_finish",
            lambda *a, **k: (_ for _ in ()).throw(GitError("gone")),
        )
        home_i = tmp_path / "home-publish-raise"
        assert main(["--home", str(home_i), "batch", "--stack"]) == 0
    printed = capsys.readouterr().out.splitlines()
    assert link_calls == []
    assert printed.count("finish: linked nothing, no line reported a push") == 1

    # A raising commit calls no publish and no link.
    link_calls.clear()
    with monkeypatch.context() as m:
        m.setattr(
            finish_module,
            "commit_finish",
            lambda *a, **k: (_ for _ in ()).throw(GitError("gone")),
        )
        home_i = tmp_path / "home-commit-giterror"
        assert main(["--home", str(home_i), "batch", "--stack"]) == 0
    printed = capsys.readouterr().out.splitlines()
    assert link_calls == []
    assert printed.count("finish: linked nothing, no line reported a push") == 1

    link_calls.clear()
    with monkeypatch.context() as m:
        m.setattr(
            finish_module,
            "commit_finish",
            lambda *a, **k: (_ for _ in ()).throw(ValueError("off")),
        )
        home_i = tmp_path / "home-commit-valueerror"
        assert main(["--home", str(home_i), "batch", "--stack"]) == 0
    printed = capsys.readouterr().out.splitlines()
    assert link_calls == []
    assert printed.count("finish: linked nothing, no line reported a push") == 1

    # A `None` commit calls no publish and no link, with no layer and
    # with one.
    link_calls.clear()
    with monkeypatch.context() as m:
        m.setattr(finish_module, "commit_finish", lambda *a, **k: None)
        m.setattr(Ledger, "stack_layers", lambda self, batch_id: [])
        home_i = tmp_path / "home-none-norow"
        assert main(["--home", str(home_i), "batch", "--stack"]) == 0
    printed = capsys.readouterr().out.splitlines()
    assert link_calls == []
    assert printed.count("finish: linked nothing, no line reported a push") == 1

    link_calls.clear()
    with monkeypatch.context() as m:
        m.setattr(finish_module, "commit_finish", lambda *a, **k: None)
        m.setattr(Ledger, "stack_layers", lambda self, batch_id: [{"position": 1}])
        # `stack_view` would raise `KeyError` on that bare row: this test is
        # about `link_stack`'s own outcome, not the queue page.
        m.setattr(cli, "write_stack_view", lambda *a, **k: None)
        home_i = tmp_path / "home-none-onerow"
        assert main(["--home", str(home_i), "batch", "--stack"]) == 0
    printed = capsys.readouterr().out.splitlines()
    assert link_calls == []
    assert printed.count("finish: linked nothing, no line reported a push") == 1

    # A raising `link_stack` prints its own line and keeps the night's
    # own exit code.
    link_calls.clear()
    with monkeypatch.context() as m:
        m.setattr(
            finish_module,
            "link_stack",
            lambda *a, **k: (_ for _ in ()).throw(GitError("gone")),
        )
        home_i = tmp_path / "home-link-raise"
        assert main(["--home", str(home_i), "batch", "--stack"]) == 0
    printed = capsys.readouterr().out.splitlines()
    assert "finish: nothing linked: GitError: gone" in printed
    assert "finish: linked nothing, no line reported a push" not in printed


# SA-0229: `saffron draft`


def _draft_git_repo(tmp_path, name, specs: dict[str, str] | None = None):
    """A one-commit git repo under `tmp_path/name`, holding `.saffron/specs/`
    seeded with `specs` (name -> text). `--allow-empty`, since one
    arrangement holds no spec at all."""
    repo = tmp_path / name
    (repo / ".saffron" / "specs").mkdir(parents=True)
    for filename, text in (specs or {}).items():
        (repo / ".saffron" / "specs" / filename).write_text(text)
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(
        repo,
        "-c",
        "user.email=t@t",
        "-c",
        "user.name=T",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "base",
    )
    return repo


def _spec_text(spec_id, title):
    return f"---\nid: {spec_id}\ntitle: {title}\ntype: chore\n---\nbody\n"


def _findings_block(findings):
    return "```json\n" + json.dumps({"findings": findings}) + "\n```\n"


def _writer_session(text, **fields):
    fields.setdefault("cost_usd", 0.1)
    fields.setdefault("error", None)
    fields.setdefault("resets_at", None)
    fields.setdefault("session_id", "w")
    fields.setdefault("num_turns", 1)
    return spec_review.SpecWriterSession(
        text=text,
        spec_sha="deadbeef" if text else None,
        **fields,
    )


def _review_session(findings=None, *, no_block=False, **fields):
    fields.setdefault("cost_usd", 0.1)
    fields.setdefault("error", None)
    fields.setdefault("resets_at", None)
    fields.setdefault("session_id", "r")
    fields.setdefault("num_turns", 1)
    text = "no fenced block here\n" if no_block else _findings_block(findings or [])
    return spec_review.SpecReviewSession(text=text, **fields)


def _scripted_draft_adapters(monkeypatch, *, write, reviews=(), revise=None):
    """Patches `cli._draft_adapters` to record its call and hand
    `draft.draft_spec` three scripted callables. The real `draft_spec`
    still runs. Only the cells underneath it are faked."""
    calls = {"adapters": [], "write": [], "review": [], "revise": []}
    reviews_iter = iter(reviews)

    def _adapters(*, pinned, repo, out_dir, spec_id):
        calls["adapters"].append(
            {"pinned": pinned, "repo": repo, "out_dir": out_dir, "spec_id": spec_id}
        )

        def _write(prompt):
            calls["write"].append(prompt)
            if isinstance(write, BaseException):
                raise write
            return write

        def _review(path, text):
            calls["review"].append((path, text))
            nxt = next(reviews_iter)
            if isinstance(nxt, BaseException):
                raise nxt
            return nxt

        def _revise(path, text, review_text):
            calls["revise"].append((path, text, review_text))
            if isinstance(revise, BaseException):
                raise revise
            return revise

        return _write, _review, _revise

    monkeypatch.setattr(cli, "_draft_adapters", _adapters)
    return calls


def test_saffron_draft_writes_the_last_recorded_text_and_exits_by_how_the_draft_ended(
    tmp_path, monkeypatch, capsys
):
    """`saffron draft` exits by how the draft ended and writes the last
    recorded text under `--repo`, untracked, only on `SPEC_DRAFTED` (exit 0)
    or `SPEC_WITHHELD` (exit 1). Every other state, `GATE_ERROR`,
    `RATE_LIMITED`, or a raise from any adapter, exits 2 and writes
    nothing."""

    def _run(idx, *, write, reviews=(), revise=None):
        repo = _draft_git_repo(tmp_path, f"repo-{idx}", {"TE-001-x.md": "x\n"})
        before_head = _rev_parse(repo, "HEAD")
        home = tmp_path / f"home-{idx}"
        item = tmp_path / f"item-{idx}.md"
        item.write_text("an item worth drafting\n")

        _readiness_passes(monkeypatch, tmp_path)
        calls = _scripted_draft_adapters(
            monkeypatch, write=write, reviews=reviews, revise=revise
        )

        code = main(["--home", str(home), "draft", str(item), "--repo", str(repo)])
        return code, repo, before_head, calls

    # 1. Clean after a revision.
    code, repo, before_head, calls = _run(
        1,
        write=_writer_session(_spec_text("TE-002", "First draft")),
        reviews=[
            _review_session(
                [{"severity": "blocker", "claim": "needs a test", "fixes": "build"}]
            ),
            _review_session([{"severity": "note", "claim": "fine"}]),
        ],
        revise=_writer_session(_spec_text("TE-002", "Revised draft")),
    )
    assert code == 0
    files = sorted(p.name for p in (repo / ".saffron" / "specs").glob("*.md"))
    assert files == ["TE-001-x.md", "TE-002-first-draft.md"]
    written = (repo / ".saffron" / "specs" / "TE-002-first-draft.md").read_text()
    assert written == _spec_text("TE-002", "Revised draft")
    assert _rev_parse(repo, "HEAD") == before_head
    status = _git(repo, "status", "--porcelain")
    assert status == "?? .saffron/specs/TE-002-first-draft.md"
    assert len(calls["revise"]) == 1

    # 2. Withheld after a revision.
    code, repo, before_head, calls = _run(
        2,
        write=_writer_session(_spec_text("TE-002", "First draft two")),
        reviews=[
            _review_session(
                [{"severity": "blocker", "claim": "needs a test", "fixes": "build"}]
            ),
            _review_session(
                [{"severity": "blocker", "claim": "wrong shape", "fixes": "scope"}]
            ),
        ],
        revise=_writer_session(_spec_text("TE-002", "Revised draft two")),
    )
    assert code == 1
    written = (repo / ".saffron" / "specs" / "TE-002-first-draft-two.md").read_text()
    assert written == _spec_text("TE-002", "Revised draft two")
    assert _rev_parse(repo, "HEAD") == before_head
    status = _git(repo, "status", "--porcelain")
    assert status == "?? .saffron/specs/TE-002-first-draft-two.md"

    # 3. Withheld at the first review. No revision ever runs.
    code, repo, before_head, calls = _run(
        3,
        write=_writer_session(_spec_text("TE-002", "First draft three")),
        reviews=[
            _review_session(
                [{"severity": "blocker", "claim": "wrong shape", "fixes": "scope"}]
            )
        ],
    )
    assert code == 1
    written = (repo / ".saffron" / "specs" / "TE-002-first-draft-three.md").read_text()
    assert written == _spec_text("TE-002", "First draft three")
    assert calls["revise"] == []

    # 4. The writer's reply declares another id, withheld with no review.
    code, repo, before_head, calls = _run(
        4,
        write=_writer_session(_spec_text("TE-999", "Wrong id")),
    )
    assert code == 1
    written = (repo / ".saffron" / "specs" / "TE-002-wrong-id.md").read_text()
    assert written == _spec_text("TE-999", "Wrong id")
    assert calls["review"] == []
    assert calls["revise"] == []

    # 5. A review with no fenced block errors the task.
    code, repo, before_head, calls = _run(
        5,
        write=_writer_session(_spec_text("TE-002", "Five")),
        reviews=[_review_session(no_block=True)],
    )
    assert code == 2
    assert sorted(p.name for p in (repo / ".saffron" / "specs").glob("*.md")) == [
        "TE-001-x.md"
    ]

    # 6. The writer hits a rate limit. No review ever runs.
    code, repo, before_head, calls = _run(
        6,
        write=_writer_session("", resets_at=5),
    )
    assert code == 2
    assert calls["review"] == []
    assert sorted(p.name for p in (repo / ".saffron" / "specs").glob("*.md")) == [
        "TE-001-x.md"
    ]

    # 7. The review hits a rate limit.
    code, repo, before_head, calls = _run(
        7,
        write=_writer_session(_spec_text("TE-002", "Seven")),
        reviews=[_review_session(resets_at=9)],
    )
    assert code == 2
    assert sorted(p.name for p in (repo / ".saffron" / "specs").glob("*.md")) == [
        "TE-001-x.md"
    ]

    # 8. `write` raises.
    code, repo, before_head, calls = _run(8, write=RuntimeError("boom-write"))
    assert code == 2
    assert "RuntimeError" in capsys.readouterr().out
    assert sorted(p.name for p in (repo / ".saffron" / "specs").glob("*.md")) == [
        "TE-001-x.md"
    ]

    # 9. `review` raises.
    code, repo, before_head, calls = _run(
        9,
        write=_writer_session(_spec_text("TE-002", "Nine")),
        reviews=[RuntimeError("boom-review")],
    )
    assert code == 2
    assert sorted(p.name for p in (repo / ".saffron" / "specs").glob("*.md")) == [
        "TE-001-x.md"
    ]

    # 10. `revise` raises.
    code, repo, before_head, calls = _run(
        10,
        write=_writer_session(_spec_text("TE-002", "Ten")),
        reviews=[
            _review_session(
                [{"severity": "blocker", "claim": "needs a test", "fixes": "build"}]
            )
        ],
        revise=RuntimeError("boom-revise"),
    )
    assert code == 2
    assert sorted(p.name for p in (repo / ".saffron" / "specs").glob("*.md")) == [
        "TE-001-x.md"
    ]


def _draft_specs_dir(repo, specs=(), done=()):
    specs_dir = repo / ".saffron" / "specs"
    specs_dir.mkdir(parents=True, exist_ok=True)
    for filename, text in dict(specs).items():
        (specs_dir / filename).write_text(text)
    if done:
        done_dir = specs_dir / RETIRED_DIRNAME
        done_dir.mkdir(parents=True, exist_ok=True)
        for filename, text in dict(done).items():
            (done_dir / filename).write_text(text)
    return specs_dir


def test_saffron_draft_numbers_its_spec_past_the_working_tree_its_retirees_and_this_repos_tasks(
    tmp_path, monkeypatch
):
    """The drafted spec's id is one more than the highest number of its
    prefix. It looks among the working tree's specs, their `done/`, and
    this repo's own tasks alone."""
    home = tmp_path / "home"
    pinned_url = "https://github.com/o/r.git"
    other_url = "https://github.com/o/other.git"

    seed = Ledger(home / "ledger.db")
    repo_id = seed.upsert_repo(
        "r", pinned_url, str(tmp_path / "m.git"), policy_sha=None
    )
    run_id = seed.create_run(repo_id, "a" * 40)
    seed.create_task(run_id, "TE-011", "s" * 64, "saffron/TE-011")
    other_repo_id = seed.upsert_repo(
        "other", other_url, str(tmp_path / "m2.git"), policy_sha=None
    )
    other_run_id = seed.create_run(other_repo_id, "b" * 40)
    seed.create_task(other_run_id, "TE-040", "s" * 64, "saffron/TE-040")
    seed.close()

    item_text = "an item with a café\r\n"
    item_bytes = item_text.encode("utf-8")
    item_sha = hashlib.sha256(item_bytes).hexdigest()

    write_prompts: list[str] = []

    def _run(idx, *, specs, done=(), expected_id):
        parent = tmp_path / f"parent-{idx}"
        repo = parent / "repo"
        _draft_specs_dir(repo, specs=specs, done=done)
        item = parent / "item.md"
        item.write_bytes(item_bytes)

        _readiness_passes(monkeypatch, tmp_path)
        calls = _scripted_draft_adapters(
            monkeypatch,
            write=_writer_session(_spec_text(expected_id, "Numbered")),
            reviews=[_review_session([{"severity": "note", "claim": "fine"}])],
        )
        monkeypatch.chdir(parent)
        code = main(["--home", str(home), "draft", "item.md", "--repo", str(repo)])
        assert code == 0
        write_prompts.extend(calls["write"])

    # 1. The ledger's own TE-011 is the highest. A low live file seeds the
    # prefix alone.
    _run(1, specs={"TE-005-x.md": "x\n"}, expected_id="TE-012")

    # 2. A live file beats the ledger's current highest (TE-012).
    _run(2, specs={"TE-020-x.md": "x\n"}, expected_id="TE-021")

    # 3. A retired file beats the ledger's current highest (TE-021).
    _run(3, specs={}, done={"TE-030-x.md": "x\n"}, expected_id="TE-031")

    for prompt in write_prompts:
        assert item_text in prompt

    final = Ledger(home / "ledger.db")
    rows = {
        row["spec_id"]: row
        for row in final._db.execute(
            "SELECT t.spec_id, t.spec_sha, t.state, r.base_sha FROM tasks t "
            "JOIN runs r ON r.run_id = t.run_id WHERE r.repo_id = ? "
            "ORDER BY t.task_id",
            (repo_id,),
        ).fetchall()
    }
    assert set(rows) == {"TE-011", "TE-012", "TE-021", "TE-031"}
    for spec_id in ("TE-012", "TE-021", "TE-031"):
        assert rows[spec_id]["spec_sha"] == item_sha
        assert rows[spec_id]["state"] == "SPEC_DRAFTED"
        assert rows[spec_id]["base_sha"] == "a" * 40

    other_rows = final._db.execute(
        "SELECT spec_id FROM tasks t JOIN runs r ON r.run_id = t.run_id "
        "WHERE r.repo_id = ?",
        (other_repo_id,),
    ).fetchall()
    assert [r["spec_id"] for r in other_rows] == ["TE-040"]
    final.close()


def test_saffron_draft_mints_nothing_without_readiness_or_a_single_id_prefix(
    tmp_path, monkeypatch, capsys
):
    """`saffron draft` exits 2 with no run, no task and no adapter built.
    This drives a failed readiness, a working tree with no id prefix or
    more than one, and an item that is not UTF-8."""

    def _no_adapters(**kwargs):
        raise AssertionError("_draft_adapters must not be built")

    def _assert_empty(home):
        ledger = Ledger(home / "ledger.db")
        runs = ledger._db.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
        tasks = ledger._db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        ledger.close()
        assert runs == 0
        assert tasks == 0

    # 1. Readiness fails.
    home = tmp_path / "home-readiness"
    repo = tmp_path / "repo-readiness"
    _draft_specs_dir(repo, specs={"TE-001-x.md": "x\n"})
    item = tmp_path / "item-readiness.md"
    item.write_text("an item\n")
    monkeypatch.setattr(
        cli.preflight,
        "check_readiness",
        lambda *a, **k: preflight.Readiness(False, "mirror", "could not fetch"),
    )
    monkeypatch.setattr(cli, "_draft_adapters", _no_adapters)
    code = main(["--home", str(home), "draft", str(item), "--repo", str(repo)])
    assert code == 2
    printed = capsys.readouterr().out
    assert "draft: readiness failed at mirror: could not fetch" in printed
    _assert_empty(home)

    # 2. The working tree's specs hold no id prefix.
    home = tmp_path / "home-no-prefix"
    repo = tmp_path / "repo-no-prefix"
    _draft_specs_dir(repo, specs={"notes.md": "not a spec id\n"})
    item = tmp_path / "item-no-prefix.md"
    item.write_text("an item\n")
    _readiness_passes(monkeypatch, tmp_path)
    monkeypatch.setattr(cli, "_draft_adapters", _no_adapters)
    code = main(["--home", str(home), "draft", str(item), "--repo", str(repo)])
    assert code == 2
    _assert_empty(home)

    # 3. More than one id prefix. Each bare filename is itself a valid id,
    # so either one minting on a swallowed raise would still be caught.
    home = tmp_path / "home-two-prefixes"
    repo = tmp_path / "repo-two-prefixes"
    _draft_specs_dir(repo, specs={"TE-001.md": "x\n", "SY-002.md": "y\n"})
    item = tmp_path / "item-two-prefixes.md"
    item.write_text("an item\n")
    _readiness_passes(monkeypatch, tmp_path)
    monkeypatch.setattr(cli, "_draft_adapters", _no_adapters)
    code = main(["--home", str(home), "draft", str(item), "--repo", str(repo)])
    assert code == 2
    _assert_empty(home)

    # 4. The item is not UTF-8, beside a valid specs directory.
    home = tmp_path / "home-bad-utf8"
    repo = tmp_path / "repo-bad-utf8"
    _draft_specs_dir(repo, specs={"TE-001-x.md": "x\n"})
    item = tmp_path / "item-bad-utf8.md"
    item.write_bytes(b"\xff\xfe not utf-8")
    _readiness_passes(monkeypatch, tmp_path)
    monkeypatch.setattr(cli, "_draft_adapters", _no_adapters)
    code = main(["--home", str(home), "draft", str(item), "--repo", str(repo)])
    assert code == 2
    _assert_empty(home)


def test_a_draft_writes_reviews_and_revises_in_spec_cells_at_the_pinned_base(
    tmp_path, monkeypatch
):
    """`cli._draft_adapters` returns `write`, `review` and `revise`, and
    each runs one spec session cell seeded at the pinned `base_sha`, with
    gates from that base's export. `write` shares `_stack_revise`'s own
    snapshot sentence. `review`/`revise` delegate to `_stack_review`/
    `_stack_revise` with no layer. `_stack_review`'s own revision sentence
    stays byte-identical when no `sentence=` is given."""
    from saffron.agents.artifacts import hash_artifact

    rig = _spec_session_rig(tmp_path, monkeypatch)
    mirror, bare_sha, base_sha = rig.mirror, rig.bare_sha, rig.base_sha
    repo, out_dir = rig.repo, rig.out_dir
    fetch_calls, cell_up_calls = rig.fetch_calls, rig.cell_up_calls
    unpriv_calls = rig.unpriv_calls

    agent_calls: list[dict] = []

    def _fake_run_agent(
        container, *, prompt, options, spec_id, timeout_s, resume=None, **_kw
    ):
        agent_calls.append(
            {
                "container": container,
                "prompt": prompt,
                "spec_id": spec_id,
                "timeout_s": timeout_s,
            }
        )
        return implement.AttemptResult(
            session_id="s",
            subtype="success",
            terminal_reason=None,
            num_turns=1,
            cost_usd_est=0.1,
        )

    monkeypatch.setattr(implement, "run_agent", _fake_run_agent)

    writer_calls: list[dict] = []

    def _fake_run_spec_writer(container, *, system_prompt, prompt, agent, faults, emit):
        agent(container, prompt=prompt, options={})
        writer_calls.append(
            {"container": container, "system_prompt": system_prompt, "prompt": prompt}
        )
        text = f"drafted text {len(writer_calls)}\n"
        return spec_review.SpecWriterSession(
            text=text,
            cost_usd=0.1,
            error=None,
            resets_at=None,
            session_id="w",
            num_turns=1,
            spec_sha=hash_artifact(text),
        )

    monkeypatch.setattr(spec_review, "run_spec_writer", _fake_run_spec_writer)

    reviewer_calls: list[dict] = []

    def _fake_run_spec_review(container, *, system_prompt, prompt, agent, **kwargs):
        agent(container, prompt=prompt, options={})
        reviewer_calls.append(
            {"container": container, "system_prompt": system_prompt, "prompt": prompt}
        )
        return spec_review.SpecReviewSession(
            text=_findings_block([]),
            cost_usd=0.1,
            error=None,
            resets_at=None,
            session_id="r",
            num_turns=1,
        )

    monkeypatch.setattr(spec_review, "run_spec_review", _fake_run_spec_review)

    pinned = task.PinnedBase(
        mirror=mirror, url="https://github.com/o/r.git", base_sha=base_sha
    )
    write, review, revise = cli._draft_adapters(
        pinned=pinned, repo=repo, out_dir=out_dir, spec_id="TE-900"
    )

    # `write`.
    given_prompt = "context: this drafts a spec.\nid: TE-900\n<item>\nitem\n</item>"
    w = write(given_prompt)
    assert w.text == "drafted text 1\n"
    assert len(cell_up_calls) == 1
    assert cell_up_calls[0]["tree_base"] == base_sha
    assert cell_up_calls[0]["branch"] == "saffron/TE-900"
    assert cell_up_calls[0]["gates_dir"] == out_dir / "spec-write" / "TE-900"
    assert cell_up_calls[0]["thread_env"] == {"X": "base"}
    assert cell_up_calls[0]["cap_add"] == implement.UNPRIVILEGED_BASH_CAPS
    assert len(unpriv_calls) == 1
    assert writer_calls[0]["prompt"] == (
        given_prompt + f"\nbase: {base_sha}\nThe checkout is a snapshot of the base.\n"
    )
    assert agent_calls[0]["spec_id"] == "TE-900"
    assert agent_calls[0]["timeout_s"] == spec_review.SPEC_WRITER_TIMEOUT_S

    # A prompt already ending in a newline gains no blank line.
    write("ends in a newline\n")
    assert writer_calls[1]["prompt"] == (
        "ends in a newline\n"
        f"base: {base_sha}\nThe checkout is a snapshot of the base.\n"
    )

    recorded_path = ".saffron/specs/TE-900-x.md"
    recorded_text = "no frontmatter at all\n"

    # `review`.
    r = review(recorded_path, recorded_text)
    assert r.text == _findings_block([])
    assert len(cell_up_calls) == 3  # two writes, now one review
    assert cell_up_calls[2]["tree_base"] == base_sha
    assert cell_up_calls[2]["branch"] == "saffron/TE-900"
    assert cell_up_calls[2]["gates_dir"] == out_dir / "spec-review" / "TE-900"
    prompt = reviewer_calls[0]["prompt"]
    assert f"spec: {recorded_path}\n" in prompt
    assert f"base: {base_sha}\n" in prompt
    assert cli._SPEC_SESSION_ACCOUNT_LINES in prompt
    assert (
        "No file is queued at this path. The text below is the spec a writer "
        "session just drafted for this task's own review: review that text.\n"
        f"<spec>\n{recorded_text}\n</spec>\n"
    ) in prompt
    assert "A revision replaces the queued file." not in prompt
    assert agent_calls[-1]["spec_id"] == "TE-900"
    assert agent_calls[-1]["timeout_s"] == spec_review.SPEC_REVIEW_TIMEOUT_S

    # `revise`.
    rv = revise(recorded_path, recorded_text, "a review's own text")
    assert rv.text == "drafted text 3\n"
    assert len(cell_up_calls) == 4
    assert cell_up_calls[3]["tree_base"] == base_sha
    assert cell_up_calls[3]["gates_dir"] == out_dir / "spec-write" / "TE-900"
    prompt = writer_calls[2]["prompt"]
    assert "review: the spec review between the review tags below.\n" in prompt
    assert f"spec: {recorded_path}\n" in prompt
    assert f"base: {base_sha}\n" in prompt
    assert "The checkout is a snapshot of the base.\n" in prompt
    assert "<review>\na review's own text\n</review>\n" in prompt
    assert f"<spec>\n{recorded_text}\n</spec>\n" in prompt

    # No layer was ever fetched: every cell above seeded at the pinned base.
    assert fetch_calls == []

    # `_stack_review` with no `sentence` keeps its own revision sentence,
    # byte for byte, for every other caller.
    review_run = cli._stack_review(pinned=pinned, repo=repo, out_dir=out_dir)
    sy1 = Candidate(
        path=Path(recorded_path),
        spec=intake.Spec(id="TE-900", title="t", type="chore"),
        spec_sha="s" * 64,
        task_id=None,
    )
    review_run(sy1, None, spec_text=recorded_text)
    stack_prompt = reviewer_calls[-1]["prompt"]
    assert (
        "A revision replaces the queued file. The text below is that revision: "
        "review that text, and treat a change to what the spec is for as a "
        "scope blocker.\n"
        f"<spec>\n{recorded_text}\n</spec>\n"
    ) in stack_prompt
    assert "No file is queued at this path." not in stack_prompt

    # `write` pinned at the bare commit, which holds no `policy.yaml`:
    # its system prompt is the writer's under an empty `Policy`.
    bare_pinned = task.PinnedBase(
        mirror=mirror, url="https://github.com/o/r.git", base_sha=bare_sha
    )
    bare_write, _bare_review, _bare_revise = cli._draft_adapters(
        pinned=bare_pinned, repo=repo, out_dir=out_dir, spec_id="TE-901"
    )
    bare_write("context: another draft.\nid: TE-901\n<item>\ni\n</item>")
    assert writer_calls[-1]["system_prompt"] == spec_review.spec_writer_system_prompt(
        Policy(), prompts_dir=context.PROMPTS_DIR
    )


def _deferred_finish_home(tmp_path, name, *, status, layers=True):
    """A home and batch tree a `--defer-end-review` night left behind
    (b-8a0c9a), shared by the two `saffron finish` witnesses below.
    A stack base task carries branch `pr/stack-base` and no batch. A
    budget-40.0 batch closes `status`, or stays open for `None`, and
    holds layers `SY-1` on the base and `SY-2` on `SY-1`, unless
    `layers` is `False`. `SY-1`'s spec sets its own default priority,
    and `deferred.json` names `reserve_usd` 6.0 and `writer_usd` 3.0.
    A later, no-layer batch of budget 10.0 closes `BUDGET`, apart from
    the named batch's own id, budget and status.
    """
    home = tmp_path / f"{name}-home"
    repo = tmp_path / f"{name}-repo"
    repo.mkdir()
    mirror = str(tmp_path / f"{name}-mirror.git")

    ledger = Ledger(home / "ledger.db")
    repo_id = ledger.upsert_repo(
        "r", "https://github.com/o/r.git", mirror, policy_sha=None
    )

    base_run = ledger.create_run(repo_id, base_sha="a" * 40)
    base_task_id = ledger.create_task(base_run, "SB-1", "b" * 64, "pr/stack-base")
    ledger.set_task_package(
        base_task_id,
        "READY_FOR_REVIEW",
        "pr/stack-base",
        "d" * 40,
        "https://github.com/o/r/pull/1",
    )

    batch_id = ledger.create_batch(40.0)
    run_id = ledger.create_run(repo_id, base_sha="a" * 40, batch_id=batch_id)
    sy1_task_id = ledger.create_task(run_id, "SY-1", "1" * 64, spec_branch("SY-1"))
    ledger.set_task_package(
        sy1_task_id,
        "READY_FOR_REVIEW",
        spec_branch("SY-1"),
        "e" * 40,
        "https://github.com/o/r/pull/2",
    )
    sy2_task_id = ledger.create_task(run_id, "SY-2", "2" * 64, spec_branch("SY-2"))
    ledger.set_task_package(
        sy2_task_id,
        "READY_FOR_REVIEW",
        spec_branch("SY-2"),
        "f" * 40,
        "https://github.com/o/r/pull/3",
    )
    if layers:
        ledger.record_stack_layer(
            sy1_task_id, position=1, predecessor_task_id=base_task_id, generation=0
        )
        ledger.record_stack_layer(
            sy2_task_id, position=2, predecessor_task_id=sy1_task_id, generation=0
        )
    if status is not None:
        ledger.close_batch(batch_id, status)

    # A newer batch, so a read keyed on "the newest" rather than
    # `batch_id` reads this one, never the named batch, instead.
    newer_batch_id = ledger.create_batch(10.0)
    ledger.close_batch(newer_batch_id, "BUDGET")

    sy2_task_key = ledger._db.execute(
        "SELECT record_key FROM tasks WHERE task_id = ?", (sy2_task_id,)
    ).fetchone()["record_key"]
    ledger.close()

    sy1_spec = intake.Spec(id="SY-1", title="t", type="chore", priority=3)
    sy2_spec = intake.Spec(
        id="SY-2", title="Second layer", type="chore", depends_on=["SY-1"]
    )
    specs = {"SY-1": sy1_spec, "SY-2": sy2_spec}

    out_dir = home / "batches" / "v0"
    deferred_dir = out_dir / "finish" / str(batch_id)
    deferred_dir.mkdir(parents=True)
    payload = {
        "batch_id": batch_id,
        "reserve_usd": 6.0,
        "writer_usd": 3.0,
        "base_sha": "a" * 40,
        "url": "https://github.com/o/r.git",
        "mirror": mirror,
        "repo": str(repo.resolve()),
        "specs": {
            spec_id: spec.model_dump(mode="json", exclude_unset=True)
            for spec_id, spec in specs.items()
        },
    }
    deferred_path = deferred_dir / cli.DEFERRED_NAME
    deferred_path.write_text(json.dumps(payload))

    return SimpleNamespace(
        home=home,
        repo=repo,
        mirror=mirror,
        repo_id=repo_id,
        out_dir=out_dir,
        batch_id=batch_id,
        newer_batch_id=newer_batch_id,
        base_task_id=base_task_id,
        sy1_task_id=sy1_task_id,
        sy2_task_id=sy2_task_id,
        sy2_task_key=sy2_task_key,
        deferred_path=deferred_path,
        payload=payload,
        specs=specs,
    )


def _finish_readiness_passes(monkeypatch):
    monkeypatch.setattr(
        cli.preflight,
        "check_readiness",
        lambda *a, **k: preflight.Readiness(
            True,
            mirror=Path("/pinned-mirror.git"),
            url="https://github.com/o/r.git",
            base_sha="a" * 40,
        ),
    )


def test_saffron_finish_runs_a_deferred_stack_batchs_tail_on_its_own_id_at_its_pinned_base(
    tmp_path, monkeypatch, capsys
):
    """`saffron finish <batch id> --repo <repo>` calls `run_stack_batch`
    once, with an empty order, the batch's own budget, no `until`, the
    file's own shares, and a `StackResume` built from the ledger.

    Every adapter is built at the file's pinned base, on the resolved
    `--repo`. The review and the citation check share one commit cache.
    The follow-up writer's cap is the file's `writer_usd`. The finish
    reads the mapping `_keeping_graded_heads` fills. The stack view is
    written for this batch id, over the file's own specs. Exit code
    and line follow `_batch`'s own mapping of reason to exit."""
    fixture = _deferred_finish_home(tmp_path, "finish-runs", status="UNTIL")
    top_key = fixture.sy2_task_key
    # The newer batch outranks `fixture.batch_id` on "newest".
    assert fixture.newer_batch_id > fixture.batch_id

    stack_runner_calls: list[dict] = []
    stack_end_review_calls: list[dict] = []
    stack_review_calls: list[dict] = []
    stack_cite_calls: list[dict] = []
    stack_revise_calls: list[dict] = []
    stack_mint_calls: list[dict] = []
    stack_base_alive_calls: list[object] = []
    stack_follow_ups_calls: list[dict] = []
    stack_open_prs_calls: list[str] = []
    stack_finish_calls: list[dict] = []
    check_readiness_calls: list[dict] = []
    write_stack_view_calls: list[dict] = []
    run_stack_batch_calls: list[dict] = []

    def _fake_stack_runner(**kwargs):
        # Resolved now, while the real ledger behind `repo_id` is still
        # open. `main` closes it before this test ever reads the call.
        kwargs["resolved_repo_id"] = kwargs["repo_id"]()
        stack_runner_calls.append(kwargs)
        return "runner-sentinel"

    def _fake_stack_end_review(**kwargs):
        stack_end_review_calls.append(kwargs)

        def run(batch_key, reserve_usd, specs):
            return end_review.StackReview(
                join=None,
                layers=[],
                fields={
                    top_key: end_review.LayerFields(
                        spec_id="SY-2",
                        branch=spec_branch("SY-2"),
                        pr_url="https://github.com/o/r/pull/3",
                        base="a" * 40,
                        head="e" * 40,
                        known="",
                        diff_base="a" * 40,
                    )
                },
            )

        return run

    def _fake_stack_review(**kwargs):
        stack_review_calls.append(kwargs)
        return "review-sentinel"

    def _fake_stack_cite(**kwargs):
        stack_cite_calls.append(kwargs)
        return "cite-sentinel"

    def _fake_stack_revise(**kwargs):
        stack_revise_calls.append(kwargs)
        return "revise-sentinel"

    def _fake_stack_mint(**kwargs):
        stack_mint_calls.append(kwargs)
        return "mint-sentinel"

    def _fake_stack_base_alive(pinned_arg):
        stack_base_alive_calls.append(pinned_arg)
        return "alive-sentinel"

    def _fake_stack_follow_ups(**kwargs):
        stack_follow_ups_calls.append(kwargs)
        return "follow-ups-sentinel"

    def _fake_stack_open_prs(slug):
        stack_open_prs_calls.append(slug)
        return "open-prs-sentinel"

    def _fake_stack_finish(**kwargs):
        stack_finish_calls.append(kwargs)
        return "finish-sentinel"

    def _fake_check_readiness(repo_arg, mirror_arg, *, scratch, home, token):
        check_readiness_calls.append(
            {"repo": repo_arg, "mirror": mirror_arg, "home": home}
        )
        return preflight.Readiness(
            True,
            mirror=Path("/pinned-mirror.git"),
            url="https://github.com/o/r.git",
            base_sha="a" * 40,
        )

    def _fake_write_stack_view(out_dir_arg, ledger_arg, specs_arg, *, batch_id):
        write_stack_view_calls.append(
            {"out_dir": out_dir_arg, "specs": specs_arg, "batch_id": batch_id}
        )

    def _fake_run_stack_batch(order, ledger_arg, budget_usd, until, runner, **kwargs):
        run_stack_batch_calls.append(
            {
                "order": order,
                "ledger": ledger_arg,
                "budget_usd": budget_usd,
                "until": until,
                "runner": runner,
                **kwargs,
            }
        )
        kwargs["end_review"](str(fixture.batch_id), kwargs["reserve_usd"], {})
        return "DRAINED"

    monkeypatch.setattr(cli, "_stack_runner", _fake_stack_runner)
    monkeypatch.setattr(cli, "_stack_end_review", _fake_stack_end_review)
    monkeypatch.setattr(cli, "_stack_review", _fake_stack_review)
    monkeypatch.setattr(cli, "_stack_cite", _fake_stack_cite)
    monkeypatch.setattr(cli, "_stack_revise", _fake_stack_revise)
    monkeypatch.setattr(cli, "_stack_mint", _fake_stack_mint)
    monkeypatch.setattr(cli, "_stack_base_alive", _fake_stack_base_alive)
    monkeypatch.setattr(cli, "_stack_follow_ups", _fake_stack_follow_ups)
    monkeypatch.setattr(cli, "_stack_open_prs", _fake_stack_open_prs)
    monkeypatch.setattr(cli, "_stack_finish", _fake_stack_finish)
    monkeypatch.setattr(cli.preflight, "check_readiness", _fake_check_readiness)
    monkeypatch.setattr(cli, "run_stack_batch", _fake_run_stack_batch)
    monkeypatch.setattr(cli, "write_stack_view", _fake_write_stack_view)

    monkeypatch.chdir(fixture.repo.parent)
    argv = [
        "--home",
        str(fixture.home),
        "finish",
        str(fixture.batch_id),
        "--repo",
        fixture.repo.name,
    ]
    assert main(argv) == 0
    out = capsys.readouterr().out
    assert "finish: DRAINED" in out

    [call] = run_stack_batch_calls
    resume = call["resume"]
    assert resume.batch_id == fixture.batch_id
    assert resume.budget_usd == 40.0
    assert resume.stop_reason == "UNTIL"
    assert resume.top.task_id == fixture.sy2_task_id
    assert resume.top.spec == fixture.specs["SY-2"]
    assert resume.top.spec_sha == "2" * 64
    assert resume.top.path == Path("SY-2.md")
    assert resume.position == 2
    assert resume.layer_branches == frozenset(
        {spec_branch("SY-1"), spec_branch("SY-2"), "pr/stack-base"}
    )
    assert resume.specs == fixture.specs

    assert call["order"] == []
    assert call["budget_usd"] == 40.0
    assert call["until"] is None
    assert call["reserve_usd"] == 6.0
    assert call["writer_usd"] == 3.0
    with pytest.raises(AssertionError):
        call["readiness_check"]()
    assert call["stack_base_alive"] == "alive-sentinel"
    assert call["follow_ups"] == "follow-ups-sentinel"
    assert call["open_prs"] == "open-prs-sentinel"
    assert call["mint"] == "mint-sentinel"
    assert call["revise"] == "revise-sentinel"
    assert call["cite"] == "cite-sentinel"
    assert call["runner"] == "runner-sentinel"
    assert call["review"] == "review-sentinel"
    assert call["finish"] == "finish-sentinel"
    batch_rows = Ledger(fixture.home / "ledger.db")._db.execute(
        "SELECT batch_id FROM batches ORDER BY batch_id"
    )
    assert [row[0] for row in batch_rows] == [
        fixture.batch_id,
        fixture.newer_batch_id,
    ]

    pinned = task.PinnedBase(
        mirror=Path(fixture.payload["mirror"]),
        url=fixture.payload["url"],
        base_sha=fixture.payload["base_sha"],
    )

    [runner_kwargs] = stack_runner_calls
    assert runner_kwargs["pinned"] == pinned
    assert runner_kwargs["repo"] == fixture.repo.resolve()
    assert runner_kwargs["resolved_repo_id"] == fixture.repo_id
    assert "stack_base" not in runner_kwargs

    [review_kwargs] = stack_end_review_calls
    assert review_kwargs["pinned"] == pinned
    assert review_kwargs["repo"] == fixture.repo.resolve()
    assert review_kwargs["out_dir"] == fixture.out_dir

    [spec_review_kwargs] = stack_review_calls
    assert spec_review_kwargs["pinned"] == pinned
    assert spec_review_kwargs["repo"] == fixture.repo.resolve()
    assert "stack_base" not in spec_review_kwargs

    [cite_kwargs] = stack_cite_calls
    assert cite_kwargs["pinned"] == pinned
    assert "stack_base" not in cite_kwargs
    assert cite_kwargs["heads"] is spec_review_kwargs["heads"]
    assert cite_kwargs["heads"] == {}

    [revise_kwargs] = stack_revise_calls
    assert revise_kwargs["pinned"] == pinned
    assert revise_kwargs["repo"] == fixture.repo.resolve()
    assert "stack_base" not in revise_kwargs

    [mint_kwargs] = stack_mint_calls
    assert mint_kwargs["pinned"] == pinned
    assert mint_kwargs["repo"] == fixture.repo.resolve()

    assert stack_base_alive_calls == [pinned]

    [follow_ups_kwargs] = stack_follow_ups_calls
    assert follow_ups_kwargs["pinned"] == pinned
    assert follow_ups_kwargs["repo"] == fixture.repo.resolve()
    assert follow_ups_kwargs["cap_usd"] == 3.0
    assert follow_ups_kwargs["out_dir"] == fixture.out_dir

    assert stack_open_prs_calls == ["o/r"]

    [finish_kwargs] = stack_finish_calls
    assert finish_kwargs["pinned"] == pinned
    assert finish_kwargs["repo"] == fixture.repo.resolve()
    assert finish_kwargs["pooled"] is follow_ups_kwargs["pooled"]
    assert finish_kwargs["heads"] == {top_key: "e" * 40}

    [check_call] = check_readiness_calls
    assert check_call["repo"] == fixture.repo.resolve()
    assert check_call["mirror"] == cli._mirror_path(
        fixture.repo.resolve(), fixture.home
    )
    assert check_call["home"] == fixture.home

    [view_call] = write_stack_view_calls
    assert view_call["out_dir"] == fixture.out_dir
    assert view_call["specs"] == fixture.specs
    assert view_call["batch_id"] == fixture.batch_id

    expected = {
        "BUDGET": (0, "finish: BUDGET"),
        "UNTIL": (0, "finish: UNTIL"),
        "INCOMPLETE": (2, "finish: INCOMPLETE"),
        "INFRASTRUCTURE": (2, "finish: INFRASTRUCTURE"),
    }
    for reason, (exit_code, line) in expected.items():
        monkeypatch.setattr(
            cli, "run_stack_batch", lambda *a, _reason=reason, **k: _reason
        )
        assert main(argv) == exit_code
        out = capsys.readouterr().out
        assert line in out


def test_saffron_finish_refuses_a_batch_it_cannot_finish_before_any_cell(
    tmp_path, monkeypatch, capsys
):
    """`saffron finish` refuses before any cell opens. It refuses a
    missing or mismatched `deferred.json`. It refuses a batch id with
    no row, no `status`, or no layer. It refuses a batch that already
    holds an end-review row or a finishing row. It refuses an unset
    `CLAUDE_CODE_OAUTH_TOKEN` and a failed readiness probe.

    Each case prints one line starting `saffron: finish refused:` that
    names why, exits 2, and never calls `run_stack_batch`. The readiness
    case names the probe's own step and detail."""
    run_calls: list[object] = []
    monkeypatch.setattr(
        cli, "run_stack_batch", lambda *a, **k: run_calls.append(1) or "DRAINED"
    )
    _finish_readiness_passes(monkeypatch)

    def _refused(home, batch_id, repo):
        exit_code = main(
            ["--home", str(home), "finish", str(batch_id), "--repo", str(repo)]
        )
        out = capsys.readouterr().out
        assert exit_code == 2
        assert not run_calls
        refusals = [
            line
            for line in out.splitlines()
            if line.startswith("saffron: finish refused:")
        ]
        assert len(refusals) == 1
        return refusals[0]

    # No `deferred.json` at all.
    fixture = _deferred_finish_home(tmp_path, "no-file", status="UNTIL")
    fixture.deferred_path.unlink()
    _refused(fixture.home, fixture.batch_id, fixture.repo)

    # `deferred.json`'s own `batch_id` differs from the one on the command line.
    fixture = _deferred_finish_home(tmp_path, "wrong-id", status="UNTIL")
    rewritten = dict(fixture.payload, batch_id=fixture.batch_id + 1)
    fixture.deferred_path.write_text(json.dumps(rewritten))
    _refused(fixture.home, fixture.batch_id, fixture.repo)

    # The resolved `--repo` is not the file's own `repo`.
    fixture = _deferred_finish_home(tmp_path, "wrong-repo", status="UNTIL")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    _refused(fixture.home, fixture.batch_id, elsewhere)

    # A relative `--repo` that resolves to the file's own `repo` is
    # not refused: the comparison reads the resolved path, not the arg.
    fixture = _deferred_finish_home(tmp_path, "relative-match", status="UNTIL")
    before = len(run_calls)
    with monkeypatch.context() as relative_m:
        relative_m.chdir(fixture.repo.parent)
        exit_code = main(
            [
                "--home",
                str(fixture.home),
                "finish",
                str(fixture.batch_id),
                "--repo",
                fixture.repo.name,
            ]
        )
    out = capsys.readouterr().out
    assert exit_code == 0
    assert "saffron: finish refused:" not in out
    assert len(run_calls) == before + 1
    run_calls.clear()

    # No `batches` row for the id the command line names.
    fixture = _deferred_finish_home(tmp_path, "no-row", status="UNTIL")
    other_dir = fixture.out_dir / "finish" / "99"
    shutil.copytree(fixture.out_dir / "finish" / str(fixture.batch_id), other_dir)
    other_payload = dict(fixture.payload, batch_id=99)
    (other_dir / cli.DEFERRED_NAME).write_text(json.dumps(other_payload))
    _refused(fixture.home, 99, fixture.repo)

    # A row with no `status`, never closed.
    fixture = _deferred_finish_home(tmp_path, "no-status", status=None)
    _refused(fixture.home, fixture.batch_id, fixture.repo)

    # A batch with no layer.
    fixture = _deferred_finish_home(tmp_path, "no-layer", status="UNTIL", layers=False)
    _refused(fixture.home, fixture.batch_id, fixture.repo)

    # A layer already holds an end-review row, one case per status.
    for review_status in ("reviewed", "error", "not_reached"):
        fixture = _deferred_finish_home(
            tmp_path, f"end-review-{review_status}", status="UNTIL"
        )
        ledger = Ledger(fixture.home / "ledger.db")
        ledger.record_end_review(
            fixture.sy2_task_id,
            lens="spec",
            status=review_status,
            cost_usd=0.0,
            error=None,
        )
        ledger.close()
        _refused(fixture.home, fixture.batch_id, fixture.repo)

    # The batch already holds a finishing row.
    fixture = _deferred_finish_home(tmp_path, "already-finished", status="UNTIL")
    ledger = Ledger(fixture.home / "ledger.db")
    ledger.record_stack_finish(
        fixture.batch_id, branch=spec_branch("SY-2"), head_sha="e" * 40, pr_url=None
    )
    ledger.close()
    _refused(fixture.home, fixture.batch_id, fixture.repo)

    # `CLAUDE_CODE_OAUTH_TOKEN` is unset, with a readiness probe that
    # would otherwise pass. Only the explicit check can catch this one.
    fixture = _deferred_finish_home(tmp_path, "no-token", status="UNTIL")
    with monkeypatch.context() as m:
        m.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
        line = _refused(fixture.home, fixture.batch_id, fixture.repo)
    assert "CLAUDE_CODE_OAUTH_TOKEN" in line

    # The readiness probe itself fails, named by its own step and detail.
    fixture = _deferred_finish_home(tmp_path, "readiness-fails", status="UNTIL")
    monkeypatch.setattr(
        cli.preflight,
        "check_readiness",
        lambda *a, **k: preflight.Readiness(False, "mirror", "could not be fetched"),
    )
    line = _refused(fixture.home, fixture.batch_id, fixture.repo)
    assert "mirror" in line
    assert "could not be fetched" in line


def test_an_adopted_pull_request_reaches_the_origin_before_adopt_exits(
    tmp_path, monkeypatch
):
    """`saffron adopt` leaves its `task_push` and `task_package` facts on
    the origin when it exits 0, on a task an earlier command already
    pushed."""
    from saffron.record.refs import RefsRecord

    origin_url = "https://github.com/owner/repo.git"
    repo = _checkout_with_origin(tmp_path, origin_url)
    home = tmp_path / "home"
    home.mkdir()

    real_origin = _bare(tmp_path / "real-origin.git")
    monkeypatch.setenv(
        "GIT_CONFIG_GLOBAL", str(_redirect_push(tmp_path, origin_url, real_origin))
    )

    ledger = _routed_ledger(home / "ledger.db")
    repo_id = _seed_repo(tmp_path, ledger, origin_url)
    task_id = _seed_task(ledger, repo_id, spec_id="SY-7010", state="DIAGNOSING")
    ledger.set_task_state(task_id, "READY_FOR_REVIEW")
    key = ledger.record_key(task_id)
    assert key is not None
    mirror, _ = ledger.record_home(key)
    assert isinstance(ledger._record, RoutedRecord)
    refused = ledger._record.push_unpushed()
    assert refused == []
    ledger.close()

    calls = []
    monkeypatch.setattr(cli.regate, "run_regate", lambda *a, **k: calls.append(a) or 0)
    adopted_url = "https://github.com/owner/repo/pull/91"
    adopted_head = "7" * 40
    monkeypatch.setattr(
        cli,
        "run_gh",
        _fake_gh_names_a_pull_request(
            adopted_url,
            head_branch="saffron/SY-7010",
            number="91",
            head_sha=adopted_head,
        ),
    )

    code = cli.main(
        ["--home", str(home), "adopt", "SY-7010", "91", "--repo", str(repo)]
    )
    assert code == 0
    assert calls == []

    origin_facts = RefsRecord(real_origin).read(key)
    mirror_facts = RefsRecord(mirror).read(key)
    assert origin_facts == mirror_facts
    assert "task_push" in [f.kind for f in origin_facts]
    assert "task_package" in [f.kind for f in origin_facts]


def test_a_package_commands_facts_reach_the_origin_before_it_exits(
    tmp_path, monkeypatch
):
    """`saffron package` leaves the facts PACKAGE writes through
    `package_ready_task` on the origin when it exits 0, on a task an
    earlier command already pushed."""
    from saffron.record.refs import RefsRecord

    origin_url = "https://github.com/owner/repo.git"
    checkout = _checkout_with_origin(tmp_path, origin_url)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "a-token")

    real_origin = _bare(tmp_path / "real-origin.git")
    monkeypatch.setenv(
        "GIT_CONFIG_GLOBAL", str(_redirect_push(tmp_path, origin_url, real_origin))
    )

    ledger = _routed_ledger(home / "ledger.db")
    repo_id = _seed_repo(tmp_path, ledger, origin_url)
    task_id = _seed_task(ledger, repo_id, spec_id="SY-PKG2", state="READY_FOR_REVIEW")
    key = ledger.record_key(task_id)
    assert key is not None
    mirror, _ = ledger.record_home(key)
    assert isinstance(ledger._record, RoutedRecord)
    refused = ledger._record.push_unpushed()
    assert refused == []
    ledger.close()

    def fake_package_ready_task(
        spec_id, *, repo, repo_id, ledger, out_dir, mirror_path, token
    ):
        ledger.record_push(task_id, "f" * 40)
        return package.PackageResult(
            state="READY_FOR_REVIEW",
            pr_url="https://github.com/owner/repo/pull/51",
            branch="saffron/SY-PKG2",
        )

    monkeypatch.setattr(cli, "package_ready_task", fake_package_ready_task)

    code = cli.main(
        ["--home", str(home), "package", "SY-PKG2", "--repo", str(checkout)]
    )
    assert code == 0

    origin_facts = RefsRecord(real_origin).read(key)
    mirror_facts = RefsRecord(mirror).read(key)
    assert origin_facts == mirror_facts
    assert "task_push" in [f.kind for f in origin_facts]


def test_a_refused_record_push_is_printed_with_its_key_and_leaves_the_exit_code(
    tmp_path, monkeypatch, capsys
):
    """A command whose exit push is refused prints one line per refused
    key, naming the key, the refusal's type and its first line of text.
    It exits with its own code, whether it returns or raises, and a key
    whose push lands prints no line of its own."""
    from saffron.record.contract import Fact
    from saffron.record.refs import RefsRecord

    home = tmp_path / "home"
    home.mkdir()

    origin_stale = _bare(tmp_path / "origin-stale.git")
    mirror_stale = _bare(tmp_path / "mirror-stale.git")
    seed = _bare(tmp_path / "seed.git")

    origin_dead = _bare(tmp_path / "origin-dead.git")
    mirror_dead = _bare(tmp_path / "mirror-dead.git")

    origin_ok = _bare(tmp_path / "origin-ok.git")
    mirror_ok = _bare(tmp_path / "mirror-ok.git")

    ledger = _routed_ledger(home / "ledger.db")
    repo_stale = ledger.upsert_repo("stale", str(origin_stale), str(mirror_stale), None)
    repo_dead = ledger.upsert_repo("dead", str(origin_dead), str(mirror_dead), None)
    repo_ok = ledger.upsert_repo("ok", str(origin_ok), str(mirror_ok), None)

    task_stale = _seed_task(ledger, repo_stale, spec_id="SY-S", state="DIAGNOSING")
    key_stale = ledger.record_key(task_stale)
    assert key_stale is not None
    task_dead = _seed_task(ledger, repo_dead, spec_id="SY-D", state="DIAGNOSING")
    key_dead = ledger.record_key(task_dead)
    assert key_dead is not None
    task_ok = _seed_task(ledger, repo_ok, spec_id="SY-O", state="DIAGNOSING")
    key_ok = ledger.record_key(task_ok)
    assert key_ok is not None
    assert isinstance(ledger._record, RoutedRecord)
    # Each key's own ref lands on its origin first, so a later push is a
    # fast-forward unless something diverges or deletes it below.
    assert ledger._record.push_unpushed() == []
    ledger.close()

    # A second writer, sharing no history with `mirror_stale`, pushes its
    # own commit for this key to `origin_stale` first.
    RefsRecord(seed, remote=str(origin_stale)).append(
        key_stale,
        Fact(
            kind="task_state",
            task_key=key_stale,
            at="2026-01-01T00:00:00Z",
            repo="stale",
            batch_key=None,
            payload={"state": "x"},
        ),
    )
    shutil.rmtree(origin_dead)

    # A direct push read, before `cli.main` runs, so the assertion below
    # checks the refusal's own words rather than this test's guess.
    try:
        RefsRecord(mirror_stale, origin=str(origin_stale)).push(
            key_stale, str(origin_stale)
        )
        raise AssertionError("expected the diverged origin to refuse this push")
    except Exception as exc:
        stale_message = str(exc).splitlines()[0]
        # git's reason sits on a later line, so the fold must carry it.
        stale_folded = " ".join(str(exc).split())
        assert "[rejected]" in stale_folded

    def _stub_queue(args, ledger):
        ledger.set_task_state(task_stale, "IMPLEMENTING")
        ledger.set_task_state(task_dead, "IMPLEMENTING")
        ledger.set_task_state(task_ok, "IMPLEMENTING")
        return 0

    monkeypatch.setattr(cli, "_queue", _stub_queue)

    code = cli.main(["--home", str(home), "queue"])

    assert code == 0
    lines = capsys.readouterr().out.splitlines()
    assert not any(
        line.startswith(("hint:", "error:", "fatal:", " ! [rejected]"))
        for line in lines
    )

    stale_lines = [line for line in lines if key_stale in line]
    dead_lines = [line for line in lines if key_dead in line]
    ok_lines = [line for line in lines if key_ok in line]

    assert len(stale_lines) == 1
    assert "StaleWriter" in stale_lines[0]
    assert stale_message in stale_lines[0]
    assert stale_folded in stale_lines[0]
    assert len(dead_lines) == 1
    assert "RecordError" in dead_lines[0]
    assert "StaleWriter" not in dead_lines[0]
    assert ok_lines == []

    # A second, separately seeded command whose handler raises: the
    # refusal still prints, and the raise's own exit code 2 survives.
    home2 = tmp_path / "home2"
    home2.mkdir()
    origin_raising = _bare(tmp_path / "origin-raising.git")
    mirror_raising = _bare(tmp_path / "mirror-raising.git")
    seed2 = _bare(tmp_path / "seed2.git")

    ledger2 = _routed_ledger(home2 / "ledger.db")
    repo_raising = ledger2.upsert_repo(
        "raising", str(origin_raising), str(mirror_raising), None
    )
    task_raising = _seed_task(
        ledger2, repo_raising, spec_id="SY-RA", state="DIAGNOSING"
    )
    key_raising = ledger2.record_key(task_raising)
    assert key_raising is not None
    assert isinstance(ledger2._record, RoutedRecord)
    assert ledger2._record.push_unpushed() == []
    ledger2.close()

    RefsRecord(seed2, remote=str(origin_raising)).append(
        key_raising,
        Fact(
            kind="task_state",
            task_key=key_raising,
            at="2026-01-01T00:00:00Z",
            repo="raising",
            batch_key=None,
            payload={"state": "x"},
        ),
    )

    try:
        RefsRecord(mirror_raising, origin=str(origin_raising)).push(
            key_raising, str(origin_raising)
        )
        raise AssertionError("expected the diverged origin to refuse this push")
    except Exception as exc:
        raising_message = str(exc).splitlines()[0]

    def _stub_reconcile(args, ledger):
        ledger.set_task_state(task_raising, "IMPLEMENTING")
        raise RuntimeError("reconcile boom")

    monkeypatch.setattr(cli, "_reconcile", _stub_reconcile)

    code2 = cli.main(["--home", str(home2), "reconcile"])
    assert code2 == 2

    raising_lines = [
        line for line in capsys.readouterr().out.splitlines() if key_raising in line
    ]
    assert len(raising_lines) == 1
    assert "StaleWriter" in raising_lines[0]
    assert raising_message in raising_lines[0]


def test_every_command_pushes_the_facts_it_appended_before_it_exits(
    tmp_path, monkeypatch
):
    """Every command `main` dispatches over its shared `Ledger` pushes
    what it appended before it returns, raises, or is read as a SIGTERM.
    Driven for all twelve: `cell`, `batch`, `draft`, `queue`, `reconcile`,
    `regate`, `review`, `adopt`, `package`, `finish`, `chains`, `replay`.
    """
    import signal

    from saffron.record.refs import RefsRecord
    from saffron.report.index import QueueLine

    def _seed(name):
        home = tmp_path / name / "home"
        home.mkdir(parents=True)
        mirror = _bare(tmp_path / name / "mirror.git")
        origin = _bare(tmp_path / name / "origin.git")
        ledger = _routed_ledger(home / "ledger.db")
        repo_id = ledger.upsert_repo(name, str(origin), str(mirror), None)
        task_id = _seed_task(ledger, repo_id, spec_id="SY-1", state="DIAGNOSING")
        key = ledger.record_key(task_id)
        assert key is not None
        assert isinstance(ledger._record, RoutedRecord)
        assert ledger._record.push_unpushed() == []
        ledger.close()
        return home, task_id, key, origin

    def _pushed_kinds(origin, key):
        return [fact.kind for fact in RefsRecord(origin).read(key)]

    # `cell`: a stubbed `_run_cell`, returning its own exit code.
    home, task_id, key, origin = _seed("cell")

    def _stub_cell(args, ledger, out_dir):
        ledger.set_task_state(task_id, "IMPLEMENTING")
        return 0

    monkeypatch.setattr(cli, "_run_cell", _stub_cell)
    code = cli.main(
        [
            "--home",
            str(home),
            "cell",
            str(tmp_path / "spec.md"),
            "--repo",
            str(tmp_path),
        ]
    )
    assert code == 0
    assert _pushed_kinds(origin, key) == [
        "task_created",
        "run_created",
        "task_state",
        "task_state",
    ]

    # `batch`: a SIGTERM mid-command, read as exit 143.
    home, task_id, key, origin = _seed("batch")

    def _stub_batch(args, ledger, out_dir):
        ledger.set_task_state(task_id, "IMPLEMENTING")
        signal.raise_signal(signal.SIGTERM)
        return 0

    monkeypatch.setattr(cli, "_batch", _stub_batch)
    code = cli.main(["--home", str(home), "batch", "--repo", str(tmp_path)])
    assert code == 143
    assert _pushed_kinds(origin, key) == [
        "task_created",
        "run_created",
        "task_state",
        "task_state",
    ]

    # `draft`
    home, task_id, key, origin = _seed("draft")

    def _stub_draft(args, ledger, out_dir):
        ledger.set_task_state(task_id, "IMPLEMENTING")
        return 0

    monkeypatch.setattr(cli, "_draft", _stub_draft)
    code = cli.main(
        [
            "--home",
            str(home),
            "draft",
            str(tmp_path / "item.md"),
            "--repo",
            str(tmp_path),
        ]
    )
    assert code == 0
    assert _pushed_kinds(origin, key) == [
        "task_created",
        "run_created",
        "task_state",
        "task_state",
    ]

    # `queue`: a bare `KeyboardInterrupt`, left to propagate out of `main`.
    home, task_id, key, origin = _seed("queue")

    def _stub_queue(args, ledger):
        ledger.set_task_state(task_id, "IMPLEMENTING")
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_queue", _stub_queue)
    with pytest.raises(KeyboardInterrupt):
        cli.main(["--home", str(home), "queue", "--repo", str(tmp_path)])
    assert _pushed_kinds(origin, key) == [
        "task_created",
        "run_created",
        "task_state",
        "task_state",
    ]

    # `reconcile`: a raise, read as exit 2, though nothing wraps it.
    home, task_id, key, origin = _seed("reconcile")

    def _stub_reconcile(args, ledger):
        ledger.set_task_state(task_id, "IMPLEMENTING")
        raise RuntimeError("reconcile boom")

    monkeypatch.setattr(cli, "_reconcile", _stub_reconcile)
    code = cli.main(["--home", str(home), "reconcile", "--repo", str(tmp_path)])
    assert code == 2
    assert _pushed_kinds(origin, key) == [
        "task_created",
        "run_created",
        "task_state",
        "task_state",
    ]

    # `regate`: a bare `KeyboardInterrupt`, re-raised by `_guarding_sigterm`
    # rather than read as a SIGTERM, and left to propagate out of `main`.
    home, task_id, key, origin = _seed("regate")

    def _stub_regate(args, ledger, out_dir):
        ledger.set_task_state(task_id, "IMPLEMENTING")
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_regate", _stub_regate)
    with pytest.raises(KeyboardInterrupt):
        cli.main(["--home", str(home), "regate", "1", "--repo", str(tmp_path)])
    assert _pushed_kinds(origin, key) == [
        "task_created",
        "run_created",
        "task_state",
        "task_state",
    ]

    # `review`
    home, task_id, key, origin = _seed("review")

    def _stub_review(args, ledger, out_dir):
        ledger.set_task_state(task_id, "IMPLEMENTING")
        return 0

    monkeypatch.setattr(cli, "_review", _stub_review)
    code = cli.main(["--home", str(home), "review", "1", "--repo", str(tmp_path)])
    assert code == 0
    assert _pushed_kinds(origin, key) == [
        "task_created",
        "run_created",
        "task_state",
        "task_state",
    ]

    # `adopt`, whose own exit code is 1.
    home, task_id, key, origin = _seed("adopt")

    def _stub_adopt(args, ledger, out_dir):
        ledger.set_task_state(task_id, "IMPLEMENTING")
        return 1

    monkeypatch.setattr(cli, "_adopt", _stub_adopt)
    code = cli.main(
        ["--home", str(home), "adopt", "SY-1", "9", "--repo", str(tmp_path)]
    )
    assert code == 1
    assert _pushed_kinds(origin, key) == [
        "task_created",
        "run_created",
        "task_state",
        "task_state",
    ]

    # `package`
    home, task_id, key, origin = _seed("package")

    def _stub_package(args, ledger, out_dir):
        ledger.set_task_state(task_id, "IMPLEMENTING")
        return 0

    monkeypatch.setattr(cli, "_package", _stub_package)
    code = cli.main(["--home", str(home), "package", "SY-1", "--repo", str(tmp_path)])
    assert code == 0
    assert _pushed_kinds(origin, key) == [
        "task_created",
        "run_created",
        "task_state",
        "task_state",
    ]

    # `finish`: a raise, read as exit 2.
    home, task_id, key, origin = _seed("finish")

    def _stub_finish(args, ledger, out_dir):
        ledger.set_task_state(task_id, "IMPLEMENTING")
        raise RuntimeError("finish boom")

    monkeypatch.setattr(cli, "_finish", _stub_finish)
    code = cli.main(["--home", str(home), "finish", "1", "--repo", str(tmp_path)])
    assert code == 2
    assert _pushed_kinds(origin, key) == [
        "task_created",
        "run_created",
        "task_state",
        "task_state",
    ]

    # `chains`
    home, task_id, key, origin = _seed("chains")

    def _stub_chains(args, ledger, out_dir):
        ledger.set_task_state(task_id, "IMPLEMENTING")
        return 0

    monkeypatch.setattr(cli, "_chains", _stub_chains)
    code = cli.main(["--home", str(home), "chains"])
    assert code == 0
    assert _pushed_kinds(origin, key) == [
        "task_created",
        "run_created",
        "task_state",
        "task_state",
    ]

    # `replay`
    home, task_id, key, origin = _seed("replay")

    def _stub_replay(
        repo_dir, pr_number, *, ledger, out_dir, mirrors_dir, spec_path, timeout_s
    ):
        ledger.set_task_state(task_id, "IMPLEMENTING")
        return QueueLine(
            repo="r",
            spec_id="SY-1",
            state="MERGED",
            attempts=1,
            cost_usd_est=None,
            concerns=0,
            added=0,
            removed=0,
            link="",
        )

    monkeypatch.setattr(cli, "replay", _stub_replay)
    code = cli.main(["--home", str(home), "replay", str(tmp_path), "9"])
    assert code == 0
    assert _pushed_kinds(origin, key) == [
        "task_created",
        "run_created",
        "task_state",
        "task_state",
    ]


def test_a_writers_draft_is_judged_atop_its_head_by_the_repos_form_gates(
    tmp_path, monkeypatch
):
    """`cli._draft_faults` judges a draft with `finish.judge_draft`, atop
    the head it is given, through `_finish_verify`. The policy is narrowed
    to the gates the repo declares `form: true`, read from the policy.
    The core gates still run regardless. A policy declaring no form gate
    passes no `judge`. A parsing draft then gets no fault line, and one
    that does not parse still gets intake's own line."""
    from saffron.gates.baseline import NewFailure
    from saffron.gates.contract import Failure
    from saffron.repos import image as repo_image

    mirror = tmp_path / "mirror"
    mirror.mkdir()
    _git(mirror, "init", "-q")
    (mirror / ".saffron" / "gates").mkdir(parents=True)
    (mirror / ".saffron" / "specs").mkdir(parents=True)
    (mirror / ".saffron" / "specs" / ".gitkeep").write_text("")
    (mirror / ".saffron" / "policy.yaml").write_text(
        "gates:\n"
        "  gate-x: { blocking: true, form: true }\n"
        "  gate-y: { blocking: true, form: true }\n"
        "  gate-z: { blocking: true }\n"
    )
    for name in ("gate-x", "gate-y", "gate-z"):
        _exec_file(mirror / ".saffron" / "gates" / name)
    _git(mirror, "add", "-A")
    _git(mirror, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "base")
    base_sha = _rev_parse(mirror, "HEAD")

    (mirror / "unrelated.txt").write_text("x\n")
    _git(mirror, "add", "-A")
    _git(mirror, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "head")
    head = _rev_parse(mirror, "HEAD")

    policy, _policy_sha = load_policy(mirror)
    pinned = task.PinnedBase(
        mirror=mirror, url="https://github.com/o/r.git", base_sha=base_sha
    )

    draft_path = ".saffron/specs/TE-9-new.md"
    draft_text = (
        "---\nid: TE-9\ntitle: t\ntype: chore\n"
        "acceptance:\n"
        "  - claim: c\n    witness: t.py::test_w\n"
        "---\n\nbody\n"
    )

    reverify_calls: list[dict] = []
    read_during: dict[str, str] = {}

    def _fake_reverify(**kwargs):
        reverify_calls.append(kwargs)
        sha = kwargs["packaged_sha"]
        read_during["parent"] = _rev_parse(mirror, f"{sha}^1")
        read_during["blob"] = _git(mirror, "show", f"{sha}:{draft_path}")

        class _Comparison:
            new_failures = (
                NewFailure(
                    gate="gate-x",
                    failure=Failure(file="a.py", line=1, code="E1", message="m"),
                ),
            )

        return _Comparison()

    monkeypatch.setattr(package, "reverify", _fake_reverify)

    faults = cli._draft_faults(
        pinned=pinned,
        repo=tmp_path / "checkout",
        policy=policy,
        head=head,
        workdir=tmp_path / "workdir",
        path=draft_path,
    )
    result = faults(draft_text)

    assert result == spec_review.DraftFaults(
        parsed=True, lines=("[gate-x] a.py:1 E1: m",)
    )
    assert read_during["parent"] == head
    assert read_during["blob"] == draft_text.strip()

    assert len(reverify_calls) == 1
    rcall = reverify_calls[0]
    assert rcall["mirror"] == mirror
    assert rcall["new_base_sha"] == head
    assert rcall["gates_dir"] == tmp_path / "workdir" / "gates"
    assert rcall["image"] == repo_image.cell_tag(tmp_path / "checkout")
    assert set(rcall["policy"].gates) == {"gate-x", "gate-y"}
    assert rcall["spec"].id == "FINISH-0"

    # No form gate: no judge at all, so a parsing draft gets no fault line
    # and a non-parsing one still gets intake's own line.
    no_form_policy = policy.model_copy(
        update={"gates": {"gate-z": policy.gates["gate-z"]}}
    )
    no_form_faults = cli._draft_faults(
        pinned=pinned,
        repo=tmp_path / "checkout",
        policy=no_form_policy,
        head=head,
        workdir=tmp_path / "workdir-2",
        path=draft_path,
    )
    before = len(reverify_calls)
    assert no_form_faults(draft_text) == spec_review.DraftFaults(parsed=True, lines=())
    assert len(reverify_calls) == before
    broken = no_form_faults("not a spec at all\n")
    assert broken.parsed is False
    assert len(broken.lines) == 1
    assert len(reverify_calls) == before


def test_every_writer_adapter_hands_its_session_the_faults_of_its_own_head(
    tmp_path, monkeypatch
):
    """Each of the three writer adapters hands its session `_draft_faults`
    for the tree its cell opened at, and `emit=print`. `_stack_revise`
    passes its layer's fetched head and the queued file's path.
    `_draft_adapters`'s `write` passes `pinned.base_sha` and no path.
    `_stack_follow_ups`'s `write` passes the top layer's graded head and
    no path. Each passes its own pinned base and the policy it read."""
    draft_faults_calls: list[dict] = []
    counter = [0]

    def _fake_draft_faults(**kwargs):
        draft_faults_calls.append(kwargs)
        counter[0] += 1
        return f"faults-{counter[0]}"

    monkeypatch.setattr(cli, "_draft_faults", _fake_draft_faults)

    writer_calls: list[dict] = []

    def _fake_run_spec_writer(container, *, system_prompt, prompt, agent, faults, emit):
        writer_calls.append({"faults": faults, "emit": emit})
        return spec_review.SpecWriterSession(
            text="",
            cost_usd=0.0,
            error="stub, never written",
            resets_at=None,
            session_id="s",
            num_turns=0,
            spec_sha=None,
        )

    monkeypatch.setattr(spec_review, "run_spec_writer", _fake_run_spec_writer)

    # --- `_stack_revise` ---
    revise_root = tmp_path / "revise"
    revise_root.mkdir()
    rig = _spec_session_rig(revise_root, monkeypatch, ".saffron/specs/SY-1-x.md")
    pinned = task.PinnedBase(
        mirror=rig.mirror, url="https://github.com/o/r.git", base_sha=rig.base_sha
    )
    revise = cli._stack_revise(pinned=pinned, repo=rig.repo, out_dir=rig.out_dir)
    sy1 = rig.candidate("SY-1")
    sy7 = rig.candidate("SY-7")
    revise(sy1, sy7, "spec text", "review text")

    assert len(draft_faults_calls) == 1
    call0 = draft_faults_calls[0]
    assert call0["pinned"] == pinned
    assert call0["repo"] == rig.repo
    assert call0["head"] == "d" * 40
    assert call0["workdir"] == rig.out_dir / "spec-write" / "SY-1" / "judge"
    assert call0["path"] == ".saffron/specs/SY-1-x.md"
    assert call0["policy"].thread_env == {"X": "base"}
    assert writer_calls[0]["faults"] == "faults-1"
    assert writer_calls[0]["emit"] is print

    # --- `_draft_adapters` ---
    draft_root = tmp_path / "draft"
    draft_root.mkdir()
    rig2 = _spec_session_rig(draft_root, monkeypatch, ".saffron/specs/SY-9-x.md")
    pinned2 = task.PinnedBase(
        mirror=rig2.mirror, url="https://github.com/o/r.git", base_sha=rig2.base_sha
    )
    write, _review, _revise2 = cli._draft_adapters(
        pinned=pinned2, repo=rig2.repo, out_dir=rig2.out_dir, spec_id="SY-9"
    )
    write("a prompt")

    assert len(draft_faults_calls) == 2
    call1 = draft_faults_calls[1]
    assert call1["pinned"] == pinned2
    assert call1["repo"] == rig2.repo
    assert call1["head"] == rig2.base_sha
    assert call1["workdir"] == rig2.out_dir / "spec-write" / "SY-9" / "judge"
    assert call1["path"] is None
    assert call1["policy"].thread_env == {"X": "base"}
    assert writer_calls[1]["faults"] == "faults-2"
    assert writer_calls[1]["emit"] is print

    # --- `_stack_follow_ups` ---
    followups_root = tmp_path / "followups"
    followups_root.mkdir()
    rig3 = _follow_ups_mirror(followups_root)
    pinned3_url = "https://github.com/o/r.git"
    ledger = Ledger(followups_root / "ledger.db")
    repo_id = ledger.upsert_repo("r", pinned3_url, str(rig3.mirror), policy_sha=None)
    pinned3 = task.PinnedBase(
        mirror=rig3.mirror, url=pinned3_url, base_sha=rig3.base_sha
    )

    run_id = ledger.create_run(repo_id, rig3.base_sha)
    task_id = ledger.create_task(run_id, "SY-1", "s" * 64, "saffron/SY-1")
    ledger.set_task_package(
        task_id, "READY_FOR_REVIEW", "saffron/SY-1", "2" * 40, "https://pr/1"
    )
    ledger.record_stack_layer(
        task_id, position=1, predecessor_task_id=None, generation=1
    )
    key = ledger.record_key(task_id)
    assert key is not None

    monkeypatch.setattr(cli.runtime, "remove_container", lambda _container: None)

    @contextmanager
    def _fake_layer_cell(fields, **kwargs):
        yield "fake-container"

    monkeypatch.setattr(cli.end_review, "layer_cell", _fake_layer_cell)

    def _fake_qualify(ledger_arg, layers, join, **kwargs):
        return qualify.Qualification(groups=[], pool=[])

    monkeypatch.setattr(cli.qualify, "qualify", _fake_qualify)

    def _fake_write_follow_ups(ledger_arg, stack_arg, *, qualify, write, **kwargs):
        qualify(stack_arg.layers, stack_arg.join)
        group = _follow_up_group(key, "src/a.py", ["c"])
        write(group, "prompt")
        return []

    monkeypatch.setattr(cli.follow_up, "write_follow_ups", _fake_write_follow_ups)

    graded_head = "3" * 40
    graded = replace(
        end_review.layer_fields(ledger, key), head=graded_head, diff_base=graded_head
    )
    stack_graded = end_review.StackReview(
        join=None, layers=[end_review.LayerReview(key, [])], fields={key: graded}
    )
    out_dir3 = followups_root / "out"
    make = cli._stack_follow_ups(
        pinned=pinned3,
        repo=Path("/repo-sentinel"),
        ledger=ledger,
        out_dir=out_dir3,
        cap_usd=1.0,
        pooled=[],
    )
    make("7", stack_graded)

    assert len(draft_faults_calls) == 3
    call2 = draft_faults_calls[2]
    assert call2["pinned"] == pinned3
    assert call2["repo"] == Path("/repo-sentinel")
    assert call2["head"] == graded_head
    assert call2["workdir"] == out_dir3 / "follow-ups" / "7" / "write-judge"
    assert call2["path"] is None
    assert call2["policy"].thread_env == {"X": "base"}
    assert writer_calls[2]["faults"] == "faults-3"
    assert writer_calls[2]["emit"] is print

    ledger.close()


def _end_review_mutants_home(tmp_path, monkeypatch):
    """One closed stack batch of one layer, `SY-1`, whose task row pins
    the mutants commit naming `pinned-find`. `refs/saffron/mutants` has
    since moved to one naming `moved-find`. The mirror holds `.saffron/`
    and `CLAUDE.md` at base. Branch fetches, the critic cell and the two
    lenses are faked, and every `review_layer` call lands in `calls`."""
    mirror = tmp_path / "mirror"
    mirror.mkdir(parents=True)
    _git(mirror, "init", "-q")
    (mirror / ".saffron").mkdir()
    (mirror / ".saffron" / "policy.yaml").write_text("gates: {}\n")
    (mirror / "CLAUDE.md").write_text("claude at base\n")
    _git(mirror, "add", "-A")
    _git(mirror, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "base")
    base_sha = _rev_parse(mirror, "HEAD")
    (mirror / "layer.txt").write_text("layer\n")
    _git(mirror, "add", "-A")
    _git(mirror, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "SY-1")
    layer_sha = _rev_parse(mirror, "HEAD")

    def mutants_commit(find, parent=None):
        text = f"tests/test_sy.py::t:\n  file: src/elsewhere.py\n  find: {find}\n"
        blob = subprocess.run(
            ["git", "-C", str(mirror), "hash-object", "-w", "--stdin"],
            input=text,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        tree = subprocess.run(
            ["git", "-C", str(mirror), "mktree"],
            input=f"100644 blob {blob}\tSY-1.yaml\n",
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        args = ["-c", "user.email=t@t", "-c", "user.name=T", "commit-tree", tree]
        args += ["-m", "mutants"] + (["-p", parent] if parent else [])
        return _git(mirror, *args)

    pinned_commit = mutants_commit("pinned-find")
    _git(
        mirror,
        "update-ref",
        "refs/saffron/mutants",
        mutants_commit("moved-find", parent=pinned_commit),
    )

    url = "https://github.com/o/r.git"
    home = tmp_path / "home"
    repo = tmp_path / "repo"
    repo.mkdir()
    ledger = Ledger(home / "ledger.db")
    repo_id = ledger.upsert_repo("r", url, str(mirror), policy_sha=None)
    batch_id = ledger.create_batch(40.0)
    run_id = ledger.create_run(repo_id, base_sha, batch_id=batch_id)
    task_id = ledger.create_task(
        run_id,
        spec_id="SY-1",
        spec_sha="s" * 64,
        branch=spec_branch("SY-1"),
        mutants_commit=pinned_commit,
    )
    ledger.set_task_package(
        task_id, "READY_FOR_REVIEW", spec_branch("SY-1"), layer_sha, "https://h/1"
    )
    ledger.record_stack_layer(
        task_id, position=1, predecessor_task_id=None, generation=0
    )
    ledger.close_batch(batch_id, "DRAINED")
    ledger.close()

    monkeypatch.setattr(
        cli.package_phase, "fetch_parent_branch", lambda m, u, branch: layer_sha
    )
    monkeypatch.setattr(
        cli.package_phase, "fetch_default_branch", lambda m, u: ("main", base_sha)
    )
    monkeypatch.setattr(
        cli.package_phase,
        "run_gh",
        lambda argv: subprocess.CompletedProcess(argv, 0, "main\n", ""),
    )

    @contextmanager
    def fake_layer_cell(fields, **kwargs):
        yield "critic"

    monkeypatch.setattr(end_review, "layer_cell", fake_layer_cell)
    calls: list = []

    def spy_review_layer(container, fields, **kwargs):
        calls.append((fields.spec_id, list(kwargs["acceptance"])))
        return [review.LensReview(lens, cost_usd=0.0) for lens in end_review.END_LENSES]

    monkeypatch.setattr(end_review, "review_layer", spy_review_layer)
    text = (
        "---\nid: SY-1\ntitle: t\ntype: bug\nacceptance:\n"
        "  - claim: it holds\n    witness: tests/test_sy.py::t\n---\nbody\n"
    )
    return SimpleNamespace(
        home=home,
        repo=repo,
        mirror=mirror,
        url=url,
        base_sha=base_sha,
        batch_id=batch_id,
        spec=intake.parse_spec(text),
        calls=calls,
    )


def test_both_end_review_paths_hand_their_lenses_the_mutants_each_layers_row_pins(
    tmp_path, monkeypatch, capsys
):
    """The in-batch end review and `saffron finish` each hand a layer's
    lenses the mutant its task row pins (b-96508a). The first reads a parsed
    spec text, and the second reads `deferred.json`'s stored specs."""
    pinned_mutant = intake.Mutant(file="src/elsewhere.py", find="pinned-find")

    batch = _end_review_mutants_home(tmp_path / "batch", monkeypatch)
    ledger = Ledger(batch.home / "ledger.db")
    run = cli._stack_end_review(
        pinned=task.PinnedBase(
            mirror=batch.mirror, url=batch.url, base_sha=batch.base_sha
        ),
        repo=batch.repo,
        ledger=ledger,
        out_dir=batch.home / "out",
    )
    assert batch.spec.acceptance[0].mutant is None
    run(str(batch.batch_id), 6.0, {"SY-1": batch.spec})
    ledger.close()
    assert [(s, a[0].mutant) for s, a in batch.calls] == [("SY-1", pinned_mutant)]

    finish = _end_review_mutants_home(tmp_path / "finish", monkeypatch)
    out_dir = finish.home / "batches" / "v0"
    deferred_dir = out_dir / "finish" / str(finish.batch_id)
    deferred_dir.mkdir(parents=True)
    payload = {
        "batch_id": finish.batch_id,
        "reserve_usd": 6.0,
        "writer_usd": 3.0,
        "base_sha": finish.base_sha,
        "url": finish.url,
        "mirror": str(finish.mirror),
        "repo": str(finish.repo.resolve()),
        "specs": {"SY-1": finish.spec.model_dump(mode="json", exclude_unset=True)},
    }
    (deferred_dir / cli.DEFERRED_NAME).write_text(json.dumps(payload))
    assert "mutant" not in json.dumps(payload["specs"])
    _finish_readiness_passes(monkeypatch)
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "t")
    monkeypatch.setattr(cli, "_stack_follow_ups", lambda **kw: lambda b, s: [])
    monkeypatch.setattr(cli, "_stack_finish", lambda **kw: lambda b, unrun: None)
    monkeypatch.setattr(cli, "write_stack_view", lambda *a, **k: None)

    argv = ["--home", str(finish.home), "finish", str(finish.batch_id)]
    assert main([*argv, "--repo", str(finish.repo)]) == 0
    assert "finish: DRAINED" in capsys.readouterr().out
    assert [(s, a[0].mutant) for s, a in finish.calls] == [("SY-1", pinned_mutant)]


def test_both_end_review_paths_print_the_pull_request_base_escalation_and_review_no_layer(
    tmp_path, monkeypatch, capsys
):
    """Both commands that run a stack's end review refuse such a stack
    before any lens: the in-batch end review `_stack_end_review` builds,
    and `saffron finish`. Each prints one line, `end review:
    PullRequestBaseRefused: ` followed by the escalation line for `SY-1`,
    whose pull request targets a branch no layer carries. No layer
    reaches `review_layer`. The resolver's default `gh` is
    `package_phase.run_gh`, looked up when it reads a pull request base,
    so a test that replaces it there reaches that read."""
    expected = (
        "end review: PullRequestBaseRefused: escalate: SY-1's pull request "
        "targets ELSEWHERE, not main"
    )

    # --- with `gh` answering `main`, the in-batch end review reaches SY-1 ---
    matching = _end_review_mutants_home(tmp_path / "matching", monkeypatch)
    ledger = Ledger(matching.home / "ledger.db")
    run = cli._stack_end_review(
        pinned=task.PinnedBase(
            mirror=matching.mirror, url=matching.url, base_sha=matching.base_sha
        ),
        repo=matching.repo,
        ledger=ledger,
        out_dir=matching.home / "out",
    )
    run(str(matching.batch_id), 6.0, {"SY-1": matching.spec})
    ledger.close()
    assert "PullRequestBaseRefused" not in capsys.readouterr().out
    assert [spec_id for spec_id, _ in matching.calls] == ["SY-1"]

    batch = _end_review_mutants_home(tmp_path / "batch", monkeypatch)
    monkeypatch.setattr(
        cli.package_phase,
        "run_gh",
        lambda argv: subprocess.CompletedProcess(argv, 0, "ELSEWHERE\n", ""),
    )
    ledger = Ledger(batch.home / "ledger.db")
    run = cli._stack_end_review(
        pinned=task.PinnedBase(
            mirror=batch.mirror, url=batch.url, base_sha=batch.base_sha
        ),
        repo=batch.repo,
        ledger=ledger,
        out_dir=batch.home / "out",
    )
    run(str(batch.batch_id), 6.0, {"SY-1": batch.spec})
    ledger.close()
    assert expected in capsys.readouterr().out
    assert batch.calls == []

    finish = _end_review_mutants_home(tmp_path / "finish", monkeypatch)
    monkeypatch.setattr(
        cli.package_phase,
        "run_gh",
        lambda argv: subprocess.CompletedProcess(argv, 0, "ELSEWHERE\n", ""),
    )
    out_dir = finish.home / "batches" / "v0"
    deferred_dir = out_dir / "finish" / str(finish.batch_id)
    deferred_dir.mkdir(parents=True)
    payload = {
        "batch_id": finish.batch_id,
        "reserve_usd": 6.0,
        "writer_usd": 3.0,
        "base_sha": finish.base_sha,
        "url": finish.url,
        "mirror": str(finish.mirror),
        "repo": str(finish.repo.resolve()),
        "specs": {"SY-1": finish.spec.model_dump(mode="json", exclude_unset=True)},
    }
    (deferred_dir / cli.DEFERRED_NAME).write_text(json.dumps(payload))
    _finish_readiness_passes(monkeypatch)
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "t")
    monkeypatch.setattr(cli, "_stack_follow_ups", lambda **kw: lambda b, s: [])
    monkeypatch.setattr(cli, "_stack_finish", lambda **kw: lambda b, unrun: None)
    monkeypatch.setattr(cli, "write_stack_view", lambda *a, **k: None)

    argv = ["--home", str(finish.home), "finish", str(finish.batch_id)]
    assert main([*argv, "--repo", str(finish.repo)]) == 0
    assert expected in capsys.readouterr().out
    assert finish.calls == []
