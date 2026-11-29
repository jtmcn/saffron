import builtins
import errno
import hashlib
import io
import json
import os
import sqlite3
import subprocess
import subprocess as sp
from pathlib import Path
from types import SimpleNamespace

import pytest

from saffron.agents.findings import Finding
from saffron.cell.worktree import DIFF_FLAGS
from saffron.events import describe
from saffron.gates.baseline import NewFailure
from saffron.gates.contract import Failure, GateResult
from saffron.gates.suite import SuiteComparison, SuiteRun
from saffron.intake import Criterion, Spec, parse_spec
from saffron.ledger import Ledger
from saffron.phases import package as package_phase
from saffron.phases import rebut
from saffron.phases.package import (
    APPLY_CONFLICT,
    APPLY_OK,
    LeaseRejected,
    PackageError,
    ParentGone,
    apply_patch,
    assert_base_objects,
    commit_squash,
    default_branch,
    fetch_default_branch,
    fetch_parent_branch,
    find_credentials,
    find_credentials_in_text,
    github_slug,
    needs_reverification,
    neutralize,
    open_draft_pr,
    package,
    push_with_lease,
    real_remote,
    remote_sha,
    reverify,
)
from saffron.phases.review import LensReview
from saffron.repos.mirror import GitError, ensure_mirror
from saffron.repos.policy import PolicyError


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def _spec(*, touches=(), criteria=()):
    """A real Spec, parsed like an operator's, not a SimpleNamespace guessing
    at whatever attributes package() happened to read (see the fixture-fake
    defect this replaces)."""
    touches_yaml = (
        f"touches:\n{''.join(f'  - {t}\n' for t in touches)}" if touches else ""
    )
    criteria_md = (
        "\n## Acceptance criteria\n" + "".join(f"- [ ] {c}\n" for c in criteria)
        if criteria
        else ""
    )
    return parse_spec(
        "---\nid: SA-0005\ntitle: package a green cell\ntype: feature\n"
        f"risk: standard\n{touches_yaml}---\n{criteria_md}"
    )


def _recording_gh(called: list):
    """`GhRunner` returns a CompletedProcess; a fake returning None is a fake
    of a different function."""

    def _gh(argv: list[str]) -> subprocess.CompletedProcess[str]:
        called.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    return _gh


def _repo_with_commit(path):
    path.mkdir()
    git(path, "init", "-q")
    (path / "f.txt").write_text("a\n")
    git(path, "add", "-A")
    git(path, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "first")
    return path


def _rev_parse(repo, ref):
    return git(repo, "rev-parse", ref)


@pytest.fixture
def bare_remote(tmp_path):
    """A bare repo standing in for GitHub. No network anywhere in these tests."""
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "trunk", str(remote))
    seed = tmp_path / "seed"
    seed.mkdir()
    git(seed, "init", "-q", "-b", "trunk")
    git(seed, "config", "user.email", "t@example.com")
    git(seed, "config", "user.name", "Test")
    (seed / "f.txt").write_text("a\nb\nc\nd\ne\n")
    git(seed, "add", "-A")
    git(seed, "commit", "-qm", "base")
    git(seed, "push", "-q", str(remote), "trunk")
    return remote


@pytest.mark.parametrize(
    "url,slug",
    [
        ("git@github.com:jtmcn/saffron.git", "jtmcn/saffron"),
        ("https://github.com/jtmcn/saffron.git", "jtmcn/saffron"),
        ("https://github.com/jtmcn/saffron", "jtmcn/saffron"),
        ("ssh://git@github.com/jtmcn/saffron.git", "jtmcn/saffron"),
        ("git://github.com/jtmcn/saffron.git", "jtmcn/saffron"),
        ("https://github.com/jtmcn/saffron/", "jtmcn/saffron"),
        ("ssh://git@github.com:22/owner/repo.git", "owner/repo"),
        # git stores the URL as typed and a host is case-insensitive; the
        # owner/repo handed to `gh` keeps its case.
        ("https://GitHub.com/Owner/Repo.git", "Owner/Repo"),
        ("git@GITHUB.COM:jtmcn/saffron.git", "jtmcn/saffron"),
    ],
)
def test_both_url_shapes_yield_the_same_slug(url, slug):
    assert github_slug(url) == slug


@pytest.mark.parametrize(
    "url",
    [
        "/Users/joel/Code/saffron",  # measured: -> "Code/saffron"
        "git@gitlab.com:group/owner/repo.git",  # measured: -> "owner/repo"
        "https://example.com/repo",  # measured: -> "example.com/repo"
        "/Users/joel/go/src/github.com/owner/repo",  # GOPATH checkout
        "/tmp/pytest-x/github.com/o/r.git",  # pytest tmp_path checkout
        "https://notgithub.com/a/b.git",  # host boundary, not a substring
        "https://github.com.evil.com/a/b",  # host boundary, suffix match
        # These three yielded a *correct* slug under the old pattern. The slug
        # reaches `gh --repo`, which resolves against gh's own default host, so
        # a repo that is not on github.com cannot be packaged whatever the
        # pattern says — and `cli._run_cell` refuses it before the cell starts.
        "git@github.example.com:owner/repo.git",  # GHE, SCP-like form
        "https://ghe.corp.example/owner/repo.git",  # GHE, scheme form
        "git@github-work:owner/repo.git",  # ~/.ssh/config Host alias
    ],
)
def test_github_slug_refuses_what_is_not_a_forge_remote(url):
    """A wrong slug reaches `gh` as a repository that cannot exist, and a
    local-path origin is exactly what session.py falls back to."""
    with pytest.raises(PackageError):
        github_slug(url)


def test_a_repo_with_no_origin_fails_clearly(tmp_path):
    """Every fresh `git init` and every test fixture is this case."""
    repo = tmp_path / "lonely"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    with pytest.raises(PackageError, match="no 'origin' remote"):
        real_remote(repo)


def test_the_default_branch_is_read_not_assumed(tmp_path, bare_remote):
    """Not hardcoded `main`: repo two need not resemble repo one (§9)."""
    assert default_branch(str(bare_remote), cwd=tmp_path) == "trunk"


def test_fetch_default_branch_reports_the_remote_head(tmp_path):
    """The head the mirror now holds, not the one the caller happened to have."""
    origin = _repo_with_commit(tmp_path / "origin")
    head = _rev_parse(origin, "HEAD")

    mirror = ensure_mirror(origin, tmp_path / "mirror.git")
    branch, fetched = fetch_default_branch(mirror, str(origin))

    assert fetched == head
    assert branch in ("main", "master")
    # The object is in the mirror, which is what prepare_worktree needs.
    assert (
        subprocess.run(
            ["git", "-C", str(mirror), "cat-file", "-e", f"{fetched}^{{tree}}"]
        ).returncode
        == 0
    )


def test_fetch_default_branch_reaches_from_a_mirror_ref_when_local_is_behind(tmp_path):
    """The exact case this exists for: the operator has not pulled, so the
    mirror's own `refs/heads/*` (from `ensure_mirror`'s local source) is
    behind origin. `FETCH_HEAD` alone lands the object in the store but on no
    ref — `worktree.py`'s seed fetches with the default refspec, which only
    walks `refs/heads/*`, and dies trying to check the head out. The
    assertion below is the one that discriminates: `cat-file -e` on the
    returned sha passes even pre-fix, since the object reaches the store
    either way."""
    origin = _repo_with_commit(tmp_path / "origin")
    branch = git(origin, "symbolic-ref", "--short", "HEAD")
    first = _rev_parse(origin, "HEAD")
    (origin / "f.txt").write_text("b\n")
    git(origin, "add", "-A")
    git(origin, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "second")
    second = _rev_parse(origin, "HEAD")

    local = tmp_path / "local"
    git(tmp_path, "clone", "-q", str(origin), str(local))
    git(local, "reset", "-q", "--hard", first)

    mirror = ensure_mirror(local, tmp_path / "mirror.git")
    assert _rev_parse(mirror, f"refs/heads/{branch}") == first  # genuinely behind

    _, fetched = fetch_default_branch(mirror, str(origin))

    assert fetched == second
    assert _rev_parse(mirror, f"refs/heads/{branch}") == second


def _stub_package_cells(monkeypatch, *suites):
    """`reverify`'s two gate-only cells with no runtime behind them: each
    `run_suite` call answers from `suites` in turn, and every gate path and
    diff base the suite asks for is kept."""
    for name in (
        "create_network",
        "create_volume",
        "remove_container",
        "remove_volume",
        "remove_network",
    ):
        monkeypatch.setattr(f"saffron.cell.runtime.{name}", lambda *a, **k: None)
    monkeypatch.setattr("saffron.cell.worktree.prepare_worktree", lambda **k: None)
    monkeypatch.setattr(
        "saffron.gates.runner.CellExecutor", lambda container: container
    )
    seen = SimpleNamespace(gates=[], bases=[])
    answers = iter(suites)

    def _run_suite(gates, **_k):
        seen.gates.append([str(p) for p in gates.values()])
        return next(answers, [])

    def _read_diff(container, base, answer):
        seen.bases.append(base)
        return answer

    monkeypatch.setattr("saffron.gates.runner.run_suite", _run_suite)
    monkeypatch.setattr(
        "saffron.cell.worktree.changed_files", lambda c, base: _read_diff(c, base, [])
    )
    monkeypatch.setattr(
        "saffron.cell.worktree.export_patch", lambda c, base: _read_diff(c, base, "")
    )
    monkeypatch.setattr("saffron.cell.worktree.dirty_paths", lambda c: [])
    monkeypatch.setattr("saffron.cell.worktree.spec_ids", lambda c: [])
    return seen


def _reverify_stubbed(tmp_path):
    from saffron.repos.policy import GateDeclaration, Policy

    return reverify(
        mirror=tmp_path / "m.git",
        packaged_sha="a" * 40,
        new_base_sha="b" * 40,
        # A real Policy, not a stand-in: `gate_executables` is the call under
        # test, so stubbing it would pin nothing.
        policy=Policy(gates={"tests": GateDeclaration()}),
        gates_dir=tmp_path / "gates",
        image="img",
        spec=Spec(id="SA-0005", title="t", type="feature", touches=["src/**"]),
    )


def test_reverify_execs_the_gates_from_the_mount_never_the_applied_tree(
    monkeypatch, tmp_path
):
    """The twin of the session's wiring, and the one §5.7 already flags for
    drift. Its own cell tests hand `gates_dir` in and assert it arrives, which
    proves the mount is plumbed but not that the runner is pointed at it. Both
    suites must exec from `/gates`; the applied tree carries the patch's own
    `.saffron/gates/*` at `/work` and they are never run (§5.4).
    """
    seen = _stub_package_cells(monkeypatch)
    comparison = _reverify_stubbed(tmp_path)
    assert comparison.new_failures == ()
    assert seen.gates == [["/gates/.saffron/gates/tests"]] * 2


def test_reverify_runs_the_whole_gate_suite_not_the_declared_gates_alone(
    monkeypatch, tmp_path
):
    """§5.7 re-runs *the* gate suite. PACKAGE ran only the declared gates, so
    no core gate judged the packaged commit, and a repo gate named `criteria`
    ticked the PR's boxes on this path alone (item 22)."""
    _stub_package_cells(monkeypatch)
    comparison = _reverify_stubbed(tmp_path)
    assert [r.gate for r in comparison.run.results] == [
        "scope",
        "integrity",
        "size",
        "revert",
        "committed",
        "census",
        "criteria",
    ]


def test_reverify_measures_every_diff_from_the_tree_the_pr_merges_onto(
    monkeypatch, tmp_path
):
    """The diff a reviewer reads is the packaged commit over the new base, not
    over the tree the cell started from."""
    seen = _stub_package_cells(monkeypatch)
    _reverify_stubbed(tmp_path)
    assert seen.bases
    assert set(seen.bases) == {"b" * 40}


def test_suites_that_drifted_while_re_verifying_abort_the_package(
    monkeypatch, tmp_path
):
    """A tool that changed between the two runs makes the subtraction
    untrustworthy (§5.4). Nothing in PACKAGE checked, so it netted to a clean
    re-verification; it is infrastructure, like an errored gate."""
    _stub_package_cells(
        monkeypatch,
        [GateResult(gate="tests", status="pass", tool="pytest 8.0")],
        [GateResult(gate="tests", status="pass", tool="pytest 9.0")],
    )
    with pytest.raises(PackageError, match="drifted"):
        _reverify_stubbed(tmp_path)


def test_a_gate_that_errored_in_either_suite_aborts_the_package(monkeypatch, tmp_path):
    """`error` ≠ `fail` (§5.4): an errored gate carries no failures to
    subtract, and is not drift either, so unchecked it nets to a clean
    re-verification — the toolchain's fault read as the change being fine."""
    broke = GateResult(gate="tests", status="error", summary="toolchain missing")
    fine = GateResult(gate="tests", status="pass", tool="pytest 8.0")
    for baseline, head in ((fine, broke), (broke, fine)):
        _stub_package_cells(monkeypatch, [baseline], [head])
        with pytest.raises(PackageError, match="errored rather than ran"):
            _reverify_stubbed(tmp_path)


def test_two_reverify_runs_at_once_hold_disjoint_networks_and_neither_removes_the_other(
    monkeypatch, tmp_path, network_model
):
    """Two reverify runs for two packaged commits can overlap. Each of
    reverify's two gate-only cells, baseline and head, claims its network
    from the pool with `allocate_network`. All four subnets the two runs
    claim lie inside `SUBNETS["pool"]`. The second run's networks are
    disjoint by name and subnet from the first run's live baseline network.
    The second run's pre-clean and teardown leave that network in place. A
    leftover under either cell's own network name is removed before that
    cell's claim, and every cell's teardown removes its own network."""
    import ipaddress

    from saffron.cell import runtime
    from saffron.repos.policy import GateDeclaration, Policy

    for name in ("create_volume", "remove_container", "remove_volume"):
        monkeypatch.setattr(f"saffron.cell.runtime.{name}", lambda *a, **k: None)
    monkeypatch.setattr("saffron.cell.worktree.prepare_worktree", lambda **k: None)
    monkeypatch.setattr(
        "saffron.gates.runner.CellExecutor", lambda container: container
    )
    monkeypatch.setattr("saffron.cell.worktree.changed_files", lambda c, base: [])
    monkeypatch.setattr("saffron.cell.worktree.export_patch", lambda c, base: "")
    monkeypatch.setattr("saffron.cell.worktree.dirty_paths", lambda c: [])
    monkeypatch.setattr("saffron.cell.worktree.spec_ids", lambda c: [])

    claimed: list[tuple[str, str]] = []
    real_allocate = runtime.allocate_network

    def recording_allocate(name):
        subnet = real_allocate(name)
        claimed.append((name, subnet))
        return subnet

    monkeypatch.setattr(runtime, "allocate_network", recording_allocate)

    pool = ipaddress.ip_network(runtime.SUBNETS["pool"])
    first_sha = "a" * 40
    second_sha = "c" * 40
    first_baseline_name = f"saffron-pkg-baseline-{first_sha[:12]}-net"
    leftover_subnets = list(pool.subnets(new_prefix=24))[:2]
    for label, subnet in zip(("baseline", "head"), leftover_subnets, strict=True):
        leftover = f"saffron-pkg-{label}-{second_sha[:12]}-net"
        runtime.create_network(leftover, subnet=str(subnet))

    entered = False

    def _run_suite(gates, **_k):
        nonlocal entered
        if not entered:
            entered = True
            reverify(
                mirror=tmp_path / "m2.git",
                packaged_sha=second_sha,
                new_base_sha="d" * 40,
                policy=Policy(gates={"tests": GateDeclaration()}),
                gates_dir=tmp_path / "gates",
                image="img",
                spec=Spec(id="SA-0006", title="t2", type="feature", touches=["src/**"]),
            )
            # The nested run's own pre-clean and teardown touch no
            # name but their own, so this baseline network survives.
            assert first_baseline_name in network_model
        return []

    monkeypatch.setattr("saffron.gates.runner.run_suite", _run_suite)

    _reverify_stubbed(tmp_path)

    assert len(claimed) == 4
    for name, subnet in claimed:
        assert pool.overlaps(ipaddress.ip_network(subnet)), (name, subnet)

    by_name = dict(claimed)
    first_baseline = by_name[first_baseline_name]
    second_baseline = by_name[f"saffron-pkg-baseline-{second_sha[:12]}-net"]
    second_head = by_name[f"saffron-pkg-head-{second_sha[:12]}-net"]
    assert not ipaddress.ip_network(first_baseline).overlaps(
        ipaddress.ip_network(second_baseline)
    )
    assert not ipaddress.ip_network(first_baseline).overlaps(
        ipaddress.ip_network(second_head)
    )

    # Every cell's own teardown removed its own network, the outer
    # run's head included, torn down only once this call returns.
    first_head_name = f"saffron-pkg-head-{first_sha[:12]}-net"
    second_baseline_name = f"saffron-pkg-baseline-{second_sha[:12]}-net"
    second_head_name = f"saffron-pkg-head-{second_sha[:12]}-net"
    for name in (
        first_baseline_name,
        first_head_name,
        second_baseline_name,
        second_head_name,
    ):
        assert name not in network_model, name


def _reverified(*new, results=(), risk="standard", advisory=()):
    """What `reverify` returns: its head run, judged against a fresh baseline."""
    return SuiteComparison(
        SuiteRun(list(results), risk, frozenset(advisory)), new_failures=tuple(new)
    )


def test_reverify_says_each_suites_line_through_emit_or_print(
    monkeypatch, tmp_path, capsys
):
    """SA-0436: handed an `emit`, `reverify` hands each suite's line to it as a
    `PhaseStart` (phase `PACKAGE`, label `re-verify`, the spec's id) and prints
    nothing. Handed none, it prints each line, on every call."""
    from saffron.events import PhaseStart, describe
    from saffron.repos.policy import GateDeclaration, Policy

    _stub_package_cells(monkeypatch)
    spec = Spec(id="SA-0005", title="t", type="feature", touches=["src/**"])
    policy = Policy(gates={"tests": GateDeclaration()})

    base_sha = "0123456789ab" + "c" * 28
    head_sha = "fedcba987654" + "d" * 28
    seen: list = []
    capsys.readouterr()
    reverify(
        mirror=tmp_path / "m1.git",
        packaged_sha=head_sha,
        new_base_sha=base_sha,
        policy=policy,
        gates_dir=tmp_path / "gates",
        image="img",
        spec=spec,
        emit=seen.append,
    )
    assert capsys.readouterr().out == ""
    events = [e for e in seen if isinstance(e, PhaseStart) and e.label == "re-verify"]
    assert [e.phase for e in events] == ["PACKAGE", "PACKAGE"]
    assert [e.spec_id for e in events] == [spec.id, spec.id]
    lines = [describe(e) for e in events]
    assert lines == [
        f"re-verify: baseline suite at {base_sha[:12]}",
        f"re-verify: head suite at {head_sha[:12]}",
    ]

    other_base = "1a2b3c4d5e6f" + "g" * 28
    other_head = "6f5e4d3c2b1a" + "h" * 28
    for _ in range(2):
        capsys.readouterr()
        reverify(
            mirror=tmp_path / "m2.git",
            packaged_sha=other_head,
            new_base_sha=other_base,
            policy=policy,
            gates_dir=tmp_path / "gates",
            image="img",
            spec=spec,
        )
        printed = capsys.readouterr().out.splitlines()
        assert printed == [
            f"re-verify: baseline suite at {other_base[:12]}",
            f"re-verify: head suite at {other_head[:12]}",
        ]


def test_fetch_default_branch_refuses_an_unreachable_remote(tmp_path):
    origin = _repo_with_commit(tmp_path / "origin")
    mirror = ensure_mirror(origin, tmp_path / "mirror.git")
    with pytest.raises(PackageError):
        fetch_default_branch(mirror, str(tmp_path / "nowhere"))


@pytest.fixture
def cell_patch(tmp_path):
    """A squashed diff shaped exactly like `worktree.export_patch`'s output."""
    repo = tmp_path / "cell"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "Test")
    (repo / "f.txt").write_text("a\nb\nc\nd\ne\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    base = git(repo, "rev-parse", "HEAD")
    (repo / "f.txt").write_text("a\nb\nCELL\nd\ne\n")
    git(repo, "commit", "-qam", "the agent's work")
    patch = tmp_path / "patch.diff"
    patch.write_text(git(repo, "diff", *DIFF_FLAGS, f"{base}..HEAD") + "\n")
    return repo, base, patch


def test_a_patch_applies_onto_a_base_that_moved_elsewhere(tmp_path, cell_patch):
    repo, base, patch = cell_patch
    git(repo, "checkout", "-q", "-b", "pkg", base)
    (repo / "f.txt").write_text("a\nb\nc\nd\nMAIN\n")
    git(repo, "commit", "-qam", "main moved")
    assert apply_patch(repo, patch) == APPLY_OK
    assert (repo / "f.txt").read_text() == "a\nb\nCELL\nd\nMAIN\n"


def test_a_conflict_is_reported_even_though_git_wrote_the_file(tmp_path, cell_patch):
    """Measured, git 2.50.1: a conflicting --3way apply exits 1 AND writes
    conflict markers with a staged `U` entry. "Apply failed" and "nothing
    happened" are not the same state, and anything that committed here would
    push `<<<<<<<` to a real remote."""
    repo, base, patch = cell_patch
    git(repo, "checkout", "-q", "-b", "pkg", base)
    (repo / "f.txt").write_text("a\nb\nMAIN_TOOK_THIS_LINE\nd\ne\n")
    git(repo, "commit", "-qam", "main moved into the same line")
    assert apply_patch(repo, patch) == APPLY_CONFLICT
    assert "<<<<<<<" in (repo / "f.txt").read_text()  # git really did write it


def test_a_degraded_apply_is_an_error_not_a_success(tmp_path):
    """Measured, git 2.50.1: preimage blob absent + context matching ->
    `error: repository lacks the necessary blob` on stderr, and rc 0.
    Conflict detection silently becomes a context match, which is the whole
    reason --3way was chosen."""
    src = tmp_path / "src"
    src.mkdir()
    git(src, "init", "-q", "-b", "main")
    git(src, "config", "user.email", "t@example.com")
    git(src, "config", "user.name", "Test")
    (src / "f.txt").write_text("\n".join(str(n) for n in range(1, 21)) + "\n")
    git(src, "add", "-A")
    git(src, "commit", "-qm", "base")
    base = git(src, "rev-parse", "HEAD")
    (src / "f.txt").write_text(
        "\n".join("CELL" if n == 10 else str(n) for n in range(1, 21)) + "\n"
    )
    git(src, "commit", "-qam", "cell")
    patch = tmp_path / "p.diff"
    patch.write_text(git(src, "diff", *DIFF_FLAGS, f"{base}..HEAD") + "\n")

    # A different repo: line 1 differs, so the base blob is absent, but the
    # context around line 10 matches exactly.
    other = tmp_path / "other"
    other.mkdir()
    git(other, "init", "-q", "-b", "main")
    git(other, "config", "user.email", "t@example.com")
    git(other, "config", "user.name", "Test")
    (other / "f.txt").write_text(
        "\n".join("DIFFERENT" if n == 1 else str(n) for n in range(1, 21)) + "\n"
    )
    git(other, "add", "-A")
    git(other, "commit", "-qm", "other")

    with pytest.raises(PackageError, match="three-way merge"):
        apply_patch(other, patch)


def test_a_binary_patch_is_an_error_not_a_conflict(tmp_path):
    """`worktree.DIFF_FLAGS` has no --binary/--full-index, so a binary change
    exports as `Binary files ... differ`. That is a patch that was never
    appliable — `error`, never "the branch moved underneath" (§5.4)."""
    repo = tmp_path / "bin"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "Test")
    (repo / "keep.txt").write_text("x\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    base = git(repo, "rev-parse", "HEAD")
    (repo / "b.bin").write_bytes(b"\x00\x01\x02BIN")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "binary")
    patch = tmp_path / "p.diff"
    patch.write_text(git(repo, "diff", *DIFF_FLAGS, f"{base}..HEAD") + "\n")
    git(repo, "checkout", "-q", base)
    with pytest.raises(PackageError, match="binary"):
        apply_patch(repo, patch)


def test_assert_base_objects_passes_when_the_mirror_has_the_base(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "Test")
    (repo / "f.txt").write_text("a\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    base = git(repo, "rev-parse", "HEAD")
    assert assert_base_objects(repo, base) is None


def test_assert_base_objects_names_the_missing_base(tmp_path):
    """Disjoint repos, not a diverged branch — a diverged branch can still
    have the base reachable. Two separate `git init`s guarantee it is absent."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    git(elsewhere, "init", "-q", "-b", "main")
    git(elsewhere, "config", "user.email", "t@example.com")
    git(elsewhere, "config", "user.name", "Test")
    (elsewhere / "f.txt").write_text("a\n")
    git(elsewhere, "add", "-A")
    git(elsewhere, "commit", "-qm", "base")
    missing_base = git(elsewhere, "rev-parse", "HEAD")

    mirror = tmp_path / "mirror"
    mirror.mkdir()
    git(mirror, "init", "-q", "-b", "main")
    git(mirror, "config", "user.email", "t@example.com")
    git(mirror, "config", "user.name", "Test")
    (mirror / "g.txt").write_text("b\n")
    git(mirror, "add", "-A")
    git(mirror, "commit", "-qm", "unrelated")

    with pytest.raises(PackageError, match=missing_base[:12]):
        assert_base_objects(mirror, missing_base)


def test_the_cells_own_token_is_found_and_never_echoed():
    """The cell carries CLAUDE_CODE_OAUTH_TOKEN — the one sanctioned in-cell
    credential. Pushed to a real remote it is effectively undeletable."""
    token = "sk-ant-oat01-EXAMPLE-NOT-REAL-0000"
    patch = f'+++ b/config.py\n+TOKEN = "{token}"\n'
    found = find_credentials(patch, token=token)
    assert found
    assert token not in " ".join(found)  # naming it must not reprint it
    assert "config.py" in " ".join(found)


def test_a_clean_patch_finds_nothing():
    assert find_credentials("+++ b/a.py\n+x = 1\n", token="sk-ant-oat01-XYZ") == []


def test_no_token_in_the_environment_still_scans_known_shapes():
    patch = "+++ b/a.py\n+key = 'sk-ant-api03-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'\n"
    assert find_credentials(patch, token=None)


@pytest.mark.parametrize(
    "text",
    [
        "Fixes #12",
        "closes #45",
        "Resolved #7",
        "ping @someone",
        "Fixes GH-12",
        "Fixes owner/repo#12",
    ],
)
def test_github_acts_on_model_authored_text_so_it_is_defanged(text):
    """GitHub closes issues named in a commit body AND a PR body, and notifies
    @accounts. A cell causing that is a side effect on a real repository from
    inside the boundary, even though no code executes."""
    out = neutralize(text)
    assert "#" not in out or not any(
        w in out.lower() for w in ("fixes", "closes", "resolved")
    )
    assert "@someone" not in out


def test_neutralize_leaves_ordinary_prose_alone():
    assert neutralize("the tz default is wrong in parse()") == (
        "the tz default is wrong in parse()"
    )


def test_the_squash_body_carries_provenance_and_defanged_subjects(tmp_path, cell_patch):
    repo, base, patch = cell_patch
    git(repo, "checkout", "-q", "-b", "pkg", base)
    apply_patch(repo, patch)
    sha = commit_squash(
        repo,
        spec_id="SA-0005",
        title="package a green cell",
        base_sha=base,
        cell_head="deadbeefdeadbeef",
        attempts=2,
        spent_usd=6.4,
        agent_subjects=["fix the thing", "Fixes #12"],
    )
    body = git(repo, "log", "-1", "--format=%B", sha)
    assert body.splitlines()[0] == "saffron SA-0005: package a green cell"
    assert base[:12] in body and "deadbeefdead" in body
    assert "2 attempts" in body and "$6.40" in body
    assert "Fixes #12" not in body  # defanged; the digits survive, the trigger does not
    assert "#12" in body


def test_an_absent_branch_takes_an_empty_lease(tmp_path, bare_remote, cell_patch):
    """Measured, git 2.50.1: --force-with-lease=<ref>: with an empty expectation
    pushes a branch that does not exist. Not a special case to write around."""
    repo, base, patch = cell_patch
    git(repo, "checkout", "-q", "-b", "saffron/SA-0005", base)
    assert remote_sha(str(bare_remote), "saffron/SA-0005", cwd=tmp_path) == ""
    push_with_lease(repo, url=str(bare_remote), branch="saffron/SA-0005", expect="")
    assert remote_sha(str(bare_remote), "saffron/SA-0005", cwd=tmp_path) != ""


def test_a_branch_that_moved_underneath_is_rejected(tmp_path, bare_remote, cell_patch):
    """§5.7: turning a race into an error costs one flag. Measured: `stale info`."""
    repo, base, patch = cell_patch
    git(repo, "checkout", "-q", "-b", "saffron/SA-0005", base)
    push_with_lease(repo, url=str(bare_remote), branch="saffron/SA-0005", expect="")
    stale = remote_sha(str(bare_remote), "saffron/SA-0005", cwd=tmp_path)

    # somebody else pushes
    (repo / "other.txt").write_text("theirs\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "theirs")
    git(repo, "push", "-q", str(bare_remote), "HEAD:refs/heads/saffron/SA-0005")

    (repo / "ours.txt").write_text("ours\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "ours")
    with pytest.raises(LeaseRejected, match="moved underneath|stale"):
        push_with_lease(
            repo, url=str(bare_remote), branch="saffron/SA-0005", expect=stale
        )


def test_a_non_lease_push_failure_is_not_a_lease_rejection(tmp_path, cell_patch):
    """auth/host/refspec failures are infrastructure (error), not the task's
    problem (fail) — collapsing them would send an operator to read a diff
    that was never the cause. A bad local path is the no-network way to make
    git fail for a reason that is not `stale info`."""
    repo, base, patch = cell_patch
    git(repo, "checkout", "-q", "-b", "saffron/SA-0005", base)
    bad_url = str(tmp_path / "does-not-exist.git")
    with pytest.raises(PackageError) as excinfo:
        push_with_lease(repo, url=bad_url, branch="saffron/SA-0005", expect="")
    assert not isinstance(excinfo.value, LeaseRejected)


def test_remote_sha_raises_rather_than_reporting_absent(tmp_path):
    """An unreachable remote returning "" would be read as "branch absent" by
    push_with_lease's empty lease, and push over a branch that does exist."""
    bad_url = str(tmp_path / "does-not-exist.git")
    with pytest.raises(PackageError, match="cannot reach"):
        remote_sha(bad_url, "saffron/SA-0005", cwd=tmp_path)


def fake_gh(calls, *, create_rc=0, url="https://github.com/o/r/pull/7", view_url=""):
    def run(argv):
        calls.append(argv)
        if argv[1] == "pr" and argv[2] == "create":
            return sp.CompletedProcess(argv, create_rc, url + "\n", "already exists")
        return sp.CompletedProcess(argv, 0, view_url + "\n", "")

    return run


def test_the_pr_is_a_draft_and_always_carries_a_title(tmp_path):
    """Without --title and without --fill, `gh` prompts — unattended that hangs."""
    body = tmp_path / "body.md"
    body.write_text("## body\n")
    calls = []
    url = open_draft_pr(
        slug="o/r",
        branch="saffron/SA-0005",
        base="main",
        title="SA-0005 package",
        body_path=body,
        gh=fake_gh(calls),
    )
    assert url == "https://github.com/o/r/pull/7"
    argv = calls[0]
    assert "--draft" in argv
    assert "--title" in argv
    assert "--body-file" in argv


def test_a_second_package_reports_the_existing_pr(tmp_path):
    """§4.2's CHANGES_REQUESTED re-queue path: the push already updated it."""
    body = tmp_path / "body.md"
    body.write_text("## body\n")
    calls = []
    url = open_draft_pr(
        slug="o/r",
        branch="saffron/SA-0005",
        base="main",
        title="SA-0005 package",
        body_path=body,
        gh=fake_gh(calls, create_rc=1, view_url="https://github.com/o/r/pull/3"),
    )
    assert url == "https://github.com/o/r/pull/3"
    assert calls[1][2] == "view"


def test_a_second_package_returns_the_existing_pr_to_draft(tmp_path):
    """Item 52: marking ready is the approval, so a new push needs a new act."""
    body = tmp_path / "body.md"
    body.write_text("## body\n")
    calls = []
    open_draft_pr(
        slug="o/r",
        branch="saffron/SA-0005",
        base="main",
        title="t",
        body_path=body,
        gh=fake_gh(calls, create_rc=1, view_url="https://github.com/o/r/pull/3"),
    )
    assert calls[2] == [
        "gh",
        "pr",
        "ready",
        "https://github.com/o/r/pull/3",
        "--repo",
        "o/r",
        "--undo",
    ]


def test_a_pr_that_cannot_return_to_draft_fails_packaging(tmp_path):
    body = tmp_path / "body.md"
    body.write_text("## body\n")

    def gh(argv):
        if argv[2] == "create":
            return sp.CompletedProcess(argv, 1, "", "already exists")
        if argv[2] == "view":
            return sp.CompletedProcess(argv, 0, "https://github.com/o/r/pull/3\n", "")
        return sp.CompletedProcess(argv, 1, "", "drafts unsupported")

    with pytest.raises(PackageError, match="approved"):
        open_draft_pr(
            slug="o/r",
            branch="saffron/SA-0005",
            base="main",
            title="t",
            body_path=body,
            gh=gh,
        )


def test_a_missing_gh_is_infrastructure_and_says_the_branch_is_pushed(tmp_path):
    body = tmp_path / "body.md"
    body.write_text("## body\n")

    def missing(argv):
        raise FileNotFoundError("gh")

    with pytest.raises(PackageError, match="already pushed"):
        open_draft_pr(
            slug="o/r",
            branch="saffron/SA-0005",
            base="main",
            title="t",
            body_path=body,
            gh=missing,
        )


def test_a_silent_gh_is_infrastructure_and_says_the_branch_is_pushed(tmp_path):
    """Exit 0 with nothing on stdout: a bare IndexError at the one moment the
    branch is pushed and nothing about it is recorded."""
    body = tmp_path / "body.md"
    body.write_text("## body\n")

    with pytest.raises(PackageError, match="already pushed"):
        open_draft_pr(
            slug="o/r",
            branch="saffron/SA-0005",
            base="main",
            title="t",
            body_path=body,
            gh=lambda argv: sp.CompletedProcess(argv, 0, "  \n", ""),
        )


def test_an_unmoved_base_makes_reverification_provably_redundant():
    """`needs_reverification` still answers "did the base move" — equal shas
    here. It no longer licenses `package()` to skip re-verification, though:
    the cell that ran the suite is the one thing never trusted with its own
    gate results (§2), so an unmoved base is re-verified exactly like a moved one
    (backlog item 118). This return value now only shapes the note
    `package()` writes when a re-run finds new failures."""
    assert not needs_reverification("a" * 40, "a" * 40)


def test_a_moved_base_requires_reverification():
    """A moved base still reports True. Re-verification itself no longer
    depends on the answer — `package()` always re-runs the suite — but the
    two cases still write a different note when the re-run finds new
    failures ("after rebase" here, "the base did not move" for the other)."""
    assert needs_reverification("b" * 40, "a" * 40)


def _cell_outcome(task_dir, task_id, run_id):
    return SimpleNamespace(
        state="READY_FOR_REVIEW",
        task_id=task_id,
        run_id=run_id,
        task_dir=task_dir,
        spent_usd=6.4,
        attempts=1,
        cell_head_sha="c" * 40,
        gates=[],
        new_failures=[],
        reviews=[],
        wrong_versions=[],
        rebut_result=None,
        agent_subjects=[],
        effective_risk="standard",
        advisory_gates=[],
        notes="",
        revert_exempt=[],
        unread=0,
        unanswered=0,
    )


def test_the_package_fixtures_build_a_real_spec():
    """`_spec()` goes through `parse_spec`, not `Spec(...)` and not a
    SimpleNamespace guessing at whichever attributes `package()` reads today
    — the property the two fakes it replaces violated."""
    assert isinstance(_spec(), Spec)
    assert isinstance(_spec(touches=["f.txt"], criteria=["it works"]), Spec)


def test_the_spec_fixtures_arguments_reach_the_parsed_spec():
    """The values `_spec()` is called with reach the parsed `Spec`, so the
    fixture cannot drift in value the way the two fakes it replaced drifted
    in shape."""
    spec = _spec(touches=["f.txt"], criteria=["it works"])
    assert spec.touches == ["f.txt"]
    assert spec.acceptance_criteria == ["it works"]


def test_a_conflict_persists_merge_failed_and_pushes_nothing(monkeypatch, tmp_path):
    """Asserting the state alone would pass against an implementation that
    pushed conflict markers first, so this asserts the remote too."""
    # A "real remote", and a local repo whose origin points at it — a plain
    # local path, not shaped like a forge remote, so github_slug is faked.
    monkeypatch.setattr("saffron.phases.package.github_slug", lambda _url: "o/r")
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    work = tmp_path / "work"
    work.mkdir()
    git(work, "init", "-q", "-b", "main")
    git(work, "config", "user.email", "t@example.com")
    git(work, "config", "user.name", "Test")
    (work / "f.txt").write_text("a\nb\nc\nd\ne\n")
    (work / ".saffron").mkdir()
    (work / ".saffron" / "policy.yaml").write_text("gates: {}\n")
    git(work, "add", "-A")
    git(work, "commit", "-qm", "base")
    base = git(work, "rev-parse", "HEAD")
    git(work, "remote", "add", "origin", str(remote))
    git(work, "push", "-q", "origin", "main")

    # The cell's patch touches line 3. Exported the way `worktree.export_patch`
    # does — a hand-written hunk carries no index line, and --3way then has no
    # blob to merge against.
    git(work, "checkout", "-q", "-b", "cell")
    (work / "f.txt").write_text("a\nb\nCELL\nd\ne\n")
    git(work, "commit", "-qam", "the agent's work")
    patch_text = git(work, "diff", *DIFF_FLAGS, f"{base}..HEAD") + "\n"
    git(work, "checkout", "-q", "main")

    # ... and main moves into the same line.
    (work / "f.txt").write_text("a\nb\nMAIN_TOOK_IT\nd\ne\n")
    git(work, "commit", "-qam", "main moved")
    git(work, "push", "-q", "origin", "main")

    mirror = tmp_path / "m.git"
    git(tmp_path, "clone", "-q", "--mirror", str(work), str(mirror))

    task_dir = tmp_path / "batch" / "SA-0005"
    task_dir.mkdir(parents=True)
    (task_dir / "patch.diff").write_text(patch_text)
    # tree_base equal to base_sha: what `SA-0022` writes for every unstacked
    # task, which is every task this fixture builds.
    (task_dir / "patch.json").write_text(
        json.dumps({"base_sha": base, "tree_base": base})
    )

    ledger = Ledger(tmp_path / "l.db")
    repo_id = ledger.upsert_repo("work", str(remote), str(mirror), "sha")
    run_id = ledger.create_run(repo_id, base)
    task_id = ledger.create_task(run_id, "SA-0005", "s" * 40, branch="saffron/SA-0005")
    ledger.set_task_state(task_id, "READY_FOR_REVIEW")
    ledger.finish_run(run_id, "COMPLETE")

    outcome = _cell_outcome(task_dir, task_id, run_id)
    spec = _spec()

    def never_called(argv):
        raise AssertionError("gh must not be reached on a conflict")

    said: list = []

    result = package(
        outcome,
        spec=spec,
        repo=work,
        mirror=mirror,
        image="unused",
        ledger=ledger,
        out_dir=tmp_path / "batch",
        token=None,
        gh=never_called,
        emit=said.append,
    )

    assert result.state == "MERGE_FAILED"
    # Which branch conflicts with which is the whole content of the line, and
    # the census below can only see that *something* was emitted here. A
    # module-level `_say = print` alias reverted this site with the census
    # green; the rendered line is what that cannot fake.
    assert "PACKAGE: saffron/SA-0005 conflicts with main" in [
        describe(event) for event in said
    ]
    row = next(r for r in ledger.queue_lines() if r["task_id"] == task_id)
    assert row["state"] == "MERGE_FAILED"
    # The remote must be untouched — the assertion the state alone cannot make.
    assert remote_sha(str(remote), "saffron/SA-0005", cwd=tmp_path) == ""
    # And the scratch worktree is gone, on this path as on every other.
    assert not (tmp_path / "batch" / "package" / "SA-0005").exists()
    assert (tmp_path / "batch" / "index.html").is_file()
    ledger.close()


@pytest.fixture
def packageable(monkeypatch, tmp_path):
    """A green cell's patch, a mirror, and a remote whose default branch has
    not moved — but re-verification runs regardless (item 118), so `reverify`
    is stubbed clean by default (no cell, no container, anywhere in these
    tests). A test that cares what re-verification itself does overrides this
    same `monkeypatch.setattr` with its own answer."""
    # A plain local path stands in for the remote; it is not shaped like a
    # forge remote, so github_slug is faked rather than the path contorted.
    monkeypatch.setattr("saffron.phases.package.github_slug", lambda _url: "o/r")
    monkeypatch.setattr("saffron.phases.package.reverify", lambda **_k: _reverified())
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    work = tmp_path / "work"
    work.mkdir()
    git(work, "init", "-q", "-b", "main")
    git(work, "config", "user.email", "t@example.com")
    git(work, "config", "user.name", "Test")
    (work / "f.txt").write_text("a\nb\nc\nd\ne\n")
    # Committed at the base: PACKAGE exports the gates it re-verifies with,
    # and reads the policy declaring them out of the same export. `f.txt` is
    # this repo's whole diff, so a `test_paths` naming it is the one visible
    # difference between the committed policy and any other.
    gates = work / ".saffron" / "gates"
    gates.mkdir(parents=True)
    (gates / "tests").write_text("#!/bin/sh\nexit 0\n")
    (gates / "tests").chmod(0o755)
    (work / ".saffron" / "policy.yaml").write_text(
        "gates:\n  tests: {}\nintegrity:\n  test_paths:\n    - f.txt\n"
    )
    git(work, "add", "-A")
    git(work, "commit", "-qm", "base")
    base = git(work, "rev-parse", "HEAD")
    git(work, "remote", "add", "origin", str(remote))
    git(work, "push", "-q", "origin", "main")

    git(work, "checkout", "-q", "-b", "cell")
    # One line out, two in: +2/−1 tells a swapped pair of counts from a right one.
    (work / "f.txt").write_text("a\nb\nCELL\nMORE\nd\ne\n")
    git(work, "commit", "-qam", "the agent's work")
    patch_text = git(work, "diff", *DIFF_FLAGS, f"{base}..HEAD") + "\n"
    git(work, "checkout", "-q", "main")

    mirror = tmp_path / "m.git"
    git(tmp_path, "clone", "-q", "--mirror", str(work), str(mirror))
    # A mirror inherits no identity, and `commit_squash` runs in its worktree.
    git(mirror, "config", "user.email", "t@example.com")
    git(mirror, "config", "user.name", "Test")

    task_dir = tmp_path / "batch" / "SA-0005"
    task_dir.mkdir(parents=True)
    (task_dir / "patch.diff").write_text(patch_text)
    # tree_base equal to base_sha: what `SA-0022` writes for every unstacked
    # task, which is every task this fixture builds.
    (task_dir / "patch.json").write_text(
        json.dumps({"base_sha": base, "tree_base": base})
    )

    ledger = Ledger(tmp_path / "l.db")
    repo_id = ledger.upsert_repo("work", str(remote), str(mirror), "sha")
    run_id = ledger.create_run(repo_id, base)
    task_id = ledger.create_task(run_id, "SA-0005", "s" * 40, branch="saffron/SA-0005")
    ledger.set_task_state(task_id, "READY_FOR_REVIEW")
    ledger.finish_run(run_id, "COMPLETE")

    emitted: list = []

    yield SimpleNamespace(
        work=work,
        remote=remote,
        mirror=mirror,
        base=base,
        ledger=ledger,
        repo_id=repo_id,
        task_id=task_id,
        out_dir=tmp_path / "batch",
        kwargs=dict(
            spec=_spec(touches=["f.txt"], criteria=["it works"]),
            repo=work,
            mirror=mirror,
            image="unused",
            ledger=ledger,
            out_dir=tmp_path / "batch",
            token=None,
            emit=emitted.append,
        ),
        # The subset `push_unpackaged_work` reads — no `image`, plus `repo_id`,
        # which `package()` never needs.
        unpackaged_kwargs=dict(
            spec=_spec(touches=["f.txt"], criteria=["it works"]),
            repo=work,
            mirror=mirror,
            out_dir=tmp_path / "batch",
            repo_id=repo_id,
            ledger=ledger,
            token=None,
            emit=emitted.append,
        ),
        # Recorded, not dropped: a branch an existing test already drives can
        # then assert the line it emits, which is what five of the seven
        # migrated sites had no way to do.
        events=emitted,
        outcome=_cell_outcome(task_dir, task_id, run_id),
    )
    ledger.close()


def test_package_re_verifies_with_the_cells_revert_exemption(monkeypatch, packageable):
    """Criterion 4: `package()` hands `reverify` the cell's own
    `revert_exempt`, and `reverify` hands it on to its head suite's
    `GateSuite.against`, never dropping it on the way through."""
    from saffron.gates.suite import GateSuite

    # The real `reverify`, not the fixture's own clean stub: the call under
    # test is what it does with `exempt`, not what re-verification measures.
    monkeypatch.setattr("saffron.phases.package.reverify", reverify)
    seen: list[object] = []

    def _spy(self, tree, baseline, *, exempt=None):
        seen.append(exempt)
        return _reverified()

    monkeypatch.setattr(GateSuite, "against", _spy)
    _stub_package_cells(monkeypatch)
    packageable.outcome.revert_exempt = ["t.py::test_rebut"]

    package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/1\n"),
        **packageable.kwargs,
    )
    assert seen == [["t.py::test_rebut"]]


def test_package_hands_its_emit_to_reverify(monkeypatch, packageable):
    """`package()` hands its own `emit` to `reverify`. Driven with the real
    `reverify` behind it and an `emit` of the test's own. Both suites' lines
    reach that `emit`, naming the fixture's base and the pushed head."""
    from saffron.events import PhaseStart, describe
    from saffron.gates.suite import GateSuite

    monkeypatch.setattr("saffron.phases.package.reverify", reverify)
    monkeypatch.setattr(
        GateSuite,
        "against",
        lambda self, tree, baseline, *, exempt=None: _reverified(),
    )
    _stub_package_cells(monkeypatch)

    seen: list = []
    kwargs = {k: v for k, v in packageable.kwargs.items() if k != "emit"}
    result = package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/1\n"),
        emit=seen.append,
        **kwargs,
    )
    events = [e for e in seen if isinstance(e, PhaseStart) and e.label == "re-verify"]
    assert [e.phase for e in events] == ["PACKAGE", "PACKAGE"]
    assert [e.spec_id for e in events] == [kwargs["spec"].id, kwargs["spec"].id]
    lines = [describe(e) for e in events]
    assert lines == [
        f"re-verify: baseline suite at {packageable.base[:12]}",
        f"re-verify: head suite at {result.pushed_sha[:12]}",
    ]


def test_package_with_no_emit_logs_and_prints_each_re_verify_line_once(
    monkeypatch, packageable, capsys
):
    """Handed no `emit`, `package()`'s own default carries both suites' lines
    into the task's `events.jsonl`, and prints each exactly once. The real
    `reverify` runs behind that default, not the fixture's stub, so nothing
    proves a double print by stubbing it away."""
    from saffron.events import PhaseStart, describe, read_log
    from saffron.gates.suite import GateSuite

    monkeypatch.setattr("saffron.phases.package.reverify", reverify)
    monkeypatch.setattr(
        GateSuite,
        "against",
        lambda self, tree, baseline, *, exempt=None: _reverified(),
    )
    _stub_package_cells(monkeypatch)

    kwargs = {k: v for k, v in packageable.kwargs.items() if k != "emit"}
    capsys.readouterr()
    result = package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/1\n"),
        **kwargs,
    )
    printed = [
        line
        for line in capsys.readouterr().out.splitlines()
        if line.startswith("re-verify: ")
    ]
    assert printed == [
        f"re-verify: baseline suite at {packageable.base[:12]}",
        f"re-verify: head suite at {result.pushed_sha[:12]}",
    ]

    logged_events = [
        event
        for event in read_log(packageable.outcome.task_dir)
        if isinstance(event, PhaseStart) and event.label == "re-verify"
    ]
    assert [e.phase for e in logged_events] == ["PACKAGE", "PACKAGE"]
    assert [e.spec_id for e in logged_events] == [kwargs["spec"].id, kwargs["spec"].id]
    assert [describe(e) for e in logged_events] == printed


def _state(ledger, task_id):
    return next(r for r in ledger.queue_lines() if r["task_id"] == task_id)


def _seed_stat(tmp_path, task_id, added=7, removed=7):
    """A value every path's own write must overwrite. It is written through
    `sqlite3` on the fixture's own ledger file, never through `Ledger`, so
    the write path cannot intercept the seed."""
    con = sqlite3.connect(tmp_path / "l.db")
    con.execute(
        "UPDATE tasks SET added = ?, removed = ? WHERE task_id = ?",
        (added, removed, task_id),
    )
    con.commit()
    con.close()


def _queue_json_row(out_dir, spec_id):
    rows = json.loads((out_dir / "queue.json").read_text())
    return next(r for r in rows if r["spec_id"] == spec_id)


def test_every_package_path_that_measured_the_diff_records_its_stat(
    monkeypatch, packageable, tmp_path
):
    """Every PACKAGE path that returns after `diff_stat` ran writes the stat
    it measured. The four are new failures, body, lease and ready. A second
    READY_FOR_REVIEW over a patch with no lines changed must store a
    measured (0, 0), which a counterfeit `or None` would store as NULL."""
    task_id = packageable.task_id

    # 1: new failures on re-verification.
    _seed_stat(tmp_path, task_id)
    monkeypatch.setattr(
        "saffron.phases.package.reverify",
        lambda **_k: _reverified(
            NewFailure(gate="tests", failure=Failure(file="f.py", code="E"))
        ),
    )
    result = package(packageable.outcome, gh=_no_gh, **packageable.kwargs)
    assert result.state == "MERGE_FAILED"
    assert "new failures re-verifying" in result.note
    row = _state(packageable.ledger, task_id)
    assert (row["added"], row["removed"]) == (2, 1)

    # 2: a credential in the body.
    _seed_stat(tmp_path, task_id)
    monkeypatch.setattr("saffron.phases.package.reverify", lambda **_k: _reverified())
    packageable.outcome.reviews = [
        LensReview(
            lens="correctness",
            findings=[
                Finding(
                    lens="correctness",
                    severity="concern",
                    file="f.txt",
                    line=3,
                    claim=f"the key {FAKE_KEY} is hardcoded here",
                    anchored=True,
                )
            ],
        )
    ]
    result = package(packageable.outcome, gh=_no_gh, **packageable.kwargs)
    packageable.outcome.reviews = []
    assert result.state == "MERGE_FAILED"
    assert "credential in the body" in result.note
    row = _state(packageable.ledger, task_id)
    assert (row["added"], row["removed"]) == (2, 1)

    # 3: the branch moved underneath us, so the lease is rejected.
    _seed_stat(tmp_path, task_id)
    git(
        packageable.work,
        "push",
        "-q",
        str(packageable.remote),
        "cell:refs/heads/saffron/SA-0005",
    )
    monkeypatch.setattr("saffron.phases.package.remote_sha", lambda *a, **k: "")
    result = package(packageable.outcome, gh=_no_gh, **packageable.kwargs)
    monkeypatch.setattr("saffron.phases.package.remote_sha", remote_sha)
    assert result.state == "MERGE_FAILED" and result.pushed_sha == ""
    assert "moved underneath us" in result.note
    row = _state(packageable.ledger, task_id)
    assert (row["added"], row["removed"]) == (2, 1)

    # 4: READY_FOR_REVIEW.
    _seed_stat(tmp_path, task_id)
    result = package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(
            argv, 0, stdout="https://github.com/o/r/pull/1\n"
        ),
        **packageable.kwargs,
    )
    assert result.state == "READY_FOR_REVIEW"
    row = _state(packageable.ledger, task_id)
    assert (row["added"], row["removed"]) == (2, 1)

    # 5: READY_FOR_REVIEW again, over a patch that adds one empty file. That
    # is a measured (0, 0), not NULL and not the seed.
    _seed_stat(tmp_path, task_id)
    patch_path = packageable.outcome.task_dir / "patch.diff"
    original_patch = patch_path.read_text()
    git(packageable.work, "checkout", "-q", "-b", "cell-empty", packageable.base)
    (packageable.work / "empty.txt").touch()
    git(packageable.work, "add", "-A")
    git(packageable.work, "commit", "-qm", "add an empty file")
    empty_patch = (
        git(packageable.work, "diff", *DIFF_FLAGS, f"{packageable.base}..HEAD") + "\n"
    )
    git(packageable.work, "checkout", "-q", "main")
    git(packageable.work, "branch", "-D", "cell-empty")
    patch_path.write_text(empty_patch)
    try:
        result = package(
            packageable.outcome,
            gh=lambda argv: sp.CompletedProcess(
                argv, 0, stdout="https://github.com/o/r/pull/2\n"
            ),
            **packageable.kwargs,
        )
    finally:
        patch_path.write_text(original_patch)
    assert result.state == "READY_FOR_REVIEW"
    assert (result.added, result.removed) == (0, 0)
    row = _state(packageable.ledger, task_id)
    assert (row["added"], row["removed"]) == (0, 0)


def test_every_package_path_that_returned_before_the_diff_was_measured_records_no_stat(
    packageable, tmp_path
):
    """Every PACKAGE path that returns before `diff_stat` ran leaves the
    columns NULL. That is never the seeded 7/7 and never a counterfeit 0."""
    task_id = packageable.task_id
    task_dir = packageable.outcome.task_dir
    patch_json_path = task_dir / "patch.json"
    patch_diff_path = task_dir / "patch.diff"
    original_patch_json = patch_json_path.read_text()
    original_patch_diff = patch_diff_path.read_text()

    # 1: the parent is gone.
    _seed_stat(tmp_path, task_id)
    cell_head = git(packageable.work, "rev-parse", "cell")
    patch_json_path.write_text(
        json.dumps({"base_sha": packageable.base, "tree_base": cell_head})
    )
    result = package(
        packageable.outcome,
        gh=_no_gh,
        parent_branch="saffron/SA-0020",
        **packageable.kwargs,
    )
    patch_json_path.write_text(original_patch_json)
    assert result.state == "MERGE_FAILED"
    assert "saffron/SA-0020 is gone" in result.note
    row = _state(packageable.ledger, task_id)
    assert row["added"] is None and row["removed"] is None
    queued = _queue_json_row(packageable.out_dir, "SA-0005")
    assert (queued["added"], queued["removed"]) == (0, 0)

    # 2: a credential in the patch.
    _seed_stat(tmp_path, task_id)
    git(packageable.work, "checkout", "-q", "cell")
    (packageable.work / "config.py").write_text(f'ANTHROPIC_API_KEY = "{FAKE_KEY}"\n')
    git(packageable.work, "add", "-A")
    git(packageable.work, "commit", "-qm", "the agent hardcoded a key")
    leaked_patch = (
        git(packageable.work, "diff", *DIFF_FLAGS, f"{packageable.base}..HEAD") + "\n"
    )
    git(packageable.work, "checkout", "-q", "main")
    patch_diff_path.write_text(leaked_patch)
    result = package(packageable.outcome, gh=_no_gh, **packageable.kwargs)
    patch_diff_path.write_text(original_patch_diff)
    assert result.state == "MERGE_FAILED"
    assert "credential in the patch" in result.note
    row = _state(packageable.ledger, task_id)
    assert row["added"] is None and row["removed"] is None
    queued = _queue_json_row(packageable.out_dir, "SA-0005")
    assert (queued["added"], queued["removed"]) == (0, 0)

    # 3: a credential in an agent commit subject.
    _seed_stat(tmp_path, task_id)
    packageable.outcome.agent_subjects = [f"fix: use {FAKE_KEY}"]
    result = package(packageable.outcome, gh=_no_gh, **packageable.kwargs)
    packageable.outcome.agent_subjects = []
    assert result.state == "MERGE_FAILED"
    assert "credential in the commit subjects" in result.note
    row = _state(packageable.ledger, task_id)
    assert row["added"] is None and row["removed"] is None
    queued = _queue_json_row(packageable.out_dir, "SA-0005")
    assert (queued["added"], queued["removed"]) == (0, 0)

    # 4: a real conflict. It goes last, since it moves main for good.
    _seed_stat(tmp_path, task_id)
    (packageable.work / "f.txt").write_text("a\nb\nMAIN_TOOK_IT\nd\ne\n")
    git(packageable.work, "add", "-A")
    git(packageable.work, "commit", "-qm", "main moved")
    git(packageable.work, "push", "-q", "origin", "main")
    result = package(packageable.outcome, gh=_no_gh, **packageable.kwargs)
    assert result.state == "MERGE_FAILED"
    assert "conflicts with main" in result.note
    row = _state(packageable.ledger, task_id)
    assert row["added"] is None and row["removed"] is None
    queued = _queue_json_row(packageable.out_dir, "SA-0005")
    assert (queued["added"], queued["removed"]) == (0, 0)


def test_a_green_cell_becomes_a_branch_a_draft_pr_and_a_queue_line(packageable):
    """§5.7 end to end, with the remote a bare repo and `gh` injected."""
    seen = []

    def fake_gh(argv):
        seen.append(argv)
        return sp.CompletedProcess(argv, 0, stdout="https://github.com/o/r/pull/1\n")

    result = package(packageable.outcome, gh=fake_gh, **packageable.kwargs)

    assert result.state == "READY_FOR_REVIEW"
    assert result.pr_url == "https://github.com/o/r/pull/1"
    pushed = remote_sha(
        str(packageable.remote), "saffron/SA-0005", cwd=packageable.work
    )
    assert pushed == result.pushed_sha
    assert "--draft" in seen[0]

    row = _state(packageable.ledger, packageable.task_id)
    assert (row["state"], row["pushed_sha"], row["pr_url"]) == (
        "READY_FOR_REVIEW",
        pushed,
        "https://github.com/o/r/pull/1",
    )
    # The counts are measured, not zero: the PR header and the queue line are
    # the two artifacts this phase exists to produce.
    assert (result.added, result.removed) == (2, 1)
    body = (packageable.outcome.task_dir / "pr_body.md").read_text()
    index = (packageable.out_dir / "index.html").read_text()
    assert "+2/−1" in body and "+2/−1" in index
    assert "SA-0005" in index


def test_the_pull_request_body_names_the_engine_the_task_recorded(packageable):
    """`package()` reads the task's own engine from the ledger, through
    `Ledger.task_engine_commit`, and hands it to `render_pr_body`. It never
    asks `saffron.engine.engine_commit()` itself, which would answer about
    PACKAGE's own process rather than the cell that was judged."""
    engine = "d" * 40 + "-dirty"
    packageable.ledger.record_engine(packageable.task_id, engine)

    def fake_gh(argv):
        return sp.CompletedProcess(argv, 0, stdout="https://github.com/o/r/pull/1\n")

    result = package(packageable.outcome, gh=fake_gh, **packageable.kwargs)

    assert result.state == "READY_FOR_REVIEW"
    body = (packageable.outcome.task_dir / "pr_body.md").read_text()
    assert f"- engine `{engine}`" in body


def test_the_pull_request_url_is_logged_as_an_event(packageable):
    """The pull-request line reaches the log, not only the terminal — the one
    an unattended morning most needs about a task that reached PACKAGE. Every
    keyword is read out of `packageable.kwargs` explicitly, rather than
    spreading a merged dict, so the fixture's own `emit=lambda _: None` is
    overridden by this test's own logging one and nothing else."""
    from saffron.events import EventLog, PhaseStart, describe, read_log

    task_dir = packageable.outcome.task_dir
    log = EventLog(task_dir)
    seen: list = []

    def emit(event):
        seen.append(event)
        log.append(event)

    kwargs = packageable.kwargs
    result = package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/9\n"),
        spec=kwargs["spec"],
        repo=kwargs["repo"],
        mirror=kwargs["mirror"],
        image=kwargs["image"],
        ledger=kwargs["ledger"],
        out_dir=kwargs["out_dir"],
        token=kwargs["token"],
        emit=emit,
    )

    assert result.state == "READY_FOR_REVIEW"
    assert result.pr_url == "https://x/pull/9"
    # Reached the in-memory fan-out this call was actually handed...
    assert any(
        isinstance(event, PhaseStart) and event.detail == result.pr_url
        for event in seen
    )
    # ...and, read back from disk, the durable log too — not merely printed.
    logged = read_log(task_dir)
    packaged = [
        event
        for event in logged
        if isinstance(event, PhaseStart) and event.detail == result.pr_url
    ]
    # `describe` renders `label` and never reads `phase`. Asserting only the
    # latter left every PACKAGE line free to print under another label with the
    # suite green — measured, 1163 passed with `label="REVIEW"`.
    assert [describe(event) for event in packaged] == [f"PACKAGE: {result.pr_url}"]
    assert packaged[0].phase == "PACKAGE"


def test_packages_own_logs_redact_the_token_they_were_handed(monkeypatch, packageable):
    """`package()` and `push_unpackaged_work()` each build their default log
    with the token they were handed, never the environment's own
    `CLAUDE_CODE_OAUTH_TOKEN`."""
    from saffron.credentials import OWN_TOKEN_DESCRIPTION
    from saffron.events import Agent, read_log

    created: list = []

    class _Recording(package_phase.EventLog):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            created.append(self)

    monkeypatch.setattr(package_phase, "EventLog", _Recording)

    token1 = "a1token" + "Z" * 10
    token2 = "b2token" + "Y" * 10
    token3 = "c3token" + "X" * 10

    def _gh(argv):
        return sp.CompletedProcess(argv, 0, stdout="https://x/pull/1\n")

    kwargs = packageable.kwargs
    package(
        packageable.outcome,
        gh=_gh,
        spec=kwargs["spec"],
        repo=kwargs["repo"],
        mirror=kwargs["mirror"],
        image=kwargs["image"],
        ledger=kwargs["ledger"],
        out_dir=kwargs["out_dir"],
        token=token1,
    )
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", token3)
    package(
        packageable.outcome,
        gh=_gh,
        spec=kwargs["spec"],
        repo=kwargs["repo"],
        mirror=kwargs["mirror"],
        image=kwargs["image"],
        ledger=kwargs["ledger"],
        out_dir=kwargs["out_dir"],
        token=None,
    )
    uk = packageable.unpackaged_kwargs
    package_phase.push_unpackaged_work(
        packageable.outcome,
        spec=uk["spec"],
        repo=uk["repo"],
        mirror=uk["mirror"],
        out_dir=uk["out_dir"],
        repo_id=uk["repo_id"],
        ledger=uk["ledger"],
        token=token2,
    )
    package_phase.push_unpackaged_work(
        packageable.outcome,
        spec=uk["spec"],
        repo=uk["repo"],
        mirror=uk["mirror"],
        out_dir=uk["out_dir"],
        repo_id=uk["repo_id"],
        ledger=uk["ledger"],
        token=None,
    )

    assert len(created) == 4
    texts = [f"holds {token1}", f"holds {token3}", f"holds {token2}", f"holds {token3}"]
    for log, text in zip(created, texts, strict=True):
        log.append(Agent(timestamp=0.0, spec_id="SA-0005", raw=False, detail=text))

    agent_events = [
        e for e in read_log(packageable.outcome.task_dir) if isinstance(e, Agent)
    ]
    assert len(agent_events) == 4

    assert token1 not in agent_events[0].detail
    assert agent_events[0].redacted == (OWN_TOKEN_DESCRIPTION,)

    assert token3 in agent_events[1].detail
    assert agent_events[1].redacted == ()

    assert token2 not in agent_events[2].detail
    assert agent_events[2].redacted == (OWN_TOKEN_DESCRIPTION,)

    assert token3 in agent_events[3].detail
    assert agent_events[3].redacted == ()


def test_a_worktree_that_will_not_go_away_is_said_and_not_raised(
    monkeypatch, packageable
):
    """The cleanup line was the last of the seven with no witness but the
    census, and the census cannot tell a demotion from a deletion. Two
    properties at once: the sentence reaches `emit`, and a cleanup that fails
    never replaces the outcome — swallowing the `GitError` is what keeps a
    packaged pull request from surfacing as exit 2 (infrastructure)."""
    stuck = GitError("worktree is locked")
    monkeypatch.setattr(
        "saffron.repos.mirror.remove_worktree",
        lambda mirror, dest: (_ for _ in ()).throw(stuck),
    )

    result = package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/4\n"),
        **packageable.kwargs,
    )

    # The pull request stands. `finally` runs after the result is built, so a
    # raise here would discard a branch that is already pushed.
    assert result.state == "READY_FOR_REVIEW"
    assert result.pr_url == "https://x/pull/4"

    scratch = packageable.out_dir / "package" / "SA-0005"
    assert f"PACKAGE: could not remove {scratch}: {stuck}" in [
        describe(event) for event in packageable.events
    ]


def _write_aliases(tree) -> frozenset[str]:
    """Names this module binds to a stream writer, so a call through one is
    read as the write it is. Round 2's census matched the *name* `print` and
    the attribute `.write`; `_say = print` at module scope is neither, and
    reverted three sites with 1166 tests, ruff and `ty` green. Attribute
    aliases are recognised only when rooted at `sys` or `os`, so an ordinary
    `stderr = done.stderr` (`package.py`) does not become a suspect."""
    import ast

    def rooted_at_a_stream_module(value) -> bool:
        if not isinstance(value, ast.Attribute):
            return False
        if value.attr not in {"write", "writelines", "stdout", "stderr", "print"}:
            return False
        while isinstance(value, ast.Attribute):
            value = value.value
        return isinstance(value, ast.Name) and value.id in {"sys", "os"}

    bound: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            aliased = (
                isinstance(node.value, ast.Name) and node.value.id == "print"
            ) or rooted_at_a_stream_module(node.value)
            if aliased:
                bound.update(
                    target.id for target in node.targets if isinstance(target, ast.Name)
                )
        elif isinstance(node, ast.ImportFrom):
            bound.update(
                alias.asname or alias.name
                for alias in node.names
                if alias.name == "print"
            )
    return frozenset(bound)


def _stream_writes(scope, *, allow: frozenset[str], aliases=frozenset()) -> list[int]:
    """Lines under `scope` that write to a stream, skipping those an allowed
    function or any lambda encloses. Policed by *mechanism and location*, not
    by source text: round 1 asserted an exact list of `print(...)` source
    segments, and five sites moved to `sys.stdout.write` under it with 1165
    tests, ruff and `ty` all green — while a reformat of a line it was not
    policing failed it. A lambda is shielded because an `emit` default that
    prints is what a caller passing none asked for."""
    import ast

    def writes(call: ast.Call) -> bool:
        func = call.func
        if isinstance(func, ast.Name):
            return func.id == "print" or func.id in aliases
        # `sys.stdout.write`, `sys.stderr.writelines`, `os.write`. `package.py`
        # writes files through `Path.write_text`, never a bare `.write`.
        return isinstance(func, ast.Attribute) and func.attr in {
            "write",
            "writelines",
            "print",
        }

    found: list[int] = []

    def walk(node, shielded: bool) -> None:
        for child in ast.iter_child_nodes(node):
            inside = (
                shielded
                or isinstance(child, ast.Lambda)
                or (isinstance(child, ast.FunctionDef) and child.name in allow)
            )
            if not inside and isinstance(child, ast.Call) and writes(child):
                found.append(child.lineno)
            walk(child, inside)

    walk(scope, False)
    return found


def test_package_writes_to_a_stream_only_inside_an_emit():
    """The five sites nobody witnesses behaviourally — ParentGone, conflict,
    new-failures, LeaseRejected, the cleanup failure — plus the second
    `unstacked:` site in the stacking resolver, which no test drives at all
    (it moved to `saffron/task.py` with `run_task`; this assertion followed the
    function, not the file). Reinstating the
    defect on all six, line for line, left 1165 tests green under round 1's
    census because it recognised only the literal name `print`."""
    import ast

    from saffron import task as task_module
    from saffron.phases import package as package_module

    # A print one function out from an `emit` is seen, so the scan is not blind.
    snippet = ast.parse('def emit():\n    pass\ndef other():\n    print("x")\n')
    assert _stream_writes(snippet, allow=frozenset({"emit"})) == [4]

    package_tree = ast.parse(Path(package_module.__file__).read_text())
    # `emit` names `package`'s logging default and `reverify`'s printing one.
    # The name shields each, as the lambda rule shields a one-line default.
    assert (
        _stream_writes(
            package_tree,
            allow=frozenset({"emit"}),
            aliases=_write_aliases(package_tree),
        )
        == []
    ), (
        "package.py writes to a stream outside `emit`: a PACKAGE line reaches "
        "the terminal and not `events.jsonl`. Emit a `PhaseStart` through "
        "`_emit_package` instead. A legitimate *file* write goes through "
        "`Path.write_text`, which this does not see."
    )

    # Only the resolver: `run_task` beside it prints the task's own result
    # lines, legitimately. The resolver's stacking lines are the two that must
    # not — it took `_resolve_stacked_on` with it when the driver moved out of
    # `cli.py`, and this assertion moved with the function, not the file.
    cli_tree = ast.parse(Path(task_module.__file__).read_text())
    resolver = next(
        node
        for node in ast.walk(cli_tree)
        if isinstance(node, ast.FunctionDef) and node.name == "_resolve_stacked_on"
    )
    assert (
        _stream_writes(resolver, allow=frozenset(), aliases=_write_aliases(cli_tree))
        == []
    ), (
        "`task._resolve_stacked_on` writes to a stream: its `unstacked:` lines "
        "must be `Preflight` events through `emit`, so a stacking decision is "
        "recoverable the morning after."
    )


def test_package_with_no_emit_still_reaches_the_durable_log(packageable):
    """`run_one_cell` defaults to a fan-out that logs; `package()` shipped
    defaulting to one that only prints, which is this spec's own defect wearing
    a default argument. Today `cli.py` is the only production caller and always
    passes `emit`, so nothing was broken — this is what stops the second caller
    from reintroducing it silently."""
    from saffron.events import PhaseStart, read_log

    kwargs = {k: v for k, v in packageable.kwargs.items() if k != "emit"}
    result = package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/7\n"),
        **kwargs,
    )

    assert result.state == "READY_FOR_REVIEW"
    assert [
        describe(event)
        for event in read_log(packageable.outcome.task_dir)
        if isinstance(event, PhaseStart) and event.detail == result.pr_url
    ] == [f"PACKAGE: {result.pr_url}"]


def test_the_refusal_to_push_is_emitted_and_the_log_never_learns_the_leak(packageable):
    """The refusal is the line an unattended morning most needs after the
    pull-request URL, and it was the least witnessed: demoting it to `print`
    passed 1163 tests. The leak assertion is a standing guard, not a witness
    for this diff — `_scan` returns `f"{path}: {what}"` and never the value,
    and `_finish` already writes that same string into `index.html` — but this
    seam gives the scan's output a second destination on disk, and a guard is
    cheap where an undeletable secret is the failure."""
    from saffron.events import EventLog, PhaseStart, describe, read_log

    work = packageable.work
    git(work, "checkout", "-q", "cell")
    (work / "config.py").write_text(f'ANTHROPIC_API_KEY = "{FAKE_KEY}"\n')
    git(work, "add", "-A")
    git(work, "commit", "-qm", "the agent hardcoded a key")
    patch = packageable.outcome.task_dir / "patch.diff"
    patch.write_text(git(work, "diff", *DIFF_FLAGS, f"{packageable.base}..HEAD") + "\n")
    git(work, "checkout", "-q", "main")

    task_dir = packageable.outcome.task_dir
    log = EventLog(task_dir)
    kwargs = packageable.kwargs
    result = package(
        packageable.outcome,
        gh=_no_gh,
        spec=kwargs["spec"],
        repo=kwargs["repo"],
        mirror=kwargs["mirror"],
        image=kwargs["image"],
        ledger=kwargs["ledger"],
        out_dir=kwargs["out_dir"],
        token=kwargs["token"],
        emit=log.append,
    )

    assert result.state == "MERGE_FAILED"
    refusals = [
        describe(event)
        for event in read_log(task_dir)
        if isinstance(event, PhaseStart) and "refusing to push" in event.detail
    ]
    assert len(refusals) == 1
    assert refusals[0].startswith("PACKAGE: refusing to push — ")
    assert FAKE_KEY not in (task_dir / "events.jsonl").read_text()


def test_packages_default_emitters_warn_naming_their_logs_own_path(
    packageable, monkeypatch, capsys
):
    """Handed no `emit`, `package()` and `push_unpackaged_work()` each print
    the refusal's warning, naming the `path` of the `EventLog` they built.
    Each prints once per log, on the line right after the event its
    refused write raised. A log that takes every write prints none."""
    from saffron.events import read_log
    from saffron.phases.package import push_unpackaged_work
    from saffron.repos import mirror as mirror_module

    class _OneBelow(package_phase.EventLog):
        def __init__(self, task_dir, **kwargs):
            super().__init__(Path(task_dir) / "sub", **kwargs)

    monkeypatch.setattr(package_phase, "EventLog", _OneBelow)

    task_dir = packageable.outcome.task_dir
    log_path = task_dir / "sub" / "events.jsonl"
    push_kwargs = {
        k: v for k, v in packageable.unpackaged_kwargs.items() if k != "emit"
    }
    package_kwargs = {k: v for k, v in packageable.kwargs.items() if k != "emit"}

    real_diff_stat = mirror_module.diff_stat

    def _boom_diff_stat(*_a, **_k):
        raise mirror_module.GitError("the stat broke")

    packageable.outcome.state = "EXHAUSTED"
    monkeypatch.setattr(mirror_module, "diff_stat", _boom_diff_stat)

    # A first push, into a clean log: both of its lines print, alone.
    first = push_unpackaged_work(packageable.outcome, **push_kwargs)
    assert first.pushed is True
    printed = capsys.readouterr().out.splitlines()
    assert len(printed) == 2
    assert "the stat broke" in printed[0]
    assert printed[1].startswith("PACKAGE: pushed ")
    assert [type(e).__name__ for e in read_log(log_path.parent)] == [
        "PhaseStart",
        "PhaseStart",
    ]

    # A directory where `events.jsonl` was: a second push's first line, then
    # the warning, then its second line.
    log_path.unlink()
    log_path.mkdir()
    second = push_unpackaged_work(packageable.outcome, **push_kwargs)
    assert second.pushed is True
    printed = capsys.readouterr().out.splitlines()
    assert len(printed) == 3
    assert "the stat broke" in printed[0]
    assert printed[1] == f"warning: {log_path} refused a write; events may be missing"
    assert printed[2].startswith("PACKAGE: pushed ")

    # Cleared, and `diff_stat` restored, before `package()` runs.
    log_path.rmdir()
    monkeypatch.setattr(mirror_module, "diff_stat", real_diff_stat)
    packageable.outcome.state = "READY_FOR_REVIEW"

    real_append_queue_line = package_phase.index_report.append_queue_line

    def _boom_append_queue_line(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(
        package_phase.index_report, "append_queue_line", _boom_append_queue_line
    )

    def _opens_pr(argv):
        return sp.CompletedProcess(argv, 0, stdout="https://x/pull/9\n")

    result = package(packageable.outcome, gh=_opens_pr, **package_kwargs)
    assert result.state == "READY_FOR_REVIEW"
    printed = capsys.readouterr().out.splitlines()
    assert printed == [
        "PACKAGE: https://x/pull/9",
        "PACKAGE: the READY_FOR_REVIEW row could not be written: disk full",
    ]

    # A directory where `events.jsonl` was: its first line, the warning once,
    # then its second line.
    log_path.unlink()
    log_path.mkdir()
    result = package(packageable.outcome, gh=_opens_pr, **package_kwargs)
    assert result.state == "READY_FOR_REVIEW"
    printed = capsys.readouterr().out.splitlines()
    assert printed == [
        "PACKAGE: https://x/pull/9",
        f"warning: {log_path} refused a write; events may be missing",
        "PACKAGE: the READY_FOR_REVIEW row could not be written: disk full",
    ]
    log_path.rmdir()
    log_path.touch()

    # The row write restored, and the log corrupted again: each credential
    # refusal below emits one event, printed then its warning.
    monkeypatch.setattr(
        package_phase.index_report, "append_queue_line", real_append_queue_line
    )
    log_path.unlink()
    log_path.mkdir()

    work = packageable.work
    git(work, "checkout", "-q", "cell")
    (work / "config.py").write_text(f'ANTHROPIC_API_KEY = "{FAKE_KEY}"\n')
    git(work, "add", "-A")
    git(work, "commit", "-qm", "the agent hardcoded a key")
    (task_dir / "patch.diff").write_text(
        git(work, "diff", *DIFF_FLAGS, f"{packageable.base}..HEAD") + "\n"
    )
    git(work, "checkout", "-q", "main")

    refused = package(packageable.outcome, gh=_no_gh, **package_kwargs)
    assert refused.state == "MERGE_FAILED"
    printed = capsys.readouterr().out.splitlines()
    assert len(printed) == 2
    assert printed[0].startswith("PACKAGE: refusing to push — ")
    assert printed[1] == f"warning: {log_path} refused a write; events may be missing"

    pushed_refusal = push_unpackaged_work(packageable.outcome, **push_kwargs)
    assert pushed_refusal.pushed is False
    printed = capsys.readouterr().out.splitlines()
    assert len(printed) == 2
    assert "credential in the patch" in printed[0]
    assert printed[1] == f"warning: {log_path} refused a write; events may be missing"


def test_the_bodys_diff_is_pinned_against_the_operators_gitconfig(packageable):
    """`diff.noprefix` is a global anyone may set, and it rewrites every path
    the host parses out of the diff. Without `DIFF_FLAGS`, §7's gate-gaming
    countermeasure renders an empty section and says nothing about why."""
    git(packageable.mirror, "config", "diff.noprefix", "true")
    # The fixture's committed policy declares `f.txt` — the one file this patch
    # touches — so the section has something to render.

    result = package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/1\n"),
        **packageable.kwargs,
    )

    assert result.state == "READY_FOR_REVIEW"
    body = (packageable.outcome.task_dir / "pr_body.md").read_text()
    assert "### Test files changed" in body
    assert "diff --git a/f.txt b/f.txt" in body


def test_a_branch_that_moved_is_the_tasks_failure(monkeypatch, packageable):
    """LeaseRejected only: the branch really did move, so MERGE_FAILED (1)."""
    git(
        packageable.work,
        "push",
        "-q",
        str(packageable.remote),
        "cell:refs/heads/saffron/SA-0005",
    )
    # An empty lease against a branch that exists is git's own `stale info`.
    monkeypatch.setattr("saffron.phases.package.remote_sha", lambda *a, **k: "")

    result = package(packageable.outcome, gh=_no_gh, **packageable.kwargs)

    assert result.state == "MERGE_FAILED" and result.pushed_sha == ""
    assert _state(packageable.ledger, packageable.task_id)["state"] == "MERGE_FAILED"
    # The branch moving under the task is the operator's line, so it is logged
    # and not merely printed. A push that *broke* is `error` and says nothing
    # here — the test below asserts that side.
    # The event carries git's own `stale info` output; `note` carries the short
    # form. The operator needs the former and the queue line shows the latter.
    # Matched, not counted: a later line added to this path is not this test's
    # business, but the line going missing is.
    assert [
        line
        for line in map(describe, packageable.events)
        if line.startswith("PACKAGE: the branch moved underneath us")
    ]


def test_a_push_that_broke_is_infrastructure_and_records_nothing(
    monkeypatch, packageable
):
    """An auth or transport failure is `error`, not `fail`. Recorded as
    MERGE_FAILED it would tell the operator their change conflicts with main
    when the real problem is their credentials."""

    def _broke(*_a, **_k):
        raise PackageError("Permission denied (publickey)")

    monkeypatch.setattr("saffron.phases.package.push_with_lease", _broke)

    with pytest.raises(PackageError, match="publickey"):
        package(packageable.outcome, gh=_no_gh, **packageable.kwargs)

    # Neither the state nor the queue moved: the run's own word still stands.
    assert (
        _state(packageable.ledger, packageable.task_id)["state"] == "READY_FOR_REVIEW"
    )
    assert not (packageable.out_dir / "index.html").exists()


def test_a_push_that_lands_is_recorded_even_when_gh_fails(monkeypatch, packageable):
    """A `gh` that is missing, unauthenticated or refused leaves the branch
    pushed; the ledger must still have a sha for it."""
    monkeypatch.setattr(
        "saffron.phases.package.open_draft_pr",
        lambda *a, **k: (_ for _ in ()).throw(PackageError("gh: not authenticated")),
    )

    with pytest.raises(PackageError, match="not authenticated"):
        package(packageable.outcome, gh=_no_gh, **packageable.kwargs)

    row = _state(packageable.ledger, packageable.task_id)
    assert row["pushed_sha"]


def test_a_gate_that_errored_while_re_verifying_aborts_the_package(
    monkeypatch, packageable
):
    """`reverify` raises on an errored gate. A broken gate is not a merge
    conflict, and netting it to MERGE_FAILED would charge the task for the
    toolchain (§5.4)."""
    # Move the default branch, so a red re-run would take the "after rebase" note.
    (packageable.work / "other.txt").write_text("main moved\n")
    git(packageable.work, "add", "-A")
    git(packageable.work, "commit", "-qm", "main moved")
    git(packageable.work, "push", "-q", "origin", "main")

    def _errored(**_k):
        raise PackageError("baseline suite: types errored rather than ran")

    monkeypatch.setattr("saffron.phases.package.reverify", _errored)

    with pytest.raises(PackageError, match="errored rather than ran"):
        package(packageable.outcome, gh=_no_gh, **packageable.kwargs)

    assert (
        _state(packageable.ledger, packageable.task_id)["state"] == "READY_FOR_REVIEW"
    )
    assert (
        remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=packageable.work)
        == ""
    )
    # The `finally` runs on a raise path too, not only on the conflict return.
    assert not (packageable.out_dir / "package" / "SA-0005").exists()


def test_new_failures_after_the_rebase_are_the_tasks_failure(monkeypatch, packageable):
    """The base moved and the packaged tree fails on it: MERGE_FAILED, and
    nothing reaches the remote — there is no `pushed_sha` to record."""
    (packageable.work / "other.txt").write_text("main moved\n")
    git(packageable.work, "add", "-A")
    git(packageable.work, "commit", "-qm", "main moved")
    git(packageable.work, "push", "-q", "origin", "main")

    monkeypatch.setattr(
        "saffron.phases.package.reverify",
        lambda **_k: _reverified(
            NewFailure(gate="tests", failure=Failure(file="f.py", code="E"))
        ),
    )

    result = package(packageable.outcome, gh=_no_gh, **packageable.kwargs)

    assert result.state == "MERGE_FAILED" and result.pushed_sha == ""
    assert "1 new failures after rebase" in result.note
    assert _state(packageable.ledger, packageable.task_id)["pushed_sha"] == ""
    assert (
        remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=packageable.work)
        == ""
    )
    # `note` is the queue line; this is the operator's. The count and the
    # branch it is counted against both live here and nowhere else — the
    # subtraction is against the *moved* default branch, not the base.
    assert "PACKAGE: 1 new failures against main" in [
        describe(event) for event in packageable.events
    ]


def test_packages_re_verify_names_each_new_failure_it_counts(
    monkeypatch, packageable, capsys
):
    """PACKAGE's re-verify emits its count line as at base, then one
    `PACKAGE:` line per new failure, in `comparison.new_failures` order
    (`SA-0368`). Driven with no `emit`, so the printed lines and
    `events.jsonl` both come from `describe()` alone. The base holds
    still first, then the default branch moves, and each note is
    compared whole against its own mirror commit."""
    import re

    from saffron.events import PhaseStart, describe, read_log
    from saffron.gates.baseline import NewFailure, render
    from saffron.gates.contract import Failure

    failure_a = NewFailure(
        gate="tests", failure=Failure(file="f.py", line=3, code="E1", message="boom")
    )
    failure_b = NewFailure(
        gate="lint", failure=Failure(file="", line=None, code="E2", message="missing")
    )
    monkeypatch.setattr(
        "saffron.phases.package.reverify",
        lambda **_k: _reverified(failure_a, failure_b),
    )
    expected_failure_lines = [
        f"PACKAGE:   {render(failure_a)}",
        f"PACKAGE:   {render(failure_b)}",
    ]
    kwargs = {k: v for k, v in packageable.kwargs.items() if k != "emit"}

    capsys.readouterr()
    result = package(packageable.outcome, gh=_no_gh, **kwargs)
    assert result.state == "MERGE_FAILED"
    printed = capsys.readouterr().out.splitlines()
    assert printed[-3:] == [
        "PACKAGE: 2 new failures against main",
        *expected_failure_lines,
    ]

    match = re.search(r"\(([0-9a-f]{12}) in the mirror\)", result.note)
    assert match is not None
    assert result.note == (
        f"2 new failures re-verifying the packaged commit ({match.group(1)} "
        "in the mirror) — the base did not move"
    )

    logged = [
        describe(event)
        for event in read_log(packageable.outcome.task_dir)
        if isinstance(event, PhaseStart) and event.label == "PACKAGE"
    ]
    assert logged[-3:] == [
        "PACKAGE: 2 new failures against main",
        *expected_failure_lines,
    ]

    (packageable.work / "other.txt").write_text("main moved\n")
    git(packageable.work, "add", "-A")
    git(packageable.work, "commit", "-qm", "main moved")
    git(packageable.work, "push", "-q", "origin", "main")

    capsys.readouterr()
    result2 = package(packageable.outcome, gh=_no_gh, **kwargs)
    assert result2.state == "MERGE_FAILED"
    printed2 = capsys.readouterr().out.splitlines()
    assert printed2[-3:] == [
        "PACKAGE: 2 new failures against main",
        *expected_failure_lines,
    ]

    match2 = re.search(r"\(([0-9a-f]{12}) in the mirror\)", result2.note)
    assert match2 is not None
    assert (
        result2.note == f"2 new failures after rebase ({match2.group(1)} in the mirror)"
    )


def _no_gh(argv):
    raise AssertionError("gh must not be reached")


def test_the_squash_commits_with_no_git_identity_anywhere(tmp_path, monkeypatch):
    """A --mirror clone inherits no identity, so an unattended batch on a fresh
    host would fail every package after doing all the work. Proven with every
    config file git could read pointed at nothing."""
    empty = tmp_path / "empty-home"
    empty.mkdir()
    monkeypatch.setenv("HOME", str(empty))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(empty))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")

    repo = tmp_path / "no-identity"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "f.txt").write_text("x\n")
    git(repo, "add", "-A")
    # Even the seed commit has to bring its own; nothing is written to config.
    git(repo, "-c", "user.email=s@x", "-c", "user.name=S", "commit", "-qm", "base")
    base = git(repo, "rev-parse", "HEAD")
    (repo / "f.txt").write_text("y\n")
    git(repo, "add", "-A")

    sha = commit_squash(
        repo,
        spec_id="SA-0005",
        title="package a green cell",
        base_sha=base,
        cell_head=None,
        attempts=1,
        spent_usd=1.0,
        agent_subjects=[],
    )

    # The cell commits as this identity too (`worktree.prepare_worktree`), so
    # host-side and cell-side agree on who Saffron is.
    assert (
        git(repo, "log", "-1", "--format=%an <%ae>", sha)
        == "Saffron <saffron@localhost>"
    )
    # Still unset: the identity was passed, never written down.
    assert (
        subprocess.run(
            ["git", "-C", str(repo), "config", "--get", "user.email"],
            capture_output=True,
            text=True,
            check=False,
        ).returncode
        == 1
    )


# Obviously fake, and never a real token: the shape is what the scan matches.
FAKE_KEY = "sk-ant-api03-" + "0123456789abcdef" * 2


def test_a_credential_in_the_patch_is_refused_before_anything_is_pushed(packageable):
    """The one guard between a model-authored patch and a secret on a public
    remote, where it is effectively undeletable. Every other e2e test passes
    `token=None` over a clean patch, so without this the block could be deleted
    and the suite would stay green."""
    work = packageable.work
    git(work, "checkout", "-q", "cell")
    (work / "config.py").write_text(f'ANTHROPIC_API_KEY = "{FAKE_KEY}"\n')
    git(work, "add", "-A")
    git(work, "commit", "-qm", "the agent hardcoded a key")
    patch = packageable.outcome.task_dir / "patch.diff"
    patch.write_text(git(work, "diff", *DIFF_FLAGS, f"{packageable.base}..HEAD") + "\n")
    git(work, "checkout", "-q", "main")

    result = package(packageable.outcome, gh=_no_gh, **packageable.kwargs)

    assert result.state == "MERGE_FAILED"
    assert "credential in the patch" in result.note
    assert "config.py" in result.note  # it says where, so it can be fixed
    # Load-bearing: the refusal is worth nothing if the push happened first.
    assert remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=work) == ""

    # Naming a leak must never reprint it — not in the note, the ledger, or the
    # rendered queue.
    row = _state(packageable.ledger, packageable.task_id)
    assert row["state"] == "MERGE_FAILED"
    artifacts = [
        result.note,
        str(dict(row)),
        (packageable.out_dir / "index.html").read_text(),
        (packageable.out_dir / "queue.json").read_text(),
    ]
    assert not any(FAKE_KEY in text for text in artifacts)


def test_a_failed_queue_row_in_finish_is_said_and_its_result_still_returns(
    packageable, monkeypatch
):
    """`_finish` hands an `Exception` raised while it writes its queue line
    to its new keyword-only `say`. It still returns its result. This is
    reached here on a pull request `package()` opened and on a credential
    refusal. `ledger.set_task_package`, the write before it, stays
    unguarded, so a raise there, and a `KeyboardInterrupt`, both still leave
    `package()` (`SA-0423`)."""
    from saffron.cell.runtime import CellRuntimeError
    from saffron.report import index as index_report

    class _Unlisted(Exception):
        pass

    real_append = index_report.append_queue_line
    real_header = index_report.accept_rate_header

    def _reset_write() -> None:
        monkeypatch.setattr(index_report, "append_queue_line", real_append)
        monkeypatch.setattr(index_report, "accept_rate_header", real_header)

    def _lines() -> list[str]:
        return [line for e in packageable.events if (line := describe(e))]

    # 1) `append_queue_line` raises `OSError`, and `gh` opens a pull request.
    def _raiser_os_error(*_a, **_k):
        raise OSError("disk fell over")

    def fake_gh(argv):
        return sp.CompletedProcess(argv, 0, stdout="https://github.com/o/r/pull/1\n")

    monkeypatch.setattr(index_report, "append_queue_line", _raiser_os_error)
    packageable.events.clear()
    result1 = package(packageable.outcome, gh=fake_gh, **packageable.kwargs)

    assert result1.state == "READY_FOR_REVIEW"
    assert result1.pr_url == "https://github.com/o/r/pull/1"
    row1 = _state(packageable.ledger, packageable.task_id)
    assert row1["state"] == "READY_FOR_REVIEW"
    assert row1["pr_url"] == "https://github.com/o/r/pull/1"
    assert any(
        "READY_FOR_REVIEW" in line and "disk fell over" in line for line in _lines()
    )
    _reset_write()

    # A credential in the patch reaches `_finish` as `MERGE_FAILED`, before
    # any push, so it is safe to reuse across every call below.
    work = packageable.work
    git(work, "checkout", "-q", "cell")
    (work / "config.py").write_text(f'ANTHROPIC_API_KEY = "{FAKE_KEY}"\n')
    git(work, "add", "-A")
    git(work, "commit", "-qm", "the agent hardcoded a key")
    patch = packageable.outcome.task_dir / "patch.diff"
    patch.write_text(git(work, "diff", *DIFF_FLAGS, f"{packageable.base}..HEAD") + "\n")
    git(work, "checkout", "-q", "main")

    value_error = ValueError("the store is corrupt")
    operational_error = sqlite3.OperationalError("database is locked")
    runtime_error = CellRuntimeError("the queue store is locked")
    unlisted_error = _Unlisted("an exception nobody declared")

    def _raiser(exc):
        def _raise(*_a, **_k):
            raise exc

        return _raise

    for label, patcher, exc in [
        (
            "append_queue_line",
            lambda e: monkeypatch.setattr(
                index_report, "append_queue_line", _raiser(e)
            ),
            value_error,
        ),
        (
            "accept_rate_header",
            lambda e: monkeypatch.setattr(
                index_report, "accept_rate_header", _raiser(e)
            ),
            operational_error,
        ),
        (
            "append_queue_line",
            lambda e: monkeypatch.setattr(
                index_report, "append_queue_line", _raiser(e)
            ),
            runtime_error,
        ),
        (
            "append_queue_line",
            lambda e: monkeypatch.setattr(
                index_report, "append_queue_line", _raiser(e)
            ),
            unlisted_error,
        ),
    ]:
        packageable.ledger.set_task_state(packageable.task_id, "READY_FOR_REVIEW")
        packageable.events.clear()
        patcher(exc)
        result = package(packageable.outcome, gh=_no_gh, **packageable.kwargs)

        assert result.state == "MERGE_FAILED", label
        row = _state(packageable.ledger, packageable.task_id)
        assert row["state"] == "MERGE_FAILED", label
        assert any("MERGE_FAILED" in line and str(exc) in line for line in _lines()), (
            label,
            _lines(),
        )
        _reset_write()

    # A `KeyboardInterrupt` subclass from `append_queue_line` still leaves
    # `package()`, unmarked by this guard.
    class _Stop(KeyboardInterrupt):
        pass

    interrupt = _Stop("operator pressed Ctrl-C")

    def _raiser_interrupt(*_a, **_k):
        raise interrupt

    packageable.ledger.set_task_state(packageable.task_id, "READY_FOR_REVIEW")
    monkeypatch.setattr(index_report, "append_queue_line", _raiser_interrupt)
    with pytest.raises(_Stop) as excinfo_interrupt:
        package(packageable.outcome, gh=_no_gh, **packageable.kwargs)
    assert excinfo_interrupt.value is interrupt
    _reset_write()

    # Last: `set_task_package` itself raises, ahead of the guarded write,
    # and that same object leaves `package()`.
    ledger_error = _Unlisted("the ledger write broke")

    def _set_task_package_raises(*_a, **_k):
        raise ledger_error

    packageable.ledger.set_task_state(packageable.task_id, "READY_FOR_REVIEW")
    monkeypatch.setattr(
        packageable.ledger, "set_task_package", _set_task_package_raises
    )
    with pytest.raises(_Unlisted) as excinfo_ledger:
        package(packageable.outcome, gh=_no_gh, **packageable.kwargs)
    assert excinfo_ledger.value is ledger_error


def test_an_empty_diff_is_named_rather_than_a_traceback(packageable):
    """An agent that committed nothing exports neither file (§5.7). Reading
    `patch.json` first turned the named outcome into a FileNotFoundError."""
    (packageable.outcome.task_dir / "patch.diff").unlink()
    (packageable.outcome.task_dir / "patch.json").unlink()

    with pytest.raises(PackageError, match="nothing to package"):
        package(packageable.outcome, gh=_no_gh, **packageable.kwargs)


def test_a_credential_in_an_agent_commit_subject_is_refused(packageable):
    """The third channel: `commit_squash` renders the agent's own subjects into
    the squashed body, and no PR-body section shows them — so neither the patch
    scan nor the body scan sees one."""
    packageable.outcome.agent_subjects = [f"fix: use {FAKE_KEY}"]

    result = package(packageable.outcome, gh=_no_gh, **packageable.kwargs)

    assert result.state == "MERGE_FAILED"
    assert "credential in the commit subjects" in result.note
    assert (
        remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=packageable.work)
        == ""
    )
    assert not any(
        FAKE_KEY in text
        for text in (
            result.note,
            str(dict(_state(packageable.ledger, packageable.task_id))),
            (packageable.out_dir / "index.html").read_text(),
        )
    )


def test_a_credential_in_a_finding_is_refused_before_anything_is_pushed(packageable):
    """The body is the cell's second channel to the remote: a claim, a rebuttal
    argument and a verdict reason all reach GitHub without ever being in the
    diff, and the diff is all `find_credentials` used to see."""
    packageable.outcome.reviews = [
        LensReview(
            lens="correctness",
            findings=[
                Finding(
                    lens="correctness",
                    severity="concern",
                    file="f.txt",
                    line=3,
                    claim=f"the key {FAKE_KEY} is hardcoded here",
                    anchored=True,
                )
            ],
        )
    ]

    result = package(packageable.outcome, gh=_no_gh, **packageable.kwargs)

    assert result.state == "MERGE_FAILED"
    assert "credential in the body" in result.note
    # The same refusal, so the push never happened.
    assert (
        remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=packageable.work)
        == ""
    )
    assert not any(
        FAKE_KEY in text
        for text in (
            result.note,
            str(dict(_state(packageable.ledger, packageable.task_id))),
            (packageable.out_dir / "index.html").read_text(),
        )
    )


def test_the_packaged_body_carries_the_implementers_notes(packageable):
    """`render_pr_body` accepts `notes` and renders it correctly, and every
    unit test of the renderer proves exactly that — against the renderer,
    directly. None of them proves the one production call site, here in
    `package()`, actually passes what `outcome.notes` holds: before this, the
    parameter fell back to its default `""` for every real task, so a task
    that recorded a finding and one that had nothing to say produced
    byte-identical bodies (`SA-0063`'s own pull request among them)."""
    packageable.outcome.notes = (
        "I found a stray debug print left in f.txt while working on this; "
        "touches did not cover the rest of the file, so I left it as-is."
    )

    package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/1\n"),
        **packageable.kwargs,
    )

    body = (packageable.outcome.task_dir / "pr_body.md").read_text()
    assert "### Notes from the implementer" in body
    assert "stray debug print left in f.txt" in body


def test_the_packaged_body_names_each_criterion_whose_wrong_versions_no_edit_reached(
    packageable,
):
    """`render_pr_body`'s `Not covered` section names the witness of each
    wrong-version entry whose session never answered the schema. This runs
    through `package()`'s own call site, never the renderer directly, the
    same property the notes witness above proves for `notes`. It names no
    answered criterion, and quotes no entry's error."""
    packageable.outcome.wrong_versions = [
        {
            "witness": "t.py::answered",
            "claim": "answered is true",
            "cost_usd": 0.1,
            "error": None,
            "versions": [{"version": "v1", "edit": None, "reason": "no edit here"}],
        },
        {
            "witness": "t.py::cut",
            "claim": "cut is true",
            "cost_usd": 0.4,
            "error": "cut off MARKER-ONE",
            "versions": [{"version": "v1", "edit": None, "reason": ""}],
        },
        {
            "witness": "t.py::garbled[a|b]",
            "claim": "garbled is true",
            "cost_usd": 0.2,
            "error": "not the schema, even after a re-prompt: MARKER-TWO",
            "versions": [{"version": "v1", "edit": None, "reason": ""}],
        },
    ]

    package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/1\n"),
        **packageable.kwargs,
    )

    body = (packageable.outcome.task_dir / "pr_body.md").read_text()
    section = body.split("## Not covered")[1].split("## ")[0]
    assert "t.py::cut" in section
    assert "`t.py::garbled[a\\|b]`" in section
    assert "t.py::answered" not in body
    assert "MARKER" not in body


def test_a_credential_in_the_notes_refuses_the_package(packageable):
    """The notes are a new way into the channel `find_credentials_in_text`
    already scans over the *rendered* body — a credential the implementer
    writes into its notes never appears in the diff, so the patch scan alone
    would miss it, and that is exactly why the scan runs after rendering
    rather than over the parts (§5.7). This proves the notes path is actually
    inside that scan, not merely that the scan exists for other channels."""
    packageable.outcome.notes = f"left a working example key {FAKE_KEY} in a comment"

    result = package(packageable.outcome, gh=_no_gh, **packageable.kwargs)

    assert result.state == "MERGE_FAILED"
    assert "credential in the body" in result.note
    # The same refusal, so the push never happened.
    assert (
        remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=packageable.work)
        == ""
    )
    assert not any(
        FAKE_KEY in text
        for text in (
            result.note,
            str(dict(_state(packageable.ledger, packageable.task_id))),
            (packageable.out_dir / "index.html").read_text(),
        )
    )


def test_an_added_line_that_starts_with_a_plus_is_still_scanned():
    """`+++` is a file header only outside a hunk. An added `++counter` reaches
    the scanner as `+++counter`, and a patch quoted in a test fixture makes
    every line it carries one — recognising the prefix alone hid all of them
    from §5.7's refusal, which is the only thing keeping the cell's token off
    the real remote."""
    token = "sk-ant-oat01-EXAMPLE-NOT-REAL-0000"
    patch = (
        "diff --git a/tests/fixtures.py b/tests/fixtures.py\n"
        "--- a/tests/fixtures.py\n"
        "+++ b/tests/fixtures.py\n"
        "@@ -1,1 +1,3 @@\n"
        " PATCH = '''\n"
        # Three `+`: the added-line marker, and content that is itself a
        # patch line. `+++counter` is the added line `++counter`.
        f'+++TOKEN = "{token}"\n'
        "+++counter\n"
    )
    found = find_credentials(patch, token=token)
    assert found
    assert token not in " ".join(found)
    assert "tests/fixtures.py" in " ".join(found)


def test_an_added_line_shaped_like_a_header_does_not_re_point_the_path():
    """An added `++ b/decoy.py` renders as `+++ b/decoy.py`. Read as a header it
    renamed the file every later hit was attributed to."""
    patch = (
        "diff --git a/real.py b/real.py\n"
        "+++ b/real.py\n"
        "@@ -1,1 +1,2 @@\n"
        # The added line `++ b/decoy.py`, not a file header.
        "+++ b/decoy.py\n"
        "+key = 'AKIAAAAAAAAAAAAAAAAA'\n"
    )
    found = find_credentials(patch, token=None)
    assert found and "real.py" in " ".join(found)
    assert "decoy.py" not in " ".join(found)


# Every character `str.splitlines()` breaks on and git does not. Any one of
# them inside an added line shatters it, and the fragment carrying the secret
# loses its `+` — dropping out of the scan that is the last check before a
# cell-authored patch reaches a real remote.
_NOT_A_LINE_TERMINATOR = [
    pytest.param("\x0b", id="VT"),
    pytest.param("\x0c", id="FF"),
    pytest.param("\x1c", id="FS"),
    pytest.param("\x1d", id="GS"),
    pytest.param("\x1e", id="RS"),
    pytest.param("\x85", id="NEL"),
    pytest.param("\u2028", id="LS"),
    pytest.param("\u2029", id="PS"),
    pytest.param("\r", id="CR"),
]


@pytest.mark.parametrize("separator", _NOT_A_LINE_TERMINATOR)
def test_a_byte_inside_an_added_line_cannot_hide_the_token_from_the_patch_scan(
    separator,
):
    """Measured: with `splitlines()` every one of these returned `leaked=[]`
    for a patch that pushes the cell's own OAuth token."""
    token = "sk-ant-oat01-EXAMPLE-NOT-REAL-0000"
    patch = (
        "diff --git a/cfg.py b/cfg.py\n"
        "--- a/cfg.py\n"
        "+++ b/cfg.py\n"
        "@@ -1,1 +1,2 @@\n"
        f'+TOKEN = "{separator}{token}"\n'
    )
    found = find_credentials(patch, token=token)
    assert found
    assert token not in " ".join(found)
    assert "cfg.py" in " ".join(found)


@pytest.mark.parametrize("separator", _NOT_A_LINE_TERMINATOR)
def test_prose_is_split_the_way_git_wrote_it_so_the_token_stays_whole(separator):
    """A claim, a rebuttal and a verdict reason are cell-authored, and the PR
    body carries them to the remote.

    The shaped-credential regexes cannot match across a separator either way,
    so the difference here is narrower than `_added_lines`': the literal-token
    check is a *substring* test, and a splitter that shatters the line first
    hands it two halves of the one secret the host knows is in the cell.
    """
    token = f"sk-ant-oat01-EXAMPLE{separator}NOT-REAL-0000"
    text = f"I set the header to {token} and it worked."
    found = find_credentials_in_text(text, token=token, where="claim")
    assert found == ["claim: the cell's own CLAUDE_CODE_OAUTH_TOKEN"]


def test_a_branch_that_cannot_be_created_is_infrastructure(packageable):
    """The one git call here that went unchecked. A `refs/heads/saffron` blocks
    the `saffron/SA-0005` path; unchecked, the squash lands on a detached HEAD
    that no `refs/heads/*` reaches — and `reverify`'s fetch cannot check out."""
    git(packageable.mirror, "branch", "saffron", "main")

    with pytest.raises(PackageError, match="cannot create saffron/SA-0005"):
        package(packageable.outcome, gh=_no_gh, **packageable.kwargs)

    assert (
        remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=packageable.work)
        == ""
    )


def test_a_re_verified_body_shows_the_gates_that_re_ran(monkeypatch, packageable):
    """`_verification` says the gates ran on the packaged commit, so the table
    below it must be that run — not the cell's results at `base_sha`."""
    (packageable.work / "other.txt").write_text("main moved\n")
    git(packageable.work, "add", "-A")
    git(packageable.work, "commit", "-qm", "main moved")
    git(packageable.work, "push", "-q", "origin", "main")

    packageable.outcome.gates = [
        GateResult(
            gate="tests", status="pass", tool="pytest 1.0", summary="ran at base"
        )
    ]
    repackaged = GateResult(
        gate="tests", status="pass", tool="pytest 9.9.9", summary="ran on the package"
    )
    monkeypatch.setattr(
        "saffron.phases.package.reverify",
        lambda **_k: _reverified(results=[repackaged]),
    )

    package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/1\n"),
        **packageable.kwargs,
    )

    body = (packageable.outcome.task_dir / "pr_body.md").read_text()
    assert "packaged commit" in body
    assert "ran on the package" in body
    # The cell's run at `base_sha` must not be the one shown.
    assert "ran at base" not in body


def test_the_policy_package_verifies_under_comes_from_the_default_branch(packageable):
    """The twin of the cell's rule (§5.4), which item 13 left half-closed:
    the checkout's `policy.yaml` does not govern, and PACKAGE did not reach it
    until the budget was spent. Only the committed policy names `f.txt`, so
    only the committed policy can produce the section."""
    (packageable.work / ".saffron" / "policy.yaml").write_text("gates:\n  tests: {}\n")

    result = package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/1\n"),
        **packageable.kwargs,
    )

    assert result.state == "READY_FOR_REVIEW"
    body = (packageable.out_dir / "SA-0005" / "pr_body.md").read_text()
    assert "### Test files changed" in body


def test_a_policy_fault_at_the_default_branch_head_names_it(packageable):
    """The twin of `_drive_cell`'s wrap. `load_policy` reports the path it
    read, which is a batch-tree export the operator has never opened; unnamed,
    it sends them to their own `policy.yaml`, which governs nothing."""
    work = packageable.work
    (work / ".saffron" / "policy.yaml").write_text("gates:\n  lint: {}\n")
    git(work, "commit", "-qam", "declare a gate with no executable")
    git(work, "push", "-q", "origin", "main")
    fetch_head = git(work, "rev-parse", "HEAD")

    with pytest.raises(PolicyError, match=rf"at main {fetch_head[:12]}: gate 'lint'"):
        package(
            packageable.outcome,
            gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/1\n"),
            **packageable.kwargs,
        )


def test_reverifying_under_a_changed_policy_records_the_policy_it_used(
    monkeypatch, packageable
):
    """PACKAGE rewrites `policy_sha` when re-verification runs under a
    declaration different from the one recorded — which is what happens when
    `policy.yaml`'s bytes differ between `base_sha` and `fetch_head`, not
    merely because the base moved. Left NULL rather than seeded: `packageable`'s
    `create_task` records no `policy_sha`, which is every pre-existing task and
    the exact gap backlog item 16 exists to close, and NULL must count as
    'different' just as a real prior declaration would — an implementation
    that only rewrites a non-NULL mismatch (`recorded is not None and recorded
    != policy_sha`) would leave this task's `policy_sha` NULL forever and
    still pass a test that seeded a real value first. Pushed the way
    `test_a_policy_fault_at_the_default_branch_head_names_it` is, not the
    working-copy-only tests: the checkout's policy never reaches `fetch_head`.
    `reverify` itself is faked, the way `test_a_re_verified_body_shows_the_
    gates_that_re_ran` fakes it: no cell, no container, anywhere here."""
    monkeypatch.setattr(
        "saffron.phases.package.reverify",
        lambda **_k: _reverified(
            results=[GateResult(gate="tests", status="pass", tool="t", summary="")]
        ),
    )
    work = packageable.work
    before = packageable.ledger._db.execute(
        "SELECT policy_sha FROM tasks WHERE task_id = ?", (packageable.task_id,)
    ).fetchone()
    assert before["policy_sha"] is None  # otherwise this test proves nothing

    (work / ".saffron" / "policy.yaml").write_text(
        "gates:\n  tests: {}\nintegrity:\n  test_paths:\n    - f.txt\nelevate_on: []\n"
    )
    git(work, "commit", "-qam", "widen the declaration")
    git(work, "push", "-q", "origin", "main")
    new_sha = hashlib.sha256(
        (work / ".saffron" / "policy.yaml").read_bytes()
    ).hexdigest()

    result = package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/1\n"),
        **packageable.kwargs,
    )

    assert result.state == "READY_FOR_REVIEW"
    row = packageable.ledger._db.execute(
        "SELECT policy_sha FROM tasks WHERE task_id = ?", (packageable.task_id,)
    ).fetchone()
    assert row["policy_sha"] == new_sha


def test_reverifying_under_an_unchanged_policy_issues_no_policy_write(
    monkeypatch, packageable
):
    """The no-op branch has to be built, not inherited: an unconditional
    write would satisfy "rewrites when it differs" while also firing here,
    which is wrong — only asserting on the call, never on `updated_at`
    (PACKAGE moves that column on every non-raising return anyway), can tell
    the two implementations apart. `reverify` itself is faked: no cell, no
    container, anywhere here."""
    monkeypatch.setattr(
        "saffron.phases.package.reverify",
        lambda **_k: _reverified(
            results=[GateResult(gate="tests", status="pass", tool="t", summary="")]
        ),
    )
    work = packageable.work
    policy_sha = hashlib.sha256(
        (work / ".saffron" / "policy.yaml").read_bytes()
    ).hexdigest()
    packageable.ledger._db.execute(
        "UPDATE tasks SET policy_sha = ? WHERE task_id = ?",
        (policy_sha, packageable.task_id),
    )
    packageable.ledger._db.commit()

    # The base still moves — re-verification still runs — but `policy.yaml`
    # itself is untouched, so its declaration is exactly what was recorded.
    (work / "other.txt").write_text("main moved, policy untouched\n")
    git(work, "add", "-A")
    git(work, "commit", "-qm", "main moved")
    git(work, "push", "-q", "origin", "main")

    recorded: list = []
    monkeypatch.setattr(
        Ledger, "record_policy", lambda self, *a, **k: recorded.append(a)
    )

    result = package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/1\n"),
        **packageable.kwargs,
    )

    assert result.state == "READY_FOR_REVIEW"
    assert recorded == []


def test_a_re_verified_body_marks_the_verifying_suites_advisory_gates(
    monkeypatch, packageable
):
    """The gate table is the re-run's, so its advisory marks are the re-run's
    too — computed from the packaged diff, never the cell's (§5.6). An advisory
    failure is never among the new failures, so it cannot fail the merge."""
    (packageable.work / "other.txt").write_text("main moved\n")
    git(packageable.work, "add", "-A")
    git(packageable.work, "commit", "-qm", "main moved")
    git(packageable.work, "push", "-q", "origin", "main")

    packageable.outcome.advisory_gates = []
    slow = GateResult(
        gate="perf-smoke", status="fail", tool="perf 1.0", summary="12% slower"
    )
    monkeypatch.setattr(
        "saffron.phases.package.reverify",
        lambda **_k: _reverified(results=[slow], advisory=["perf-smoke"]),
    )

    result = package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/1\n"),
        **packageable.kwargs,
    )

    assert result.state == "READY_FOR_REVIEW"
    body = (packageable.outcome.task_dir / "pr_body.md").read_text()
    assert "(advisory) 12% slower" in body


def test_a_packaged_body_names_the_verifying_suites_new_advisory_failure(
    monkeypatch, packageable
):
    """PACKAGE passes the verifying suite's own `advisory_failures` to the
    renderer, not the blocking `new_failures`, which are empty here.

    Nor does it read something off `comparison.run.results` with no
    subtraction: the body names the comparison's advisory failure and not
    the result's own message (§5.4, §5.6). `_reverified` takes no advisory
    failures, so the comparison is built here directly."""
    run_only_failure = Failure(
        file="",
        code="diff-too-large",
        message="a run-only message, not the advisory one",
    )
    size_result = GateResult(
        gate="size",
        status="fail",
        tool="size 1.0",
        summary="too big",
        failures=[run_only_failure],
    )
    advisory_failure = NewFailure(
        "size",
        Failure(
            file="", code="diff-too-large", message="1659 changed tokens | over 1300"
        ),
    )
    comparison = SuiteComparison(
        SuiteRun([size_result], "standard", frozenset({"size"})),
        new_failures=(),
        advisory_failures=(advisory_failure,),
    )
    monkeypatch.setattr("saffron.phases.package.reverify", lambda **_k: comparison)

    result = package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/1\n"),
        **packageable.kwargs,
    )

    assert result.state == "READY_FOR_REVIEW"
    body = (packageable.outcome.task_dir / "pr_body.md").read_text()
    assert "### New advisory failures" in body
    assert "### New failures" not in body
    assert "1659 changed tokens \\| over 1300" in body
    assert "a run-only message, not the advisory one" not in body
    assert body.index("### New advisory failures") < body.index("1659 changed tokens")


def test_a_blocking_failure_after_the_rebase_still_fails_the_merge(
    monkeypatch, packageable
):
    """The other half: a blocking new failure the verifying suite reports
    still stops the merge."""
    (packageable.work / "other.txt").write_text("main moved\n")
    git(packageable.work, "add", "-A")
    git(packageable.work, "commit", "-qm", "main moved")
    git(packageable.work, "push", "-q", "origin", "main")

    blocking = NewFailure(
        "tests", Failure(file="tests/test_a.py", code="failed", message="assert 1 == 2")
    )
    monkeypatch.setattr(
        "saffron.phases.package.reverify", lambda **_kwargs: _reverified(blocking)
    )

    result = package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/1\n"),
        **packageable.kwargs,
    )

    assert result.state == "MERGE_FAILED"


def test_a_re_verified_package_reports_the_tier_its_verifying_suite_ran_at(
    monkeypatch, packageable
):
    """§5.6 elevates on the diff being judged, and after a rebase that is the
    packaged diff: the body reports that tier, not the cell's."""
    (packageable.work / "other.txt").write_text("main moved\n")
    git(packageable.work, "add", "-A")
    git(packageable.work, "commit", "-qm", "main moved")
    git(packageable.work, "push", "-q", "origin", "main")

    packageable.outcome.effective_risk = "standard"
    monkeypatch.setattr(
        "saffron.phases.package.reverify", lambda **_k: _reverified(risk="elevated")
    )

    package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/1\n"),
        **packageable.kwargs,
    )

    body = (packageable.outcome.task_dir / "pr_body.md").read_text()
    assert "risk `elevated`" in body
    # On a copy: the cell's own outcome still says what the cell ran at.
    assert packageable.outcome.effective_risk == "standard"


def test_the_pr_body_reports_the_effective_tier_not_the_specs_declared_one(
    monkeypatch,
    packageable,
):
    """SA-0005 computed `effective_risk` and left the spec's own `risk` field
    for `render_pr_body` to read instead — an auto-elevated attempt then wrote
    a pull request that said `standard`. The spec here stays `standard` while
    the tier re-verification computes is `elevated`, so this only passes if
    PACKAGE reads the verifying suite's tier, never `spec.risk` — and, since
    item 118 made re-verification unconditional, `outcome.effective_risk` is
    always re-verification's answer, expressed here through the `reverify`
    seam rather than written onto the outcome directly."""
    assert packageable.kwargs["spec"].risk == "standard"
    slow = GateResult(gate="perf-smoke", status="fail", summary="12% slower")
    monkeypatch.setattr(
        "saffron.phases.package.reverify",
        lambda **_k: _reverified(
            results=[slow], risk="elevated", advisory=["perf-smoke"]
        ),
    )

    package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/1\n"),
        **packageable.kwargs,
    )

    body = (packageable.outcome.task_dir / "pr_body.md").read_text()
    assert "risk `elevated`" in body
    assert "risk `standard`" not in body
    # `render_pr_body` marks an advisory `fail` so a red row does not read as
    # a contradiction of a green pull request — only reachable if `PACKAGE`
    # also threads `advisory_gates` through, not just `effective_risk`.
    assert "(advisory) 12% slower" in body


def test_the_queue_line_carries_the_effective_tier_not_the_specs_declared_one(
    monkeypatch,
    packageable,
):
    """`index.py`'s `sort_key` puts elevated risk ahead of ordinary tasks in
    the 8am queue — but only if the row it sorts on is the tier
    re-verification computed, not the field an auto-elevated spec never set.
    `outcome.effective_risk` is always re-verification's answer now that
    item 118 made re-verification unconditional, so the elevation is
    expressed through the `reverify` seam rather than written onto the
    outcome directly."""
    assert packageable.kwargs["spec"].risk == "standard"
    monkeypatch.setattr(
        "saffron.phases.package.reverify", lambda **_k: _reverified(risk="elevated")
    )

    package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/1\n"),
        **packageable.kwargs,
    )

    rows = json.loads((packageable.out_dir / "queue.json").read_text())
    row = next(r for r in rows if r["spec_id"] == "SA-0005")
    assert row["risk"] == "elevated"


def test_the_queue_line_carries_the_sustained_blocker_count(packageable):
    """§6 level 3, on `SA-0005`'s own shape: a blocker argued and confirmed
    (finding 1) and a blocker fixed, committed and confirmed (finding 2) — the
    sustained count is 1, not 2. This asserts at `package.package`, not by
    constructing a `QueueLine` and checking the value it was handed: the
    defect this task exists to fix shipped green under exactly that shape of
    test (backlog item 18)."""
    packageable.outcome.rebut_result = rebut.RebutResult(
        state="READY_FOR_REVIEW",
        why="1 blocker(s) confirmed after the rebuttal, 1 argued",
        rebuttal=rebut.RebuttalTurn(
            rebuttals=[
                rebut.Rebuttal(
                    finding=1, action="argued", argument="the finding is wrong"
                ),
                rebut.Rebuttal(finding=2, action="fixed", argument="committed the fix"),
            ]
        ),
        verdicts=[
            rebut.LensVerdicts(
                lens="correctness",
                verdicts=[
                    rebut.Verdict(finding=1, verdict="confirmed", reason="still wrong"),
                    rebut.Verdict(
                        finding=2, verdict="confirmed", reason="the fix is real"
                    ),
                ],
            )
        ],
        moved=True,
        cost_usd=0.4,
    )

    package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/1\n"),
        **packageable.kwargs,
    )

    rows = json.loads((packageable.out_dir / "queue.json").read_text())
    row = next(r for r in rows if r["spec_id"] == "SA-0005")
    assert row["sustained"] == 1


def test_the_queue_line_carries_the_unkept_fix_count(packageable):
    """§6's other level-3 count: a blocker the implementer claimed to fix
    (finding 1, confirmed anyway, HEAD never moved) and a blocker it argued
    and lost (finding 2) — the unkept count is 1, not 2, and stays out of
    `sustained`. This asserts at `package.package`, not by constructing a
    `QueueLine` and checking the value it was handed: the defect this task
    exists to fix shipped green under exactly that shape of test
    (backlog item 18)."""
    packageable.outcome.rebut_result = rebut.RebutResult(
        state="READY_FOR_REVIEW",
        why="1 blocker(s) confirmed after the rebuttal, 1 argued "
        "(a fix was claimed for some of them and no commit was made)",
        rebuttal=rebut.RebuttalTurn(
            rebuttals=[
                rebut.Rebuttal(finding=1, action="fixed", argument="committed the fix"),
                rebut.Rebuttal(
                    finding=2, action="argued", argument="the finding is wrong"
                ),
            ]
        ),
        verdicts=[
            rebut.LensVerdicts(
                lens="correctness",
                verdicts=[
                    rebut.Verdict(finding=1, verdict="confirmed", reason="still wrong"),
                    rebut.Verdict(finding=2, verdict="confirmed", reason="unpersuaded"),
                ],
            )
        ],
        moved=False,
        cost_usd=0.4,
    )

    package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/1\n"),
        **packageable.kwargs,
    )

    rows = json.loads((packageable.out_dir / "queue.json").read_text())
    row = next(r for r in rows if r["spec_id"] == "SA-0005")
    assert row["unkept"] == 1
    assert row["sustained"] == 1


def test_the_queue_line_carries_the_unread_and_unanswered_blocker_counts(packageable):
    """Item 42: the queue line `package.package` writes carries
    `outcome.unread` and `outcome.unanswered`, never recounted from
    `rebut_result`, which this outcome carries none of."""
    packageable.outcome.unread = 2
    packageable.outcome.unanswered = 3
    assert packageable.outcome.rebut_result is None

    package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/1\n"),
        **packageable.kwargs,
    )

    rows = json.loads((packageable.out_dir / "queue.json").read_text())
    row = next(r for r in rows if r["spec_id"] == "SA-0005")
    assert row["unread"] == 2
    assert row["unanswered"] == 3


def test_reverify_is_handed_the_policy_from_the_commit_it_verifies_against(
    monkeypatch, packageable
):
    """The half the body cannot show: a checkout declaring a role the export
    does not carry made the re-verification gate *error* — infrastructure, at
    the point the task is otherwise `READY_FOR_REVIEW`."""
    (packageable.work / "other.txt").write_text("main moved\n")
    git(packageable.work, "add", "-A")
    git(packageable.work, "commit", "-qm", "main moved")
    git(packageable.work, "push", "-q", "origin", "main")
    # Uncommitted, so it reaches the export nowhere: the checkout declaring a
    # role that no commit carries is the case that errored a gate.
    (packageable.work / ".saffron" / "policy.yaml").write_text("gates:\n  lint: {}\n")

    seen = {}

    def _reverify(**kwargs):
        seen.update(kwargs)
        return _reverified()

    monkeypatch.setattr("saffron.phases.package.reverify", _reverify)

    package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/1\n"),
        **packageable.kwargs,
    )

    assert list(seen["policy"].gates) == ["tests"]
    assert seen["gates_dir"].is_dir()


def test_an_unmoved_base_still_reverifies_the_packaged_commit(monkeypatch, packageable):
    """backlog item 118: an unmoved base used to skip
    re-verification and publish the cell's own gate table — the one thing a
    cell is never trusted with (§2), since it is root on a writable rootfs and
    controls every tool its own gates would call. `packageable`'s remote never
    moves, so this proves re-verification runs anyway: the packaged commit's
    own gate table, not the cell's, must reach the pull request."""
    packageable.outcome.gates = [
        GateResult(
            gate="tests", status="pass", tool="pytest 1.0", summary="ran at base"
        )
    ]
    repackaged = GateResult(
        gate="tests", status="pass", tool="pytest 9.9.9", summary="ran on the package"
    )
    seen = {}

    def _reverify(**kwargs):
        seen.update(kwargs)
        return _reverified(results=[repackaged])

    monkeypatch.setattr("saffron.phases.package.reverify", _reverify)

    result = package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/1\n"),
        **packageable.kwargs,
    )

    assert result.state == "READY_FOR_REVIEW"
    body = (packageable.outcome.task_dir / "pr_body.md").read_text()
    assert "packaged commit" in body
    assert "ran on the package" in body
    # The commit pushed, against today's main — not the cell's own head.
    assert seen["packaged_sha"] == result.pushed_sha
    assert seen["new_base_sha"] == remote_sha(
        str(packageable.remote), "main", cwd=packageable.work
    )
    # The cell's own run at `tree_base` must never be the one shown, moved
    # base or not.
    assert "ran at base" not in body


def test_new_failures_on_an_unmoved_base_block_the_push_and_say_the_base_did_not_move(
    monkeypatch, packageable
):
    """The other half of item 118: when re-verification on an unmoved base
    finds new failures, nothing is pushed and no pull request is opened — and
    the note says the base did not move, so a reader can tell cell gate
    results that did not reproduce from a change that did not survive today's
    main."""
    blocking = NewFailure(
        "tests", Failure(file="tests/test_a.py", code="failed", message="assert 1 == 2")
    )
    monkeypatch.setattr(
        "saffron.phases.package.reverify", lambda **_kwargs: _reverified(blocking)
    )

    def never_called(argv):
        raise AssertionError("gh must not be reached when re-verification fails")

    result = package(
        packageable.outcome,
        gh=never_called,
        **packageable.kwargs,
    )

    assert result.state == "MERGE_FAILED"
    assert "did not move" in result.note
    assert result.pushed_sha == ""
    assert (
        remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=packageable.work)
        == ""
    )
    assert _state(packageable.ledger, packageable.task_id)["pushed_sha"] == ""


# --- SA-0025: package() learns an inert parent branch ----------------------


def test_omitting_the_parent_leaves_an_ordinary_package_unchanged(packageable):
    """No caller in this spec passes a parent — the default must leave
    exactly the base a reviewer saw before this spec touched `package()`."""
    seen = []

    def fake_gh(argv):
        seen.append(argv)
        return sp.CompletedProcess(argv, 0, stdout="https://github.com/o/r/pull/9\n")

    result = package(packageable.outcome, gh=fake_gh, **packageable.kwargs)

    assert result.state == "READY_FOR_REVIEW"
    argv = seen[0]
    assert argv[argv.index("--base") + 1] == "main"


@pytest.fixture
def stacked_packageable(monkeypatch, tmp_path):
    """A parent branch with its own commit and its own policy, pushed and
    never merged, and a child stacked on it whose patch is relative to the
    parent's head — never the default branch, which the parent has not yet
    reached. Re-verification runs unconditionally (item 118), so `reverify`
    is stubbed clean by default here too, overridable the same way
    `packageable`'s is."""
    monkeypatch.setattr("saffron.phases.package.github_slug", lambda _url: "o/r")
    monkeypatch.setattr("saffron.phases.package.reverify", lambda **_k: _reverified())
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))

    work = tmp_path / "work"
    work.mkdir()
    git(work, "init", "-q", "-b", "main")
    git(work, "config", "user.email", "t@example.com")
    git(work, "config", "user.name", "Test")
    (work / "f.txt").write_text("a\nb\nc\n")
    (work / ".saffron").mkdir()
    (work / ".saffron" / "policy.yaml").write_text(
        "gates: {}\nintegrity:\n  test_paths:\n    - f.txt\n"
    )
    git(work, "add", "-A")
    git(work, "commit", "-qm", "root")
    git(work, "remote", "add", "origin", str(remote))
    git(work, "push", "-q", "origin", "main")

    # The parent's own branch, pushed and never merged here. Its own policy
    # names a different test_path — a canary for criterion 7: read from
    # here by mistake, the body would name other.txt instead.
    git(work, "checkout", "-q", "-b", "saffron/SA-0020")
    (work / "f.txt").write_text("a\nb\nPARENT\n")
    (work / ".saffron" / "policy.yaml").write_text(
        "gates: {}\nintegrity:\n  test_paths:\n    - other.txt\n"
    )
    git(work, "commit", "-qam", "the parent's own work")
    tree_base = git(work, "rev-parse", "HEAD")
    git(work, "push", "-q", "origin", "saffron/SA-0020")

    # The child, stacked on the parent: its patch carries only its own line.
    git(work, "checkout", "-q", "-b", "cell")
    (work / "f.txt").write_text("a\nb\nPARENT\nCHILD\n")
    git(work, "commit", "-qam", "the agent's work")
    patch_text = git(work, "diff", *DIFF_FLAGS, f"{tree_base}..HEAD") + "\n"
    git(work, "checkout", "-q", "main")

    mirror = tmp_path / "m.git"
    git(tmp_path, "clone", "-q", "--mirror", str(work), str(mirror))
    git(mirror, "config", "user.email", "t@example.com")
    git(mirror, "config", "user.name", "Test")

    task_dir = tmp_path / "batch" / "SA-0005"
    task_dir.mkdir(parents=True)
    (task_dir / "patch.diff").write_text(patch_text)
    # base_sha is a decoy the mirror never received: the only honest way to
    # prove tree_base, not base_sha, is what the preimage check reads —
    # reading the wrong key here raises before anything is pushed.
    (task_dir / "patch.json").write_text(
        json.dumps({"base_sha": "0" * 40, "tree_base": tree_base})
    )

    ledger = Ledger(tmp_path / "l.db")
    repo_id = ledger.upsert_repo("work", str(remote), str(mirror), "sha")
    run_id = ledger.create_run(repo_id, tree_base)
    task_id = ledger.create_task(run_id, "SA-0005", "s" * 40, branch="saffron/SA-0005")
    ledger.set_task_state(task_id, "READY_FOR_REVIEW")
    ledger.finish_run(run_id, "COMPLETE")

    emitted: list = []

    yield SimpleNamespace(
        work=work,
        remote=remote,
        mirror=mirror,
        tree_base=tree_base,
        ledger=ledger,
        task_id=task_id,
        out_dir=tmp_path / "batch",
        kwargs=dict(
            spec=_spec(touches=["f.txt"], criteria=["it works"]),
            repo=work,
            mirror=mirror,
            image="unused",
            ledger=ledger,
            out_dir=tmp_path / "batch",
            token=None,
            emit=emitted.append,
        ),
        # Recorded, not dropped: a branch an existing test already drives can
        # then assert the line it emits, which is what five of the seven
        # migrated sites had no way to do.
        events=emitted,
        outcome=_cell_outcome(task_dir, task_id, run_id),
    )
    ledger.close()


def test_a_stacked_child_opens_against_its_parent_applies_onto_it_and_leaves_policy_at_default(
    stacked_packageable,
):
    """Criteria 2, 3 and 7 together: the pull request's own base, the
    content actually pushed, and the policy PACKAGE verified under."""
    seen = []

    def fake_gh(argv):
        seen.append(argv)
        return sp.CompletedProcess(argv, 0, stdout="https://github.com/o/r/pull/2\n")

    result = package(
        stacked_packageable.outcome,
        gh=fake_gh,
        parent_branch="saffron/SA-0020",
        **stacked_packageable.kwargs,
    )

    assert result.state == "READY_FOR_REVIEW"
    argv = seen[0]
    assert argv[argv.index("--base") + 1] == "saffron/SA-0020"

    pushed = remote_sha(
        str(stacked_packageable.remote), "saffron/SA-0005", cwd=stacked_packageable.work
    )
    # The bare remote itself, not `work`: the object only exists there once
    # pushed — `work` never fetched it back.
    content = git(stacked_packageable.remote, "show", f"{pushed}:f.txt")
    assert "PARENT" in content and "CHILD" in content

    # Backlog item 16: the policy PACKAGE verifies under stays at the
    # default branch's — main declares f.txt, the parent's own (unread)
    # commit declares other.txt.
    body = (stacked_packageable.outcome.task_dir / "pr_body.md").read_text()
    # The section itself, not the filename: `- touches `f.txt`` renders from
    # the spec on every path, so it never discriminates the two policies.
    assert "### Test files changed" in body

    # The two reviewer-facing records of what this was built on. Both once
    # took the run's pin, which for a stacked child is a tree the patch is
    # not relative to — here, the decoy that is in no repository at all.
    tree_base = stacked_packageable.tree_base
    assert f"- base `{tree_base}`" in body
    message = git(stacked_packageable.remote, "log", "-1", "--format=%B", pushed)
    assert f"base {tree_base[:12]}" in message
    assert "0" * 12 not in body and "0" * 12 not in message


def test_a_merged_parent_falls_back_to_the_ordinary_target(tmp_path, monkeypatch):
    """The parent's own commit is already an ancestor of the fetched default
    branch, and its branch is gone — the ordinary shape once a PR merges.
    PACKAGE must never try to fetch it: the sequence is what proves the
    fallback, not a flag."""
    monkeypatch.setattr("saffron.phases.package.github_slug", lambda _url: "o/r")
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))

    work = tmp_path / "work"
    work.mkdir()
    git(work, "init", "-q", "-b", "main")
    git(work, "config", "user.email", "t@example.com")
    git(work, "config", "user.name", "Test")
    (work / "f.txt").write_text("a\nb\nc\n")
    (work / ".saffron").mkdir()
    (work / ".saffron" / "policy.yaml").write_text("gates: {}\n")
    git(work, "add", "-A")
    git(work, "commit", "-qm", "root")
    git(work, "remote", "add", "origin", str(remote))
    git(work, "push", "-q", "origin", "main")

    git(work, "checkout", "-q", "-b", "saffron/SA-0020")
    (work / "f.txt").write_text("a\nb\nPARENT\n")
    git(work, "commit", "-qam", "the parent's own work")
    tree_base = git(work, "rev-parse", "HEAD")
    git(work, "push", "-q", "origin", "saffron/SA-0020")
    git(work, "checkout", "-q", "main")
    git(work, "merge", "-q", "--ff-only", "saffron/SA-0020")
    git(work, "push", "-q", "origin", "main")
    git(work, "push", "-q", "origin", "--delete", "saffron/SA-0020")

    git(work, "checkout", "-q", "-b", "cell", tree_base)
    (work / "f.txt").write_text("a\nb\nPARENT\nCHILD\n")
    git(work, "commit", "-qam", "the agent's work")
    patch_text = git(work, "diff", *DIFF_FLAGS, f"{tree_base}..HEAD") + "\n"
    git(work, "checkout", "-q", "main")

    mirror = tmp_path / "m.git"
    git(tmp_path, "clone", "-q", "--mirror", str(work), str(mirror))
    git(mirror, "config", "user.email", "t@example.com")
    git(mirror, "config", "user.name", "Test")

    task_dir = tmp_path / "batch" / "SA-0005"
    task_dir.mkdir(parents=True)
    (task_dir / "patch.diff").write_text(patch_text)
    (task_dir / "patch.json").write_text(
        json.dumps({"base_sha": "0" * 40, "tree_base": tree_base})
    )

    ledger = Ledger(tmp_path / "l.db")
    repo_id = ledger.upsert_repo("work", str(remote), str(mirror), "sha")
    run_id = ledger.create_run(repo_id, tree_base)
    task_id = ledger.create_task(run_id, "SA-0005", "s" * 40, branch="saffron/SA-0005")
    ledger.set_task_state(task_id, "READY_FOR_REVIEW")
    ledger.finish_run(run_id, "COMPLETE")
    outcome = _cell_outcome(task_dir, task_id, run_id)

    # The merge left the default branch's head equal to `tree_base`: no cell
    # runtime is under test here, so `reverify` — which now runs
    # unconditionally (item 118) — is stubbed clean, the way `packageable`'s
    # default now is.
    monkeypatch.setattr("saffron.phases.package.reverify", lambda **_k: _reverified())

    seen = []

    def fake_gh(argv):
        seen.append(argv)
        return sp.CompletedProcess(argv, 0, stdout="https://github.com/o/r/pull/3\n")

    result = package(
        outcome,
        spec=_spec(touches=["f.txt"], criteria=["it works"]),
        repo=work,
        mirror=mirror,
        image="unused",
        ledger=ledger,
        out_dir=tmp_path / "batch",
        token=None,
        # This branch no longer exists on the remote — proof the fallback
        # never tries to fetch it, not merely a flag it read.
        parent_branch="saffron/SA-0020",
        gh=fake_gh,
        emit=lambda _: None,
    )

    assert result.state == "READY_FOR_REVIEW"
    argv = seen[0]
    assert argv[argv.index("--base") + 1] == "main"
    ledger.close()


def test_a_parent_that_moved_ahead_is_the_tree_everything_downstream_reads(
    tmp_path, monkeypatch
):
    """The ordinary outcome of a review fix on the parent's own pull request,
    and the only shape where `base_sha`, `tree_base` and `target_head` are
    three different commits — so it is the only one that can tell which of
    them each consumer reads."""
    monkeypatch.setattr("saffron.phases.package.github_slug", lambda _url: "o/r")
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))

    work = tmp_path / "work"
    work.mkdir()
    git(work, "init", "-q", "-b", "main")
    git(work, "config", "user.email", "t@example.com")
    git(work, "config", "user.name", "Test")
    (work / "f.txt").write_text("a\nb\nc\n")
    (work / ".saffron").mkdir()
    (work / ".saffron" / "policy.yaml").write_text(
        "gates: {}\nintegrity:\n  test_paths:\n    - f.txt\n"
    )
    git(work, "add", "-A")
    git(work, "commit", "-qm", "root")
    git(work, "remote", "add", "origin", str(remote))
    git(work, "push", "-q", "origin", "main")
    base_sha = git(work, "rev-parse", "HEAD")

    git(work, "checkout", "-q", "-b", "saffron/SA-0020")
    (work / "f.txt").write_text("a\nb\nPARENT\n")
    git(work, "commit", "-qam", "the parent's own work")
    tree_base = git(work, "rev-parse", "HEAD")

    # The child's patch, cut against the parent as it stood then.
    git(work, "checkout", "-q", "-b", "cell")
    (work / "f.txt").write_text("a\nb\nPARENT\nCHILD\n")
    git(work, "commit", "-qam", "the agent's work")
    patch_text = git(work, "diff", *DIFF_FLAGS, f"{tree_base}..HEAD") + "\n"

    # ...and only then does the parent move, the way a review fix moves it.
    git(work, "checkout", "-q", "saffron/SA-0020")
    (work / "g.txt").write_text("the parent's review fix\n")
    git(work, "add", "-A")
    git(work, "commit", "-qm", "the parent's review fix")
    parent_head = git(work, "rev-parse", "HEAD")
    git(work, "push", "-q", "origin", "saffron/SA-0020")
    git(work, "checkout", "-q", "main")

    mirror = tmp_path / "m.git"
    git(tmp_path, "clone", "-q", "--mirror", str(work), str(mirror))
    git(mirror, "config", "user.email", "t@example.com")
    git(mirror, "config", "user.name", "Test")

    task_dir = tmp_path / "batch" / "SA-0005"
    task_dir.mkdir(parents=True)
    (task_dir / "patch.diff").write_text(patch_text)
    (task_dir / "patch.json").write_text(
        json.dumps({"base_sha": base_sha, "tree_base": tree_base})
    )

    ledger = Ledger(tmp_path / "l.db")
    repo_id = ledger.upsert_repo("work", str(remote), str(mirror), "sha")
    run_id = ledger.create_run(repo_id, base_sha)
    task_id = ledger.create_task(run_id, "SA-0005", "s" * 40, branch="saffron/SA-0005")
    ledger.set_task_state(task_id, "READY_FOR_REVIEW")
    ledger.finish_run(run_id, "COMPLETE")
    outcome = _cell_outcome(task_dir, task_id, run_id)

    # Stubbed: every path reaches re-verification, and a real one starts a
    # cell.
    seen_reverify = {}

    def _reverify(**kwargs):
        seen_reverify.update(kwargs)
        return _reverified()

    monkeypatch.setattr("saffron.phases.package.reverify", _reverify)

    def fake_gh(argv):
        return sp.CompletedProcess(argv, 0, stdout="https://github.com/o/r/pull/4\n")

    result = package(
        outcome,
        spec=_spec(touches=["f.txt"], criteria=["it works"]),
        repo=work,
        mirror=mirror,
        image="unused",
        ledger=ledger,
        out_dir=tmp_path / "batch",
        token=None,
        parent_branch="saffron/SA-0020",
        gh=fake_gh,
        emit=lambda _: None,
    )

    assert result.state == "READY_FOR_REVIEW"

    # Criterion 8, and the decision `BACKLOG` item 33 records: the fresh
    # baseline is the tree this was packaged onto, not the default branch.
    assert seen_reverify["new_base_sha"] == parent_head

    # The child's own line and no more. Against the pin or the default
    # branch this would carry the parent's two commits as well.
    pushed = remote_sha(str(remote), "saffron/SA-0005", cwd=work)
    assert git(mirror, "diff", "--name-only", parent_head, pushed) == "f.txt"
    assert result.added == 1 and result.removed == 0

    # The parent's review fix is underneath, so the rebase landed on the
    # parent's head rather than on the commit the patch was cut against.
    assert git(remote, "show", f"{pushed}:g.txt") == "the parent's review fix"

    # And the two records of the run still name the tree the cell built on
    # — the third distinct commit, neither the pin nor where it landed.
    body = (task_dir / "pr_body.md").read_text()
    message = git(remote, "log", "-1", "--format=%B", pushed)
    assert f"- base `{tree_base}`" in body
    assert f"base {tree_base[:12]}" in message
    for other in (base_sha, parent_head):
        assert other[:12] not in message and other not in body
    ledger.close()


def test_a_gone_parent_is_the_tasks_failure_not_infrastructure(tmp_path, monkeypatch):
    """`ParentGone` subclasses `PackageError`, which `cli.main` exits 2 on.
    One `except` is all that makes it the task's own failure instead, and
    `error` is not `fail` (§5.4)."""
    monkeypatch.setattr("saffron.phases.package.github_slug", lambda _url: "o/r")
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))

    work = tmp_path / "work"
    work.mkdir()
    git(work, "init", "-q", "-b", "main")
    git(work, "config", "user.email", "t@example.com")
    git(work, "config", "user.name", "Test")
    (work / "f.txt").write_text("a\nb\nc\n")
    (work / ".saffron").mkdir()
    (work / ".saffron" / "policy.yaml").write_text("gates: {}\n")
    git(work, "add", "-A")
    git(work, "commit", "-qm", "root")
    git(work, "remote", "add", "origin", str(remote))
    git(work, "push", "-q", "origin", "main")

    # Pushed, so the mirror has its objects, then deleted from the remote
    # without ever merging — the shape the ancestor check cannot excuse.
    git(work, "checkout", "-q", "-b", "saffron/SA-0020")
    (work / "f.txt").write_text("a\nb\nPARENT\n")
    git(work, "commit", "-qam", "the parent's own work")
    tree_base = git(work, "rev-parse", "HEAD")
    git(work, "push", "-q", "origin", "saffron/SA-0020")

    git(work, "checkout", "-q", "-b", "cell")
    (work / "f.txt").write_text("a\nb\nPARENT\nCHILD\n")
    git(work, "commit", "-qam", "the agent's work")
    patch_text = git(work, "diff", *DIFF_FLAGS, f"{tree_base}..HEAD") + "\n"
    git(work, "checkout", "-q", "main")

    mirror = tmp_path / "m.git"
    git(tmp_path, "clone", "-q", "--mirror", str(work), str(mirror))
    git(mirror, "config", "user.email", "t@example.com")
    git(mirror, "config", "user.name", "Test")
    git(work, "push", "-q", "origin", "--delete", "saffron/SA-0020")

    task_dir = tmp_path / "batch" / "SA-0005"
    task_dir.mkdir(parents=True)
    (task_dir / "patch.diff").write_text(patch_text)
    (task_dir / "patch.json").write_text(
        json.dumps({"base_sha": "0" * 40, "tree_base": tree_base})
    )

    ledger = Ledger(tmp_path / "l.db")
    repo_id = ledger.upsert_repo("work", str(remote), str(mirror), "sha")
    run_id = ledger.create_run(repo_id, tree_base)
    task_id = ledger.create_task(run_id, "SA-0005", "s" * 40, branch="saffron/SA-0005")
    ledger.set_task_state(task_id, "READY_FOR_REVIEW")
    ledger.finish_run(run_id, "COMPLETE")
    outcome = _cell_outcome(task_dir, task_id, run_id)

    called = []
    emitted: list = []
    result = package(
        outcome,
        spec=_spec(touches=["f.txt"], criteria=["it works"]),
        repo=work,
        mirror=mirror,
        image="unused",
        ledger=ledger,
        out_dir=tmp_path / "batch",
        token=None,
        parent_branch="saffron/SA-0020",
        gh=_recording_gh(called),
        emit=emitted.append,
    )

    assert result.state == "MERGE_FAILED"
    assert "saffron/SA-0020 is gone" in result.note
    # A parent that vanished is the one PACKAGE line an unattended morning
    # cannot reconstruct from the queue: the child never pushed, so there is no
    # branch to read. It is logged, not merely printed.
    assert [describe(event) for event in emitted] == [f"PACKAGE: {result.note}"]
    assert not called
    assert remote_sha(str(remote), "saffron/SA-0005", cwd=work) == ""
    assert _state(ledger, task_id)["state"] == "MERGE_FAILED"
    ledger.close()


def test_fetch_parent_branch_names_a_deleted_branch(tmp_path, bare_remote):
    """`bare_remote` never had this branch — the ordinary shape of a parent
    whose own PR merged and whose branch GitHub then deleted."""
    mirror = tmp_path / "mirror.git"
    git(tmp_path, "init", "-q", "--bare", str(mirror))
    with pytest.raises(ParentGone, match="is gone"):
        fetch_parent_branch(mirror, str(bare_remote), "saffron/ghost")


def test_fetch_parent_branch_names_a_commit_the_mirror_cannot_reach(
    tmp_path, monkeypatch
):
    """A fetch that reports success without actually transferring the
    parent's objects — the shape an interrupted or partial fetch leaves.
    `assert_base_objects`'s own check catches it; this proves the wrapper
    names it distinctly from a plain `is gone`."""
    mirror = tmp_path / "mirror.git"
    git(tmp_path, "init", "-q", "--bare", str(mirror))

    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    git(elsewhere, "init", "-q", "-b", "main")
    git(elsewhere, "config", "user.email", "t@example.com")
    git(elsewhere, "config", "user.name", "Test")
    (elsewhere / "f").write_text("x\n")
    git(elsewhere, "add", "-A")
    git(elsewhere, "commit", "-qm", "x")
    ghost = git(elsewhere, "rev-parse", "HEAD")

    from saffron.phases.package import _run as real_run

    def fake_run(cwd, *args):
        if args[:1] == ("fetch",):
            # Not `git update-ref`: it refuses a nonexistent object, which is
            # exactly the point — a loose ref write is the only way to leave
            # the mirror in the state a partial fetch would.
            ref = mirror / "refs" / "heads" / "parent"
            ref.parent.mkdir(parents=True, exist_ok=True)
            ref.write_text(ghost + "\n")
            return sp.CompletedProcess(args, 0, "", "")
        return real_run(cwd, *args)

    monkeypatch.setattr("saffron.phases.package._run", fake_run)

    with pytest.raises(ParentGone, match="cannot reach"):
        fetch_parent_branch(mirror, "unused://", "parent")


def test_reverification_runs_the_same_suite_shape_the_session_ran(
    tmp_path, monkeypatch
):
    """BACKLOG item 71's remaining third. PACKAGE's re-verification passed
    neither `acceptance=` nor `mutate=`, so `run_suite` left `witness` out of
    that suite entirely — the two suites differed in *shape*, and `suite_drift`
    compares gate names, so nothing could say so. A witness verdict was
    therefore never re-run against the rebased head.

    Driven with the cell lifecycle stubbed: what is being pinned is the
    arguments the suite is invoked with, and a real cell would test
    `run_suite` rather than this. `tests/test_package_cell.py` covers the
    real-container path.
    """
    from saffron.cell import runtime, worktree
    from saffron.gates import runner
    from saffron.phases import package as pkg
    from saffron.repos.policy import GateDeclaration, Policy

    calls: list[dict] = []

    def fake_run_suite(gates, cwd, **kwargs):
        calls.append(kwargs)
        return [GateResult(gate="tests", status="pass", tool="pytest 8.3.2")]

    for name in ("create_network", "create_volume"):
        monkeypatch.setattr(runtime, name, lambda *a, **k: None)
    for name in ("remove_container", "remove_volume", "remove_network"):
        monkeypatch.setattr(runtime, name, lambda *a, **k: None)
    monkeypatch.setattr(worktree, "prepare_worktree", lambda **k: None)
    monkeypatch.setattr(worktree, "changed_files", lambda c, base: [])
    monkeypatch.setattr(worktree, "export_patch", lambda c, base: "")
    monkeypatch.setattr(worktree, "dirty_paths", lambda c: [])
    monkeypatch.setattr(worktree, "spec_ids", lambda c: [])
    monkeypatch.setattr(runner, "run_suite", fake_run_suite)

    criterion = Criterion(
        claim="the total is clamped",
        witness="tests/test_billing.py::test_clamped",
        mutant={"file": "pkg/a.py", "find": "a", "replace": "b"},
    )
    comparison = pkg.reverify(
        mirror=tmp_path,
        packaged_sha="a" * 40,
        new_base_sha="b" * 40,
        policy=Policy(gates={"tests": GateDeclaration()}),
        gates_dir=tmp_path,
        image="img",
        spec=Spec(
            id="SA-0005",
            title="t",
            type="feature",
            touches=["pkg/**"],
            acceptance=[criterion],
        ),
    )

    assert len(calls) == 2, "both the baseline and the head suite must run"
    for kwargs in calls:
        # Both halves, not just head: a baseline missing `witness` subtracts
        # nothing from a head that has it.
        assert list(kwargs["acceptance"]) == [criterion]
        assert callable(kwargs["mutate"])
    assert comparison.new_failures == ()
    assert comparison.run.results


# `push_unpackaged_work` (`SA-0069`, backlog item 45) — a cell that
# did not end `READY_FOR_REVIEW` never reaches `package()`, so a diff
# `export_patch` wrote at teardown was, until now, read by nobody. Every test
# below imports the new names locally: a module-scope import would make the
# `revert` gate's re-run against reverted `task.py`/`package.py` a collection
# error for the whole file, which `revert` reads as `skip` and then checks
# nothing (the spec's own note).


def test_work_a_task_could_not_package_is_pushed_to_its_branch(packageable):
    """Measured on `SA-0031`: six commits and $19.17 of work, a ledger row
    reading `pushed_sha NULL`, and a `patch.diff` nothing would ever read
    again. This is the branch that patch now reaches."""
    from saffron.phases.package import push_unpackaged_work

    packageable.outcome.state = "EXHAUSTED"
    result = push_unpackaged_work(packageable.outcome, **packageable.unpackaged_kwargs)

    assert result.pushed is True
    assert result.branch == "saffron/SA-0005"
    remote_head = remote_sha(
        str(packageable.remote), "saffron/SA-0005", cwd=packageable.work
    )
    assert remote_head and remote_head == result.pushed_sha
    row = _state(packageable.ledger, packageable.task_id)
    assert row["pushed_sha"] == remote_head
    assert result.note == f"pushed saffron/SA-0005 @ {remote_head[:12]}"
    message = git(packageable.remote, "log", "-1", "--format=%B", "saffron/SA-0005")
    assert "NOT PACKAGED — the cell ended EXHAUSTED; PACKAGE never ran" in message


def test_pushing_unpackaged_work_opens_no_pull_request(packageable, monkeypatch):
    """Red gates must not reach a reviewer as a draft. A branch nobody can
    reach, though, is a leak, not a decision — the branch and the absence of
    `gh` are asserted together."""
    from saffron.phases import package as package_module
    from saffron.phases.package import push_unpackaged_work

    def _gh_must_not_run(*_a, **_k):
        raise AssertionError("gh must not be reached")

    monkeypatch.setattr(package_module, "run_gh", _gh_must_not_run)
    monkeypatch.setattr(package_module, "open_draft_pr", _gh_must_not_run)

    packageable.outcome.state = "EXHAUSTED"
    result = push_unpackaged_work(packageable.outcome, **packageable.unpackaged_kwargs)

    assert result.pushed is True
    assert (
        remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=packageable.work)
        == result.pushed_sha
    )


def test_pushing_unpackaged_work_leaves_the_tasks_state_alone(packageable):
    """Recording `READY_FOR_REVIEW` or `MERGE_FAILED` would tell the morning
    queue that PACKAGE ran."""
    from saffron.phases.package import push_unpackaged_work

    packageable.outcome.state = "EXHAUSTED"
    packageable.ledger.set_task_state(packageable.task_id, "EXHAUSTED")

    result = push_unpackaged_work(packageable.outcome, **packageable.unpackaged_kwargs)

    row = _state(packageable.ledger, packageable.task_id)
    assert row["state"] == "EXHAUSTED"
    assert row["pushed_sha"] == result.pushed_sha != ""


def test_unpackaged_work_does_not_replace_a_branch_someone_else_moved(packageable):
    """A spec whose pull request is open with the operator's review fixes on
    it, edited and re-run through `saffron cell`, must not have that reviewed
    branch replaced with red, unreviewed work."""
    from saffron.phases.package import push_unpackaged_work

    work = packageable.work
    git(work, "checkout", "-q", "-b", "saffron/SA-0005")
    (work / "f.txt").write_text("a\nb\nOPERATOR\nd\ne\n")
    git(work, "commit", "-qam", "operator's own review fix")
    git(work, "push", "-q", "origin", "saffron/SA-0005")
    moved_sha = _rev_parse(work, "saffron/SA-0005")
    git(work, "checkout", "-q", "main")

    packageable.outcome.state = "EXHAUSTED"
    result = push_unpackaged_work(packageable.outcome, **packageable.unpackaged_kwargs)

    assert result.pushed is False
    assert "not ours to replace" in result.note
    assert remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=work) == moved_sha
    assert _state(packageable.ledger, packageable.task_id)["pushed_sha"] is None


def test_unpackaged_work_carrying_a_credential_is_not_pushed(packageable):
    """The patch and the agent's commit subjects are both channels to the
    remote, and PACKAGE already refuses on either. The same scan applies
    here, since red work is no less able to carry a leak than green work."""
    from saffron.phases.package import push_unpackaged_work

    work = packageable.work
    git(work, "checkout", "-q", "cell")
    (work / "config.py").write_text(f'ANTHROPIC_API_KEY = "{FAKE_KEY}"\n')
    git(work, "add", "-A")
    git(work, "commit", "-qm", "the agent hardcoded a key")
    patch = packageable.outcome.task_dir / "patch.diff"
    patch.write_text(git(work, "diff", *DIFF_FLAGS, f"{packageable.base}..HEAD") + "\n")
    git(work, "checkout", "-q", "main")

    packageable.outcome.state = "EXHAUSTED"
    result = push_unpackaged_work(packageable.outcome, **packageable.unpackaged_kwargs)

    assert result.pushed is False
    assert "credential in the patch" in result.note
    assert FAKE_KEY not in result.note
    assert remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=work) == ""
    assert _state(packageable.ledger, packageable.task_id)["pushed_sha"] is None


def test_a_failure_pushing_unpackaged_work_is_said_and_not_raised(
    packageable, monkeypatch
):
    """The task already failed on its own terms, and a failure while pushing
    its work must not become an infrastructure exit. Applying is made to
    fail, not only the push."""
    from saffron.phases import package as package_module
    from saffron.phases.package import push_unpackaged_work

    def _apply_fails(*_a, **_k):
        raise package_module.PackageError("the patch will not apply")

    monkeypatch.setattr(package_module, "apply_patch", _apply_fails)

    packageable.outcome.state = "EXHAUSTED"
    result = push_unpackaged_work(packageable.outcome, **packageable.unpackaged_kwargs)

    assert result.pushed is False
    assert "will not apply" in result.note
    assert (
        remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=packageable.work)
        == ""
    )
    assert _state(packageable.ledger, packageable.task_id)["pushed_sha"] is None
    # The state the cell ended in is untouched — a failure here is not the
    # task's failure a second time over.
    assert packageable.outcome.state == "EXHAUSTED"


def test_a_task_with_no_commits_pushes_nothing(packageable, tmp_path):
    """With no patch there is nothing to push, and an empty branch would read
    as work."""
    from saffron.phases.package import push_unpackaged_work

    packageable.outcome.state = "EXHAUSTED"
    packageable.outcome.task_dir = tmp_path / "no-patch-here"
    packageable.outcome.task_dir.mkdir()

    result = push_unpackaged_work(packageable.outcome, **packageable.unpackaged_kwargs)

    assert result.pushed is False
    assert "nothing to push" in result.note
    assert (
        remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=packageable.work)
        == ""
    )
    assert _state(packageable.ledger, packageable.task_id)["pushed_sha"] is None


def test_pushed_unpackaged_work_carries_its_branchs_diff_stat_against_its_tree_base(
    packageable, monkeypatch
):
    """A pushed `PushResult` carries the diff stat of `tree_base` to the
    pushed commit. It is read after the push and after `ledger.record_push`,
    never from `patch.json`'s own `base_sha` (`SA-0423`). A stat that
    cannot be read leaves the result pushed and the push recorded, with
    both counts `None` and the error said."""
    from saffron.phases.package import push_unpackaged_work
    from saffron.repos import mirror as mirror_module

    work = packageable.work
    real_diff_stat = mirror_module.diff_stat

    # Moves the default branch past `tree_base`, so a stat misread from
    # `base_sha` would differ from one correctly read from `tree_base`.
    git(work, "checkout", "-q", "main")
    (work / "g.txt").write_text("1\n2\n3\n4\n5\n")
    git(work, "add", "-A")
    git(work, "commit", "-qm", "main moved past tree_base")
    git(work, "push", "-q", "origin", "main")
    moved = git(work, "rev-parse", "main")
    git(packageable.mirror, "fetch", "-q")

    (packageable.outcome.task_dir / "patch.json").write_text(
        json.dumps({"base_sha": moved, "tree_base": packageable.base})
    )
    packageable.outcome.state = "EXHAUSTED"

    # 1) A spy that raises `GitError`, after recording that the remote and
    #    the ledger already hold the commit it was handed.
    recorded: list[tuple] = []

    def _raising_diff_stat(mirror, base, head):
        recorded.append((mirror, base, head))
        assert remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=work) == head
        assert _state(packageable.ledger, packageable.task_id)["pushed_sha"] == head
        raise mirror_module.GitError("the stat broke")

    monkeypatch.setattr(mirror_module, "diff_stat", _raising_diff_stat)
    first = push_unpackaged_work(packageable.outcome, **packageable.unpackaged_kwargs)

    assert first.pushed is True
    assert (first.added, first.removed) == (None, None)
    assert [(base, head) for _, base, head in recorded] == [
        (packageable.base, first.pushed_sha)
    ]
    remote_head = remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=work)
    assert remote_head == first.pushed_sha
    assert (
        _state(packageable.ledger, packageable.task_id)["pushed_sha"]
        == first.pushed_sha
    )
    lines = [describe(event) for event in packageable.events]
    assert any(line and "the stat broke" in line for line in lines)

    # 2) `diff_stat` raises `OSError` instead.
    packageable.events.clear()

    def _os_error_diff_stat(*_a, **_k):
        raise OSError("disk fell over")

    monkeypatch.setattr(mirror_module, "diff_stat", _os_error_diff_stat)
    second = push_unpackaged_work(packageable.outcome, **packageable.unpackaged_kwargs)

    assert second.pushed is True
    assert (second.added, second.removed) == (None, None)
    lines = [describe(event) for event in packageable.events]
    assert any(line and "disk fell over" in line for line in lines)

    # 3) The real stat, restored, carries the fixture's own +2/-1.
    monkeypatch.setattr(mirror_module, "diff_stat", real_diff_stat)
    third = push_unpackaged_work(packageable.outcome, **packageable.unpackaged_kwargs)

    assert third.pushed is True
    assert (third.added, third.removed) == (2, 1)


def _earlier_task(packageable, state, pushed_sha):
    """An earlier run of this spec, with the branch head it recorded."""
    ledger = packageable.ledger
    run_id = ledger.create_run(packageable.repo_id, packageable.base)
    task_id = ledger.create_task(run_id, "SA-0005", "s" * 40, branch="saffron/SA-0005")
    ledger.set_task_state(task_id, state)
    ledger.record_push(task_id, pushed_sha)


def _another_row(packageable, state, pushed_sha, pr_url=""):
    """Another task row of this spec, with the head it recorded and the
    pull request it carries, if any (`""` reads as none)."""
    ledger = packageable.ledger
    run_id = ledger.create_run(packageable.repo_id, packageable.base)
    task_id = ledger.create_task(run_id, "SA-0005", "s" * 40, branch="saffron/SA-0005")
    ledger.set_task_state(task_id, state)
    ledger.record_push(task_id, pushed_sha)
    if pr_url:
        ledger.adopt_pull_request(task_id, pr_url)
    return task_id


def test_a_row_carrying_its_pull_request_keeps_that_branch_whatever_its_outcome(
    packageable, monkeypatch
):
    """`push_unpackaged_work` refuses when the outcome's own row already
    carries a pull request. This holds whatever state the row or the
    outcome takes, and whatever the remote branch does (`SA-0331`)."""
    import typing

    from saffron.ledger import TaskState
    from saffron.phases import package as package_module
    from saffron.phases.package import push_unpackaged_work

    def _gh_must_not_run(*_a, **_k):
        raise AssertionError("gh must not be reached")

    monkeypatch.setattr(package_module, "run_gh", _gh_must_not_run)
    monkeypatch.setattr(package_module, "open_draft_pr", _gh_must_not_run)

    work = packageable.work
    pr_url = "https://github.com/o/r/pull/42"
    task_dir = packageable.outcome.task_dir
    git(work, "push", "-q", "origin", f"{packageable.base}:refs/heads/saffron/SA-0005")
    packageable.ledger.record_push(packageable.task_id, packageable.base)
    packageable.ledger.adopt_pull_request(packageable.task_id, pr_url)

    for state in typing.get_args(TaskState):
        packageable.ledger.set_task_state(packageable.task_id, state)
        packageable.outcome.state = state
        result = push_unpackaged_work(
            packageable.outcome, **packageable.unpackaged_kwargs
        )

        assert result.pushed is False, state
        assert pr_url in result.note, state
        assert "saffron/SA-0005" in result.note, state
        assert str(task_dir) in result.note, state
        assert "unmoved" in result.note, state
        assert "nothing" not in result.note, state
        row = _state(packageable.ledger, packageable.task_id)
        assert row["pushed_sha"] == packageable.base, state
        assert row["pr_url"] == pr_url, state

    assert any(
        "not pushing unpackaged work" in describe(event) for event in packageable.events
    )

    # A head an operator moved still refuses, unexamined.
    git(work, "checkout", "-q", "-B", "saffron/SA-0005", packageable.base)
    (work / "f.txt").write_text("a\nb\nOPERATOR\nd\ne\n")
    git(work, "commit", "-qam", "operator's own fix")
    git(work, "push", "-q", "-f", "origin", "saffron/SA-0005")
    git(work, "checkout", "-q", "main")

    moved = push_unpackaged_work(packageable.outcome, **packageable.unpackaged_kwargs)
    assert moved.pushed is False
    assert pr_url in moved.note

    # An absent branch still refuses too.
    git(work, "push", "-q", "origin", "--delete", "saffron/SA-0005")
    absent = push_unpackaged_work(packageable.outcome, **packageable.unpackaged_kwargs)
    assert absent.pushed is False
    assert pr_url in absent.note

    # With no patch the note stays the no-commits one, unmoved by the own
    # row's pull request.
    packageable.outcome.task_dir = packageable.out_dir / "no-patch-here"
    packageable.outcome.task_dir.mkdir()
    no_patch = push_unpackaged_work(
        packageable.outcome, **packageable.unpackaged_kwargs
    )
    assert no_patch.note == "no commits, nothing to push"


def test_an_exhausted_package_leaves_the_branch_of_a_carried_pull_request_unmoved(
    packageable, monkeypatch
):
    """On a row that already carries a pull request, each of `package()`'s
    three exhausted-mode ends leaves the branch exactly where that end
    left it (`SA-0331`). The first two fail at base. The third already
    passes."""
    from saffron.phases import package as package_module
    from saffron.phases.package import PackageError, package, push_unpackaged_work

    work = packageable.work
    pr_url = "https://github.com/o/r/pull/77"

    def gh(argv):
        return sp.CompletedProcess(argv, 0, stdout="https://x/pull/999\n")

    git(work, "push", "-q", "origin", f"{packageable.base}:refs/heads/saffron/SA-0005")
    packageable.ledger.record_push(packageable.task_id, packageable.base)
    packageable.ledger.adopt_pull_request(packageable.task_id, pr_url)

    # End 1: re-verification raises before any push, so the old head stands.
    def _raising_reverify(**_k):
        raise PackageError("the gate toolchain broke")

    monkeypatch.setattr(package_module, "reverify", _raising_reverify)
    with pytest.raises(PackageError) as first_raise:
        package(packageable.outcome, gh=gh, exhausted=True, **packageable.kwargs)
    first = push_unpackaged_work(
        packageable.outcome,
        **packageable.unpackaged_kwargs,
        package_refusal=str(first_raise.value),
    )
    assert first.pushed is False
    assert pr_url in first.note
    assert (
        remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=work)
        == packageable.base
    )
    row = _state(packageable.ledger, packageable.task_id)
    assert row["pr_url"] == pr_url
    assert row["pushed_sha"] == packageable.base

    # End 2: opening the pull request raises after PACKAGE's own push lands.
    monkeypatch.setattr(package_module, "reverify", lambda **_k: _reverified())

    def _raising_open_draft_pr(**_k):
        raise PackageError("gh is unreachable")

    monkeypatch.setattr(package_module, "open_draft_pr", _raising_open_draft_pr)
    with pytest.raises(PackageError) as second_raise:
        package(packageable.outcome, gh=gh, exhausted=True, **packageable.kwargs)
    squashed = remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=work)
    assert squashed != packageable.base
    second = push_unpackaged_work(
        packageable.outcome,
        **packageable.unpackaged_kwargs,
        package_refusal=str(second_raise.value),
    )
    assert second.pushed is False
    assert pr_url in second.note
    assert remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=work) == squashed
    row = _state(packageable.ledger, packageable.task_id)
    assert row["pr_url"] == pr_url
    assert row["pushed_sha"] == squashed

    # End 3: a conflict refuses through `_finish`, emptying the carried
    # pull request. The branch check then refuses on its own terms.
    (work / "f.txt").write_text("a\nb\nMAIN_TOOK_IT\nd\ne\n")
    git(work, "commit", "-qam", "main moved under the exhausted row")
    git(work, "push", "-q", "origin", "main")

    third_result = package(
        packageable.outcome, gh=gh, exhausted=True, **packageable.kwargs
    )
    assert third_result.state == "EXHAUSTED"
    assert third_result.pr_url == ""
    third = push_unpackaged_work(
        packageable.outcome,
        **packageable.unpackaged_kwargs,
        package_refusal=third_result.note,
    )
    assert third.pushed is False
    assert "pull request" not in third.note
    assert remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=work) == squashed
    row = _state(packageable.ledger, packageable.task_id)
    assert row["pr_url"] == ""


def test_another_row_with_a_standing_pull_request_keeps_that_branch(packageable):
    """Another row of this spec, carrying a pull request, refuses a
    rerun's push at `READY_FOR_REVIEW`, `EXHAUSTED`, `CHANGES_REQUESTED`,
    `APPROVED`, `REBUTTAL_UNJUDGED` and `REVIEW_INCOMPLETE` (`SA-0331`,
    `b-e9dd4c`). Every other state lets the push through, and so does an
    empty `pr_url` on any of the six. This holds on either side of the
    outcome's own task id."""
    import typing

    from saffron.ledger import TaskState
    from saffron.phases.package import push_unpackaged_work

    work = packageable.work
    pr_url = "https://github.com/o/r/pull/88"
    refusing = {
        "READY_FOR_REVIEW",
        "EXHAUSTED",
        "CHANGES_REQUESTED",
        "APPROVED",
        "REBUTTAL_UNJUDGED",
        "REVIEW_INCOMPLETE",
    }
    git(work, "push", "-q", "origin", f"{packageable.base}:refs/heads/saffron/SA-0005")

    def _drive(other_id):
        packageable.ledger.adopt_pull_request(other_id, pr_url)
        for state in typing.get_args(TaskState):
            packageable.ledger.set_task_state(other_id, state)
            result = push_unpackaged_work(
                packageable.outcome, **packageable.unpackaged_kwargs
            )
            if state in refusing:
                assert result.pushed is False, state
                assert "awaiting review or a merge" in result.note, state
                assert "not ours to replace" in result.note, state
            else:
                assert result.pushed is True, state

        # Each new state refuses whatever state the outcome holds.
        own_state = packageable.outcome.state
        for state in ("CHANGES_REQUESTED", "APPROVED", "REBUTTAL_UNJUDGED"):
            packageable.ledger.set_task_state(other_id, state)
            for outcome_state in typing.get_args(TaskState):
                packageable.outcome.state = outcome_state
                result = push_unpackaged_work(
                    packageable.outcome, **packageable.unpackaged_kwargs
                )
                assert result.pushed is False, (state, outcome_state)
                assert "not ours to replace" in result.note, (state, outcome_state)
        packageable.outcome.state = own_state

        # An empty `pr_url` lets every new state through. `READY_FOR_REVIEW`
        # still refuses with none.
        packageable.ledger.adopt_pull_request(other_id, "")
        for state in refusing:
            packageable.ledger.set_task_state(other_id, state)
            result = push_unpackaged_work(
                packageable.outcome, **packageable.unpackaged_kwargs
            )
            if state == "READY_FOR_REVIEW":
                assert result.pushed is False, state
            else:
                assert result.pushed is True, state
        # Left harmless: a loop over a set ends on an arbitrary member, and
        # a trailing `READY_FOR_REVIEW` would refuse every later call too.
        packageable.ledger.set_task_state(other_id, "MERGED")

    # The other row above the outcome's own task id.
    above = _another_row(packageable, "DRAFT", packageable.base)
    _drive(above)

    # The fixture's own row becomes the other row below the outcome's,
    # recorded at wherever the branch sits once the outcome moves on.
    below = packageable.task_id
    current_head = remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=work)
    new_outcome_id = _another_row(packageable, "DRAFT", current_head)
    packageable.outcome.task_id = new_outcome_id
    _drive(below)


def test_another_review_incomplete_row_with_a_pull_request_keeps_that_branch(
    packageable,
):
    """Another row of this spec at `REVIEW_INCOMPLETE` that carries a pull
    request refuses a rerun's unpackaged push, whatever state the outcome
    itself holds (`SA-0331`, `b-e9dd4c`). The remote branch stays where it
    was. An empty `pr_url` on that row lets the push through, and the
    branch moves. This holds on either side of the outcome's own task id."""
    import typing

    from saffron.ledger import TaskState
    from saffron.phases.package import push_unpackaged_work

    work = packageable.work
    pr_url = "https://github.com/o/r/pull/99"
    git(work, "push", "-q", "origin", f"{packageable.base}:refs/heads/saffron/SA-0005")

    def _drive(other_id):
        packageable.ledger.adopt_pull_request(other_id, pr_url)
        packageable.ledger.set_task_state(other_id, "REVIEW_INCOMPLETE")
        own_state = packageable.outcome.state
        before = remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=work)
        for outcome_state in typing.get_args(TaskState):
            packageable.outcome.state = outcome_state
            result = push_unpackaged_work(
                packageable.outcome, **packageable.unpackaged_kwargs
            )
            assert result.pushed is False, outcome_state
            assert "awaiting review or a merge" in result.note, outcome_state
            assert "not ours to replace" in result.note, outcome_state
        assert (
            remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=work) == before
        )
        packageable.outcome.state = own_state

        # An empty `pr_url` lets the push through, and the branch moves.
        packageable.ledger.adopt_pull_request(other_id, "")
        result = push_unpackaged_work(
            packageable.outcome, **packageable.unpackaged_kwargs
        )
        assert result.pushed is True
        packageable.ledger.set_task_state(other_id, "MERGED")

    # The other row above the outcome's own task id.
    above = _another_row(packageable, "DRAFT", packageable.base)
    _drive(above)

    # The fixture's own row becomes the other row below the outcome's,
    # recorded at wherever the branch sits once the outcome moves on.
    below = packageable.task_id
    current_head = remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=work)
    new_outcome_id = _another_row(packageable, "DRAFT", current_head)
    packageable.outcome.task_id = new_outcome_id
    _drive(below)


def test_unpackaged_work_outside_its_touches_is_not_pushed(packageable):
    """PACKAGE pushes only a diff `scope` passed. Without the same check, a
    workflow edit in red work reaches CI that runs on every push."""
    from saffron.phases.package import push_unpackaged_work

    work = packageable.work
    git(work, "checkout", "-q", "cell")
    (work / ".github" / "workflows").mkdir(parents=True)
    (work / ".github" / "workflows" / "ci.yml").write_text("on: push\n")
    git(work, "add", "-A")
    git(work, "commit", "-qm", "the agent edited CI")
    patch = packageable.outcome.task_dir / "patch.diff"
    patch.write_text(git(work, "diff", *DIFF_FLAGS, f"{packageable.base}..HEAD") + "\n")
    git(work, "checkout", "-q", "main")

    packageable.outcome.state = "EXHAUSTED"
    result = push_unpackaged_work(packageable.outcome, **packageable.unpackaged_kwargs)

    assert result.pushed is False
    assert result.note.startswith("scope fail")
    assert remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=work) == ""


def test_unpackaged_work_adding_a_hidden_submodule_outside_its_touches_is_not_pushed(
    packageable,
):
    """A committed `.gitmodules` with `ignore = all` hides a gitlink from a
    bare `--name-only` listing (`SA-0082`, `tests/test_worktree.py`). Without
    `DIFF_FLAGS` on this host-side read, `push_unpackaged_work` never learns
    the submodule exists, and `scope` cannot object to a path it was never
    given (backlog item 115)."""
    from saffron.phases.package import push_unpackaged_work

    work = packageable.work
    git(work, "checkout", "-q", "cell")
    (work / ".gitmodules").write_text(
        '[submodule "sub"]\n\tpath = vendor/sub\n\turl = ./sub\n\tignore = all\n'
    )
    git(work, "add", ".gitmodules")
    # Not `git add -A`: a gitlink has nothing on disk at that path, and an
    # add-all would re-stage it away before the commit below.
    git(work, "update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},vendor/sub")
    git(work, "commit", "-qm", "add a hidden submodule")
    patch = packageable.outcome.task_dir / "patch.diff"
    # Kept explicit: SA-0097's mutant deletes --ignore-submodules=none from
    # DIFF_FLAGS, so only the listing under test decides if `scope` sees it.
    patch.write_text(
        git(
            work,
            "diff",
            *DIFF_FLAGS,
            "--ignore-submodules=none",
            f"{packageable.base}..HEAD",
        )
        + "\n"
    )
    git(work, "checkout", "-q", "main")

    packageable.outcome.state = "EXHAUSTED"
    # `.gitmodules` is in scope; only the submodule is not — so the result
    # turns on whether the listing saw `vendor/sub`, not on `.gitmodules`.
    kwargs = dict(
        packageable.unpackaged_kwargs,
        spec=_spec(touches=["f.txt", ".gitmodules"], criteria=["it works"]),
    )
    result = push_unpackaged_work(packageable.outcome, **kwargs)

    assert result.pushed is False
    # f.txt, .gitmodules and vendor/sub changed; only vendor/sub is outside
    # touches. A listing that dropped the submodule would see only two
    # changed files, both in touches, and `scope` would pass.
    assert result.note.startswith("scope fail")
    assert "1 of 3 changed files outside touches" in result.note
    assert remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=work) == ""


def test_unpackaged_work_does_not_replace_a_pull_request_awaiting_review(
    packageable,
):
    """This spec's own PACKAGE pushed that head, and a draft pull request shows
    it: a re-run that ended red must not swap it for unreviewed work."""
    from saffron.phases.package import push_unpackaged_work

    work = packageable.work
    git(work, "push", "-q", "origin", f"{packageable.base}:refs/heads/saffron/SA-0005")
    _earlier_task(packageable, "READY_FOR_REVIEW", packageable.base)

    packageable.outcome.state = "EXHAUSTED"
    result = push_unpackaged_work(packageable.outcome, **packageable.unpackaged_kwargs)

    assert result.pushed is False
    assert "awaiting review" in result.note
    assert (
        remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=work)
        == packageable.base
    )


def test_unpackaged_work_replaces_its_own_earlier_unpackaged_push(packageable):
    """The retry the ledger check exists for: a rate-limited run pushed its
    work, and the re-run may replace what it pushed."""
    from saffron.phases.package import push_unpackaged_work

    work = packageable.work
    git(work, "push", "-q", "origin", f"{packageable.base}:refs/heads/saffron/SA-0005")
    _earlier_task(packageable, "RATE_LIMITED", packageable.base)

    packageable.outcome.state = "RATE_LIMITED"
    packageable.outcome.attempts = 0
    result = push_unpackaged_work(packageable.outcome, **packageable.unpackaged_kwargs)

    assert result.pushed is True
    head = remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=work)
    assert head == result.pushed_sha != packageable.base
    # A rate limit returns before any attempt is counted; "0 attempts" beside
    # real spend would be false.
    message = git(packageable.remote, "log", "-1", "--format=%B", "saffron/SA-0005")
    assert "attempts not recorded" in message


def test_a_rerun_on_one_task_replaces_that_tasks_own_unpackaged_push(packageable):
    """The recorded heads a rerun can replace now include this outcome's own
    task, not only another task's row. A head an operator moved past that
    push stays refused as not ours."""
    from saffron.phases.package import push_unpackaged_work

    work = packageable.work
    git(work, "push", "-q", "origin", f"{packageable.base}:refs/heads/saffron/SA-0005")
    packageable.ledger.record_push(packageable.task_id, packageable.base)

    packageable.outcome.state = "RATE_LIMITED"
    packageable.outcome.attempts = 0
    result = push_unpackaged_work(packageable.outcome, **packageable.unpackaged_kwargs)

    assert result.pushed is True
    head = remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=work)
    assert head == result.pushed_sha != packageable.base
    row = _state(packageable.ledger, packageable.task_id)
    assert row["pushed_sha"] == result.pushed_sha

    git(work, "fetch", "-q", "origin", "saffron/SA-0005")
    git(work, "checkout", "-q", "-B", "saffron/SA-0005", "FETCH_HEAD")
    (work / "f.txt").write_text("a\nb\nOPERATOR\nd\ne\n")
    git(work, "commit", "-qam", "operator's own fix")
    git(work, "push", "-q", "-f", "origin", "saffron/SA-0005")
    moved_sha = _rev_parse(work, "saffron/SA-0005")
    git(work, "checkout", "-q", "main")

    second = push_unpackaged_work(packageable.outcome, **packageable.unpackaged_kwargs)

    assert second.pushed is False
    assert "not ours to replace" in second.note
    assert remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=work) == moved_sha


def test_unpackaged_work_is_pushed_with_a_lease(packageable, monkeypatch):
    """The branch read as absent and then appeared: a plain force would erase
    whoever pushed it."""
    from saffron.phases import package as package_module
    from saffron.phases.package import push_unpackaged_work

    work = packageable.work
    git(work, "push", "-q", "origin", f"{packageable.base}:refs/heads/saffron/SA-0005")
    monkeypatch.setattr(package_module, "remote_sha", lambda *_a, **_k: "")

    packageable.outcome.state = "EXHAUSTED"
    result = push_unpackaged_work(packageable.outcome, **packageable.unpackaged_kwargs)

    assert result.pushed is False
    assert (
        remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=work)
        == packageable.base
    )


def test_unpackaged_work_with_a_credential_in_a_commit_subject_is_not_pushed(
    packageable,
):
    """The squash carries the agent's subjects to the remote as well."""
    from saffron.phases.package import push_unpackaged_work

    packageable.outcome.state = "EXHAUSTED"
    packageable.outcome.agent_subjects = [f"hardcode {FAKE_KEY}"]
    result = push_unpackaged_work(packageable.outcome, **packageable.unpackaged_kwargs)

    assert result.pushed is False
    assert "credential in the commit subjects" in result.note
    assert FAKE_KEY not in result.note
    assert (
        remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=packageable.work)
        == ""
    )


def test_a_mirror_failure_pushing_unpackaged_work_is_said_and_not_raised(
    packageable, monkeypatch
):
    """Escaping, a `GitError` is exit 2 under `saffron cell` and a breaker
    abort in a batch."""
    from saffron.phases import package as package_module
    from saffron.phases.package import push_unpackaged_work

    def _worktree_fails(*_a, **_k):
        raise GitError("worktree add failed")

    monkeypatch.setattr(package_module.mirror_ops, "add_worktree", _worktree_fails)

    packageable.outcome.state = "EXHAUSTED"
    result = push_unpackaged_work(packageable.outcome, **packageable.unpackaged_kwargs)

    assert result.pushed is False
    assert "worktree add failed" in result.note


def test_a_missing_patch_record_is_said_and_not_raised(packageable):
    """`patch.json` is written beside `patch.diff`, but a partial teardown can
    leave one without the other."""
    from saffron.phases.package import push_unpackaged_work

    (packageable.outcome.task_dir / "patch.json").unlink()

    packageable.outcome.state = "EXHAUSTED"
    result = push_unpackaged_work(packageable.outcome, **packageable.unpackaged_kwargs)

    assert result.pushed is False


def test_an_exhausted_package_keeps_its_state_on_every_path(
    monkeypatch, packageable, tmp_path
):
    """`package(..., exhausted=True)` records `EXHAUSTED` everywhere an
    unset call would record `MERGE_FAILED` or `READY_FOR_REVIEW`. That holds
    for the returned `PackageResult`, the ledger row and the queue line
    alike. Every one of the seven refusals, and the pull request path, is
    driven, and the pull request's body carries the third criterion's own
    line."""
    task_id = packageable.task_id
    patch_diff_path = packageable.outcome.task_dir / "patch.diff"
    patch_json_path = packageable.outcome.task_dir / "patch.json"
    original_patch_diff = patch_diff_path.read_text()
    original_patch_json = patch_json_path.read_text()
    # Read before any sub-case commits onto `cell`, which later steps
    # advance past what the once-cloned mirror holds for it.
    cell_head = git(packageable.work, "rev-parse", "cell")

    def _exhausted(**extra):
        return package(
            packageable.outcome,
            gh=_no_gh,
            exhausted=True,
            **packageable.kwargs,
            **extra,
        )

    def _assert_exhausted(result, *, note_has=""):
        assert result.state == "EXHAUSTED"
        if note_has:
            assert note_has in result.note
        row = _state(packageable.ledger, task_id)
        assert row["state"] == "EXHAUSTED"
        queued = _queue_json_row(packageable.out_dir, "SA-0005")
        assert queued["state"] == "EXHAUSTED"

    # 1: a credential in the patch.
    git(packageable.work, "checkout", "-q", "cell")
    (packageable.work / "config.py").write_text(f'ANTHROPIC_API_KEY = "{FAKE_KEY}"\n')
    git(packageable.work, "add", "-A")
    git(packageable.work, "commit", "-qm", "the agent hardcoded a key")
    leaked_patch = (
        git(packageable.work, "diff", *DIFF_FLAGS, f"{packageable.base}..HEAD") + "\n"
    )
    git(packageable.work, "checkout", "-q", "main")
    patch_diff_path.write_text(leaked_patch)
    result = _exhausted()
    patch_diff_path.write_text(original_patch_diff)
    _assert_exhausted(result, note_has="credential in the patch")

    # 2: a credential in an agent commit subject.
    packageable.outcome.agent_subjects = [f"fix: use {FAKE_KEY}"]
    result = _exhausted()
    packageable.outcome.agent_subjects = []
    _assert_exhausted(result, note_has="credential in the commit subjects")

    # 3: a credential in the body, from a blocker whose claim carries it.
    monkeypatch.setattr("saffron.phases.package.reverify", lambda **_k: _reverified())
    packageable.outcome.reviews = [
        LensReview(
            lens="correctness",
            findings=[
                Finding(
                    lens="correctness",
                    severity="blocker",
                    file="f.txt",
                    line=3,
                    claim=f"the key {FAKE_KEY} is hardcoded here",
                    anchored=True,
                )
            ],
        )
    ]
    result = _exhausted()
    packageable.outcome.reviews = []
    _assert_exhausted(result, note_has="credential in the body")

    # 4: new failures on re-verification.
    monkeypatch.setattr(
        "saffron.phases.package.reverify",
        lambda **_k: _reverified(
            NewFailure(gate="tests", failure=Failure(file="f.py", code="E"))
        ),
    )
    result = _exhausted()
    _assert_exhausted(result, note_has="new failures")
    monkeypatch.setattr("saffron.phases.package.reverify", lambda **_k: _reverified())

    # 5: the branch moved underneath us.
    git(
        packageable.work,
        "push",
        "-q",
        str(packageable.remote),
        "cell:refs/heads/saffron/SA-0005",
    )
    monkeypatch.setattr("saffron.phases.package.remote_sha", lambda *a, **k: "")
    result = _exhausted()
    monkeypatch.setattr("saffron.phases.package.remote_sha", remote_sha)
    _assert_exhausted(result, note_has="moved underneath us")

    # 6: a gone parent.
    patch_json_path.write_text(
        json.dumps({"base_sha": packageable.base, "tree_base": cell_head})
    )
    result = _exhausted(parent_branch="saffron/SA-0020")
    patch_json_path.write_text(original_patch_json)
    _assert_exhausted(result, note_has="saffron/SA-0020 is gone")

    # 7: a pull request. An anchored blocker stands with no `rebut_result`,
    # so the body carries the third criterion's own line.
    packageable.outcome.reviews = [
        LensReview(
            lens="correctness",
            findings=[
                Finding(
                    lens="correctness",
                    severity="blocker",
                    file="f.txt",
                    line=3,
                    claim="a blocker REBUT never got to",
                    anchored=True,
                )
            ],
        )
    ]
    result = package(
        packageable.outcome,
        gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/9\n"),
        exhausted=True,
        **packageable.kwargs,
    )
    packageable.outcome.reviews = []
    assert result.state == "EXHAUSTED" and result.pr_url == "https://x/pull/9"
    _assert_exhausted(result)
    row = _state(packageable.ledger, task_id)
    assert row["pr_url"] == result.pr_url
    assert (
        row["pushed_sha"]
        == result.pushed_sha
        == remote_sha(str(packageable.remote), "saffron/SA-0005", cwd=packageable.work)
    )
    body = (packageable.outcome.task_dir / "pr_body.md").read_text()
    assert "task ended `EXHAUSTED` before the critics finished judging" in body
    assert "f.txt:3" in body.split("## Not covered", 1)[1]

    # 8: a real conflict, last, since it moves `main` for good.
    (packageable.work / "f.txt").write_text("a\nb\nMAIN_TOOK_IT\nd\ne\n")
    git(packageable.work, "add", "-A")
    git(packageable.work, "commit", "-qm", "main moved")
    git(packageable.work, "push", "-q", "origin", "main")
    result = _exhausted()
    _assert_exhausted(result, note_has="conflicts with main")


def test_an_exhausted_body_says_when_the_rebuttal_moved_head(
    monkeypatch, packageable, tmp_path
):
    """In the `exhausted` mode, `package()` reads `head_moved` from
    `rebuttal.json` and sets `render_pr_body`'s second keyword exactly when
    it is `True`. A missing file, one that is not JSON, and JSON that is not
    an object all read as `False` and raise nothing. Outside the mode, it is
    never read at all."""
    rebuttal_path = packageable.outcome.task_dir / "rebuttal.json"

    def _open(*, exhausted: bool = True) -> str:
        result = package(
            packageable.outcome,
            gh=lambda argv: sp.CompletedProcess(argv, 0, stdout="https://x/pull/9\n"),
            exhausted=exhausted,
            **packageable.kwargs,
        )
        assert result.pr_url == "https://x/pull/9"
        return (packageable.outcome.task_dir / "pr_body.md").read_text()

    # `head_moved: true`.
    rebuttal_path.write_text(json.dumps({"head_moved": True}))
    assert "HEAD moved after REVIEW" in _open()

    # `head_moved: false`.
    rebuttal_path.write_text(json.dumps({"head_moved": False}))
    assert "HEAD moved after REVIEW" not in _open()

    # No `rebuttal.json` at all.
    rebuttal_path.unlink()
    assert "HEAD moved after REVIEW" not in _open()

    # Not JSON.
    rebuttal_path.write_text("not json")
    assert "HEAD moved after REVIEW" not in _open()

    # JSON, but a list rather than an object.
    rebuttal_path.write_text(json.dumps([True]))
    assert "HEAD moved after REVIEW" not in _open()

    # `head_moved: true`, outside the `exhausted` mode: never read.
    rebuttal_path.write_text(json.dumps({"head_moved": True}))
    assert "HEAD moved after REVIEW" not in _open(exhausted=False)


def test_unpackaged_work_after_a_refused_package_says_so_and_spares_a_draft(
    packageable,
):
    """`push_unpackaged_work`'s `package_refusal` keyword says why PACKAGE
    refused the task, through `neutralize`, and never claims PACKAGE never
    ran. A text in which a credential is found is left out instead, and the
    commit says so. The guard refuses beside an `EXHAUSTED` row of this spec
    that already carries its own pull request, exactly as it refuses beside
    a `READY_FOR_REVIEW` one. Nothing else blocks it."""
    from saffron.phases.package import push_unpackaged_work

    remote = packageable.remote

    def _push(**extra):
        packageable.outcome.state = "EXHAUSTED"
        return push_unpackaged_work(
            packageable.outcome, **packageable.unpackaged_kwargs, **extra
        )

    # Before any earlier row: a mention and a closing keyword go through,
    # neutralized rather than raw.
    result = _push(package_refusal="conflicts; Fixes #1 @someone")
    assert result.pushed is True
    message = git(remote, "log", "-1", "--format=%B", "saffron/SA-0005")
    assert "PACKAGE refused it" in message
    assert "PACKAGE never ran" not in message
    assert "Fixes #1" not in message and "@someone" not in message
    assert "ixes #1" in message and "someone" in message

    # A refusal text holding a credential: left out, and said so.
    result = _push(package_refusal=f"leaked {FAKE_KEY}")
    assert result.pushed is True
    message = git(remote, "log", "-1", "--format=%B", "saffron/SA-0005")
    assert FAKE_KEY not in message
    assert "left out" in message

    # Four rows, each added right before its own push. `pushed_sha` is
    # seeded to the remote's current head: only `pushed` is compared below.
    other_run = packageable.ledger.create_run(packageable.repo_id, packageable.base)

    def _seed_row(spec_id: str, state: str, pr_url: str) -> None:
        head = remote_sha(str(remote), "saffron/SA-0005", cwd=packageable.work)
        task_id = packageable.ledger.create_task(
            other_run, spec_id, "s" * 40, branch=f"saffron/{spec_id}"
        )
        packageable.ledger.set_task_package(
            task_id, state, f"saffron/{spec_id}", head, pr_url
        )

    # 1: a REJECTED row of this spec.
    _seed_row("SA-0005", "REJECTED", "https://x/pull/2")
    assert _push().pushed is True

    # 2: an EXHAUSTED row of this spec with no pull request.
    _seed_row("SA-0005", "EXHAUSTED", "")
    assert _push().pushed is True

    # 3: another spec's drafted row.
    _seed_row("SA-0099", "EXHAUSTED", "https://x/pull/3")
    assert _push().pushed is True

    # 4: this spec's own drafted row, not ours to replace.
    _seed_row("SA-0005", "EXHAUSTED", "https://x/pull/4")
    result = _push()
    assert result.pushed is False
    assert "not ours to replace" in result.note


def _patched_open(target: str, fault: OSError, *, on_read: bool = False):
    """An `open` that raises `fault` for `target` alone and defers to the
    real one for every other path."""
    real_open = io.open

    class _FaultyHandle:
        def __enter__(self):
            return self

        def __exit__(self, *exc_info) -> bool:
            return False

        def read(self) -> str:
            raise fault

    def _open(path, *args, **kwargs):
        if str(path) != target:
            return real_open(path, *args, **kwargs)
        if on_read:
            return _FaultyHandle()
        raise fault

    return _open


def test_the_exemption_reader_answers_for_each_state_of_the_task_directory(tmp_path):
    """`read_revert_exempt` answers `[]` for a task directory with no
    `revert-exempt.json`, for no directory at all, and for a file older
    than `baseline.json`. A current file's list comes back unchanged,
    unsorted and repeating a name.

    A current file holding invalid JSON, zero bytes, undecodable bytes,
    the wrong JSON shape, or a directory at the path, raises
    `RevertExemptUnreadable` naming that path. A host failure opening or
    reading a current file escapes as the identical object raised."""
    task_dir = tmp_path / "SA-0001"

    # No directory at all.
    assert package_phase.read_revert_exempt(task_dir) == []

    task_dir.mkdir()
    # A directory with no baseline.json and no exemption file.
    assert package_phase.read_revert_exempt(task_dir) == []

    baseline = task_dir / "baseline.json"
    exempt = task_dir / "revert-exempt.json"

    def _set(path: Path, when: float) -> None:
        os.utime(path, (when, when))

    # A current file with no `baseline.json` at all: current regardless of
    # its own age, since there is no older record to compare it against.
    exempt.write_text(json.dumps(["t/test_none.py::test_old"]))
    _set(exempt, 1_000.0)
    assert package_phase.read_revert_exempt(task_dir) == ["t/test_none.py::test_old"]
    exempt.unlink()

    # Current for the same reason, so a damaged one raises.
    for payload in ("not json", "{}"):
        exempt.write_text(payload)
        _set(exempt, 1_000.0)
        with pytest.raises(package_phase.RevertExemptUnreadable):
            package_phase.read_revert_exempt(task_dir)
    exempt.unlink()
    exempt.mkdir()
    with pytest.raises(package_phase.RevertExemptUnreadable):
        package_phase.read_revert_exempt(task_dir)
    exempt.rmdir()

    base_when = 1_700_000_000.0
    baseline.write_text("{}")
    _set(baseline, base_when)

    # baseline.json exists, no exemption file yet.
    assert package_phase.read_revert_exempt(task_dir) == []

    unsorted_with_repeat = ["b::two", "a::one", "a::one"]
    exempt.write_text(json.dumps(unsorted_with_repeat))
    _set(exempt, base_when + 1)
    assert package_phase.read_revert_exempt(task_dir) == unsorted_with_repeat

    # Equal mtime is current: a same-instant write must not lose its list.
    _set(exempt, base_when)
    assert package_phase.read_revert_exempt(task_dir) == unsorted_with_repeat

    # Older than baseline.json: another cell's, read as no exemption.
    _set(exempt, base_when - 1)
    assert package_phase.read_revert_exempt(task_dir) == []

    # Older than baseline.json and damaged: still no exemption, never a
    # raise, since staleness is decided before the file is ever opened.
    exempt.write_text("not json")
    _set(exempt, base_when - 1)
    assert package_phase.read_revert_exempt(task_dir) == []

    exempt.write_text(json.dumps({}))
    _set(exempt, base_when - 1)
    assert package_phase.read_revert_exempt(task_dir) == []

    exempt.unlink()
    exempt.mkdir()
    _set(exempt, base_when - 1)
    assert package_phase.read_revert_exempt(task_dir) == []
    exempt.rmdir()

    # A current `[]` is a real, empty answer, not damage.
    exempt.write_text("[]")
    _set(exempt, base_when + 1)
    assert package_phase.read_revert_exempt(task_dir) == []

    # A `PackageError`, so an uncaught one still reads as one, and no
    # `ValueError`.
    assert issubclass(package_phase.RevertExemptUnreadable, package_phase.PackageError)
    assert not issubclass(package_phase.RevertExemptUnreadable, ValueError)

    def _assert_raises_naming_the_path() -> None:
        with pytest.raises(package_phase.RevertExemptUnreadable) as info:
            package_phase.read_revert_exempt(task_dir)
        assert str(exempt) in str(info.value)

    exempt.write_text("not json")
    _set(exempt, base_when + 1)
    _assert_raises_naming_the_path()

    exempt.write_bytes(b"")
    _set(exempt, base_when + 1)
    _assert_raises_naming_the_path()

    exempt.write_bytes(b"\xff\xfe\xfa")
    _set(exempt, base_when + 1)
    _assert_raises_naming_the_path()

    for value in ({}, "t.py::a", None, 3, ["t.py::a", 3], [3, "t.py::a"], [None]):
        exempt.write_text(json.dumps(value))
        _set(exempt, base_when + 1)
        _assert_raises_naming_the_path()

    exempt.unlink()
    exempt.mkdir()
    _set(exempt, base_when + 1)
    _assert_raises_naming_the_path()
    exempt.rmdir()

    exempt.write_text("[]")
    _set(exempt, base_when + 1)
    target = str(exempt)
    real_builtins_open, real_io_open = builtins.open, io.open

    for fault in (PermissionError(), OSError(errno.EIO, "open failed")):
        opener = _patched_open(target, fault)
        builtins.open, io.open = opener, opener
        try:
            with pytest.raises(type(fault)) as info:
                package_phase.read_revert_exempt(task_dir)
            assert info.value is fault
        finally:
            builtins.open, io.open = real_builtins_open, real_io_open

    # Gone between its `stat` and its `open`, it reads as no file.
    opener = _patched_open(target, FileNotFoundError())
    builtins.open, io.open = opener, opener
    try:
        assert package_phase.read_revert_exempt(task_dir) == []
    finally:
        builtins.open, io.open = real_builtins_open, real_io_open

    read_fault = OSError(errno.EIO, "read failed")
    opener = _patched_open(target, read_fault, on_read=True)
    builtins.open, io.open = opener, opener
    try:
        with pytest.raises(OSError) as info:
            package_phase.read_revert_exempt(task_dir)
        assert info.value is read_fault
    finally:
        builtins.open, io.open = real_builtins_open, real_io_open
