"""The spec-loop skill's driver: stack order, rebase fork points, staleness,
and the watch pattern. Real git in a temporary repo; `gh` is always injected."""

from __future__ import annotations

import argparse
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "spec_loop_driver",
    REPO / ".claude" / "skills" / "run-saffron-spec-loop" / "driver.py",
)
assert _SPEC is not None and _SPEC.loader is not None
driver = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = driver  # a dataclass resolves its annotations through it
_SPEC.loader.exec_module(driver)

# CONTEXT.md's **Terminal state**, spelled out apart from the ontology the driver
# reads, so a state added to or dropped from either one fails here.
TERMINAL_STATES = (
    "SCOPE_REVIEW",
    "PLAN_REJECTED",
    "EXHAUSTED",
    "READY_FOR_REVIEW",
    "MERGE_FAILED",
    "PREFLIGHT_FAILED",
    "NOT_IMPLEMENTED",
    "GATE_ERROR",
    "RATE_LIMITED",
    "SPEC_WITHHELD",
    "SPEC_DRAFTED",
    "PROVIDER_UNREACHABLE",
    "REBUTTAL_UNJUDGED",
    "REVIEW_INCOMPLETE",
)


def _row(
    spec_id: str,
    priority: int = 1,
    depends_on: tuple[str, ...] | list[str] = (),
    pr: int | None = 1,
    state: str | None = "READY_FOR_REVIEW",
):
    return driver.OrderRow(
        spec_id=spec_id,
        path=f"x/{spec_id}.md",
        priority=priority,
        depends_on=list(depends_on),
        state=state,
        pr=pr,
        branch=f"saffron/{spec_id}",
    )


def test_a_child_sits_directly_above_its_parent_ahead_of_an_earlier_sibling():
    # Snapshot order is A, B, C. Linked in that order, C sat above B and its
    # PR showed A's changes.
    rows = [_row("A", 1, pr=10), _row("B", 1, pr=11), _row("C", 2, ["A"], pr=12)]
    order, warnings = driver._stack_order(rows)
    assert [p.spec_id for p in order] == ["A", "C", "B"]
    assert warnings == []


def test_a_parent_of_waiting_children_runs_before_a_leaf_of_equal_priority():
    # Stack #251: SA-0080, parent of three, sorted after the leaf SA-0079 by
    # id, so once it ran nothing independent was left to run beside its review.
    rows = [
        _row("L", 3, state=None, pr=None),
        _row("P", 3, state=None, pr=None),
        _row("C1", 3, ["P"], state=None, pr=None),
        _row("C2", 3, ["P"], state=None, pr=None),
        _row("H", 2, state=None, pr=None),
    ]
    assert [p.spec_id for p in driver._sequence(rows)] == ["H", "P", "C1", "C2", "L"]


def test_a_parent_with_two_children_is_reported_not_hidden():
    rows = [_row("A", pr=10), _row("B", 2, ["A"], pr=11), _row("C", 2, ["A"], pr=12)]
    order, warnings = driver._stack_order(rows)
    assert [p.spec_id for p in order] == ["A", "B", "C"]
    # Not "will show A's changes": A is further down the stack, so #12's merge
    # base with B is A's head and its diff is C's own (measured on #249).
    assert warnings == [
        "C sits above its sibling B, not directly above its parent A; #12's diff "
        "is unaffected, and `rebase` would chain them if asked"
    ]


@pytest.mark.parametrize(
    ("rows", "below"),
    [
        (["B", "C"], "the trunk"),
        (["C", "B"], "saffron/C"),
    ],
)
def test_a_child_whose_parent_is_not_reviewable_is_reported(rows, below):
    # `link` corrects every base it finds wrong, so the child does not stay on
    # its parent's branch: it lands on whatever sits below it.
    made = {"B": _row("B", 2, ["A"], pr=11), "C": _row("C", pr=12)}
    order, warnings = driver._stack_order(
        [_row("A", state="EXHAUSTED", pr=None), *(made[r] for r in rows)]
    )
    assert [p.spec_id for p in order] == rows
    assert warnings == [
        f"B's parent A is not in the stack; `link` retargets #11 onto {below}, "
        "where it shows A's changes"
    ]


def _git(cwd, *args):
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def _commit(cwd, name, text):
    (cwd / name).write_text(text)
    _git(cwd, "add", name)
    _git(cwd, "commit", "-qm", name)
    return _git(cwd, "rev-parse", "HEAD")


@pytest.fixture(autouse=True)
def _off_a_loop_branch(monkeypatch):
    """A cell checks out `saffron/SA-NNNN`, so the item 157 guard would refuse
    every command these tests drive. Its own test sets the branch."""
    monkeypatch.setattr(driver, "_on_loop_branch", lambda: None)


@pytest.fixture
def empty_repo(tmp_path, monkeypatch):
    """A git repo on `main` with no commits, blind to the host's git config."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "config", "user.email", "t@example.com")
    _git(tmp_path, "config", "user.name", "t")
    return tmp_path


@pytest.fixture
def repo(empty_repo):
    """main at M0; `a` cut from M0; `b` a child of `a`; `c` a sibling cut from
    M0; main then advances to M1, and `d` is a sibling cut from M1."""
    tmp_path = empty_repo
    tips = {"M0": _commit(tmp_path, "base.txt", "base\n")}
    _git(tmp_path, "checkout", "-q", "-b", "a")
    tips["a"] = _commit(tmp_path, "a.txt", "a\n")
    _git(tmp_path, "checkout", "-q", "-b", "b")
    tips["b"] = _commit(tmp_path, "b.txt", "b\n")
    _git(tmp_path, "checkout", "-q", "-b", "c", tips["M0"])
    tips["c"] = _commit(tmp_path, "c.txt", "c\n")
    _git(tmp_path, "checkout", "-q", "main")
    tips["M1"] = _commit(tmp_path, "m1.txt", "m1\n")
    _git(tmp_path, "checkout", "-q", "-b", "d")
    tips["d"] = _commit(tmp_path, "d.txt", "d\n")
    _git(tmp_path, "checkout", "-q", "main")
    return tmp_path, tips


@pytest.mark.parametrize(
    ("lower", "upper", "spec_type", "ceiling"),
    [
        ("main", "a", "bug", 1300),
        ("a", "b", "feature", 3000),
        ("main", "c", "test", 4200),
    ],
    # Pinned, not derived: a re-measured ceiling is not a removed test, and
    # census reads the node id, not the row it was parametrized with.
    ids=["main-a-bug-300", "a-b-feature-600", "main-c-test-1000"],
)
def test_size_counts_a_branch_against_the_gates_own_ceiling(
    repo, lower, upper, spec_type, ceiling
):
    # Review commits took #247 from 294 to 367 lines against a bug's 300, and
    # `size` runs only in the cell (item 40). Each branch here adds one line.
    tmp, _tips = repo
    result = driver._size(lower, upper, spec_type, [], cwd=tmp)
    assert result.status == "pass"
    assert (
        result.summary
        == f"1 changed tokens within the {spec_type} ceiling of {ceiling}"
    )


def test_size_leaves_the_declared_test_paths_out_as_the_cells_gate_does(repo):
    # The loop's readout counted tests after SA-0274's gate stopped counting them.
    tmp, _tips = repo
    result = driver._size("a", "b", "feature", [], test_paths=["b.txt"], cwd=tmp)
    assert result.status == "pass"
    assert result.summary.startswith("0 changed tokens within the feature ceiling")
    assert "1 changed tokens under the declared test paths" in result.summary


def test_size_measures_a_parent_from_below_it_not_from_its_own_child(repo):
    # Every other loop branch was a candidate base, so a parent whose child had
    # been cut from it measured from its own tip: 0 changed lines.
    cwd, tips = repo
    a, b, c = _row("a"), _row("b", depends_on=["a"]), _row("c")
    for p in (a, b, c):
        p.branch = p.spec_id

    below_a = driver._bases_below("a", [a, b, c])
    assert below_a == []
    assert driver._own_base("a", below_a, "main", cwd) == tips["M0"]
    assert driver._own_base("a", ["b", "c"], "main", cwd) == tips["a"]  # the defect
    assert driver._bases_below("b", [a, b, c]) == ["a"]


def test_size_measures_a_branch_from_the_nearest_branch_it_was_cut_or_rebased_from(
    repo,
):
    # Stack #251's siblings were chained before they merged, and measured from
    # trunk SA-0080 counted SA-0078 to SA-0079 as well: 802 lines, not 367.
    cwd, tips = repo
    assert driver._own_base("b", ["a", "c"], "main", cwd) == tips["a"]  # a child
    assert driver._own_base("c", ["a", "b"], "main", cwd) == tips["M0"]  # a sibling
    assert driver._own_base("d", ["a", "b", "c"], "main", cwd) == tips["M1"]

    layers = driver._layers(["a", "b", "c", "d"], "main", cwd, prefix="")
    ok, messages = driver._apply_layers(layers, cwd)
    assert ok, messages
    chained_c = _git(cwd, "rev-parse", "c")
    assert driver._own_base("d", ["a", "b", "c"], "main", cwd) == chained_c


def test_a_fork_point_is_the_newer_of_the_two_merge_bases(repo):
    cwd, tips = repo
    assert driver._fork_point("b", "a", "main", cwd) == tips["a"]
    assert driver._fork_point("c", "b", "main", cwd) == tips["M0"]
    # The trunk-side merge-base, not the one with the layer below: `c` was cut
    # from M0, and replaying from there would carry M1's commits into `d`.
    assert driver._fork_point("d", "c", "main", cwd) == tips["M1"]


def test_rebase_chains_siblings_onto_the_new_trunk_and_keeps_each_layers_content(repo):
    cwd, _tips = repo
    layers = driver._layers(["a", "b", "c", "d"], "main", cwd, prefix="")
    ok, messages = driver._apply_layers(layers, cwd)
    assert ok, messages
    assert messages == [f"{b}: identical" for b in ("a", "b", "c", "d")]
    for lower, upper, own in (
        ("main", "a", "a.txt"),
        ("a", "b", "b.txt"),
        ("b", "c", "c.txt"),
        ("c", "d", "d.txt"),
    ):
        _git(cwd, "merge-base", "--is-ancestor", lower, upper)
        assert _git(cwd, "diff", "--name-only", lower, upper) == own
    assert _git(cwd, "rev-parse", "--abbrev-ref", "HEAD") == "main"


def test_a_conflict_restores_every_branch(repo):
    cwd, tips = repo
    _git(cwd, "checkout", "-q", "-b", "e", tips["M0"])
    _commit(cwd, "a.txt", "not a\n")
    _git(cwd, "checkout", "-q", "main")
    before = {b: _git(cwd, "rev-parse", b) for b in ("a", "e")}

    ok, messages = driver._apply_layers(
        driver._layers(["a", "e"], "main", cwd, prefix=""), cwd
    )

    assert not ok
    assert "every branch is restored" in messages[0]
    assert {b: _git(cwd, "rev-parse", b) for b in ("a", "e")} == before
    assert _git(cwd, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert not (cwd / ".git" / "rebase-merge").exists()


def test_a_branch_checked_out_in_another_worktree_is_refused_before_anything_moves(
    repo,
):
    # Its rebase failed as if on a conflict, and the restore then raised on it,
    # leaving HEAD detached with nothing said.
    cwd, _tips = repo
    _git(cwd, "worktree", "add", "-q", str(cwd.with_name(cwd.name + "-wt")), "c")
    before = {b: _git(cwd, "rev-parse", b) for b in ("a", "c", "d")}

    ok, messages = driver._apply_layers(
        driver._layers(["a", "c", "d"], "main", cwd, prefix=""), cwd
    )

    assert not ok
    assert messages[0].startswith("c is checked out in ")
    assert {b: _git(cwd, "rev-parse", b) for b in ("a", "c", "d")} == before
    assert _git(cwd, "rev-parse", "--abbrev-ref", "HEAD") == "main"


def test_restore_resets_every_branch_it_can_and_names_the_one_it_cannot(repo):
    cwd, tips = repo
    layers = driver._layers(["a", "c"], "main", cwd, prefix="")
    for branch in ("a", "c"):
        _git(cwd, "branch", "-f", branch, tips["M1"])
    _git(cwd, "worktree", "add", "-q", str(cwd.with_name(cwd.name + "-wt")), "a")

    failed = driver._restore(layers, "main", cwd)

    assert len(failed) == 1 and failed[0].startswith("a: ")
    assert _git(cwd, "rev-parse", "c") == tips["c"]
    assert _git(cwd, "rev-parse", "--abbrev-ref", "HEAD") == "main"


def test_a_local_branch_that_differs_from_the_recorded_tip_is_refused(repo):
    cwd, tips = repo
    layers = driver._layers(["a", "c"], "main", cwd, prefix="")
    _git(cwd, "branch", "-f", "c", tips["M0"])
    ok, messages = driver._apply_layers(layers, cwd)
    assert not ok
    assert messages[0].startswith("local c is")


def test_neighbours_that_both_append_to_one_file_are_reported_as_a_conflict(repo):
    # Two siblings both appended `## 34.` to the backlog, and each PR page
    # looked clean after `link` retargeted it.
    cwd, tips = repo
    for branch in ("x", "y"):
        _git(cwd, "checkout", "-q", "-b", branch, tips["M0"])
        _commit(cwd, "base.txt", f"base\n## 34. {branch}\n")
    _git(cwd, "checkout", "-q", "main")

    assert driver._merge_conflicts("a", "c", cwd) == []
    conflicts = driver._merge_conflicts("x", "y", cwd)
    assert conflicts and all(line.startswith("CONFLICT") for line in conflicts)
    assert "base.txt" in conflicts[0]


def test_stack_names_a_top_layer_that_conflicts_only_with_the_bottom_one(
    repo, monkeypatch, capsys
):
    # b-2e7c4d: SA-0185 and SA-0150 each merged cleanly with their neighbour
    # off `main`, and the rebase onto SA-0164 below them then conflicted.
    cwd, tips = repo
    for branch, name, text in (
        ("x", "base.txt", "base\nx\n"),
        ("y", "y.txt", "y\n"),
        ("z", "base.txt", "base\nz\n"),
    ):
        _git(cwd, "checkout", "-q", "-b", f"saffron/{branch}", tips["M0"])
        tip = _commit(cwd, name, text)
        _git(cwd, "update-ref", f"refs/remotes/origin/saffron/{branch}", tip)
    _git(cwd, "checkout", "-q", "main")
    rows = [_row("x", pr=10), _row("y", pr=11), _row("z", pr=12)]
    monkeypatch.setattr(driver, "REPO", cwd)
    monkeypatch.setattr(driver, "_load", lambda: rows)
    # The default `cwd` is bound at import, so every merge is sent to this repo.
    merge = driver._merge_conflicts
    monkeypatch.setattr(
        driver, "_merge_conflicts", lambda a, b, _cwd=None: merge(a, b, cwd)
    )

    assert driver.cmd_stack(argparse.Namespace(execute=False, top=None)) == 0

    out = capsys.readouterr().out
    assert (
        "saffron/z does not merge cleanly onto the layers below it, first at saffron/x:"
        in out
    )
    assert "saffron/y does not merge cleanly" not in out
    assert "every layer merges cleanly" not in out


def test_a_gone_spec_an_edited_spec_and_a_merged_or_closed_pr_make_the_order_stale(
    tmp_path,
):
    from saffron.intake import load_spec

    source = sorted((REPO / ".saffron" / "specs").rglob("SA-*.md"))[0]
    spec = tmp_path / source.name
    shutil.copy(source, spec)
    sha = load_spec(spec)[1]
    rows = [
        driver.OrderRow("A", str(tmp_path / "gone.md"), 1),
        driver.OrderRow("B", str(spec), 1, spec_sha="0" * len(sha)),
        driver.OrderRow("C", str(spec), 1, spec_sha=sha, pr=5),
        driver.OrderRow("D", str(spec), 1, spec_sha=sha, pr=6),
        driver.OrderRow("E", str(spec), 1, spec_sha=sha, pr=7),
    ]
    states = {5: "MERGED", 6: "OPEN", 7: "CLOSED"}
    reasons = driver._stale(rows, pr_state=states.get)
    assert reasons == [
        f"A: {tmp_path / 'gone.md'} is gone",
        "B: the spec changed after the snapshot",
        "C: #5 is MERGED",
        "E: #7 is CLOSED",
    ]


def test_the_watch_pattern_matches_every_terminal_state_after_a_padded_spec_id():
    pattern = re.compile(driver.watch_pattern())
    for state in TERMINAL_STATES:
        assert pattern.search(f"SA-0077    {state}  https://github.com/o/r/pull/1"), (
            state
        )
    assert pattern.search("IMPLEMENT: 1 commit(s), $1.48 spent")
    assert not pattern.search("agent: thinking")


def test_the_watch_pattern_ignores_state_names_inside_the_agents_own_lines():
    # SA-0084's agent grepped for SCOPE_REVIEW and the Monitor fired on it.
    pattern = re.compile(driver.watch_pattern())
    assert not pattern.search(
        'agent: Grep {"pattern": "SCOPE_REVIEW|PhaseStart|detail=", "path": "/work"}'
    )
    assert pattern.search("READY_FOR_REVIEW: $2.82 spent, session 7b45a3b7")
    assert not pattern.search('agent: Grep {"pattern": "Traceback", "path": "/work"}')
    assert pattern.search("Traceback (most recent call last):")


def test_editing_a_spec_with_an_open_pull_request_names_what_it_refuses(
    tmp_path, monkeypatch
):
    """Item 137. The bare "the spec changed after the snapshot" line said
    nothing about the cost: the next `snapshot --force` holds the spec out of
    the order, refuses every dependent, and drops its pull request from the
    stack. It cost two pull requests on 2026-09-16, because the operator edited
    a spec after reading its review, which is the normal thing to do."""
    spec = tmp_path / "SA-0088.md"
    spec.write_text("---\nid: SA-0088\n---\n")
    monkeypatch.setattr(driver, "REPO", tmp_path)
    monkeypatch.setattr(
        "saffron.intake.load_spec", lambda _p: (object(), "the-new-sha")
    )

    parent = _row("SA-0088", pr=277)
    parent.path = "SA-0088.md"
    parent.spec_sha = "the-sha-its-task-ran-at"
    child = _row("SA-0089", depends_on=["SA-0088"], pr=None, state=None)
    grandchild = _row("SA-0091", depends_on=["SA-0089"], pr=None, state=None)
    for row in (child, grandchild):
        row.path = "SA-0088.md"
        row.spec_sha = "the-new-sha"

    # A second-position dependency is refused too: `scheduler._refuse` loops
    # the whole list and `_order` admits only when *all* are in, so walking
    # `depends_on[0]` would leave this one unnamed.
    second = _row("SA-0093", depends_on=["SA-0000", "SA-0088"], pr=None, state=None)
    # Already ran, so `_carried` keeps it and `_order` admits it — it is not
    # refused, and neither is its own child.
    ran = _row("SA-0094", depends_on=["SA-0088"], pr=278)
    under_ran = _row("SA-0095", depends_on=["SA-0094"], pr=None, state=None)
    for row in (second, ran, under_ran):
        row.path = "SA-0088.md"
        row.spec_sha = "the-new-sha"

    rows = [parent, child, grandchild, second, ran, under_ran]
    traps = driver._edit_traps(rows, lambda _n: "OPEN")

    assert len(traps) == 1
    assert "SA-0089" in traps[0] and "SA-0091" in traps[0]  # both, transitively
    assert "SA-0093" in traps[0]  # named second, refused all the same
    assert "SA-0094" not in traps[0]  # it ran; nothing refuses it
    assert "SA-0095" not in traps[0]  # nor its child, which stacks on a kept row
    assert "#277" in traps[0]
    assert "item 137" in traps[0]

    # A merged pull request is the ordinary re-queue, not the trap.
    assert driver._edit_traps([parent, child, grandchild], lambda _n: "MERGED") == []


def test_every_progress_line_the_cli_prints_reaches_the_watcher():
    """Item 139's other half. `SALVAGE` was missing and so were `SCOPE` and
    `REPAIR`, and nothing held the two lists together — the same reason
    `watch_pattern` reads the ontology's terminal states rather than copying
    them. `events.LineLabel` is the closed set of progress-line prefixes."""
    from typing import get_args

    from saffron.events import LineLabel

    pattern = re.compile(driver.watch_pattern())
    for label in get_args(LineLabel):
        assert pattern.search(f"{label}: something happened"), label


def test_the_watch_pattern_shows_the_line_the_cli_prints_when_a_cell_raises():
    # Item 158: the Monitor showed a teardown line and hid the error that ended the cell.
    cli = (Path(driver.REPO) / "saffron" / "cli.py").read_text()
    prefixes = set(re.findall(r'print\(f"([a-z]+: )\{type\(broke\)', cli))
    assert prefixes == {"saffron: "}
    pattern = re.compile(driver.watch_pattern())
    [prefix] = prefixes
    assert pattern.search(f"{prefix}CellRuntimeError: invalid network name: x")
    assert not pattern.search('agent: Bash {"command": "echo saffron: x"}')


def test_the_watch_pattern_shows_whether_a_salvage_recovered_anything():
    # Item 139: the Monitor showed `IMPLEMENT: cut off at the turn ceiling with
    # nothing committed — spending one turn to salvage it` and then nothing, so
    # whether the cell had anything left to gate was invisible.
    pattern = re.compile(driver.watch_pattern())
    assert pattern.search("SALVAGE: recovered 1 commit(s), $7.96 spent")
    assert pattern.search("SALVAGE: cut off and could not be salvaged, $8.39 spent")
    assert not pattern.search('agent: Bash {"command": "echo SALVAGE: 1"}')


def test_size_measures_from_a_parent_the_order_does_not_carry(monkeypatch):
    """Item 138, whose cause is item 137. A spec whose text moved while its
    pull request was open is held out of the order entirely, so the order-only
    lookup returned no base and `size` measured from the default branch —
    counting the parent's whole diff as the child's. `SA-0089` read 776 of a
    600 ceiling for a branch that was 477."""
    from saffron.intake import Spec

    def _spec_with(spec_id, depends_on):
        spec = object.__new__(Spec)
        object.__setattr__(spec, "id", spec_id)
        object.__setattr__(spec, "depends_on", list(depends_on))
        return spec

    known = {
        "SA-0088": _spec_with("SA-0088", []),
        "SA-0089": _spec_with("SA-0089", ["SA-0088"]),
        "SA-0091": _spec_with("SA-0091", ["SA-0089"]),
    }
    monkeypatch.setattr(driver, "_known_specs", lambda: known)

    # The order carries only the child: its parent was held out (item 137).
    orphaned = [_row("SA-0089", depends_on=["SA-0088"])]
    assert driver._bases_below("SA-0089", orphaned) == ["saffron/SA-0088"]

    # Two deep, and still nearest first.
    assert driver._bases_below(
        "SA-0091", [_row("SA-0091", depends_on=["SA-0089"])]
    ) == [
        "saffron/SA-0089",
        "saffron/SA-0088",
    ]

    # A spec with no parent still measures from the trunk.
    assert driver._bases_below("SA-0088", [_row("SA-0088")]) == []


def test_the_watch_pattern_shows_the_lines_that_decide_a_turn_ceiling():
    # SA-0087: a turn-ceiling line reads as non-terminal, and only the `budget:`
    # line after it said nothing could be salvaged. The Monitor never showed it.
    pattern = re.compile(driver.watch_pattern())
    assert pattern.search(
        "budget: $8.39 of $8.00 — cut off at the turn ceiling with nothing "
        "committed, no room left to salvage"
    )
    assert pattern.search("PLAN: accepted, sha256 ff246b44a498")
    assert not pattern.search('agent: Bash {"command": "echo budget: 1"}')


def test_the_driver_reads_every_terminal_state_from_the_ontology():
    assert sorted(driver.terminal_states()) == sorted(TERMINAL_STATES)


def test_next_says_when_the_spec_it_names_is_cut_from_a_reviewed_parent():
    parent = _row("A", pr=10)
    parent.reviewed_sha = "r" * 40
    child = _row("B", 2, ["A"], pr=None, state=None)
    sibling = _row("C", 2, pr=None, state=None)
    heads = {"saffron/A": "r" * 40}

    chosen, note = driver._next_spec(
        [parent, child, sibling], again=False, head_of=heads.get
    )
    assert chosen is child
    assert note == "B is cut from A at rrrrrrrr, whose review ended there"

    chosen, note = driver._next_spec([parent, sibling], again=False)
    assert chosen is sibling
    assert note is None


def test_next_passes_over_a_child_until_its_parents_review_is_marked_ended():
    # Stack #251 named a child before its parent's review was pushed. Run 8
    # (b-4589be) named SA-0102 after some of SA-0101's review commits were pushed.
    parent = _row("A", pr=10)
    parent.pushed_sha = "p" * 40
    child = _row("B", 2, ["A"], pr=None, state=None)
    sibling = _row("C", 2, pr=None, state=None)
    heads = {"saffron/A": "r" * 40}
    waits = "B waits on A's review: `reviewed A` marks it ended after its last push"

    chosen, note = driver._next_spec(
        [parent, child, sibling], again=False, head_of=heads.get
    )
    assert (chosen, note) == (sibling, waits)
    chosen, note = driver._next_spec([parent, child], again=False, head_of=heads.get)
    assert (chosen, note) == (None, waits)

    parent.reviewed_sha = "r" * 40
    heads["saffron/A"] = "s" * 40
    chosen, note = driver._next_spec([parent, child], again=False, head_of=heads.get)
    assert chosen is None
    assert note == (
        "B waits on A: its branch is not at the reviewed rrrrrrrr, "
        "so `reviewed A` again"
    )

    heads["saffron/A"] = "r" * 40
    chosen, _note = driver._next_spec([parent, child], again=False, head_of=heads.get)
    assert chosen is child


def test_reviewed_marks_the_pushed_head_a_child_is_cut_from(loop, monkeypatch, capsys):
    first, second, *_ = loop.ids
    driver._save([loop.row(0, state="READY_FOR_REVIEW", pr=10), loop.row(1)])
    monkeypatch.setattr(driver, "_origin_head", lambda branch: "r" * 40)

    assert driver.cmd_reviewed(argparse.Namespace(spec_id=first)) == 0
    assert driver._load()[0].reviewed_sha == "r" * 40
    assert "review ended at rrrrrrrr" in capsys.readouterr().out
    assert driver.cmd_reviewed(argparse.Namespace(spec_id=second)) == 1
    assert "no reviewable pull request" in capsys.readouterr().err


def test_next_says_a_waiting_child_is_all_that_is_left(monkeypatch, capsys):
    parent = _row("A", pr=10)
    parent.pushed_sha = "p" * 40
    child = _row("B", 2, ["A"], pr=None, state=None)
    monkeypatch.setattr(driver, "_load", lambda: [parent, child])
    monkeypatch.setattr(driver, "_stale", lambda rows: [])
    monkeypatch.setattr(driver, "_origin_head", lambda branch: "p" * 40)

    assert driver.cmd_next(argparse.Namespace(again=False)) == 1
    err = capsys.readouterr().err
    assert "B waits on A's review" in err
    assert "nothing untouched left" not in err


def test_status_says_which_reviewable_branches_carry_pushed_review_commits(
    tmp_path, monkeypatch, capsys
):
    # Item 14: `status` showed `READY_FOR_REVIEW #243` either way, so it could
    # not answer "what is left to review?".
    reviewed, unreviewed, unrecorded = _row("A", pr=10), _row("B", pr=11), _row("C")
    reviewed.pushed_sha = unreviewed.pushed_sha = "p" * 40
    heads = {"saffron/A": "r" * 40, "saffron/B": "p" * 40}
    (order := tmp_path / "order.json").write_text("[]")
    monkeypatch.setattr(driver, "ORDER", order)
    monkeypatch.setattr(driver, "_load", lambda: [reviewed, unreviewed, unrecorded])
    monkeypatch.setattr(driver, "_stale", lambda rows: [])
    monkeypatch.setattr(driver, "_origin_head", heads.get)
    monkeypatch.setattr(driver, "_pr_state", lambda _number: "OPEN")

    assert driver.cmd_status(argparse.Namespace()) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].endswith("#10    reviewed rrrrrrrr")
    assert lines[1].endswith("#11    no review commits pushed")
    assert lines[2].endswith("#1   ")


def _rate_limited(spec_id: str):
    row = _row(spec_id, pr=None, state=None)
    row.last_state = "RATE_LIMITED"
    return row


def _dropped(spec_id: str):
    row = _row(spec_id, pr=None, state=None)
    row.dropped = "operator's call"
    return row


@pytest.mark.parametrize(
    ("parent", "why"),
    [
        (_rate_limited("A"), "RATE_LIMITED"),
        (_row("A", state="EXHAUSTED", pr=None), "EXHAUSTED"),
        (_dropped("A"), "dropped"),
    ],
)
def test_next_holds_back_a_child_whose_parent_has_no_reviewable_branch(parent, why):
    # `saffron cell` runs no `depends_on` refusal, and a parent with no waiting
    # task leaves the child's worktree cut from main, without a word.
    child = _row("B", 2, ["A"], pr=None, state=None)
    sibling = _row("C", 2, pr=None, state=None)

    chosen, note = driver._next_spec([parent, child, sibling], again=False)
    assert chosen is sibling
    assert note == (
        f"held back B: its parent A is {why}, so a cell would cut it from main"
    )

    chosen, note = driver._next_spec([parent, child], again=False)
    assert chosen is None


@pytest.fixture(autouse=True)
def _no_reconcile(monkeypatch):
    """`next` and `snapshot` reconcile the host's own ledger first, which a
    unit test must never read or write."""
    monkeypatch.setattr(driver, "_reconcile_first", lambda: None)
    # `snapshot` reads the host's ledger for follow-ups, unless a test points it elsewhere.
    monkeypatch.setattr(driver, "_follow_up_rows", lambda _known: [], raising=False)
    monkeypatch.setattr(
        driver, "_recorded_predecessors", lambda _ids: {}, raising=False
    )


_FOLLOW_UP_ROWS = getattr(driver, "_follow_up_rows", None)
_RECORDED_PREDECESSORS = getattr(driver, "_recorded_predecessors", None)


@pytest.fixture
def loop(tmp_path, monkeypatch):
    """Four real specs in a scratch repo root, the driver pointed at it, and
    `gh` answering #10 OPEN and #11 MERGED."""
    from saffron.intake import load_spec

    specs_dir = tmp_path / ".saffron" / "specs"
    specs_dir.mkdir(parents=True)
    paths = []
    for source in sorted((REPO / ".saffron" / "specs" / "done").glob("SA-*.md"))[:4]:
        shutil.copy(source, specs_dir / source.name)
        paths.append(specs_dir / source.name)
    loaded = [load_spec(p) for p in paths]

    monkeypatch.setattr(driver, "REPO", tmp_path)
    monkeypatch.setattr(driver, "STATE_DIR", tmp_path / ".saffron-loop")
    monkeypatch.setattr(driver, "ORDER", tmp_path / ".saffron-loop" / "order.json")
    monkeypatch.setattr(driver, "BATCHES", tmp_path / "batches")
    monkeypatch.setattr(
        driver, "_gh_pr_field", lambda n, _name: {10: "OPEN", 11: "MERGED"}[n]
    )

    def row(i, **recorded):
        spec, sha = loaded[i]
        recorded.setdefault("spec_sha", sha)
        return driver.OrderRow(
            spec.id,
            str(paths[i].relative_to(tmp_path)),
            spec.priority,
            branch=f"saffron/{spec.id}",
            **recorded,
        )

    def scan_returns(*indices):
        scanned = [SimpleNamespace(spec=loaded[i][0], path=paths[i]) for i in indices]
        seen = {}

        def scan(*, loop_branches):
            seen["loop_branches"] = loop_branches
            return scanned, []

        monkeypatch.setattr(driver, "_scan", scan)
        return seen

    return SimpleNamespace(
        ids=[spec.id for spec, _sha in loaded],
        row=row,
        scan_returns=scan_returns,
        root=tmp_path,
    )


def test_snapshot_shows_each_specs_title_and_budget_and_counts_every_root(loop, capsys):
    # The operator saw no queue before the first cell, and the note said "3
    # spec(s) declare no depends_on" of four that did.
    loop.scan_returns(0, 1, 2, 3)

    assert (
        driver.cmd_snapshot(argparse.Namespace(force=False, new=False, add=None)) == 0
    )

    out = capsys.readouterr().out
    for title in (
        "Define a factory ontology",
        "The size core gate is specified but not implemented",
        "An attempt's identity is recorded nowhere",
        "The anti-gaming gate is declared, parsed, and enforced by nothing",
    ):
        assert title in out
    assert "$28.50" in out  # 10 + 8 + 6 + 4.5, the four specs' budget_usd
    assert "4 specs declare no depends_on" in out
    assert out.count("  risk=") == 4  # item 5's table asked for it


def test_a_child_is_admitted_once_its_edited_parent_is_kept(loop):
    """The other half of item 137, and the half that actually stranded two
    specs. `build_queue` refuses a child whose parent has no task at its
    current sha; `_order` admits such a refusal only when every `depends_on`
    is already admitted. Holding the parent out left the child refused with
    nowhere to go — keeping it admits both."""
    parent_id, _sibling, _merged, _new = loop.ids
    child = driver.REPO / ".saffron" / "specs" / "SA-9999-child.md"
    child.write_text(
        "---\n"
        "id: SA-9999\n"
        "title: a child of the edited spec\n"
        "type: bug\n"
        "priority: 3\n"
        f"depends_on: [{parent_id}]\n"
        "touches:\n  - saffron/cli.py\n"
        "budget_usd: 5\nmax_attempts: 3\nmax_turns: 40\nrisk: standard\n"
        "acceptance:\n"
        "  - claim: it does the thing\n"
        "    witness: tests/test_cli.py::test_it\n"
        "---\n\n## Context\n\nnothing\n"
    )
    refusal = SimpleNamespace(
        path=child,
        reason=f"depends_on {parent_id} has no task at its current spec_sha",
    )
    held = loop.row(0, state="READY_FOR_REVIEW", pr=10, spec_sha="edited")

    # Held out, as it was: the child has no admitted parent and is stranded.
    ordered, stranded = driver._order([], [refusal], [], frozenset({parent_id}))
    assert [p.spec_id for p in ordered] == []
    assert stranded == [child]

    # Kept: the parent is admitted, so the child is too.
    ordered, stranded = driver._order([], [refusal], [held], frozenset())
    assert [p.spec_id for p in ordered] == [parent_id, "SA-9999"]
    assert stranded == []


def test_a_child_with_one_parent_in_the_order_and_one_merged_is_admitted(loop):
    # Run 44: SA-0277 depends on SA-0276, in the order, and on merged SA-0271.
    # Only the in-order parent counted, so the whole chain was stranded.
    parent_id, _sibling, _merged, _new = loop.ids
    done = driver.REPO / ".saffron" / "specs" / "done"
    done.mkdir()
    (done / "SA-8888-merged.md").write_text("merged\n")
    child = driver.REPO / ".saffron" / "specs" / "SA-9999-child.md"
    child.write_text(
        "---\n"
        "id: SA-9999\n"
        "title: a child of a queued and a merged spec\n"
        "type: bug\n"
        "priority: 3\n"
        f"depends_on: [{parent_id}, SA-8888]\n"
        "touches:\n  - saffron/cli.py\n"
        "budget_usd: 5\nmax_attempts: 3\nmax_turns: 40\nrisk: standard\n"
        "acceptance:\n"
        "  - claim: it does the thing\n"
        "    witness: tests/test_cli.py::test_it\n"
        "---\n\n## Context\n\nnothing\n"
    )
    refusal = SimpleNamespace(
        path=child,
        reason=f"depends_on {parent_id} has no task at its current spec_sha",
    )
    held = loop.row(0, state=None, pr=None)

    ordered, stranded = driver._order([], [refusal], [held], frozenset())
    assert [p.spec_id for p in ordered] == [parent_id, "SA-9999"]
    assert stranded == []

    # A parent neither in the order nor merged still strands the child.
    (done / "SA-8888-merged.md").unlink()
    ordered, stranded = driver._order([], [refusal], [held], frozenset())
    assert stranded == [child]


def test_a_resnapshot_keeps_the_outcome_of_a_spec_edited_while_its_pr_is_open(
    loop, capsys
):
    """Item 137. Holding the row out lost its recorded outcome with it: the
    spec left the order, so `stack` printed a stack missing that pull request —
    which would have retargeted a child off its parent onto the default branch.
    It is kept now, at the sha its task ran at, and the edit is recorded as
    acknowledged rather than leaving the order permanently stale."""
    edited, sibling, _merged, _new = loop.ids
    driver._save(
        [loop.row(0, state="READY_FOR_REVIEW", pr=10, spec_sha="edited"), loop.row(1)]
    )
    seen = loop.scan_returns(0, 1)

    assert driver.cmd_snapshot(argparse.Namespace(force=True, new=False, add=None)) == 0

    rows = driver._load()
    kept = {p.spec_id: p for p in rows}
    assert edited in kept  # the row, and #10 with it
    assert kept[edited].state == "READY_FOR_REVIEW"
    assert kept[edited].pr == 10
    assert kept[edited].spec_sha == "edited"  # the sha its task ran at, not the edit
    assert kept[edited].edited_sha  # and the edit, acknowledged
    assert sibling in kept
    assert "#10 is still open" in capsys.readouterr().out
    assert seen["loop_branches"] == {f"saffron/{edited}", f"saffron/{sibling}"}

    # The order is not stale on its account, so `next` is not deadlocked by a
    # spec that cannot be re-queued until its pull request closes.
    assert [r for r in driver._stale(rows) if edited in r] == []

    # And it is not re-run: it carries a recorded outcome, so it is not pending.
    assert not kept[edited].pending

    # Edited a second time, it is stale again — the acknowledgement is of one
    # edit, not of the file.
    spec_file = driver.REPO / kept[edited].path
    spec_file.write_text(spec_file.read_text() + "\nA second edit.\n")
    assert [r for r in driver._stale(rows) if edited in r] != []


def test_a_spec_the_order_names_that_will_not_parse_is_a_stale_row_not_a_traceback(
    loop, capsys
):
    """Item 151. `status` printed its whole table, then died on `SpecError`
    with no spec named. `next` and `snapshot --force` died the same way."""
    broken, sibling, _merged, _new = loop.ids
    driver._save([loop.row(0, state="READY_FOR_REVIEW", pr=10), loop.row(1)])
    spec_file = driver.REPO / driver._load()[0].path
    spec_file.write_text("---\nid: [unclosed\n  title: x: y\n---\n")

    assert driver.cmd_status(argparse.Namespace()) == 1
    out, err = capsys.readouterr()
    assert sibling in out  # the other rows still report
    assert f"{broken}: " in out and "does not parse" in out
    assert broken in err

    assert driver.cmd_next(argparse.Namespace(again=False)) == 1
    assert "does not parse" in capsys.readouterr().err

    loop.scan_returns(1)
    assert driver.cmd_snapshot(argparse.Namespace(force=True, new=False, add=None)) == 0
    assert "#10 is still open" in capsys.readouterr().out
    kept = {p.spec_id: p for p in driver._load()}
    assert kept[broken].pr == 10 and kept[broken].edited_sha == ""


def test_a_resnapshot_looks_past_only_the_loops_own_open_prs():
    # Hiding every open PR also hid step 5's backlog PR from the conflict set.
    import json

    listed = [
        {"number": 10, "headRefName": "saffron/SA-0001", "files": []},
        {"number": 20, "headRefName": "joel/backlog", "files": []},
    ]

    def gh(argv):
        return subprocess.CompletedProcess(
            argv, 0, stdout=json.dumps(listed), stderr=""
        )

    hiding = driver._hiding(gh, frozenset({"saffron/SA-0001"}))
    assert json.loads(hiding(["gh", "pr", "list"]).stdout) == [listed[1]]


def test_record_keeps_what_package_pushed_and_says_what_the_cell_spent(
    loop, monkeypatch, capsys
):
    # SA-0080 finished at $7.55 against a $6 budget and nothing on the way out
    # said so; `next` needs the pushed sha to tell a reviewed parent apart. A
    # real ledger: `tasks_by_spec` rows carry neither, and dicts hid that.
    from saffron.ledger import Ledger

    spec_id = loop.ids[0]
    driver._save([loop.row(0)])
    sha = driver._load()[0].spec_sha
    ledger = Ledger(loop.root / "ledger.db")
    repo_id = ledger.upsert_repo("r", "git@github.com:o/r.git", "/mirror", "policy")
    task_id = ledger.create_task(
        ledger.create_run(repo_id, "b" * 40), spec_id, sha, "saffron/X", budget_usd=6.0
    )
    attempt_id = ledger.open_attempt(task_id, "IMPLEMENT")
    ledger.close_attempt(
        attempt_id,
        session_id=None,
        subtype="success",
        terminal_reason=None,
        num_turns=1,
        cost_usd_est=7.55,
    )
    ledger.set_task_state(task_id, "PACKAGE")
    ledger.set_task_package(
        task_id,
        "READY_FOR_REVIEW",
        "saffron/X",
        "p" * 40,
        "https://github.com/o/r/pull/247",
    )
    monkeypatch.setattr(driver, "_ledger_and_repo", lambda: (ledger, repo_id, "url"))

    assert driver.cmd_record(argparse.Namespace(spec_id=spec_id, all=False)) == 0
    assert driver._load()[0].pushed_sha == "p" * 40
    assert capsys.readouterr().out == (
        f"{spec_id}  READY_FOR_REVIEW  #247  $7.55 of $6.00\n"
        "lenses: none recorded for this spec's latest run\n"
    )


def test_record_all_records_every_pending_spec_a_batch_ran(loop, monkeypatch, capsys):
    # b-cab612: a batch decided four tasks and `stack` saw one reviewable pull
    # request until the delegate ran `record` for each by hand.
    from saffron.ledger import Ledger

    driver._save([loop.row(0), loop.row(1), loop.row(2)])
    rows = driver._load()
    path = loop.root / "ledger.db"
    ledger = Ledger(path)
    repo_id = ledger.upsert_repo("r", "git@github.com:o/r.git", "/mirror", "policy")
    run_id = ledger.create_run(repo_id, "b" * 40)
    for i, number in ((0, 247), (1, 248)):
        task_id = ledger.create_task(
            run_id, rows[i].spec_id, rows[i].spec_sha, "saffron/X", budget_usd=6.0
        )
        ledger.set_task_state(task_id, "PACKAGE")
        ledger.set_task_package(
            task_id,
            "READY_FOR_REVIEW",
            "saffron/X",
            "p" * 40,
            f"https://github.com/o/r/pull/{number}",
        )
    ledger.close()
    monkeypatch.setattr(
        driver, "_ledger_and_repo", lambda: (Ledger(path), repo_id, "url")
    )

    assert driver.cmd_record(argparse.Namespace(spec_id=None, all=True)) == 0
    recorded = {p.spec_id: p for p in driver._load()}
    assert recorded[rows[0].spec_id].pr == 247
    assert recorded[rows[1].spec_id].pr == 248
    assert recorded[rows[2].spec_id].pending
    assert f"{rows[2].spec_id}  not run" in capsys.readouterr().out


def test_record_fetches_a_pushed_head_the_checkout_lacks(
    loop, monkeypatch, capsys, tmp_path
):
    """PACKAGE pushes from the mirror, so the checkout can lack the pushed
    head. `record` fetches it from origin before it reads the spec copy,
    and names the stale copy, not an unreadable one (spec loop runs 57, 58)."""
    from saffron.ledger import Ledger

    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    root = loop.root
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    spec_id = loop.ids[0]
    path = loop.row(0).path
    ran_text = (root / path).read_text()
    _git(root, "add", path)
    _git(root, "commit", "-qm", "the spec main ran")
    origin = tmp_path / "origin"
    _git(tmp_path, "clone", "-q", str(root), str(origin))
    _git(origin, "config", "user.email", "t@example.com")
    _git(origin, "config", "user.name", "t")
    _git(origin, "checkout", "-q", "-b", "stacked")
    stale = _commit(origin, path, ran_text + "A line main later dropped.\n")
    _git(root, "remote", "add", "origin", str(origin))

    driver._save([loop.row(0)])
    sha = driver._load()[0].spec_sha
    ledger = Ledger(root / "ledger.db")
    repo_id = ledger.upsert_repo("r", "git@github.com:o/r.git", "/mirror", "policy")
    task_id = ledger.create_task(
        ledger.create_run(repo_id, "b" * 40), spec_id, sha, "saffron/X", budget_usd=6.0
    )
    ledger.set_task_state(task_id, "PACKAGE")
    ledger.set_task_package(
        task_id, "READY_FOR_REVIEW", "saffron/X", stale, "https://x/pull/247"
    )
    ledger.close()
    monkeypatch.setattr(
        driver, "_ledger_and_repo", lambda: (Ledger(root / "ledger.db"), repo_id, "url")
    )

    assert driver.cmd_record(argparse.Namespace(spec_id=spec_id, all=False)) == 0
    captured = capsys.readouterr()
    assert "unreadable" not in captured.err
    assert f"copy at {stale[:12]} differs from the text the cell ran" in captured.out


def test_record_names_the_spec_the_cell_ran_when_a_stacked_branch_holds_another(
    loop, monkeypatch, capsys
):
    """b-c375d6: a stacked branch keeps the spec its base held, and a seat
    reading that copy reviews against stale text. `record` names the text
    the cell ran once the pushed head's copy differs, and stays quiet once
    it matches."""
    from saffron.ledger import Ledger

    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    root = loop.root
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    spec_id = loop.ids[0]
    path = loop.row(0).path
    ran_text = (root / path).read_text()
    _git(root, "add", path)
    _git(root, "commit", "-qm", "the spec main ran")
    matching = _git(root, "rev-parse", "HEAD")
    _git(root, "checkout", "-q", "-b", "stacked")
    stale = _commit(root, path, ran_text + "A line main later dropped.\n")
    _git(root, "checkout", "-q", "main")

    driver._save([loop.row(0)])
    sha = driver._load()[0].spec_sha
    ledger = Ledger(root / "ledger.db")
    repo_id = ledger.upsert_repo("r", "git@github.com:o/r.git", "/mirror", "policy")
    task_id = ledger.create_task(
        ledger.create_run(repo_id, "b" * 40), spec_id, sha, "saffron/X", budget_usd=6.0
    )
    ledger.set_task_state(task_id, "PACKAGE")
    ledger.set_task_package(
        task_id, "READY_FOR_REVIEW", "saffron/X", stale, "https://x/pull/247"
    )
    ledger.close()
    monkeypatch.setattr(
        driver, "_ledger_and_repo", lambda: (Ledger(root / "ledger.db"), repo_id, "url")
    )

    assert driver.cmd_record(argparse.Namespace(spec_id=spec_id, all=False)) == 0
    named = root / ".saffron-loop" / "ran" / Path(path).name
    out = capsys.readouterr().out
    assert f"copy at {stale[:12]} differs from the text the cell ran" in out
    assert f"Seats read {named}" in out
    assert named.read_text() == ran_text

    ledger = Ledger(root / "ledger.db")
    ledger.set_task_package(
        task_id, "READY_FOR_REVIEW", "saffron/X", matching, "https://x/pull/247"
    )
    ledger.close()
    assert driver.cmd_record(argparse.Namespace(spec_id=spec_id, all=False)) == 0
    assert "differs" not in capsys.readouterr().out


@pytest.mark.parametrize(
    ("state", "phrase"),
    [("REBUTTAL_UNJUDGED", "REBUT's verdict"), ("REVIEW_INCOMPLETE", "every lens")],
)
def test_record_names_what_each_decided_halt_asks_of_the_operator(
    loop, monkeypatch, capsys, state, phrase
):
    # b-80cc6e: both halts are decided states now, and `record` said nothing.
    from saffron.ledger import Ledger

    spec_id = loop.ids[0]
    driver._save([loop.row(0)])
    sha = driver._load()[0].spec_sha
    ledger = Ledger(loop.root / "ledger.db")
    repo_id = ledger.upsert_repo("r", "git@github.com:o/r.git", "/mirror", "policy")
    task_id = ledger.create_task(
        ledger.create_run(repo_id, "b" * 40), spec_id, sha, "saffron/X", budget_usd=9.0
    )
    ledger.set_task_state(task_id, state)
    monkeypatch.setattr(driver, "_ledger_and_repo", lambda: (ledger, repo_id, "url"))

    assert driver.cmd_record(argparse.Namespace(spec_id=spec_id, all=False)) == 1
    err = capsys.readouterr().err
    assert err.startswith(f"{state}: ") and phrase in err
    assert driver._load()[0].state == state


@pytest.mark.parametrize("running", [False, True])
def test_record_calls_an_in_flight_state_a_halt_once_the_cell_has_exited(
    loop, monkeypatch, capsys, running
):
    # SA-0087's second cell exited with the task at REBUTTING, its branch
    # pushed, and `record` said "the cell is still running" to a delegate the
    # skill had told to wait for exactly that.
    from saffron.ledger import Ledger

    spec_id = loop.ids[0]
    driver._save([loop.row(0)])
    sha = driver._load()[0].spec_sha
    ledger = Ledger(loop.root / "ledger.db")
    repo_id = ledger.upsert_repo("r", "git@github.com:o/r.git", "/mirror", "policy")
    task_id = ledger.create_task(
        ledger.create_run(repo_id, "b" * 40), spec_id, sha, "saffron/X", budget_usd=14.0
    )
    ledger.set_task_state(task_id, "REBUTTING")
    ledger.record_push(task_id, "p" * 40)
    monkeypatch.setattr(driver, "_ledger_and_repo", lambda: (ledger, repo_id, "url"))
    owners = ["4242 saffron cell x.md"] if running else []
    monkeypatch.setattr(driver, "_owners_running", lambda _spec_id: owners)

    assert driver.cmd_record(argparse.Namespace(spec_id=spec_id, all=False)) == 1
    row = driver._load()[0]
    err = capsys.readouterr().err
    assert row.undecided_cells == 0 if running else row.undecided_cells == 1
    if running:
        assert "still run" in err and "4242 saffron cell x.md" in err
        assert row.last_state is None
    else:
        assert row.state is None and row.last_state == "REBUTTING"
        assert "halted at REBUTTING" in err and "p" * 12 in err
        assert "still run" not in err


@pytest.mark.skipif(shutil.which("pgrep") is None, reason="needs pgrep")
def test_record_refuses_a_task_mid_package_while_its_batch_still_runs(
    loop, monkeypatch, capsys
):
    # b-92fdbe: run 48 recorded SA-0316 mid-PACKAGE as "halted at REBUTTING".
    # A batch's command line names no spec, so the cell check missed it.
    from saffron.ledger import Ledger

    spec_id = loop.ids[0]
    driver._save([loop.row(0)])
    sha = driver._load()[0].spec_sha
    ledger = Ledger(loop.root / "ledger.db")
    repo_id = ledger.upsert_repo("r", "git@github.com:o/r.git", "/mirror", "policy")
    task_id = ledger.create_task(
        ledger.create_run(repo_id, "b" * 40), spec_id, sha, "saffron/X", budget_usd=14.0
    )
    ledger.set_task_state(task_id, "REBUTTING")
    monkeypatch.setattr(driver, "_ledger_and_repo", lambda: (ledger, repo_id, "url"))
    sleep = "import time; time.sleep(30)"
    batch = [sys.executable, "-c", sleep, "saffron", "batch", "--repo", "."]
    probe = subprocess.Popen(batch)
    try:
        status = driver.cmd_record(argparse.Namespace(spec_id=spec_id, all=False))
    finally:
        probe.kill()
        probe.wait()
    err = capsys.readouterr().err
    assert status == 1
    assert "halted" not in err and f"{probe.pid} " in err
    row = driver._load()[0]
    assert row.last_state is None and row.undecided_cells == 0


def test_record_names_the_lenses_the_specs_latest_review_ran(loop, monkeypatch, capsys):
    # b-66d1c3: a stacked child's REVIEW is main's REVIEW, run at the host
    # checkout. `findings.json` is the only record of which lenses ran.
    import json

    from saffron.ledger import Ledger

    spec_id = loop.ids[0]
    driver._save([loop.row(0)])
    sha = driver._load()[0].spec_sha
    ledger = Ledger(loop.root / "ledger.db")
    repo_id = ledger.upsert_repo("r", "git@github.com:o/r.git", "/mirror", "policy")
    task_id = ledger.create_task(
        ledger.create_run(repo_id, "b" * 40), spec_id, sha, "saffron/X", budget_usd=6.0
    )
    attempt_id = ledger.open_attempt(task_id, "IMPLEMENT")
    ledger.close_attempt(
        attempt_id,
        session_id=None,
        subtype="success",
        terminal_reason=None,
        num_turns=1,
        cost_usd_est=7.55,
    )
    ledger.set_task_state(task_id, "PACKAGE")
    ledger.set_task_package(
        task_id,
        "READY_FOR_REVIEW",
        "saffron/X",
        "p" * 40,
        "https://github.com/o/r/pull/247",
    )
    ledger.close()
    monkeypatch.setattr(
        driver,
        "_ledger_and_repo",
        lambda: (Ledger(loop.root / "ledger.db"), repo_id, "url"),
    )

    directory = loop.root / "batches" / "v0" / spec_id
    directory.mkdir(parents=True)
    findings_path = directory / "findings.json"
    gates_dir = directory / "gates"
    baseline_path = directory / "baseline.json"
    epoch = 1_700_000_000.0

    def touch(path, offset):
        os.utime(path, (epoch + offset, epoch + offset))

    step_one = [
        {"lens": "correctness", "error": None, "findings": []},
        {"lens": "contract", "error": "boom", "findings": []},
        {"lens": "adequacy", "error": "", "findings": []},
        {"lens": "conventions", "error": None, "findings": []},
    ]
    first_line = f"{spec_id}  READY_FOR_REVIEW  #247  $7.55 of $6.00\n"
    named = "lenses: correctness, contract (error), adequacy, conventions\n"
    none_recorded = "lenses: none recorded for this spec's latest run\n"

    def record():
        status = driver.cmd_record(argparse.Namespace(spec_id=spec_id, all=False))
        return status, capsys.readouterr().out

    # 1. the only file, latest by default.
    findings_path.write_text(json.dumps(step_one))
    touch(findings_path, 0)
    assert record() == (0, first_line + named)

    # 2. `gates/` now sits beside it, newer.
    gates_dir.mkdir()
    touch(gates_dir, 100)
    assert record() == (0, first_line + none_recorded)

    # 3. `findings.json` moves past `gates/`. `baseline.json` is newer still
    #    and plays no part.
    touch(findings_path, 200)
    baseline_path.write_text("{}")
    touch(baseline_path, 300)
    assert record() == (0, first_line + named)

    # 4. a tie with `gates/` still counts as the latest run.
    touch(findings_path, 100)
    assert record() == (0, first_line + named)

    # 5. not JSON.
    findings_path.write_text("{")
    touch(findings_path, 200)
    assert record() == (0, first_line + none_recorded)

    # 6. an empty list.
    findings_path.write_text("[]")
    touch(findings_path, 200)
    assert record() == (0, first_line + none_recorded)

    # 7. not a list.
    findings_path.write_text(json.dumps({"lens": "correctness"}))
    touch(findings_path, 200)
    assert record() == (0, first_line + none_recorded)
    findings_path.write_text("5")
    touch(findings_path, 200)
    assert record() == (0, first_line + none_recorded)

    # 7b. bytes that are not UTF-8.
    findings_path.write_bytes(b"\xff\xfe[")
    touch(findings_path, 200)
    assert record() == (0, first_line + none_recorded)

    # 8. an entry with no `lens`.
    findings_path.write_text(json.dumps([*step_one, {"error": None, "findings": []}]))
    touch(findings_path, 200)
    assert record() == (0, first_line + none_recorded)

    # 8b. a `lens` that is not a string (b-a09d30).
    findings_path.write_text(json.dumps([{"lens": None, "findings": []}]))
    touch(findings_path, 200)
    assert record() == (0, first_line + none_recorded)

    # 9. gone entirely.
    findings_path.unlink()
    assert record() == (0, first_line + none_recorded)

    # 10. the lens line follows an `EXHAUSTED` end state too.
    findings_path.write_text(json.dumps(step_one))
    touch(findings_path, 200)
    fresh = Ledger(loop.root / "ledger.db")
    fresh.set_task_state(task_id, "EXHAUSTED")
    fresh.close()
    status, out = record()
    assert status == 1
    assert out.splitlines()[-1] == named.rstrip("\n")

    # 11. and a `REBUTTING` halt with no live cell.
    fresh = Ledger(loop.root / "ledger.db")
    fresh.set_task_state(task_id, "REBUTTING")
    fresh.close()
    monkeypatch.setattr(driver, "_owners_running", lambda _spec_id: [])
    status, out = record()
    assert status == 1
    assert out.splitlines()[-1] == named.rstrip("\n")


@pytest.mark.skipif(shutil.which("pgrep") is None, reason="needs pgrep")
def test_a_live_saffron_cell_is_found_by_its_spec_id():
    # Only the probe's own pid is asserted: a live host batch matches every spec.
    probe = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import time; time.sleep(30)",
            "saffron",
            "cell",
            ".saffron/specs/SA-9999-probe.md",
        ]
    )
    mine = f"{probe.pid} "
    try:
        assert any(o.startswith(mine) for o in driver._owners_running("SA-9999"))
        assert not any(o.startswith(mine) for o in driver._owners_running("SA-9998"))
    finally:
        probe.kill()
        probe.wait()
    assert not any(o.startswith(mine) for o in driver._owners_running("SA-9999"))


def test_a_resnapshot_takes_in_a_follow_up_a_finish_ran_and_record_reads_it(
    loop, monkeypatch, capsys
):
    # b-719346: `saffron finish 58` opened #982 for `SA-0323`. `record` said it
    # was not in the order, and `--add` said it was not new.
    import hashlib

    from saffron.ledger import Ledger

    parent, follow_up = loop.ids[0], loop.ids[3]
    source = next((loop.root / ".saffron" / "specs").glob(f"{follow_up}-*.md"))
    text = source.read_text()
    source.unlink()  # a finish writes a ran follow-up's text outside the tree
    driver._save([loop.row(0, state="READY_FOR_REVIEW", pr=10)])
    loop.scan_returns()

    path = loop.root / "ledger.db"
    ledger = Ledger(path)
    repo_id = ledger.upsert_repo("r", "git@github.com:o/r.git", "/mirror", "policy")
    batch_id = ledger.create_batch(50.0)
    tasks = {}
    for spec_id, sha, number in (
        (parent, driver._load()[0].spec_sha, 10),
        (follow_up, hashlib.sha256(text.encode()).hexdigest(), 982),
    ):
        run_id = ledger.create_run(repo_id, "b" * 40, batch_id)
        tasks[spec_id] = ledger.create_task(run_id, spec_id, sha, f"saffron/{spec_id}")
        ledger.set_task_state(tasks[spec_id], "PACKAGE")
        ledger.set_task_package(
            tasks[spec_id],
            "READY_FOR_REVIEW",
            f"saffron/{spec_id}",
            "p" * 40,
            f"https://github.com/o/r/pull/{number}",
        )
    ledger.record_spec_text(
        tasks[follow_up],
        origin="follow_up",
        spec_id=follow_up,
        path=f".saffron/specs/{source.name}",
        text=text,
    )
    ledger.record_stack_layer(
        tasks[parent], position=1, predecessor_task_id=None, generation=0
    )
    ledger.record_stack_layer(
        tasks[follow_up], position=2, predecessor_task_id=tasks[parent], generation=1
    )
    ledger.close()
    monkeypatch.setattr(
        driver, "_ledger_and_repo", lambda: (Ledger(path), repo_id, "url")
    )
    monkeypatch.setattr(driver, "_follow_up_rows", _FOLLOW_UP_ROWS, raising=False)

    assert driver.cmd_snapshot(argparse.Namespace(force=True, new=False, add=None)) == 0
    rows = {p.spec_id: p for p in driver._load()}
    assert (rows[follow_up].branch, rows[follow_up].pr) == (f"saffron/{follow_up}", 982)
    assert rows[follow_up].depends_on == [parent]
    capsys.readouterr()

    assert driver.cmd_record(argparse.Namespace(spec_id=follow_up, all=False)) == 0
    assert capsys.readouterr().out.startswith(f"{follow_up}  READY_FOR_REVIEW  #982")

    # Spec loop runs 57 to 59 took in a merged follow-up and two cut short with
    # nothing pushed, every snapshot. Neither is open work.
    ledger = Ledger(path)
    ledger.set_task_state(tasks[follow_up], "MERGED")
    ledger.close()
    assert driver._follow_up_rows({parent}) == []
    ledger = Ledger(path)
    ledger.set_task_state(tasks[follow_up], "ORPHANED")
    ledger.record_push(tasks[follow_up], "")
    ledger.adopt_pull_request(tasks[follow_up], "")
    ledger.close()
    assert driver._follow_up_rows({parent}) == []


def _stack_batch_ledger(tmp_path, monkeypatch, chain, *, outside=None):
    """A real ledger holding one stack batch whose layers run in `chain` order.
    `outside` names an attended cell the batch took as its stack base."""
    from saffron.ledger import Ledger

    path = tmp_path / "stack-ledger.db"
    ledger = Ledger(path)
    repo_id = ledger.upsert_repo("r", "git@github.com:o/r.git", "/mirror", "policy")
    predecessor = None
    if outside is not None:
        run_id = ledger.create_run(repo_id, "b" * 40)
        predecessor = ledger.create_task(
            run_id, outside, "s" * 64, f"saffron/{outside}"
        )
    batch_id = ledger.create_batch(50.0)
    for position, spec_id in enumerate(chain, 1):
        run_id = ledger.create_run(repo_id, "b" * 40, batch_id)
        task_id = ledger.create_task(run_id, spec_id, "s" * 64, f"saffron/{spec_id}")
        ledger.record_stack_layer(
            task_id, position=position, predecessor_task_id=predecessor, generation=0
        )
        predecessor = task_id
    ledger.close()
    monkeypatch.setattr(
        driver, "_ledger_and_repo", lambda: (Ledger(path), repo_id, "url")
    )
    monkeypatch.setattr(
        driver, "_recorded_predecessors", _RECORDED_PREDECESSORS, raising=False
    )


def test_stack_follows_the_chain_a_stack_batch_cut_when_depends_on_names_none(
    tmp_path, monkeypatch
):
    # b-f10412: batch 24 cut SA-0261 below SA-0264, against the snapshot's order.
    _stack_batch_ledger(tmp_path, monkeypatch, ["C", "A", "B"])
    rows = [_row("A", pr=10), _row("B", pr=11), _row("C", pr=12)]

    order, warnings = driver._stack_order(rows)
    assert [p.spec_id for p in order] == ["C", "A", "B"]
    assert warnings == []


def test_stack_puts_a_batch_layer_above_the_attended_pull_request_it_stacked_on(
    tmp_path, monkeypatch
):
    # b-3a79a0: the batch stacked SA-0284 on #898, and `stack` put #899 below it.
    _stack_batch_ledger(tmp_path, monkeypatch, ["SA-0284"], outside="SA-0294")
    rows = [_row("SA-0284", pr=899), _row("SA-0294", pr=898)]

    order, warnings = driver._stack_order(rows)
    assert [p.pr for p in order] == [898, 899]
    assert warnings == []


def test_stack_names_a_recorded_predecessor_that_disagrees_with_depends_on(
    tmp_path, monkeypatch
):
    _stack_batch_ledger(tmp_path, monkeypatch, ["A", "C", "B"])
    rows = [_row("A", pr=10), _row("B", 2, ["A"], pr=11), _row("C", pr=12)]

    order, warnings = driver._stack_order(rows)
    assert [p.spec_id for p in order] == ["A", "C", "B"]
    assert warnings == [
        "B was cut from C, not its `depends_on` parent A; the stack follows the batch"
    ]


@pytest.mark.parametrize("recorded", [False, True])
def test_status_warns_against_a_push_to_a_layer_a_running_child_builds_on(
    recorded, tmp_path, monkeypatch, capsys
):
    # b-3a79a0: #898's review commits were pushed while SA-0284's cell ran on it.
    lower = _row("A", pr=10)
    child = _row("B", 2, [] if recorded else ["A"], pr=None, state=None)
    idle = _row("C", 2, ["A"], pr=None, state=None)
    if recorded:
        _stack_batch_ledger(tmp_path, monkeypatch, ["A", "B"])
    (order := tmp_path / "order.json").write_text("[]")
    monkeypatch.setattr(driver, "ORDER", order)
    monkeypatch.setattr(driver, "_load", lambda: [lower, child, idle])
    monkeypatch.setattr(driver, "_stale", lambda rows: [])
    monkeypatch.setattr(driver, "_pr_state", lambda _number: "OPEN")
    running = {"B": ["4242 saffron batch --repo . --stack"]}
    monkeypatch.setattr(driver, "_owners_running", lambda s: running.get(s, []))

    assert driver.cmd_status(argparse.Namespace()) == 0
    warnings = [x for x in capsys.readouterr().out.splitlines() if "warning" in x]
    assert warnings == [
        "warning: hold any push to saffron/A (#10): B runs on its packaged head "
        "(4242 saffron batch --repo . --stack)"
    ]


def test_a_resnapshot_keeps_what_the_loop_recorded(loop):
    # `build_queue` passes over a spec with a finished task, so an order rebuilt from
    # the scan alone lost every reviewable PR and every drop.
    ready, dropped, _merged, new = loop.ids
    driver._save(
        [
            loop.row(0, state="READY_FOR_REVIEW", pr=10),
            loop.row(1, dropped="operator's call"),
            loop.row(2, state="READY_FOR_REVIEW", pr=11),
        ]
    )
    # What the scan returns now: the three recorded specs all have finished
    # tasks (or a drop the ledger knows nothing of), and one spec is new.
    loop.scan_returns(1, 3)

    assert driver.cmd_snapshot(argparse.Namespace(force=True, new=False, add=[])) == 0

    rows = {p.spec_id: p for p in driver._load()}
    assert set(rows) == {ready, dropped, new}  # a merged PR leaves the loop
    assert (rows[ready].state, rows[ready].pr) == ("READY_FOR_REVIEW", 10)
    assert rows[dropped].dropped == "operator's call"
    assert rows[new].state is None
    assert driver._stale(list(rows.values())) == []


def test_a_resnapshot_names_a_new_spec_and_leaves_it_out_unasked(loop, capsys):
    # Run 7 (2026-09-18): `--force` after a spec edit took in two specs whose
    # parent had become reviewable, unannounced and unreviewed (item b-afec7c).
    ready, _dropped, _merged, new = loop.ids
    driver._save([loop.row(0, state="READY_FOR_REVIEW", pr=10)])
    loop.scan_returns(0, 3)

    assert driver.cmd_snapshot(argparse.Namespace(force=True, new=False, add=None)) == 0

    assert [p.spec_id for p in driver._load()] == [ready]
    out = capsys.readouterr().out
    assert "new since the last snapshot, left out (1):" in out
    assert new in out.split("order:")[0]


def test_a_resnapshot_names_new_specs_even_when_nothing_known_is_left(loop, capsys):
    # The empty-order return came before the arrivals were printed, so the
    # operator saw "nothing to run" and never the specs held out.
    new = loop.ids[3]
    driver._save([loop.row(2, state="READY_FOR_REVIEW", pr=11)])
    loop.scan_returns(3)

    assert driver.cmd_snapshot(argparse.Namespace(force=True, new=False, add=None)) == 1

    out = capsys.readouterr().out
    assert "new since the last snapshot, left out (1):" in out
    assert new in out


def test_a_forced_snapshot_with_no_order_to_read_is_a_first_snapshot(loop):
    # With nothing known, every spec read as new and all were held out.
    loop.scan_returns(0, 3)

    assert driver.cmd_snapshot(argparse.Namespace(force=True, new=False, add=None)) == 0

    assert {p.spec_id for p in driver._load()} == {loop.ids[0], loop.ids[3]}


def test_add_takes_in_only_the_new_specs_it_names(loop, capsys):
    # A spec joins after its own step 1b review, so one reviewed spec must be
    # addable while another waits.
    ready, _dropped, waiting, reviewed = loop.ids
    driver._save([loop.row(0, state="READY_FOR_REVIEW", pr=10)])
    loop.scan_returns(0, 2, 3)

    assert (
        driver.cmd_snapshot(argparse.Namespace(force=True, new=False, add=[reviewed]))
        == 0
    )

    assert {p.spec_id for p in driver._load()} == {ready, reviewed}
    out = capsys.readouterr().out
    assert f"left out (1):\n  {waiting}" in out


def test_add_refuses_a_spec_that_is_not_new(loop, capsys):
    ready, *_ = loop.ids
    driver._save([loop.row(0, state="READY_FOR_REVIEW", pr=10)])
    loop.scan_returns(0, 3)

    assert (
        driver.cmd_snapshot(argparse.Namespace(force=True, new=False, add=[ready])) == 1
    )
    assert ready in capsys.readouterr().err
    assert [p.spec_id for p in driver._load()] == [ready]


def test_add_without_force_is_refused_rather_than_ignored(loop, capsys):
    loop.scan_returns(0, 3)

    assert driver.cmd_snapshot(argparse.Namespace(force=False, new=False, add=[])) == 1
    assert "--add" in capsys.readouterr().err
    assert not driver.ORDER.exists()


def test_status_says_when_github_merged_a_pull_request_the_order_calls_reviewable(
    loop, capsys
):
    # b-bff670: `status` printed five merged pull requests as `READY_FOR_REVIEW`.
    driver._save(
        [
            loop.row(0, state="READY_FOR_REVIEW", pr=11, pushed_sha="p" * 40),
            loop.row(1, state="READY_FOR_REVIEW", pr=10),
        ]
    )

    assert driver.cmd_status(argparse.Namespace()) == 0
    out = capsys.readouterr().out
    merged = next(line for line in out.splitlines() if "#11" in line)
    still_open = next(line for line in out.splitlines() if "#10" in line)
    assert "merged on GitHub" in merged
    assert "on GitHub" not in still_open


def test_a_new_loop_forgets_the_last_loops_drops(loop):
    # Run 6 (2026-09-17): `--force` over run 5's finished order brought back
    # three specs `dropped` for a reason that was true of run 5 only.
    merged, dropped, *_ = loop.ids
    driver._save(
        [
            loop.row(0, state="READY_FOR_REVIEW", pr=11),
            loop.row(1, dropped="kept the loop to another chain"),
        ]
    )
    loop.scan_returns(1)

    assert driver.cmd_snapshot(argparse.Namespace(force=False, new=True, add=None)) == 0

    [row] = driver._load()
    assert (row.spec_id, row.dropped) == (dropped, None)


def test_undrop_puts_a_dropped_spec_back_in_the_order_pending(loop, capsys):
    # Item 172: `drop` had no inverse, so a spec dropped by mistake stayed out.
    driver._save([loop.row(0, dropped="by mistake"), loop.row(1)])
    spec_id = loop.ids[0]

    assert driver.cmd_undrop(argparse.Namespace(spec_id=spec_id)) == 0
    row = driver._load()[0]
    assert row.dropped is None and row.pending
    assert "by mistake" in capsys.readouterr().out
    assert driver.cmd_undrop(argparse.Namespace(spec_id=spec_id)) == 1
    assert driver.cmd_undrop(argparse.Namespace(spec_id="SA-9999")) == 1


@pytest.mark.parametrize("command", ["status", "next", "snapshot"])
def test_a_command_that_reads_specs_refuses_a_loop_branch_checked_out(
    loop, monkeypatch, capsys, command
):
    # Item 157: with `saffron/SA-0095` checked out, `status` called an unedited
    # spec edited and advised reverting the loop's own fixes.
    driver._save([loop.row(0)])
    monkeypatch.setattr(driver, "_on_loop_branch", lambda: "saffron/SA-0095")
    args = {
        "status": argparse.Namespace(),
        "next": argparse.Namespace(again=False),
        "snapshot": argparse.Namespace(force=True, new=False, add=None),
    }[command]

    assert getattr(driver, f"cmd_{command}")(args) == 1
    assert "saffron/SA-0095" in capsys.readouterr().err


def test_a_new_loop_is_refused_while_the_last_one_has_an_open_pull_request(
    loop, capsys
):
    driver._save([loop.row(0, state="READY_FOR_REVIEW", pr=10)])
    loop.scan_returns(1)

    assert driver.cmd_snapshot(argparse.Namespace(force=False, new=True, add=None)) == 1
    assert "#10" in capsys.readouterr().err
    assert [p.pr for p in driver._load()] == [10]


def _ledger_with_one_cell(tmp_path):
    from saffron.gates.contract import GateResult
    from saffron.ledger import Ledger

    ledger = Ledger(tmp_path / "ledger.db")
    repo_id = ledger.upsert_repo("r", "git@github.com:o/r.git", "/mirror", "policy")
    task_id = ledger.create_task(
        ledger.create_run(repo_id, "b" * 40),
        "SA-0001",
        "s" * 40,
        "saffron/SA-0001",
        budget_usd=6.0,
    )
    implement = None
    for phase, turns, cost, subtype, terminal_reason in (
        ("IMPLEMENTING", 20, 1.82, "success", None),  # the plan checkpoint
        ("IMPLEMENTING", 41, 2.33, "error_max_turns", None),
        ("REPAIRING", 7, 0.40, "success", None),
        ("IMPLEMENTING", 3, 0.17, "success", None),  # the salvage turn
        ("REVIEWING", 11, 0.80, "success", None),
        ("REBUTTING", 45, 3.09, "error_max_budget_usd", "budget_exhausted"),
    ):
        attempt = ledger.open_attempt(task_id, phase)
        ledger.close_attempt(
            attempt,
            session_id=None,
            subtype=subtype,
            terminal_reason=terminal_reason,
            num_turns=turns,
            cost_usd_est=cost,
        )
        if phase == "IMPLEMENTING":
            implement = attempt
    ledger.record_gate_result(
        GateResult(
            gate="size",
            status="pass",
            tool="size 1",
            summary="269 changed lines within the bug ceiling of 300",
        ),
        attempt_id=implement,
    )
    ledger.set_task_state(task_id, "READY_FOR_REVIEW")
    return ledger, repo_id


def _spec(spec_id, spec_type="bug", touches=2, criteria=3):
    from saffron.intake import Spec

    return Spec(
        id=spec_id,
        title=spec_id,
        type=spec_type,
        touches=[f"f{i}.py" for i in range(touches)],
        acceptance_criteria=[f"c{i}" for i in range(criteria)],
    )


def test_known_specs_skips_a_missing_done_directory(tmp_path, monkeypatch):
    # A repo with nothing retired yet has no `done/`, and `discover_specs`
    # raises `SpecError` on a directory that does not exist.
    specs_dir = tmp_path / ".saffron" / "specs"
    specs_dir.mkdir(parents=True)
    (specs_dir / "SA-0001-x.md").write_text(
        "---\nid: SA-0001\ntitle: x\ntype: bug\n---\n"
    )
    monkeypatch.setattr(driver, "SPECS_DIR", specs_dir)

    assert set(driver._known_specs()) == {"SA-0001"}


def test_known_specs_keeps_a_retired_spec_with_an_inline_mutant(tmp_path, monkeypatch):
    # SA-0338: a `done/` spec ships its inline mutant, and the ceilings rows need it.
    specs_dir = tmp_path / ".saffron" / "specs"
    (specs_dir / "done").mkdir(parents=True)
    (specs_dir / "done" / "SA-0002-y.md").write_text(
        "---\nid: SA-0002\ntitle: y\ntype: bug\nacceptance:\n"
        "  - claim: c\n    witness: t.py::t\n"
        "    mutant: {file: f.py, find: a, replace: b}\n---\n"
    )
    monkeypatch.setattr(driver, "SPECS_DIR", specs_dir)

    assert set(driver._known_specs()) == {"SA-0002"}


def test_history_splits_a_cells_spend_by_phase_and_names_how_attempts_ended(tmp_path):
    # SA-0087: 47 of 60 turns went to the plan checkpoint, and nothing showed
    # the operator that a cell of its shape needed more.
    ledger, repo_id = _ledger_with_one_cell(tmp_path)

    [cell] = driver._past_cells(ledger, repo_id, {"SA-0001": _spec("SA-0001")})

    assert cell.spec_id == "SA-0001"
    assert cell.state == "READY_FOR_REVIEW"
    assert cell.budget_usd == 6.0
    assert cell.plan == (20, pytest.approx(1.82))
    assert cell.implement == (44, pytest.approx(2.50))
    assert cell.repair == (7, pytest.approx(0.40))  # REPAIR is its own phase
    assert "implement 44t $2.50  repair 7t $0.40" in driver._cell_line(cell)
    assert cell.peak_turns == 45  # REBUT runs under `max_turns` too
    assert cell.review_usd == pytest.approx(0.80)
    assert cell.rebut_usd == pytest.approx(3.09)
    assert cell.endings == [
        "IMPLEMENTING error_max_turns",
        "REBUTTING error_max_budget_usd (budget_exhausted)",
    ]
    assert cell.size == "269 changed lines within the bug ceiling of 300"


def test_history_before_a_commit_hides_later_cells_and_always_the_specs_own(tmp_path):
    # A blind review must not see the outcome it is being scored against.
    ledger, repo_id = _ledger_with_one_cell(tmp_path)
    specs = {"SA-0001": _spec("SA-0001")}

    assert (
        driver._past_cells(ledger, repo_id, specs, before="2000-01-01 00:00:00") == []
    )
    assert (
        len(driver._past_cells(ledger, repo_id, specs, before="2999-01-01 00:00:00"))
        == 1
    )
    assert driver._past_cells(ledger, repo_id, specs, exclude="SA-0001") == []


def test_history_before_a_cells_own_start_hides_it(tmp_path):
    # "Started before": a cell that started at `before` itself is hidden.
    ledger, repo_id = _ledger_with_one_cell(tmp_path)
    [[row]] = ledger.tasks_by_spec(repo_id).values()
    started = ledger.attempts(row["task_id"])[0]["started_at"]

    assert (
        driver._past_cells(
            ledger, repo_id, {"SA-0001": _spec("SA-0001")}, before=started
        )
        == []
    )


def _cell(
    spec_id,
    spec_type,
    touches,
    criteria,
    started_at="2026-09-14 12:00:00",
    *,
    peak_cut_off=False,
    implement_usd=2.5,
    runaway="",
):
    return driver.PastCell(
        spec_id=spec_id,
        spec_type=spec_type,
        touches=touches,
        criteria=criteria,
        started_at=started_at,
        state="READY_FOR_REVIEW",
        budget_usd=6.0,
        plan=driver.Spend(20, 1.82),
        implement=driver.Spend(44, implement_usd),
        repair=driver.Spend(0, 0.0),
        peak_turns=41,
        review_usd=0.8,
        rebut_usd=0.0,
        endings=[],
        peak_cut_off=peak_cut_off,
        size=None,
        runaway=runaway,
    )


def test_a_cell_cut_off_before_review_or_over_its_size_ceiling_is_a_runaway(tmp_path):
    # b-206d2c. The fixture's REBUTTING budget cut adds nothing to the pre-review total.
    from saffron.gates.contract import GateResult

    ledger, repo_id = _ledger_with_one_cell(tmp_path)
    specs = {"SA-0001": _spec("SA-0001")}
    (cell,) = driver._past_cells(ledger, repo_id, specs)
    assert cell.runaway == "cut off at its turn ceiling"

    task_id = ledger.tasks_by_spec_id(repo_id, "SA-0001")[-1]["task_id"]
    attempt = ledger.open_attempt(task_id, "REPAIRING")
    ledger.close_attempt(
        attempt,
        session_id=None,
        subtype="success",
        terminal_reason=None,
        num_turns=1,
        cost_usd_est=0.1,
    )
    ledger.record_gate_result(
        GateResult(gate="size", status="fail", tool="size 1", summary="over"),
        attempt_id=attempt,
    )
    (cell,) = driver._past_cells(ledger, repo_id, specs)
    ledger.close()
    assert cell.runaway == "over its size ceiling"


def test_the_budget_floor_skips_a_runaway_row_and_names_it():
    # b-206d2c: SA-0162 ran away at $39.72, and its peer SA-0277 spent $11.51.
    target = _spec("SA-0306", touches=2, criteria=3)
    target.budget_usd = 32
    target.max_turns = 80
    steady = _cell("SA-0277", "bug", 2, 3, implement_usd=11.51 - 1.82)
    runaway = _cell(
        "SA-0162",
        "bug",
        2,
        3,
        implement_usd=39.72 - 1.82,
        runaway="over its size ceiling",
    )

    assert driver._budget_blocker(target, [steady, runaway]) is None
    ceilings = driver._ceilings_line(target, [steady, runaway])
    assert "SA-0277's pre-review total $11.51, above by $20.49" in ceilings
    assert "past SA-0162's runaway $39.72 (over its size ceiling)" in ceilings

    # A runaway is still the floor when no other row is left, and says so.
    alone = driver._ceilings_line(target, [runaway])
    assert "$39.72 (a runaway, over its size ceiling), below by $7.72" in alone
    assert driver._budget_blocker(target, [runaway]) is not None


def test_history_lists_only_the_same_type_most_similar_shape_first():
    lines = driver._history_lines(
        _spec("SA-0009", touches=2, criteria=3),
        [
            _cell("SA-0002", "feature", 2, 3),
            _cell("SA-0003", "bug", 9, 9),
            _cell("SA-0004", "bug", 2, 4),
        ],
    )

    assert lines[0].startswith("SA-0009  bug  touches=2 criteria=3")
    assert [line.split()[0] for line in lines[1:-1]] == ["SA-0004", "SA-0003"]
    assert lines[-1].startswith("ceilings:")


def test_history_lists_the_newer_of_two_same_shape_cells_first():
    lines = driver._history_lines(
        _spec("SA-0009", touches=2, criteria=3),
        [
            _cell("SA-0002", "bug", 2, 3, started_at="2026-09-01 12:00:00"),
            _cell("SA-0003", "bug", 2, 3, started_at="2026-09-10 12:00:00"),
        ],
    )

    assert [line.split()[0] for line in lines[1:-1]] == ["SA-0003", "SA-0002"]
    assert lines[-1].startswith("ceilings:")


def test_history_compares_the_targets_ceilings_with_the_rows_it_printed():
    # SA-0031 (EXHAUSTED at 141 of 140 turns) and SA-0087@24edb32 (60 turns
    # against a 47-turn plan checkpoint) both read `checked` because nothing
    # actually compared the target's ceilings with what its history showed.
    target = _spec("SA-0009", touches=2, criteria=3)
    target.max_turns = 100
    target.budget_usd = 10.0

    high_peak = _cell("SA-0002", "bug", 2, 3)
    high_peak.peak_turns = 90
    high_peak.plan = driver.Spend(1, 1.0)
    high_peak.implement = driver.Spend(1, 1.0)
    high_peak.repair = driver.Spend(0, 0.0)
    high_spend = _cell("SA-0003", "bug", 2, 3)
    high_spend.peak_turns = 30
    high_spend.plan = driver.Spend(5, 5.0)
    high_spend.implement = driver.Spend(5, 5.0)
    high_spend.repair = driver.Spend(5, 5.0)

    # Neither of these is printed — `_history_lines` filters to the target's
    # own type and then to `_HISTORY_LIMIT` — so comparing against the
    # unfiltered rows is the mis-comparison this line exists to prevent.
    off_type = _cell("SA-0004", "feature", 2, 3)
    off_type.peak_turns = 500
    off_type.plan = driver.Spend(1, 500.0)
    crowded = [_cell(f"SA-01{n:02d}", "bug", 2, 3) for n in range(12)]
    for spare in crowded:
        spare.peak_turns = 1
        spare.plan = driver.Spend(1, 0.0)
        spare.implement = driver.Spend(1, 0.0)
        spare.repair = driver.Spend(0, 0.0)
    overflow = crowded[-1]
    overflow.spec_id = "SA-0999"
    overflow.peak_turns = 400
    overflow.plan = driver.Spend(1, 400.0)

    rows = [high_peak, high_spend, *crowded[:-1], off_type, overflow]
    ceilings = driver._history_lines(target, rows)[-1]

    assert ceilings.startswith("ceilings:")
    assert "max_turns=100" in ceilings
    assert "SA-0002's peak 90t (used), above by 10t" in ceilings
    assert "budget_usd=10.0" in ceilings
    assert "SA-0003's pre-review total $15.00, below by $5.00" in ceilings
    assert "SA-0004" not in ceilings  # wrong type, never printed
    assert "SA-0999" not in ceilings  # past the limit, never printed

    # The mirrored directions. Witnessed one way each, hardcoding both words
    # passes the whole suite — and ceiling-below-peak is SA-0031, the very
    # case this line exists to catch.
    target.max_turns = 50
    target.budget_usd = 20.0
    mirrored = driver._history_lines(target, [high_peak, high_spend])[-1]
    assert "SA-0002's peak 90t (used), below by 40t" in mirrored
    assert "SA-0003's pre-review total $15.00, above by $5.00" in mirrored


def test_an_abnormal_ending_reaches_the_row_however_its_subtype_was_spelled(
    tmp_path,
):
    """Item 144: `endings` filtered on `subtype not in (None, "success")`, so an
    attempt that ended abnormally while its subtype read `success` never reached
    the row at all. Six such rows are in the live ledger — `subtype=success,
    terminal_reason=api_error` — including a 22-turn REVIEWING attempt, and a
    spec review reading `history` could not see any of them."""
    ledger, repo_id = _ledger_with_one_cell(tmp_path)
    task_id = ledger.tasks_by_spec_id(repo_id, "SA-0001")[-1]["task_id"]
    ledger.close_attempt(
        ledger.open_attempt(task_id, "REVIEWING"),
        session_id=None,
        subtype="success",
        terminal_reason="api_error",
        num_turns=22,
        cost_usd_est=0.9,
    )
    (cell,) = driver._past_cells(ledger, repo_id, {"SA-0001": _spec("SA-0001")})
    ledger.close()

    assert "REVIEWING success (api_error)" in cell.endings


@pytest.mark.parametrize("phase", ["SPEC_REVIEW", "SPEC_WRITING"])
def test_history_peak_reads_only_the_attempts_max_turns_bounds(tmp_path, phase):
    # b-937778: a 150-turn spec review read as the cell's peak, though the
    # spec's `max_turns` never bounds it. b-60ff2e fixed the stack page.
    ledger, repo_id = _ledger_with_one_cell(tmp_path)
    task_id = ledger.tasks_by_spec_id(repo_id, "SA-0001")[-1]["task_id"]
    ledger.close_attempt(
        ledger.open_attempt(task_id, phase),
        session_id=None,
        subtype="error_max_turns",
        terminal_reason="max_turns",
        num_turns=150,
        cost_usd_est=2.0,
    )
    (cell,) = driver._past_cells(ledger, repo_id, {"SA-0001": _spec("SA-0001")})
    ledger.close()

    assert cell.peak_turns == 45
    assert cell.peak_cut_off is False


def test_a_peak_that_stopped_on_budget_is_not_called_a_turn_floor(tmp_path):
    """The fixture peaks at 45 turns on a REBUTTING attempt that ran out of
    budget, while the attempt that hit the turn ceiling ran 41. Reading the
    label off the row's `endings` calls 45 "at least what it needed" — a
    ceilings misreading of exactly the kind this line exists to end."""
    ledger, repo_id = _ledger_with_one_cell(tmp_path)
    (cell,) = driver._past_cells(ledger, repo_id, {"SA-0001": _spec("SA-0001")})
    ledger.close()

    assert cell.peak_turns == 45
    assert "IMPLEMENTING error_max_turns" in cell.endings
    assert cell.peak_cut_off is False

    target = _spec("SA-0009", touches=2, criteria=3)
    target.max_turns = 80
    ceilings = driver._ceilings_line(target, [cell])
    assert "peak 45t (used)" in ceilings
    assert "floor" not in ceilings


def test_a_turn_ceiling_carried_only_on_terminal_reason_is_still_a_floor():
    """`session.py` reads `terminal_reason` as the primary field and keeps the
    subtype so a result event arriving without one does not skip the control in
    silence. A predicate on the subtype alone drops the primary half."""
    assert driver._cut_off_at_turn_ceiling(
        {"subtype": "error", "terminal_reason": "max_turns"}
    )
    assert driver._cut_off_at_turn_ceiling(
        {"subtype": "error_max_turns", "terminal_reason": None}
    )
    assert not driver._cut_off_at_turn_ceiling(
        {"subtype": "error_max_budget_usd", "terminal_reason": "budget_exhausted"}
    )
    assert not driver._cut_off_at_turn_ceiling(
        {"subtype": "success", "terminal_reason": None}
    )


def test_the_ceilings_line_does_not_call_an_equal_ceiling_headroom():
    """`max_turns` equal to the peak is check 4's blocker, not headroom —
    "at or below the peak a similar cell needed" (spec-reviewer.md). Printing
    "above by 0t" there is the reading this whole line exists to end, and 9
    live specs declare `max_turns: 120` against ledger peaks of exactly 120."""
    target = _spec("SA-0009", touches=2, criteria=3)
    target.max_turns = 140

    level = _cell("SA-0002", "bug", 2, 3)
    level.peak_turns = 140

    ceilings = driver._history_lines(target, [level])[-1]

    assert "SA-0002's peak 140t (used), level with it" in ceilings
    assert "above" not in ceilings.split(";")[0]
    assert "by 0t" not in ceilings

    # One either side still reads as a gap, and in the right direction.
    target.max_turns = 141
    assert "above by 1t" in driver._history_lines(target, [level])[-1]
    target.max_turns = 139
    assert "below by 1t" in driver._history_lines(target, [level])[-1]


def test_the_ceilings_line_calls_a_cut_off_rows_peak_a_floor():
    # A row whose worst attempt ended `error_max_turns` was cut off at its own
    # ceiling: its peak says what it needed at least, not what it used.
    target = _spec("SA-0009", touches=2, criteria=3)
    target.max_turns = 80

    cutoff = _cell("SA-0002", "bug", 2, 3, peak_cut_off=True)
    cutoff.peak_turns = 60
    # Endings the label must not be read off: the row ends `error_max_turns`
    # on an attempt that is not the peak, which is the false floor below.
    cutoff.endings = ["IMPLEMENTING error_max_turns"]
    other = _cell("SA-0003", "bug", 2, 3)
    other.peak_turns = 30
    other.endings = []

    ceilings = driver._history_lines(target, [cutoff, other])[-1]
    assert "SA-0002's peak 60t (a floor" in ceilings

    # The same cutoff row, now not the highest peak: the row actually being
    # compared did not hit its own ceiling, so no floor language belongs to it.
    other.peak_turns = 90
    ceilings = driver._history_lines(target, [cutoff, other])[-1]
    assert "SA-0003's peak 90t (used)" in ceilings
    assert "floor" not in ceilings

    # An abnormal ending that is not a turn ceiling is not a floor either, and
    # an `error_max_turns` ending on some *other* attempt does not make one.
    other.endings = ["IMPLEMENTING error_max_turns"]
    ceilings = driver._history_lines(target, [cutoff, other])[-1]
    assert "SA-0003's peak 90t (used)" in ceilings
    assert "floor" not in ceilings


class _StubLedger:
    """A ledger `check` never queries directly — `_past_cells` is
    monkeypatched — but must still be able to `close()`. It holds no landed
    task, so `_overrun` falls back to run 19's ratio."""

    def close(self):
        pass

    def queue_lines(self):
        return []

    def tasks_by_spec(self, repo_id):
        return {}


def test_check_blocks_the_ceilings_check_4_calls_blockers_and_no_others(
    monkeypatch, capsys
):
    # Five cases: both clear, turns below/level with the peak (both block),
    # budget below the total (blocks) and level with it (does not).
    target = _spec("SA-0009", touches=2, criteria=3)
    target.max_turns = 100
    target.budget_usd = 12.0  # $3.00 over the total covers $0.80 review plus $2.00

    other = _cell("SA-2000", "bug", 2, 3)  # neither maximum, and not first
    other.peak_turns = 50
    other.plan, other.implement, other.repair = (
        driver.Spend(1, 1.0),
        driver.Spend(1, 1.0),
        driver.Spend(0, 0.0),
    )
    peak_row = _cell("SA-2001", "bug", 2, 3)
    peak_row.peak_turns = 90
    peak_row.plan, peak_row.implement, peak_row.repair = (
        driver.Spend(1, 1.0),
        driver.Spend(1, 1.0),
        driver.Spend(0, 0.0),
    )
    budget_row = _cell("SA-2002", "bug", 2, 3)
    budget_row.peak_turns = 30
    budget_row.plan, budget_row.implement, budget_row.repair = (
        driver.Spend(2, 2.0),
        driver.Spend(2, 3.0),
        driver.Spend(0, 4.0),
    )  # whole-dollar pre-review total: $9.00, safe against float drift

    rows = [other, peak_row, budget_row]
    monkeypatch.setattr(driver, "_known_specs", lambda: {"SA-0009": target})
    monkeypatch.setattr(driver, "_ledger_and_repo", lambda: (_StubLedger(), 1, "url"))
    monkeypatch.setattr(driver, "_past_cells", lambda *a, **k: rows)

    def run():
        rc = driver.cmd_check(argparse.Namespace(spec=None, spec_id="SA-0009"))
        return rc, capsys.readouterr().out

    rc, out = run()
    assert rc == 0 and "blocker:" not in out

    target.max_turns = 89  # below the 90t peak
    rc, out = run()
    assert rc == 1
    assert "blocker: max_turns=89" in out and "blocker: budget_usd" not in out

    target.max_turns = 90  # level with the peak: still a blocker
    rc, out = run()
    assert rc == 1
    assert "blocker: max_turns=90" in out and "blocker: budget_usd" not in out

    target.max_turns = 100  # clear again
    target.budget_usd = 8.0  # below the $9.00 pre-review total
    rc, out = run()
    assert rc == 1
    assert "blocker: budget_usd=8.0" in out and "blocker: max_turns" not in out

    target.budget_usd = 9.0  # level with it: not this rule's blocker
    rc, out = run()
    assert "blocker: budget_usd" not in out
    assert rc == 1 and "plus $2.00" in out  # no review headroom is


def test_check_blocks_a_ceiling_under_a_fifth_over_a_cut_off_peak(monkeypatch, capsys):
    # 2026-11-02: a cut-off peak is a floor, so clearing it bare is no margin.
    target = _spec("SA-0009", touches=2, criteria=3)
    target.budget_usd = 1000.0
    floor = _cell("SA-5000", "bug", 2, 3, peak_cut_off=True)
    floor.peak_turns = 200
    rows = [floor]
    monkeypatch.setattr(driver, "_known_specs", lambda: {"SA-0009": target})
    monkeypatch.setattr(driver, "_ledger_and_repo", lambda: (_StubLedger(), 1, "url"))
    monkeypatch.setattr(driver, "_past_cells", lambda *a, **k: rows)

    def run():
        rc = driver.cmd_check(argparse.Namespace(spec=None, spec_id="SA-0009"))
        return rc, capsys.readouterr().out

    target.max_turns = 239  # 1.195x the floor
    rc, out = run()
    assert rc == 1 and "under 1.2x SA-5000's peak 200t" in out

    target.max_turns = 240  # exactly 1.2x
    rc, out = run()
    assert rc == 0 and "blocker:" not in out

    floor.peak_cut_off = False  # a peak the cell chose to stop at is no floor
    target.max_turns = 201
    rc, out = run()
    assert rc == 0 and "blocker:" not in out


def _on_and_off_main(repo, monkeypatch):
    """A commit on `main` and one off it, at fixed shas. A clock-dated sha has
    an all-digit 8-char prefix about 2% of the time, which `_COMMIT_ID` skips."""
    monkeypatch.setenv("GIT_AUTHOR_DATE", "2026-11-09T12:00:00Z")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2026-11-09T12:00:00Z")
    on_main = _commit(repo, "a.txt", "a\n")
    _git(repo, "checkout", "-q", "-b", "side")
    off_main = _commit(repo, "b.txt", "b\n")
    _git(repo, "checkout", "-q", "main")
    assert driver._COMMIT_ID.fullmatch(on_main[:8])
    assert driver._COMMIT_ID.fullmatch(off_main[:8])
    return on_main, off_main


def test_commit_ids_names_a_commit_off_the_base_and_sets_other_hex_aside(
    empty_repo, monkeypatch
):
    # 2026-11-07: four specs cited commits a restack replaced, and cite passed.
    on_main, off_main = _on_and_off_main(empty_repo, monkeypatch)
    text = (
        f"Kept at `{on_main[:8]}`, replaced `{off_main[:8]}`, twice `{off_main}`. "
        "A digest deadbeefcafe1234 and the number 1234567 name no commit."
    )
    resolved, stale, unknown = driver._commit_ids(text, "main", cwd=empty_repo)
    assert resolved == 3
    assert stale == [off_main[:8], off_main]
    assert unknown == ["deadbeefcafe1234"]


def test_cite_blocks_a_spec_naming_a_commit_off_the_base(
    empty_repo, monkeypatch, capsys
):
    # Both callers must pass the ids through, not only the helper.
    monkeypatch.setattr(driver, "REPO", empty_repo)
    on_main, off_main = _on_and_off_main(empty_repo, monkeypatch)
    spec = empty_repo / "spec.md"
    spec.write_text(f"Kept `{on_main[:8]}`. Replaced `{off_main[:8]}`.")
    assert driver.cmd_cite(SimpleNamespace(spec_path=str(spec), base="main")) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines == [
        f"commit {off_main[:8]} is not an ancestor of main",
        "2 citation(s) checked",
    ]


def test_cite_names_a_citation_a_parent_branch_moved_or_rewrote(
    empty_repo, monkeypatch, capsys
):
    """b-c7858c: a parent that shifts a cited line leaves the line in place,
    so a plain resolve passes it. `cite` at the parent's branch maps each
    citation through the parent's diff and names the moved and the rewritten."""
    monkeypatch.setattr(driver, "REPO", empty_repo)
    monkeypatch.setattr(driver, "_TRUNK", "main")
    body = "".join(f"line {n}\n" for n in range(1, 9))
    _commit(empty_repo, "f.py", body)
    _git(empty_repo, "checkout", "-q", "-b", "parent")
    lines = body.splitlines(keepends=True)
    lines.insert(1, "added\n")  # shifts line 2 onward by one
    lines[7] = "line 7 rewritten\n"  # the trunk's line 7, now at 8
    _commit(empty_repo, "f.py", "".join(lines))
    _git(empty_repo, "checkout", "-q", "main")
    spec = empty_repo / "spec.md"
    spec.write_text(
        "Kept `f.py:1`. Moved `f.py:3-4`. Rewritten `f.py:7`. Past it `f.py:8`.\n\n"
        "Ending on the rewrite `f.py:5-7`.\n"
    )

    assert driver.cmd_cite(SimpleNamespace(spec_path=str(spec), base="parent")) == 1
    out = capsys.readouterr().out
    assert "f.py:3-4: parent moved it to f.py:4-5" in out
    assert "f.py:7: parent rewrote the cited text" in out
    assert "f.py:5-7: parent rewrote the cited text" in out
    assert "f.py:8: parent moved it to f.py:9" in out
    assert "f.py:1:" not in out

    # At the trunk itself nothing is mapped.
    assert driver.cmd_cite(SimpleNamespace(spec_path=str(spec), base="main")) == 0


def test_check_judges_the_rows_history_prints_and_no_others(monkeypatch, capsys):
    # A far-shaped, an off-type, and a past-the-limit row each carry a peak
    # above the ceiling — only the rows `history` prints may vote (b-281f0a).
    target = _spec("SA-0009", touches=2, criteria=3)
    target.max_turns = 50
    target.budget_usd = 1000.0

    far = _cell("SA-3000", "bug", 9, 9)  # far shape: cut by closeness, not type
    far.peak_turns = 999
    low = [_cell(f"SA-31{n:02d}", "bug", 2, 3) for n in range(12)]
    for row in low:
        row.peak_turns = 10
    off_type = _cell("SA-3001", "feature", 2, 3)  # same shape, wrong type
    off_type.peak_turns = 999
    overflow = _cell("SA-3002", "bug", 2, 3)  # same shape and type, past limit
    overflow.peak_turns = 999

    rows = [far, *low[:6], off_type, *low[6:], overflow]
    monkeypatch.setattr(driver, "_known_specs", lambda: {"SA-0009": target})
    monkeypatch.setattr(driver, "_ledger_and_repo", lambda: (_StubLedger(), 1, "url"))
    monkeypatch.setattr(driver, "_past_cells", lambda *a, **k: rows)

    assert driver.cmd_check(argparse.Namespace(spec=None, spec_id="SA-0009")) == 0
    assert "blocker:" not in capsys.readouterr().out


def test_check_judges_the_spec_at_the_file_it_is_given(monkeypatch, capsys, tmp_path):
    # b-bff670: `check` read the checkout's copy while the edit sat on a branch.
    from saffron.intake import load_spec

    source = sorted((REPO / ".saffron" / "specs" / "done").glob("SA-*.md"))[0]
    spec, _sha = load_spec(source)
    edited = tmp_path / source.name
    text = source.read_text()
    edited.write_text(
        re.sub(
            r"^(budget_usd: .*)$", r"\1\nestimated_lines: 7", text, count=1, flags=re.M
        )
    )
    stale = load_spec(source)[0]
    monkeypatch.setattr(driver, "_known_specs", lambda: {spec.id: stale})
    monkeypatch.setattr(driver, "_ledger_and_repo", lambda: (_StubLedger(), 1, "url"))
    monkeypatch.setattr(driver, "_past_cells", lambda *a, **k: [])
    monkeypatch.setattr(driver, "_cite_blocker", lambda *a, **k: None)

    driver.cmd_check(argparse.Namespace(spec=str(edited), spec_id=spec.id))
    assert "estimated_lines=7" in capsys.readouterr().out


def test_check_blocks_a_review_and_rebut_shortfall_and_a_thin_margin(
    monkeypatch, capsys
):
    # Worst review+rebut sum is a third row's ($5+$0, $0+$4, $3+$3 -> $6.00).
    # Each row's own pre-review total is distinct and non-zero too (below).
    target = _spec("SA-0009", touches=2, criteria=3)
    target.max_turns = 1000

    def row(spec_id, review_usd, rebut_usd, pre_review_usd):
        c = _cell(spec_id, "bug", 2, 3)
        c.plan = driver.Spend(1, pre_review_usd)
        c.implement, c.repair = driver.Spend(0, 0.0), driver.Spend(0, 0.0)
        c.peak_turns, c.review_usd, c.rebut_usd = 1, review_usd, rebut_usd
        return c

    rows = [
        row("SA-4000", 5.0, 0.0, 2.0),
        row("SA-4001", 0.0, 4.0, 1.0),
        row("SA-4002", 3.0, 3.0, 4.0),  # also the highest pre-review total
    ]
    monkeypatch.setattr(driver, "_known_specs", lambda: {"SA-0009": target})
    monkeypatch.setattr(driver, "_ledger_and_repo", lambda: (_StubLedger(), 1, "url"))
    monkeypatch.setattr(driver, "_past_cells", lambda *a, **k: rows)

    def run():
        rc = driver.cmd_check(argparse.Namespace(spec=None, spec_id="SA-0009"))
        return rc, capsys.readouterr().out

    # $12.00 minus the $4.00 pre-review total leaves $8.00, covering $6.00 + $2.00.
    target.budget_usd = 12.0
    rc, out = run()
    assert rc == 0 and "blocker:" not in out

    # $11.00 leaves $7.00: it covers $6.00 but not the $2.00 margin (2026-11-07).
    target.budget_usd = 11.0
    rc, out = run()
    assert rc == 1 and "$7.00 left" in out

    # $9.50 minus $4.00 leaves $5.50, which cannot cover $6.00.
    # Reading $9.50 raw, or subtracting some other row's total, would not be.
    target.budget_usd = 9.5
    rc, out = run()
    assert rc == 1 and "$5.50 left" in out


def test_check_with_nothing_to_compare_against_claims_no_pass(monkeypatch, capsys):
    target = _spec("SA-0009", touches=2, criteria=3)
    monkeypatch.setattr(driver, "_known_specs", lambda: {"SA-0009": target})
    monkeypatch.setattr(driver, "_ledger_and_repo", lambda: (_StubLedger(), 1, "url"))
    monkeypatch.setattr(driver, "_past_cells", lambda *a, **k: [])

    assert driver.cmd_check(argparse.Namespace(spec=None, spec_id="SA-0009")) == 0
    out = capsys.readouterr().out
    assert "no past cells of this shape to compare against" in out
    assert "check: ceilings clear this shape's history" not in out


def test_check_says_an_unretired_ancestors_review_change_is_not_in_this_specs_review(
    tmp_path, monkeypatch, capsys
):
    # b-66d1c3: a stacked child's REVIEW is main's REVIEW. `check` must say so
    # for every live ancestor whose `touches` reaches REVIEW or REBUT code.
    specs_dir = tmp_path / ".saffron" / "specs"
    specs_dir.mkdir(parents=True)
    monkeypatch.setattr(driver, "SPECS_DIR", specs_dir)
    monkeypatch.setattr(driver, "_ledger_and_repo", lambda: (_StubLedger(), 1, "url"))
    monkeypatch.setattr(driver, "_overrun", lambda *a, **k: (1, "run 19"))
    monkeypatch.setattr(driver, "_elevate_on", lambda: [])
    # A cell's checkout has no `origin/main` for `cite` to read.
    monkeypatch.setattr(driver, "_cite_blocker", lambda *a: None)

    def write(spec_id, depends_on, touches, done=False):
        target = (specs_dir / "done") if done else specs_dir
        target.mkdir(parents=True, exist_ok=True)
        lines = ["---", f"id: {spec_id}", "title: x", "type: feature"]
        if depends_on:
            lines.append(f"depends_on: [{', '.join(depends_on)}]")
        if touches:
            lines.append(f"touches: [{', '.join(touches)}]")
        lines += ["---", "", "body", ""]
        (target / f"{spec_id}-x.md").write_text("\n".join(lines))

    write(
        "SA-0910",
        ["SA-0999", "SA-0906", "SA-0903", "SA-0912"],
        ["saffron/phases/review.py"],
    )
    write(
        "SA-0906",
        ["SA-0901", "SA-0903"],
        [
            "saffron/phases/implement.py",
            "saffron/agents/prompts/turns/implement.md",
            "saffron/agents/artifacts.py",
        ],
    )
    write(
        "SA-0903",
        ["SA-0904"],
        [
            "saffron/phases/rebut.py",
            "saffron/agents/prompts/turns/verdict.md",
            "saffron/agents/prompts/turns/rebut.md",
            "saffron/agents/prompts/turns/rebut-extract.md",
        ],
    )
    write(
        "SA-0901",
        ["SA-0999", "SA-0905"],
        [
            "saffron/phases/review.py",
            "tests/test_review.py",
            "saffron/agents/prompts/turns/review.md",
            "saffron/agents/findings.py",
            "saffron/agents/prompts/review-conventions.md",
        ],
    )
    write(
        "SA-0904",
        ["SA-0910"],
        [
            "saffron/agents/prompts/review-*.md",
            "saffron/agents/prompts/turns/extraction.md",
            "saffron/agents/prompts/review-security.md",
        ],
    )
    write("SA-0905", ["SA-0907"], ["saffron/phases/review.py"], done=True)
    write("SA-0907", [], ["saffron/agents/prompts/review-correctness.md"])
    write("SA-0908", [], ["saffron/phases/review.py"], done=True)
    write("SA-0911", ["SA-0908"], ["f.py"])
    write("SA-0912", [], [])

    expected = [
        "review: SA-0903 is not retired and touches saffron/phases/rebut.py, "
        "saffron/agents/prompts/turns/verdict.md, saffron/agents/prompts/turns/rebut.md, "
        "saffron/agents/prompts/turns/rebut-extract.md. This spec's REVIEW is main's and "
        "will not run that change, so budget_usd should not assume it.",
        "review: SA-0901 is not retired and touches saffron/phases/review.py, "
        "saffron/agents/prompts/turns/review.md, saffron/agents/findings.py, "
        "saffron/agents/prompts/review-conventions.md. This spec's REVIEW is main's and "
        "will not run that change, so budget_usd should not assume it.",
        "review: SA-0904 is not retired and touches saffron/agents/prompts/review-*.md, "
        "saffron/agents/prompts/turns/extraction.md, "
        "saffron/agents/prompts/review-security.md. This spec's REVIEW is main's and "
        "will not run that change, so budget_usd should not assume it.",
        "review: SA-0907 is not retired and touches "
        "saffron/agents/prompts/review-correctness.md. This spec's REVIEW is main's and "
        "will not run that change, so budget_usd should not assume it.",
        # b-a09d30: a spec with no `touches` hides its REVIEW reach.
        "review: SA-0912 is not retired and declares no touches, so whether it "
        "changes REVIEW cannot be read from its frontmatter.",
    ]

    def review_lines(out):
        return sorted(line for line in out.splitlines() if line.startswith("review:"))

    monkeypatch.setattr(driver, "_past_cells", lambda *a, **k: [])
    rc = driver.cmd_check(argparse.Namespace(spec=None, spec_id="SA-0910"))
    out = capsys.readouterr().out
    assert rc == 0
    assert review_lines(out) == sorted(expected)

    monkeypatch.setattr(
        driver, "_past_cells", lambda *a, **k: [_cell("SA-2000", "feature", 1, 0)]
    )
    rc = driver.cmd_check(argparse.Namespace(spec=None, spec_id="SA-0910"))
    out = capsys.readouterr().out
    assert rc == 0
    assert review_lines(out) == sorted(expected)
    assert "check: ceilings clear this shape's history" in out

    monkeypatch.setattr(driver, "_past_cells", lambda *a, **k: [])
    rc = driver.cmd_check(argparse.Namespace(spec=None, spec_id="SA-0911"))
    out = capsys.readouterr().out
    assert rc == 0
    assert review_lines(out) == []

    with monkeypatch.context() as m:
        from saffron import intake

        stub = _spec("SA-0912", spec_type="feature", touches=0, criteria=0)
        stub.touches = ["saffron/phases/review.py"]
        m.setattr(driver, "_known_specs", lambda: {"SA-0912": stub})

        def boom(_directory):
            raise AssertionError("discover_specs must not be called")

        m.setattr(intake, "discover_specs", boom)

        rc = driver.cmd_check(argparse.Namespace(spec=None, spec_id="SA-0912"))
        out = capsys.readouterr().out
        assert rc == 0
        assert review_lines(out) == []


def _spec_text(max_turns):
    return f"---\nid: SA-0001\ntitle: x\ntype: bug\nmax_turns: {max_turns}\n---\n"


def test_spec_at_reads_the_spec_as_it_stood_at_the_commit(empty_repo):
    # SA-0087@24edb32's header showed its later 90 turns, not the 60 it was run at.
    tmp_path = empty_repo
    specs = tmp_path / ".saffron" / "specs"
    (specs / "done").mkdir(parents=True)
    first = _commit(tmp_path, ".saffron/specs/SA-0001-x.md", _spec_text(60))
    _git(tmp_path, "mv", ".saffron/specs/SA-0001-x.md", ".saffron/specs/done/")
    second = _commit(tmp_path, ".saffron/specs/done/SA-0001-x.md", _spec_text(90))

    assert driver._spec_at("SA-0001", first, cwd=tmp_path).max_turns == 60
    assert driver._spec_at("SA-0001", second, cwd=tmp_path).max_turns == 90
    assert driver._spec_at("SA-0002", second, cwd=tmp_path) is None


def test_spec_at_reads_a_spec_that_todays_intake_refuses_as_a_disclosed_mutant(
    empty_repo,
):
    # SA-0063 predates item 82's check; `history` still needs its shape.
    tmp_path = empty_repo
    (tmp_path / ".saffron" / "specs").mkdir(parents=True)
    text = (
        "---\n"
        "id: SA-0063\n"
        "title: x\n"
        "type: bug\n"
        "max_turns: 42\n"
        "acceptance:\n"
        "  - claim: does the thing\n"
        "    witness: tests/test_x.py::test_thing\n"
        "    mutant:\n"
        "      file: x.py\n"
        "      find: 'return True'\n"
        "---\n"
        "The current code has `return True` at the end.\n"
    )
    commit = _commit(tmp_path, ".saffron/specs/SA-0063-x.md", text)

    spec = driver._spec_at("SA-0063", commit, cwd=tmp_path)

    assert spec is not None
    assert spec.id == "SA-0063"
    assert spec.max_turns == 42


def test_specs_at_reads_other_specs_as_they_stood_and_keeps_todays_where_absent(
    empty_repo,
):
    # A blind review ranks past cells by shape; today's text for them is later
    # than the base it reviews.
    tmp_path = empty_repo
    (tmp_path / ".saffron" / "specs").mkdir(parents=True)
    then = _commit(tmp_path, ".saffron/specs/SA-0001-x.md", _spec_text(60))
    _commit(tmp_path, ".saffron/specs/SA-0001-x.md", _spec_text(90))
    today = {"SA-0001": _spec("SA-0001"), "SA-0002": _spec("SA-0002")}
    today["SA-0001"].max_turns = 90

    shapes = driver._specs_at(then, today, cwd=tmp_path)

    assert shapes["SA-0001"].max_turns == 60
    assert shapes["SA-0002"] is today["SA-0002"]  # no text at `then` to read


def test_history_before_shows_every_spec_as_it_stood_and_none_of_the_targets_cells(
    empty_repo, monkeypatch, capsys
):
    # The helpers above were each tested; that `cmd_history` wires all four
    # into `--before` was not, and a mutant dropping any one passed.
    from saffron.ledger import Ledger

    tmp_path = empty_repo
    (tmp_path / ".saffron" / "specs").mkdir(parents=True)
    monkeypatch.setenv(
        "GIT_COMMITTER_DATE", "2000-01-01T00:00:00Z"
    )  # before every cell
    early = _commit(tmp_path, ".saffron/specs/SA-0001-x.md", _spec_text(60))
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2099-01-01T00:00:00Z")  # after every cell
    then = _commit(
        tmp_path,
        ".saffron/specs/SA-0002-y.md",
        "---\nid: SA-0002\ntitle: y\ntype: bug\ntouches: [a.py, b.py]\n---\n",
    )
    ledger, repo_id = _ledger_with_one_cell(tmp_path)
    other = ledger.create_task(
        ledger.create_run(repo_id, "b" * 40), "SA-0002", "t" * 40, "saffron/SA-0002"
    )
    ledger.close_attempt(
        ledger.open_attempt(other, "IMPLEMENTING"),
        session_id=None,
        subtype="success",
        terminal_reason=None,
        num_turns=5,
        cost_usd_est=0.5,
    )
    today = {"SA-0001": _spec("SA-0001"), "SA-0002": _spec("SA-0002", touches=9)}
    today["SA-0001"].max_turns = 90
    real_git = driver._git
    monkeypatch.setattr(driver, "_git", lambda *a, cwd=None: real_git(*a, cwd=tmp_path))
    monkeypatch.setattr(driver, "_known_specs", lambda: today)
    ledger.close()
    monkeypatch.setattr(  # `cmd_history` closes the ledger it is handed
        driver,
        "_ledger_and_repo",
        lambda: (Ledger(tmp_path / "ledger.db"), repo_id, "u"),
    )

    args = SimpleNamespace(spec_id="SA-0001", before=early, limit=12, spec=None)
    assert driver.cmd_history(args) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[1:] == ["ceilings: no past cells of this shape to compare against"]

    args = SimpleNamespace(spec_id="SA-0001", before=then, limit=12, spec=None)
    assert driver.cmd_history(args) == 0

    header, *rest = capsys.readouterr().out.splitlines()
    *cells, ceilings = rest
    assert "max_turns=60" in header
    assert "budget_usd=" in header
    assert [line.split()[0] for line in cells] == ["SA-0002"]
    assert "touches=2" in cells[0]
    assert ceilings.startswith("ceilings:")


def test_history_reads_its_target_from_a_given_path_or_ref(
    empty_repo, monkeypatch, capsys
):
    # Run 8: from `main`, `history` showed SA-0102's old ceilings for a spec edited on a branch.
    from saffron.ledger import Ledger

    tmp_path = empty_repo
    (tmp_path / ".saffron" / "specs").mkdir(parents=True)
    branch = _commit(tmp_path, ".saffron/specs/SA-0001-x.md", _spec_text(75))
    ledger, repo_id = _ledger_with_one_cell(tmp_path)
    ledger.close()
    real_git = driver._git
    monkeypatch.setattr(driver, "_git", lambda *a, cwd=None: real_git(*a, cwd=tmp_path))
    monkeypatch.setattr(driver, "_known_specs", lambda: {"SA-0001": _spec("SA-0001")})
    monkeypatch.setattr(
        driver,
        "_ledger_and_repo",
        lambda: (Ledger(tmp_path / "ledger.db"), repo_id, "u"),
    )
    edited = tmp_path / "edited.md"
    edited.write_text(_spec_text(90))

    def header(spec):
        args = SimpleNamespace(spec_id="SA-0001", before=None, limit=12, spec=spec)
        assert driver.cmd_history(args) == 0
        return capsys.readouterr().out.splitlines()[0]

    assert "max_turns=60" in header(None)
    assert "max_turns=75" in header(branch)
    assert "max_turns=90" in header(str(edited))

    # A path to another spec must not price that spec under this id.
    other = tmp_path / "other.md"
    other.write_text(_spec_text(90).replace("SA-0001", "SA-0002"))
    args = SimpleNamespace(spec_id="SA-0001", before=None, limit=12, spec=str(other))
    assert driver.cmd_history(args) == 1
    assert "SA-0002" in capsys.readouterr().err


def test_commit_time_is_utc_in_the_ledgers_own_format(tmp_path):
    env = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_COMMITTER_DATE": "2026-09-14T12:00:00-07:00",
        "GIT_AUTHOR_DATE": "2026-09-14T12:00:00-07:00",
    }
    for argv in (
        ["git", "init", "-q", "-b", "main"],
        [
            "git",
            "-c",
            "user.email=t@example.com",
            "-c",
            "user.name=t",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "c",
        ],
    ):
        subprocess.run(argv, cwd=tmp_path, env=env, check=True)

    assert driver._commit_time("HEAD", cwd=tmp_path) == "2026-09-14 19:00:00"


def test_a_linked_stack_is_marked_ready_only_once_every_base_reads_back(
    loop, monkeypatch
):
    # Operator decision (2026-09-18): drafts are PACKAGE's, and a reviewed,
    # linked stack is handed over ready.
    rows = [
        loop.row(0, state="READY_FOR_REVIEW", pr=10),
        loop.row(1, state="READY_FOR_REVIEW", pr=11),
    ]
    ran = []
    monkeypatch.setattr(driver, "_load", lambda: rows)
    monkeypatch.setattr(driver, "_stack_order", lambda _rows: (rows, []))
    monkeypatch.setattr(driver, "_stack_conflicts", lambda _heads, **_k: [])
    monkeypatch.setattr(driver, "_trunk", lambda: "origin/main")
    monkeypatch.setattr(
        driver.subprocess,
        "run",
        lambda cmd, **_k: ran.append(cmd) or subprocess.CompletedProcess(cmd, 0),
    )
    bases = {10: "main", 11: rows[0].branch}
    monkeypatch.setattr(driver, "_gh_pr_field", lambda n, _name: bases[n])

    assert driver.cmd_stack(argparse.Namespace(execute=True)) == 0
    assert [c for c in ran if c[:3] == ["gh", "pr", "ready"]] == [
        ["gh", "pr", "ready", "10"],
        ["gh", "pr", "ready", "11"],
    ]

    ran.clear()
    bases[11] = "main"
    assert driver.cmd_stack(argparse.Namespace(execute=True)) == 1
    assert not [c for c in ran if c[:3] == ["gh", "pr", "ready"]]


def test_the_step_5_pull_request_is_linked_on_top_and_marked_ready(loop, monkeypatch):
    """Step 5's pull request opens after the stack is linked. `--top` links it
    above the last layer, reads its base back, and marks it ready."""
    rows = [
        loop.row(0, state="READY_FOR_REVIEW", pr=10),
        loop.row(1, state="READY_FOR_REVIEW", pr=11),
    ]
    ran = []
    monkeypatch.setattr(driver, "_load", lambda: rows)
    monkeypatch.setattr(driver, "_stack_order", lambda _rows: (rows, []))
    monkeypatch.setattr(driver, "_stack_conflicts", lambda _heads, **_k: [])
    monkeypatch.setattr(driver, "_trunk", lambda: "origin/main")
    monkeypatch.setattr(
        driver.subprocess,
        "run",
        lambda cmd, **_k: ran.append(cmd) or subprocess.CompletedProcess(cmd, 0),
    )
    fields = {
        (10, "baseRefName"): "main",
        (11, "baseRefName"): rows[0].branch,
        (12, "baseRefName"): rows[1].branch,
        (12, "headRefName"): "joel/spec-loop-run-9",
    }
    monkeypatch.setattr(driver, "_gh_pr_field", lambda n, name: fields[(n, name)])

    assert driver.cmd_stack(argparse.Namespace(execute=True, top=12)) == 0
    assert ["gh", "stack", "link", "10", "11", "12"] in ran
    assert [c[3] for c in ran if c[:3] == ["gh", "pr", "ready"]] == ["10", "11", "12"]

    ran.clear()
    fields[(12, "baseRefName")] = "main"
    assert driver.cmd_stack(argparse.Namespace(execute=True, top=12)) == 1
    assert not [c for c in ran if c[:3] == ["gh", "pr", "ready"]]


def test_a_finish_layer_and_step_5_both_link_above_the_last_layer(loop, monkeypatch):
    """Run 89 linked a finish's layer and step 5 by hand, since `--top` took one
    pull request (b-67ab3a). Each repeated `--top` links above the one before."""
    rows = [
        loop.row(0, state="READY_FOR_REVIEW", pr=10),
        loop.row(1, state="READY_FOR_REVIEW", pr=11),
    ]
    ran = []
    monkeypatch.setattr(driver, "_load", lambda: rows)
    monkeypatch.setattr(driver, "_stack_order", lambda _rows: (rows, []))
    monkeypatch.setattr(driver, "_stack_conflicts", lambda _heads, **_k: [])
    monkeypatch.setattr(driver, "_trunk", lambda: "origin/main")
    monkeypatch.setattr(
        driver.subprocess,
        "run",
        lambda cmd, **_k: ran.append(cmd) or subprocess.CompletedProcess(cmd, 0),
    )
    fields = {
        (10, "baseRefName"): "main",
        (11, "baseRefName"): rows[0].branch,
        (12, "baseRefName"): rows[1].branch,
        (12, "headRefName"): "saffron/batch-9-finish",
        (13, "baseRefName"): "saffron/batch-9-finish",
        (13, "headRefName"): "joel/spec-loop-run-9",
    }
    monkeypatch.setattr(driver, "_gh_pr_field", lambda n, name: fields[(n, name)])

    assert driver.cmd_stack(argparse.Namespace(execute=True, top=[12, 13])) == 0
    assert ["gh", "stack", "link", "10", "11", "12", "13"] in ran
    assert [c[3] for c in ran if c[:3] == ["gh", "pr", "ready"]] == [
        "10",
        "11",
        "12",
        "13",
    ]

    ran.clear()
    fields[(13, "baseRefName")] = rows[1].branch
    assert driver.cmd_stack(argparse.Namespace(execute=True, top=[12, 13])) == 1
    assert not [c for c in ran if c[:3] == ["gh", "pr", "ready"]]


def test_a_dropped_spec_with_an_open_pull_request_is_no_layer(loop):
    """Run 89 dropped `SA-0460` with #1371 still open, and `stack` listed it
    (b-67ab3a). A dropped row stays out of the stack."""
    rows = [
        loop.row(0, state="READY_FOR_REVIEW", pr=10),
        loop.row(1, state="READY_FOR_REVIEW", pr=11),
        loop.row(2, state="READY_FOR_REVIEW", pr=12),
    ]
    rows[1].dropped = "the operator dropped it"

    order, _warnings = driver._stack_order(rows)
    assert [p.pr for p in order] == [10, 12]


def test_an_exhausted_task_with_a_pull_request_is_a_layer_in_the_middle(
    loop, monkeypatch, capsys
):
    # b-2247dd: SA-0204 ended `EXHAUSTED` with draft #678, and `stack`, `size`
    # and `rebase` each left it out, so the delegate linked and measured it by hand.
    bottom, middle, top = loop.ids[:3]
    driver._save(
        [
            loop.row(0, state="READY_FOR_REVIEW", pr=10),
            loop.row(1, state="EXHAUSTED", pr=11, depends_on=[bottom]),
            loop.row(2, state="READY_FOR_REVIEW", pr=12, depends_on=[middle]),
        ]
    )
    order, warnings = driver._stack_order(driver._load())
    assert [p.spec_id for p in order] == [bottom, middle, top]
    assert warnings == []

    from saffron.repos import policy

    measured = {}
    monkeypatch.setattr(driver, "_known_specs", lambda: {})
    monkeypatch.setattr(driver, "_trunk", lambda: "origin/main")
    monkeypatch.setattr(
        driver,
        "_own_base",
        lambda upper, below, _trunk: measured.setdefault(upper, below)[0],
    )
    monkeypatch.setattr(
        policy,
        "load_policy",
        lambda _root: (SimpleNamespace(integrity=SimpleNamespace(test_paths=[])), "s"),
    )
    monkeypatch.setattr(
        driver, "_size", lambda *_a, **_k: SimpleNamespace(status="pass", summary="ok")
    )
    for spec_id in (middle, top):
        assert driver.cmd_size(argparse.Namespace(spec_id=spec_id)) == 0
    assert measured[f"origin/saffron/{top}"] == [
        f"origin/saffron/{bottom}",
        f"origin/saffron/{middle}",
    ]

    chained = []
    monkeypatch.setattr(
        driver,
        "_layers",
        lambda branches, _trunk: (
            chained.extend(branches)
            or [driver.Layer(b, "t", "f", "o") for b in branches]
        ),
    )
    monkeypatch.setattr(driver, "_git", lambda *_a, **_k: "not the fork")
    assert driver.cmd_rebase(argparse.Namespace(execute=False)) == 0
    assert chained == [f"saffron/{s}" for s in (bottom, middle, top)]


def test_a_held_spec_is_passed_over_until_released(loop):
    # Run 7: `next` named SA-0100 while its edit sat in an open pull request,
    # and a cell started then would have run the old text.
    first, second, *_ = loop.ids
    driver._save([loop.row(0), loop.row(1)])

    assert (
        driver.cmd_hold(argparse.Namespace(spec_id=first, why="#333", release=False))
        == 0
    )
    chosen, note = driver._next_spec(driver._load(), again=False)
    assert chosen.spec_id == second
    assert f"held {first}: #333" in note

    assert (
        driver.cmd_hold(argparse.Namespace(spec_id=first, why=None, release=True)) == 0
    )
    chosen, _note = driver._next_spec(driver._load(), again=False)
    assert chosen.spec_id == first


def test_a_resnapshot_releases_a_hold(loop):
    held, *_ = loop.ids
    driver._save([loop.row(0, held="#333", last_state="RATE_LIMITED")])
    loop.scan_returns(0)

    assert driver.cmd_snapshot(argparse.Namespace(force=True, new=False, add=None)) == 0

    [row] = driver._load()
    assert (row.spec_id, row.held) == (held, None)


def _probe(root, find, replace, *command):
    return argparse.Namespace(
        file="mod.py", find=find, replace=replace, root=root, run=list(command)
    )


def test_a_probe_whose_find_misses_runs_nothing(tmp_path, capsys):
    # Run 7, #338: two probes whose find text missed still printed "1 passed",
    # which reads exactly like a survivor.
    (tmp_path / "mod.py").write_text("x = 1\n")
    marker = tmp_path / "ran"
    args = _probe(
        tmp_path, "x = 2", "x = 3", sys.executable, "-c", f"open({str(marker)!r}, 'w')"
    )

    assert driver.cmd_probe(args) == 1
    assert "matches 0 times" in capsys.readouterr().err
    assert not marker.exists()
    assert (tmp_path / "mod.py").read_text() == "x = 1\n"


@pytest.mark.parametrize(
    ("script", "verdict"),
    [
        ("import mod; assert mod.x == 1", "killed\n"),
        ("import mod", "survived\n"),
        (
            "print('FAILED t.py::a - TypeError: boom'); raise SystemExit(1)",
            "killed only by errors",
        ),
    ],
)
def test_a_probe_reports_its_verdict_and_restores_the_file(
    tmp_path, capsys, script, verdict
):
    (tmp_path / "mod.py").write_text("x = 1\n")

    assert (
        driver.cmd_probe(
            _probe(tmp_path, "x = 1", "x = 2", sys.executable, "-c", script)
        )
        == 0
    )

    assert capsys.readouterr().out.startswith(verdict)
    assert (tmp_path / "mod.py").read_text() == "x = 1\n"


def test_a_probe_prints_its_verdict_apart_from_a_warning_on_stderr(tmp_path, capsys):
    # Run 8, #351: uv's VIRTUAL_ENV warning was the last line, so it shared the
    # verdict's line, and filtering it out hid a `survived`.
    (tmp_path / "mod.py").write_text("x = 1\n")
    script = (
        "import sys, mod; print('1 passed')\n"
        "sys.stderr.write('warning: `VIRTUAL_ENV=x` does not match\\n')"
    )

    assert (
        driver.cmd_probe(
            _probe(tmp_path, "x = 1", "x = 2", sys.executable, "-c", script)
        )
        == 0
    )

    verdict, *rest = capsys.readouterr().out.splitlines()
    assert verdict == "survived"
    assert "  stdout: 1 passed" in rest
    assert "  stderr: warning: `VIRTUAL_ENV=x` does not match" in rest


@pytest.mark.parametrize(
    "test_body",
    [
        # pytest wraps its summary at COLUMNS, and a long name loses the
        # ` - AttributeError` the verdict reads.
        "def test_a_sentence_long_enough_that_pytest_cuts_its_summary_row_short():\n"
        "    assert mod.C.value == 1\n",
        # A captured log line starts with ERROR too, and matched no error name.
        "def test_logs():\n"
        "    logging.getLogger().error('boom')\n"
        "    assert mod.C.value == 1\n",
    ],
    ids=["long-name", "logged-error"],
)
def test_a_probe_that_only_raised_is_not_killed_under_real_pytest(
    tmp_path, monkeypatch, capsys, test_body
):
    monkeypatch.setenv("COLUMNS", "80")
    (tmp_path / "mod.py").write_text("class C:\n    value = 1\n")
    (tmp_path / "test_mod.py").write_text(
        "import logging\nimport mod\n\n\n" + test_body
    )
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]

    assert (
        driver.cmd_probe(
            _probe(tmp_path, "value = 1", "other = 1", *command, "test_mod.py")
        )
        == 0
    )

    assert capsys.readouterr().out.startswith("killed only by errors")


def test_a_probe_reads_pytests_summary_through_forced_colour(
    tmp_path, monkeypatch, capsys
):
    # Claude Code exports FORCE_COLOR, and pytest then colours its summary rows.
    monkeypatch.setenv("FORCE_COLOR", "3")
    (tmp_path / "mod.py").write_text("class C:\n    value = 1\n")
    (tmp_path / "test_mod.py").write_text(
        "import mod\n\n\ndef test_value():\n    assert mod.C.value == 1\n"
    )
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]

    assert (
        driver.cmd_probe(
            _probe(tmp_path, "value = 1", "other = 1", *command, "test_mod.py")
        )
        == 0
    )

    out = capsys.readouterr().out
    assert out.startswith("killed only by errors")
    assert "\x1b[" not in out


def test_a_probe_whose_command_is_missing_fails_and_restores(tmp_path, capsys):
    (tmp_path / "mod.py").write_text("x = 1\n")

    assert driver.cmd_probe(_probe(tmp_path, "x = 1", "x = 2", "no-such-binary")) == 1
    assert "no-such-binary" in capsys.readouterr().err
    assert (tmp_path / "mod.py").read_text() == "x = 1\n"


def test_probe_parses_its_options_before_the_command(tmp_path, monkeypatch, capsys):
    # Run 7: `nargs=REMAINDER` after the file swallowed `--find`, and the tests
    # above call `cmd_probe` directly, so none saw it.
    (tmp_path / "mod.py").write_text("x = 1\n")
    argv = ["probe", "mod.py", "--find", "x = 1", "--replace", "x = 2"]
    argv += ["--root", str(tmp_path), "--", sys.executable, "-c", "import mod"]
    monkeypatch.setattr(sys, "argv", ["driver.py", *argv])
    monkeypatch.syspath_prepend(str(tmp_path))

    assert driver.main() == 0
    assert capsys.readouterr().out.startswith("survived\n")


def test_only_probe_takes_a_command_after_the_separator(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["driver.py", "status", "--", "true"])

    with pytest.raises(SystemExit) as exit_:
        driver.main()
    assert exit_.value.code == 2


def test_cite_resolves_a_specs_citations_at_the_base_commit(
    empty_repo, monkeypatch, capsys
):
    """Twelve wrong shapes of `cite` this kills. It reads the working tree
    instead of `--base`, or reports a citation that resolves. It swaps the
    exit code, or its boundary sits off by one at a file's last line. It
    requires `/` and misses a bare filename, or the reverse. It drops a range's
    end or the whole range. It treats a host and port or a dotted module name
    as a citation, or lets the empty suffix into the known set. It prints
    defects with no count line, or prints one only when it reports no defect."""
    repo = empty_repo
    monkeypatch.setattr(driver, "REPO", repo)
    thing = "\n".join(f"line {i}" for i in range(1, 21)) + "\n"  # 20 lines
    (repo / "pkg").mkdir()
    (repo / "pkg" / "thing.py").write_text(thing)
    (repo / "pkg" / "README").write_text("no suffix at all\n")
    (repo / "run.zzz").write_text("a\nb\nc\nd\n")  # 4 lines, an unlisted suffix
    _git(repo, "add", "pkg/thing.py", "pkg/README", "run.zzz")
    _git(repo, "commit", "-qm", "fixture")
    base = _git(repo, "rev-parse", "HEAD")

    # A read from the working tree, not the committed blob, would see this.
    (repo / "pkg" / "thing.py").write_text("only\ntwo\n")

    clean = (
        "The loop reads `pkg/thing.py:5` for its shape. It also reads "
        "`pkg/thing.py:20` at the tail. A `localhost:8080` fixture stub sits "
        "beside it, never a citation. Neither is `importlib.util:3`. Nor is "
        "a plain `06:30` deploy window."
    )
    spec = repo / "spec.md"
    spec.write_text(clean)
    assert driver.cmd_cite(SimpleNamespace(spec_path=str(spec), base=base)) == 0
    out = capsys.readouterr().out
    assert out == "2 citation(s) checked\n"

    defective = clean + (
        " A now-missing `pkg/missing.py:5` citation points at nothing. Another "
        "dangling `dir/README:3` points at nothing too. The range "
        "`pkg/thing.py:2-999` overruns the file. The helper `run.zzz:9` "
        "overruns too."
    )
    spec.write_text(defective)
    assert driver.cmd_cite(SimpleNamespace(spec_path=str(spec), base=base)) == 1
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert lines[:-1] == [
        f"pkg/missing.py:5: no such file at {base}",
        f"dir/README:3: no such file at {base}",
        f"pkg/thing.py:2-999: pkg/thing.py has 20 lines at {base}",
        f"run.zzz:9: run.zzz has 4 lines at {base}",
    ]
    assert lines[-1] == "6 citation(s) checked"


def test_cite_anchors_a_bare_line_number_inside_its_own_paragraph(
    empty_repo, monkeypatch, capsys
):
    """Eight wrong anchors this kills. It never anchors to a plain backticked
    path with no line number of its own. It anchors only from a plain path and
    never from an explicit `path:n`, or the reverse, skipping the path test. It
    drops a bare number, or lets a paragraph inherit the path above it. It
    passes an unanchored bare number with no report, or skips a bare range. It
    skips the missing-file and past-end checks for an anchored bare citation."""
    repo = empty_repo
    monkeypatch.setattr(driver, "REPO", repo)
    (repo / "a").mkdir()
    (repo / "b").mkdir()
    (repo / "a" / "thing.py").write_text(
        "\n".join(f"a{i}" for i in range(1, 31)) + "\n"
    )
    (repo / "b" / "other.py").write_text(
        "\n".join(f"b{i}" for i in range(1, 51)) + "\n"
    )
    _git(repo, "add", "a/thing.py", "b/other.py")
    _git(repo, "commit", "-qm", "fixture")
    base = _git(repo, "rev-parse", "HEAD")

    spec = repo / "spec.md"
    spec.write_text(
        "The loop reads `a/thing.py` for its shape. See `:5` for where it starts "
        "and `:31` for the tail.\n"
        "\n"
        "Read `b/other.py:3` for the check. It matches no `importlib.util:2`. "
        "Then `:4` confirms it.\n"
        "\n"
        "Nothing here names a path. See `:9-45` for confirmation.\n"
    )

    assert driver.cmd_cite(SimpleNamespace(spec_path=str(spec), base=base)) == 1
    out = capsys.readouterr().out
    assert out.splitlines() == [
        f"a/thing.py:31: a/thing.py has 30 lines at {base}",
        ":9-45: no path named earlier in its paragraph",
        "5 citation(s) checked",
    ]


def test_cite_reports_a_citation_whose_quoted_text_sits_on_other_lines(
    empty_repo, monkeypatch, capsys
):
    """A range off the construct its sentence names reports as the core check does."""
    from saffron.spec_citations import citation_defects

    repo = empty_repo
    monkeypatch.setattr(driver, "REPO", repo)
    lines = [f"L{i}" for i in range(1, 72)]
    lines[2] = "alpha marker"  # line 3, "alpha" found elsewhere (case 1)
    lines[4] = "delta marker"  # line 5, "delta" found elsewhere (case 4)
    lines[6] = "alpha marker"  # line 7, "alpha" found elsewhere (case 1)
    lines[8] = "omega marker"  # line 9, "omega" found elsewhere (case 5)
    lines[24] = "beta marker"  # line 25, inside case 2's range, not its first line
    lines[44] = "epsilon marker"  # line 45, inside case 4's range
    lines[64] = "iota marker"  # line 65, inside case 6's range only if merged in
    lines[70] = "theta marker"  # line 71, "theta" found elsewhere (case 6)
    (repo / "mod").mkdir()
    (repo / "mod" / "lib.py").write_text("\n".join(lines) + "\n")
    (repo / ".saffron").mkdir()
    (repo / ".saffron" / "policy.yaml").write_text(
        "citations:\n  definitions: ['{name} marker']\n"
    )
    _git(repo, "add", "mod/lib.py", ".saffron/policy.yaml")
    _git(repo, "commit", "-qm", "fixture")
    base = _git(repo, "rev-parse", "HEAD")

    spec = repo / "spec.md"
    spec.write_text(
        # Case 1: a bare citation, "alpha" at two other lines, none in range.
        "The module `mod/lib.py` explains this. The `alpha` value sits at "
        "`:11-20` supposedly.\n"
        "\n"
        # Case 2: a range citation. "beta" sits inside it, below its first line.
        "Here `mod/lib.py:21-30` holds the `beta` reading directly.\n"
        "\n"
        # Case 3: a bare citation. "gamma" sits nowhere in the file at all.
        "The module `mod/lib.py` is unrelated here. It holds `gamma` at "
        "`:31-40` supposedly.\n"
        "\n"
        # Case 4: two strings. "epsilon" is in range and "delta" is not, so no report.
        "Here `delta` and `epsilon` both matter, at `mod/lib.py:41-50` precisely.\n"
        "\n"
        # Case 5: two strings, neither in range. "omega" sits elsewhere, "zeta" nowhere.
        "Both `zeta` and `omega` are claimed, at `mod/lib.py:51-60` exactly.\n"
        "\n"
        # Case 6: a period before a digit must still end the sentence, or the
        # next sentence's "iota" (in range) wrongly suppresses this report.
        "Here `theta` sits far off, at `mod/lib.py:61-70` presently. 9 more "
        "items hold `iota` too.\n"
    )

    assert driver.cmd_cite(SimpleNamespace(spec_path=str(spec), base=base)) == 1
    defects = capsys.readouterr().out.splitlines()[:-1]
    assert defects == [d.line for d in citation_defects(repo, base, spec.read_text())]
    assert defects[0].startswith("mod/lib.py:11-20: ")


def _cite_tree(monkeypatch, root):
    """A queued `SA-0001` file under `root`, with `check`'s ledger stubbed."""
    specs_dir = root / ".saffron" / "specs"
    specs_dir.mkdir(parents=True)
    monkeypatch.setattr(driver, "REPO", root)
    monkeypatch.setattr(driver, "SPECS_DIR", specs_dir)
    monkeypatch.setattr(driver, "_ledger_and_repo", lambda: (_StubLedger(), 1, "url"))
    monkeypatch.setattr(driver, "_past_cells", lambda *a, **k: [])
    monkeypatch.setattr(driver, "_known_specs", lambda: {"SA-0001": _spec("SA-0001")})
    spec = specs_dir / "SA-0001-s.md"
    spec.write_text("Reads `mod.py:2`.\n")
    return spec


@pytest.mark.parametrize("retired", [False, True])
def test_cite_takes_a_spec_id_as_well_as_a_path(monkeypatch, tmp_path, capsys, retired):
    # b-b1a7d4: `driver.py cite SA-0152` failed with "no such spec".
    spec = _cite_tree(monkeypatch, tmp_path)
    if retired:
        (spec.parent / "done").mkdir()
        spec = spec.rename(spec.parent / "done" / spec.name)
    seen = []
    monkeypatch.setattr(
        driver, "_cite_defects", lambda path, ref: seen.append((path, ref)) or (1, [])
    )

    assert driver.cmd_cite(SimpleNamespace(spec_path="SA-0001", base="b")) == 0
    assert seen == [(spec, "b")]
    assert driver.cmd_cite(SimpleNamespace(spec_path="SA-0002", base="b")) == 1
    assert "no such spec: SA-0002" in capsys.readouterr().err


def test_cite_and_check_report_what_the_batchs_citation_check_reports(
    empty_repo, monkeypatch, capsys
):
    """`cite` and `check` print what the core check reports for one spec
    text at one ref, in its words and with its count."""
    from saffron.spec_citations import citation_count_and_defects

    spec = _cite_tree(monkeypatch, empty_repo)
    (empty_repo / "mod.py").write_text("a\nalpha\nc\nd\ne\n")
    _git(empty_repo, "add", "mod.py")
    _git(empty_repo, "commit", "-qm", "trunk")
    _git(empty_repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    spec.write_text(
        "The `alpha` line sits at `mod.py:4`. See `mod.py:0`, `mod.py:5-3`, "
        "`gone.py:1` and `mod.py:9`.\n\nSee `:2`.\n"
    )
    count, defects = citation_count_and_defects(
        empty_repo, "origin/main", spec.read_text()
    )
    assert (count, len(defects)) == (6, 5)

    args = SimpleNamespace(spec_path=str(spec), base="origin/main")
    assert driver.cmd_cite(args) == 1
    assert capsys.readouterr().out.splitlines() == [
        *[d.line for d in defects],
        "6 citation(s) checked",
    ]
    assert driver.cmd_check(argparse.Namespace(spec=None, spec_id="SA-0001")) == 1
    out = capsys.readouterr().out.splitlines()
    assert [x for x in out if x.startswith("cite: ")] == [
        f"cite: {d.line}" for d in defects
    ]
    assert "blocker: 5 of 6 citation(s) do not resolve at origin/main" in out


def test_cite_and_check_block_a_citation_no_single_construct_it_names_holds(
    empty_repo, monkeypatch, capsys
):
    """`cite` and `check` take the new rule through the core call they
    already make, with no change to the driver itself (b-b664d1)."""
    spec = _cite_tree(monkeypatch, empty_repo)
    (empty_repo / "mod.py").write_text(
        'def _finish():\n    return None\n\n\ndef _state():\n    return "EXHAUSTED"\n'
    )
    (empty_repo / ".saffron" / "policy.yaml").write_text(
        "citations:\n  definitions:\n    - '\\s*def\\s+{name}\\b'\n"
    )
    _git(empty_repo, "add", "mod.py", ".saffron/policy.yaml")
    _git(empty_repo, "commit", "-qm", "trunk")
    _git(empty_repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    spec.write_text(
        "The helper `_finish` and the word `EXHAUSTED` sit at `mod.py:5-6`.\n"
    )

    line = "mod.py:5-6: no single construct it names holds it (they sit at mod.py:1-2)"
    args = SimpleNamespace(spec_path=str(spec), base="origin/main")
    assert driver.cmd_cite(args) == 1
    assert capsys.readouterr().out.splitlines() == [line, "1 citation(s) checked"]

    assert driver.cmd_check(argparse.Namespace(spec=None, spec_id="SA-0001")) == 1
    out = capsys.readouterr().out.splitlines()
    assert [x for x in out if x.startswith("cite: ")] == [f"cite: {line}"]
    assert "blocker: 1 of 1 citation(s) do not resolve at origin/main" in out


def test_cite_and_check_print_what_the_core_check_returns_or_raises(
    tmp_path, monkeypatch, capsys
):
    """The driver keeps no rule of its own. A core `GitError` or `PolicyError`
    is reported as the driver's own error."""
    import saffron.spec_citations as spec_citations
    from saffron.repos.mirror import GitError
    from saffron.repos.policy import PolicyError

    calls, result = [], (7, ["x.py:1: seen"])

    def fake(*args):
        calls.append(args)
        if result is None:
            raise GitError("git ls-tree: sentinel")
        if isinstance(result, PolicyError):
            raise result
        return result

    monkeypatch.setattr(spec_citations, "citation_count_and_defects", fake)
    monkeypatch.setattr(driver, "citation_count_and_defects", fake, raising=False)
    spec = _cite_tree(monkeypatch, tmp_path)
    args = SimpleNamespace(spec_path=str(spec), base="origin/main")
    check = argparse.Namespace(spec=None, spec_id="SA-0001")
    assert driver.cmd_cite(args) == 1
    assert capsys.readouterr().out == "x.py:1: seen\n7 citation(s) checked\n"
    assert calls == [(tmp_path, "origin/main", "Reads `mod.py:2`.\n")]
    assert driver.cmd_check(check) == 1
    out = capsys.readouterr().out.splitlines()
    assert "cite: x.py:1: seen" in out
    assert "blocker: 1 of 7 citation(s) do not resolve at origin/main" in out

    result = None
    assert driver.cmd_cite(args) == 1
    assert capsys.readouterr() == ("", "error: git ls-tree: sentinel\n")
    assert driver.cmd_check(check) == 1
    out = capsys.readouterr().out
    assert "blocker: cite could not read origin/main: git ls-tree: sentinel" in out

    result = PolicyError("policy.yaml is invalid: sentinel")
    assert driver.cmd_cite(args) == 1
    assert capsys.readouterr() == ("", "error: policy.yaml is invalid: sentinel\n")
    assert driver.cmd_check(check) == 1
    out = capsys.readouterr().out
    assert "blocker: cite could not read origin/main: policy.yaml is invalid" in out


def _enumerators_repo(repo):
    """A small real git repo under `tests/`, shared by the three
    `enumerators` witnesses below. It holds the six spellings, a local and an
    aliased `os` import, and three `/`-join forms. It holds eleven ancestor
    cases against `outer/pkg`, the parent of the added `outer/pkg/added`. It
    also holds ten calls whose receivers never resolve, two on one line, one
    call on a pre-existing directory, and three module-scope calls. Returns
    `(base_sha, contents)`."""
    contents = {
        "existing/keep.py": "PRESENT = True\n",
        "tests/notes.txt": "not python\n",
        "tests/case_six.py": (
            "import os\n"
            "from pathlib import Path\n"
            "\n"
            "def glob_case():\n"
            '    Path("outer/pkg/added").glob("*.py")\n'
            "\n"
            "def rglob_case():\n"
            '    Path("outer/pkg/added").rglob("*.py")\n'
            "\n"
            "def iterdir_case():\n"
            '    Path("outer/pkg/added").iterdir()\n'
            "\n"
            "def walk_case():\n"
            '    os.walk("outer/pkg/added")\n'
            "\n"
            "def listdir_case():\n"
            '    os.listdir("outer/pkg/added")\n'
            "\n"
            "def scandir_case():\n"
            '    os.scandir("outer/pkg/added")\n'
        ),
        "tests/case_alias.py": (
            "import ast\n"
            "import os as o\n"
            "from pathlib import Path\n"
            "\n"
            "def scandir_alias():\n"
            '    o.scandir(Path("outer/pkg/added"))\n'
            "\n"
            "def decoy_ast_walk(tree):\n"
            "    ast.walk(tree)\n"
            "\n"
            "def walk(x):\n"
            "    return x\n"
            "\n"
            "def call_walk():\n"
            "    walk(5)\n"
            "\n"
            "def local_os():\n"
            "    import os as lo\n"
            '    lo.walk("outer/pkg/added")\n'
            "\n"
            "async def async_glob():\n"
            '    Path("outer/pkg/added").glob("*.py")\n'
            "\n"
            "def outer_fn():\n"
            "    def inner_fn():\n"
            '        Path("outer/pkg/added").iterdir()\n'
            "    return inner_fn\n"
        ),
        "tests/sub/case_join.py": (
            "import os\n"
            "from pathlib import Path\n"
            "\n"
            "def iterdir_join():\n"
            '    (Path("outer") / "pkg" / "added").iterdir()\n'
            "\n"
            "def walk_join():\n"
            '    os.walk("outer/pkg" / Path("added"))\n'
            "\n"
            "def right_nested_join():\n"
            '    ("outer" / (Path("pkg") / "added")).iterdir()\n'
        ),
        "tests/case_ancestor.py": (
            "import os\n"
            "from pathlib import Path\n"
            "\n"
            "def listdir_ancestor():\n"
            '    os.listdir("outer/pkg")\n'
            "\n"
            "def iterdir_ancestor():\n"
            '    Path("outer/pkg").iterdir()\n'
            "\n"
            "def scandir_ancestor():\n"
            '    os.scandir("outer/pkg")\n'
            "\n"
            "def rglob_ancestor():\n"
            '    Path("outer/pkg").rglob("*.py")\n'
            "\n"
            "def glob_star_ancestor():\n"
            '    Path("outer/pkg").glob("**/*.py")\n'
            "\n"
            "def glob_single_ancestor():\n"
            '    Path("outer/pkg").glob("*.py")\n'
            "\n"
            "def glob_multi_ancestor():\n"
            '    Path("outer/pkg").glob("added/*.py")\n'
            "\n"
            "def glob_var_ancestor(name):\n"
            '    Path("outer/pkg").glob(name)\n'
            "\n"
            "def prefix_sibling():\n"
            '    Path("outer/pkg/add").rglob("*.py")\n'
            "\n"
            "def below_added():\n"
            '    Path("outer/pkg/added/deeper").rglob("*.py")\n'
            "\n"
            "def far_above():\n"
            '    os.walk("outer")\n'
        ),
        "tests/case_unresolved.py": (
            "import os\n"
            "from pathlib import Path\n"
            "\n"
            'DIR = Path("outer/pkg/added")\n'
            "\n"
            "def name_case():\n"
            '    DIR.glob("*")\n'
            "\n"
            "def attribute_case():\n"
            '    mod.TURNS_DIR.glob("*.md")\n'
            "\n"
            "def file_subscript_case():\n"
            '    Path(__file__).resolve().parents[1].rglob("*")\n'
            "\n"
            "def file_attribute_case():\n"
            '    Path(__file__).parent.glob("*")\n'
            "\n"
            "def walk_param_case(d):\n"
            "    os.walk(d)\n"
            "\n"
            "def join_on_name_case():\n"
            '    (DIR / "child").iterdir()\n'
            "\n"
            "def two_literal_case():\n"
            '    Path("a", "b").iterdir()\n'
            "\n"
            "def no_arg_case():\n"
            "    os.listdir()\n"
            "\n"
            "def two_on_one_line():\n"
            '    return list(DIR.glob("*")) + list(DIR.iterdir())\n'
        ),
        "tests/case_existing.py": (
            "from pathlib import Path\n"
            "\n"
            "def existing_case():\n"
            '    Path("existing").glob("*.py")\n'
        ),
        "tests/case_module.py": (
            "from pathlib import Path\n"
            "\n"
            'SIB_PATTERN = "*.py"\n'
            "\n"
            'Path("outer/pkg/added").glob("*.py")\n'
            'Path("outer/pkg/sibling").rglob("*.py")\n'
            'Path("outer/pkg/sibling").glob(SIB_PATTERN)\n'
        ),
    }
    for path, text in contents.items():
        full = repo / path
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(text)
    _git(repo, "add", *contents)
    _git(repo, "commit", "-qm", "fixture")
    return _git(repo, "rev-parse", "HEAD"), contents


def _line(content, needle):
    return content.splitlines().index(needle) + 1


def _spec_file(repo, name, spec_id, touches):
    path = repo / name
    body = "touches:\n" + "".join(f"  - {t}\n" for t in touches)
    path.write_text(f"---\nid: {spec_id}\ntitle: t\ntype: feature\n{body}---\n")
    return path


def test_enumerators_takes_its_directories_from_the_touches_a_commit_holds_no_file_at(
    empty_repo, monkeypatch, capsys
):
    """It kills a command that reads the spec or tree from the wrong place,
    or derives the three numbers rather than counting them. It kills one that
    takes a directory twice or misreads a glob entry. It kills one that
    mishandles a usage failure, or resolves `--base` only after taking
    directories."""
    repo = empty_repo
    monkeypatch.setattr(driver, "REPO", repo)
    base, contents = _enumerators_repo(repo)

    # Files on disk at both added entries must not fool the commit-based
    # test into skipping their directory.
    (repo / "outer" / "pkg" / "added").mkdir(parents=True)
    (repo / "outer" / "pkg" / "added" / "new1.py").write_text("x = 1\n")
    (repo / "outer" / "pkg" / "added" / "new2.py").write_text("x = 2\n")
    (repo / "tests" / "case_stray.py").write_text(
        'from pathlib import Path\n\nPath("outer/pkg/added").glob("*.py")\n'
    )

    spec = _spec_file(
        repo,
        "spec.md",
        "SA-0001",
        [
            "outer/pkg/added/new1.py",
            "outer/pkg/added/new2.py",
            "existing/keep.py",
            "globdir/*.py",
            "globdir/file?.py",
        ],
    )
    rc = driver.cmd_enumerators(SimpleNamespace(spec_path=str(spec), base=base))
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert lines[0] == "1 directories taken, 2 entries skipped, 7 files read"
    assert rc == 1
    assert not any("existing" in line for line in lines)
    assert not any("case_stray" in line for line in lines)

    empty_spec = _spec_file(repo, "empty.md", "SA-0002", ["existing/keep.py"])
    rc = driver.cmd_enumerators(SimpleNamespace(spec_path=str(empty_spec), base=base))
    out = capsys.readouterr().out
    assert out == "0 directories taken, 0 entries skipped, 0 files read\n"
    assert rc == 0

    broken = repo / "broken.md"
    broken.write_text("not frontmatter at all\n")
    missing = repo / "no-such-spec.md"
    # A bad spec path, a spec frontmatter refuses, and a `--base` git cannot
    # resolve are each decided before any directory is taken.
    usage_failures = [
        (str(broken), base),
        (str(missing), base),
        (str(empty_spec), "no-such-ref"),
    ]
    for path, ref in usage_failures:
        rc = driver.cmd_enumerators(SimpleNamespace(spec_path=path, base=ref))
        captured = capsys.readouterr()
        assert rc == 1
        assert captured.out == ""
        assert "error:" in captured.err


def test_enumerators_reports_the_tests_that_enumerate_and_the_ones_that_descend(
    empty_repo, monkeypatch, capsys
):
    """It kills a command that resolves one spelling or one join arrangement,
    or reads only the top of `tests/`. It kills one that reads the working
    tree, or matches any `walk`. It kills one that decides recursion or
    ancestry the wrong way, or judges a call once rather than per directory.
    It kills one that prints its reports out of order."""
    repo = empty_repo
    monkeypatch.setattr(driver, "REPO", repo)
    base, contents = _enumerators_repo(repo)
    # A committed test file rewritten on disk with its calls shifted a line:
    # the reports must still name the committed lines.
    six = repo / "tests" / "case_six.py"
    six.write_text("# shifted\n" + six.read_text())

    spec = _spec_file(repo, "spec.md", "SA-0003", ["outer/pkg/added/new1.py"])
    rc = driver.cmd_enumerators(SimpleNamespace(spec_path=str(spec), base=base))
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert rc == 1

    added_group = [line for line in lines if line.startswith("outer/pkg/added: ")]

    # (path, needle, function, verb) for every call on the added directory
    # itself and every ancestor call that recurses into it.
    self_and_descent = [
        (
            "tests/case_six.py",
            '    Path("outer/pkg/added").glob("*.py")',
            "glob_case",
            "enumerates",
        ),
        (
            "tests/case_six.py",
            '    Path("outer/pkg/added").rglob("*.py")',
            "rglob_case",
            "enumerates",
        ),
        (
            "tests/case_six.py",
            '    Path("outer/pkg/added").iterdir()',
            "iterdir_case",
            "enumerates",
        ),
        (
            "tests/case_six.py",
            '    os.walk("outer/pkg/added")',
            "walk_case",
            "enumerates",
        ),
        (
            "tests/case_six.py",
            '    os.listdir("outer/pkg/added")',
            "listdir_case",
            "enumerates",
        ),
        (
            "tests/case_six.py",
            '    os.scandir("outer/pkg/added")',
            "scandir_case",
            "enumerates",
        ),
        (
            "tests/case_alias.py",
            '    o.scandir(Path("outer/pkg/added"))',
            "scandir_alias",
            "enumerates",
        ),
        (
            "tests/sub/case_join.py",
            '    (Path("outer") / "pkg" / "added").iterdir()',
            "iterdir_join",
            "enumerates",
        ),
        (
            "tests/sub/case_join.py",
            '    ("outer" / (Path("pkg") / "added")).iterdir()',
            "right_nested_join",
            "enumerates",
        ),
        (
            "tests/case_alias.py",
            '    lo.walk("outer/pkg/added")',
            "local_os",
            "enumerates",
        ),
        (
            "tests/case_alias.py",
            '    Path("outer/pkg/added").glob("*.py")',
            "async_glob",
            "enumerates",
        ),
        (
            "tests/case_alias.py",
            '        Path("outer/pkg/added").iterdir()',
            "inner_fn",
            "enumerates",
        ),
        (
            "tests/sub/case_join.py",
            '    os.walk("outer/pkg" / Path("added"))',
            "walk_join",
            "enumerates",
        ),
        (
            "tests/case_module.py",
            'Path("outer/pkg/added").glob("*.py")',
            "<module>",
            "enumerates",
        ),
        (
            "tests/case_ancestor.py",
            '    Path("outer/pkg").rglob("*.py")',
            "rglob_ancestor",
            "descends into",
        ),
        (
            "tests/case_ancestor.py",
            '    Path("outer/pkg").glob("**/*.py")',
            "glob_star_ancestor",
            "descends into",
        ),
        (
            "tests/case_ancestor.py",
            '    os.walk("outer")',
            "far_above",
            "descends into",
        ),
    ]
    expected = {
        f"outer/pkg/added: {path}:{_line(contents[path], needle)} in {func}() {verb} it"
        for path, needle, func, verb in self_and_descent
    }
    assert set(added_group) == expected
    ancestor = contents["tests/case_ancestor.py"]

    silent = [
        "listdir_ancestor",
        "iterdir_ancestor",
        "scandir_ancestor",
        "glob_single_ancestor",
        "prefix_sibling",
        "below_added",
        "decoy_ast_walk",
        "call_walk",
        "existing_case",
    ]
    assert not any(name in out for name in silent)

    two_dirs = _spec_file(
        repo,
        "two.md",
        "SA-0004",
        ["outer/pkg/newfile.py", "outer/pkg/added/new1.py"],
    )
    rc = driver.cmd_enumerators(SimpleNamespace(spec_path=str(two_dirs), base=base))
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert rc == 1
    # Groups in `touches` order, each sorted by path and line, and the
    # unresolved list after the last report.
    body = lines[1:]
    cut = next(i for i, line in enumerate(body) if line.startswith("unresolved: "))
    reported, tail = body[:cut], body[cut:]
    assert all(line.startswith("unresolved: ") for line in tail)
    order = ["outer/pkg", "outer/pkg/added"]
    groups = [line.split(": ", 1)[0] for line in reported]
    assert groups == sorted(groups, key=order.index)
    for group in order:
        locs = [
            line.split(": ", 1)[1].split(" ", 1)[0]
            for line in reported
            if line.split(": ", 1)[0] == group
        ]
        keys = [(loc.rsplit(":", 1)[0], int(loc.rsplit(":", 1)[1])) for loc in locs]
        assert keys == sorted(keys)
    rglob_at = _line(ancestor, '    Path("outer/pkg").rglob("*.py")')
    rglob_line = f"tests/case_ancestor.py:{rglob_at}"
    assert sum(rglob_line in line for line in lines) == 2
    assert any(
        line.startswith("outer/pkg: ")
        and "rglob_ancestor" in line
        and "enumerates" in line
        for line in lines
    )
    assert any(
        line.startswith("outer/pkg/added: ")
        and "rglob_ancestor" in line
        and "descends" in line
        for line in lines
    )
    assert any(
        line.startswith("outer/pkg: ")
        and "glob_var_ancestor" in line
        and "enumerates" in line
        for line in lines
    )

    # A directory reached only by recursion: every report on it is a
    # descent, and that alone must not raise the exit status.
    only_descends = _spec_file(
        repo, "descends.md", "SA-0008", ["outer/pkg/added/extra/new.py"]
    )
    rc = driver.cmd_enumerators(
        SimpleNamespace(spec_path=str(only_descends), base=base)
    )
    out = capsys.readouterr().out
    lines = out.splitlines()
    extra_group = [line for line in lines if line.startswith("outer/pkg/added/extra: ")]
    assert extra_group
    assert all("descends into it" in line for line in extra_group)
    assert not any("enumerates it" in line for line in extra_group)
    assert rc == 0


def test_enumerators_lists_the_calls_whose_directory_it_cannot_resolve(
    empty_repo, monkeypatch, capsys
):
    """It kills a command that drops a call it cannot resolve, or resolves a
    name, `__file__` or `Path` of more than one literal. It kills one that
    lists only the method spellings, or lists a call whose directory does
    resolve. It kills one that treats unresolved as a defect, merges two calls
    on one line, or lists a call once per directory taken."""
    repo = empty_repo
    monkeypatch.setattr(driver, "REPO", repo)
    base, contents = _enumerators_repo(repo)
    unresolved = contents["tests/case_unresolved.py"]
    ancestor = contents["tests/case_ancestor.py"]

    spec = _spec_file(repo, "spec.md", "SA-0005", ["outer/pkg/added/new1.py"])
    rc = driver.cmd_enumerators(SimpleNamespace(spec_path=str(spec), base=base))
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert rc == 1

    # (needle, function, calls on that line): every receiver shape that
    # never resolves to a path.
    unresolvable = [
        ('    DIR.glob("*")', "name_case", 1),
        ('    mod.TURNS_DIR.glob("*.md")', "attribute_case", 1),
        (
            '    Path(__file__).resolve().parents[1].rglob("*")',
            "file_subscript_case",
            1,
        ),
        ('    Path(__file__).parent.glob("*")', "file_attribute_case", 1),
        ("    os.walk(d)", "walk_param_case", 1),
        ('    (DIR / "child").iterdir()', "join_on_name_case", 1),
        ('    Path("a", "b").iterdir()', "two_literal_case", 1),
        ("    os.listdir()", "no_arg_case", 1),
        ('    return list(DIR.glob("*")) + list(DIR.iterdir())', "two_on_one_line", 2),
    ]
    expected = Counter(
        {
            f"unresolved: tests/case_unresolved.py:{_line(unresolved, needle)} "
            f"in {func}()": calls
            for needle, func, calls in unresolvable
        }
    )
    ambiguous = [
        ('    Path("outer/pkg").glob("added/*.py")', "glob_multi_ancestor"),
        ('    Path("outer/pkg").glob(name)', "glob_var_ancestor"),
    ]
    ambiguous_lines = Counter(
        f"unresolved: tests/case_ancestor.py:{_line(ancestor, needle)} in {func}()"
        for needle, func in ambiguous
    )
    got_unresolved = Counter(line for line in lines if line.startswith("unresolved: "))
    assert got_unresolved == expected + ambiguous_lines
    assert not any(
        'Path("outer/pkg/sibling").glob(SIB_PATTERN)' in line for line in lines
    )
    assert not any(
        name in line
        for line in got_unresolved
        for name in ("glob_case", "existing_case")
    )

    two_dirs = _spec_file(
        repo, "two.md", "SA-0007", ["outer/pkg/newfile.py", "outer/pkg/added/new1.py"]
    )
    driver.cmd_enumerators(SimpleNamespace(spec_path=str(two_dirs), base=base))
    lines = capsys.readouterr().out.splitlines()
    unresolved_twice = Counter(
        line for line in lines if line.startswith("unresolved: ")
    )
    assert unresolved_twice == expected + ambiguous_lines

    faraway = _spec_file(repo, "far.md", "SA-0006", ["zzz/other/new.py"])
    rc = driver.cmd_enumerators(SimpleNamespace(spec_path=str(faraway), base=base))
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert rc == 0
    assert lines[0] == "1 directories taken, 0 entries skipped, 7 files read"
    assert Counter(lines[1:]) == expected


# ------------------------------------------------------------ bookkeeping

# Real, live backlog ids: `check_item_citations` scans this file's own
# source for `item <id>` phrases, so a fake one here would fail `make check`.
_BK_RECORD_A = "b-b69bb6"
_BK_RECORD_B = "b-929465"
_BK_RECORD_C = "32"

_BK_SMOKE_DECOY = (
    "def test_something_earlier():\n"
    '    """Some earlier test, re-anchored a fourth time."""\n'
    "\n"
)


def _bk_spec(spec_id, priority, context, *, depends_on=None, title="t"):
    dep_line = f"depends_on: [{', '.join(depends_on)}]\n" if depends_on else ""
    return (
        f"---\nid: {spec_id}\ntitle: {title}\ntype: bug\npriority: {priority}\n"
        f"{dep_line}---\n## Context\n\n{context}\n"
    )


_DATE = r"\d{4}-\d{2}-\d{2}"


def _bk_record(record_id, specs):
    specs_text = "[" + ", ".join(specs) + "]"
    return (
        f"---\nid: {record_id}\ntitle: t\nstatus: open\nspecs: {specs_text}\n---\n"
        "## Problem\n\np\n\n## Done looks like\n\nd\n\n## Record\n\nr\n"
    )


def _bk_scheduler_source(smoke_docstring):
    """Two functions. The earlier one's docstring reads "re-anchored a
    fourth time", and nothing reads it by name. The smoke test's docstring is
    `smoke_docstring`, or none at all for `None`."""
    if smoke_docstring is None:
        body = "    pass\n"
    else:
        body = f'    """{smoke_docstring}"""\n    pass\n'
    return _BK_SMOKE_DECOY + f"def {driver.SMOKE_TEST_NAME}(tmp_path, ledger):\n" + body


_BK_DEFAULT_SMOKE_DOC = (
    "Re-measured 2026-09-01, a ninth time: filler.\n\n"
    "Re-measured 2026-09-01, a fourth time: filler.\n"
)


def _bookkeeping_tree(tmp_path, monkeypatch, *, smoke_doc=_BK_DEFAULT_SMOKE_DOC):
    """A scratch `.saffron/specs/` (five specs, one retired to `done/`),
    `docs/backlog/` (three records), and `tests/test_scheduler.py`. It has no
    git, because `bookkeeping` reads no commit. `driver.REPO` is patched so
    every helper reads this tree."""
    root = tmp_path
    specs_dir = root / ".saffron" / "specs"
    (specs_dir / "done").mkdir(parents=True)
    backlog_dir = root / "docs" / "backlog"
    backlog_dir.mkdir(parents=True)
    (root / "tests").mkdir(parents=True)

    (specs_dir / "SA-0201-alpha.md").write_text(
        _bk_spec(
            "SA-0201",
            3,
            "Cites item b-b69bb6 first, then item b-929465 second.",
            title="the loop still owes item 118 something extra",
        )
    )
    (specs_dir / "SA-0202-bravo.md").write_text(
        _bk_spec("SA-0202", 1, "Cites item 32 as the origin.")
    )
    (specs_dir / "SA-0203-charlie.md").write_text(
        _bk_spec(
            "SA-0203",
            2,
            "Cites item b-929465 as the origin.",
            depends_on=["SA-0202", "SA-0200"],
        )
    )
    (specs_dir / "SA-0204-echo.md").write_text(
        _bk_spec("SA-0204", 3, "Cites item 32 as the origin.", depends_on=["SA-0201"])
    )
    (specs_dir / "done" / "SA-0200-delta.md").write_text(
        _bk_spec("SA-0200", 2, "Cites item 32 as the origin.")
    )

    (backlog_dir / f"{_BK_RECORD_A}-alpha.md").write_text(
        _bk_record(_BK_RECORD_A, ["SA-0100", "SA-0300"])
    )
    (backlog_dir / f"{_BK_RECORD_B}-bravo.md").write_text(
        _bk_record(_BK_RECORD_B, ["SA-0203"])
    )
    (backlog_dir / "032-charlie.md").write_text(_bk_record(_BK_RECORD_C, []))

    (root / "tests" / "test_scheduler.py").write_text(_bk_scheduler_source(smoke_doc))

    monkeypatch.setattr(driver, "REPO", root)
    return root


def _assert_headings_in_order(out):
    lines = out.splitlines()
    assert [line for line in lines if line in driver._HEADINGS] == list(
        driver._HEADINGS
    )


def test_bookkeeping_prints_three_blocks_and_the_specs_line_its_origin_item_owes(
    tmp_path, monkeypatch, capsys
):
    """The first block: the origin item's `specs:` line, added and sorted.
    An item already listing the spec keeps its line with a word saying so.
    With no line to print, a case line says why. Three usage failures print
    nothing on stdout and exit 1. In checking order they are an unknown spec
    id, a spec `load_spec` refuses, and a record `records.load.load` refuses. The last
    is reached whether or not the target spec cites anything."""
    root = _bookkeeping_tree(tmp_path, monkeypatch)
    (root / ".saffron" / "specs" / "SA-0205-fox.md").write_text(
        _bk_spec("SA-0205", 3, "Names no backlog entry at all, only prose.")
    )
    (root / ".saffron" / "specs" / "SA-0206-golf.md").write_text(
        _bk_spec(
            "SA-0206",
            3,
            "Cites item b-7d3810, real but absent from this scratch tree.",
        )
    )

    def run(spec_id):
        rc = driver.cmd_bookkeeping(SimpleNamespace(spec_id=spec_id))
        return rc, capsys.readouterr()

    rc, out = run("SA-0201")
    assert rc == 0
    lines = out.out.splitlines()
    _assert_headings_in_order(out.out)
    assert "specs: [SA-0100, SA-0201, SA-0300]" in lines

    rc, out = run("SA-0203")
    assert rc == 0
    _assert_headings_in_order(out.out)
    lines = out.out.splitlines()
    idx = lines.index("specs: [SA-0203]")
    assert "already carried" in lines[idx + 1]

    rc, out = run("SA-0200")
    assert rc == 0
    _assert_headings_in_order(out.out)
    assert "specs: [SA-0200]" in out.out.splitlines()

    rc, out = run("SA-0205")
    assert rc == 0
    _assert_headings_in_order(out.out)
    assert not any("specs: [" in line for line in out.out.splitlines())
    case_205 = next(line for line in out.out.splitlines() if line.startswith("case:"))
    assert case_205 == "case: `## Context` cites no backlog item"

    rc, out = run("SA-0206")
    assert rc == 0
    _assert_headings_in_order(out.out)
    assert not any("specs: [" in line for line in out.out.splitlines())
    case_206 = next(line for line in out.out.splitlines() if line.startswith("case:"))
    assert case_206 == "case: item b-7d3810 has no record under docs/backlog/"

    # Written last, so no earlier invocation reads either file.
    (root / ".saffron" / "specs" / "SA-0207-hotel.md").write_text(
        "---\nid: SA-0207\n\ttitle: t\ntype: bug\n---\n## Context\n\nx\n"
    )
    (root / "docs" / "backlog" / "b-dead00-broken.md").write_text(
        "---\nid: b-dead00\ntitle: t\nstatus: open\n---\n"
        "## Done looks like\n\nd\n\n## Problem\n\np\n"
    )

    for spec_id in ("SA-0299", "SA-0207", "SA-0201", "SA-0205"):
        rc = driver.cmd_bookkeeping(SimpleNamespace(spec_id=spec_id))
        captured = capsys.readouterr()
        assert rc == 1, spec_id
        assert captured.out == "", spec_id
        assert captured.err != "", spec_id


def test_bookkeeping_drafts_the_smoke_tests_paragraph_and_steps_its_ordinal(
    tmp_path, monkeypatch, capsys
):
    """The second block's opening line steps the smoke test's own first
    ordinal phrase, found by name via `ast` rather than by scanning the
    whole file. Its body names the spec, its origin item, its `depends_on`,
    and one of three positions."""
    root = _bookkeeping_tree(tmp_path, monkeypatch)

    driver.cmd_bookkeeping(SimpleNamespace(spec_id="SA-0201"))
    out = capsys.readouterr().out
    assert re.search(rf"Re-measured {_DATE}, a tenth time:", out)
    assert "SA-0201" in out
    assert "b-b69bb6" in out
    assert "declares no depends_on" in out
    assert "candidate 2 of 2" in out

    driver.cmd_bookkeeping(SimpleNamespace(spec_id="SA-0203"))
    out = capsys.readouterr().out
    assert "SA-0203" in out
    assert "b-929465" in out
    assert out.index("SA-0202") < out.index("SA-0200")
    assert (
        "depends_on SA-0202 has no task at its current spec_sha, so nothing "
        "says it merged: it has not run, or not since it was last edited"
    ) in out

    driver.cmd_bookkeeping(SimpleNamespace(spec_id="SA-0200"))
    out = capsys.readouterr().out
    block2 = out.split(driver._HEADINGS[1])[1].split(driver._HEADINGS[2])[0]
    assert "SA-0200" in block2
    assert "32" in block2
    assert "retired to done/" in block2
    assert "candidate" not in block2

    step_rows = [
        ("a ninth time", "tenth"),
        ("a nineteenth time", "twentieth"),
        ("a twenty-ninth time", "thirtieth"),
        ("a fiftieth time", "fifty-first"),
        ("a fifty-second time", "fifty-third"),
        ("a seventh time", "eighth"),
        ("a tenth time", "eleventh"),
        ("an eleventh time", "twelfth"),
        ("a seventeenth time", "eighteenth"),
        ("a fifty-seventh time", "fifty-eighth"),
        ("a seventy-ninth time", "eightieth"),
        ("an eightieth time", "eighty-first"),
    ]
    for phrase, expected in step_rows:
        doc = (
            f"Re-measured 2026-09-10, {phrase}: filler.\n\n"
            "Re-measured 2026-09-10, a fourth time: filler.\n"
        )
        (root / "tests" / "test_scheduler.py").write_text(_bk_scheduler_source(doc))
        rc = driver.cmd_bookkeeping(SimpleNamespace(spec_id="SA-0201"))
        out = capsys.readouterr().out
        assert rc == 0, phrase
        article = "an" if expected[0] == "e" else "a"
        assert re.search(rf"Re-measured {_DATE}, {article} {expected} time:", out), (
            phrase
        )
        assert "case:" not in out, phrase
        for heading in driver._HEADINGS:
            assert heading in out, phrase

    no_ordinal_docs = [
        "Re-measured 2026-09-10, filler with nothing to step.\n\n"
        "Re-measured 2026-09-10, still nothing to step either.\n",
        "Re-measured 2026-09-10, a hundredth time: filler.\n",
        "Re-measured 2026-09-10, a ninety-ninth time: filler.\n",
    ]
    no_ordinal_cases = []
    for doc in no_ordinal_docs:
        (root / "tests" / "test_scheduler.py").write_text(_bk_scheduler_source(doc))
        rc = driver.cmd_bookkeeping(SimpleNamespace(spec_id="SA-0201"))
        out = capsys.readouterr().out
        assert rc == 0
        assert re.search(rf"Re-measured {_DATE}, <Nth> time:", out)
        case = next(line for line in out.splitlines() if line.startswith("case:"))
        no_ordinal_cases.append(case)
        for heading in driver._HEADINGS:
            assert heading in out

    (root / "tests" / "test_scheduler.py").write_text(_bk_scheduler_source(None))
    rc = driver.cmd_bookkeeping(SimpleNamespace(spec_id="SA-0201"))
    out = capsys.readouterr().out
    assert rc == 0
    assert re.search(rf"Re-measured {_DATE}, <Nth> time:", out)
    no_ordinal_cases.append(
        next(line for line in out.splitlines() if line.startswith("case:"))
    )
    assert set(no_ordinal_cases) == {
        "case: the smoke test's docstring holds no ordinal to step"
    }

    no_function_cases = []

    (root / "tests" / "test_scheduler.py").unlink()
    rc = driver.cmd_bookkeeping(SimpleNamespace(spec_id="SA-0201"))
    out = capsys.readouterr().out
    assert rc == 0
    assert re.search(rf"Re-measured {_DATE}, <Nth> time:", out)
    no_function_cases.append(
        next(line for line in out.splitlines() if line.startswith("case:"))
    )

    (root / "tests" / "test_scheduler.py").write_text("def broken(:\n    pass\n")
    rc = driver.cmd_bookkeeping(SimpleNamespace(spec_id="SA-0201"))
    out = capsys.readouterr().out
    assert rc == 0
    assert re.search(rf"Re-measured {_DATE}, <Nth> time:", out)
    no_function_cases.append(
        next(line for line in out.splitlines() if line.startswith("case:"))
    )

    (root / "tests" / "test_scheduler.py").write_text(_BK_SMOKE_DECOY)
    rc = driver.cmd_bookkeeping(SimpleNamespace(spec_id="SA-0201"))
    out = capsys.readouterr().out
    assert rc == 0
    assert re.search(rf"Re-measured {_DATE}, <Nth> time:", out)
    no_function_cases.append(
        next(line for line in out.splitlines() if line.startswith("case:"))
    )

    assert set(no_function_cases) == {
        f"case: no function named {driver.SMOKE_TEST_NAME} in tests/test_scheduler.py"
    }


def test_bookkeeping_prints_the_two_assert_lines_the_smoke_test_pins(
    tmp_path, monkeypatch, capsys
):
    """The third block: `build_queue` over the working tree. Its ledger is
    one this invocation creates empty, never `~/.saffron/ledger.db`. It sets
    `repo_slug` and passes a `gh` of its own. `_ledger_and_repo` is never called, and no ledger appears under
    a patched `HOME`."""
    import saffron.scheduler as scheduler

    _bookkeeping_tree(tmp_path, monkeypatch)

    def raise_run(*_a, **_k):
        raise AssertionError("saffron.scheduler.subprocess.run must not be reached")

    monkeypatch.setattr(scheduler.subprocess, "run", raise_run)

    def raise_ledger_and_repo():
        raise AssertionError("driver._ledger_and_repo must not be reached")

    monkeypatch.setattr(driver, "_ledger_and_repo", raise_ledger_and_repo)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))

    rc = driver.cmd_bookkeeping(SimpleNamespace(spec_id="SA-0201"))
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert rc == 0
    assert 'assert [c.spec.id for c in candidates] == ["SA-0202", "SA-0201"]' in lines
    assert (
        'assert [r.path.name[:7] for r in refusals] == ["SA-0203", "SA-0204"]' in lines
    )
    assert not (home / ".saffron" / "ledger.db").exists()

    recorded = {}

    def fake_open_prs(repo_slug, gh):
        recorded["repo_slug"] = repo_slug
        recorded["gh"] = gh
        return []

    monkeypatch.setattr(scheduler, "_open_prs", fake_open_prs)
    rc = driver.cmd_bookkeeping(SimpleNamespace(spec_id="SA-0201"))
    assert rc == 0
    assert recorded["repo_slug"] == "joel/saffron"
    assert recorded["gh"] is not scheduler.run_gh


def _bk_measured_smoke(root):
    # The smoke test once `SA-0200` lands: its queue reads the `measured` ids only.
    (root / "tests" / "test_scheduler.py").write_text(
        f"def {driver.SMOKE_TEST_NAME}(tmp_path, ledger):\n"
        '    """Re-measured 2026-09-01, a ninth time: filler."""\n'
        '    measured = {"SA-0201"}\n'
    )


def test_bookkeeping_drafts_the_measured_set_once_the_smoke_test_binds_one(
    tmp_path, monkeypatch, capsys
):
    """A smoke test that binds `measured` gets a third pinned line: every id
    the two asserts name, sorted. One that binds none gets the two lines alone."""
    root = _bookkeeping_tree(tmp_path, monkeypatch)
    driver.cmd_bookkeeping(SimpleNamespace(spec_id="SA-0201"))
    assert "measured = {" not in capsys.readouterr().out

    _bk_measured_smoke(root)
    rc = driver.cmd_bookkeeping(SimpleNamespace(spec_id="SA-0201"))
    block3 = capsys.readouterr().out.split(driver._HEADINGS[2])[1].splitlines()
    assert rc == 0
    assert block3[1:] == [
        'assert [c.spec.id for c in candidates] == ["SA-0202", "SA-0201"]',
        'assert [r.path.name[:7] for r in refusals] == ["SA-0203", "SA-0204"]',
        'measured = {"SA-0201", "SA-0202", "SA-0203", "SA-0204"}',
    ]


def test_bookkeeping_drafts_no_change_for_a_retirement_once_the_set_is_bound(
    tmp_path, monkeypatch, capsys
):
    """The smoke test moves a retired measured id back to the top, so a
    retirement owes neither a paragraph nor a pinned line. Before the set is
    bound, a retirement still drafts both."""
    root = _bookkeeping_tree(tmp_path, monkeypatch)
    driver.cmd_bookkeeping(SimpleNamespace(spec_id="SA-0200"))
    before = capsys.readouterr().out
    assert "retired to done/" in before
    assert "assert [c.spec.id for c in candidates]" in before

    _bk_measured_smoke(root)
    rc = driver.cmd_bookkeeping(SimpleNamespace(spec_id="SA-0200"))
    out = capsys.readouterr().out
    _assert_headings_in_order(out)
    after_block1 = out.split(driver._HEADINGS[1])[1]
    assert rc == 0
    assert after_block1.count(driver.RETIREMENT_OWES_NOTHING) == 2
    assert "Re-measured" not in after_block1
    assert "assert [" not in after_block1


def _no_order(tmp_path, monkeypatch):
    state = tmp_path / ".saffron-loop"
    monkeypatch.setattr(driver, "REPO", tmp_path)
    monkeypatch.setattr(driver, "ORDER", state / "order.json")
    monkeypatch.setattr(driver, "LEGACY_PLAN", state / "plan.json")
    return state


def test_status_in_a_checkout_with_no_loop_is_not_an_error(
    tmp_path, monkeypatch, capsys
):
    # A delegate opened in a new worktree finds no order, since git ignores the state.
    _no_order(tmp_path, monkeypatch)

    assert driver.cmd_status(argparse.Namespace()) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert "no loop in this checkout" in captured.out
    assert "driver.py snapshot" in captured.out


def test_status_with_only_the_legacy_plan_still_says_to_delete_it(
    tmp_path, monkeypatch, capsys
):
    state = _no_order(tmp_path, monkeypatch)
    state.mkdir()
    (state / "plan.json").write_text("[]")

    with pytest.raises(SystemExit) as exit_:
        driver.cmd_status(argparse.Namespace())
    assert exit_.value.code == 1
    assert "plan.json is the previous driver's file" in capsys.readouterr().err


def test_check_blocks_a_queued_spec_whose_citations_drifted_at_its_cut_base(
    empty_repo, monkeypatch, capsys
):
    """Kills four wrong shapes. `check` skips `cite`, or a cite defect never
    blocks. A child's base is read from the trunk, or a missing parent blocks."""
    repo = empty_repo
    specs_dir = repo / ".saffron" / "specs"
    specs_dir.mkdir(parents=True)
    monkeypatch.setattr(driver, "REPO", repo)
    monkeypatch.setattr(driver, "SPECS_DIR", specs_dir)
    monkeypatch.setattr(driver, "_ledger_and_repo", lambda: (_StubLedger(), 1, "url"))
    monkeypatch.setattr(driver, "_past_cells", lambda *a, **k: [])
    (repo / "mod.py").write_text("a\nb\n")
    _git(repo, "add", "mod.py")
    _git(repo, "commit", "-qm", "trunk")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")

    parent, child = _spec("SA-0001"), _spec("SA-0002")
    child.depends_on = ["SA-0001"]
    monkeypatch.setattr(
        driver, "_known_specs", lambda: {s.id: s for s in (parent, child)}
    )
    (specs_dir / "SA-0001-p.md").write_text("Reads `mod.py:2`.\n")
    (specs_dir / "SA-0002-c.md").write_text("Reads `mod.py:4`.\n")

    def check(spec_id):
        rc = driver.cmd_check(argparse.Namespace(spec=None, spec_id=spec_id))
        return rc, capsys.readouterr().out

    rc, out = check("SA-0001")
    assert rc == 0 and "cite: 1 citation(s) resolve at origin/main" in out

    # The parent has no branch yet: the child's base is unknown, not the trunk.
    rc, out = check("SA-0002")
    assert rc == 0 and "note: cite not run, SA-0001 has no branch on origin" in out

    (repo / "mod.py").write_text("a\nb\nc\nd\n")
    _git(repo, "commit", "-qam", "parent")
    _git(repo, "update-ref", "refs/remotes/origin/saffron/SA-0001", "HEAD")
    rc, out = check("SA-0002")
    assert rc == 0 and "resolve at origin/saffron/SA-0001" in out

    (specs_dir / "SA-0001-p.md").write_text("Reads `mod.py:9`.\n")
    rc, out = check("SA-0001")
    assert rc == 1
    assert "cite: mod.py:9: mod.py has 2 lines at origin/main" in out
    assert "blocker: 1 of 1 citation(s) do not resolve at origin/main" in out

    # The same defect blocks when past cells of this shape vote too.
    row = _cell("SA-2000", "bug", 2, 3)
    row.peak_turns = 1
    monkeypatch.setattr(driver, "_past_cells", lambda *a, **k: [row])
    parent.max_turns, parent.budget_usd = 1000, 1000.0
    rc, out = check("SA-0001")
    assert rc == 1 and "blocker: 1 of 1 citation(s)" in out


def test_check_names_a_mutant_outside_touches_that_declares_no_subject(
    monkeypatch, capsys
):
    """b-000d04: `revert` sets aside a witness whose mutant lies outside the
    diff, unless a `subject:` keeps it judged. `check` names each such
    criterion before its cell, and blocks nothing for it."""
    from saffron.intake import Criterion, Mutant
    from tests.test_spec_size_estimate import _run

    def criterion(file, subject=None):
        mutant = Mutant(file=file, find="a", replace="b")
        return Criterion(claim="c", witness="t.py::t", mutant=mutant, subject=subject)

    target = _spec("SA-0009")
    target.acceptance_criteria = []
    target.acceptance = [
        criterion("elsewhere.py"),
        criterion("elsewhere.py", subject="f0.py"),
        criterion("f1.py"),
    ]
    rc, out = _run(monkeypatch, capsys, target, [])
    named = [line for line in out if "elsewhere.py" in line]
    assert rc == 0, out
    assert len(named) == 1, out
    assert named[0].startswith("concern: ") and "criterion 1" in named[0], out


def test_check_blocks_a_spec_whose_body_quotes_its_own_mutants_find(
    monkeypatch, capsys
):
    """Item 080: a spec that quotes its mutant's `find` is refused when the
    mutant is seeded. `check` blocks it first, and passes the same spec
    once its body no longer holds the text."""
    from saffron.intake import Criterion, Mutant
    from tests.test_spec_size_estimate import _run

    find = "return sorted(found, key=len)"
    target = _spec("SA-0009")
    target.acceptance_criteria = []
    target.acceptance = [
        Criterion(
            claim="c",
            witness="t.py::t",
            mutant=Mutant(file="f0.py", find=find, replace="return found"),
        )
    ]
    target.body = f"Seed the mutant by replacing `{find}`.\n"
    rc, out = _run(monkeypatch, capsys, target, [])
    blockers = [line for line in out if line.startswith("blocker: ")]
    assert rc == 1, out
    assert len(blockers) == 1 and "body" in blockers[0], out

    target.body = "Seed the mutant the ref holds.\n"
    rc, out = _run(monkeypatch, capsys, target, [])
    assert rc == 0, out
    assert not [line for line in out if line.startswith("blocker: ")], out


def test_check_blocks_on_an_undriven_member_and_notes_a_negative_claim(
    monkeypatch, capsys
):
    """b-c12d39: `check` prints an undriven member as a blocker and a negative
    claim with no positive case as a concern, and passes with neither."""
    from saffron import intake
    from tests.test_spec_size_estimate import _run

    target = _spec("SA-0009")
    member = "criterion 1: 'forms' member 'bare' names no driver"
    negative = "criterion 2: its claim says 'never' and it declares no positive_case"
    monkeypatch.setattr(
        intake, "coverage_problems", lambda spec: [member, negative], raising=False
    )
    rc, out = _run(monkeypatch, capsys, target, [])
    assert rc == 1, out
    assert [b for b in out if b.startswith("blocker: ")] == [f"blocker: {member}"], out
    assert f"concern: {negative}" in out, out

    monkeypatch.setattr(
        intake, "coverage_problems", lambda spec: [negative], raising=False
    )
    rc, out = _run(monkeypatch, capsys, target, [])
    assert rc == 0, out
    assert not [b for b in out if b.startswith("blocker: ")], out


def test_check_notes_each_prose_wrong_version_line_and_still_exits_0(
    monkeypatch, capsys
):
    """b-ef8543: `check` prints each line `prose_wrong_version_lines` returns
    as a concern and still exits 0. It prints none while the name is absent."""
    from saffron import intake
    from tests.test_spec_size_estimate import _run

    target = _spec("SA-0009")
    line = "SA-0009 criterion 1: its notes say 'These fail it' and it declares no wrong_versions"
    monkeypatch.setattr(intake, "coverage_problems", lambda spec: [], raising=False)
    monkeypatch.setattr(
        intake, "prose_wrong_version_lines", lambda spec: [line], raising=False
    )
    rc, out = _run(monkeypatch, capsys, target, [])
    assert rc == 0, out
    assert f"concern: {line}" in out, out

    monkeypatch.delattr(intake, "prose_wrong_version_lines", raising=False)
    rc, out = _run(monkeypatch, capsys, target, [])
    assert rc == 0, out
    assert not [o for o in out if "its notes say" in o], out


def test_subject_concerns_read_a_mutant_from_the_ref_not_the_spec(tmp_path):
    """SA-0338: a queued spec carries no inline mutant, so the concern reads
    the ref. A spec with none there is left as it is."""
    from saffron.intake import Criterion
    from tests.test_mutants import _bare, _commit

    mirror = _bare(tmp_path)
    mutants = "t.py::t: {file: elsewhere.py, find: a, replace: b}\n"
    commit = _commit(mirror, {"SA-0009.yaml": mutants}, "mutants")
    subprocess.run(
        ["git", "-C", str(mirror), "update-ref", "refs/saffron/mutants", commit],
        check=True,
    )
    target = _spec("SA-0009")
    target.acceptance_criteria = []
    target.acceptance = [Criterion(claim="c", witness="t.py::t")]

    filled = driver._with_ref_mutants(target, mirror)
    assert not isinstance(filled, str), filled
    assert filled.acceptance[0].mutant is not None
    assert filled.acceptance[0].mutant.file == "elsewhere.py"
    other = _spec("SA-0010")
    assert driver._with_ref_mutants(other, mirror) is other


def test_a_ref_mutant_a_claim_discloses_is_a_concern_not_a_raise(tmp_path):
    # `attach_mutants` refuses a disclosed mutant with `DisclosedMutantError`,
    # a `SpecError` that is no `MutantsError`, so `check` raised.
    from saffron.intake import Criterion
    from tests.test_mutants import _bare, _commit

    mirror = _bare(tmp_path)
    mutants = "t.py::t: {file: f0.py, find: return early, replace: pass}\n"
    commit = _commit(mirror, {"SA-0009.yaml": mutants}, "mutants")
    subprocess.run(
        ["git", "-C", str(mirror), "update-ref", "refs/saffron/mutants", commit],
        check=True,
    )
    target = _spec("SA-0009")
    target.acceptance_criteria = []
    target.acceptance = [Criterion(claim="it must return early", witness="t.py::t")]

    filled = driver._with_ref_mutants(target, mirror)
    assert isinstance(filled, str), filled
    assert filled.startswith("concern: SA-0009's mutants on the ref cannot be read")


def test_the_driver_says_verdict_only_for_a_verdict_it_names_the_owner_of():
    # b-6a9707: CONTEXT.md keeps "verdict" for the critic's answer at REBUT, and
    # no gate scans this file's vocabulary. A gate result or probe outcome fails here.
    owned = ("turns/verdict.md", "REBUT's verdict", "grade.verdict")
    text = (REPO / ".claude/skills/run-saffron-spec-loop/driver.py").read_text()
    stray = [
        f"driver.py:{n}: {line.strip()}"
        for n, line in enumerate(text.splitlines(), 1)
        if "verdict" in line.lower() and not any(o in line for o in owned)
    ]
    assert stray == []


def test_status_line_prints_the_queue_on_one_line_without_github(
    tmp_path, monkeypatch, capsys
):
    # b-a7e315: the operator's status bar parsed the status table, and a column change broke it.
    from saffron.events import EventLog, PhaseStart

    ready, running, quiet = _row("A", pr=10), _row("B", pr=None, state=None), _row("C")
    quiet.state, quiet.pr = None, None
    held = _row("D", pr=None, state=None)
    held.held = "#99"
    (order := tmp_path / "order.json").write_text("[]")
    monkeypatch.setattr(driver, "ORDER", order)
    monkeypatch.setattr(driver, "BATCHES", tmp_path)
    monkeypatch.setattr(driver, "_load", lambda: [ready, running, quiet, held])
    monkeypatch.setattr(driver, "_pr_state", lambda _n: pytest.fail("read GitHub"))
    EventLog(tmp_path / "v0" / "B").append(
        PhaseStart(1.0, "B", "IMPLEMENT", "IMPLEMENT")
    )
    EventLog(tmp_path / "v0" / "C").append(PhaseStart(1.0, "C", "REVIEW", "REVIEW"))
    os.utime(tmp_path / "v0" / "C" / "events.jsonl", (1.0, 1.0))

    assert driver.cmd_status(argparse.Namespace(line=True)) == 0
    assert capsys.readouterr().out == (
        "loop: 1/4 reviewable · A READY_FOR_REVIEW #10 · B running IMPLEMENT"
        " · C pending · 1 held\n"
    )


def test_status_line_prints_nothing_outside_a_loop(tmp_path, monkeypatch, capsys):
    _no_order(tmp_path, monkeypatch)

    assert driver.cmd_status(argparse.Namespace(line=True)) == 0
    assert capsys.readouterr() == ("", "")


def test_stack_names_a_leftover_gh_stack_rebase_and_its_age_before_linking(
    loop, monkeypatch, capsys
):
    # b-d3f977: run 19's rebase state made run 48's `gh stack link` exit 7 with no cause named.
    rows = [
        loop.row(0, state="READY_FOR_REVIEW", pr=10),
        loop.row(1, state="READY_FOR_REVIEW", pr=11),
    ]
    ran = []
    monkeypatch.setattr(driver, "_load", lambda: rows)
    monkeypatch.setattr(driver, "_stack_order", lambda _rows: (rows, []))
    monkeypatch.setattr(driver, "_stack_conflicts", lambda _heads, **_k: [])
    monkeypatch.setattr(
        driver.subprocess,
        "run",
        lambda cmd, **_k: ran.append(cmd) or subprocess.CompletedProcess(cmd, 0),
    )
    # A worktree's `.git` is a file, and the state sits in the shared git directory.
    common = loop.root / "main-checkout" / ".git"
    own = common / "worktrees" / "wt"
    own.mkdir(parents=True)
    (own / "commondir").write_text("../..\n")
    (loop.root / ".git").write_text(f"gitdir: {own}\n")
    state = common / "gh-stack-rebase-state"
    state.write_text("{}")
    os.utime(state, (1_790_000_000, 1_790_000_000))

    assert driver.cmd_stack(argparse.Namespace(execute=False, top=None)) == 0
    assert "warning: " in capsys.readouterr().out
    assert driver.cmd_stack(argparse.Namespace(execute=True, top=None)) == 1
    err = capsys.readouterr().err
    assert f"{state.resolve()} is a gh stack rebase left on 2026-09-21" in err
    assert "day(s) old" in err
    assert not [c for c in ran if c[:3] == ["gh", "stack", "link"]]


# ------------------------------------------------------------ priority


def _pr_item(item_id, status, tier, *, outside_cell=False):
    from records.kinds import BacklogItem

    closed = status in ("done", "superseded", "wontfix")
    return BacklogItem(
        id=item_id,
        title="t",
        status=status,
        tier=tier,
        filed="2026-11-01",
        closed="2026-11-02" if closed else None,
        prs=[5] if closed else [],
        superseded_by="b-aaaaa1" if status == "superseded" else None,
        outside_cell=outside_cell,
    )


_PR_TEXT = """# Priority

### Tier 1 — first

**Placed 1**: **b-aaaaa1** and **b-aaaaa2**. One is open.

**Placed 2**: **b-aaaaa3** and **b-aaaaa4**. Both are closed.

### Tier 3 — last

**Placed 3**: **b-ccccc1**.

**What this ordering costs, recounted on 2026-01-01.** Tier 1 holds 9 open
items.

---

After the tiers.
"""


def _pr_items():
    return {
        "b-aaaaa1": _pr_item("b-aaaaa1", "open", 1),
        "b-aaaaa2": _pr_item("b-aaaaa2", "done", 1),
        "b-aaaaa3": _pr_item("b-aaaaa3", "superseded", 1),
        "b-aaaaa4": _pr_item("b-aaaaa4", "wontfix", 1),
        "b-ccccc1": _pr_item("b-ccccc1", "partial", 3),
    }


def _pr_tier(text, n):
    """The text of tier `n`'s section, heading excluded."""
    return text.split(f"### Tier {n}")[1].split("### Tier")[0].split("\n---")[0]


def test_priority_folds_a_closed_paragraph_and_strikes_a_closed_id_in_a_kept_one():
    out, changes = driver.reconcile_priority(_PR_TEXT, _pr_items(), "2026-11-22")
    assert "**b-aaaaa1** and ~~**b-aaaaa2**~~. One is open." in out
    assert "**Placed 2**" not in out
    # The folded paragraph's ids join the closed list, and a wontfix is never struck.
    assert "- ~~**b-aaaaa3**~~." in out
    assert "- Closed as wontfix: **b-aaaaa4**." in out
    assert "~~**b-aaaaa4**~~" not in out
    assert "~~**b-aaaaa2**~~." not in out.split(driver.PRIORITY_CLOSED_HEAD)[1]
    assert out.endswith("---\n\nAfter the tiers.\n")
    assert "tier 1: struck b-aaaaa2, which is done" in changes
    assert (
        "tier 1: folded '**Placed 2**: **b-aaaaa3** and **b-aaaaa4**. Both are closed.'"
        in changes
    )


def test_priority_unstrikes_an_id_whose_record_is_not_done_or_superseded():
    items = _pr_items()
    text = _PR_TEXT.replace("**b-ccccc1**.", "~~**b-ccccc1**~~ and ~~**b-aaaaa4**~~.")
    out, changes = driver.reconcile_priority(text, items, "2026-11-22")
    assert "**Placed 3**: **b-ccccc1** and **b-aaaaa4**." in out
    assert "tier 3: unstruck b-ccccc1, which is partial" in changes
    assert "tier 3: unstruck b-aaaaa4, which is wontfix" in changes


def test_priority_keeps_a_paragraph_about_an_open_item_named_outside_a_bold_id():
    items = {
        79: _pr_item(79, "partial", 1),
        80: _pr_item(80, "done", 1),
        "b-aaaaa2": _pr_item("b-aaaaa2", "done", 1),
        "b-aaaaa5": _pr_item("b-aaaaa5", "open", 1),
    }
    text = (
        "### Tier 1 — first\n\n"
        "**79 comes first.** It waits on a pass. **80** closed.\n\n"
        "**Placed**: ~~**b-aaaaa2**~~, which b-aaaaa5 still needs.\n\n"
        "**Placed**: **80**, beside item 79.\n"
    )
    out, changes = driver.reconcile_priority(text, items, "2026-11-22")
    assert "**79 comes first.** It waits on a pass. ~~**80**~~ closed." in out
    assert "which b-aaaaa5 still needs." in out
    assert "beside item 79." in out
    assert not [c for c in changes if "folded" in c]


def test_priority_is_a_fixed_point_and_keeps_the_costs_date_while_counts_hold():
    out, _ = driver.reconcile_priority(_PR_TEXT, _pr_items(), "2026-11-22")
    flat = " ".join(out.split())
    assert "recounted on 2026-11-22.** Tier 1 holds 1 open item, tier 2 holds 0" in flat
    assert "tier 3 holds 1. So tier 3 holds 50% of the" in flat
    again, changes = driver.reconcile_priority(out, _pr_items(), "2026-12-31")
    assert (again, changes) == (out, [])
    items = _pr_items()
    items["b-eeeee1"] = _pr_item("b-eeeee1", "open", 3)
    moved, changes = driver.reconcile_priority(out, items, "2026-12-31")
    flat = " ".join(moved.split())
    assert "recounted on 2026-12-31.** Tier 1 holds 1 open item" in flat
    assert "tier 3 holds 2. So tier 3 holds 67%" in flat
    assert "tier 3: recounted the costs paragraph" in changes


def test_priority_costs_count_tier_0_and_untiered_items_and_take_the_singular():
    items = _pr_items()
    items["b-00000a"] = _pr_item("b-00000a", "open", 0, outside_cell=True)
    items["b-00000b"] = _pr_item("b-00000b", "open", None)
    costs = " ".join(driver._priority_costs(items, "2026-11-22").split())
    assert (
        "Tier 0 holds 1 open item, tier 1 holds 1, tier 2 holds 0 and tier 3 holds 1."
        in costs
    )
    assert "1 of the 4 open items is outside a cell" in costs
    assert costs.endswith("1 carries no tier yet.")


def test_priority_reads_a_costs_paragraph_after_two_blank_lines_and_moves_a_closed_list():
    text = _PR_TEXT.replace("\n\n**What this", "\n\n\n**What this")
    first, _ = driver.reconcile_priority(_PR_TEXT, _pr_items(), "2026-11-22")
    out, changes = driver.reconcile_priority(text, _pr_items(), "2026-11-22")
    assert "Tier 1 holds 9 open" not in out
    assert "tier 3: recounted the costs paragraph" in changes
    # A paragraph placed after a tier's closed list sends the list back to the end.
    late = first.replace("### Tier 3", "**Placed 9**: **b-aaaaa1**.\n\n### Tier 3")
    tier_1 = _pr_tier(late, 1)
    assert tier_1.index("**Placed 9**") > tier_1.index(driver.PRIORITY_CLOSED_HEAD)
    out, changes = driver.reconcile_priority(late, _pr_items(), "2026-11-22")
    tier_1 = _pr_tier(out, 1)
    assert tier_1.index("**Placed 9**") < tier_1.index(driver.PRIORITY_CLOSED_HEAD)
    assert "tier 1: moved the closed list to the tier's end" in changes


def test_priority_appends_a_newly_closed_id_and_leaves_the_listed_lines_alone():
    items = {f"b-{n:06x}": _pr_item(f"b-{n:06x}", "done", 2) for n in range(1, 22)}
    items["b-aaaaa1"] = _pr_item("b-aaaaa1", "open", 2)
    text = "### Tier 2 — mid\n\n**Placed**: **b-aaaaa1**.\n"
    out, _ = driver.reconcile_priority(text, items, "2026-11-22")
    before = [line for line in out.splitlines() if line.startswith("- ~~")]
    assert [line.count("~~**") for line in before] == [20, 1]
    items["b-000000"] = _pr_item("b-000000", "done", 2)
    out, _ = driver.reconcile_priority(out, items, "2026-11-22")
    after = [line for line in out.splitlines() if line.startswith("- ~~")]
    assert after[0] == before[0]
    assert after[1] == "- ~~**b-000015**~~, ~~**b-000000**~~."


def test_priority_ends_a_tier_where_check_priority_does_at_an_indented_rule():
    items = {
        "b-aaaaa1": _pr_item("b-aaaaa1", "open", 1),
        "b-aaaaa2": _pr_item("b-aaaaa2", "done", 1),
    }
    text = "### Tier 1 — first\n\n**Placed**: **b-aaaaa1**.\n\n ---\n\nA note on **b-aaaaa2**.\n"
    out, _ = driver.reconcile_priority(text, items, "2026-11-22")
    assert "- ~~**b-aaaaa2**~~." in _pr_tier(out, 1)
    assert out.endswith(" ---\n\nA note on **b-aaaaa2**.\n")


def _pr_record(item):
    lines = [f"id: {item.id}", "title: T", f"status: {item.status}"]
    if item.tier is not None:
        lines.append(f"tier: {item.tier}")
    lines.append("filed: 2026-11-01")
    if item.closed:
        lines += ["closed: 2026-11-02", "prs: [5]"]
    if item.superseded_by:
        lines.append(f"superseded_by: {item.superseded_by}")
    body = "## Problem\n\nx\n\n## Done looks like\n\ny\n\n## Record\n\n- 2026-11-01: filed.\n"
    return "---\n" + "\n".join(lines) + "\n---\n\n" + body


def _pr_tree(tmp_path, monkeypatch, items, text=_PR_TEXT):
    backlog = tmp_path / "docs" / "backlog"
    backlog.mkdir(parents=True)
    for item in items.values():
        (backlog / f"{item.id}-slug.md").write_text(_pr_record(item))
    (backlog / "PRIORITY.md").write_text(text)
    monkeypatch.setattr(driver, "REPO", tmp_path)
    return backlog


def test_priority_dry_run_writes_nothing_and_exits_1_until_the_index_is_level(
    tmp_path, monkeypatch, capsys
):
    backlog = _pr_tree(tmp_path, monkeypatch, _pr_items())
    assert driver.cmd_priority(SimpleNamespace(write=False)) == 1
    assert "tier 1: struck b-aaaaa2, which is done" in capsys.readouterr().out
    assert (backlog / "PRIORITY.md").read_text() == _PR_TEXT
    assert driver.cmd_priority(SimpleNamespace(write=True)) == 0
    assert (backlog / "PRIORITY.md").read_text() != _PR_TEXT
    capsys.readouterr()
    assert driver.cmd_priority(SimpleNamespace(write=False)) == 0
    assert "PRIORITY.md matches the records" in capsys.readouterr().out


def test_priority_fails_on_what_check_priority_refuses_and_on_an_untiered_item(
    tmp_path, monkeypatch, capsys
):
    items = _pr_items()
    # Named only under tier 3, while its record now says tier 2.
    items["b-ccccc1"] = _pr_item("b-ccccc1", "partial", 2)
    items["b-ddddd1"] = _pr_item("b-ddddd1", "open", None)
    _pr_tree(tmp_path, monkeypatch, items)
    assert driver.cmd_priority(SimpleNamespace(write=True)) == 1
    out = capsys.readouterr().out
    # Matched without the word before the id, which the citation check reads.
    assert " b-ccccc1 is tier 2, but PRIORITY.md does not name it under tier 2" in out
    assert "unplaced: b-ddddd1 is open with no tier. Set `tier:`, then name it" in out
    assert "PRIORITY.md matches the records" not in out
