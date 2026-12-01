"""The stack batch's finishing layer commit and its publish (ADR 7, SA-0151, SA-0167)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from saffron.agents.findings import Finding, Severity
from saffron.follow_up import Pooled
from saffron.ledger import Ledger
from saffron.qualify import FollowUpGroup, Qualified


def _git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def _spec_md(spec_id: str, title: str) -> str:
    return f"---\nid: {spec_id}\ntitle: {title}\ntype: chore\n---\nBody.\n"


def _isolate_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The env `commit_finish`'s own fixture isolates git under, reused by
    `publish_finish`'s tests so a hand push below finds no operator config."""
    empty = tmp_path / "empty-home"
    empty.mkdir()
    monkeypatch.setenv("HOME", str(empty))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(empty))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")


def _refs(repo: Path) -> dict[str, str]:
    out = _git(repo, "for-each-ref", "--format=%(objectname) %(refname)")
    refs: dict[str, str] = {}
    for line in out.splitlines():
        sha, ref = line.split(" ", 1)
        refs[ref] = sha
    return refs


def _stack(root: Path, count: int, *, routed: bool = False) -> SimpleNamespace:
    """A linear stack of `count` layers (criterion 1 and 2's own fixture,
    reused by `SA-0170`). A work repository on `trunk`, its bare remote and
    its mirror. A `Ledger` whose tasks and layers are recorded top first,
    out of both task id and position order.

    `routed` is `False` by every caller's own default. Set, it builds
    the `Ledger` with a `RoutedRecord` instead. `remote` then names the
    repo row's own origin, so a witness can push its own exit there.
    """
    origin = root / "origin"
    origin.mkdir(parents=True)
    _git(origin, "init", "-q", "-b", "trunk")
    (origin / "a.py").write_text("a = 0\n")
    _git(origin, "add", "-A")
    _git(origin, "-c", "user.email=o@o", "-c", "user.name=O", "commit", "-qm", "base")

    heads: dict[int, str] = {}
    for n in range(1, count + 1):
        branch = f"saffron/TE-{n}"
        start = "trunk" if n == 1 else f"saffron/TE-{n - 1}"
        _git(origin, "checkout", "-q", "-b", branch, start)
        (origin / "a.py").write_text(f"a = {n}\n")
        _git(origin, "add", "-A")
        _git(
            origin,
            "-c",
            "user.email=o@o",
            "-c",
            "user.name=O",
            "commit",
            "-qm",
            branch,
        )
        heads[n] = _git(origin, "rev-parse", "HEAD")
    _git(origin, "checkout", "-q", "trunk")

    remote = root / "remote.git"
    _git(root, "clone", "-q", "--bare", str(origin), str(remote))
    mirror = root / "mirror.git"
    _git(root, "clone", "-q", "--mirror", str(remote), str(mirror))

    ledger_path = root / "ledger.db"
    if routed:
        from saffron.record.routed import RoutedRecord

        ledger = Ledger(
            ledger_path, record=RoutedRecord(lambda key: ledger.record_home(key))
        )
    else:
        ledger = Ledger(ledger_path)
    base_sha = _git(origin, "rev-parse", "trunk")
    repo_id = ledger.upsert_repo(
        "r",
        str(remote) if routed else "https://example.invalid/o/r.git",
        str(mirror),
        policy_sha=None,
    )
    batch_id = ledger.create_batch(100.0)

    task_ids: dict[int, int] = {}
    for n in range(count, 0, -1):
        spec_id = f"TE-{n}"
        run_id = ledger.create_run(repo_id, base_sha=base_sha, batch_id=batch_id)
        task_id = ledger.create_task(
            run_id, spec_id=spec_id, spec_sha="s" * 64, branch=f"saffron/{spec_id}"
        )
        task_ids[n] = task_id
        ledger.set_task_package(
            task_id,
            "READY_FOR_REVIEW",
            f"saffron/{spec_id}",
            heads[n],
            f"https://github.com/o/r/pull/{100 + n}",
        )
    for n in range(count, 0, -1):
        ledger.record_stack_layer(
            task_ids[n],
            position=n,
            predecessor_task_id=task_ids[n - 1] if n > 1 else None,
            generation=0,
        )

    layers = [
        {
            "position": n,
            "spec_id": f"TE-{n}",
            "branch": f"saffron/TE-{n}",
            "head": heads[n],
            "pr_url": f"https://github.com/o/r/pull/{100 + n}",
            "task_id": task_ids[n],
        }
        for n in range(1, count + 1)
    ]

    return SimpleNamespace(
        root=root,
        origin=origin,
        remote=remote,
        mirror=mirror,
        ledger=ledger,
        ledger_path=ledger_path,
        repo_id=repo_id,
        base_sha=base_sha,
        batch_id=batch_id,
        layers=layers,
        url=str(remote),
        slug="o/r",
    )


def _finishing_commit(mirror: Path, parent: str) -> str:
    tree = _git(mirror, "rev-parse", f"{parent}^{{tree}}")
    return _git(
        mirror,
        "-c",
        "user.email=saffron@localhost",
        "-c",
        "user.name=Saffron",
        "commit-tree",
        tree,
        "-p",
        parent,
        "-m",
        "finish",
    )


def _hand_push(
    remote: Path, branch: str, dest: Path, *, filename: str = "intruder.txt"
) -> str:
    """Clone `remote` at `branch`, commit an intruder's file, and push it
    back. Returns the new head. This is the moved-head half of criterion
    2's escalation table, and of criterion 3's own moved branches."""
    _git(dest.parent, "clone", "-q", "-b", branch, str(remote), str(dest))
    (dest / filename).write_text(f"hand pushed via {filename}\n")
    _git(dest, "add", "-A")
    _git(
        dest, "-c", "user.email=h@h", "-c", "user.name=H", "commit", "-qm", "hand push"
    )
    _git(dest, "push", "-q", "origin", branch)
    return _git(dest, "rev-parse", "HEAD")


def _seed_finish_branch(
    remote: Path, batch_id: int, head_branch: str, dest: Path
) -> None:
    """Pushes `saffron/batch-<batch_id>-finish` to `remote` at `head_branch`'s
    own head, standing in for an earlier finish the lease must refuse."""
    _git(dest.parent, "clone", "-q", "-b", head_branch, str(remote), str(dest))
    _git(
        dest, "push", "-q", "origin", f"HEAD:refs/heads/saffron/batch-{batch_id}-finish"
    )


class _FakeGh:
    """Answers `pr view <url> --json baseRefName` from `bases`, another
    `pr view` with `view_existing`, `pr create` with `create`, `pr ready`
    with success, and `stack link` with `link`. It records every call it
    is given in order."""

    def __init__(
        self,
        bases: dict[str, str],
        *,
        create: tuple[int, str, str] = (
            0,
            "https://github.com/o/r/pull/200\n",
            "",
        ),
        view_existing: tuple[int, str, str] | None = None,
        link: tuple[int, str, str] = (0, "", ""),
    ) -> None:
        self.bases = bases
        self.create = create
        self.view_existing = view_existing
        self.link = link
        self.calls: list[list[str]] = []

    def __call__(self, argv: list[str]) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(argv))
        if argv[:3] == ["gh", "pr", "view"] and "baseRefName" in argv:
            base = self.bases.get(argv[3])
            if base is None:
                return subprocess.CompletedProcess(argv, 1, "", "no such pull request")
            return subprocess.CompletedProcess(argv, 0, base + "\n", "")
        if argv[:3] == ["gh", "pr", "create"]:
            code, out, err = self.create
            return subprocess.CompletedProcess(argv, code, out, err)
        if argv[:3] == ["gh", "pr", "view"]:
            if self.view_existing is None:
                return subprocess.CompletedProcess(argv, 1, "", "no such pull request")
            code, out, err = self.view_existing
            return subprocess.CompletedProcess(argv, code, out, err)
        if argv[:3] == ["gh", "pr", "ready"]:
            return subprocess.CompletedProcess(argv, 0, "", "")
        if argv[:3] == ["gh", "stack", "link"]:
            code, out, err = self.link
            return subprocess.CompletedProcess(argv, code, out, err)
        raise AssertionError(f"unexpected gh call: {argv}")


def _bases(layers: list[dict]) -> dict[str, str]:
    """Each layer's own pull request answered against its predecessor's
    branch, or `trunk` for the bottom layer."""
    return {
        layer["pr_url"]: (layers[i - 1]["branch"] if i > 0 else "trunk")
        for i, layer in enumerate(layers)
    }


def _qual(
    ledger: Ledger,
    task_id: int,
    *,
    lens: str,
    filed: Severity,
    outcome: str,
    file: str,
    claim: str,
    line: int = 3,
    reason: str = "",
) -> None:
    finding = Finding(
        lens=lens, severity=filed, file=file, line=line, claim=claim, anchored=True
    )
    ledger.record_qualification(
        task_id, finding=finding, filed=filed, outcome=outcome, reason=reason
    )


@pytest.fixture
def stack(tmp_path, monkeypatch):
    """The arrangement the `commit_finish` and `write_findings` witnesses
    drive: an origin repo on three stacked branches, its bare mirror, and a
    ledger carrying two batches' tasks, layers and texts."""
    empty = tmp_path / "empty-home"
    empty.mkdir()
    monkeypatch.setenv("HOME", str(empty))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(empty))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")

    origin = tmp_path / "origin"
    origin.mkdir()
    _git(origin, "init", "-q", "-b", "main")
    (origin / "a.py").write_text("a = 0\n")
    specs = origin / ".saffron" / "specs"
    specs.mkdir(parents=True)
    (specs / "TE-1-one.md").write_text(_spec_md("TE-1", "One"))
    (specs / "ten.md").write_text(_spec_md("TE-10", "Ten"))
    (specs / "TE-7-seven.md").write_text(_spec_md("TE-7", "Seven"))
    (specs / "TE-5-five.md").write_text(_spec_md("TE-5", "Five"))
    (specs / "TE-6-six.md").write_text(_spec_md("TE-6", "Six"))
    (specs / "done").mkdir()
    (specs / "done" / "README.md").write_text("Retired specs.\n")
    _git(origin, "add", "-A")
    _git(origin, "-c", "user.email=o@o", "-c", "user.name=O", "commit", "-qm", "base")
    base_sha = _git(origin, "rev-parse", "HEAD")

    def _branch_commit(name: str, content: str) -> str:
        _git(origin, "checkout", "-q", "-b", name)
        (origin / "a.py").write_text(content)
        _git(origin, "add", "-A")
        _git(origin, "-c", "user.email=o@o", "-c", "user.name=O", "commit", "-qm", name)
        return _git(origin, "rev-parse", "HEAD")

    head_10 = _branch_commit("saffron/TE-10", "a = 10\n")
    head_7 = _branch_commit("saffron/TE-7", "a = 17\n")
    head_20 = _branch_commit("saffron/TE-20", "a = 20\n")

    (origin / "extra.txt").write_text("extra\n")
    _git(origin, "add", "-A")
    _git(
        origin, "-c", "user.email=o@o", "-c", "user.name=O", "commit", "-qm", "one more"
    )
    head_20_plus = _git(origin, "rev-parse", "HEAD")

    mirror = tmp_path / "mirror.git"
    _git(tmp_path, "clone", "-q", "--mirror", str(origin), str(mirror))

    ledger = Ledger(tmp_path / "ledger.db")
    repo_id = ledger.upsert_repo(
        "r", "https://example.invalid/o/r.git", str(mirror), policy_sha=None
    )

    def _task(spec_id: str, *, batch_id: int | None) -> int:
        run_id = ledger.create_run(repo_id, base_sha=base_sha, batch_id=batch_id)
        return ledger.create_task(
            run_id, spec_id=spec_id, spec_sha="s" * 64, branch=f"saffron/{spec_id}"
        )

    def _package(task_id: int, spec_id: str, head: str) -> None:
        ledger.set_task_package(
            task_id,
            "READY_FOR_REVIEW",
            f"saffron/{spec_id}",
            head,
            f"https://example.invalid/pr/{spec_id}",
        )

    batch_b = ledger.create_batch(100.0)
    batch_o = ledger.create_batch(100.0)

    te10 = _task("TE-10", batch_id=batch_b)
    _package(te10, "TE-10", head_10)
    te20 = _task("TE-20", batch_id=batch_b)
    _package(te20, "TE-20", head_20)
    te7 = _task("TE-7", batch_id=batch_b)
    _package(te7, "TE-7", head_7)

    te5 = _task("TE-5", batch_id=batch_b)
    ledger.set_task_state(te5, "EXHAUSTED")
    te21 = _task("TE-21", batch_id=batch_b)
    te22 = _task("TE-22", batch_id=batch_b)
    ledger.set_task_state(te22, "EXHAUSTED")
    te23 = _task("TE-23", batch_id=batch_b)
    te24 = _task("TE-24", batch_id=batch_b)

    te6 = _task("TE-6", batch_id=batch_o)
    _package(te6, "TE-6", head_10)
    te26 = _task("TE-26", batch_id=batch_o)
    ledger.set_task_state(te26, "EXHAUSTED")

    te20_outside = _task("TE-20", batch_id=None)
    _package(te20_outside, "TE-20", head_20_plus)

    ledger.record_stack_layer(te7, position=2, predecessor_task_id=te10, generation=0)
    ledger.record_stack_layer(te20, position=3, predecessor_task_id=te7, generation=1)
    ledger.record_stack_layer(te10, position=1, predecessor_task_id=None, generation=0)
    ledger.record_stack_layer(te6, position=1, predecessor_task_id=None, generation=0)

    ledger.record_spec_text(
        te7,
        origin="revision",
        spec_id="TE-7",
        path=".saffron/specs/TE-7-seven.md",
        text=_spec_md("TE-7", "Seven r1"),
    )
    ledger.record_spec_text(
        te7,
        origin="revision",
        spec_id="TE-7",
        path=".saffron/specs/TE-7-seven.md",
        text=_spec_md("TE-7", "Seven r2"),
    )
    ledger.record_spec_text(
        te5,
        origin="revision",
        spec_id="TE-5",
        path=".saffron/specs/TE-5-five.md",
        text=_spec_md("TE-5", "Five r1"),
    )
    ledger.record_spec_text(
        te20,
        origin="follow_up",
        spec_id="TE-20",
        path=".saffron/specs/TE-20-follow.md",
        text=_spec_md("TE-20", "Twenty"),
    )
    ledger.record_spec_text(
        te20,
        origin="revision",
        spec_id="TE-20",
        path=".saffron/specs/TE-20-follow.md",
        text=_spec_md("TE-20", "Twenty r1"),
    )
    ledger.record_spec_text(
        te21,
        origin="follow_up",
        spec_id="TE-21",
        path=".saffron/specs/TE-21-other.md",
        text=_spec_md("TE-21", "Twenty-one"),
    )
    ledger.record_spec_text(
        te22,
        origin="follow_up",
        spec_id="TE-22",
        path=".saffron/specs/TE-22-missed.md",
        text=_spec_md("TE-22", "Twenty-two"),
    )
    ledger.record_spec_text(
        te22,
        origin="revision",
        spec_id="TE-22",
        path=".saffron/specs/TE-22-missed.md",
        text=_spec_md("TE-22", "Twenty-two r1"),
    )
    ledger.record_spec_text(
        te23,
        origin="follow_up",
        spec_id="TE-23",
        path=".saffron/specs/TE-23-refused.md",
        text=_spec_md("TE-23", "Twenty-three"),
    )
    ledger.record_spec_text(
        te6,
        origin="revision",
        spec_id="TE-6",
        path=".saffron/specs/TE-6-six.md",
        text=_spec_md("TE-6", "Six r1"),
    )
    ledger.record_spec_text(
        te26,
        origin="follow_up",
        spec_id="TE-26",
        path=".saffron/specs/TE-26-other.md",
        text=_spec_md("TE-26", "Twenty-six"),
    )

    return SimpleNamespace(
        mirror=mirror,
        ledger=ledger,
        batch_b=batch_b,
        batch_o=batch_o,
        task=_task,
        tasks={
            "TE-10": te10,
            "TE-20": te20,
            "TE-7": te7,
            "TE-5": te5,
            "TE-21": te21,
            "TE-22": te22,
            "TE-23": te23,
            "TE-24": te24,
            "TE-6": te6,
            "TE-26": te26,
        },
        heads={
            "TE-10": head_10,
            "TE-7": head_7,
            "TE-20": head_20,
            "TE-20-plus": head_20_plus,
        },
    )


def test_the_finishing_commit_writes_each_layers_and_unrun_texts_and_moves_no_spec(
    stack, tmp_path
):
    from saffron.finish import commit_finish

    before = _git(stack.mirror, "for-each-ref")

    emitted: list[str] = []
    sha = commit_finish(
        stack.ledger,
        stack.batch_b,
        [stack.tasks["TE-24"], stack.tasks["TE-21"]],
        mirror=stack.mirror,
        workdir=tmp_path / "work",
        ran_dir=tmp_path / "ran",
        emit=emitted.append,
    )
    assert sha is not None

    assert len(emitted) == 2
    assert str(stack.tasks["TE-24"]) in emitted[0]
    assert "TE-20" in emitted[1]

    assert _git(stack.mirror, "rev-parse", f"{sha}^1") == stack.heads["TE-20"]
    author = _git(stack.mirror, "show", "-s", "--format=%an <%ae>", sha)
    assert author == "Saffron <saffron@localhost>"
    subject = _git(stack.mirror, "show", "-s", "--format=%s", sha)
    assert subject == f"saffron batch {stack.batch_b}: finishing layer"

    assert _git(stack.mirror, "for-each-ref") == before
    assert len(_git(stack.mirror, "worktree", "list").splitlines()) == 1

    diff = sorted(
        _git(
            stack.mirror,
            "diff",
            "--no-renames",
            "--name-status",
            f"{stack.heads['TE-20']}..{sha}",
        ).splitlines()
    )
    # Retiring to `done/` is the operator's, beside the item it closes (ADR 7).
    # TE-20 is a follow-up layer, so its own text leaves the commit (below).
    assert diff == sorted(
        [
            "M\t.saffron/specs/TE-7-seven.md",
            "A\t.saffron/specs/TE-21-other.md",
        ]
    )

    assert "Seven r2" in _git(
        stack.mirror, "show", f"{sha}:.saffron/specs/TE-7-seven.md"
    )
    assert "Twenty-one" in _git(
        stack.mirror, "show", f"{sha}:.saffron/specs/TE-21-other.md"
    )
    assert "Ten" in _git(stack.mirror, "show", f"{sha}:.saffron/specs/ten.md")

    assert (tmp_path / "ran" / "TE-20-follow.md").read_text() == _spec_md(
        "TE-20", "Twenty r1"
    )

    empty_batch = stack.ledger.create_batch(10.0)
    before2 = _git(stack.mirror, "for-each-ref")
    result = commit_finish(
        stack.ledger,
        empty_batch,
        [stack.tasks["TE-21"]],
        mirror=stack.mirror,
        workdir=tmp_path / "work2",
        ran_dir=tmp_path / "ran2",
    )
    assert result is None
    assert _git(stack.mirror, "for-each-ref") == before2


def test_the_finishing_commit_leaves_out_each_follow_up_layer_that_ran_and_writes_its_text_to_the_ran_directory(
    stack, tmp_path
):
    """A second follow-up layer, `TE-25`, above `TE-20` in the stack:
    both leave the commit and both land in `ran_dir`, exactly."""
    from saffron.finish import commit_finish

    te25 = stack.task("TE-25", batch_id=stack.batch_b)
    stack.ledger.set_task_package(
        te25,
        "READY_FOR_REVIEW",
        "saffron/TE-25",
        stack.heads["TE-20"],
        "https://example.invalid/pr/TE-25",
    )
    stack.ledger.record_stack_layer(
        te25, position=4, predecessor_task_id=stack.tasks["TE-20"], generation=1
    )
    stack.ledger.record_spec_text(
        te25,
        origin="follow_up",
        spec_id="TE-25",
        path=".saffron/specs/TE-25-new.md",
        text=_spec_md("TE-25", "Twenty-five"),
    )

    emitted: list[str] = []
    sha = commit_finish(
        stack.ledger,
        stack.batch_b,
        [stack.tasks["TE-24"], stack.tasks["TE-21"]],
        mirror=stack.mirror,
        workdir=tmp_path / "work",
        ran_dir=tmp_path / "ran",
        emit=emitted.append,
    )
    assert sha is not None

    assert len(emitted) == 3
    assert str(stack.tasks["TE-24"]) in emitted[0]
    assert "TE-20" in emitted[1]
    assert str(tmp_path / "ran" / "TE-20-follow.md") in emitted[1]
    assert "TE-25" in emitted[2]
    assert str(tmp_path / "ran" / "TE-25-new.md") in emitted[2]

    diff = sorted(
        _git(
            stack.mirror,
            "diff",
            "--no-renames",
            "--name-status",
            f"{stack.heads['TE-20']}..{sha}",
        ).splitlines()
    )
    assert diff == sorted(
        [
            "M\t.saffron/specs/TE-7-seven.md",
            "A\t.saffron/specs/TE-21-other.md",
        ]
    )

    ran = tmp_path / "ran"
    assert sorted(p.name for p in ran.iterdir()) == [
        "TE-20-follow.md",
        "TE-25-new.md",
    ]
    assert (ran / "TE-20-follow.md").read_text() == _spec_md("TE-20", "Twenty r1")
    assert (ran / "TE-25-new.md").read_text() == _spec_md("TE-25", "Twenty-five")


def test_the_finish_refuses_a_symlink_on_any_path_it_writes(
    stack, tmp_path, monkeypatch
):
    """The finish refuses a symlink on any of the four components a pending
    write meets below the worktree. It refuses a regular file where
    `.saffron/specs` stands. Two finishes commit: one where a symlink sits
    on a path nothing pending writes, one where the worktree's own parent is
    itself a symlink."""
    from saffron.finish import commit_finish
    from saffron.repos import mirror as git_mirror

    real_add_worktree = git_mirror.add_worktree
    unrun = [stack.tasks["TE-24"], stack.tasks["TE-21"]]

    def _snapshot(root: Path) -> dict[str, bytes | str]:
        if not root.exists():
            return {}
        snap: dict[str, bytes | str] = {}
        for p in sorted(root.rglob("*")):
            rel = str(p.relative_to(root))
            if p.is_symlink():
                snap[rel] = os.readlink(p)
            elif p.is_file():
                snap[rel] = p.read_bytes()
        return snap

    def _refused_case(name: str, component: str, plant) -> None:
        outside = tmp_path / f"{name}-outside"
        outside.mkdir()
        workdir = tmp_path / f"{name}-work"
        after: dict[str, dict[str, bytes | str]] = {}

        def _wrapped(mirror, sha, dest):
            dest = real_add_worktree(mirror, sha, dest)
            plant(dest, outside)
            after["snapshot"] = _snapshot(outside)
            return dest

        before_refs = _git(stack.mirror, "for-each-ref")
        before_objects = _git(stack.mirror, "count-objects", "-v")
        with monkeypatch.context() as m:
            m.setattr(git_mirror, "add_worktree", _wrapped)
            with pytest.raises(ValueError) as excinfo:
                commit_finish(
                    stack.ledger,
                    stack.batch_b,
                    unrun,
                    mirror=stack.mirror,
                    workdir=workdir,
                    ran_dir=tmp_path / f"{name}-ran",
                )

        message = str(excinfo.value)
        assert component in message
        idx = message.index(component) + len(component)
        assert (idx == len(message)) or message[idx] not in "/\\"
        assert str(workdir) not in message
        assert _snapshot(outside) == after["snapshot"]
        assert _git(stack.mirror, "for-each-ref") == before_refs
        assert _git(stack.mirror, "count-objects", "-v") == before_objects
        assert len(_git(stack.mirror, "worktree", "list").splitlines()) == 1

    def _plant_saffron_dir(dest: Path, outside: Path) -> None:
        moved = outside / "saffron"
        shutil.move(str(dest / ".saffron"), str(moved))
        (dest / ".saffron").symlink_to(moved)

    def _plant_specs_dir(dest: Path, outside: Path) -> None:
        shutil.move(str(dest / ".saffron" / "specs"), str(dest / "specs-moved"))
        (dest / ".saffron" / "specs").symlink_to(Path("..") / "specs-moved")

    def _plant_committed_file(dest: Path, outside: Path) -> None:
        target = outside / "seven.md"
        target.write_text("outside seven\n")
        (dest / ".saffron" / "specs" / "TE-7-seven.md").unlink()
        (dest / ".saffron" / "specs" / "TE-7-seven.md").symlink_to(target)

    def _plant_dangling(dest: Path, outside: Path) -> None:
        (dest / ".saffron" / "specs" / "TE-21-other.md").symlink_to(
            outside / "never-there.md"
        )

    _refused_case("saffron-dir", ".saffron", _plant_saffron_dir)
    _refused_case("specs-dir", ".saffron/specs", _plant_specs_dir)
    _refused_case(
        "committed-file", ".saffron/specs/TE-7-seven.md", _plant_committed_file
    )
    _refused_case("dangling", ".saffron/specs/TE-21-other.md", _plant_dangling)

    def _plant_specs_file(dest: Path, outside: Path) -> None:
        shutil.rmtree(dest / ".saffron" / "specs")
        (dest / ".saffron" / "specs").write_text("a file, not a directory\n")

    _refused_case("specs-file", ".saffron/specs", _plant_specs_file)

    # A symlink on a path nothing pending writes does not block the finish:
    # TE-1-one.md is in the base tree, and no pending row writes it.
    outside = tmp_path / "unwritten-outside"
    outside.mkdir()
    target = outside / "one.md"
    target.write_text("base one\n")

    def _wrapped_unwritten(mirror, sha, dest):
        dest = real_add_worktree(mirror, sha, dest)
        (dest / ".saffron" / "specs" / "TE-1-one.md").unlink()
        (dest / ".saffron" / "specs" / "TE-1-one.md").symlink_to(target)
        return dest

    with monkeypatch.context() as m:
        m.setattr(git_mirror, "add_worktree", _wrapped_unwritten)
        sha = commit_finish(
            stack.ledger,
            stack.batch_b,
            unrun,
            mirror=stack.mirror,
            workdir=tmp_path / "unwritten-work",
            ran_dir=tmp_path / "unwritten-ran",
        )
    assert sha is not None
    assert target.read_bytes() == b"base one\n"

    # The worktree's own parent is a symlink: the check never walks above it.
    link_parent = tmp_path / "link"
    real_parent = tmp_path / "real-parent"
    real_parent.mkdir()
    link_parent.symlink_to(real_parent)
    sha2 = commit_finish(
        stack.ledger,
        stack.batch_b,
        unrun,
        mirror=stack.mirror,
        workdir=link_parent / "work",
        ran_dir=tmp_path / "link-ran",
    )
    assert sha2 is not None


def test_a_draft_is_judged_on_its_own_commit_atop_the_head_under_a_ref_the_judge_removes(
    stack, tmp_path, monkeypatch
):
    from saffron.finish import judge_draft
    from saffron.gates.baseline import NewFailure
    from saffron.gates.contract import Failure
    from saffron.repos import mirror as git_mirror

    head = stack.heads["TE-20"]
    path = ".saffron/specs/TE-25-new.md"
    text = _spec_md("TE-25", "Twenty-five")

    def _unreachable(sha, base):
        raise AssertionError("verify must not run")

    for bad_path in (".saffron/specs/done/x.md", "CLAUDE.md"):
        before_refs = _refs(stack.mirror)
        with pytest.raises(ValueError, match=re.escape(bad_path)):
            judge_draft(
                stack.mirror,
                head,
                bad_path,
                text,
                workdir=tmp_path / "bad-work",
                verify=_unreachable,
            )
        assert _refs(stack.mirror) == before_refs
        assert len(_git(stack.mirror, "worktree", "list").splitlines()) == 1

    real_add_worktree = git_mirror.add_worktree

    def _plant_saffron_dir(dest: Path) -> None:
        moved = tmp_path / "judge-saffron-outside"
        shutil.move(str(dest / ".saffron"), str(moved))
        (dest / ".saffron").symlink_to(moved)

    def _plant_specs_dir(dest: Path) -> None:
        shutil.move(str(dest / ".saffron" / "specs"), str(dest / "specs-moved"))
        (dest / ".saffron" / "specs").symlink_to(Path("..") / "specs-moved")

    def _plant_path_itself(dest: Path) -> None:
        target = tmp_path / "judge-path-outside.md"
        target.write_text("outside\n")
        (dest / ".saffron" / "specs" / "TE-25-new.md").symlink_to(target)

    def _refused_symlink(name: str, plant) -> None:
        workdir = tmp_path / f"judge-{name}-work"

        def _wrapped(mirror, sha, dest):
            dest = real_add_worktree(mirror, sha, dest)
            plant(dest)
            return dest

        before_refs = _refs(stack.mirror)
        with monkeypatch.context() as m:
            m.setattr(git_mirror, "add_worktree", _wrapped)
            with pytest.raises(ValueError):
                judge_draft(
                    stack.mirror,
                    head,
                    path,
                    text,
                    workdir=workdir,
                    verify=_unreachable,
                )
        assert _refs(stack.mirror) == before_refs
        assert len(_git(stack.mirror, "worktree", "list").splitlines()) == 1

    _refused_symlink("saffron-dir", _plant_saffron_dir)
    _refused_symlink("specs-dir", _plant_specs_dir)
    _refused_symlink("path-itself", _plant_path_itself)

    workdir = tmp_path / "judge-work"
    calls: list[tuple[str, str]] = []

    def _verify_green(sha: str, base: str) -> list[NewFailure]:
        calls.append((sha, base))
        assert base == head
        during = _refs(stack.mirror)
        judge_refs = {
            ref: v
            for ref, v in during.items()
            if ref.startswith("refs/heads/saffron-judge/")
        }
        assert judge_refs == {list(judge_refs)[0]: sha}
        assert _git(stack.mirror, "rev-parse", f"{sha}^1") == head
        assert _git(stack.mirror, "show", f"{sha}:{path}") == text.strip()
        added = _git(stack.mirror, "diff", "--name-status", f"{head}..{sha}")
        assert added.splitlines() == [f"A\t{path}"]
        return [
            NewFailure(
                gate="tests",
                failure=Failure(file="a.py", line=3, code="E1", message="boom"),
            ),
            NewFailure(
                gate="size",
                failure=Failure(file="", line=None, code="E2", message="too big"),
            ),
            NewFailure(
                gate="lint",
                failure=Failure(file="b.py", line=None, code="E3", message="bad"),
            ),
            NewFailure(
                gate="lint",
                failure=Failure(file="c.py", line=0, code="E4", message="top"),
            ),
        ]

    before_refs = _refs(stack.mirror)
    lines = judge_draft(
        stack.mirror, head, path, text, workdir=workdir, verify=_verify_green
    )
    assert lines == [
        "[tests] a.py:3 E1: boom",
        "[size] E2: too big",
        "[lint] b.py:? E3: bad",
        "[lint] c.py:0 E4: top",
    ]
    assert len(calls) == 1
    assert _refs(stack.mirror) == before_refs
    assert len(_git(stack.mirror, "worktree", "list").splitlines()) == 1

    def _verify_raise(sha: str, base: str) -> list[NewFailure]:
        calls.append((sha, base))
        raise RuntimeError("suite broke")

    before_refs2 = _refs(stack.mirror)
    with pytest.raises(RuntimeError, match="suite broke"):
        judge_draft(
            stack.mirror,
            head,
            path,
            _spec_md("TE-25", "Twenty-five r2"),
            workdir=workdir,
            verify=_verify_raise,
        )
    assert len(calls) == 2
    assert _refs(stack.mirror) == before_refs2
    assert len(_git(stack.mirror, "worktree", "list").splitlines()) == 1


def test_a_spec_text_outside_the_spec_directory_or_off_its_hash_is_refused_before_any_commit(
    stack, tmp_path, monkeypatch
):
    from saffron.finish import commit_finish
    from saffron.repos import mirror as git_mirror

    bad_paths = [
        ".saffron/specs/../CLAUDE.md",
        ".saffron/specs/done/x.md",
        "CLAUDE.md",
        ".saffron/specs/x.txt",
        ".saffron/specs/x.md/../../CLAUDE.md",
    ]
    real_spec_text = stack.ledger.spec_text

    def _bad_row(task_id: int, **overrides):
        def _stand_in(tid: int):
            row = real_spec_text(tid)
            if tid != task_id or row is None:
                return row
            data = dict(row)
            data.update(overrides)
            return data

        return _stand_in

    def _assert_refused(
        task_id: int, is_unrun: bool, i: int, match: str, **overrides
    ) -> None:
        with monkeypatch.context() as m:
            m.setattr(stack.ledger, "spec_text", _bad_row(task_id, **overrides))
            calls: list[tuple] = []
            m.setattr(
                git_mirror,
                "add_worktree",
                lambda mirror, sha, dest: calls.append((mirror, sha, dest)),
            )
            before = _git(stack.mirror, "count-objects", "-v")
            # The message names this row, so a raise on another row fails it.
            with pytest.raises(ValueError, match=match):
                commit_finish(
                    stack.ledger,
                    stack.batch_b,
                    [task_id] if is_unrun else [],
                    mirror=stack.mirror,
                    workdir=tmp_path / f"bad-{task_id}-{i}",
                    ran_dir=tmp_path / f"bad-{task_id}-{i}-ran",
                )
            assert calls == []
            assert _git(stack.mirror, "count-objects", "-v") == before

    for spec_id, is_unrun in [("TE-7", False), ("TE-21", True)]:
        task_id = stack.tasks[spec_id]
        for i, bad_path in enumerate(bad_paths):
            _assert_refused(task_id, is_unrun, i, re.escape(bad_path), path=bad_path)
        _assert_refused(
            task_id,
            is_unrun,
            len(bad_paths),
            f"{spec_id}.*does not match its hash",
            spec_sha="0" * 64,
        )


def test_findings_json_holds_each_layers_findings_and_each_follow_up_that_added_no_layer(
    stack, tmp_path
):
    """`finish.write_findings` pools a layer's qualified findings against
    the follow-up writer's pooled groups. It keeps a generation-1 layer's
    own critic findings, and a plain follow-up's. It also lists the
    follow-ups a layer never swallowed (`b-792ab2` step 8, section 4)."""
    from saffron.finish import FINDINGS_NAME, write_findings

    ledger = stack.ledger
    te10 = stack.tasks["TE-10"]
    te7 = stack.tasks["TE-7"]
    te20 = stack.tasks["TE-20"]
    te6 = stack.tasks["TE-6"]

    # The qualifications table, in the order given.
    _qual(
        ledger,
        te7,
        lens="spec",
        filed="concern",
        outcome="qualified",
        file="qualified.py",
        claim="pooled spec",
    )
    _qual(
        ledger,
        te10,
        lens="join",
        filed="blocker",
        outcome="qualified",
        file="qualified.py",
        claim="join",
    )
    _qual(
        ledger,
        te10,
        lens="spec",
        filed="concern",
        outcome="qualified",
        file="qualified.py",
        claim="pooled spec",
    )
    _qual(
        ledger,
        te10,
        lens="spec",
        filed="concern",
        outcome="qualified",
        file="written.py",
        claim="written",
    )
    _qual(
        ledger,
        te10,
        lens="spec",
        filed="concern",
        outcome="qualified",
        file="qualified.py",
        claim="pooled spec",
        line=4,
    )
    _qual(
        ledger,
        te10,
        lens="spec",
        filed="concern",
        outcome="qualified",
        file="written.py",
        claim="pooled spec",
    )
    _qual(
        ledger,
        te10,
        lens="standards",
        filed="concern",
        outcome="qualified",
        file="qualified.py",
        claim="pooled spec",
    )
    _qual(
        ledger,
        te10,
        lens="spec",
        filed="concern",
        outcome="qualified",
        file="qualified.py",
        claim="other",
    )
    _qual(
        ledger,
        te10,
        lens="spec",
        filed="concern",
        outcome="killed",
        file="qualified.py",
        claim="pooled spec",
    )
    _qual(
        ledger,
        te10,
        lens="standards",
        filed="concern",
        outcome="unanchored",
        file="unanchored.py",
        claim="far",
    )
    _qual(
        ledger,
        te10,
        lens="correctness",
        filed="note",
        outcome="note",
        file="note.py",
        claim="note",
    )
    _qual(
        ledger,
        te10,
        lens="spec",
        filed="concern",
        outcome="unverified",
        file="qualified.py",
        claim="pooled spec",
        reason="errored",
    )
    _qual(
        ledger,
        te6,
        lens="spec",
        filed="concern",
        outcome="qualified",
        file="qualified.py",
        claim="pooled spec",
    )

    # A generation-0 layer's own in-cell concern, dropped: already folded
    # into its qualifications above, were this not a synthetic fixture.
    ledger.record_findings(
        te10,
        [
            Finding(
                lens="correctness",
                severity="concern",
                file="decoy.py",
                line=1,
                claim="te10 decoy",
                anchored=True,
            )
        ],
    )
    # Decoys on tasks this call must never read: another batch's layer, another
    # batch's follow-up, and a revised queued spec with no layer.
    ledger.record_findings(
        stack.tasks["TE-6"],
        [
            Finding(
                lens="correctness",
                severity="concern",
                file="decoy.py",
                line=1,
                claim="te6 decoy",
                anchored=True,
            )
        ],
    )
    ledger.record_findings(
        stack.tasks["TE-5"],
        [
            Finding(
                lens="correctness",
                severity="concern",
                file="decoy.py",
                line=1,
                claim="te5 decoy",
                anchored=True,
            )
        ],
    )
    ledger.record_findings(
        stack.tasks["TE-26"],
        [
            Finding(
                lens="correctness",
                severity="concern",
                file="decoy.py",
                line=1,
                claim="te26 decoy",
                anchored=True,
            )
        ],
    )

    # TE-20, the generation-1 layer: seven in-cell findings, the last
    # filtered out because `spec` is no `review.LENSES` lens.
    te20_ids = ledger.record_findings(
        te20,
        [
            Finding(
                lens="correctness",
                severity="concern",
                file="k1.py",
                line=1,
                claim="k1",
                anchored=True,
            ),
            Finding(
                lens="contract",
                severity="blocker",
                file="k2.py",
                line=1,
                claim="k2",
                anchored=True,
            ),
            Finding(
                lens="adequacy",
                severity="blocker",
                file="k3.py",
                line=1,
                claim="k3",
                anchored=True,
            ),
            Finding(
                lens="correctness",
                severity="blocker",
                file="k4.py",
                line=1,
                claim="k4",
                anchored=True,
            ),
            Finding(
                lens="correctness",
                severity="note",
                file="k5.py",
                line=1,
                claim="k5",
                anchored=False,
            ),
            Finding(
                lens="conventions",
                severity="concern",
                file="k6.py",
                line=1,
                claim="k6",
                anchored=True,
            ),
            Finding(
                lens="spec",
                severity="concern",
                file="k7.py",
                line=1,
                claim="k7",
                anchored=True,
            ),
        ],
    )
    ledger.record_rebuttal(te20_ids[1], verdict="confirmed", rebuttal="r1")
    ledger.record_rebuttal(te20_ids[2], verdict=None, rebuttal="r2")
    ledger.record_rebuttal(te20_ids[3], verdict="withdrawn", rebuttal="r3")

    # TE-22, a follow-up that missed after a revision: one in-cell concern.
    ledger.record_findings(
        stack.tasks["TE-22"],
        [
            Finding(
                lens="correctness",
                severity="concern",
                file="m.py",
                line=1,
                claim="te22 concern",
                anchored=True,
            )
        ],
    )

    # Three more follow-ups in B, created out of spec id order, that added
    # no layer and carry their own critic findings.
    te29 = stack.task("TE-29", batch_id=stack.batch_b)
    te27 = stack.task("TE-27", batch_id=stack.batch_b)
    te28 = stack.task("TE-28", batch_id=stack.batch_b)
    ledger.set_task_state(te29, "GATE_ERROR")
    ledger.set_task_state(te27, "REVIEWING")
    ledger.set_task_state(te28, "REBUTTING")
    ledger.record_spec_text(
        te29,
        origin="follow_up",
        spec_id="TE-29",
        path=".saffron/specs/TE-29-nine.md",
        text=_spec_md("TE-29", "Twenty-nine"),
    )
    ledger.record_spec_text(
        te27,
        origin="follow_up",
        spec_id="TE-27",
        path=".saffron/specs/TE-27-seven.md",
        text=_spec_md("TE-27", "Twenty-seven"),
    )
    ledger.record_spec_text(
        te28,
        origin="follow_up",
        spec_id="TE-28",
        path=".saffron/specs/TE-28-eight.md",
        text=_spec_md("TE-28", "Twenty-eight"),
    )
    ledger.record_findings(
        te29,
        [
            Finding(
                lens="adequacy",
                severity="note",
                file="p.py",
                line=1,
                claim="te29 note",
                anchored=True,
            ),
            Finding(
                lens="spec",
                severity="concern",
                file="p.py",
                line=2,
                claim="te29 spec",
                anchored=True,
            ),
        ],
    )
    ledger.record_findings(
        te27,
        [
            Finding(
                lens="correctness",
                severity="concern",
                file="p.py",
                line=1,
                claim="te27 concern",
                anchored=True,
            )
        ],
    )
    ledger.record_findings(
        te28,
        [
            Finding(
                lens="contract",
                severity="blocker",
                file="p.py",
                line=1,
                claim="te28 blocker",
                anchored=True,
            )
        ],
    )

    # Three pooled groups on `qualified.py`: two layers hold the same
    # matching finding, and the first of the two holds it second.
    matched = Finding(
        lens="spec",
        severity="blocker",
        file="qualified.py",
        line=3,
        claim="pooled spec",
        anchored=True,
    )
    unmatched = Finding(
        lens="spec",
        severity="blocker",
        file="qualified.py",
        line=9,
        claim="unmatched",
        anchored=True,
    )
    te10_key = ledger.record_key(te10)
    te6_key = ledger.record_key(te6)
    assert te10_key is not None and te6_key is not None
    pooled = [
        Pooled(
            group=FollowUpGroup(
                task_key=te10_key,
                file="qualified.py",
                findings=(
                    Qualified(te10_key, unmatched, "qualified", ""),
                    Qualified(te10_key, matched, "qualified", ""),
                ),
            ),
            reason="cap",
        ),
        Pooled(
            group=FollowUpGroup(
                task_key=te6_key,
                file="qualified.py",
                findings=(Qualified(te6_key, matched, "qualified", ""),),
            ),
            reason="O",
        ),
        Pooled(
            group=FollowUpGroup(
                task_key=te10_key,
                file="qualified.py",
                findings=(Qualified(te10_key, matched, "qualified", ""),),
            ),
            reason="later",
        ),
    ]

    dest = tmp_path / "nested" / "dir" / FINDINGS_NAME
    result = write_findings(
        ledger, stack.batch_b, [stack.tasks["TE-21"]], dest, pooled=pooled
    )
    assert result is dest
    assert dest.exists()

    data = json.loads(dest.read_text())
    assert data["batch"] == stack.batch_b
    assert isinstance(data["batch"], int)

    head10, head7, head20 = (
        stack.heads["TE-10"],
        stack.heads["TE-7"],
        stack.heads["TE-20"],
    )

    def _f(spec_id, head, lens, severity, file, line, claim, outcome, reason=""):
        return {
            "spec_id": spec_id,
            "head": head,
            "lens": lens,
            "severity": severity,
            "file": file,
            "line": line,
            "claim": claim,
            "outcome": outcome,
            "reason": reason,
        }

    expected_findings = [
        _f("TE-10", head10, "join", "blocker", "qualified.py", 3, "join", "follow_up"),
        _f(
            "TE-10",
            head10,
            "spec",
            "concern",
            "qualified.py",
            3,
            "pooled spec",
            "pooled",
            "cap",
        ),
        _f("TE-10", head10, "spec", "concern", "written.py", 3, "written", "follow_up"),
        _f(
            "TE-10",
            head10,
            "spec",
            "concern",
            "qualified.py",
            4,
            "pooled spec",
            "follow_up",
        ),
        _f(
            "TE-10",
            head10,
            "spec",
            "concern",
            "written.py",
            3,
            "pooled spec",
            "follow_up",
        ),
        _f(
            "TE-10",
            head10,
            "standards",
            "concern",
            "qualified.py",
            3,
            "pooled spec",
            "follow_up",
        ),
        _f("TE-10", head10, "spec", "concern", "qualified.py", 3, "other", "follow_up"),
        _f(
            "TE-10",
            head10,
            "standards",
            "concern",
            "unanchored.py",
            3,
            "far",
            "unanchored",
        ),
        _f("TE-10", head10, "correctness", "note", "note.py", 3, "note", "note"),
        _f(
            "TE-10",
            head10,
            "spec",
            "concern",
            "qualified.py",
            3,
            "pooled spec",
            "unverified",
            "errored",
        ),
        _f(
            "TE-7",
            head7,
            "spec",
            "concern",
            "qualified.py",
            3,
            "pooled spec",
            "follow_up",
        ),
        _f(
            "TE-20",
            head20,
            "correctness",
            "concern",
            "k1.py",
            1,
            "k1",
            "left_by_critic",
        ),
        _f(
            "TE-20",
            head20,
            "contract",
            "blocker",
            "k2.py",
            1,
            "k2",
            "left_by_critic",
            "confirmed",
        ),
        _f("TE-20", head20, "adequacy", "blocker", "k3.py", 1, "k3", "left_by_critic"),
        _f(
            "TE-20",
            head20,
            "correctness",
            "blocker",
            "k4.py",
            1,
            "k4",
            "left_by_critic",
            "withdrawn",
        ),
        _f("TE-20", head20, "correctness", "note", "k5.py", 1, "k5", "left_by_critic"),
        _f(
            "TE-20",
            head20,
            "conventions",
            "concern",
            "k6.py",
            1,
            "k6",
            "left_by_critic",
        ),
        _f(
            "TE-22",
            None,
            "correctness",
            "concern",
            "m.py",
            1,
            "te22 concern",
            "left_by_critic",
        ),
        _f("TE-29", None, "adequacy", "note", "p.py", 1, "te29 note", "left_by_critic"),
        _f(
            "TE-27",
            None,
            "correctness",
            "concern",
            "p.py",
            1,
            "te27 concern",
            "left_by_critic",
        ),
        _f(
            "TE-28",
            None,
            "contract",
            "blocker",
            "p.py",
            1,
            "te28 blocker",
            "left_by_critic",
        ),
    ]
    assert data["findings"] == expected_findings

    te22_text = ledger.spec_text(stack.tasks["TE-22"])
    te23_text = ledger.spec_text(stack.tasks["TE-23"])
    te29_text = ledger.spec_text(te29)
    te27_text = ledger.spec_text(te27)
    te28_text = ledger.spec_text(te28)
    assert data["follow_ups"] == [
        {
            "spec_id": "TE-22",
            "state": "EXHAUSTED",
            "path": te22_text["path"],
            "text": te22_text["text"],
        },
        {
            "spec_id": "TE-23",
            "state": "QUEUED",
            "path": te23_text["path"],
            "text": te23_text["text"],
        },
        {
            "spec_id": "TE-29",
            "state": "GATE_ERROR",
            "path": te29_text["path"],
            "text": te29_text["text"],
        },
        {
            "spec_id": "TE-27",
            "state": "REVIEWING",
            "path": te27_text["path"],
            "text": te27_text["text"],
        },
        {
            "spec_id": "TE-28",
            "state": "REBUTTING",
            "path": te28_text["path"],
            "text": te28_text["text"],
        },
    ]

    empty_batch = ledger.create_batch(10.0)
    empty_dest = tmp_path / "empty" / FINDINGS_NAME
    write_findings(ledger, empty_batch, [], empty_dest)
    empty_data = json.loads(empty_dest.read_text())
    assert empty_data == {"batch": empty_batch, "findings": [], "follow_ups": []}


def test_a_finish_handed_graded_heads_commits_atop_the_top_layers_graded_head(
    stack, tmp_path
):
    """`commit_finish`'s `heads` names a layer's own graded head by task
    key. Named for the top layer, the commit sits atop it rather than the
    top layer's `pushed_sha`. Named only for lower layers, the top layer's
    `pushed_sha` is still what the commit is built on."""
    from saffron.finish import commit_finish

    ledger = stack.ledger
    layers = ledger.stack_layers(stack.batch_b)
    by_spec = {layer["spec_id"]: layer["task_key"] for layer in layers}

    sha = commit_finish(
        ledger,
        stack.batch_b,
        [],
        mirror=stack.mirror,
        workdir=tmp_path / "work-named",
        ran_dir=tmp_path / "ran-named",
        heads={by_spec["TE-20"]: stack.heads["TE-20-plus"]},
    )
    assert sha is not None
    assert _git(stack.mirror, "rev-parse", f"{sha}^1") == stack.heads["TE-20-plus"]

    sha2 = commit_finish(
        ledger,
        stack.batch_b,
        [],
        mirror=stack.mirror,
        workdir=tmp_path / "work-unnamed",
        ran_dir=tmp_path / "ran-unnamed",
        heads={
            by_spec["TE-10"]: stack.heads["TE-20-plus"],
            by_spec["TE-7"]: stack.heads["TE-20-plus"],
        },
    )
    assert sha2 is not None
    assert _git(stack.mirror, "rev-parse", f"{sha2}^1") == stack.heads["TE-20"]


def test_each_finding_names_the_head_the_end_review_graded_its_layer_at(
    stack, tmp_path
):
    """`write_findings`'s `heads` replaces a layer's own `pushed_sha` only
    on an entry whose lens is not an in-cell lens (`review.LENSES`): an
    end-review or join row. Every in-cell entry, and every critic entry
    (generation 1 or a plain follow-up), keeps `pushed_sha` regardless."""
    from saffron.finish import FINDINGS_NAME, write_findings
    from saffron.phases import review

    ledger = stack.ledger
    te7 = stack.tasks["TE-7"]
    te20 = stack.tasks["TE-20"]
    te22 = stack.tasks["TE-22"]
    te7_key = ledger.record_key(te7)
    te20_key = ledger.record_key(te20)
    assert te7_key is not None
    assert te20_key is not None

    pooled_finding = Finding(
        lens="spec", severity="concern", file="p1.py", line=3, claim="c1", anchored=True
    )
    pooled = [
        Pooled(
            group=FollowUpGroup(
                task_key=te7_key,
                file="p1.py",
                findings=(Qualified(te7_key, pooled_finding, "qualified", ""),),
            ),
            reason="cap",
        )
    ]

    _qual(
        ledger,
        te7,
        lens="spec",
        filed="concern",
        outcome="qualified",
        file="p1.py",
        claim="c1",
    )
    _qual(
        ledger,
        te7,
        lens="spec",
        filed="concern",
        outcome="qualified",
        file="p2.py",
        claim="c2",
    )
    _qual(
        ledger,
        te7,
        lens="standards",
        filed="concern",
        outcome="unanchored",
        file="p3.py",
        claim="c3",
        reason="far",
    )
    _qual(
        ledger,
        te7,
        lens="join",
        filed="blocker",
        outcome="qualified",
        file="j1.py",
        claim="jclaim",
    )
    for i, lens in enumerate(review.LENSES):
        _qual(
            ledger,
            te7,
            lens=lens,
            filed="concern",
            outcome="qualified",
            file=f"incell{i}.py",
            claim=f"incell-claim-{i}",
        )

    _qual(
        ledger,
        te20,
        lens="spec",
        filed="concern",
        outcome="qualified",
        file="q20.py",
        claim="q20claim",
    )
    ledger.record_findings(
        te20,
        [
            Finding(
                lens="correctness",
                severity="concern",
                file="k1.py",
                line=1,
                claim="k1",
                anchored=True,
            )
        ],
    )
    ledger.record_findings(
        te22,
        [
            Finding(
                lens="correctness",
                severity="note",
                file="m.py",
                line=1,
                claim="te22 note",
                anchored=True,
            )
        ],
    )

    dest_a = tmp_path / "a" / FINDINGS_NAME
    dest_b = tmp_path / "b" / FINDINGS_NAME
    write_findings(ledger, stack.batch_b, [], dest_a, pooled=pooled)
    graded_head = "9" * 40
    graded_head_20 = "8" * 40
    # TE-20 is named too, so a critic entry that started reading `heads`
    # for a generation-1 layer would show it here.
    write_findings(
        ledger,
        stack.batch_b,
        [],
        dest_b,
        pooled=pooled,
        heads={te7_key: graded_head, te20_key: graded_head_20},
    )
    findings_a = json.loads(dest_a.read_text())["findings"]
    findings_b = json.loads(dest_b.read_text())["findings"]

    def _key(entry: dict) -> tuple:
        return (entry["spec_id"], entry["lens"], entry["outcome"], entry["head"])

    expected_a = {
        ("TE-7", "spec", "pooled", stack.heads["TE-7"]),
        ("TE-7", "spec", "follow_up", stack.heads["TE-7"]),
        ("TE-7", "standards", "unanchored", stack.heads["TE-7"]),
        ("TE-7", "join", "follow_up", stack.heads["TE-7"]),
        *{("TE-7", lens, "follow_up", stack.heads["TE-7"]) for lens in review.LENSES},
        ("TE-20", "spec", "follow_up", stack.heads["TE-20"]),
        ("TE-20", "correctness", "left_by_critic", stack.heads["TE-20"]),
        ("TE-22", "correctness", "left_by_critic", None),
    }
    assert {_key(e) for e in findings_a} == expected_a

    expected_b = {
        ("TE-7", "spec", "pooled", graded_head),
        ("TE-7", "spec", "follow_up", graded_head),
        ("TE-7", "standards", "unanchored", graded_head),
        ("TE-7", "join", "follow_up", graded_head),
        *{("TE-7", lens, "follow_up", stack.heads["TE-7"]) for lens in review.LENSES},
        # TE-20's own end-review lens takes its named head. Its critic
        # entry (generation 1) still keeps `pushed_sha`, named or not.
        ("TE-20", "spec", "follow_up", graded_head_20),
        ("TE-20", "correctness", "left_by_critic", stack.heads["TE-20"]),
        ("TE-22", "correctness", "left_by_critic", None),
    }
    assert {_key(e) for e in findings_b} == expected_b

    def _graded(entry: dict) -> dict:
        if entry["spec_id"] == "TE-7" and entry["lens"] not in review.LENSES:
            return dict(entry, head=graded_head)
        if entry["spec_id"] == "TE-20" and entry["lens"] not in review.LENSES:
            return dict(entry, head=graded_head_20)
        return entry

    assert findings_b == [_graded(entry) for entry in findings_a]


def test_a_green_finish_pushes_its_own_branch_and_opens_its_draft_pull_request(
    tmp_path, monkeypatch
):
    from saffron.finish import PUSHED, publish_finish
    from saffron.gates.baseline import NewFailure
    from saffron.repos import mirror as git_mirror

    _isolate_git(tmp_path, monkeypatch)

    def _run(count: int) -> None:
        s = _stack(tmp_path / f"stack-{count}", count)
        top = s.layers[-1]
        sha = _finishing_commit(s.mirror, top["head"])
        branch = f"saffron/batch-{s.batch_id}-finish"
        ref = f"refs/heads/saffron-finish/{s.batch_id}"
        gh = _FakeGh(_bases(s.layers))
        verify_calls: list[tuple[str, str]] = []

        def verify(sha_arg: str, base_arg: str) -> tuple[NewFailure, ...]:
            verify_calls.append((sha_arg, base_arg))
            assert git_mirror._git(s.mirror, "rev-parse", ref) == sha_arg
            return ()

        before_remote = _refs(s.remote)
        before_mirror = _refs(s.mirror)
        workdir = tmp_path / f"push-{count}"
        lines = publish_finish(
            s.ledger,
            s.batch_id,
            sha,
            mirror=s.mirror,
            url=s.url,
            slug=s.slug,
            verify=verify,
            gh=gh,
            workdir=workdir,
        )

        assert verify_calls == [(sha, top["head"])]

        after_remote = dict(before_remote)
        after_remote[f"refs/heads/{branch}"] = sha
        assert _refs(s.remote) == after_remote
        # git 2.56 also updates the mirror's own ref for a push to its URL.
        mirror_refs = _refs(s.mirror)
        if mirror_refs.get(f"refs/heads/{branch}") == sha:
            del mirror_refs[f"refs/heads/{branch}"]
        assert mirror_refs == before_mirror
        assert len(_git(s.mirror, "worktree", "list").splitlines()) == 1

        fresh = Ledger(s.ledger_path)
        rows = {row["spec_id"]: row for row in fresh.stack_layers(s.batch_id)}
        for layer in s.layers:
            assert rows[layer["spec_id"]]["pushed_sha"] == layer["head"]

        expected_calls = [
            [
                "gh",
                "pr",
                "view",
                layer["pr_url"],
                "--json",
                "baseRefName",
                "--jq",
                ".baseRefName",
            ]
            for layer in s.layers
        ] + [
            [
                "gh",
                "pr",
                "create",
                "--repo",
                s.slug,
                "--draft",
                "--base",
                top["branch"],
                "--head",
                branch,
                "--title",
                f"saffron batch {s.batch_id}: finishing layer",
                "--body-file",
                str(workdir.parent / "pr-body.md"),
            ]
        ]
        assert gh.calls == expected_calls
        assert str(s.batch_id) in (workdir.parent / "pr-body.md").read_text()

        finish_row = fresh.stack_finish(s.batch_id)
        assert finish_row is not None
        assert finish_row["branch"] == branch
        assert finish_row["head_sha"] == sha
        assert finish_row["pr_url"] == "https://github.com/o/r/pull/200"
        assert fresh.stack_finish(s.batch_id + 1000) is None

        # The literal text, not the symbol, so a change to `PUSHED` cannot
        # move expectation and output together.
        assert PUSHED == "pushed "
        assert lines == [
            f"pushed {sha[:12]} to {branch}, draft pull request "
            "https://github.com/o/r/pull/200"
        ]
        assert lines[0].startswith("pushed ")

    _run(3)
    _run(1)

    # The worktree's removal raises after the push returns, so the pushed
    # line comes first and a second line names the leftover worktree.
    s = _stack(tmp_path / "stack-worktree-raises", 3)
    top = s.layers[-1]
    sha = _finishing_commit(s.mirror, top["head"])
    branch = f"saffron/batch-{s.batch_id}-finish"
    gh = _FakeGh(_bases(s.layers))
    real_remove = git_mirror.remove_worktree

    def _raising_remove(mirror: Path, dest: Path) -> None:
        real_remove(mirror, dest)
        raise git_mirror.GitError("busy")

    workdir = tmp_path / "push-worktree-raises"
    with monkeypatch.context() as m:
        m.setattr(git_mirror, "remove_worktree", _raising_remove)
        lines = publish_finish(
            s.ledger,
            s.batch_id,
            sha,
            mirror=s.mirror,
            url=s.url,
            slug=s.slug,
            verify=lambda sha_arg, base_arg: (),
            gh=gh,
            workdir=workdir,
        )
    assert lines == [
        f"pushed {sha[:12]} to {branch}, draft pull request "
        "https://github.com/o/r/pull/200",
        f"worktree left at {workdir}: GitError: busy",
    ]
    fresh = Ledger(s.ledger_path)
    row = fresh.stack_finish(s.batch_id)
    assert row is not None
    assert row["branch"] == branch
    assert row["head_sha"] == sha
    assert row["pr_url"] == "https://github.com/o/r/pull/200"

    # `gh` fails to open a pull request, and the fallback `pr view` finds
    # none either, so `open_draft_pr`'s own `PackageError` propagates.
    s = _stack(tmp_path / "stack-gh-fails", 3)
    top = s.layers[-1]
    sha = _finishing_commit(s.mirror, top["head"])
    branch = f"saffron/batch-{s.batch_id}-finish"
    gh = _FakeGh(
        _bases(s.layers),
        create=(1, "", "denied"),
        view_existing=(1, "", "still denied"),
    )
    from saffron.phases.package import PackageError

    with pytest.raises(PackageError):
        publish_finish(
            s.ledger,
            s.batch_id,
            sha,
            mirror=s.mirror,
            url=s.url,
            slug=s.slug,
            verify=lambda sha_arg, base_arg: (),
            gh=gh,
            workdir=tmp_path / "push-gh-fails",
        )
    assert _refs(s.remote)[f"refs/heads/{branch}"] == sha
    fresh = Ledger(s.ledger_path)
    row = fresh.stack_finish(s.batch_id)
    assert row is not None
    assert row["branch"] == branch
    assert row["head_sha"] == sha
    assert row["pr_url"] is None
    assert len(_git(s.mirror, "worktree", "list").splitlines()) == 1


def test_publish_finish_reads_each_pull_request_base_through_the_end_reviews_own_read(
    tmp_path, monkeypatch
):
    """`publish_finish` reads each layer's pull request base through
    `end_review.pull_request_base`, the read `branch_heads`'s own
    resolver makes, and builds no `gh pr view` call of its own. A wrong
    answer for the middle layer of three ends in its escalation line,
    after reading only the first two layers."""
    from saffron import end_review
    from saffron.finish import ESCALATE, publish_finish
    from saffron.gates.baseline import NewFailure

    _isolate_git(tmp_path, monkeypatch)

    s = _stack(tmp_path / "stack", 3)
    top = s.layers[-1]
    sha = _finishing_commit(s.mirror, top["head"])
    bases = _bases(s.layers)
    bases[s.layers[1]["pr_url"]] = "not-the-right-branch"
    gh = _FakeGh(bases)

    calls: list[tuple[object, str]] = []
    real_pull_request_base = end_review.pull_request_base

    def spy(gh_arg, pr_url):
        calls.append((gh_arg, pr_url))
        return real_pull_request_base(gh_arg, pr_url)

    monkeypatch.setattr(end_review, "pull_request_base", spy)

    def verify(sha_arg: str, base_arg: str) -> tuple[NewFailure, ...]:
        return ()

    lines = publish_finish(
        s.ledger,
        s.batch_id,
        sha,
        mirror=s.mirror,
        url=s.url,
        slug=s.slug,
        verify=verify,
        gh=gh,
        workdir=tmp_path / "push",
    )
    assert lines == [
        f"{ESCALATE}TE-2's pull request targets not-the-right-branch, not saffron/TE-1"
    ]
    assert calls == [(gh, s.layers[0]["pr_url"]), (gh, s.layers[1]["pr_url"])]

    # --- a pushed stack: every layer is read bottom to top, and the one
    # other `gh` call is the finishing layer's `gh pr create` ---
    pushed = _stack(tmp_path / "pushed", 3)
    pushed_sha = _finishing_commit(pushed.mirror, pushed.layers[-1]["head"])
    pushed_gh = _FakeGh(_bases(pushed.layers))
    calls.clear()
    pushed_lines = publish_finish(
        pushed.ledger,
        pushed.batch_id,
        pushed_sha,
        mirror=pushed.mirror,
        url=pushed.url,
        slug=pushed.slug,
        verify=verify,
        gh=pushed_gh,
        workdir=tmp_path / "push-pushed",
    )
    assert len(pushed_lines) == 1
    assert pushed_lines[0].startswith("pushed ")
    assert calls == [(pushed_gh, layer["pr_url"]) for layer in pushed.layers]
    others = [c for c in pushed_gh.calls if "baseRefName" not in c]
    assert len(others) == 1
    assert others[0][:3] == ["gh", "pr", "create"]


def test_a_finishing_layers_fact_reaches_the_origin_at_exit(tmp_path, monkeypatch):
    """The `stack_finish` fact `publish_finish` writes reaches the
    origin once `push_unpushed` runs, the way a command's own exit runs
    it. Driven on a top layer an earlier call already pushed."""
    from saffron.finish import publish_finish
    from saffron.gates.baseline import NewFailure
    from saffron.record.refs import RefsRecord
    from saffron.record.routed import RoutedRecord
    from saffron.repos import mirror as git_mirror

    _isolate_git(tmp_path, monkeypatch)
    s = _stack(tmp_path / "stack-routed", 2, routed=True)
    assert isinstance(s.ledger._record, RoutedRecord)
    refused = s.ledger._record.push_unpushed()
    assert refused == []

    top = s.layers[-1]
    sha = _finishing_commit(s.mirror, top["head"])
    ref = f"refs/heads/saffron-finish/{s.batch_id}"
    gh = _FakeGh(_bases(s.layers))

    def verify(sha_arg: str, base_arg: str) -> tuple[NewFailure, ...]:
        assert git_mirror._git(s.mirror, "rev-parse", ref) == sha_arg
        return ()

    publish_finish(
        s.ledger,
        s.batch_id,
        sha,
        mirror=s.mirror,
        url=s.url,
        slug=s.slug,
        verify=verify,
        gh=gh,
        workdir=tmp_path / "push",
    )

    refused = s.ledger._record.push_unpushed()
    assert refused == []

    top_key = s.ledger.record_key(top["task_id"])
    assert top_key is not None
    kinds = [fact.kind for fact in RefsRecord(s.remote).read(top_key)]
    assert "stack_finish" in kinds


def test_a_pushed_stack_is_linked_bottom_to_top_with_its_finishing_layer_last(
    tmp_path, monkeypatch
):
    """`link_stack` passes gh-stack every pull request URL, bottom to top,
    with the finishing layer's own URL last, and never a branch name
    (`SA-0170`). A missing or url-less finishing row raises before any
    `gh` call, and a refused link leaves every pull request a draft."""
    from saffron.finish import link_stack

    _isolate_git(tmp_path, monkeypatch)

    def _record(s, *, pr_url: str | None = "https://github.com/o/r/pull/200") -> None:
        top = s.layers[-1]
        kwargs = {} if pr_url is None else {"pr_url": pr_url}
        s.ledger.record_stack_finish(
            s.batch_id,
            branch=f"saffron/batch-{s.batch_id}-finish",
            head_sha=top["head"],
            **kwargs,
        )

    # Three layers: the finishing URL goes last, after each layer's own,
    # bottom to top.
    s = _stack(tmp_path / "stack-3", 3)
    _record(s)
    gh = _FakeGh({})
    lines = link_stack(s.ledger, s.batch_id, mirror=s.mirror, url=s.url, gh=gh)
    assert gh.calls == [
        [
            "gh",
            "stack",
            "link",
            "--base",
            "trunk",
            "https://github.com/o/r/pull/101",
            "https://github.com/o/r/pull/102",
            "https://github.com/o/r/pull/103",
            "https://github.com/o/r/pull/200",
        ]
    ]
    assert lines == ["linked 4 pull requests"]

    # One layer: still the layer's own URL, then the finishing one.
    s = _stack(tmp_path / "stack-1", 1)
    _record(s)
    gh = _FakeGh({})
    lines = link_stack(s.ledger, s.batch_id, mirror=s.mirror, url=s.url, gh=gh)
    assert gh.calls == [
        [
            "gh",
            "stack",
            "link",
            "--base",
            "trunk",
            "https://github.com/o/r/pull/101",
            "https://github.com/o/r/pull/200",
        ]
    ]
    assert lines == ["linked 2 pull requests"]

    # A refused link, `stderr` stripped.
    s = _stack(tmp_path / "stack-fail", 3)
    _record(s)
    gh = _FakeGh({}, link=(1, "", "boom\n"))
    lines = link_stack(s.ledger, s.batch_id, mirror=s.mirror, url=s.url, gh=gh)
    assert gh.calls == [
        [
            "gh",
            "stack",
            "link",
            "--base",
            "trunk",
            "https://github.com/o/r/pull/101",
            "https://github.com/o/r/pull/102",
            "https://github.com/o/r/pull/103",
            "https://github.com/o/r/pull/200",
        ]
    ]
    assert lines == ["gh stack link failed, so every pull request stays a draft: boom"]
    refused_calls = gh.calls

    # gh-stack's measured exit 9 is refused too, so a check of exit 1 alone fails.
    s = _stack(tmp_path / "stack-fail-9", 3)
    _record(s)
    gh = _FakeGh({}, link=(9, "", "not enabled\n"))
    lines = link_stack(s.ledger, s.batch_id, mirror=s.mirror, url=s.url, gh=gh)
    assert gh.calls == refused_calls
    assert lines == [
        "gh stack link failed, so every pull request stays a draft: not enabled"
    ]

    # `gh` could not start.
    s = _stack(tmp_path / "stack-127", 3)
    _record(s)
    gh = _FakeGh({}, link=(127, "", "boom\n"))
    lines = link_stack(s.ledger, s.batch_id, mirror=s.mirror, url=s.url, gh=gh)
    assert gh.calls == refused_calls
    assert lines == [
        "gh could not start, so nothing is linked and every pull request "
        "stays a draft: boom"
    ]

    # No finishing row at all: raises before any `gh` call.
    s = _stack(tmp_path / "stack-norow", 3)
    gh = _FakeGh({})
    with pytest.raises(ValueError, match=str(s.batch_id)):
        link_stack(s.ledger, s.batch_id, mirror=s.mirror, url=s.url, gh=gh)
    assert gh.calls == []

    # A finishing row recorded with no URL: raises the same way.
    s = _stack(tmp_path / "stack-nourl", 3)
    _record(s, pr_url=None)
    gh = _FakeGh({})
    with pytest.raises(ValueError, match=str(s.batch_id)):
        link_stack(s.ledger, s.batch_id, mirror=s.mirror, url=s.url, gh=gh)
    assert gh.calls == []


def test_a_stack_on_an_earlier_pull_request_is_finished_against_its_branch_and_never_linked(
    tmp_path, monkeypatch
):
    """When a stack's first layer stacks on a stack base, `publish_finish`
    expects that layer's pull request to target the stack base's branch.
    It pushes when the pull request does, and escalates naming that branch
    when it targets the default branch. `link_stack` then runs no `gh` and
    returns one line saying nothing is linked."""
    from saffron.finish import ESCALATE, PUSHED, link_stack, publish_finish

    _isolate_git(tmp_path, monkeypatch)

    # An earlier, two-layer stack: TE-1 (bottom) and TE-2 (top), both
    # already pushed and pull-requested.
    earlier = _stack(tmp_path / "earlier", 2)
    bottom, top = earlier.layers

    def _new_layer(name: str):
        """A second batch whose one layer reuses the earlier stack's top
        branch and head. No new git commit is needed. Its predecessor is
        the earlier stack's bottom task, outside this new batch."""
        s = SimpleNamespace(**vars(earlier))
        s.batch_id = earlier.ledger.create_batch(100.0)
        run_id = earlier.ledger.create_run(
            s.repo_id, base_sha=earlier.base_sha, batch_id=s.batch_id
        )
        task_id = earlier.ledger.create_task(
            run_id, spec_id=name, spec_sha="n" * 64, branch=top["branch"]
        )
        earlier.ledger.record_push(task_id, top["head"])
        earlier.ledger.set_task_package(
            task_id,
            "READY_FOR_REVIEW",
            top["branch"],
            top["head"],
            "https://github.com/o/r/pull/300",
        )
        earlier.ledger.record_stack_layer(
            task_id,
            position=1,
            predecessor_task_id=bottom["task_id"],
            generation=0,
        )
        s.layers = earlier.ledger.stack_layers(s.batch_id)
        return s

    # Escalated: the new layer's pull request targets the default branch,
    # not the stack base's own branch (`bottom`'s), so the finish escalates.
    s_escalate = _new_layer("TE-3-escalate")
    sha_escalate = _finishing_commit(s_escalate.mirror, top["head"])
    gh_escalate = _FakeGh({"https://github.com/o/r/pull/300": "trunk"})
    lines_escalate = publish_finish(
        s_escalate.ledger,
        s_escalate.batch_id,
        sha_escalate,
        mirror=s_escalate.mirror,
        url=s_escalate.url,
        slug=s_escalate.slug,
        verify=lambda sha_arg, base_arg: (),
        gh=gh_escalate,
        workdir=tmp_path / "push-escalate",
    )
    assert lines_escalate == [
        f"{ESCALATE}TE-3-escalate's pull request targets trunk, not {bottom['branch']}"
    ]
    assert gh_escalate.calls == [
        [
            "gh",
            "pr",
            "view",
            "https://github.com/o/r/pull/300",
            "--json",
            "baseRefName",
            "--jq",
            ".baseRefName",
        ]
    ]

    # Pushed: the new layer's pull request targets the stack base's own
    # branch, so the finish pushes.
    s_pushed = _new_layer("TE-3-pushed")
    sha_pushed = _finishing_commit(s_pushed.mirror, top["head"])
    gh_pushed = _FakeGh({"https://github.com/o/r/pull/300": bottom["branch"]})
    branch = f"saffron/batch-{s_pushed.batch_id}-finish"
    workdir = tmp_path / "push-pushed"
    lines_pushed = publish_finish(
        s_pushed.ledger,
        s_pushed.batch_id,
        sha_pushed,
        mirror=s_pushed.mirror,
        url=s_pushed.url,
        slug=s_pushed.slug,
        verify=lambda sha_arg, base_arg: (),
        gh=gh_pushed,
        workdir=workdir,
    )
    assert lines_pushed == [
        f"{PUSHED}{sha_pushed[:12]} to {branch}, draft pull request "
        "https://github.com/o/r/pull/200"
    ]

    # `link_stack` runs no `gh` call at all here, and says so in one line.
    gh_link = _FakeGh({})
    lines_linked = link_stack(
        s_pushed.ledger,
        s_pushed.batch_id,
        mirror=s_pushed.mirror,
        url=s_pushed.url,
        gh=gh_link,
    )
    assert gh_link.calls == []
    assert len(lines_linked) == 1
    assert "nothing is linked" in lines_linked[0]

    # The earlier stack's own `link_stack` is unaffected: no predecessor
    # outside it, so it links as every plain stack does.
    earlier.ledger.record_stack_finish(
        earlier.batch_id,
        branch=f"saffron/batch-{earlier.batch_id}-finish",
        head_sha=top["head"],
        pr_url="https://github.com/o/r/pull/201",
    )
    gh_earlier = _FakeGh({})
    lines_earlier = link_stack(
        earlier.ledger,
        earlier.batch_id,
        mirror=earlier.mirror,
        url=earlier.url,
        gh=gh_earlier,
    )
    assert lines_earlier == ["linked 3 pull requests"]
    assert gh_earlier.calls == [
        [
            "gh",
            "stack",
            "link",
            "--base",
            "trunk",
            bottom["pr_url"],
            top["pr_url"],
            "https://github.com/o/r/pull/201",
        ]
    ]


def test_a_finish_whose_stack_base_row_is_missing_escalates_and_names_it(
    tmp_path, monkeypatch
):
    """b-7ee599: a layer whose stack base has no task row escalates naming
    that row, rather than expecting the default branch."""
    from saffron.finish import publish_finish

    _isolate_git(tmp_path, monkeypatch)
    earlier = _stack(tmp_path / "earlier", 2)
    bottom, top = earlier.layers
    ledger = earlier.ledger
    batch_id = ledger.create_batch(100.0)
    run_id = ledger.create_run(
        earlier.repo_id, base_sha=earlier.base_sha, batch_id=batch_id
    )
    task_id = ledger.create_task(
        run_id, spec_id="TE-3", spec_sha="n" * 64, branch=top["branch"]
    )
    ledger.record_push(task_id, top["head"])
    ledger.set_task_package(
        task_id,
        "READY_FOR_REVIEW",
        top["branch"],
        top["head"],
        "https://github.com/o/r/pull/300",
    )
    ledger.record_stack_layer(
        task_id, position=1, predecessor_task_id=bottom["task_id"], generation=0
    )
    ledger._db.execute(
        "UPDATE stack_layers SET predecessor_key = 'gone-key' WHERE batch_key = ?",
        (str(batch_id),),
    )
    sha = _finishing_commit(earlier.mirror, top["head"])
    gh = _FakeGh({"https://github.com/o/r/pull/300": "trunk"})
    lines = publish_finish(
        ledger,
        batch_id,
        sha,
        mirror=earlier.mirror,
        url=earlier.url,
        slug=earlier.slug,
        verify=lambda sha_arg, base_arg: (),
        gh=gh,
        workdir=tmp_path / "push",
    )
    assert lines == ["escalate: TE-3's stack base task gone-key has no row"]
    assert gh.calls == []


def test_each_escalation_leaves_the_stack_unpushed(tmp_path, monkeypatch):
    from saffron.cell.runtime import CellRuntimeError
    from saffron.finish import ESCALATE, publish_finish
    from saffron.gates.baseline import NewFailure
    from saffron.gates.contract import Failure
    from saffron.phases import package as package_phase

    # Pinned once here: every case below checks the literal text instead,
    # so a change to this constant cannot move expectation and output together.
    assert ESCALATE == "escalate: "

    def _failures(n: int) -> tuple[NewFailure, ...]:
        return tuple(
            NewFailure(
                gate="tests",
                failure=Failure(
                    file=f"f{i}.py", line=i + 1, code=f"E{i}", message=f"boom {i}"
                ),
            )
            for i in range(n)
        )

    _isolate_git(tmp_path, monkeypatch)

    def _fresh(name: str) -> tuple[SimpleNamespace, str, dict]:
        s = _stack(tmp_path / name, 3)
        top = s.layers[-1]
        sha = _finishing_commit(s.mirror, top["head"])
        return s, sha, top

    def _assert_untouched(
        s: SimpleNamespace, before_remote: dict, before_mirror: dict
    ) -> None:
        assert _refs(s.remote) == before_remote
        assert _refs(s.mirror) == before_mirror
        assert len(_git(s.mirror, "worktree", "list").splitlines()) == 1
        fresh = Ledger(s.ledger_path)
        rows = {row["spec_id"]: row for row in fresh.stack_layers(s.batch_id)}
        for layer in s.layers:
            assert rows[layer["spec_id"]]["pushed_sha"] == layer["head"]
        assert fresh.stack_finish(s.batch_id) is None

    def _run_case(
        name,
        *,
        verify,
        wrong_base_fn=None,
        missing_base_specs=(),
        hand_push_branch=None,
        seed_finish=False,
        expected_prefix_fn,
        expected_pr_view_count,
        expected_line_fn=None,
        expected_extra_lines=0,
    ):
        s, sha, top = _fresh(name)
        branch = f"saffron/batch-{s.batch_id}-finish"
        if hand_push_branch is not None:
            _hand_push(s.remote, hand_push_branch, tmp_path / f"{name}-hand")
        if seed_finish:
            _seed_finish_branch(
                s.remote, s.batch_id, top["branch"], tmp_path / f"{name}-seed"
            )
        bases = _bases(s.layers)
        if wrong_base_fn is not None:
            bases.update(wrong_base_fn(s.layers))
        for spec_id in missing_base_specs:
            for layer in s.layers:
                if layer["spec_id"] == spec_id:
                    bases.pop(layer["pr_url"], None)
        gh = _FakeGh(bases)
        before_remote = _refs(s.remote)
        before_mirror = _refs(s.mirror)
        verify_calls: list[tuple[str, str]] = []

        def _verify_wrap(sha_arg: str, base_arg: str) -> tuple[NewFailure, ...]:
            verify_calls.append((sha_arg, base_arg))
            return verify(sha_arg, base_arg)

        lines = publish_finish(
            s.ledger,
            s.batch_id,
            sha,
            mirror=s.mirror,
            url=s.url,
            slug=s.slug,
            verify=_verify_wrap,
            gh=gh,
            workdir=tmp_path / f"{name}-push",
        )
        expected_prefix = expected_prefix_fn(s, branch)
        assert len(lines) == 1 + expected_extra_lines
        assert lines[0].startswith("escalate: ")
        assert lines[0].startswith(expected_prefix)
        if expected_line_fn is not None:
            assert lines[0] == expected_line_fn(s, branch)
        assert verify_calls == [(sha, top["head"])]
        assert len(gh.calls) == expected_pr_view_count
        _assert_untouched(s, before_remote, before_mirror)

    _run_case(
        "red",
        verify=lambda sha_arg, base_arg: _failures(2),
        expected_prefix_fn=lambda s, branch: "escalate: red suite, 2 new failure",
        # The exact word, plural at 2: pins the suffix `_new_failures` picks, not
        # the prefix the two counts share.
        expected_line_fn=lambda s, branch: (
            "escalate: red suite, 2 new failures in tests"
        ),
        expected_pr_view_count=0,
        expected_extra_lines=2,
    )
    _run_case(
        "red-one",
        verify=lambda sha_arg, base_arg: _failures(1),
        expected_prefix_fn=lambda s, branch: "escalate: red suite, 1 new failure",
        expected_line_fn=lambda s, branch: (
            "escalate: red suite, 1 new failure in tests"
        ),
        expected_pr_view_count=0,
        expected_extra_lines=1,
    )
    _run_case(
        "suite-broke",
        verify=lambda sha_arg, base_arg: (_ for _ in ()).throw(
            package_phase.PackageError("boom")
        ),
        expected_prefix_fn=(
            lambda s, branch: "escalate: the finishing suite did not finish"
        ),
        expected_pr_view_count=0,
    )
    _run_case(
        "cell-broke",
        verify=lambda sha_arg, base_arg: (_ for _ in ()).throw(
            CellRuntimeError("boom")
        ),
        expected_prefix_fn=(
            lambda s, branch: "escalate: the finishing suite did not finish"
        ),
        expected_pr_view_count=0,
    )
    _run_case(
        "red-and-moved",
        verify=lambda sha_arg, base_arg: _failures(2),
        hand_push_branch="saffron/TE-2",
        expected_prefix_fn=lambda s, branch: "escalate: red suite, 2 new failure",
        expected_pr_view_count=0,
        expected_extra_lines=2,
    )
    _run_case(
        "bottom-moved",
        verify=lambda sha_arg, base_arg: (),
        hand_push_branch="saffron/TE-1",
        expected_prefix_fn=lambda s, branch: "escalate: saffron/TE-1 is at",
        expected_pr_view_count=0,
    )
    _run_case(
        "middle-moved",
        verify=lambda sha_arg, base_arg: (),
        hand_push_branch="saffron/TE-2",
        expected_prefix_fn=lambda s, branch: "escalate: saffron/TE-2 is at",
        expected_pr_view_count=0,
    )
    _run_case(
        "top-moved",
        verify=lambda sha_arg, base_arg: (),
        hand_push_branch="saffron/TE-3",
        expected_prefix_fn=lambda s, branch: "escalate: saffron/TE-3 is at",
        expected_pr_view_count=0,
    )
    _run_case(
        "bottom-base",
        verify=lambda sha_arg, base_arg: (),
        wrong_base_fn=lambda layers: {layers[0]["pr_url"]: "saffron/TE-9"},
        expected_prefix_fn=lambda s, branch: (
            "escalate: TE-1's pull request targets saffron/TE-9, not trunk"
        ),
        expected_pr_view_count=1,
    )
    _run_case(
        "middle-base",
        verify=lambda sha_arg, base_arg: (),
        wrong_base_fn=lambda layers: {layers[1]["pr_url"]: "trunk"},
        expected_prefix_fn=lambda s, branch: (
            "escalate: TE-2's pull request targets trunk, not saffron/TE-1"
        ),
        expected_pr_view_count=2,
    )
    _run_case(
        "top-unread",
        verify=lambda sha_arg, base_arg: (),
        missing_base_specs=("TE-3",),
        expected_prefix_fn=lambda s, branch: (
            "escalate: TE-3's pull request targets nothing readable, not saffron/TE-2"
        ),
        expected_pr_view_count=3,
    )
    _run_case(
        "finish-exists",
        verify=lambda sha_arg, base_arg: (),
        seed_finish=True,
        expected_prefix_fn=lambda s, branch: f"escalate: {branch} already exists",
        expected_pr_view_count=3,
    )

    # `push_with_lease` itself fails for a reason that is not the lease, so
    # its own `PackageError` propagates with nothing pushed or recorded.
    s, sha, top = _fresh("push-denied")
    gh = _FakeGh(_bases(s.layers))
    before_remote = _refs(s.remote)
    before_mirror = _refs(s.mirror)
    verify_calls: list[tuple[str, str]] = []

    def _verify(sha_arg: str, base_arg: str) -> tuple[NewFailure, ...]:
        verify_calls.append((sha_arg, base_arg))
        return ()

    with monkeypatch.context() as m:
        m.setattr(
            package_phase,
            "push_with_lease",
            lambda *a, **k: (_ for _ in ()).throw(
                package_phase.PackageError("push failed: denied")
            ),
        )
        with pytest.raises(package_phase.PackageError, match="denied"):
            publish_finish(
                s.ledger,
                s.batch_id,
                sha,
                mirror=s.mirror,
                url=s.url,
                slug=s.slug,
                verify=_verify,
                gh=gh,
                workdir=tmp_path / "push-denied-push",
            )
    assert verify_calls == [(sha, top["head"])]
    assert len(gh.calls) == 3
    _assert_untouched(s, before_remote, before_mirror)


def test_a_red_finish_names_each_new_failure_it_counts(tmp_path, monkeypatch):
    """`publish_finish`'s `verify` returns the new failures themselves. On
    a red suite its first line is still the escalation line it prints at
    base. `escalate: red suite, N new failures in <gates>` names each
    gate once, in the order `verify` first returned it. One line follows
    per new failure, in the order `verify` returned them, cleaned and
    clipped the way `events._clean` and `events._DETAIL_BOUND` already
    do (`SA-0368`)."""
    from saffron.events import _DETAIL_BOUND, _clean
    from saffron.finish import publish_finish
    from saffron.gates.baseline import NewFailure, render
    from saffron.gates.contract import Failure

    _isolate_git(tmp_path, monkeypatch)
    s = _stack(tmp_path / "red", 3)
    top = s.layers[-1]
    sha = _finishing_commit(s.mirror, top["head"])

    long_message = "\x1b[2Jboom\nwith\ttabs " + "x" * 2000
    failures = (
        NewFailure(
            gate="zebra",
            failure=Failure(file="z.py", line=9, code="Z9", message="boom"),
        ),
        NewFailure(
            gate="apple",
            failure=Failure(file="", line=None, code="A1", message="too big"),
        ),
        NewFailure(
            gate="mango",
            failure=Failure(file="m.py", line=1, code="M5", message=long_message),
        ),
    )

    gh = _FakeGh(_bases(s.layers))
    lines = publish_finish(
        s.ledger,
        s.batch_id,
        sha,
        mirror=s.mirror,
        url=s.url,
        slug=s.slug,
        verify=lambda sha_arg, base_arg: failures,
        gh=gh,
        workdir=tmp_path / "red-push",
    )

    assert lines[0] == "escalate: red suite, 3 new failures in zebra, apple, mango"
    assert lines[1:] == ["  " + _clean(render(f), _DETAIL_BOUND) for f in failures]
    assert len(gh.calls) == 0


def test_a_red_finishs_escalation_line_names_each_failing_gate_once(
    tmp_path, monkeypatch
):
    """`publish_finish`'s escalation line ends with ` in ` and each gate
    its new failures name. Each gate reads once, in the order `verify`
    first returned it, joined by `, `, even when more than one failure
    names it."""
    from saffron.finish import publish_finish
    from saffron.gates.baseline import NewFailure
    from saffron.gates.contract import Failure

    _isolate_git(tmp_path, monkeypatch)
    s = _stack(tmp_path / "gates", 3)
    top = s.layers[-1]
    sha = _finishing_commit(s.mirror, top["head"])

    failures = (
        NewFailure(
            gate="tests", failure=Failure(file="a.py", line=1, code="T1", message="a")
        ),
        NewFailure(
            gate="prose", failure=Failure(file="b.md", line=2, code="P1", message="b")
        ),
        NewFailure(
            gate="tests", failure=Failure(file="c.py", line=3, code="T2", message="c")
        ),
        NewFailure(
            gate="census", failure=Failure(file="d.py", line=4, code="C1", message="d")
        ),
    )

    gh = _FakeGh(_bases(s.layers))
    lines = publish_finish(
        s.ledger,
        s.batch_id,
        sha,
        mirror=s.mirror,
        url=s.url,
        slug=s.slug,
        verify=lambda sha_arg, base_arg: failures,
        gh=gh,
        workdir=tmp_path / "gates-push",
    )

    assert lines[0] == "escalate: red suite, 4 new failures in tests, prose, census"
    assert len(lines) == 1 + len(failures)
    assert len(gh.calls) == 0

    # A one-failure suite names its own gate, never a default one.
    one = (failures[1],)
    lines = publish_finish(
        s.ledger,
        s.batch_id,
        sha,
        mirror=s.mirror,
        url=s.url,
        slug=s.slug,
        verify=lambda sha_arg, base_arg: one,
        gh=gh,
        workdir=tmp_path / "gates-push-one",
    )
    assert lines[0] == "escalate: red suite, 1 new failure in prose"
    assert len(lines) == 2
    assert len(gh.calls) == 0


def test_a_worktree_left_behind_is_named_on_the_escalation_and_the_raise_paths(
    tmp_path, monkeypatch
):
    """b-7430c1: the "already exists" escalation and a raise from
    `open_draft_pr` each name a worktree whose removal failed."""
    from saffron.finish import publish_finish
    from saffron.phases.package import PackageError
    from saffron.repos import mirror as git_mirror

    _isolate_git(tmp_path, monkeypatch)
    real_remove = git_mirror.remove_worktree

    def _raising_remove(mirror: Path, dest: Path) -> None:
        real_remove(mirror, dest)
        raise git_mirror.GitError("busy")

    monkeypatch.setattr(git_mirror, "remove_worktree", _raising_remove)

    s = _stack(tmp_path / "exists", 3)
    top = s.layers[-1]
    sha = _finishing_commit(s.mirror, top["head"])
    branch = f"saffron/batch-{s.batch_id}-finish"
    _seed_finish_branch(s.remote, s.batch_id, top["branch"], tmp_path / "seed")
    workdir = tmp_path / "exists-push"
    lines = publish_finish(
        s.ledger,
        s.batch_id,
        sha,
        mirror=s.mirror,
        url=s.url,
        slug=s.slug,
        verify=lambda sha_arg, base_arg: (),
        gh=_FakeGh(_bases(s.layers)),
        workdir=workdir,
    )
    assert lines == [
        f"escalate: {branch} already exists",
        f"worktree left at {workdir}: GitError: busy",
    ]

    s = _stack(tmp_path / "gh-fails", 3)
    sha = _finishing_commit(s.mirror, s.layers[-1]["head"])
    gh = _FakeGh(
        _bases(s.layers),
        create=(1, "", "denied"),
        view_existing=(1, "", "still denied"),
    )
    workdir = tmp_path / "gh-fails-push"
    with pytest.raises(PackageError) as raised:
        publish_finish(
            s.ledger,
            s.batch_id,
            sha,
            mirror=s.mirror,
            url=s.url,
            slug=s.slug,
            verify=lambda sha_arg, base_arg: (),
            gh=gh,
            workdir=workdir,
        )
    assert raised.value.__notes__ == [f"worktree left at {workdir}: GitError: busy"]


def test_a_finish_handed_graded_heads_judges_and_checks_each_layer_at_its_graded_head(
    tmp_path, monkeypatch
):
    """`publish_finish`'s `heads` names each layer's own graded head by
    task key. `verify` reads the top layer's named head in place of its
    `pushed_sha`. The moved-branch check reads each layer's named head
    the same way, falling back to `pushed_sha` for a layer `heads` does
    not name. A branch found at its own entry does not escalate. One
    found anywhere else does, naming the head it was checked against."""
    from saffron.finish import ESCALATE, PUSHED, publish_finish
    from saffron.gates.baseline import NewFailure

    _isolate_git(tmp_path, monkeypatch)

    def _run(
        name: str,
        *,
        moved: dict[str, str],
        named: set[str],
        extra_move: str | None = None,
    ):
        s = _stack(tmp_path / name, 3)
        rows = s.ledger.stack_layers(s.batch_id)
        by_spec = {row["spec_id"]: row for row in rows}
        top = rows[-1]
        sha = _finishing_commit(s.mirror, top["pushed_sha"])

        moved_to: dict[str, str] = {}
        for i, (spec_id, filename) in enumerate(moved.items()):
            row = by_spec[spec_id]
            moved_to[spec_id] = _hand_push(
                s.remote, row["branch"], tmp_path / f"{name}-{i}", filename=filename
            )
        heads = {by_spec[spec_id]["task_key"]: moved_to[spec_id] for spec_id in named}

        if extra_move is not None:
            row = by_spec[extra_move]
            moved_to[extra_move] = _hand_push(
                s.remote,
                row["branch"],
                tmp_path / f"{name}-extra",
                filename="again.txt",
            )

        gh = _FakeGh(_bases(rows))
        verify_calls: list[tuple[str, str]] = []

        def verify(sha_arg: str, base_arg: str) -> tuple[NewFailure, ...]:
            verify_calls.append((sha_arg, base_arg))
            return ()

        lines = publish_finish(
            s.ledger,
            s.batch_id,
            sha,
            mirror=s.mirror,
            url=s.url,
            slug=s.slug,
            verify=verify,
            gh=gh,
            workdir=tmp_path / f"{name}-push",
            heads=heads,
        )
        expected_base = heads.get(top["task_key"], top["pushed_sha"])
        assert verify_calls == [(sha, expected_base)]
        return s, rows, by_spec, lines, heads, moved_to

    # Every layer moved and named at its own moved head: each check passes
    # against that head, and the finish pushes.
    s, rows, by_spec, lines, heads, moved_to = _run(
        "all-moved",
        moved={"TE-1": "b.txt", "TE-2": "m.txt", "TE-3": "t.txt"},
        named={"TE-1", "TE-2", "TE-3"},
    )
    branch = f"saffron/batch-{s.batch_id}-finish"
    assert lines == [
        f"{PUSHED}{lines[0].split()[1]} to {branch}, draft pull request "
        "https://github.com/o/r/pull/200"
    ]

    # The same, named at the first move. The middle branch then moves a
    # second time, so the check finds it past the head it was graded at.
    s2, rows2, by_spec2, lines2, heads2, moved_to2 = _run(
        "middle-moves-again",
        moved={"TE-1": "b.txt", "TE-2": "m.txt", "TE-3": "t.txt"},
        named={"TE-1", "TE-2", "TE-3"},
        extra_move="TE-2",
    )
    graded_middle = heads2[by_spec2["TE-2"]["task_key"]]
    actual_middle = moved_to2["TE-2"]
    assert actual_middle != graded_middle
    assert lines2 == [
        f"{ESCALATE}saffron/TE-2 is at {actual_middle}, not {graded_middle}"
    ]

    # Only the bottom is named and moved, top and middle untouched: each
    # check passes, against its own entry or its `pushed_sha`, and it pushes.
    s3, rows3, by_spec3, lines3, heads3, moved_to3 = _run(
        "bottom-only-named",
        moved={"TE-1": "b.txt"},
        named={"TE-1"},
    )
    branch3 = f"saffron/batch-{s3.batch_id}-finish"
    assert lines3[0].startswith(PUSHED)
    assert branch3 in lines3[0]

    # The bottom named at its moved head again, the unnamed top also
    # moved: the top's check falls back to its `pushed_sha` and escalates.
    s4, rows4, by_spec4, lines4, heads4, moved_to4 = _run(
        "top-moves-unnamed",
        moved={"TE-1": "b.txt", "TE-3": "t.txt"},
        named={"TE-1"},
    )
    assert lines4 == [
        f"{ESCALATE}saffron/TE-3 is at "
        f"{moved_to4['TE-3']}, not {by_spec4['TE-3']['pushed_sha']}"
    ]

    # Only the top is named at its moved head: the unnamed bottom's own
    # move is still checked, against its `pushed_sha`, and it escalates.
    s5, rows5, by_spec5, lines5, heads5, moved_to5 = _run(
        "bottom-moves-unnamed",
        moved={"TE-1": "b.txt", "TE-3": "t.txt"},
        named={"TE-3"},
    )
    assert lines5 == [
        f"{ESCALATE}saffron/TE-1 is at "
        f"{moved_to5['TE-1']}, not {by_spec5['TE-1']['pushed_sha']}"
    ]


def _file_diff(path: str, added: list[str]) -> str:
    hunk = "\n".join(f"+{line}" for line in added)
    return (
        f"diff --git a/{path} b/{path}\n"
        "index 1111111..2222222 100644\n"
        f"--- a/{path}\n"
        f"+++ b/{path}\n"
        f"@@ -1,0 +1,{len(added)} @@\n"
        f"{hunk}\n"
    )


def test_the_finishing_suite_passes_the_spec_directory_and_fails_every_other_path():
    from saffron.finish import FINISH_TOUCHES, finish_suite
    from saffron.gates.suite import GateSuite
    from saffron.repos.policy import load_policy
    from tests.test_suite import _Tree

    repo_root = Path(__file__).resolve().parents[1]
    policy, _policy_sha = load_policy(repo_root)
    assert policy.protected
    assert policy.integrity.suppressions

    spec, finishing_policy = finish_suite(policy)
    assert spec.type == "chore"
    assert spec.touches == list(FINISH_TOUCHES)
    assert spec.forbidden == []
    assert spec.acceptance == []

    expected = policy.model_dump()
    expected["protected"] = []
    expected["integrity"]["suppressions"] = []
    assert finishing_policy.model_dump() == expected

    token = policy.integrity.suppressions[0]
    suite = GateSuite(gates={}, spec=spec, policy=finishing_policy, diff_base="base")
    baseline = suite.baseline(_Tree())

    def _comparison(extra: tuple[str, list[str]] | None):
        files = [
            (".saffron/specs/example.md", [f"See {token} for its own context."]),
        ]
        if extra is not None:
            files.append(extra)
        changed = [path for path, _ in files]
        diff = "".join(_file_diff(path, lines) for path, lines in files)
        return suite.against(_Tree(changed=changed, patch=diff), baseline)

    base_comparison = _comparison(None)
    assert base_comparison.aborted == ()
    assert base_comparison.drift == ()
    assert base_comparison.new_failures == ()

    for extra_path in (
        ".saffron/policy.yaml",
        ".saffron/specs/done/retired.md",
        ".saffron/specs/sub/x.md",
        ".saffron/specs/x.txt",
        "CLAUDE.md",
        "docs/adr/0008-x.md",
    ):
        comparison = _comparison((extra_path, ["an extra, undeclared line"]))
        assert comparison.aborted == ()
        assert comparison.drift == ()
        files_hit = {nf.failure.file for nf in comparison.new_failures}
        assert files_hit == {extra_path}
        codes_hit = {nf.failure.code for nf in comparison.new_failures}
        assert "out-of-scope" in codes_hit


def test_a_stack_finish_lets_a_commit_raise_outside_its_two_types_reach_main(
    tmp_path, monkeypatch, capsys
):
    """`cli._stack_finish` swallows only `GitError` and `ValueError` from
    `commit_finish` (b-cc8099). Any other raise reaches `main`, which exits 2,
    so a wider `except` would turn a broken finish into a quiet night."""
    from saffron import cli
    from saffron import finish as finish_module
    from tests.test_cli import _fake_batch_resolution, _readiness_passes

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("saffron.phases.package.real_remote", lambda _repo: "o/r")
    monkeypatch.setattr(
        cli, "_resolve_queue", lambda *a, **k: _fake_batch_resolution(tmp_path)
    )

    def _fake_run_stack_batch(candidates, ledger, budget_usd, until, runner, **kwargs):
        kwargs["finish"](3, [5, 6])
        return "UNTIL"

    monkeypatch.setattr(cli, "run_stack_batch", _fake_run_stack_batch)

    def _broken_commit_finish(*_args, **_kwargs):
        raise RuntimeError("the finish broke")

    monkeypatch.setattr(finish_module, "commit_finish", _broken_commit_finish)
    published = []
    monkeypatch.setattr(
        finish_module, "publish_finish", lambda *a, **k: published.append(a) or []
    )

    _readiness_passes(monkeypatch, tmp_path)
    assert cli.main(["--home", str(tmp_path / "home"), "batch", "--stack"]) == 2

    assert published == []
    printed = capsys.readouterr()
    assert "finish: RuntimeError: the finish broke" not in printed.out
    assert "the finish broke" in printed.out + printed.err
