import ast
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from saffron.cell import runtime
from saffron.intake import (
    DisclosedMutantError,
    SpecError,
    discover_specs,
    load_spec,
)
from saffron.ledger import Ledger
from saffron.scheduler import (
    DEPENDENCY_WAITING_STATES,
    DONE_STATES,
    REQUEUE_STATES,
    _unmatched_criterion_path,
    build_queue,
    retirement_refusal,
)
from tests.conftest import HostToolExecInTest


@pytest.fixture
def ledger(tmp_path):
    made = Ledger(tmp_path / "ledger.db")
    yield made
    made.close()


def _spec_dir(tmp_path):
    d = tmp_path / "specs"
    d.mkdir()
    return d


def _write(directory, name, *, id, priority=3, sha_salt=""):
    """A minimal valid spec. `sha_salt` is folded into the body so two specs
    with the same id can be written at different `spec_sha`s (an edit)."""
    (directory / name).write_text(
        f"---\nid: {id}\ntitle: t\ntype: chore\npriority: {priority}\n---\n"
        f"body {sha_salt}\n"
    )


def _task_at(ledger, repo_id, *, spec_id, spec_sha, state):
    run_id = ledger.create_run(repo_id, base_sha="a" * 40)
    task_id = ledger.create_task(
        run_id, spec_id=spec_id, spec_sha=spec_sha, branch=f"saffron/{spec_id}"
    )
    ledger.set_task_state(task_id, state)
    return task_id


def set_task_package(ledger, task_id, state, *, branch="", pushed_sha="", pr_url=""):
    """The branch, the pushed sha and the pull request URL together.

    `_task_at` alone always records a branch at creation. A stack-base case
    needing one of the three absent passes `""` for the member it lacks.
    """
    ledger.set_task_package(task_id, state, branch, pushed_sha, pr_url)


def _seed_stack_task(ledger, repo_id, batch_id, *, spec_id, state, spec_sha=None):
    """A task recorded under one stack batch: a run attached to
    `batch_id`, plus the one `spec_reviews` row every stack-batch task
    carries, the shape `Ledger.stack_batch_of` requires (b-323c97). Its
    own shape, not imported from `tests/test_adopt_stack_layer.py`."""
    run_id = ledger.create_run(repo_id, base_sha="a" * 40)
    ledger.attach_run_to_batch(run_id, batch_id)
    task_id = ledger.create_task(
        run_id,
        spec_id=spec_id,
        spec_sha=spec_sha or ("s" * 40),
        branch=f"saffron/{spec_id}",
    )
    ledger.record_spec_review(
        task_id, route="run", block=None, block_sha256=None, error=None, findings=[]
    )
    ledger.set_task_state(task_id, state)
    return task_id


def _pr(spec_id, sha, url):
    """One open pull request shape, keyed the way `_fake_gh` reads it, for
    a `spec_id` whose branch is `_branch`'s own spelling."""
    return {"headRefName": f"saffron/{spec_id}", "sha": sha, "url": url, "files": []}


def _overlapping(pr, files):
    """`_pr`'s own shape with `files` set to an overlap list.

    `sha` is dropped: `_fake_gh` only reads the `--json` fields `gh`
    itself would print, and `sha` is this module's own bookkeeping."""
    return {
        "headRefName": pr["headRefName"],
        "url": pr["url"],
        "files": [{"path": f} for f in files],
    }


def _sha(path):
    """The spec_sha the scan would compute for a spec file on disk."""
    return load_spec(path)[1]


REAL_SPECS = Path(__file__).resolve().parent.parent / ".saffron" / "specs"


def _arrange_measured_queue(
    source: Path, destination: Path, measured: set[str]
) -> None:
    """Build `destination` holding exactly `measured`'s specs at the top,
    with `source`'s whole `done/` beneath however each one currently sits.

    Each measured id comes from wherever `source` already holds it: moved
    out of the copied `done/` if it retired there, copied from the top
    otherwise. Neither path mutates `source`. A missing id names itself
    in the assert rather than failing silently.
    """
    shutil.copytree(source / "done", destination / "done")
    for spec_id in measured:
        retired = next((destination / "done").glob(f"{spec_id}-*.md"), None)
        if retired is not None:
            shutil.move(str(retired), destination / retired.name)
            continue
        queued = next(source.glob(f"{spec_id}-*.md"), None)
        assert queued is not None, spec_id
        shutil.copy(queued, destination / queued.name)


def _tree(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


def _real_corpus(tmp_path, *, promote=frozenset()):
    """This repo's own spec files, arranged as a scannable directory.

    Every spec Saffron has run is retired to `specs/done/`, so the live
    top-level directory is empty between batches and a test anchored to it
    measures nothing. The real files are still the corpus worth scanning —
    they carry real `depends_on` chains and real acceptance criteria, which
    is what the checks below are for — so a test names the ids it needs at
    top level and this puts them there, leaving the rest retired.

    `README.md` is dropped: `discover_specs` globs `*.md` and reports it as a
    failure, which is correct and is not what any caller here is measuring.
    """
    specs = tmp_path / "specs"
    specs.mkdir()
    done = specs / "done"
    shutil.copytree(REAL_SPECS / "done", done)
    (done / "README.md").unlink()
    for path in sorted(done.glob("*.md")):
        # A retired spec the loader refuses still has to be sorted, and the
        # two refusals differ exactly as they do in `_retired_ids`: one
        # refused on policy carries its parsed spec and so declares an id,
        # while one refused on shape declares none and cannot be named in
        # `promote` at all. `SA-0063` is the live case (item 82).
        try:
            spec = load_spec(path)[0]
        except DisclosedMutantError as exc:
            spec = exc.spec
        except SpecError:
            continue
        if spec.id in promote:
            shutil.move(str(path), specs / path.name)
    return specs


def _every_retired_spec_at_top_level(tmp_path):
    """`_real_corpus` with every retired spec promoted.

    `promote=` names ids and this caller wants all of them: a spec left in
    `done/` is never scanned. Retired specs only — `_real_corpus` copies
    `done/`, so the specs still live at the top of `.saffron/specs` are not
    here. `_every_live_spec_flattened` is the one that sees those.
    """
    directory = _real_corpus(tmp_path)
    for path in sorted((directory / "done").glob("*.md")):
        shutil.move(str(path), directory / path.name)
    return directory


def _every_live_spec_flattened(tmp_path):
    """Every spec file this repo has, retired or not, in one scannable
    directory.

    `_real_corpus` copies `done/` alone, which silently leaves out whichever
    specs are at the top of `.saffron/specs` right now — the most recent, and
    the likeliest to carry a defect nobody has met yet. A check claiming to
    hold over *every* spec cannot be built on a corpus that omits them.
    `README.md` is dropped for `_real_corpus`'s own reason: `discover_specs`
    globs `*.md` and reports it as a failure, correctly and irrelevantly.
    """
    directory = tmp_path / "specs"
    directory.mkdir()
    for path in list(REAL_SPECS.glob("*.md")) + list(
        (REAL_SPECS / "done").glob("*.md")
    ):
        if path.name != "README.md":
            shutil.copy(path, directory / path.name)
    return directory


def _repo(ledger, origin="/o"):
    return ledger.upsert_repo("r", origin, "/m.git", policy_sha="p" * 64)


def _write_spec(
    directory,
    name,
    *,
    id,
    type="feature",
    priority=3,
    touches=None,
    depends_on=None,
    forbidden=None,
    consumes=None,
    removes=None,
    retired_first=None,
    claims=None,
    body="",
):
    """A spec with the frontmatter the refusal-gate tests need — `_write`
    only carries id/type/priority, and these tests need `touches`,
    `forbidden`, `depends_on` and a body worth parsing acceptance criteria
    out of. `consumes` and `removes` take a list of entries. `retired_first`
    takes a list of ids. `claims` takes a list of `(claim, witness)` pairs,
    written as an `acceptance:` block so each one parses into a structured
    criterion."""
    # Intake's own id shape (`saffron/intake.py`), so no fixture is refused unseen.
    assert re.fullmatch(r"[A-Za-z0-9]+-[0-9]+", id), id
    lines = ["---", f"id: {id}", "title: t", f"type: {type}", f"priority: {priority}"]
    if depends_on:
        lines.append("depends_on:")
        lines += [f"  - {d}" for d in depends_on]
    if touches:
        lines.append("touches:")
        lines += [f"  - {t}" for t in touches]
    if forbidden:
        lines.append("forbidden:")
        lines += [f"  - {f}" for f in forbidden]
    if consumes:
        lines.append("consumes:")
        lines += [f"  - {json.dumps(c)}" for c in consumes]
    if removes:
        lines.append("removes:")
        lines += [f"  - {json.dumps(r)}" for r in removes]
    if retired_first:
        lines.append("retired_first:")
        lines += [f"  - {r}" for r in retired_first]
    if claims:
        lines.append("acceptance:")
        for claim, witness in claims:
            lines.append(f"  - claim: {json.dumps(claim)}")
            lines.append(f"    witness: {witness}")
    lines.append("---")
    lines.append("")
    lines.append(body)
    (directory / name).write_text("\n".join(lines) + "\n")


def _fake_gh(prs):
    """A `GhRunner` that never leaves the process — `prs` is the parsed JSON
    `gh pr list --json ...` would have printed.

    Filtered to the `--json` argument's own fields (`SA-0430`). A witness
    that never asked `gh` for `headRefOid` must never see one."""

    def gh(argv):
        try:
            fields = argv[argv.index("--json") + 1].split(",")
        except (ValueError, IndexError):
            fields = None
        filtered = (
            prs
            if fields is None
            else [{key: pr[key] for key in fields if key in pr} for pr in prs]
        )
        return subprocess.CompletedProcess(
            argv, returncode=0, stdout=json.dumps(filtered), stderr=""
        )

    return gh


def _raw_gh(stdout, returncode=0):
    """A `GhRunner` returning bytes `gh` really can print — the failure and
    malformed shapes `_fake_gh` cannot express, since it always serialises
    well-formed JSON with a zero exit."""

    def gh(argv):
        return subprocess.CompletedProcess(
            argv, returncode=returncode, stdout=stdout, stderr=""
        )

    return gh


# ------------------------------------------------------------- resolve_repo_id


def test_resolve_repo_id_returns_none_without_inserting(ledger):
    assert ledger.resolve_repo_id("/never-seen") is None
    # Still nothing there — the read must not have created a row.
    assert ledger.resolve_repo_id("/never-seen") is None


def test_resolve_repo_id_finds_what_upsert_repo_made(ledger):
    repo_id = _repo(ledger, "/o")
    assert ledger.resolve_repo_id("/o") == repo_id


# ---------------------------------------------------------------- tasks_by_spec


def test_tasks_by_spec_is_scoped_to_one_repo(ledger):
    repo_a = _repo(ledger, "/a")
    repo_b = _repo(ledger, "/b")
    _task_at(ledger, repo_a, spec_id="TE-1", spec_sha="s1", state="MERGED")
    _task_at(ledger, repo_b, spec_id="TE-1", spec_sha="s1", state="MERGED")

    by_key = ledger.tasks_by_spec(repo_a)

    assert set(by_key) == {("TE-1", "s1")}


def test_tasks_by_spec_keeps_every_task_at_a_key_oldest_first(ledger):
    repo_id = _repo(ledger, "/o")
    first = _task_at(ledger, repo_id, spec_id="TE-1", spec_sha="s1", state="REJECTED")
    second = _task_at(
        ledger, repo_id, spec_id="TE-1", spec_sha="s1", state="CHANGES_REQUESTED"
    )
    assert second > first

    rows = ledger.tasks_by_spec(repo_id)[("TE-1", "s1")]

    # Both, in task_id order: the done-state check reads all of them, and the
    # live ledger really does hold ten at one key (SA-0013/ce08b1eb).
    assert [row["task_id"] for row in rows] == [first, second]
    assert [row["state"] for row in rows] == ["REJECTED", "CHANGES_REQUESTED"]


# ---------------------------------------------------------------- build_queue


def test_a_never_run_repo_queues_every_parseable_spec(tmp_path, ledger):
    directory = _spec_dir(tmp_path)
    _write(directory, "a.md", id="TE-1")
    _write(directory, "b.md", id="TE-2")

    candidates, refusals = build_queue(directory, None, ledger)

    assert refusals == []
    assert [c.spec.id for c in candidates] == ["TE-1", "TE-2"]
    assert all(c.task_id is None for c in candidates)


@pytest.mark.parametrize("state", sorted(DONE_STATES))
def test_a_spec_done_at_this_sha_is_not_queued(tmp_path, ledger, state):
    directory = _spec_dir(tmp_path)
    _write(directory, "a.md", id="TE-1")
    repo_id = _repo(ledger)
    _, spec_sha = load_spec(directory / "a.md")
    _task_at(ledger, repo_id, spec_id="TE-1", spec_sha=spec_sha, state=state)

    candidates, refusals = build_queue(directory, repo_id, ledger)

    assert candidates == []
    assert refusals == []


def test_a_spec_withheld_at_this_sha_is_not_queued_until_it_is_edited(tmp_path, ledger):
    """`SPEC_WITHHELD` learned something about the spec's text, so it is not
    queued again at the same `spec_sha` (`DONE_STATES`). An edit changes the
    `spec_sha`, and the spec is queued fresh, with no task to resume."""
    directory = _spec_dir(tmp_path)
    _write(directory, "a.md", id="TE-1")
    repo_id = _repo(ledger)
    _, spec_sha = load_spec(directory / "a.md")
    _task_at(ledger, repo_id, spec_id="TE-1", spec_sha=spec_sha, state="SPEC_WITHHELD")

    candidates, refusals = build_queue(directory, repo_id, ledger)

    assert candidates == []
    assert refusals == []

    _write(directory, "a.md", id="TE-1", sha_salt="edited")

    candidates, refusals = build_queue(directory, repo_id, ledger)

    assert len(candidates) == 1
    assert candidates[0].spec.id == "TE-1"
    assert candidates[0].task_id is None


@pytest.mark.parametrize("state", sorted(REQUEUE_STATES))
def test_a_spec_that_should_requeue_resumes_its_task_id(tmp_path, ledger, state):
    directory = _spec_dir(tmp_path)
    _write(directory, "a.md", id="TE-1")
    repo_id = _repo(ledger)
    _, spec_sha = load_spec(directory / "a.md")
    task_id = _task_at(ledger, repo_id, spec_id="TE-1", spec_sha=spec_sha, state=state)

    candidates, _ = build_queue(directory, repo_id, ledger)

    assert len(candidates) == 1
    assert candidates[0].task_id == task_id


def test_a_done_task_wins_over_a_later_requeueing_one_at_the_same_sha(tmp_path, ledger):
    """The shape the live ledger actually has. A `READY_FOR_REVIEW` task with
    an open PR, then a later `saffron cell` on the same spec killed mid-flight
    and stamped `ORPHANED`: §4.2.1 asks whether *a* task is done with the spec,
    so the newer corpse must not re-queue work that is already up for review —
    gate 0 (`SA-0016`) would only refuse it again on its own PR.
    """
    directory = _spec_dir(tmp_path)
    _write(directory, "a.md", id="TE-1")
    repo_id = _repo(ledger)
    _, spec_sha = load_spec(directory / "a.md")
    done = _task_at(
        ledger, repo_id, spec_id="TE-1", spec_sha=spec_sha, state="READY_FOR_REVIEW"
    )
    corpse = _task_at(
        ledger, repo_id, spec_id="TE-1", spec_sha=spec_sha, state="ORPHANED"
    )
    assert corpse > done

    candidates, refusals = build_queue(directory, repo_id, ledger)

    assert candidates == []
    assert refusals == []


def test_the_newest_send_back_is_the_one_resumed(tmp_path, ledger):
    """Many re-queueing tasks and none done: the resumed row is the latest,
    not whichever the query happened to reach first."""
    directory = _spec_dir(tmp_path)
    _write(directory, "a.md", id="TE-1")
    repo_id = _repo(ledger)
    _, spec_sha = load_spec(directory / "a.md")
    _task_at(ledger, repo_id, spec_id="TE-1", spec_sha=spec_sha, state="GATE_ERROR")
    latest = _task_at(
        ledger, repo_id, spec_id="TE-1", spec_sha=spec_sha, state="CHANGES_REQUESTED"
    )

    candidates, _ = build_queue(directory, repo_id, ledger)

    assert [c.task_id for c in candidates] == [latest]


def test_an_edited_spec_is_queued_fresh_despite_a_done_task_at_the_old_sha(
    tmp_path, ledger
):
    directory = _spec_dir(tmp_path)
    _write(directory, "a.md", id="TE-1", sha_salt="v2")
    repo_id = _repo(ledger)

    _task_at(ledger, repo_id, spec_id="TE-1", spec_sha="stale-sha", state="REJECTED")

    candidates, _ = build_queue(directory, repo_id, ledger)

    assert len(candidates) == 1
    assert candidates[0].task_id is None


def test_an_in_flight_task_is_neither_dropped_nor_resumed(tmp_path, ledger):
    """Not one of the two lists (§4.2.1) — this spec does not stamp ORPHANED,
    so it falls through to a fresh candidate rather than a resume."""
    directory = _spec_dir(tmp_path)
    _write(directory, "a.md", id="TE-1")
    repo_id = _repo(ledger)
    _, spec_sha = load_spec(directory / "a.md")
    _task_at(ledger, repo_id, spec_id="TE-1", spec_sha=spec_sha, state="IMPLEMENTING")

    candidates, _ = build_queue(directory, repo_id, ledger)

    assert len(candidates) == 1
    assert candidates[0].task_id is None


def test_a_parse_failure_is_refused_with_its_path_and_reason(tmp_path, ledger):
    directory = _spec_dir(tmp_path)
    _write(directory, "a-good.md", id="TE-1")
    (directory / "b-broken.md").write_text("no frontmatter here\n")

    candidates, refusals = build_queue(directory, None, ledger)

    assert [c.spec.id for c in candidates] == ["TE-1"]
    assert len(refusals) == 1
    assert refusals[0].path.name == "b-broken.md"
    assert "frontmatter" in refusals[0].reason


def test_candidates_are_ordered_by_priority_then_filename(tmp_path, ledger):
    directory = _spec_dir(tmp_path)
    _write(directory, "b-second.md", id="TE-2", priority=1)
    _write(directory, "a-first.md", id="TE-1", priority=9)
    _write(directory, "c-tied-first.md", id="TE-3", priority=1)

    candidates, _ = build_queue(directory, None, ledger)

    # Priority 1 before priority 9, and within priority 1 the filename order
    # (b before c) from discover_specs is preserved as the tie-break.
    assert [c.spec.id for c in candidates] == ["TE-2", "TE-3", "TE-1"]


def test_build_queue_touches_no_network_and_no_cell(tmp_path, ledger):
    """The scan is disk and ledger only. The guard is an exec tripwire, not a
    socket one — it covers the two ways this codebase leaves the host, and the
    second half of this test is what makes the first half's claim worth
    anything, since a guard that no longer fires reads exactly like a scan that
    never called out.
    """
    directory = _spec_dir(tmp_path)
    _write(directory, "a.md", id="TE-1")

    candidates, refusals = build_queue(directory, None, ledger)

    assert [c.spec.id for c in candidates] == ["TE-1"]
    assert refusals == []

    with pytest.raises(HostToolExecInTest):
        subprocess.Popen(["gh", "pr", "list"])
    with pytest.raises(HostToolExecInTest):
        subprocess.Popen([runtime.RUNTIME, "run", "saffron/cell"])


# ---------------------------------------------------- refusal: open pull request


def test_an_open_pr_from_another_task_refuses(tmp_path, ledger):
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"])
    gh = _fake_gh(
        [{"headRefName": "saffron/TE-1", "url": "https://example/pull/9", "files": []}]
    )

    candidates, refusals = build_queue(directory, None, ledger, repo_slug="o/r", gh=gh)

    assert candidates == []
    assert len(refusals) == 1
    assert refusals[0].path.name == "a.md"
    assert "another task" in refusals[0].reason
    assert "https://example/pull/9" in refusals[0].reason


def test_resuming_its_own_task_is_not_refused_by_its_own_open_pr(tmp_path, ledger):
    """DESIGN.md §4.2's footnote: refusal is keyed on `task_id`, not the spec,
    so a `CHANGES_REQUESTED` re-queue survives finding its own PR still open."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"])
    repo_id = _repo(ledger)
    _, spec_sha = load_spec(directory / "a.md")
    task_id = _task_at(
        ledger, repo_id, spec_id="TE-1", spec_sha=spec_sha, state="CHANGES_REQUESTED"
    )
    gh = _fake_gh(
        [{"headRefName": "saffron/TE-1", "url": "https://example/pull/9", "files": []}]
    )

    candidates, refusals = build_queue(
        directory, repo_id, ledger, repo_slug="o/r", gh=gh
    )

    assert refusals == []
    assert [c.task_id for c in candidates] == [task_id]


# --------------------------------------------- refusal: an `ORPHANED` resume's own PR


def _outcome(directory, repo_id, ledger, spec_id, **kwargs):
    """The one candidate and the one refusal `build_queue` produced for
    `spec_id`'s own file, or `None` for whichever side it did not reach.
    `SA-0430`'s own tests drive several spec ids in one `build_queue` call,
    so each lookup names which spec it means rather than a list position."""
    candidates, refusals = build_queue(directory, repo_id, ledger, **kwargs)
    candidate = next((c for c in candidates if c.path.name == f"{spec_id}.md"), None)
    refusal = next((r for r in refusals if r.path.name == f"{spec_id}.md"), None)
    return candidate, refusal


_BOTH_SCANS = ({}, {"stack": True})


def test_an_orphaned_task_carrying_a_pull_request_url_is_refused_not_resumed(
    tmp_path, ledger
):
    """When the newest re-queueing row at a `spec_sha` is `ORPHANED` and any
    `ORPHANED` row there carries a `pr_url`, `build_queue` refuses the spec
    as `open_pr_on_spec`. It names the newest such url, never "another
    task", with or without a `repo_slug`, in both scans (`SA-0430`)."""
    directory = _spec_dir(tmp_path)
    repo_id = _repo(ledger)
    gh_none = _fake_gh([])

    def outcome(spec_id, **kwargs):
        return _outcome(directory, repo_id, ledger, spec_id, **kwargs)

    # One `ORPHANED` row, through `adopt_pull_request`: resumes in both scans
    # before its url is set, then refuses after, with or without a slug.
    _write(directory, "TE-301.md", id="TE-301")
    adopted_sha = _sha(directory / "TE-301.md")
    adopted_task = _task_at(
        ledger, repo_id, spec_id="TE-301", spec_sha=adopted_sha, state="ORPHANED"
    )
    for kwargs in _BOTH_SCANS:
        candidate, refusal = outcome("TE-301", **kwargs)
        assert candidate is not None and candidate.task_id == adopted_task
        assert refusal is None

    ledger.adopt_pull_request(adopted_task, "https://example/pull/101")

    for kwargs in (
        {},
        {"stack": True},
        {"repo_slug": "o/r", "gh": gh_none},
        {"repo_slug": "o/r", "gh": gh_none, "stack": True},
    ):
        candidate, refusal = outcome("TE-301", **kwargs)
        assert candidate is None
        assert refusal is not None
        assert refusal.kind == "open_pr_on_spec"
        assert "https://example/pull/101" in refusal.reason
        assert "another task" not in refusal.reason

    # The same shape through `task_package`, then a later `task_state`
    # fact that returns the row to `ORPHANED` without touching the url.
    _write(directory, "TE-302.md", id="TE-302")
    package_sha = _sha(directory / "TE-302.md")
    package_task = _task_at(
        ledger,
        repo_id,
        spec_id="TE-302",
        spec_sha=package_sha,
        state="GATE_ERROR",
    )
    set_task_package(
        ledger,
        package_task,
        "READY_FOR_REVIEW",
        branch="saffron/TE-302",
        pushed_sha="b" * 40,
        pr_url="https://example/pull/102",
    )
    ledger.set_task_state(package_task, "ORPHANED")

    for kwargs in _BOTH_SCANS:
        candidate, refusal = outcome("TE-302", **kwargs)
        assert candidate is None
        assert refusal is not None
        assert refusal.kind == "open_pr_on_spec"
        assert "https://example/pull/102" in refusal.reason
        assert "another task" not in refusal.reason

    # A newer row in another re-queue state above the url-carrying `ORPHANED`
    # row still resumes: the *newest* row decides, not any row.
    _write(directory, "TE-303.md", id="TE-303")
    gate_error_sha = _sha(directory / "TE-303.md")
    older_orphaned = _task_at(
        ledger,
        repo_id,
        spec_id="TE-303",
        spec_sha=gate_error_sha,
        state="ORPHANED",
    )
    ledger.adopt_pull_request(older_orphaned, "https://example/pull/103")
    newer_gate_error = _task_at(
        ledger,
        repo_id,
        spec_id="TE-303",
        spec_sha=gate_error_sha,
        state="GATE_ERROR",
    )
    for kwargs in _BOTH_SCANS:
        candidate, refusal = outcome("TE-303", **kwargs)
        assert candidate is not None and candidate.task_id == newer_gate_error
        assert refusal is None

    # A newest `ORPHANED` row with its own url above both refuses again,
    # naming its own url and not the older one.
    _write(directory, "TE-304.md", id="TE-304")
    newest_sha = _sha(directory / "TE-304.md")
    first_orphaned = _task_at(
        ledger,
        repo_id,
        spec_id="TE-304",
        spec_sha=newest_sha,
        state="ORPHANED",
    )
    ledger.adopt_pull_request(first_orphaned, "https://example/pull/104")
    _task_at(
        ledger,
        repo_id,
        spec_id="TE-304",
        spec_sha=newest_sha,
        state="GATE_ERROR",
    )
    newest_orphaned = _task_at(
        ledger,
        repo_id,
        spec_id="TE-304",
        spec_sha=newest_sha,
        state="ORPHANED",
    )
    ledger.adopt_pull_request(newest_orphaned, "https://example/pull/105")
    for kwargs in _BOTH_SCANS:
        candidate, refusal = outcome("TE-304", **kwargs)
        assert candidate is None
        assert refusal is not None
        assert "https://example/pull/105" in refusal.reason
        assert "https://example/pull/104" not in refusal.reason

    # A newer url-less `ORPHANED` row above an adopted one, with its own push
    # and url, refuses on the older url.
    _write(directory, "TE-305.md", id="TE-305")
    urlless_sha = _sha(directory / "TE-305.md")
    adopted_with_push = _task_at(
        ledger,
        repo_id,
        spec_id="TE-305",
        spec_sha=urlless_sha,
        state="ORPHANED",
    )
    ledger.record_push(adopted_with_push, "c" * 40)
    # A push alone is no url: the row still resumes before adopt sets one.
    for kwargs in _BOTH_SCANS:
        candidate, refusal = outcome("TE-305", **kwargs)
        assert candidate is not None and candidate.task_id == adopted_with_push
        assert refusal is None
    ledger.adopt_pull_request(adopted_with_push, "https://example/pull/106")
    _task_at(
        ledger,
        repo_id,
        spec_id="TE-305",
        spec_sha=urlless_sha,
        state="ORPHANED",
    )
    for kwargs in _BOTH_SCANS:
        candidate, refusal = outcome("TE-305", **kwargs)
        assert candidate is None
        assert refusal is not None
        assert "https://example/pull/106" in refusal.reason

    # A `CHANGES_REQUESTED` row's own url does not count: it, and a newer
    # url-less `ORPHANED` row minted above it, both still resume.
    _write(directory, "TE-306.md", id="TE-306")
    cr_sha = _sha(directory / "TE-306.md")
    cr_task = _task_at(
        ledger,
        repo_id,
        spec_id="TE-306",
        spec_sha=cr_sha,
        state="GATE_ERROR",
    )
    set_task_package(
        ledger,
        cr_task,
        "CHANGES_REQUESTED",
        branch="saffron/TE-306",
        pushed_sha="d" * 40,
        pr_url="https://example/pull/107",
    )
    for kwargs in _BOTH_SCANS:
        candidate, refusal = outcome("TE-306", **kwargs)
        assert candidate is not None and candidate.task_id == cr_task
        assert refusal is None

    minted_above_cr = _task_at(
        ledger,
        repo_id,
        spec_id="TE-306",
        spec_sha=cr_sha,
        state="ORPHANED",
    )
    for kwargs in _BOTH_SCANS:
        candidate, refusal = outcome("TE-306", **kwargs)
        assert candidate is not None and candidate.task_id == minted_above_cr
        assert refusal is None


def test_an_orphaned_task_beside_another_head_on_its_branch_is_refused_not_resumed(
    tmp_path, ledger
):
    """An `ORPHANED` resume with no url anywhere on its `spec_sha` still
    refuses, beside a pull request no task owns (`SA-0430`). That pull
    request sits on the spec's own branch. Its `headRefOid` is non-empty
    and no *non*-`ORPHANED` row recorded it as `pushed_sha`. Its url is no
    such row's `pr_url` either. An `ORPHANED` row's own push or url owns
    nothing."""
    directory = _spec_dir(tmp_path)
    repo_id = _repo(ledger)

    def outcome(spec_id, gh, **kwargs):
        return _outcome(
            directory, repo_id, ledger, spec_id, repo_slug="o/r", gh=gh, **kwargs
        )

    # The shape spec loop session 84 met: one `ORPHANED` row, no push, beside
    # a foreign pull request on its own branch.
    _write(directory, "TE-307.md", id="TE-307")
    no_push_sha = _sha(directory / "TE-307.md")
    no_push_task = _task_at(
        ledger, repo_id, spec_id="TE-307", spec_sha=no_push_sha, state="ORPHANED"
    )
    gh_foreign = _fake_gh(
        [
            {
                "headRefName": "saffron/TE-307",
                "headRefOid": "f" * 40,
                "url": "https://example/pull/200",
                "files": [],
            }
        ]
    )
    for kwargs in _BOTH_SCANS:
        candidate, refusal = outcome("TE-307", gh_foreign, **kwargs)
        assert candidate is None
        assert refusal is not None
        assert refusal.kind == "open_pr_on_spec"
        assert "https://example/pull/200" in refusal.reason
        assert "another task" not in refusal.reason

    # The same row after it pushed: refused beside a pull request at its own
    # push, because an `ORPHANED` row's own push owns nothing.
    ledger.record_push(no_push_task, "e" * 40)
    gh_own_push = _fake_gh(
        [
            {
                "headRefName": "saffron/TE-307",
                "headRefOid": "e" * 40,
                "url": "https://example/pull/201",
                "files": [],
            }
        ]
    )
    for kwargs in _BOTH_SCANS:
        candidate, refusal = outcome("TE-307", gh_own_push, **kwargs)
        assert candidate is None
        assert refusal is not None
        assert "https://example/pull/201" in refusal.reason

    # It resumes beside one on another branch, one with no `headRefOid`, and
    # one with an empty one.
    for pr in (
        {
            "headRefName": "saffron/TE-OTHER-BRANCH",
            "headRefOid": "g" * 40,
            "url": "https://example/pull/202",
            "files": [],
        },
        {
            "headRefName": "saffron/TE-307",
            "url": "https://example/pull/203",
            "files": [],
        },
        {
            "headRefName": "saffron/TE-307",
            "headRefOid": "",
            "url": "https://example/pull/204",
            "files": [],
        },
    ):
        gh_harmless = _fake_gh([pr])
        for kwargs in _BOTH_SCANS:
            candidate, refusal = outcome("TE-307", gh_harmless, **kwargs)
            assert candidate is not None and candidate.task_id == no_push_task
            assert refusal is None

    # After the row moves to `CHANGES_REQUESTED`, a pull request at another
    # head no longer refuses it.
    set_task_package(
        ledger,
        no_push_task,
        "CHANGES_REQUESTED",
        branch="saffron/TE-307",
        pushed_sha="e" * 40,
        pr_url="",
    )
    for kwargs in _BOTH_SCANS:
        candidate, refusal = outcome("TE-307", gh_foreign, **kwargs)
        assert candidate is not None and candidate.task_id == no_push_task
        assert refusal is None

    # A dead revision's rows: `CHANGES_REQUESTED` carries url U and push A,
    # above which a url-less, push-less `ORPHANED` row was minted.
    _write(directory, "TE-309.md", id="TE-309")
    dead_sha = _sha(directory / "TE-309.md")
    changes_requested = _task_at(
        ledger,
        repo_id,
        spec_id="TE-309",
        spec_sha=dead_sha,
        state="GATE_ERROR",
    )
    set_task_package(
        ledger,
        changes_requested,
        "CHANGES_REQUESTED",
        branch="saffron/TE-309",
        pushed_sha="A" * 40,
        pr_url="https://example/pull/U",
    )
    minted_above_dead = _task_at(
        ledger,
        repo_id,
        spec_id="TE-309",
        spec_sha=dead_sha,
        state="ORPHANED",
    )
    # U at head A, or either alone, is owned and resumes. Neither is
    # unowned, and that one refuses.
    for url, head, refused in (
        ("https://example/pull/U", "A" * 40, False),
        ("https://example/pull/U", "h" * 40, False),
        ("https://example/pull/other", "A" * 40, False),
        ("https://example/pull/other", "h" * 40, True),
    ):
        gh_revision = _fake_gh(
            [
                {
                    "headRefName": "saffron/TE-309",
                    "headRefOid": head,
                    "url": url,
                    "files": [],
                }
            ]
        )
        for kwargs in _BOTH_SCANS:
            candidate, refusal = outcome("TE-309", gh_revision, **kwargs)
            if refused:
                assert candidate is None
                assert refusal is not None
                assert url in refusal.reason
            else:
                assert candidate is not None
                assert candidate.task_id == minted_above_dead
                assert refusal is None

    # A newer `GATE_ERROR` row resumes beside a foreign pull request, and a
    # newest `ORPHANED` row above both refuses again.
    _write(directory, "TE-310.md", id="TE-310")
    above_sha = _sha(directory / "TE-310.md")
    _task_at(
        ledger,
        repo_id,
        spec_id="TE-310",
        spec_sha=above_sha,
        state="ORPHANED",
    )
    gate_error_above = _task_at(
        ledger,
        repo_id,
        spec_id="TE-310",
        spec_sha=above_sha,
        state="GATE_ERROR",
    )
    gh_above = _fake_gh(
        [
            {
                "headRefName": "saffron/TE-310",
                "headRefOid": "i" * 40,
                "url": "https://example/pull/205",
                "files": [],
            }
        ]
    )
    for kwargs in _BOTH_SCANS:
        candidate, refusal = outcome("TE-310", gh_above, **kwargs)
        assert candidate is not None and candidate.task_id == gate_error_above
        assert refusal is None

    newest_above = _task_at(
        ledger,
        repo_id,
        spec_id="TE-310",
        spec_sha=above_sha,
        state="ORPHANED",
    )
    for kwargs in _BOTH_SCANS:
        candidate, refusal = outcome("TE-310", gh_above, **kwargs)
        assert candidate is None
        assert refusal is not None
        assert "https://example/pull/205" in refusal.reason
    assert newest_above > gate_error_above

    # A newer url-less `ORPHANED` row is refused above a pushed url-less
    # one, beside a pull request at that push.
    _write(directory, "TE-311.md", id="TE-311")
    pushed_urlless_sha = _sha(directory / "TE-311.md")
    pushed_urlless = _task_at(
        ledger,
        repo_id,
        spec_id="TE-311",
        spec_sha=pushed_urlless_sha,
        state="ORPHANED",
    )
    ledger.record_push(pushed_urlless, "j" * 40)
    _task_at(
        ledger,
        repo_id,
        spec_id="TE-311",
        spec_sha=pushed_urlless_sha,
        state="ORPHANED",
    )
    gh_pushed_urlless = _fake_gh(
        [
            {
                "headRefName": "saffron/TE-311",
                "headRefOid": "j" * 40,
                "url": "https://example/pull/206",
                "files": [],
            }
        ]
    )
    for kwargs in _BOTH_SCANS:
        candidate, refusal = outcome("TE-311", gh_pushed_urlless, **kwargs)
        assert candidate is None
        assert refusal is not None
        assert "https://example/pull/206" in refusal.reason

    # It is refused above an adopted one too, beside the adopted pull
    # request at its push.
    _write(directory, "TE-312.md", id="TE-312")
    adopted_below_sha = _sha(directory / "TE-312.md")
    adopted_below = _task_at(
        ledger,
        repo_id,
        spec_id="TE-312",
        spec_sha=adopted_below_sha,
        state="ORPHANED",
    )
    ledger.record_push(adopted_below, "k" * 40)
    ledger.adopt_pull_request(adopted_below, "https://example/pull/207")
    _task_at(
        ledger,
        repo_id,
        spec_id="TE-312",
        spec_sha=adopted_below_sha,
        state="ORPHANED",
    )
    gh_adopted_below = _fake_gh(
        [
            {
                "headRefName": "saffron/TE-312",
                "headRefOid": "k" * 40,
                "url": "https://example/pull/207",
                "files": [],
            }
        ]
    )
    for kwargs in _BOTH_SCANS:
        candidate, refusal = outcome("TE-312", gh_adopted_below, **kwargs)
        assert candidate is None
        assert refusal is not None
        assert refusal.kind == "open_pr_on_spec"
        assert "https://example/pull/207" in refusal.reason


def test_no_repo_slug_skips_the_github_backed_refusals(tmp_path, ledger):
    """The default before `SA-0017` wires the CLI: no slug, no `gh` call, and
    the two GitHub-backed refusals are inert rather than erroring."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"])

    def exploding_gh(argv):
        raise AssertionError(f"gh should not have been called: {argv}")

    candidates, refusals = build_queue(directory, None, ledger, gh=exploding_gh)

    assert [c.spec.id for c in candidates] == ["TE-1"]
    assert refusals == []


@pytest.mark.parametrize(
    "stdout,returncode",
    [
        ("", 1),
        ("gh: not authenticated\n", 1),
        ("<html>rate limited</html>", 0),
        ("[1, 2]", 0),
        ('[{"headRefName":"other","files":null}]', 0),
        ('[{"headRefName":"other","files":["a.py"]}]', 0),
    ],
    ids=["exit-1", "auth-error", "not-json", "int-elements", "files-null", "files-str"],
)
def test_a_broken_gh_queues_rather_than_aborting_the_scan(
    tmp_path, ledger, stdout, returncode
):
    """`_open_prs` documents itself as best-effort, and these are the shapes
    that reach it on an unauthenticated host or a `gh` whose JSON moved. Each
    is valid enough to get past a top-level check and raise on `.get` instead
    — and §4.2.1 gives a refusal defined handling where an exception has none,
    so a scan that raises here loses the night rather than one candidate."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"])

    candidates, refusals = build_queue(
        directory, None, ledger, repo_slug="o/r", gh=_raw_gh(stdout, returncode)
    )

    assert [c.spec.id for c in candidates] == ["TE-1"]
    assert refusals == []


# ------------------------------------------------------ refusal: touches overlap


def test_a_touches_overlap_with_an_open_prs_files_refuses(tmp_path, ledger):
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"])
    gh = _fake_gh(
        [{"headRefName": "saffron/OTHER-1", "url": "u", "files": [{"path": "a.py"}]}]
    )

    candidates, refusals = build_queue(directory, None, ledger, repo_slug="o/r", gh=gh)

    assert candidates == []
    assert len(refusals) == 1
    assert "touches overlaps" in refusals[0].reason
    assert "a.py" in refusals[0].reason
    # The url, not the branch — the sibling refusal prints the url, and one
    # morning queue naming the same pull request two ways is a reread.
    assert "u" in refusals[0].reason
    assert "saffron/OTHER-1" not in refusals[0].reason


def test_the_stacking_parents_own_pull_request_is_not_an_overlap(tmp_path, ledger):
    """A stacked child starts from its parent's tree, so sharing files with
    the parent's open pull request is what stacking is for. Left refused,
    this check shadowed the dependency admission entirely: a parent at
    `READY_FOR_REVIEW` has an open pull request by definition, and almost
    every spec in this repository touched the backlog file then (`SA-0026`)."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"], depends_on=["TE-0"])
    _write_spec(directory, "b.md", id="TE-0", touches=["b.py"])
    repo_id = _repo(ledger)
    _task_at(
        ledger,
        repo_id,
        spec_id="TE-0",
        spec_sha=_sha(directory / "b.md"),
        state="READY_FOR_REVIEW",
    )
    gh = _fake_gh(
        [{"headRefName": "saffron/TE-0", "url": "u", "files": [{"path": "a.py"}]}]
    )

    _candidates, refusals = build_queue(
        directory, repo_id, ledger, repo_slug="o/r", gh=gh
    )

    assert [r for r in refusals if r.path.name == "a.md"] == []


def test_a_third_partys_overlap_still_refuses_a_stacked_child(tmp_path, ledger):
    """The exemption above is the candidate's own `depends_on` chain,
    widened by any stack layer recorded below an ancestor's own
    (b-910cef). `TE-0` records no such layer here. So another task's pull
    request over the same file, off the chain, is still the collision the
    check exists for."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"], depends_on=["TE-0"])
    _write_spec(directory, "b.md", id="TE-0", touches=["b.py"])
    repo_id = _repo(ledger)
    _task_at(
        ledger,
        repo_id,
        spec_id="TE-0",
        spec_sha=_sha(directory / "b.md"),
        state="READY_FOR_REVIEW",
    )
    gh = _fake_gh(
        [
            {"headRefName": "saffron/TE-0", "url": "p", "files": [{"path": "a.py"}]},
            {"headRefName": "saffron/OTHER", "url": "o", "files": [{"path": "a.py"}]},
        ]
    )

    _candidates, refusals = build_queue(
        directory, repo_id, ledger, repo_slug="o/r", gh=gh
    )

    mine = [r for r in refusals if r.path.name == "a.md"]
    assert len(mine) == 1
    assert "touches overlaps" in mine[0].reason and "o" in mine[0].reason


def test_a_grandparents_open_pull_request_does_not_refuse_its_grandchild(
    tmp_path, ledger
):
    """Backlog item 59: a stack is transitive, and the exemption above only
    ever walked one hop. `TE-2` depends on `TE-1`, which depends on `TE-0` —
    `TE-2` is cut from `TE-1`'s branch head, which is itself cut from `TE-0`'s,
    so `TE-0`'s changes are already in `TE-2`'s own tree by the time it runs.
    An open pull request from `TE-0` overlapping `TE-2`'s `touches` is nothing
    to conflict with, at two hops just as much as one."""
    directory = _spec_dir(tmp_path)
    _write_spec(
        directory, "a.md", id="TE-2", touches=["shared.py"], depends_on=["TE-1"]
    )
    _write_spec(directory, "b.md", id="TE-1", touches=["mid.py"], depends_on=["TE-0"])
    _write_spec(directory, "c.md", id="TE-0", touches=["base.py"])
    repo_id = _repo(ledger)
    _task_at(
        ledger,
        repo_id,
        spec_id="TE-1",
        spec_sha=_sha(directory / "b.md"),
        state="READY_FOR_REVIEW",
    )
    gh = _fake_gh(
        [{"headRefName": "saffron/TE-0", "url": "g", "files": [{"path": "shared.py"}]}]
    )

    _candidates, refusals = build_queue(
        directory, repo_id, ledger, repo_slug="o/r", gh=gh
    )

    assert [r for r in refusals if r.path.name == "a.md"] == []


def test_an_unrelated_open_pull_request_still_refuses_on_overlap(tmp_path, ledger):
    """The gate `SA-0016` built and the ancestor walk must not widen past: two
    tasks with no dependency relationship at all, touching one file, are still
    refused, and the reason still names the pull request and the file.

    Pinned at both ends: `build_queue` end to end, and the walk itself —
    `_ancestor_branches` of a spec with no `depends_on` is `frozenset()`,
    which is the whole reason nothing here can be exempted. Imported inside
    the test, not at module level, so a source revert that removes the
    function fails only this test rather than the whole file's collection."""
    from saffron.scheduler import _ancestor_branches

    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"])
    gh = _fake_gh(
        [
            {
                "headRefName": "saffron/OTHER",
                "url": "https://example/pull/5",
                "files": [{"path": "a.py"}],
            }
        ]
    )

    candidates, refusals = build_queue(directory, None, ledger, repo_slug="o/r", gh=gh)

    assert candidates == []
    assert len(refusals) == 1
    assert "touches overlaps" in refusals[0].reason
    assert "a.py" in refusals[0].reason
    assert "https://example/pull/5" in refusals[0].reason
    assert _ancestor_branches("TE-1", {}) == frozenset()


def test_a_second_dependency_is_not_an_ancestor_and_still_refuses(tmp_path, ledger):
    """An open parent's own `depends_on` chain must still reach every
    other open parent (b-1572e7). `TE-1` names two open parents, `TE-0`
    and `TE-9`, and neither's chain reaches the other. So `TE-1` is
    refused under the `depends_on` kind, naming the second entry. Not
    `TE-7`, a further ancestor on `TE-0`'s own chain, which a walk
    reaching every entry now exempts from the superseded overlap check."""
    directory = _spec_dir(tmp_path)
    _write_spec(
        directory,
        "a.md",
        id="TE-1",
        touches=["shared.py", "sibling.py"],
        depends_on=["TE-0", "TE-9"],
    )
    _write_spec(directory, "b.md", id="TE-0", touches=["mid.py"], depends_on=["TE-7"])
    _write_spec(directory, "d.md", id="TE-7", touches=["shared.py"])
    _write_spec(directory, "c.md", id="TE-9", touches=["other.py"])
    repo_id = _repo(ledger)
    _task_at(
        ledger,
        repo_id,
        spec_id="TE-7",
        spec_sha=_sha(directory / "d.md"),
        state="READY_FOR_REVIEW",
    )
    _task_at(
        ledger,
        repo_id,
        spec_id="TE-0",
        spec_sha=_sha(directory / "b.md"),
        state="READY_FOR_REVIEW",
    )
    _task_at(
        ledger,
        repo_id,
        spec_id="TE-9",
        spec_sha=_sha(directory / "c.md"),
        state="READY_FOR_REVIEW",
    )

    # TE-7's open pull request overlaps TE-1, so only a walk reaching it exempts it.
    gh = _fake_gh(
        [
            {
                "headRefName": "saffron/TE-7",
                "url": "https://example/pull/7",
                "files": [{"path": "shared.py"}],
            }
        ]
    )
    _candidates, refusals = build_queue(
        directory, repo_id, ledger, repo_slug="o/r", gh=gh
    )

    mine = next(r for r in refusals if r.path.name == "a.md")
    assert mine.kind == "depends_on"
    assert "TE-9" in mine.reason
    assert "TE-7" not in mine.reason
    assert "https://example/pull/7" not in mine.reason


def test_a_dependency_cycle_does_not_hang_the_ancestor_walk(tmp_path, ledger):
    """Nothing validates `depends_on` for cycles at parse time, so a
    hand-written pair that depend on each other are reachable input, not a
    hypothetical — and the ancestor walk is computed for every candidate on
    every scan, whether or not any pull request ever overlaps. A `visited`
    set must stop it; unattended, a hang here costs the whole night rather
    than the one task the old one-hop refusal cost.

    The cycle sits one hop *above* the candidate (`TE-8` and `TE-9` depend
    on each other) rather than including the candidate itself, so the walk
    must pass through it and come out the other side with both branches
    collected — a one-hop reading of K=1 would never reach `TE-9` at all,
    and would refuse `TE-7` on `TE-9`'s pull request instead of exempting
    it, which is what the assertions below check for."""
    from saffron.scheduler import _ancestor_branches

    directory = _spec_dir(tmp_path)
    _write_spec(
        directory, "a.md", id="TE-7", touches=["shared.py"], depends_on=["TE-8"]
    )
    _write_spec(directory, "b.md", id="TE-8", touches=["p1.py"], depends_on=["TE-9"])
    _write_spec(directory, "c.md", id="TE-9", touches=["p2.py"], depends_on=["TE-8"])
    repo_id = _repo(ledger)
    _task_at(
        ledger,
        repo_id,
        spec_id="TE-8",
        spec_sha=_sha(directory / "b.md"),
        state="READY_FOR_REVIEW",
    )
    gh = _fake_gh(
        [
            {
                "headRefName": "saffron/TE-9",
                "url": "p2",
                "files": [{"path": "shared.py"}],
            }
        ]
    )

    _candidates, refusals = build_queue(
        directory, repo_id, ledger, repo_slug="o/r", gh=gh
    )

    # The point under test is reaching this line at all — a walk that hangs
    # on the cycle never gets here — and that the cycle is still correctly
    # read as an ancestor rather than a stranger's overlap.
    assert [
        r for r in refusals if r.path.name == "a.md" and "touches overlaps" in r.reason
    ] == []
    edges = {"TE-7": ["TE-8"], "TE-8": ["TE-9"], "TE-9": ["TE-8"]}
    assert _ancestor_branches("TE-7", edges) == {"saffron/TE-8", "saffron/TE-9"}


def test_an_unscanned_parent_ends_the_walk_without_raising(tmp_path, ledger):
    """A parent the scan cannot see ends the walk quietly rather than
    raising. `TE-0` (a real, scanned parent) itself depends on `TE-98`,
    which is retired to `specs/done/` — the operator's own assertion that its
    work already shipped, and not among the specs `parent_of` is built from.
    The walk still exempts `TE-0`'s immediate parent along the way, but must
    not raise trying to look `TE-98` up to go further."""
    directory = _spec_dir(tmp_path)
    _write_spec(
        directory, "a.md", id="TE-1", touches=["shared.py"], depends_on=["TE-0"]
    )
    _write_spec(directory, "b.md", id="TE-0", touches=["mid.py"], depends_on=["TE-98"])
    done = directory / "done"
    done.mkdir()
    _write_spec(done, "c.md", id="TE-98", touches=["base.py"])
    repo_id = _repo(ledger)
    _task_at(
        ledger,
        repo_id,
        spec_id="TE-0",
        spec_sha=_sha(directory / "b.md"),
        state="READY_FOR_REVIEW",
    )
    gh = _fake_gh(
        [
            {
                "headRefName": "saffron/TE-98",
                "url": "g",
                "files": [{"path": "shared.py"}],
            }
        ]
    )

    _candidates, refusals = build_queue(
        directory, repo_id, ledger, repo_slug="o/r", gh=gh
    )

    assert [
        r for r in refusals if r.path.name == "a.md" and "touches overlaps" in r.reason
    ] == []


def test_an_overlap_past_three_files_says_how_many_it_did_not_print(tmp_path, ledger):
    """`overlap[:3]` truncated silently, so a five-file overlap read as three
    — an operator sizing the conflict off the line got the wrong number."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=[f"f{n}.py" for n in range(5)])
    gh = _fake_gh(
        [
            {
                "headRefName": "saffron/OTHER-1",
                "url": "u",
                "files": [{"path": f"f{n}.py"} for n in range(5)],
            }
        ]
    )

    _, refusals = build_queue(directory, None, ledger, repo_slug="o/r", gh=gh)

    assert len(refusals) == 1
    assert "f0.py, f1.py, f2.py" in refusals[0].reason
    assert "(5 files)" in refusals[0].reason
    assert "f3.py" not in refusals[0].reason


def test_an_open_pr_with_a_null_url_names_the_branch_not_none(tmp_path, ledger):
    """`_open_prs` filters shapes, not fields, so a null `url` reaches the
    refusal. A `.get` default keeps the None; a line reading "already targets
    this spec: None" tells the operator nothing."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"])
    gh = _fake_gh([{"headRefName": "saffron/TE-1", "url": None, "files": []}])

    candidates, refusals = build_queue(directory, None, ledger, repo_slug="o/r", gh=gh)

    assert candidates == []
    assert len(refusals) == 1
    assert "None" not in refusals[0].reason
    assert "saffron/TE-1" in refusals[0].reason


def test_no_touches_overlap_with_an_open_prs_files_is_not_refused(tmp_path, ledger):
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"])
    gh = _fake_gh(
        [{"headRefName": "saffron/OTHER-1", "url": "u", "files": [{"path": "b.py"}]}]
    )

    candidates, refusals = build_queue(directory, None, ledger, repo_slug="o/r", gh=gh)

    assert [c.spec.id for c in candidates] == ["TE-1"]
    assert refusals == []


def test_the_overlap_refusal_exempts_every_branch_on_the_chosen_parents_chain(
    tmp_path, ledger
):
    """The overlap refusal exempts the branch of every spec a `depends_on`
    walk reaches from the candidate, through every entry and every link
    (b-1572e7). `TE-1` names a shallow parent first and a deep one second.
    The deep one's own chain reaches a further ancestor. All three open
    pull requests are exempt. A grandparent neither chain reaches still
    refuses on overlap. Driven in both modes, since the exemption itself
    does not depend on `stack`."""
    directory = _spec_dir(tmp_path)
    repo_id = _repo(ledger)
    _write_spec(
        directory,
        "a.md",
        id="TE-1",
        touches=["shallow.py", "deep.py", "anc.py", "ghost.py"],
        depends_on=["TE-40", "TE-41"],
    )
    _write_spec(directory, "shallow.md", id="TE-40", touches=["sh.py"])
    _write_spec(
        directory, "deep.md", id="TE-41", touches=["dp.py"], depends_on=["TE-42"]
    )
    _write_spec(directory, "anc.md", id="TE-42", touches=["an.py"])
    for name, path in (
        ("TE-40", "shallow.md"),
        ("TE-41", "deep.md"),
        ("TE-42", "anc.md"),
    ):
        _task_at(
            ledger,
            repo_id,
            spec_id=name,
            spec_sha=_sha(directory / path),
            state="READY_FOR_REVIEW",
        )
    gh = _fake_gh(
        [
            {
                "headRefName": "saffron/TE-40",
                "url": "https://example/pull/shallow",
                "files": [{"path": "shallow.py"}],
            },
            {
                "headRefName": "saffron/TE-41",
                "url": "https://example/pull/deep",
                "files": [{"path": "deep.py"}],
            },
            {
                "headRefName": "saffron/TE-42",
                "url": "https://example/pull/anc",
                "files": [{"path": "anc.py"}],
            },
            {
                "headRefName": "saffron/GHOST",
                "url": "https://example/pull/ghost",
                "files": [{"path": "ghost.py"}],
            },
        ]
    )

    for stack in (False, True):
        _candidates, refusals = build_queue(
            directory, repo_id, ledger, repo_slug="o/r", gh=gh, stack=stack
        )
        mine = next(r for r in refusals if r.path.name == "a.md")
        assert "touches overlaps" in mine.reason
        assert "ghost.py" in mine.reason
        assert "pull/ghost" in mine.reason
        assert "shallow.py" not in mine.reason
        assert "pull/shallow" not in mine.reason
        assert "deep.py" not in mine.reason
        assert "pull/deep" not in mine.reason
        assert "anc.py" not in mine.reason
        assert "pull/anc" not in mine.reason


# ------------------------------- refusal: overlap exempts a stack's own layers


def _refused_paths(refusals):
    return {r.path.name for r in refusals}


def _refused(directory, repo_id, ledger, **kwargs):
    """`build_queue`'s own refused paths alone. `**kwargs` passes through
    untyped, the way `_outcome` already does, so a `_BOTH_SCANS` spread
    is one call rather than one typed per key."""
    _candidates, refusals = build_queue(directory, repo_id, ledger, **kwargs)
    return _refused_paths(refusals)


def test_an_open_stacks_lower_layers_do_not_refuse_a_child_of_its_top(tmp_path, ledger):
    """When an open `depends_on` ancestor's newest waiting task is a
    layer, `build_queue` exempts more than its own branch (b-910cef). It
    also exempts every task recorded below that layer, on its own
    predecessor chain.

    A child of the top layer overlaps the layer one below it and the
    layer two below it. So does a grandchild that reaches the top layer
    through a plain open parent. Both are refused before the
    `stack_layers` rows exist, and admitted after, beside each one alone
    and beside all three, in both scans."""
    directory = _spec_dir(tmp_path)
    repo_id = _repo(ledger)
    batch_id = ledger.create_batch(budget_usd=10.0)

    pr1 = _pr("TE-1", "1" * 40, "https://example/pull/301")
    pr2 = _pr("TE-2", "2" * 40, "https://example/pull/302")
    pr3 = _pr("TE-3", "3" * 40, "https://example/pull/303")
    # `TE-3` is a direct `depends_on` target below, so the plain scan's
    # own admission needs it on disk, waiting at its current sha.
    _write_spec(directory, "te3.md", id="TE-3", touches=["te3.py"])
    te3_sha = _sha(directory / "te3.md")
    layer1 = _seed_stack_task(
        ledger, repo_id, batch_id, spec_id="TE-1", state="READY_FOR_REVIEW"
    )
    set_task_package(
        ledger,
        layer1,
        "READY_FOR_REVIEW",
        branch="saffron/TE-1",
        pushed_sha=pr1["sha"],
        pr_url=pr1["url"],
    )
    layer2 = _seed_stack_task(
        ledger, repo_id, batch_id, spec_id="TE-2", state="READY_FOR_REVIEW"
    )
    set_task_package(
        ledger,
        layer2,
        "READY_FOR_REVIEW",
        branch="saffron/TE-2",
        pushed_sha=pr2["sha"],
        pr_url=pr2["url"],
    )
    layer3 = _seed_stack_task(
        ledger,
        repo_id,
        batch_id,
        spec_id="TE-3",
        state="READY_FOR_REVIEW",
        spec_sha=te3_sha,
    )
    set_task_package(
        ledger,
        layer3,
        "READY_FOR_REVIEW",
        branch="saffron/TE-3",
        pushed_sha=pr3["sha"],
        pr_url=pr3["url"],
    )

    _write_spec(
        directory, "te20.md", id="TE-20", touches=["te20.py"], depends_on=["TE-3"]
    )
    _write_spec(
        directory, "te10.md", id="TE-10", touches=["shared.py"], depends_on=["TE-3"]
    )
    _write_spec(
        directory, "te11.md", id="TE-11", touches=["shared.py"], depends_on=["TE-20"]
    )
    te20_task = _task_at(
        ledger,
        repo_id,
        spec_id="TE-20",
        spec_sha=_sha(directory / "te20.md"),
        state="READY_FOR_REVIEW",
    )
    pr20 = _pr("TE-20", "4" * 40, "https://example/pull/320")
    set_task_package(
        ledger,
        te20_task,
        "READY_FOR_REVIEW",
        branch="saffron/TE-20",
        pushed_sha=pr20["sha"],
        pr_url=pr20["url"],
    )

    gh_below = _fake_gh(
        [_overlapping(pr1, ["shared.py"]), _overlapping(pr2, ["shared.py"])]
    )
    for kwargs in _BOTH_SCANS:
        refused = _refused(
            directory, repo_id, ledger, repo_slug="o/r", gh=gh_below, **kwargs
        )
        assert "te10.md" in refused
        assert "te11.md" in refused

    # Position 1's predecessor is `None`, so recording it first costs nothing.
    ledger.record_stack_layer(
        layer1, position=1, predecessor_task_id=None, generation=0
    )
    ledger.record_stack_layer(
        layer2, position=2, predecessor_task_id=layer1, generation=0
    )
    ledger.record_stack_layer(
        layer3, position=3, predecessor_task_id=layer2, generation=0
    )

    for gh_prs in (
        [_overlapping(pr1, ["shared.py"])],
        [_overlapping(pr2, ["shared.py"])],
        [
            _overlapping(pr1, ["shared.py"]),
            _overlapping(pr2, ["shared.py"]),
            _overlapping(pr3, ["shared.py"]),
        ],
    ):
        gh_after = _fake_gh(gh_prs)
        for kwargs in _BOTH_SCANS:
            refused = _refused(
                directory, repo_id, ledger, repo_slug="o/r", gh=gh_after, **kwargs
            )
            assert "te10.md" not in refused
            assert "te11.md" not in refused

    # The parent is edited, so its layer sits at an older `spec_sha`. Its own
    # open pull request refuses it, and the child is still admitted.
    _write_spec(directory, "te3.md", id="TE-3", touches=["te3.py", "te3b.py"])
    gh_edited = _fake_gh(
        [
            _overlapping(pr1, ["shared.py"]),
            _overlapping(pr2, ["shared.py"]),
            _overlapping(pr3, ["te3.py"]),
        ]
    )
    _candidates, refusals = build_queue(
        directory, repo_id, ledger, repo_slug="o/r", gh=gh_edited, stack=True
    )
    kinds = {r.path.name: r.kind for r in refusals}
    assert kinds.get("te3.md") == "open_pr_on_spec"
    assert "te10.md" not in kinds


def test_a_stack_base_in_an_earlier_batch_does_not_refuse_a_child_of_the_stack(
    tmp_path, ledger
):
    """The walk crosses from a stack batch's first layer into the batch its
    predecessor belongs to, as a stack base. The open pull request of that
    predecessor and of each layer below it in its own batch are exempt too
    (backlog item b-910cef). A third layer of the earlier batch sits
    above the stack base. It still refuses: the walk never looks above a
    predecessor. Two more stack bases are no layer at all: a plain cell
    task, and a missed task of a stack batch whose own one layer sits
    below no row."""
    directory = _spec_dir(tmp_path)
    repo_id = _repo(ledger)

    # The earlier batch: TE-1, TE-2, then TE-3 above the stack base TE-2.
    earlier = ledger.create_batch(budget_usd=10.0)
    pr1 = _pr("TE-1", "1" * 40, "https://example/pull/401")
    pr2 = _pr("TE-2", "2" * 40, "https://example/pull/402")
    pr3 = _pr("TE-3", "3" * 40, "https://example/pull/403")
    t1 = _seed_stack_task(
        ledger, repo_id, earlier, spec_id="TE-1", state="READY_FOR_REVIEW"
    )
    set_task_package(
        ledger,
        t1,
        "READY_FOR_REVIEW",
        branch="saffron/TE-1",
        pushed_sha=pr1["sha"],
        pr_url=pr1["url"],
    )
    ledger.record_stack_layer(t1, position=1, predecessor_task_id=None, generation=0)
    t2 = _seed_stack_task(
        ledger, repo_id, earlier, spec_id="TE-2", state="READY_FOR_REVIEW"
    )
    set_task_package(
        ledger,
        t2,
        "READY_FOR_REVIEW",
        branch="saffron/TE-2",
        pushed_sha=pr2["sha"],
        pr_url=pr2["url"],
    )
    ledger.record_stack_layer(t2, position=2, predecessor_task_id=t1, generation=0)
    t3 = _seed_stack_task(
        ledger, repo_id, earlier, spec_id="TE-3", state="READY_FOR_REVIEW"
    )
    set_task_package(
        ledger,
        t3,
        "READY_FOR_REVIEW",
        branch="saffron/TE-3",
        pushed_sha=pr3["sha"],
        pr_url=pr3["url"],
    )
    ledger.record_stack_layer(t3, position=3, predecessor_task_id=t2, generation=0)

    # The later three-layer batch, cut from TE-2, not TE-3, the earlier
    # batch's own later top.
    later = ledger.create_batch(budget_usd=10.0)
    pr5 = _pr("TE-5", "5" * 40, "https://example/pull/405")
    pr6 = _pr("TE-6", "6" * 40, "https://example/pull/406")
    pr7 = _pr("TE-7", "7" * 40, "https://example/pull/407")
    t5 = _seed_stack_task(
        ledger, repo_id, later, spec_id="TE-5", state="READY_FOR_REVIEW"
    )
    set_task_package(
        ledger,
        t5,
        "READY_FOR_REVIEW",
        branch="saffron/TE-5",
        pushed_sha=pr5["sha"],
        pr_url=pr5["url"],
    )
    t6 = _seed_stack_task(
        ledger, repo_id, later, spec_id="TE-6", state="READY_FOR_REVIEW"
    )
    set_task_package(
        ledger,
        t6,
        "READY_FOR_REVIEW",
        branch="saffron/TE-6",
        pushed_sha=pr6["sha"],
        pr_url=pr6["url"],
    )
    # `TE-7` is the direct `depends_on` target below, so the plain scan's
    # own admission needs it on disk too, at its task's own current sha.
    _write_spec(directory, "te7.md", id="TE-7", touches=["te7.py"])
    te7_sha = _sha(directory / "te7.md")
    t7 = _seed_stack_task(
        ledger,
        repo_id,
        later,
        spec_id="TE-7",
        state="READY_FOR_REVIEW",
        spec_sha=te7_sha,
    )
    set_task_package(
        ledger,
        t7,
        "READY_FOR_REVIEW",
        branch="saffron/TE-7",
        pushed_sha=pr7["sha"],
        pr_url=pr7["url"],
    )

    _write_spec(
        directory, "te50.md", id="TE-50", touches=["shared.py"], depends_on=["TE-7"]
    )

    gh_crossing = _fake_gh(
        [_overlapping(pr2, ["shared.py"]), _overlapping(pr3, ["shared.py"])]
    )
    for kwargs in _BOTH_SCANS:
        refused = _refused(
            directory, repo_id, ledger, repo_slug="o/r", gh=gh_crossing, **kwargs
        )
        assert "te50.md" in refused

    ledger.record_stack_layer(t5, position=1, predecessor_task_id=t2, generation=0)
    ledger.record_stack_layer(t6, position=2, predecessor_task_id=t5, generation=0)
    ledger.record_stack_layer(t7, position=3, predecessor_task_id=t6, generation=0)

    for gh_prs in (
        [_overlapping(pr1, ["shared.py"])],
        [_overlapping(pr2, ["shared.py"])],
        [_overlapping(pr1, ["shared.py"]), _overlapping(pr2, ["shared.py"])],
    ):
        gh_after = _fake_gh(gh_prs)
        for kwargs in _BOTH_SCANS:
            refused = _refused(
                directory, repo_id, ledger, repo_slug="o/r", gh=gh_after, **kwargs
            )
            assert "te50.md" not in refused

    # A review commit moves the stack base's push. The walk keys on the task.
    ledger.record_push(t2, "f" * 40)
    gh_moved = _fake_gh([_overlapping(pr1, ["shared.py"])])
    for kwargs in _BOTH_SCANS:
        refused = _refused(
            directory, repo_id, ledger, repo_slug="o/r", gh=gh_moved, **kwargs
        )
        assert "te50.md" not in refused

    # TE-3 sits above the stack base TE-2 in the earlier batch, so it is
    # never exempt.
    gh_above = _fake_gh([_overlapping(pr3, ["shared.py"])])
    for kwargs in _BOTH_SCANS:
        refused = _refused(
            directory, repo_id, ledger, repo_slug="o/r", gh=gh_above, **kwargs
        )
        assert "te50.md" in refused

    # A plain cell task, in no batch, as a stack base with no layer at all.
    # Its own directory: `stack=True` picks one external parent per order.
    directory2 = tmp_path / "specs2"
    directory2.mkdir()
    plain_sha = "8" * 40
    plain = _task_at(
        ledger,
        repo_id,
        spec_id="TE-80",
        spec_sha="plainsha" * 5,
        state="READY_FOR_REVIEW",
    )
    pr80 = _pr("TE-80", plain_sha, "https://example/pull/480")
    set_task_package(
        ledger,
        plain,
        "READY_FOR_REVIEW",
        branch="saffron/TE-80",
        pushed_sha=pr80["sha"],
        pr_url=pr80["url"],
    )
    third = ledger.create_batch(budget_usd=10.0)
    _write_spec(directory2, "te81.md", id="TE-81", touches=["te81.py"])
    te81_sha = _sha(directory2 / "te81.md")
    t81 = _seed_stack_task(
        ledger,
        repo_id,
        third,
        spec_id="TE-81",
        state="READY_FOR_REVIEW",
        spec_sha=te81_sha,
    )
    set_task_package(
        ledger,
        t81,
        "READY_FOR_REVIEW",
        branch="saffron/TE-81",
        pushed_sha="9" * 40,
        pr_url="https://example/pull/481",
    )
    _write_spec(
        directory2, "te82.md", id="TE-82", touches=["plain.py"], depends_on=["TE-81"]
    )
    gh_plain = _fake_gh([_overlapping(pr80, ["plain.py"])])
    for kwargs in _BOTH_SCANS:
        refused = _refused(
            directory2, repo_id, ledger, repo_slug="o/r", gh=gh_plain, **kwargs
        )
        assert "te82.md" in refused
    ledger.record_stack_layer(t81, position=1, predecessor_task_id=plain, generation=0)
    for kwargs in _BOTH_SCANS:
        refused = _refused(
            directory2, repo_id, ledger, repo_slug="o/r", gh=gh_plain, **kwargs
        )
        assert "te82.md" not in refused

    # A missed task of a stack batch whose own one layer sits below no
    # row, in its own directory for the same reason as above.
    directory3 = tmp_path / "specs3"
    directory3.mkdir()
    fourth = ledger.create_batch(budget_usd=10.0)
    t90 = _seed_stack_task(
        ledger, repo_id, fourth, spec_id="TE-90", state="READY_FOR_REVIEW"
    )
    pr90 = _pr("TE-90", "a" * 40, "https://example/pull/490")
    set_task_package(
        ledger,
        t90,
        "READY_FOR_REVIEW",
        branch="saffron/TE-90",
        pushed_sha=pr90["sha"],
        pr_url=pr90["url"],
    )
    ledger.record_stack_layer(t90, position=1, predecessor_task_id=None, generation=0)
    t91 = _seed_stack_task(
        ledger, repo_id, fourth, spec_id="TE-91", state="READY_FOR_REVIEW"
    )
    pr91 = _pr("TE-91", "b" * 40, "https://example/pull/491")
    set_task_package(
        ledger,
        t91,
        "READY_FOR_REVIEW",
        branch="saffron/TE-91",
        pushed_sha=pr91["sha"],
        pr_url=pr91["url"],
    )
    fifth = ledger.create_batch(budget_usd=10.0)
    _write_spec(directory3, "te92.md", id="TE-92", touches=["te92.py"])
    te92_sha = _sha(directory3 / "te92.md")
    t92 = _seed_stack_task(
        ledger,
        repo_id,
        fifth,
        spec_id="TE-92",
        state="READY_FOR_REVIEW",
        spec_sha=te92_sha,
    )
    set_task_package(
        ledger,
        t92,
        "READY_FOR_REVIEW",
        branch="saffron/TE-92",
        pushed_sha="c" * 40,
        pr_url="https://example/pull/492",
    )
    _write_spec(
        directory3, "te93.md", id="TE-93", touches=["missed.py"], depends_on=["TE-92"]
    )

    gh_missed = _fake_gh([_overlapping(pr91, ["missed.py"])])
    for kwargs in _BOTH_SCANS:
        refused = _refused(
            directory3, repo_id, ledger, repo_slug="o/r", gh=gh_missed, **kwargs
        )
        assert "te93.md" in refused
    ledger.record_stack_layer(t92, position=1, predecessor_task_id=t91, generation=0)
    for kwargs in _BOTH_SCANS:
        refused = _refused(
            directory3, repo_id, ledger, repo_slug="o/r", gh=gh_missed, **kwargs
        )
        assert "te93.md" not in refused
    # Beside the missed one, that batch's own layer still refuses.
    gh_missed_layer = _fake_gh([_overlapping(pr90, ["missed.py"])])
    for kwargs in _BOTH_SCANS:
        refused = _refused(
            directory3, repo_id, ledger, repo_slug="o/r", gh=gh_missed_layer, **kwargs
        )
        assert "te93.md" in refused


def test_an_open_stack_still_refuses_a_pull_request_off_its_childs_chain(
    tmp_path, ledger
):
    """Every other open pull request still refuses on overlap
    (backlog item b-910cef). A parent whose newest waiting task is the
    third of four layers exempts only the two layers below it.

    Everything else still refuses: the layer above it, an older waiting
    task's own lower layer, an unrelated layer, and a pull request no
    task owns. A spec with no `depends_on` refuses too, and so does a
    child of a parent that missed in the same batch."""
    directory = _spec_dir(tmp_path)
    repo_id = _repo(ledger)

    # `te63.md`'s own direct `depends_on` target: the plain scan's own
    # admission needs it on disk, at the task waiting at that sha.
    _write_spec(directory, "te60.md", id="TE-60", touches=["te60.py"])
    te60_sha = _sha(directory / "te60.md")

    # The older waiting task's own batch, with a layer below it.
    older_batch = ledger.create_batch(budget_usd=10.0)
    pr70 = _pr("TE-70", "1" * 40, "https://example/pull/570")
    t70 = _seed_stack_task(
        ledger, repo_id, older_batch, spec_id="TE-70", state="READY_FOR_REVIEW"
    )
    set_task_package(
        ledger,
        t70,
        "READY_FOR_REVIEW",
        branch="saffron/TE-70",
        pushed_sha=pr70["sha"],
        pr_url=pr70["url"],
    )
    ledger.record_stack_layer(t70, position=1, predecessor_task_id=None, generation=0)
    older = _seed_stack_task(
        ledger,
        repo_id,
        older_batch,
        spec_id="TE-60",
        state="READY_FOR_REVIEW",
        spec_sha="o" * 40,
    )
    pr_older = _pr("TE-60", "2" * 40, "https://example/pull/571")
    set_task_package(
        ledger,
        older,
        "READY_FOR_REVIEW",
        branch="saffron/TE-60",
        pushed_sha=pr_older["sha"],
        pr_url=pr_older["url"],
    )
    ledger.record_stack_layer(older, position=2, predecessor_task_id=t70, generation=0)

    # The parent's own batch: TE-61, TE-62, the parent itself (newest
    # waiting, position 3), then TE-64 above it.
    batch_x = ledger.create_batch(budget_usd=10.0)
    pr61 = _pr("TE-61", "3" * 40, "https://example/pull/572")
    pr62 = _pr("TE-62", "4" * 40, "https://example/pull/573")
    pr_newest = _pr("TE-60", "5" * 40, "https://example/pull/574")
    pr64 = _pr("TE-64", "6" * 40, "https://example/pull/575")
    t61 = _seed_stack_task(
        ledger, repo_id, batch_x, spec_id="TE-61", state="READY_FOR_REVIEW"
    )
    set_task_package(
        ledger,
        t61,
        "READY_FOR_REVIEW",
        branch="saffron/TE-61",
        pushed_sha=pr61["sha"],
        pr_url=pr61["url"],
    )
    ledger.record_stack_layer(t61, position=1, predecessor_task_id=None, generation=0)
    t62 = _seed_stack_task(
        ledger, repo_id, batch_x, spec_id="TE-62", state="READY_FOR_REVIEW"
    )
    set_task_package(
        ledger,
        t62,
        "READY_FOR_REVIEW",
        branch="saffron/TE-62",
        pushed_sha=pr62["sha"],
        pr_url=pr62["url"],
    )
    ledger.record_stack_layer(t62, position=2, predecessor_task_id=t61, generation=0)
    newest = _seed_stack_task(
        ledger,
        repo_id,
        batch_x,
        spec_id="TE-60",
        state="READY_FOR_REVIEW",
        spec_sha=te60_sha,
    )
    set_task_package(
        ledger,
        newest,
        "READY_FOR_REVIEW",
        branch="saffron/TE-60",
        pushed_sha=pr_newest["sha"],
        pr_url=pr_newest["url"],
    )
    ledger.record_stack_layer(newest, position=3, predecessor_task_id=t62, generation=0)
    t64 = _seed_stack_task(
        ledger, repo_id, batch_x, spec_id="TE-64", state="READY_FOR_REVIEW"
    )
    set_task_package(
        ledger,
        t64,
        "READY_FOR_REVIEW",
        branch="saffron/TE-64",
        pushed_sha=pr64["sha"],
        pr_url=pr64["url"],
    )
    ledger.record_stack_layer(t64, position=4, predecessor_task_id=newest, generation=0)

    # A newer `ORPHANED` task of the parent sits above both waiting ones.
    _task_at(ledger, repo_id, spec_id="TE-60", spec_sha="z" * 40, state="ORPHANED")

    # An unrelated batch, with its own unrelated layer.
    batch_z = ledger.create_batch(budget_usd=10.0)
    pr_unrelated = _pr("TE-99", "7" * 40, "https://example/pull/599")
    t99 = _seed_stack_task(
        ledger, repo_id, batch_z, spec_id="TE-99", state="READY_FOR_REVIEW"
    )
    set_task_package(
        ledger,
        t99,
        "READY_FOR_REVIEW",
        branch="saffron/TE-99",
        pushed_sha=pr_unrelated["sha"],
        pr_url=pr_unrelated["url"],
    )
    ledger.record_stack_layer(t99, position=1, predecessor_task_id=None, generation=0)

    # A pull request no task owns.
    pr_unowned = {
        "headRefName": "saffron/NOBODY",
        "url": "https://example/pull/598",
        "files": [],
    }

    _write_spec(
        directory, "te63.md", id="TE-63", touches=["shared.py"], depends_on=["TE-60"]
    )
    # Sorts after te63.md, so the chains the scan read are already cached.
    _write_spec(directory, "zz-other.md", id="TE-67", touches=["shared.py"])

    for name, pr in (
        ("te64 (above the parent)", pr64),
        ("older task's lower layer", pr70),
        ("unrelated batch's layer", pr_unrelated),
        ("owned by nobody", pr_unowned),
    ):
        gh = _fake_gh([_overlapping(pr, ["shared.py"])])
        for kwargs in _BOTH_SCANS:
            refused = _refused(
                directory, repo_id, ledger, repo_slug="o/r", gh=gh, **kwargs
            )
            assert "te63.md" in refused, name

    # The two below the parent's own layer are legitimately exempt.
    gh_below = _fake_gh(
        [_overlapping(pr61, ["shared.py"]), _overlapping(pr62, ["shared.py"])]
    )
    for kwargs in _BOTH_SCANS:
        refused = _refused(
            directory, repo_id, ledger, repo_slug="o/r", gh=gh_below, **kwargs
        )
        assert "te63.md" not in refused

    # A spec with no `depends_on` still refuses on the bottom layer's PR.
    gh_bottom = _fake_gh([_overlapping(pr61, ["shared.py"])])
    for stack in (False, True):
        _candidates, refusals = build_queue(
            directory, repo_id, ledger, repo_slug="o/r", gh=gh_bottom, stack=stack
        )
        by_name = {r.path.name: r for r in refusals}
        assert "zz-other.md" in by_name
        other = by_name["zz-other.md"]
        assert other.kind == "open_pr_overlap"
        assert pr61["url"] in other.reason

    # A child of a parent that missed in the same batch, in its own
    # directory, away from `TE-60`'s own second external dependency.
    directory_b = tmp_path / "specs_b"
    directory_b.mkdir()
    _write_spec(directory_b, "te65.md", id="TE-65", touches=["te65.py"])
    te65_sha = _sha(directory_b / "te65.md")
    missed_parent = _seed_stack_task(
        ledger,
        repo_id,
        batch_x,
        spec_id="TE-65",
        state="READY_FOR_REVIEW",
        spec_sha=te65_sha,
    )
    set_task_package(
        ledger,
        missed_parent,
        "READY_FOR_REVIEW",
        branch="saffron/TE-65",
        pushed_sha="8" * 40,
        pr_url="https://example/pull/576",
    )
    _write_spec(
        directory_b, "te66.md", id="TE-66", touches=["shared.py"], depends_on=["TE-65"]
    )
    gh_same_batch = _fake_gh([_overlapping(pr61, ["shared.py"])])
    for kwargs in _BOTH_SCANS:
        refused = _refused(
            directory_b, repo_id, ledger, repo_slug="o/r", gh=gh_same_batch, **kwargs
        )
        assert "te66.md" in refused


# ------------------------------------------- refusal: acceptance criteria path


def test_a_wrapped_criterion_naming_a_path_outside_touches_refuses(tmp_path, ledger):
    """Built on today's `spec.acceptance_criteria` — the fixture is `SA-0016`'s
    own third criterion, wrapped across two continuation lines, the same one
    `test_intake.py` uses for the truncation fix this refusal depends on. A
    fixture whose criterion is a single line would prove nothing about the
    bug `SA-0014` fixed, and this refusal would pass `SA-0005`-shaped input
    clean if it were still truncating.

    The fixture declares no `forbidden`, which is the whole difference between
    it and the real `SA-0016` it is copied from — see the next test."""
    directory = _spec_dir(tmp_path)
    _write_spec(
        directory,
        "a.md",
        id="TE-1",
        touches=["saffron/scheduler.py"],
        body=(
            "## Acceptance criteria\n"
            "- [ ] The two refusals needing GitHub take an injected runner in the\n"
            "      `GhRunner` shape `saffron/phases/package.py` already uses, and every\n"
            "      test in `tests/test_scheduler.py` runs with no network and no cell\n"
        ),
    )

    candidates, refusals = build_queue(directory, None, ledger)

    assert candidates == []
    assert len(refusals) == 1
    assert "saffron/phases/package.py" in refusals[0].reason


def test_a_criterion_citing_a_path_the_spec_forbids_itself_is_not_refused(
    tmp_path, ledger
):
    """`SA-0016` itself, frontmatter and all. Its third criterion names
    `saffron/phases/package.py` for the `GhRunner` shape to copy, and its own
    `forbidden` covers that directory — the spec's Notes say the file is "read
    for its signature only". Refusing it costs a night in which nothing ran;
    a spec that really does need a forbidden path is caught in the cell by
    `scope` on its first commit, for one attempt."""
    directory = _spec_dir(tmp_path)
    _write_spec(
        directory,
        "a.md",
        id="TE-1",
        touches=["saffron/scheduler.py", "tests/test_scheduler.py"],
        forbidden=["saffron/phases/**", "docs/**"],
        body=(
            "## Acceptance criteria\n"
            "- [ ] The two refusals needing GitHub take an injected runner in the\n"
            "      `GhRunner` shape `saffron/phases/package.py` already uses, and every\n"
            "      test in `tests/test_scheduler.py` runs with no network and no cell\n"
        ),
    )

    candidates, refusals = build_queue(directory, None, ledger)

    assert refusals == []
    assert [c.spec.id for c in candidates] == ["TE-1"]


def test_a_criterion_citing_a_path_with_a_line_number_is_not_refused(tmp_path, ledger):
    """This repo cites files as `path.py:123` throughout its prose. Because
    `scope.matches` compares whole strings, an unstripped citation never
    matches the `touches` entry that in fact covers it — refusing a spec for
    naming a file it is about to edit."""
    directory = _spec_dir(tmp_path)
    _write_spec(
        directory,
        "a.md",
        id="TE-1",
        touches=["saffron/scheduler.py"],
        body=(
            "## Acceptance criteria\n"
            "- [ ] the fold at `saffron/scheduler.py:98` reads every row, and\n"
            "      `saffron/scheduler.py:114-120` keeps the tie-break stable\n"
        ),
    )

    candidates, refusals = build_queue(directory, None, ledger)

    assert refusals == []
    assert [c.spec.id for c in candidates] == ["TE-1"]


def test_a_criterion_naming_a_glob_is_not_refused(tmp_path, ledger):
    """`SA-0011`'s shape: its criteria name `tests/fixtures/*.md` in the course
    of saying the fixture is *not* a file. A pattern is not a concrete path,
    and `scope.matches` takes one on the left — so there is nothing here it
    could answer."""
    directory = _spec_dir(tmp_path)
    _write_spec(
        directory,
        "a.md",
        id="TE-1",
        touches=["tests/test_criteria.py"],
        body=(
            "## Acceptance criteria\n"
            "- [ ] the fixture is a string literal in the test module, not a file:\n"
            "      a new `tests/fixtures/*.md` falls outside `touches` and `scope`\n"
            "      fails the diff that adds it\n"
        ),
    )

    candidates, refusals = build_queue(directory, None, ledger)

    assert refusals == []
    assert [c.spec.id for c in candidates] == ["TE-1"]


def test_a_wrapped_criterion_whose_paths_are_all_in_touches_is_not_refused(
    tmp_path, ledger
):
    directory = _spec_dir(tmp_path)
    _write_spec(
        directory,
        "a.md",
        id="TE-1",
        touches=[
            "saffron/scheduler.py",
            "saffron/phases/package.py",
            "tests/test_scheduler.py",
        ],
        body=(
            "## Acceptance criteria\n"
            "- [ ] The two refusals needing GitHub take an injected runner in the\n"
            "      `GhRunner` shape `saffron/phases/package.py` already uses, and every\n"
            "      test in `tests/test_scheduler.py` runs with no network and no cell\n"
        ),
    )

    candidates, refusals = build_queue(directory, None, ledger)

    assert [c.spec.id for c in candidates] == ["TE-1"]
    assert refusals == []


def test_criterion_path_check_is_skipped_when_touches_is_empty(tmp_path, ledger):
    """The documented shape for a bug awaiting DIAGNOSE (§5.2): every
    criterion names a path outside an empty list, so the unguarded form would
    refuse the entire bug class before DIAGNOSE could ever populate `touches`."""
    directory = _spec_dir(tmp_path)
    _write_spec(
        directory,
        "a.md",
        id="TE-1",
        type="bug",
        body="## Acceptance criteria\n- [ ] fixes `saffron/cli.py` for real\n",
    )

    candidates, refusals = build_queue(directory, None, ledger)

    assert [c.spec.id for c in candidates] == ["TE-1"]
    assert refusals == []


def test_criterion_path_matching_is_exact_not_a_directory_insensitive_suffix(
    tmp_path, ledger
):
    """`scope.matches("intake.py", "saffron/intake.py")` is `False` — the same
    directory-sensitivity holds for a shortened multi-segment path. A gate
    that quietly resolved a criterion's path token against `touches` by
    suffix would treat `gates/core/scope.py` as declared here, because
    `saffron/gates/core/scope.py` ends with it; `scope.matches` requires the
    whole string, so it does not, and this must still refuse."""
    directory = _spec_dir(tmp_path)
    _write_spec(
        directory,
        "a.md",
        id="TE-1",
        touches=["saffron/gates/core/scope.py"],
        body="## Acceptance criteria\n- [ ] fixes `gates/core/scope.py` for real\n",
    )

    candidates, refusals = build_queue(directory, None, ledger)

    assert candidates == []
    assert len(refusals) == 1
    assert "gates/core/scope.py" in refusals[0].reason


# ---------------------------------------------- refusal: retirement markers


def _spec_at(tmp_path, name, **kwargs):
    """A real `Spec`, parsed the way `build_queue` parses one — `_write_spec`
    writes the frontmatter, `load_spec` reads it back — so `retirement_refusal`
    is tested against the same object `_refuse` actually receives, not a
    `SimpleNamespace` standing in for one (backlog item 21's own
    lesson)."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, name, **kwargs)
    spec, _sha = load_spec(directory / name)
    return spec


def test_a_marker_inside_touches_is_not_refused(tmp_path):
    spec = _spec_at(tmp_path, "a.md", id="TE-9", touches=["saffron/x.py"])

    assert retirement_refusal(spec, [("saffron/x.py", "TE-9")]) is None


def test_reachability_is_scope_matches_and_not_string_equality(tmp_path):
    """Criterion 4: "declared" means one thing in every gate. Every other
    marker test uses a literal path equal to a literal pattern, so nothing
    there can tell `scope.matches` from `==` — measured, both substitutions
    passed all 163 tests. A glob and a nested path can.

    The argument order is load-bearing too: `matches(path, pattern)`, not the
    reverse. Swapped, `saffron/**` is asked whether it matches the pattern
    `saffron/deep/x.py`, which it does not."""
    spec = _spec_at(tmp_path, "a.md", id="TE-9", touches=["saffron/**"])

    assert retirement_refusal(spec, [("saffron/deep/x.py", "TE-9")]) is None


def test_a_forbidden_glob_reaches_a_nested_marker_too(tmp_path):
    """The same rule on the `forbidden` half, which has its own call to
    `matches` and so its own way to drift into equality."""
    spec = _spec_at(
        tmp_path, "a.md", id="TE-9", touches=["src/**"], forbidden=["docs/**"]
    )

    reason = retirement_refusal(spec, [("docs/README.md", "TE-9")])

    assert reason is not None
    assert "forbidden" in reason


def test_a_marker_outside_touches_refuses_and_names_the_file_and_touches(
    tmp_path,
):
    """`SA-0026`'s own measured defect: a guard says `TE-9` will retire it,
    sitting in a file `TE-9`'s `touches` does not cover."""
    spec = _spec_at(tmp_path, "a.md", id="TE-9", touches=["saffron/x.py"])

    reason = retirement_refusal(spec, [("tests/test_package.py", "TE-9")])

    assert reason is not None
    assert "tests/test_package.py" in reason
    assert "saffron/x.py" in reason


def test_a_marker_in_the_specs_own_forbidden_list_refuses_differently(tmp_path):
    """A spec that may not touch the file at all cannot retire the guard
    either — a different mistake from `touches` merely not reaching it, and
    the acceptance criteria ask for it to read differently so an operator
    fixes the right thing."""
    spec = _spec_at(
        tmp_path,
        "a.md",
        id="TE-9",
        touches=["saffron/x.py"],
        forbidden=["saffron/phases/package.py"],
    )

    reason = retirement_refusal(spec, [("saffron/phases/package.py", "TE-9")])

    assert reason is not None
    assert "saffron/phases/package.py" in reason
    assert "forbidden" in reason
    assert reason != retirement_refusal(spec, [("tests/test_package.py", "TE-9")])


def test_a_marker_naming_a_different_spec_is_not_this_candidates_problem(
    tmp_path,
):
    spec = _spec_at(tmp_path, "a.md", id="TE-9", touches=["saffron/x.py"])

    assert retirement_refusal(spec, [("tests/test_package.py", "TE-10")]) is None


def test_a_bug_spec_with_no_touches_yet_is_not_refused_by_its_own_marker(tmp_path):
    """Empty `touches` is a bug awaiting DIAGNOSE (§5.2) — the one phase that
    could ever populate it must not be refused out from under itself."""
    spec = _spec_at(tmp_path, "a.md", id="TE-9", type="bug")
    assert spec.touches == []

    assert retirement_refusal(spec, [("saffron/x.py", "TE-9")]) is None


def test_a_bug_specs_forbidden_marker_still_refuses_despite_empty_touches(
    tmp_path,
):
    """`forbidden` is not deferred alongside `touches` — a permanent fact
    DIAGNOSE cannot change."""
    spec = _spec_at(
        tmp_path, "a.md", id="TE-9", type="bug", forbidden=["saffron/phases/package.py"]
    )

    reason = retirement_refusal(spec, [("saffron/phases/package.py", "TE-9")])

    assert reason is not None
    assert "forbidden" in reason


def test_build_queue_still_admits_a_bug_spec_with_no_touches_despite_its_marker(
    tmp_path, ledger
):
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-9", type="bug")

    candidates, refusals = build_queue(
        directory, None, ledger, markers=[("saffron/x.py", "TE-9")]
    )

    assert [c.spec.id for c in candidates] == ["TE-9"]
    assert refusals == []


def test_a_marker_naming_an_unknown_spec_id_gets_its_own_dangling_line(
    tmp_path, ledger
):
    """`SA-0024`'s `done/` rule, applied to a marker instead of a
    `depends_on`: not silence, and not `TE-9`'s own refusal either — it has
    nothing to do with the dangling marker and is still queued."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-9", touches=["saffron/x.py"])

    candidates, refusals = build_queue(
        directory,
        None,
        ledger,
        markers=[("saffron/ghost.py", "TE-404")],
    )

    assert [c.spec.id for c in candidates] == ["TE-9"]
    assert len(refusals) == 1
    assert "saffron/ghost.py" in refusals[0].reason
    assert "TE-404" in refusals[0].reason
    assert refusals[0].path == Path("saffron/ghost.py")


def test_a_dangling_line_says_so_when_a_spec_file_could_not_be_read(tmp_path, ledger):
    """`known_ids` is built from the spec files that parsed, so an id declared
    only by one that did not reads as declared by nothing. Calling that
    dangling asserts something this scan never read — the same case
    `_dependency_refusal` qualifies rather than asserting past (§4.2.1)."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-9", touches=["saffron/x.py"])
    (directory / "b.md").write_text("no frontmatter here\n")

    _candidates, refusals = build_queue(
        directory,
        None,
        ledger,
        markers=[("saffron/ghost.py", "TE-404")],
    )

    dangling = next(r.reason for r in refusals if r.path.name == "ghost.py")
    assert "a dangling reference" in dangling
    assert "1 spec file here did not parse" in dangling


def test_a_dangling_line_is_unqualified_when_every_spec_file_parsed(tmp_path, ledger):
    """The other half: with nothing unread, the line must not hedge. A
    qualifier that is always present tells an operator nothing about which
    scan actually had a blind spot."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-9", touches=["saffron/x.py"])

    _candidates, refusals = build_queue(
        directory,
        None,
        ledger,
        markers=[("saffron/ghost.py", "TE-404")],
    )

    dangling = next(r.reason for r in refusals if r.path.name == "ghost.py")
    assert "did not parse" not in dangling


def test_a_marker_naming_a_retired_spec_is_not_dangling(tmp_path, ledger):
    """`specs/done/` declares an id exactly the way a live spec file does
    (`_retired_ids`) — a marker naming a retired spec is a real reference,
    not a dangling one."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-9", touches=["saffron/x.py"])
    done = directory / "done"
    done.mkdir()
    _write_spec(done, "TE-8.md", id="TE-8")

    candidates, refusals = build_queue(
        directory,
        None,
        ledger,
        markers=[("saffron/x.py", "TE-8")],
    )

    assert [c.spec.id for c in candidates] == ["TE-9"]
    assert refusals == []


# --------------------------------------------- refusal: touches vs protected


def test_a_touches_entry_matching_a_protected_literal_path_is_refused(tmp_path, ledger):
    """`SA-0021`'s own shape: `DESIGN.md` declared in `touches` is exactly
    the collision that cost a cell, a turn and $0.82 before it reached
    `validate_plan` (backlog item 28)."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["DESIGN.md", "saffron/x.py"])

    candidates, refusals = build_queue(
        directory,
        None,
        ledger,
        protected=["DESIGN.md", "CONTEXT.md", ".saffron/**", "uv.lock"],
    )

    assert candidates == []
    assert len(refusals) == 1
    reason = refusals[0].reason
    assert "DESIGN.md" in reason
    assert "protected" in reason
    assert "forbidden" in reason


def test_protected_matching_uses_the_glob_matcher_not_a_string_compare(
    tmp_path, ledger
):
    """Same mistake `SA-0016`'s fifth refusal already records
    (`_path_tokens`'s own docstring): a nested path string-compares to no
    match against a `**` pattern that plainly covers it. `docs/nested/x.md`
    never appears verbatim in `touches` — only `docs/**` does."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["docs/**"])

    candidates, refusals = build_queue(
        directory, None, ledger, protected=["docs/nested/x.md"]
    )

    assert candidates == []
    assert "docs/nested/x.md" in refusals[0].reason


def test_a_glob_protected_entry_is_not_decided_here(tmp_path, ledger):
    """`.saffron/**` is this repo's own fourth `protected` entry, and the one
    that is not literal (backlog item 28, `SA-0023`'s own criteria).
    Deciding whether it can ever intersect a `touches` glob needs the file
    list at `base_sha`, which the scan does not have — `protected_touch_
    refusal`'s own `ponytail:` — so this is left to `validate_plan`'s
    backstop once a plan reaches a concrete file, not refused here."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=[".saffron/gates/lint"])

    candidates, refusals = build_queue(
        directory, None, ledger, protected=[".saffron/**"]
    )

    assert [c.spec.id for c in candidates] == ["TE-1"]
    assert refusals == []


def test_the_glob_guard_is_what_stops_a_false_refusal(tmp_path, ledger):
    """The ceiling test above holds with or without the guard — `matches`
    says False either way — so it does not witness the guard. This pair
    does: without it, `matches("docs/*", "docs/**")` is True and a spec whose
    `touches` cannot be shown to reach anything protected is refused for the
    night. §4.2.1: a false refusal costs a whole spec overnight with nothing
    to notice until morning."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["docs/**"])

    candidates, refusals = build_queue(directory, None, ledger, protected=["docs/*"])

    assert [c.spec.id for c in candidates] == ["TE-1"]
    assert refusals == []


def test_a_path_the_specs_own_forbidden_bars_is_not_a_collision(tmp_path, ledger):
    """`validate_plan` rejects on `forbidden` before it ever consults
    `protected`, so a spec that has denied itself the path cannot reach it
    whatever `touches` covers. Refusing here would cost a night for a
    collision that cannot happen — which is why `_unmatched_criterion_path`
    exempts the same list."""
    directory = _spec_dir(tmp_path)
    # `docs/**` rather than a leading-`*` pattern: `_write_spec` emits touches
    # unquoted and YAML reads a leading `*` as an alias.
    _write_spec(
        directory, "a.md", id="TE-1", touches=["docs/**"], forbidden=["docs/DESIGN.md"]
    )
    _write_spec(directory, "b.md", id="TE-2", touches=["docs/**"])

    candidates, refusals = build_queue(
        directory, None, ledger, protected=["docs/DESIGN.md"]
    )

    assert [c.spec.id for c in candidates] == ["TE-1"]
    reason = next(r.reason for r in refusals if r.path.name == "b.md")
    # And the one that is refused is told what actually matched: a pattern
    # covering the path, not `touches` naming it.
    assert "covers 'docs/DESIGN.md'" in reason
    assert "touches names" not in reason


def test_a_spec_that_forbids_the_very_path_it_touches_is_still_refused(
    tmp_path, ledger
):
    """The exemption is for a broad `touches` narrowed by a specific
    `forbidden`. Naming the same path in both is a spec contradicting itself,
    and that is worth a line in the morning queue rather than a silent
    admission — the one route by which a protected path could otherwise reach
    a cell's `touches` unremarked."""
    directory = _spec_dir(tmp_path)
    _write_spec(
        directory,
        "a.md",
        id="TE-1",
        touches=["docs/DESIGN.md"],
        forbidden=["docs/DESIGN.md"],
    )

    candidates, refusals = build_queue(
        directory, None, ledger, protected=["docs/DESIGN.md"]
    )

    assert candidates == []
    assert "touches names 'docs/DESIGN.md'" in refusals[0].reason


def test_no_protected_declared_changes_nothing(tmp_path, ledger):
    """`protected`'s default is `()`, so every caller before `SA-0023`
    (every existing test in this file included) gets exactly the queue it
    already had."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["DESIGN.md"])

    candidates, refusals = build_queue(directory, None, ledger)

    assert [c.spec.id for c in candidates] == ["TE-1"]
    assert refusals == []


def test_a_touches_entry_under_claude_is_refused_in_every_spelling(tmp_path, ledger):
    """`SA-0279`'s own witness (backlog item b-e471bd): the cell agent's
    file tools refuse a write under `.claude` whatever `protected` holds,
    so this is decided with no `protected` list at all. Each spelling below
    is its own spec, beside `src/**`, so one false admission cannot hide
    behind another spec's refusal. A leading `*` is quoted. `_write_spec`
    emits `touches` unquoted, and YAML reads a bare leading `*` as an
    alias."""
    directory = _spec_dir(tmp_path)
    refused_spellings = {
        "RT-1": ".claude/skills/run-saffron-spec-loop/driver.py",
        "RT-2": ".claude/agents/*.md",
        "RT-3": ".claude/**",
        "RT-4": "./.claude/settings.json",
        "RT-5": "'**/.claude/**'",
        "RT-6": "sub/.claude/skills/x.md",
        "RT-7": ".claude",
    }
    for spec_id, entry in refused_spellings.items():
        _write_spec(directory, f"{spec_id}.md", id=spec_id, touches=[entry, "src/**"])
    admitted_spellings = {
        "RT-8": ".claudeignore",
        "RT-9": ".claude-plugin/plugin.json",
        "RT-10": "docs/claude/notes.md",
        "RT-11": ".claud?/x.md",
        "RT-12": "'**/*.py'",
        "RT-13": "'**'",
        "RT-15": "x.claude/y.md",
    }
    for spec_id, entry in admitted_spellings.items():
        _write_spec(directory, f"{spec_id}.md", id=spec_id, touches=[entry, "src/**"])
    _write_spec(
        directory,
        "RT-14.md",
        id="RT-14",
        touches=[".claude/skills/x/SKILL.md", "src/**"],
        forbidden=[".claude/**"],
    )

    candidates, refusals = build_queue(directory, None, ledger)

    assert {c.spec.id for c in candidates} == set(admitted_spellings)
    refused_by_id = {}
    for refusal in refusals:
        spec = load_spec(refusal.path)[0]
        refused_by_id[spec.id] = refusal.reason
        assert refusal.kind == "protected_touch"
    assert set(refused_by_id) == set(refused_spellings) | {"RT-14"}
    for spec_id, entry in refused_spellings.items():
        reason = refused_by_id[spec_id]
        assert repr(entry.strip("'")) in reason
        assert "b-e471bd" in reason
        assert "lands by hand" in reason
    reason = refused_by_id["RT-14"]
    assert repr(".claude/skills/x/SKILL.md") in reason


# ------------------------------------------------------- refusal: depends_on


def test_a_depends_on_refuses_when_the_scan_has_no_ledger_to_look_it_up_in(
    tmp_path, ledger
):
    """Was `test_a_non_empty_depends_on_refuses`, which named the old rule:
    any `depends_on` refused, unlooked-up. It still refuses here, but for a
    read reason — with no `repo_id` there are no rows, so nothing says the
    parent merged."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"], depends_on=["TE-0"])

    candidates, refusals = build_queue(directory, None, ledger)

    assert candidates == []
    assert len(refusals) == 1
    assert "TE-0" in refusals[0].reason
    assert "no task" in refusals[0].reason


def test_a_dependency_that_merged_is_a_candidate(tmp_path, ledger):
    """§4.2's rule, narrowed to what needs no stacking: a merged parent is in
    the default branch the child is cut from."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"], depends_on=["TE-0"])
    _write_spec(directory, "b.md", id="TE-0", touches=["b.py"])
    repo_id = _repo(ledger)
    _task_at(
        ledger,
        repo_id,
        spec_id="TE-0",
        spec_sha=_sha(directory / "b.md"),
        state="MERGED",
    )

    candidates, refusals = build_queue(directory, repo_id, ledger)

    assert "TE-1" in [c.spec.id for c in candidates]
    assert [r for r in refusals if "TE-1" in str(r.path)] == []


def test_a_merged_parent_satisfies_whatever_sha_it_ran_at(tmp_path, ledger):
    """Merging is permanent and sha-independent — the parent's code is in the
    default branch however its spec text has moved since."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"], depends_on=["TE-0"])
    _write_spec(directory, "b.md", id="TE-0", touches=["b.py"])
    repo_id = _repo(ledger)
    _task_at(ledger, repo_id, spec_id="TE-0", spec_sha="0" * 64, state="MERGED")

    candidates, _ = build_queue(directory, repo_id, ledger)

    assert "TE-1" in [c.spec.id for c in candidates]


@pytest.mark.parametrize("state", ["READY_FOR_REVIEW", "APPROVED", "MERGE_TRAIN"])
def test_a_parent_waiting_to_merge_is_admitted_for_stacking(tmp_path, ledger, state):
    """Renamed with the widening: the old name asserted the opposite of what
    this now proves, and `census`'s remove-plus-add is a cheaper price than a
    name that lies to the next reader — a rename landed on the default branch
    is in the next cell's baseline before it ever runs. §4.2's own rule admits
    these, and now the code does too. A dependent
    branches off the parent's branch instead of `base_sha`
    (`task._resolve_stacked_on`), so the gate that used to refuse them with
    "stacking is SA-0022" — a sentence describing machinery that did not
    exist yet — has nothing left to refuse."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"], depends_on=["TE-0"])
    _write_spec(directory, "b.md", id="TE-0", touches=["b.py"])
    repo_id = _repo(ledger)
    _task_at(
        ledger, repo_id, spec_id="TE-0", spec_sha=_sha(directory / "b.md"), state=state
    )

    candidates, refusals = build_queue(directory, repo_id, ledger)

    assert "TE-1" in [c.spec.id for c in candidates]
    assert [r for r in refusals if r.path.name == "a.md"] == []
    # The deleted sentence, not just the state list: a forward reference to
    # machinery that now exists must not survive anywhere in the refusal text.
    assert not any("SA-0022" in r.reason for r in refusals)


@pytest.mark.parametrize("state", ["REJECTED", "EXHAUSTED"])
def test_a_parent_that_will_not_merge_reads_differently_from_one_unrun(
    tmp_path, ledger, state
):
    """A parent that will not merge and a parent not yet run are different
    facts about the night."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"], depends_on=["TE-0"])
    _write_spec(directory, "b.md", id="TE-0", touches=["b.py"])
    repo_id = _repo(ledger)
    _task_at(
        ledger, repo_id, spec_id="TE-0", spec_sha=_sha(directory / "b.md"), state=state
    )

    _, refusals = build_queue(directory, repo_id, ledger)
    reason = next(r.reason for r in refusals if r.path.name == "a.md")

    assert state in reason
    # Not "no task": that is the unrun message, and criterion 3 asks for a
    # reason distinct from it. Asserted on the distinctive phrase rather than
    # on "not run", which the dead message itself ends with ("not yet run").
    assert "no task" not in reason


def test_a_parent_with_no_task_names_that_rather_than_a_state(tmp_path, ledger):
    """No reason claims a check it did not perform."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"], depends_on=["TE-0"])
    _write_spec(directory, "b.md", id="TE-0", touches=["b.py"])
    repo_id = _repo(ledger)

    _, refusals = build_queue(directory, repo_id, ledger)
    reason = next(r.reason for r in refusals if r.path.name == "a.md")

    assert "TE-0" in reason
    assert "no task" in reason


def test_a_dead_state_under_a_superseded_sha_does_not_speak_for_the_parent(
    tmp_path, ledger
):
    """Measured on this spec's own first attempt (2026-08-30): `any(state in
    DEAD)` across every sha reports a parent dead when its spec has been
    edited since, and the disposition of the text on disk is simply unknown.
    """
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"], depends_on=["TE-0"])
    _write_spec(directory, "b.md", id="TE-0", touches=["b.py"])
    repo_id = _repo(ledger)
    # The parent ran, was rejected, and its spec text has moved since.
    _task_at(ledger, repo_id, spec_id="TE-0", spec_sha="f" * 64, state="REJECTED")

    _, refusals = build_queue(directory, repo_id, ledger)
    reason = next(r.reason for r in refusals if r.path.name == "a.md")

    assert "REJECTED" not in reason
    assert "no task" in reason


def test_this_repos_own_specs_admit_a_merged_parent_and_name_a_retired_one(
    tmp_path, ledger
):
    """Criterion 5's live witness, re-anchored a fourth time — 2026-09-04,
    when the last active spec was retired and the top-level directory went
    empty. The shape survives each time, so it is the shape this pins: one
    parent merged and on disk, one parent retired off it, and both admitting
    their children.

    The four ids are promoted out of `specs/done/` rather than read where they
    happen to lie, which is the only thing that changed. Every previous
    anchoring picked whichever real specs were mid-flight at the time; there
    are none now, and waiting for the next batch would leave this dark for as
    long as the queue is empty. The files are the same real files, and the
    arrangement is the one that was measured.

    `SA-0017`'s parent `SA-0016` is promoted alongside it and carries a
    `MERGED` task — the first thing this gate ever scheduled. `SA-0022` and
    `SA-0023` depend on `SA-0020`, which stays in `specs/done/` and has no
    task at all, because it was implemented by hand: the case the ledger alone
    can never answer. A parent that is genuinely absent still refuses, which
    the synthetic tests hold.
    """
    directory = _real_corpus(
        tmp_path, promote={"SA-0016", "SA-0017", "SA-0022", "SA-0023"}
    )
    repo_id = _repo(ledger)

    under_test = {"SA-0017", "SA-0022", "SA-0023"}
    for path in sorted(directory.glob("*.md")):
        spec, spec_sha = load_spec(path)
        if spec.id in under_test:
            continue
        _task_at(ledger, repo_id, spec_id=spec.id, spec_sha=spec_sha, state="MERGED")

    candidates, refusals = build_queue(directory, repo_id, ledger)

    scheduled = [c.spec.id for c in candidates]
    assert "SA-0017" in scheduled
    for dependent in ("SA-0022", "SA-0023"):
        assert dependent in scheduled
    # Not merely unrefused-for-some-other-reason: no line anywhere names the
    # retired parent, which is the whole of what changed.
    assert [r for r in refusals if "SA-0020" in r.reason] == []


def test_a_waiting_parent_is_admitted_where_a_dead_one_is_still_refused(
    tmp_path, ledger
):
    """Renamed with the widening, for the reason above. A waiting parent used
    to be refused with its own reason, distinct from a dead parent's; now it
    is not refused at all, and only the dead parent still is — proving the
    widening landed on exactly the three waiting states and left
    `DEPENDENCY_DEAD_STATES` alone.
    """
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"], depends_on=["TE-8"])
    _write_spec(directory, "b.md", id="TE-2", touches=["b.py"], depends_on=["TE-9"])
    _write_spec(directory, "p8.md", id="TE-8", touches=["p8.py"])
    _write_spec(directory, "p9.md", id="TE-9", touches=["p9.py"])
    repo_id = _repo(ledger)
    _task_at(
        ledger,
        repo_id,
        spec_id="TE-8",
        spec_sha=_sha(directory / "p8.md"),
        state="READY_FOR_REVIEW",
    )
    _task_at(
        ledger,
        repo_id,
        spec_id="TE-9",
        spec_sha=_sha(directory / "p9.md"),
        state="REJECTED",
    )

    candidates, refusals = build_queue(directory, repo_id, ledger)

    assert "TE-1" in [c.spec.id for c in candidates]
    assert [r for r in refusals if r.path.name == "a.md"] == []
    dead = next(r.reason for r in refusals if r.path.name == "b.md")
    assert "will not merge as it stands" in dead


@pytest.mark.parametrize("state", ["CHANGES_REQUESTED", "IMPLEMENTING"])
def test_a_parent_in_any_other_state_is_named_by_that_state(tmp_path, ledger, state):
    """The fallthrough handles most of the state space — every in-flight state
    and five terminal ones — and nothing exercised it: replacing it with a
    raise left the whole suite green."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"], depends_on=["TE-0"])
    _write_spec(directory, "b.md", id="TE-0", touches=["b.py"])
    repo_id = _repo(ledger)
    _task_at(
        ledger, repo_id, spec_id="TE-0", spec_sha=_sha(directory / "b.md"), state=state
    )

    _, refusals = build_queue(directory, repo_id, ledger)
    reason = next(r.reason for r in refusals if r.path.name == "a.md")

    assert state in reason
    # It names what it read and nothing it did not: no bucket's wording.
    assert "waits for the parent" not in reason
    assert "will not merge as it stands" not in reason


def test_a_parent_absent_from_the_scan_is_not_called_unrun(tmp_path, ledger):
    """A parent that is nowhere — not on disk, not in `done/`, no task — has
    no current `spec_sha` to have no task at, so saying it had not run names a
    check this scan cannot perform, which is the defect this gate removed.
    Retirement is the other case and is now admitted, not refused."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"], depends_on=["TE-GONE"])
    repo_id = _repo(ledger)

    _, refusals = build_queue(directory, repo_id, ledger)
    reason = next(r.reason for r in refusals if r.path.name == "a.md")

    assert "TE-GONE" in reason
    assert "not among the specs in this directory" in reason
    assert "spec_sha" not in reason
    assert "has not run" not in reason


def test_a_parent_retired_as_shipped_satisfies_the_dependency(tmp_path, ledger):
    """`specs/done/` is the operator asserting the parent's work is in `main`
    — the same fact `MERGED` establishes, and the only one this gate needs,
    because the child is cut from the default branch. Work done by hand
    writes no task at all, so without this the ledger can never say it."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"], depends_on=["TE-0"])
    (directory / "done").mkdir()
    _write_spec(directory / "done", "b.md", id="TE-0", touches=["b.py"])
    repo_id = _repo(ledger)

    candidates, refusals = build_queue(directory, repo_id, ledger)

    assert "TE-1" in [c.spec.id for c in candidates]
    assert [r for r in refusals if r.path.name == "a.md"] == []


def test_a_retired_parent_is_never_itself_offered_as_a_candidate(tmp_path, ledger):
    """Reading `done/` for ids must not turn it into a second scan directory:
    the whole point of the move is that the spec stops being offered."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"], depends_on=["TE-0"])
    (directory / "done").mkdir()
    _write_spec(directory / "done", "b.md", id="TE-0", touches=["b.py"])
    repo_id = _repo(ledger)

    candidates, refusals = build_queue(directory, repo_id, ledger)

    assert "TE-0" not in [c.spec.id for c in candidates]
    assert [r for r in refusals if r.path.name == "b.md"] == []


def test_a_retired_parent_refused_on_policy_still_credits_its_child(tmp_path, ledger):
    """A spec refused for *disclosing its own mutant* read cleanly — it has an
    id, and `done/` says its work is in `main`.

    The two refusals are not the same fact. A file that does not parse declares
    no id, so it can credit nothing and the refusal has to stand. A spec item
    82 refuses parsed fine and is being kept out of the *queue*; withdrawing
    its `done/` credit as well would strand every child it already shipped for.
    `SA-0063` is the live case — merged, pending retirement, and the one spec
    in this repo that rule refuses.

    Without the distinction, adding any intake rule silently revokes the
    retirement credit of every spec already in `done/` that the new rule
    happens to refuse, and `done/` exists precisely for the dependency the
    ledger cannot state.
    """
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"], depends_on=["TE-0"])
    (directory / "done").mkdir()
    (directory / "done" / "b.md").write_text(
        "---\nid: TE-0\ntitle: t\ntype: feature\npriority: 3\n"
        "depends_on: []\ntouches: [b.py]\nforbidden: []\n"
        "budget_usd: 5\nmax_attempts: 2\nrisk: standard\n"
        "acceptance:\n"
        "  - claim: the module declares CEILING = 60\n"
        "    witness: tests/test_b.py::test_declared\n"
        "    mutant:\n"
        "      file: b.py\n"
        "      find: 'CEILING = 60'\n"
        "      replace: 'CEILING = 0'\n"
        "---\n\nbody\n"
    )
    repo_id = _repo(ledger)

    candidates, refusals = build_queue(directory, repo_id, ledger)

    assert "TE-1" in [c.spec.id for c in candidates]
    assert [r for r in refusals if r.path.name == "a.md"] == []
    # And it is still not offered as a candidate itself: crediting the
    # dependency is not the same as admitting the spec.
    assert "TE-0" not in [c.spec.id for c in candidates]


def test_an_unreadable_retired_spec_is_refused_by_path_not_only_by_silence(
    tmp_path, ledger
):
    """A file in `done/` that stops parsing declares no id, so it credits
    nothing — and without its own line the only trace is a child refused for
    a parent the operator can see sitting in `done/`. Discarding those
    failures made the refusal contradict the filesystem."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"], depends_on=["TE-0"])
    (directory / "done").mkdir()
    (directory / "done" / "b.md").write_text("no frontmatter here\n")
    repo_id = _repo(ledger)

    candidates, refusals = build_queue(directory, repo_id, ledger)

    assert "TE-1" not in [c.spec.id for c in candidates]
    retired = next(r for r in refusals if r.path.name == "b.md")
    assert retired.path.parent.name == "done"
    assert "credits no dependency" in retired.reason
    assert "frontmatter" in retired.reason
    # And the child's own line stops asserting a `done/` it could only partly
    # read: it names what was unreadable there.
    child = next(r.reason for r in refusals if r.path.name == "a.md")
    assert "1 file in done/ could not be read as a spec" in child


def test_a_retired_parent_admits_its_child_with_no_ledger_row_at_all(tmp_path, ledger):
    """`repo_id is None` is a repo the ledger has never seen — which is
    exactly the repo whose parent shipped by hand, so retirement has to be
    read there too. The docstring that said a `depends_on` is refused
    outright in this case described the gate before `SA-0020`."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"], depends_on=["TE-0"])
    (directory / "done").mkdir()
    _write_spec(directory / "done", "b.md", id="TE-0", touches=["b.py"])

    candidates, refusals = build_queue(directory, None, ledger)

    assert [c.spec.id for c in candidates] == ["TE-1"]
    assert refusals == []


def test_a_parent_that_is_neither_retired_nor_merged_names_both_checks(
    tmp_path, ledger
):
    """The refusal names every check it performed and no check it did not —
    an operator who reads it must know that `done/` was consulted too."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "a.md", id="TE-1", touches=["a.py"], depends_on=["TE-GONE"])
    (directory / "done").mkdir()
    repo_id = _repo(ledger)

    _, refusals = build_queue(directory, repo_id, ledger)
    reason = next(r.reason for r in refusals if r.path.name == "a.md")

    assert "TE-GONE" in reason
    assert "done/" in reason
    assert "no task in the ledger says it merged" in reason


def test_a_spec_whose_retired_first_is_not_retired_is_refused_naming_each(
    tmp_path, ledger
):
    """A spec declares `retired_first`, naming ids its own change needs
    shipped first (backlog item b-e7898b). The scan refuses a candidate
    whose list names an id not yet in `done/`. It credits nothing a
    `MERGED` task, a waiting task or the stack base would credit for
    `depends_on` itself, in one row under that same kind.
    """
    from saffron.scheduler import StackBase

    for stack in (False, True):
        root = tmp_path / f"retired-first-{stack}"
        root.mkdir()
        directory = _spec_dir(root)
        repo_id = _repo(ledger, origin=str(root))

        # TE-1 depends on TE-2, so TE-2 truly qualifies as this order's
        # own stack base under `stack=True`.
        _write_spec(
            directory, "no-task.md", id="TE-1", touches=["t1.py"], depends_on=["TE-2"]
        )
        _write_spec(directory, "waiting.md", id="TE-2", touches=["t2.py"])
        waiting_task = _task_at(
            ledger,
            repo_id,
            spec_id="TE-2",
            spec_sha=_sha(directory / "waiting.md"),
            state="READY_FOR_REVIEW",
        )
        set_task_package(
            ledger,
            waiting_task,
            "READY_FOR_REVIEW",
            branch="saffron/TE-2",
            pushed_sha="f" * 40,
            pr_url="https://example.invalid/pull/2",
        )
        _write_spec(directory, "merged.md", id="TE-3", touches=["t3.py"])
        _task_at(
            ledger,
            repo_id,
            spec_id="TE-3",
            spec_sha=_sha(directory / "merged.md"),
            state="MERGED",
        )
        (directory / "done").mkdir()
        _write_spec(directory / "done", "retired.md", id="TE-9", touches=["t9.py"])
        (directory / "done" / "broken.md").write_text("no frontmatter here\n")
        _write_spec(
            directory,
            "candidate.md",
            id="TE-0",
            touches=["t0.py"],
            depends_on=["TE-2"],
            retired_first=["TE-1", "TE-2", "TE-3", "TE-5", "TE-9"],
        )
        # A candidate whose `retired_first` names only the retired id is a
        # candidate in both modes, the mirror image of TE-0's refusal.
        _write_spec(
            directory,
            "satisfied.md",
            id="TE-8",
            touches=["t8.py"],
            retired_first=["TE-9"],
        )

        candidates, refusals = build_queue(directory, repo_id, ledger, stack=stack)
        by_id = {c.spec.id: c for c in candidates}

        assert "TE-0" not in by_id, (stack, candidates)
        assert "TE-8" in by_id, (stack, refusals)
        assert "satisfied.md" not in [r.path.name for r in refusals], (stack, refusals)
        if stack:
            assert by_id["TE-1"].stack_base is not None, (stack, by_id)
            assert by_id["TE-1"].stack_base == StackBase(
                spec_id="TE-2",
                task_id=waiting_task,
                branch="saffron/TE-2",
                chain_branches=frozenset(),
            )
        hits = [r for r in refusals if r.path.name == "candidate.md"]
        assert len(hits) == 1, (stack, hits)
        assert hits[0].kind == "depends_on", stack
        reason = hits[0].reason
        assert "retired_first" in reason, (stack, reason)
        # The unreadable-file suffix also says done/, so pin the main clause's own.
        assert "retired to done/ as shipped" in reason, (stack, reason)
        assert "not retired" in reason, (stack, reason)
        assert "depends_on" not in reason, (stack, reason)
        for named in ("TE-1", "TE-2", "TE-3", "TE-5"):
            assert named in reason, (stack, named, reason)
        assert "TE-9" not in reason, (stack, reason)
        assert reason.index("TE-1") < reason.index("TE-2") < reason.index("TE-3")
        assert reason.index("TE-3") < reason.index("TE-5")
        assert "1 file in done/ could not be read as a spec" in reason, (stack, reason)


def test_a_stack_night_refuses_the_spec_whose_retired_first_parents_are_in_its_order(
    tmp_path, ledger
):
    """`SA-0279`'s own night, replayed (backlog item b-e7898b). Three queued
    specs chain into one stack order, and a fourth needs them shipped first
    and names them in `retired_first`. The order takes the chain and
    refuses the fourth before any cell. Once the chain retires, the fourth
    is the one candidate left.
    """
    root = tmp_path / "chain-queued"
    root.mkdir()
    directory = _spec_dir(root)
    repo_id = _repo(ledger, origin=str(root))
    _write_spec(directory, "p1.md", id="TE-1", touches=["t1.py"])
    _write_spec(directory, "p2.md", id="TE-2", touches=["t2.py"], depends_on=["TE-1"])
    _write_spec(directory, "p3.md", id="TE-3", touches=["t3.py"], depends_on=["TE-2"])
    _write_spec(
        directory,
        "child.md",
        id="TE-4",
        touches=["t4.py"],
        depends_on=["TE-3"],
        retired_first=["TE-1", "TE-2", "TE-3"],
    )

    candidates, refusals = build_queue(directory, repo_id, ledger, stack=True)

    assert [c.spec.id for c in candidates] == ["TE-1", "TE-2", "TE-3"]
    assert len(refusals) == 1, refusals
    assert refusals[0].path.name == "child.md"
    assert refusals[0].kind == "depends_on"
    for entry in ("TE-1", "TE-2", "TE-3"):
        assert entry in refusals[0].reason

    root2 = tmp_path / "chain-retired"
    root2.mkdir()
    directory2 = _spec_dir(root2)
    repo_id2 = _repo(ledger, origin=str(root2))
    (directory2 / "done").mkdir()
    _write_spec(directory2 / "done", "p1.md", id="TE-1", touches=["t1.py"])
    _write_spec(
        directory2 / "done", "p2.md", id="TE-2", touches=["t2.py"], depends_on=["TE-1"]
    )
    _write_spec(
        directory2 / "done", "p3.md", id="TE-3", touches=["t3.py"], depends_on=["TE-2"]
    )
    _write_spec(
        directory2,
        "child.md",
        id="TE-4",
        touches=["t4.py"],
        depends_on=["TE-3"],
        retired_first=["TE-1", "TE-2", "TE-3"],
    )

    candidates2, refusals2 = build_queue(directory2, repo_id2, ledger, stack=True)

    assert [c.spec.id for c in candidates2] == ["TE-4"]
    assert refusals2 == []


def test_a_parent_whose_pushed_commit_reached_the_default_branch_satisfies_its_child(
    tmp_path,
):
    """`SA-0131`: a parent whose task never wrote `MERGED` still satisfies
    its child once `pushed_landed` says its recorded push reached the
    default branch. True whatever state that row carries, and whatever the
    ledger's other rows for the same parent say."""
    from saffron.scheduler import DEPENDENCY_WAITING_STATES

    def _recording(accept):
        seen = []

        def landed(sha):
            seen.append(sha)
            return sha == accept

        return seen, landed

    sha_a, sha_b = "1" * 40, "2" * 40
    # Parent A gets two rows below. B's push is rejected, C records none.
    parents = ["TE-1", "TE-3", "TE-5"]
    children = ["TE-2", "TE-4", "TE-6"]

    for state in sorted(DONE_STATES | REQUEUE_STATES):
        directory = tmp_path / f"specs-{state}"
        directory.mkdir()
        for parent, child in zip(parents, children, strict=True):
            _write_spec(directory, f"{parent}.md", id=parent, touches=[f"{parent}.py"])
            _write_spec(
                directory,
                f"{child}.md",
                id=child,
                touches=[f"{child}.py"],
                depends_on=[parent],
            )
        ledger = Ledger(tmp_path / f"ledger-{state}.db")
        repo_id = _repo(ledger)

        # A's older row carries the accepted push, at a sha this scan no
        # longer has on disk. Its newer row records no push at all.
        old_row = _task_at(
            ledger, repo_id, spec_id="TE-1", spec_sha="stale-sha-a", state="REJECTED"
        )
        ledger.record_push(old_row, sha_a)
        # B's older row records no push, so a scan reading only each spec's
        # oldest row never asks about B's push.
        _task_at(
            ledger, repo_id, spec_id="TE-3", spec_sha="stale-sha-b", state="REJECTED"
        )
        for parent in parents:
            row = _task_at(
                ledger,
                repo_id,
                spec_id=parent,
                spec_sha=_sha(directory / f"{parent}.md"),
                state=state,
            )
            if parent == "TE-3":  # B's own row: a push the callable rejects.
                ledger.record_push(row, sha_b)

        asked, pushed_landed = _recording(sha_a)
        candidates, refusals = build_queue(
            directory, repo_id, ledger, pushed_landed=pushed_landed
        )

        assert "TE-2" in [c.spec.id for c in candidates]
        assert not any(r.path.name == "TE-2.md" for r in refusals)
        # Only rows carrying a `pushed_sha` are ever asked, and none at all
        # once `MERGED` already credits every parent on its own.
        expected_asked = set() if state == "MERGED" else {sha_a, sha_b}
        assert set(asked) == expected_asked

        if state not in DEPENDENCY_WAITING_STATES and state != "MERGED":
            assert any(r.path.name == "TE-4.md" for r in refusals)
            assert any(r.path.name == "TE-6.md" for r in refusals)

        ledger.close()

    # A callable that cannot answer must not be read as "no": `build_queue`
    # propagates it rather than catching it and reporting a false refusal.
    from saffron.repos.mirror import GitError

    directory = tmp_path / "specs-raises"
    directory.mkdir()
    _write_spec(directory, "TE-1.md", id="TE-1", touches=["a.py"])
    _write_spec(directory, "TE-2.md", id="TE-2", touches=["b.py"], depends_on=["TE-1"])
    ledger = Ledger(tmp_path / "ledger-raises.db")
    repo_id = _repo(ledger)
    row = _task_at(
        ledger,
        repo_id,
        spec_id="TE-1",
        spec_sha=_sha(directory / "TE-1.md"),
        state="EXHAUSTED",
    )
    ledger.record_push(row, sha_a)

    def raising(_sha):
        raise GitError("mirror unreadable")

    with pytest.raises(GitError):
        build_queue(directory, repo_id, ledger, pushed_landed=raising)
    ledger.close()


def test_every_unmet_dependency_is_counted_not_just_the_first(tmp_path, ledger):
    """One line in a morning queue: an operator who clears the first and meets
    the second tomorrow has lost a night the line could have saved."""
    directory = _spec_dir(tmp_path)
    _write_spec(
        directory, "a.md", id="TE-1", touches=["a.py"], depends_on=["TE-8", "TE-9"]
    )
    repo_id = _repo(ledger)

    _, refusals = build_queue(directory, repo_id, ledger)
    reason = next(r.reason for r in refusals if r.path.name == "a.md")

    assert "TE-8" in reason
    assert "+1 more unmet" in reason


def test_a_spec_whose_open_parents_lie_on_no_one_chain_is_refused_naming_the_parents_off_it(
    tmp_path, ledger
):
    """A spec whose open parents lie on no one chain is refused before any
    cell, under the `depends_on` kind, in both modes (b-1572e7). `TE-1`
    names five parents. `TE-31` (deep) depends on `TE-30`, a real
    chain of two. `TE-32` and `TE-33` relate to nothing, and `TE-34`
    merged. The deepest open parent is `TE-31`, whose own chain holds
    one other open parent. The reason names the two lone ones, and
    neither `TE-30` nor the merged parent. A tie goes to the lower id."""
    directory = _spec_dir(tmp_path)
    repo_id = _repo(ledger)

    def _qualifying_open(path_name, spec_id, digit, *, depends_on=()):
        _write_spec(
            directory,
            path_name,
            id=spec_id,
            touches=[f"{spec_id.lower()}.py"],
            depends_on=list(depends_on),
        )
        task_id = _task_at(
            ledger,
            repo_id,
            spec_id=spec_id,
            spec_sha=_sha(directory / path_name),
            state="READY_FOR_REVIEW",
        )
        set_task_package(
            ledger,
            task_id,
            "READY_FOR_REVIEW",
            branch=f"saffron/{spec_id}",
            pushed_sha=str(digit) * 40,
            pr_url=f"https://example.invalid/{spec_id}",
        )

    _qualifying_open("base.md", "TE-30", 1)
    _qualifying_open("deep.md", "TE-31", 2, depends_on=["TE-30"])
    _qualifying_open("lone1.md", "TE-32", 3)
    _qualifying_open("lone2.md", "TE-33", 4)
    _write_spec(directory, "merged.md", id="TE-34", touches=["te34.py"])
    _task_at(
        ledger,
        repo_id,
        spec_id="TE-34",
        spec_sha=_sha(directory / "merged.md"),
        state="MERGED",
    )
    _write_spec(
        directory,
        "a.md",
        id="TE-1",
        touches=["a.py"],
        depends_on=["TE-31", "TE-30", "TE-32", "TE-33", "TE-34"],
    )

    plain_reason = (
        "depends_on TE-32, TE-33 are outside TE-31's depends_on chain, and "
        "no spec may stack on two unrelated open parents"
    )
    stack_reason = (
        "depends_on TE-32, TE-33 are outside the stack order and not on "
        "the default branch, and TE-31 is already this batch's stack "
        "base, off whose chain they sit — merge it first, or run the "
        "spec in a later stack batch"
    )
    for stack, expected in ((False, plain_reason), (True, stack_reason)):
        _candidates, refusals = build_queue(directory, repo_id, ledger, stack=stack)
        mine = next(r for r in refusals if r.path.name == "a.md")
        assert mine.kind == "depends_on"
        assert mine.reason == expected

    # A merged parent beside one with no spec at all: the stack reason
    # names the missing one alone, never the merged one.
    _write_spec(
        directory, "b.md", id="TE-2", touches=["b.py"], depends_on=["TE-34", "TE-99"]
    )
    _candidates, refusals = build_queue(directory, repo_id, ledger, stack=True)
    mine = next(r for r in refusals if r.path.name == "b.md")
    assert mine.reason.startswith(
        "depends_on TE-99 is outside the stack order and not on the default branch"
    )

    # Two chain-less open parents tie, so the lower id is the deepest.
    _write_spec(
        directory, "c.md", id="TE-3", touches=["c.py"], depends_on=["TE-33", "TE-32"]
    )
    _candidates, refusals = build_queue(directory, repo_id, ledger)
    mine = next(r for r in refusals if r.path.name == "c.md")
    assert mine.reason == (
        "depends_on TE-33 is outside TE-32's depends_on chain, and "
        "no spec may stack on two unrelated open parents"
    )


# ---------------------------------------------------------------- stack order


def test_a_stack_order_takes_every_dependency_first_then_priority_then_id(
    tmp_path, ledger
):
    """The seven-spec fixture from `SA-0142`'s notes. Every listed wrong
    order fails this, including the driver's own `_sequence`, which ranks by
    descendant count before id and would put `TE-3` before `TE-2` here."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "1-te5.md", id="TE-5", priority=3)
    _write_spec(directory, "2-te1.md", id="TE-1", priority=1, depends_on=["TE-5"])
    _write_spec(directory, "3-te3.md", id="TE-3", priority=1)
    _write_spec(directory, "4-te2.md", id="TE-2", priority=1)
    _write_spec(
        directory, "5-te4.md", id="TE-4", priority=1, depends_on=["TE-3", "TE-5"]
    )
    _write_spec(directory, "6-te6.md", id="TE-6", priority=4)
    _write_spec(directory, "7-te7.md", id="TE-7", priority=2)

    candidates, refusals = build_queue(directory, None, ledger, stack=True)

    assert refusals == []
    assert [c.spec.id for c in candidates] == [
        "TE-2",
        "TE-3",
        "TE-7",
        "TE-5",
        "TE-1",
        "TE-4",
        "TE-6",
    ]


def test_a_stack_order_admits_a_spec_whose_dependencies_are_in_it_or_on_the_default_branch(
    tmp_path, ledger
):
    """Four ways onto the default branch, at `depends_on[0]` and at a later
    entry: no task at all, `MERGED` at a stale sha, retired to `done/`, and a
    landed push a `READY_FOR_REVIEW` row never turned into `MERGED`."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "te11.md", id="TE-11", touches=["te11.py"])
    _write_spec(
        directory, "te12.md", id="TE-12", touches=["te12.py"], depends_on=["TE-11"]
    )
    _write_spec(
        directory, "te13.md", id="TE-13", touches=["te13.py"], depends_on=["TE-12"]
    )
    # No file for TE-21: its merged credit must come from `merged_anywhere`,
    # never from `_stack_order` taking it as an ordinary, dependency-free spec.
    _write_spec(
        directory,
        "te31.md",
        id="TE-31",
        touches=["te31.py"],
        depends_on=["TE-21", "TE-11"],
    )
    (directory / "done").mkdir()
    _write_spec(directory / "done", "te22.md", id="TE-22", touches=["te22.py"])
    _write_spec(
        directory, "te32.md", id="TE-32", touches=["te32.py"], depends_on=["TE-22"]
    )
    _write_spec(directory, "te23.md", id="TE-23", touches=["te23.py"])
    _write_spec(
        directory, "te33.md", id="TE-33", touches=["te33.py"], depends_on=["TE-23"]
    )

    repo_id = _repo(ledger)
    _task_at(ledger, repo_id, spec_id="TE-21", spec_sha="1" * 40, state="MERGED")
    landed_sha = "2" * 40
    row23 = _task_at(
        ledger,
        repo_id,
        spec_id="TE-23",
        spec_sha=_sha(directory / "te23.md"),
        state="READY_FOR_REVIEW",
    )
    ledger.record_push(row23, landed_sha)

    def pushed_landed(sha):
        return sha == landed_sha

    candidates, refusals = build_queue(
        directory, repo_id, ledger, pushed_landed=pushed_landed, stack=True
    )

    admitted = {"TE-11", "TE-12", "TE-13", "TE-31", "TE-32", "TE-33"}
    admitted_files = {
        "te11.md",
        "te12.md",
        "te13.md",
        "te31.md",
        "te32.md",
        "te33.md",
    }
    assert admitted <= {c.spec.id for c in candidates}
    assert not any(r.path.name in admitted_files for r in refusals)


def test_a_stack_order_refuses_a_spec_with_any_dependency_outside_it_and_names_each(
    tmp_path, ledger
):
    """Five ways to be outside the stack order, driven at `depends_on[0]`
    and at a later entry. Plus a two-spec cycle, where neither member is
    ever ready."""
    directory = _spec_dir(tmp_path)
    _write_spec(directory, "te41.md", id="TE-41", touches=["te41.py"])
    _write_spec(directory, "te42.md", id="TE-42", touches=["prot42.py"])
    _write_spec(directory, "te43.md", id="TE-43", touches=["te43.py"])
    _write_spec(directory, "te44.md", id="TE-44", touches=["te44.py"])
    _write_spec(
        directory, "te51.md", id="TE-51", touches=["te51.py"], depends_on=["TE-41"]
    )
    _write_spec(
        directory,
        "te52.md",
        id="TE-52",
        touches=["te52.py"],
        depends_on=["TE-44", "TE-41"],
    )
    _write_spec(
        directory, "te53.md", id="TE-53", touches=["te53.py"], depends_on=["TE-42"]
    )
    _write_spec(
        directory,
        "te54.md",
        id="TE-54",
        touches=["te54.py"],
        depends_on=["TE-43", "TE-49"],
    )
    _write_spec(
        directory, "te55.md", id="TE-55", touches=["te55.py"], depends_on=["TE-51"]
    )
    _write_spec(
        directory,
        "te56.md",
        id="TE-56",
        touches=["te56.py"],
        depends_on=["TE-41", "TE-44"],
    )
    _write_spec(
        directory, "te61.md", id="TE-61", touches=["te61.py"], depends_on=["TE-62"]
    )
    _write_spec(
        directory, "te62.md", id="TE-62", touches=["te62.py"], depends_on=["TE-61"]
    )

    repo_id = _repo(ledger)
    row41 = _task_at(
        ledger,
        repo_id,
        spec_id="TE-41",
        spec_sha=_sha(directory / "te41.md"),
        state="READY_FOR_REVIEW",
    )
    ledger.record_push(row41, "3" * 40)
    _task_at(
        ledger,
        repo_id,
        spec_id="TE-43",
        spec_sha=_sha(directory / "te43.md"),
        state="EXHAUSTED",
    )

    def pushed_landed(_sha):
        return False

    candidates, refusals = build_queue(
        directory,
        repo_id,
        ledger,
        protected=["prot42.py"],
        pushed_landed=pushed_landed,
        stack=True,
    )

    assert [c.spec.id for c in candidates] == ["TE-44"]

    reasons = {r.path.name: r.reason for r in refusals}
    assert set(reasons) >= {
        "te51.md",
        "te52.md",
        "te53.md",
        "te54.md",
        "te55.md",
        "te56.md",
        "te61.md",
        "te62.md",
    }
    assert "TE-41" in reasons["te51.md"]
    assert "outside the stack order" in reasons["te51.md"]
    assert "TE-41" in reasons["te52.md"]
    assert "TE-44" not in reasons["te52.md"]
    assert "TE-42" in reasons["te53.md"]
    assert "TE-43" in reasons["te54.md"]
    assert "TE-49" in reasons["te54.md"]
    assert "TE-51" in reasons["te55.md"]
    assert "TE-41" in reasons["te56.md"]
    assert "TE-44" not in reasons["te56.md"]
    assert "TE-61" in reasons["te62.md"]
    assert "TE-62" in reasons["te61.md"]


def test_a_stack_order_keeps_every_refusal_but_the_dependency_one(tmp_path, ledger):
    """One directory makes every non-dependency refusal `_refuse` and
    `build_queue` make, and no dependency refusal at all.

    Eight of them: a parse failure, a retired spec that does not parse, a
    dangling marker, and protected `touches`. Plus an open pull request, a
    `touches` overlap, a criterion path outside `touches`, and a retirement
    marker outside `touches`."""
    directory = _spec_dir(tmp_path)
    (directory / "aa-broken.md").write_text("no frontmatter here\n")
    (directory / "done").mkdir()
    (directory / "done" / "bb-broken.md").write_text("no frontmatter here\n")
    _write_spec(directory, "cc-prot.md", id="PROT-1", touches=["DESIGN.md"])
    _write_spec(directory, "dd-ownpr.md", id="OWNPR-1", touches=["ownpr.py"])
    _write_spec(directory, "ee-overlap.md", id="OVERLAP-1", touches=["overlap.py"])
    _write_spec(
        directory,
        "ff-critpath.md",
        id="CRIT-1",
        touches=["saffron/scheduler.py"],
        body=(
            "## Acceptance criteria\n"
            "- [ ] Reads `saffron/other_file.py` for the shape to copy.\n"
        ),
    )
    _write_spec(directory, "gg-markout.md", id="MARK-1", touches=["saffron/x.py"])
    _write_spec(directory, "hh-clean1.md", id="CLEAN-1", touches=["clean1.py"])
    _write_spec(directory, "ii-clean2.md", id="CLEAN-2", touches=["clean2.py"])

    gh = _fake_gh(
        [
            {"headRefName": "saffron/OWNPR-1", "url": "u1", "files": []},
            {
                "headRefName": "saffron/OTHER-1",
                "url": "u2",
                "files": [{"path": "overlap.py"}],
            },
        ]
    )
    markers = [
        ("ghost.py", "GHOST-1"),
        ("tests/test_other.py", "MARK-1"),
    ]
    protected = ["DESIGN.md"]

    stacked_candidates, stacked_refusals = build_queue(
        directory,
        None,
        ledger,
        repo_slug="o/r",
        gh=gh,
        protected=protected,
        markers=markers,
        stack=True,
    )
    flat_candidates, flat_refusals = build_queue(
        directory,
        None,
        ledger,
        repo_slug="o/r",
        gh=gh,
        protected=protected,
        markers=markers,
        stack=False,
    )

    stacked_set = {(r.path.name, r.reason) for r in stacked_refusals}
    flat_set = {(r.path.name, r.reason) for r in flat_refusals}
    assert stacked_set == flat_set
    assert len(stacked_set) == 8
    assert {c.spec.id for c in stacked_candidates} == {
        c.spec.id for c in flat_candidates
    }


# ------------------------------------------------------------------ stack base


def test_a_stack_order_stacks_on_the_deepest_open_parent_whatever_the_depends_on_order(
    tmp_path, ledger
):
    """`build_queue` stacks on the deepest open parent, not the lowest
    id, the first entry, or the last (b-1572e7). `TE-62` depends on
    `TE-63`, which depends on `TE-61`, so `TE-62` is deepest, with an id
    neither lowest nor highest of the three. `TE-64` merged, `TE-65` is
    retired, and `TE-66`'s push landed while its task still waits. Every
    order of the six admits the same stack base in stack mode. A second
    arrangement names the stack base from one child and a chain parent
    from another, and both carry it. A third refuses the only child
    naming the stack base, and the other child still carries it.
    """
    from saffron.scheduler import StackBase

    def _chain(directory, repo_id):
        _write_spec(directory, "p61.md", id="TE-61", touches=["p61.py"])
        _write_spec(
            directory, "p63.md", id="TE-63", touches=["p63.py"], depends_on=["TE-61"]
        )
        _write_spec(
            directory, "p62.md", id="TE-62", touches=["p62.py"], depends_on=["TE-63"]
        )
        for spec_id, path, digit in (
            ("TE-61", "p61.md", 1),
            ("TE-63", "p63.md", 3),
            ("TE-62", "p62.md", 2),
        ):
            task_id = _task_at(
                ledger,
                repo_id,
                spec_id=spec_id,
                spec_sha=_sha(directory / path),
                state="READY_FOR_REVIEW",
            )
            set_task_package(
                ledger,
                task_id,
                "READY_FOR_REVIEW",
                branch=f"saffron/{spec_id}",
                pushed_sha=str(digit) * 40,
                pr_url=f"https://example.invalid/{spec_id}",
            )
        _task_at(ledger, repo_id, spec_id="TE-64", spec_sha="s", state="MERGED")
        done = directory / "done"
        done.mkdir()
        _write_spec(done, "p65.md", id="TE-65", touches=["p65.py"])
        landed_task = _task_at(
            ledger, repo_id, spec_id="TE-66", spec_sha="s", state="READY_FOR_REVIEW"
        )
        landed_sha = "6" * 40
        set_task_package(ledger, landed_task, "READY_FOR_REVIEW", pushed_sha=landed_sha)
        return landed_sha

    orders = [
        ["TE-62", "TE-61", "TE-63", "TE-64", "TE-65", "TE-66"],
        ["TE-66", "TE-65", "TE-64", "TE-63", "TE-61", "TE-62"],
        ["TE-61", "TE-62", "TE-63", "TE-64", "TE-65", "TE-66"],
        ["TE-63", "TE-64", "TE-61", "TE-66", "TE-62", "TE-65"],
        ["TE-64", "TE-65", "TE-66", "TE-62", "TE-63", "TE-61"],
        ["TE-65", "TE-62", "TE-66", "TE-61", "TE-64", "TE-63"],
    ]
    for i, order in enumerate(orders):
        for stack in (False, True):
            root = tmp_path / f"order-{i}-{stack}"
            root.mkdir()
            directory = _spec_dir(root)
            repo_id = _repo(ledger, origin=str(root))
            landed_sha = _chain(directory, repo_id)
            _write_spec(
                directory, "child.md", id="TE-1", touches=["child.py"], depends_on=order
            )

            candidates, refusals = build_queue(
                directory,
                repo_id,
                ledger,
                pushed_landed=lambda sha, landed_sha=landed_sha: sha == landed_sha,
                stack=stack,
            )

            if stack:
                by_id = {c.spec.id: c for c in candidates}
                assert set(by_id) == {"TE-1"}, refusals
                base = by_id["TE-1"].stack_base
                assert base is not None
                assert base.spec_id == "TE-62"
                assert base.chain_branches == {"saffron/TE-63", "saffron/TE-61"}
            else:
                assert [c.spec.id for c in candidates] == ["TE-1"], refusals
                assert refusals == []

    # A second arrangement: one child names the stack base, one a chain
    # parent. Both carry the same `StackBase` under `stack=True`.
    for stack in (False, True):
        root = tmp_path / f"arr2-{stack}"
        root.mkdir()
        directory = _spec_dir(root)
        repo_id = _repo(ledger, origin=str(root))
        _chain(directory, repo_id)
        _write_spec(
            directory,
            "names-base.md",
            id="TE-2",
            touches=["t2.py"],
            depends_on=["TE-62"],
        )
        _write_spec(
            directory,
            "names-chain.md",
            id="TE-3",
            touches=["t3.py"],
            depends_on=["TE-61"],
        )

        candidates, refusals = build_queue(directory, repo_id, ledger, stack=stack)

        by_id = {c.spec.id: c for c in candidates}
        assert set(by_id) == {"TE-2", "TE-3"}, refusals
        if stack:
            found = by_id["TE-2"].stack_base
            assert found is not None
            assert found == StackBase(
                spec_id="TE-62",
                task_id=found.task_id,
                branch="saffron/TE-62",
                chain_branches=frozenset({"saffron/TE-63", "saffron/TE-61"}),
            )
            assert by_id["TE-3"].stack_base == found
        else:
            assert by_id["TE-2"].stack_base is None
            assert by_id["TE-3"].stack_base is None

    # A third arrangement: the only child naming the stack base is refused,
    # since `TE-99` has no spec. The child naming `TE-61` still carries it.
    root = tmp_path / "arr3"
    root.mkdir()
    directory = _spec_dir(root)
    repo_id = _repo(ledger, origin=str(root))
    _chain(directory, repo_id)
    _write_spec(
        directory,
        "names-base.md",
        id="TE-2",
        touches=["t2.py"],
        depends_on=["TE-62", "TE-99"],
    )
    _write_spec(
        directory,
        "names-chain.md",
        id="TE-3",
        touches=["t3.py"],
        depends_on=["TE-61"],
    )

    candidates, refusals = build_queue(directory, repo_id, ledger, stack=True)

    by_id = {c.spec.id: c for c in candidates}
    assert set(by_id) == {"TE-3"}, refusals
    assert any(r.path.name == "names-base.md" for r in refusals)
    found = by_id["TE-3"].stack_base
    assert found is not None
    assert found == StackBase(
        spec_id="TE-62",
        task_id=found.task_id,
        branch="saffron/TE-62",
        chain_branches=frozenset({"saffron/TE-63", "saffron/TE-61"}),
    )


def test_a_stack_order_stacks_on_an_earlier_batchs_pushed_pull_request(
    tmp_path, ledger
):
    """Each of the three `DEPENDENCY_WAITING_STATES`, in its own repo.

    Each parent's qualifying task sits beside an older waiting task with no
    push and a newer `EXHAUSTED` one. The newest *waiting* row must decide.
    A parent whose push landed on the default branch stacks on nothing.
    """
    from saffron.scheduler import StackBase

    # Spelled out, so a state dropped from the set cannot shrink this loop.
    for i, state in enumerate(("APPROVED", "MERGE_TRAIN", "READY_FOR_REVIEW")):
        root = tmp_path / f"waiting-{i}"
        root.mkdir()
        directory = _spec_dir(root)
        repo_id = _repo(ledger, origin=f"/waiting-{i}")
        parent_id = f"TB-P{i}"
        dep_id = f"TB-{i + 1}"
        # A second, dependency-free spec: the stack base must land on it too,
        # not only on the spec whose own `depends_on` names the parent.
        plain_id = f"TB-{i + 100}"
        _write_spec(
            directory,
            "dep.md",
            id=dep_id,
            touches=[f"tbd{i}.py"],
            depends_on=[parent_id],
        )
        _write_spec(directory, "plain.md", id=plain_id, touches=[f"tbp{i}.py"])

        _task_at(ledger, repo_id, spec_id=parent_id, spec_sha="noise-old", state=state)
        qualified = _task_at(
            ledger, repo_id, spec_id=parent_id, spec_sha="qualified", state=state
        )
        set_task_package(
            ledger,
            qualified,
            state,
            branch=f"saffron/{parent_id}",
            pushed_sha=f"{i}" * 40,
            pr_url=f"https://example.invalid/{parent_id}",
        )
        _task_at(
            ledger, repo_id, spec_id=parent_id, spec_sha="noise-new", state="EXHAUSTED"
        )

        candidates, refusals = build_queue(directory, repo_id, ledger, stack=True)

        assert refusals == []
        base = StackBase(
            spec_id=parent_id, task_id=qualified, branch=f"saffron/{parent_id}"
        )
        by_id = {c.spec.id: c for c in candidates}
        assert set(by_id) == {dep_id, plain_id}
        assert by_id[dep_id].stack_base == base
        assert by_id[plain_id].stack_base == base

    # A landed push is read before the stack base is resolved, so the
    # dependent runs unstacked. No `StackBase` names it at all.
    root = tmp_path / "landed"
    root.mkdir()
    directory = _spec_dir(root)
    repo_id = _repo(ledger, origin="/landed")
    _write_spec(
        directory, "dep.md", id="TB-4", touches=["tbdl.py"], depends_on=["TB-PL"]
    )
    qualified = _task_at(
        ledger, repo_id, spec_id="TB-PL", spec_sha="qualified", state="READY_FOR_REVIEW"
    )
    landed_sha = "9" * 40
    set_task_package(
        ledger,
        qualified,
        "READY_FOR_REVIEW",
        branch="saffron/TB-PL",
        pushed_sha=landed_sha,
        pr_url="https://example.invalid/TB-PL",
    )

    def pushed_landed(sha):
        return sha == landed_sha

    candidates, refusals = build_queue(
        directory, repo_id, ledger, pushed_landed=pushed_landed, stack=True
    )
    assert refusals == []
    assert [c.spec.id for c in candidates] == ["TB-4"]
    assert candidates[0].stack_base is None


def test_a_stack_order_refuses_a_parent_it_cannot_stack_on_and_names_the_remedy(
    tmp_path, ledger
):
    """Eight parents that each fail to qualify as this order's stack base,
    one dependent apiece, plus one parent that does qualify. A two-spec
    cycle keeps the old, cause-free reason: both sit inside the order
    itself, so neither is a stack-base candidate.
    """
    from saffron.scheduler import StackBase

    directory = _spec_dir(tmp_path)
    repo_id = _repo(ledger)

    _write_spec(
        directory,
        "dep-notask.md",
        id="TB-11",
        touches=["tbr1.py"],
        depends_on=["TB-NOTASK"],
    )
    _write_spec(
        directory,
        "dep-nopush.md",
        id="TB-12",
        touches=["tbr2.py"],
        depends_on=["TB-NOPUSH"],
    )
    _write_spec(
        directory,
        "dep-rejected.md",
        id="TB-13",
        touches=["tbr3.py"],
        depends_on=["TB-REJECTED"],
    )
    _write_spec(
        directory,
        "dep-exhausted.md",
        id="TB-14",
        touches=["tbr4.py"],
        depends_on=["TB-EXHAUSTED"],
    )
    _write_spec(
        directory,
        "dep-nobranch.md",
        id="TB-15",
        touches=["tbr5.py"],
        depends_on=["TB-NOBRANCH"],
    )
    _write_spec(
        directory,
        "dep-nourl.md",
        id="TB-16",
        touches=["tbr6.py"],
        depends_on=["TB-NOURL"],
    )
    _write_spec(
        directory,
        "dep-newestnopush.md",
        id="TB-17",
        touches=["tbr7.py"],
        depends_on=["TB-NEWESTNOPUSH"],
    )
    _write_spec(
        directory,
        "cycle-a.md",
        id="TB-18",
        touches=["tbca.py"],
        depends_on=["TB-19"],
    )
    _write_spec(
        directory,
        "cycle-b.md",
        id="TB-19",
        touches=["tbcb.py"],
        depends_on=["TB-18"],
    )
    _write_spec(
        directory,
        "dep-shortsha.md",
        id="TB-21",
        touches=["tbr8.py"],
        depends_on=["TB-SHORTSHA"],
    )
    _write_spec(
        directory,
        "dep-qualifies.md",
        id="TB-20",
        touches=["tbq.py"],
        depends_on=["TB-QUALIFIES"],
    )

    # TB-NOTASK: no task at all.

    # TB-NOPUSH: waiting, with the branch `_task_at` always records, but no push.
    _task_at(
        ledger, repo_id, spec_id="TB-NOPUSH", spec_sha="s", state="READY_FOR_REVIEW"
    )

    # TB-REJECTED / TB-EXHAUSTED: fully pushed, but dead. Never waiting at all.
    for dead, state, digit in (
        ("TB-REJECTED", "REJECTED", "6"),
        ("TB-EXHAUSTED", "EXHAUSTED", "7"),
    ):
        dead_task = _task_at(ledger, repo_id, spec_id=dead, spec_sha="s", state=state)
        set_task_package(
            ledger,
            dead_task,
            state,
            branch=f"saffron/{dead}",
            pushed_sha=digit * 40,
            pr_url=f"https://example.invalid/{dead}",
        )

    # TB-SHORTSHA: waiting, branched, with a URL, but its sha is unresolved.
    shortsha = _task_at(
        ledger, repo_id, spec_id="TB-SHORTSHA", spec_sha="s", state="READY_FOR_REVIEW"
    )
    set_task_package(
        ledger,
        shortsha,
        "READY_FOR_REVIEW",
        branch="saffron/TB-SHORTSHA",
        pushed_sha="abc123",
        pr_url="https://example.invalid/TB-SHORTSHA",
    )

    # TB-NOBRANCH: waiting and pushed, but records no branch.
    nobranch = _task_at(
        ledger, repo_id, spec_id="TB-NOBRANCH", spec_sha="s", state="READY_FOR_REVIEW"
    )
    set_task_package(
        ledger, nobranch, "READY_FOR_REVIEW", branch="", pushed_sha="2" * 40, pr_url=""
    )

    # TB-NOURL: waiting, branched and pushed, but no pull request URL.
    nourl = _task_at(
        ledger, repo_id, spec_id="TB-NOURL", spec_sha="s", state="READY_FOR_REVIEW"
    )
    set_task_package(
        ledger,
        nourl,
        "READY_FOR_REVIEW",
        branch="saffron/TB-NOURL",
        pushed_sha="3" * 40,
        pr_url="",
    )

    # TB-NEWESTNOPUSH: an older task fully qualifies, but a newer waiting
    # task with no push hides it. The newest waiting row must decide.
    older = _task_at(
        ledger,
        repo_id,
        spec_id="TB-NEWESTNOPUSH",
        spec_sha="older",
        state="READY_FOR_REVIEW",
    )
    set_task_package(
        ledger,
        older,
        "READY_FOR_REVIEW",
        branch="saffron/TB-NEWESTNOPUSH",
        pushed_sha="4" * 40,
        pr_url="https://example.invalid/n",
    )
    _task_at(
        ledger,
        repo_id,
        spec_id="TB-NEWESTNOPUSH",
        spec_sha="newer",
        state="READY_FOR_REVIEW",
    )

    # TB-QUALIFIES: branch, resolved pushed sha, and a pull request URL.
    # It is the one parent of the nine outside the order taken as the stack base.
    qualifies_task = _task_at(
        ledger, repo_id, spec_id="TB-QUALIFIES", spec_sha="s", state="READY_FOR_REVIEW"
    )
    set_task_package(
        ledger,
        qualifies_task,
        "READY_FOR_REVIEW",
        branch="saffron/TB-QUALIFIES",
        pushed_sha="5" * 40,
        pr_url="https://example.invalid/TB-QUALIFIES",
    )

    candidates, refusals = build_queue(directory, repo_id, ledger, stack=True)

    reasons = {r.path.name: r.reason for r in refusals}
    assert set(reasons) == {
        "dep-notask.md",
        "dep-nopush.md",
        "dep-rejected.md",
        "dep-exhausted.md",
        "dep-nobranch.md",
        "dep-nourl.md",
        "dep-newestnopush.md",
        "dep-shortsha.md",
        "cycle-a.md",
        "cycle-b.md",
    }

    # Each cause's own wording, not only the shared remedy, so a cause
    # swapped for another sharing the same remedy still fails this test.
    assert "TB-NOTASK" in reasons["dep-notask.md"]
    assert "outside the stack order" in reasons["dep-notask.md"]
    assert "TB-NOTASK has no task recorded" in reasons["dep-notask.md"]
    assert reasons["dep-notask.md"].endswith("run it to a pull request first")

    assert "TB-NOPUSH" in reasons["dep-nopush.md"]
    assert (
        "TB-NOPUSH's newest waiting task records no pushed sha"
        in reasons["dep-nopush.md"]
    )
    assert reasons["dep-nopush.md"].endswith("run it to a pull request first")

    assert "TB-REJECTED" in reasons["dep-rejected.md"]
    assert "TB-REJECTED has no waiting task" in reasons["dep-rejected.md"]
    assert reasons["dep-rejected.md"].endswith("merge it, or rerun it")

    assert "TB-EXHAUSTED" in reasons["dep-exhausted.md"]
    assert "TB-EXHAUSTED has no waiting task" in reasons["dep-exhausted.md"]
    assert reasons["dep-exhausted.md"].endswith("merge it, or rerun it")

    assert "TB-NOBRANCH" in reasons["dep-nobranch.md"]
    assert (
        "TB-NOBRANCH's newest waiting task records no branch"
        in reasons["dep-nobranch.md"]
    )
    assert reasons["dep-nobranch.md"].endswith("run it to a pull request first")

    assert "TB-NOURL" in reasons["dep-nourl.md"]
    assert (
        "TB-NOURL's newest waiting task has no pull request URL"
        in reasons["dep-nourl.md"]
    )
    assert reasons["dep-nourl.md"].endswith("run `saffron adopt TB-NOURL <pr>` first")

    assert "TB-NEWESTNOPUSH" in reasons["dep-newestnopush.md"]
    assert (
        "TB-NEWESTNOPUSH's newest waiting task records no pushed sha"
        in reasons["dep-newestnopush.md"]
    )
    assert reasons["dep-newestnopush.md"].endswith("run it to a pull request first")

    assert (
        "TB-SHORTSHA's newest waiting task records no pushed sha"
        in (reasons["dep-shortsha.md"])
    )
    assert reasons["dep-shortsha.md"].endswith("run it to a pull request first")

    # TB-QUALIFIES has a branch, a resolved pushed sha, and a pull request
    # URL, read back by its own task_id. It is taken, not refused.
    by_id = {c.spec.id: c for c in candidates}
    assert set(by_id) == {"TB-20"}
    assert by_id["TB-20"].stack_base == StackBase(
        spec_id="TB-QUALIFIES",
        task_id=qualifies_task,
        branch="saffron/TB-QUALIFIES",
    )

    # A parent that is itself inside the stack order (here, a two-spec
    # cycle) keeps the old reason: no cause, no remedy.
    for name in ("cycle-a.md", "cycle-b.md"):
        assert "outside the stack order" in reasons[name]
        for remedy in (
            "run it to a pull request first",
            "merge it, or rerun it",
            "saffron adopt",
        ):
            assert remedy not in reasons[name]


def test_a_stack_order_refuses_a_child_whose_stack_base_pushed_nothing_in_its_latest_run(
    tmp_path, ledger
):
    """`_stack_base_candidate` refuses a newest waiting row that is
    `REBUTTAL_UNJUDGED` with no push after that state (`SA-0330`). This
    runs ahead of its pushed-sha check, so a row with no push names its
    latest run. A row resumed and pushed in the state qualifies. So does
    every other waiting state carrying an older push, since the new rule
    reads only `STALE_PUSH_STATES`.
    """
    from saffron.scheduler import (
        _MERGE_OR_RERUN,
        StackBase,
        _stack_base_candidate,
    )

    directory = _spec_dir(tmp_path)
    repo_id = _repo(ledger)

    _write_spec(
        directory,
        "dep-rebutstale.md",
        id="TB-30",
        touches=["tbs1.py"],
        depends_on=["TB-REBUTSTALE"],
    )
    _write_spec(
        directory,
        "dep-rebutnopush.md",
        id="TB-31",
        touches=["tbs2.py"],
        depends_on=["TB-REBUTNOPUSH"],
    )
    _write_spec(
        directory,
        "dep-rebutnewest.md",
        id="TB-32",
        touches=["tbs3.py"],
        depends_on=["TB-REBUTNEWEST"],
    )
    _write_spec(
        directory,
        "dep-rebutresumed.md",
        id="TB-33",
        touches=["tbs4.py"],
        depends_on=["TB-REBUTRESUMED"],
    )

    # TB-REBUTSTALE: carries a pull request, pushed while `READY_FOR_REVIEW`
    # and never pushed again after moving to `REBUTTAL_UNJUDGED`.
    stale = _task_at(
        ledger, repo_id, spec_id="TB-REBUTSTALE", spec_sha="s", state="READY_FOR_REVIEW"
    )
    set_task_package(
        ledger,
        stale,
        "READY_FOR_REVIEW",
        branch="saffron/TB-REBUTSTALE",
        pushed_sha="1" * 40,
        pr_url="https://example.invalid/stale",
    )
    ledger.set_task_state(stale, "REBUTTAL_UNJUDGED")

    # TB-REBUTNOPUSH: `REBUTTAL_UNJUDGED`, never pushed at all.
    _task_at(
        ledger,
        repo_id,
        spec_id="TB-REBUTNOPUSH",
        spec_sha="s",
        state="REBUTTAL_UNJUDGED",
    )

    # TB-REBUTNEWEST: an older, fully-qualifying row is hidden by a newer
    # `REBUTTAL_UNJUDGED` row with a stale push. The newest row decides.
    older = _task_at(
        ledger,
        repo_id,
        spec_id="TB-REBUTNEWEST",
        spec_sha="older",
        state="READY_FOR_REVIEW",
    )
    set_task_package(
        ledger,
        older,
        "READY_FOR_REVIEW",
        branch="saffron/TB-REBUTNEWEST",
        pushed_sha="2" * 40,
        pr_url="https://example.invalid/newest-older",
    )
    newer = _task_at(
        ledger,
        repo_id,
        spec_id="TB-REBUTNEWEST",
        spec_sha="newer",
        state="READY_FOR_REVIEW",
    )
    set_task_package(
        ledger,
        newer,
        "READY_FOR_REVIEW",
        branch="saffron/TB-REBUTNEWEST",
        pushed_sha="3" * 40,
        pr_url="https://example.invalid/newest-newer",
    )
    ledger.set_task_state(newer, "REBUTTAL_UNJUDGED")

    # TB-REBUTRESUMED: pushed stale, resumed, and pushed again while
    # `REBUTTAL_UNJUDGED`. The second push is current, so it qualifies.
    resumed = _task_at(
        ledger,
        repo_id,
        spec_id="TB-REBUTRESUMED",
        spec_sha="s",
        state="READY_FOR_REVIEW",
    )
    set_task_package(
        ledger,
        resumed,
        "READY_FOR_REVIEW",
        branch="saffron/TB-REBUTRESUMED",
        pushed_sha="4" * 40,
        pr_url="https://example.invalid/resumed",
    )
    ledger.set_task_state(resumed, "REBUTTING")
    ledger.set_task_state(resumed, "REBUTTAL_UNJUDGED")
    ledger.record_push(resumed, "5" * 40)

    candidates, refusals = build_queue(directory, repo_id, ledger, stack=True)
    reasons = {r.path.name: r.reason for r in refusals}

    assert set(reasons) == {
        "dep-rebutstale.md",
        "dep-rebutnopush.md",
        "dep-rebutnewest.md",
    }

    assert "TB-REBUTSTALE" in reasons["dep-rebutstale.md"]
    assert (
        "TB-REBUTSTALE's newest waiting task is REBUTTAL_UNJUDGED and its "
        "latest run pushed nothing" in reasons["dep-rebutstale.md"]
    )
    assert reasons["dep-rebutstale.md"].endswith(_MERGE_OR_RERUN)
    assert "refused" not in reasons["dep-rebutstale.md"].lower()

    assert "TB-REBUTNOPUSH" in reasons["dep-rebutnopush.md"]
    assert (
        "TB-REBUTNOPUSH's newest waiting task is REBUTTAL_UNJUDGED and its "
        "latest run pushed nothing" in reasons["dep-rebutnopush.md"]
    )
    assert reasons["dep-rebutnopush.md"].endswith(_MERGE_OR_RERUN)
    assert "records no pushed sha" not in reasons["dep-rebutnopush.md"]

    assert "TB-REBUTNEWEST" in reasons["dep-rebutnewest.md"]
    assert (
        "TB-REBUTNEWEST's newest waiting task is REBUTTAL_UNJUDGED and its "
        "latest run pushed nothing" in reasons["dep-rebutnewest.md"]
    )
    assert reasons["dep-rebutnewest.md"].endswith(_MERGE_OR_RERUN)

    by_id = {c.spec.id: c for c in candidates}
    assert set(by_id) == {"TB-33"}
    assert by_id["TB-33"].stack_base == StackBase(
        spec_id="TB-REBUTRESUMED", task_id=resumed, branch="saffron/TB-REBUTRESUMED"
    )

    # Every other waiting state still qualifies with a push recorded in an
    # earlier state: the new rule reads only `STALE_PUSH_STATES`.
    for state in ("READY_FOR_REVIEW", "APPROVED", "MERGE_TRAIN"):
        spec_id = f"TB-OLD-{state}"
        other = _task_at(
            ledger, repo_id, spec_id=spec_id, spec_sha="s", state="READY_FOR_REVIEW"
        )
        set_task_package(
            ledger,
            other,
            "READY_FOR_REVIEW",
            branch=f"saffron/{spec_id}",
            pushed_sha="6" * 40,
            pr_url=f"https://example.invalid/{spec_id}",
        )
        ledger.set_task_state(other, state)
        result = _stack_base_candidate(
            ledger, repo_id, spec_id, {other: f"https://example.invalid/{spec_id}"}
        )
        assert result == StackBase(
            spec_id=spec_id, task_id=other, branch=f"saffron/{spec_id}"
        ), state


def test_a_stack_order_refuses_a_child_whose_review_incomplete_stack_base_pushed_nothing(
    tmp_path, ledger
):
    """`_stack_base_candidate` refuses a newest waiting row that is
    `REVIEW_INCOMPLETE` with no push after that state (`SA-0330`,
    `b-e9dd4c`). The reason names the parent and `REVIEW_INCOMPLETE`. It
    says its latest run pushed nothing, never `REBUTTAL_UNJUDGED`, and
    ends on the remedy to merge it or rerun it. A row resumed and pushed
    in the state qualifies. So does a newer `READY_FOR_REVIEW` push over
    an older stale `REVIEW_INCOMPLETE` row.
    """
    from saffron.scheduler import (
        _MERGE_OR_RERUN,
        StackBase,
        _stack_base_candidate,
    )

    directory = _spec_dir(tmp_path)
    repo_id = _repo(ledger)

    _write_spec(
        directory,
        "dep-revstale.md",
        id="TB-40",
        touches=["tbs5.py"],
        depends_on=["TB-REVSTALE"],
    )
    _write_spec(
        directory,
        "dep-revnopush.md",
        id="TB-41",
        touches=["tbs6.py"],
        depends_on=["TB-REVNOPUSH"],
    )
    _write_spec(
        directory,
        "dep-revnewest.md",
        id="TB-42",
        touches=["tbs7.py"],
        depends_on=["TB-REVNEWEST"],
    )
    _write_spec(
        directory,
        "dep-revresumed.md",
        id="TB-43",
        touches=["tbs8.py"],
        depends_on=["TB-REVRESUMED"],
    )

    # TB-REVSTALE: carries a pull request, pushed while `READY_FOR_REVIEW`
    # and never pushed again after moving to `REVIEW_INCOMPLETE`.
    stale = _task_at(
        ledger, repo_id, spec_id="TB-REVSTALE", spec_sha="s", state="READY_FOR_REVIEW"
    )
    set_task_package(
        ledger,
        stale,
        "READY_FOR_REVIEW",
        branch="saffron/TB-REVSTALE",
        pushed_sha="1" * 40,
        pr_url="https://example.invalid/revstale",
    )
    ledger.set_task_state(stale, "REVIEW_INCOMPLETE")

    # TB-REVNOPUSH: carries a pull request, `REVIEW_INCOMPLETE`, never pushed at all.
    nopush = _task_at(
        ledger,
        repo_id,
        spec_id="TB-REVNOPUSH",
        spec_sha="s",
        state="READY_FOR_REVIEW",
    )
    set_task_package(
        ledger,
        nopush,
        "READY_FOR_REVIEW",
        branch="saffron/TB-REVNOPUSH",
        pr_url="https://example.invalid/revnopush",
    )
    ledger.set_task_state(nopush, "REVIEW_INCOMPLETE")

    # TB-REVNEWEST: an older, fully-qualifying row is hidden by a newer
    # `REVIEW_INCOMPLETE` row with a stale push. The newest row decides.
    older = _task_at(
        ledger,
        repo_id,
        spec_id="TB-REVNEWEST",
        spec_sha="older",
        state="READY_FOR_REVIEW",
    )
    set_task_package(
        ledger,
        older,
        "READY_FOR_REVIEW",
        branch="saffron/TB-REVNEWEST",
        pushed_sha="2" * 40,
        pr_url="https://example.invalid/revnewest-older",
    )
    newer = _task_at(
        ledger,
        repo_id,
        spec_id="TB-REVNEWEST",
        spec_sha="newer",
        state="READY_FOR_REVIEW",
    )
    set_task_package(
        ledger,
        newer,
        "READY_FOR_REVIEW",
        branch="saffron/TB-REVNEWEST",
        pushed_sha="3" * 40,
        pr_url="https://example.invalid/revnewest-newer",
    )
    ledger.set_task_state(newer, "REVIEW_INCOMPLETE")

    # TB-REVRESUMED: pushed stale, resumed, and pushed again while
    # `REVIEW_INCOMPLETE`. The second push is current, so it qualifies.
    resumed = _task_at(
        ledger,
        repo_id,
        spec_id="TB-REVRESUMED",
        spec_sha="s",
        state="READY_FOR_REVIEW",
    )
    set_task_package(
        ledger,
        resumed,
        "READY_FOR_REVIEW",
        branch="saffron/TB-REVRESUMED",
        pushed_sha="4" * 40,
        pr_url="https://example.invalid/revresumed",
    )
    ledger.set_task_state(resumed, "REVIEWING")
    ledger.set_task_state(resumed, "REVIEW_INCOMPLETE")
    ledger.record_push(resumed, "5" * 40)

    candidates, refusals = build_queue(directory, repo_id, ledger, stack=True)
    reasons = {r.path.name: r.reason for r in refusals}

    assert set(reasons) == {
        "dep-revstale.md",
        "dep-revnopush.md",
        "dep-revnewest.md",
    }

    assert "TB-REVSTALE" in reasons["dep-revstale.md"]
    assert (
        "TB-REVSTALE's newest waiting task is REVIEW_INCOMPLETE and its "
        "latest run pushed nothing" in reasons["dep-revstale.md"]
    )
    assert "REBUTTAL_UNJUDGED" not in reasons["dep-revstale.md"]
    assert reasons["dep-revstale.md"].endswith(_MERGE_OR_RERUN)

    assert "TB-REVNOPUSH" in reasons["dep-revnopush.md"]
    assert (
        "TB-REVNOPUSH's newest waiting task is REVIEW_INCOMPLETE and its "
        "latest run pushed nothing" in reasons["dep-revnopush.md"]
    )
    assert "REBUTTAL_UNJUDGED" not in reasons["dep-revnopush.md"]
    assert reasons["dep-revnopush.md"].endswith(_MERGE_OR_RERUN)

    assert "TB-REVNEWEST" in reasons["dep-revnewest.md"]
    assert (
        "TB-REVNEWEST's newest waiting task is REVIEW_INCOMPLETE and its "
        "latest run pushed nothing" in reasons["dep-revnewest.md"]
    )
    assert "REBUTTAL_UNJUDGED" not in reasons["dep-revnewest.md"]
    assert reasons["dep-revnewest.md"].endswith(_MERGE_OR_RERUN)

    by_id = {c.spec.id: c for c in candidates}
    assert set(by_id) == {"TB-43"}
    assert by_id["TB-43"].stack_base == StackBase(
        spec_id="TB-REVRESUMED", task_id=resumed, branch="saffron/TB-REVRESUMED"
    )

    # TB-REVNEWERPUSHED: an older row goes stale at `REVIEW_INCOMPLETE`, but a newer `READY_FOR_REVIEW` row pushed over it.
    # The newest row decides, and it is read directly, since an order holds at most one stack base.
    older_stale = _task_at(
        ledger,
        repo_id,
        spec_id="TB-REVNEWERPUSHED",
        spec_sha="older",
        state="READY_FOR_REVIEW",
    )
    set_task_package(
        ledger,
        older_stale,
        "READY_FOR_REVIEW",
        branch="saffron/TB-REVNEWERPUSHED",
        pushed_sha="7" * 40,
        pr_url="https://example.invalid/revnewerpushed-older",
    )
    ledger.set_task_state(older_stale, "REVIEW_INCOMPLETE")
    newer_pushed = _task_at(
        ledger,
        repo_id,
        spec_id="TB-REVNEWERPUSHED",
        spec_sha="newer",
        state="READY_FOR_REVIEW",
    )
    set_task_package(
        ledger,
        newer_pushed,
        "READY_FOR_REVIEW",
        branch="saffron/TB-REVNEWERPUSHED",
        pushed_sha="8" * 40,
        pr_url="https://example.invalid/revnewerpushed-newer",
    )
    result = _stack_base_candidate(
        ledger,
        repo_id,
        "TB-REVNEWERPUSHED",
        {newer_pushed: "https://example.invalid/revnewerpushed-newer"},
    )
    assert result == StackBase(
        spec_id="TB-REVNEWERPUSHED",
        task_id=newer_pushed,
        branch="saffron/TB-REVNEWERPUSHED",
    )


def test_a_stack_order_names_a_kept_adopts_untrusted_push_and_the_adopt_remedy(
    tmp_path, ledger
):
    """`_stack_base_candidate`'s stale-row refusal names a head a kept
    `saffron adopt` recorded untrusted (b-10db37). A newest waiting row in
    either `STALE_PUSH_STATES` state, with `pushed_in_state` `None` and a
    resolved `pushed_sha`, gets a new cause and its own adopt remedy.
    Any other stale row keeps the base cause and `_MERGE_OR_RERUN`. Five
    row shapes drive each of the two states, ten children in one scan.
    """
    from saffron.scheduler import _MERGE_OR_RERUN, _stack_base_candidate

    directory = _spec_dir(tmp_path)
    repo_id = _repo(ledger)

    def _adopted_row(dep_id, sha):
        """`READY_FOR_REVIEW` with a trusted push and url, then adopted
        untrusted once it goes stale."""
        row = _task_at(
            ledger, repo_id, spec_id=dep_id, spec_sha="s", state="READY_FOR_REVIEW"
        )
        set_task_package(
            ledger,
            row,
            "READY_FOR_REVIEW",
            branch=f"saffron/{dep_id}",
            pushed_sha="1" * 40,
            pr_url=f"https://example.invalid/{dep_id}-first",
        )
        ledger.set_task_state(row, state)
        ledger.adopt_pull_request(row, f"https://example.invalid/{dep_id}-adopted")
        ledger.record_push(row, sha, trusted=False)
        return row

    def _bare_adopted_row(dep_id, sha):
        """Adopted untrusted in the stale state, over no earlier push."""
        row = _task_at(ledger, repo_id, spec_id=dep_id, spec_sha="s", state=state)
        ledger._db.execute(
            "UPDATE tasks SET branch = ? WHERE task_id = ?", (f"saffron/{dep_id}", row)
        )
        ledger._db.commit()
        ledger.adopt_pull_request(row, f"https://example.invalid/{dep_id}-adopted")
        ledger.record_push(row, sha, trusted=False)
        return row

    def _nopush_row(dep_id):
        """Never pushed at all, in the stale state from creation."""
        return _task_at(ledger, repo_id, spec_id=dep_id, spec_sha="s", state=state)

    def _earlier_push_row(dep_id):
        """Pushed, with a url, while `READY_FOR_REVIEW`, then moved to the
        stale state with no further push. A trusted push recorded in an
        earlier state, not adopted."""
        row = _task_at(
            ledger, repo_id, spec_id=dep_id, spec_sha="s", state="READY_FOR_REVIEW"
        )
        set_task_package(
            ledger,
            row,
            "READY_FOR_REVIEW",
            branch=f"saffron/{dep_id}",
            pushed_sha="2" * 40,
            pr_url=f"https://example.invalid/{dep_id}",
        )
        ledger.set_task_state(row, state)
        return row

    def _unresolved_adopted_row(dep_id):
        """Adopted, but with an untrusted push whose sha never resolves."""
        row = _task_at(ledger, repo_id, spec_id=dep_id, spec_sha="s", state=state)
        ledger.adopt_pull_request(row, f"https://example.invalid/{dep_id}-adopted")
        ledger.record_push(row, "abc", trusted=False)
        return row

    # Kind 1 adopts over an earlier push, kind 2 over none (64-hex sha).
    # Kind 3, 4 and 5 keep the base cause and `_MERGE_OR_RERUN`.
    kinds = {
        1: ("adopted", lambda dep_id: _adopted_row(dep_id, "a" * 40)),
        2: ("adopted", lambda dep_id: _bare_adopted_row(dep_id, "b" * 64)),
        3: ("base", _nopush_row),
        4: ("base", _earlier_push_row),
        5: ("base", _unresolved_adopted_row),
    }
    dep_ids: dict[str, tuple[str, str, str]] = {}
    for state in ("REBUTTAL_UNJUDGED", "REVIEW_INCOMPLETE"):
        tag = "RU" if state == "REBUTTAL_UNJUDGED" else "RI"
        for n, (outcome, seed) in kinds.items():
            dep_id = f"TB{tag}-{n}"
            child_id = f"TB{tag}C-{n}"
            seed(dep_id)
            dep_ids[child_id] = (dep_id, state, outcome)
            _write_spec(
                directory,
                f"{child_id}.md",
                id=child_id,
                touches=[f"{child_id.lower()}.py"],
                depends_on=[dep_id],
            )

    candidates, refusals = build_queue(directory, repo_id, ledger, stack=True)
    reasons = {r.path.name: r.reason for r in refusals}

    assert not candidates
    assert len(reasons) == 10

    for child_id, (dep_id, state, outcome) in dep_ids.items():
        reason = reasons[f"{child_id}.md"]
        assert reason.count(" — ") == 1
        if outcome == "adopted":
            tail = (
                f"{dep_id}'s newest waiting task is {state} and its latest "
                "push was adopted and is untrusted, so merge it, or run "
                f"`saffron adopt {dep_id} <pr>` once its head re-gates green"
            )
            assert reason.endswith(tail)
            result = _stack_base_candidate(ledger, repo_id, dep_id, {})
            assert result == (
                f"{dep_id}'s newest waiting task is {state} and its latest "
                "push was adopted and is untrusted",
                f"merge it, or run `saffron adopt {dep_id} <pr>` once its "
                "head re-gates green",
            )
        else:
            tail = (
                f"{dep_id}'s newest waiting task is {state} and its latest "
                "run pushed nothing, so merge it, or rerun it"
            )
            assert reason.endswith(tail)
            assert "adopted" not in reason
            result = _stack_base_candidate(ledger, repo_id, dep_id, {})
            assert result == (
                f"{dep_id}'s newest waiting task is {state} and its latest "
                "run pushed nothing",
                "merge it, or rerun it",
            )
            assert result[1] == _MERGE_OR_RERUN


def test_a_stack_order_stacks_on_one_earlier_pull_request_and_refuses_a_spec_naming_another(
    tmp_path, ledger
):
    """A stack has at most one stack base: the lowest qualifying id, as a
    string, over three arrangements in their own repos (`SA-0267`).

    Arrangement 1 has two qualifying parents. Arrangement 2 has the lower
    id's only namer refused by gate 0. Arrangement 3 has the lower id's
    only namer stuck on a second, unresolvable dependency. Each arrangement
    is commented below.
    """
    from saffron.scheduler import StackBase

    def _qualifying_task(repo_id, parent_id, digit):
        task_id = _task_at(
            ledger, repo_id, spec_id=parent_id, spec_sha="s", state="READY_FOR_REVIEW"
        )
        set_task_package(
            ledger,
            task_id,
            "READY_FOR_REVIEW",
            branch=f"saffron/{parent_id}",
            pushed_sha=str(digit) * 40,
            pr_url=f"https://example.invalid/{parent_id}",
        )
        return task_id

    # Arrangement 1: two parents qualify. The lower id's dependent, and an
    # unrelated spec with no deps, both carry the chosen base.
    root = tmp_path / "arr1"
    root.mkdir()
    directory = _spec_dir(root)
    repo_id = _repo(ledger, origin="/arr1")
    # The higher id's task is older, so a task_id tie-break picks the wrong one.
    _qualifying_task(repo_id, "TB-B1", 2)
    lo_task = _qualifying_task(repo_id, "TB-A1", 1)
    _write_spec(
        directory,
        "dep-a.md",
        id="TB-101",
        touches=["depa1.py"],
        depends_on=["TB-A1"],
    )
    _write_spec(
        directory,
        "dep-b.md",
        id="TB-102",
        touches=["depb1.py"],
        depends_on=["TB-B1"],
    )
    _write_spec(directory, "plain.md", id="TB-103", touches=["plaina.py"])

    candidates, refusals = build_queue(directory, repo_id, ledger, stack=True)

    base = StackBase(spec_id="TB-A1", task_id=lo_task, branch="saffron/TB-A1")
    by_id = {c.spec.id: c for c in candidates}
    assert set(by_id) == {"TB-101", "TB-103"}
    assert by_id["TB-101"].stack_base == base
    assert by_id["TB-103"].stack_base == base

    depb1_reason = next(r.reason for r in refusals if r.path.name == "dep-b.md")
    assert "depends_on TB-B1 is outside" in depb1_reason
    assert "TB-A1 is already this batch's stack base" in depb1_reason
    assert "merge it first" in depb1_reason
    assert "run the spec in a later stack batch" in depb1_reason

    # Arrangement 2: the lower id's only namer is refused by gate 0, so
    # the higher id becomes the order's sole stack base.
    root = tmp_path / "arr2"
    root.mkdir()
    directory = _spec_dir(root)
    repo_id = _repo(ledger, origin="/arr2")
    _qualifying_task(repo_id, "TB-A2", 3)
    hi_task = _qualifying_task(repo_id, "TB-B2", 4)
    _write_spec(
        directory,
        "refused.md",
        id="TB-104",
        touches=["prot2.py"],
        depends_on=["TB-A2"],
    )
    _write_spec(
        directory,
        "dep-b2.md",
        id="TB-105",
        touches=["depb2.py"],
        depends_on=["TB-B2"],
    )

    candidates, refusals = build_queue(
        directory, repo_id, ledger, protected=["prot2.py"], stack=True
    )

    by_id = {c.spec.id: c for c in candidates}
    assert set(by_id) == {"TB-105"}
    assert by_id["TB-105"].stack_base == StackBase(
        spec_id="TB-B2", task_id=hi_task, branch="saffron/TB-B2"
    )
    assert any(r.path.name == "refused.md" for r in refusals)

    # Arrangement 3: the lower id's only namer is stuck on a second,
    # unresolvable dependency, so no taken spec ever names it.
    root = tmp_path / "arr3"
    root.mkdir()
    directory = _spec_dir(root)
    repo_id = _repo(ledger, origin="/arr3")
    _qualifying_task(repo_id, "TB-A3", 5)
    _qualifying_task(repo_id, "TB-B3", 6)
    _write_spec(
        directory,
        "dep-a3.md",
        id="TB-106",
        touches=["depa3.py"],
        depends_on=["TB-A3", "TB-GHOST"],
    )
    _write_spec(
        directory,
        "dep-b3.md",
        id="TB-107",
        touches=["depb3.py"],
        depends_on=["TB-B3"],
    )
    _write_spec(directory, "plain3.md", id="TB-108", touches=["plainc.py"])

    candidates, refusals = build_queue(directory, repo_id, ledger, stack=True)

    assert [c.spec.id for c in candidates] == ["TB-108"]
    assert candidates[0].stack_base is None

    depb3_reason = next(r.reason for r in refusals if r.path.name == "dep-b3.md")
    assert "TB-A3" in depb3_reason
    assert "TB-B3" in depb3_reason
    assert "merge it first" in depb3_reason


# ---------------------------------------------------------------------- smoke


def test_saffron_queue_smoke_reproduces_this_repos_measured_queue(tmp_path, ledger):
    """Re-measured 2026-12-01 for SA-0466 and SA-0467. Sets: SA-0338-0343, 0350-0356, 0360-0365,
    0368-0369, 0371-0378, 0380-0381, 0384-0390, 0393-0396, 0399-0411, 0414-0419,
    0421-0427, 0429-0432, 0444-0446, 0455-0458, 0462-0464, 0466-0467. Taken: the pinned
    candidates, which now hold SA-0444-0445, SA-0456-0458, SA-0462-0464 and SA-0466-0467.

    Re-measured 2026-09-25, a hundred-and-first time: the spec loop's run 17
    retired `SA-0141` (#520) to `done/`, so `SA-0142` is the one candidate.
    Every other spec of b-792ab2's chain is still refused on its parent.

    Re-measured 2026-09-25, a hundredth time: `SA-0177` queued for backlog item
    b-792ab2, split from `SA-0167` on size. It builds the ledger's `stack_finishes`
    table and its two methods. It declares `depends_on: [SA-0174]`, so it is refused.
    `SA-0167` now declares `depends_on: [SA-0177]`. The candidates are unmoved.

    Re-measured 2026-09-25, a ninety-ninth time: `SA-0176` queued for
    backlog item b-792ab2, split from `SA-0160` on size. It builds core's
    spec writer prompt, its extraction turn prompt and their fill. It
    declares `depends_on: [SA-0150]`, so it is refused. `SA-0160` now
    declares `depends_on: [SA-0176]`. The candidates are unmoved.

    Re-measured 2026-09-25, a ninety-eighth time: `SA-0175` queued for
    backlog item b-792ab2, split from `SA-0156` when ADR 7 made the spec
    review's prompt core's. It builds the session, its extraction turn and
    core's prompt. It declares `depends_on: [SA-0169]`, so it is refused.
    `SA-0156` now declares `depends_on: [SA-0175]`. The candidates are
    unmoved.

    Re-measured 2026-09-25, a ninety-seventh time: the spec loop's run 16
    retired `SA-0133` to `SA-0139` to `done/`. `SA-0142`'s parent `SA-0136`
    is among them, so `SA-0142` is a candidate beside `SA-0141`. Every other
    spec of b-792ab2's chain is still refused on a parent that has not run.

    Re-measured 2026-09-25, a ninety-sixth time: fourteen specs queued
    for backlog item b-792ab2, the stack batch's build steps 6 to 9. They
    are `SA-0150`, `SA-0151`, `SA-0152`, `SA-0160`, `SA-0161`, `SA-0162`,
    `SA-0164`, `SA-0165`, `SA-0167`, `SA-0168`, `SA-0169`, `SA-0170`,
    `SA-0173` and `SA-0174`. They cover the spec writer and its revision
    rounds, the follow-ups and their layers, the finishing layer and the
    stack view. Each declares a parent in the same chain that has not run,
    so each is refused. `SA-0156` now declares `depends_on: [SA-0169]`.
    The candidates are unmoved.

    Re-measured 2026-09-23, a ninety-fifth time: `SA-0156` queued for
    backlog item b-792ab2, step 6's third spec. It builds the spec review
    session and the mint that `saffron batch --stack` passes, and runs each
    cell on the task its review is recorded on. It declares
    `depends_on: [SA-0155]`, so it is refused, since `SA-0155` has not run.
    The candidates are unmoved.

    Re-measured 2026-09-23, a ninety-fourth time: `SA-0159` queued for
    backlog item b-792ab2, split from `SA-0147`. It keeps the names each gate
    of a run's baseline collected. It declares `depends_on: [SA-0157]`, so it
    is refused, since `SA-0157` has not run. `SA-0147` now declares
    `depends_on: [SA-0159, SA-0138]`. The candidates are unmoved.

    Re-measured 2026-09-23, a ninety-third time: `SA-0157` queued for
    backlog item b-792ab2, split from `SA-0154` to keep its size under the
    margin. It wires the end review into `saffron batch --stack`, with a
    reserve of a quarter of `--budget`. It declares `depends_on: [SA-0154]`,
    so it is refused, since `SA-0154` has not run. The candidates are
    unmoved.

    Re-measured 2026-09-23, a ninety-second time: `SA-0155` queued for
    backlog item b-792ab2, step 6's second spec. It mints each reviewed
    spec's task before its review and records the review as facts on it. It
    declares `depends_on: [SA-0149]`, so it is refused, since `SA-0149` has
    not run. The candidates are unmoved.

    Re-measured 2026-09-23, a ninety-first time: `SA-0149` queued for
    backlog item b-792ab2, step 6 of its build order. It reads a spec
    review's findings block and routes each spec in a stack batch on it. It
    declares `depends_on: [SA-0148]`, so it is refused, since `SA-0148` has
    not run. The candidates are unmoved.

    Re-measured 2026-09-23, a ninetieth time: `SA-0148` queued for
    backlog item b-792ab2, step 5 of its build order. A rate limit in a
    stack batch waits for the window and runs the same spec again. It
    declares `depends_on: [SA-0147]`, so it is refused, since `SA-0147` has
    not run. The candidates are unmoved.

    Re-measured 2026-09-23, an eighty-ninth time: `SA-0147` queued for
    backlog item b-792ab2, step 4. It qualifies the end review's findings in
    host code. It declares `depends_on: [SA-0154]`, so it is refused, since
    `SA-0154` has not run. The candidates are unmoved.

    Re-measured 2026-09-23, an eighty-eighth time: `SA-0154` queued for
    backlog item b-792ab2, the third of three for step 3's end review. It
    adds the join lens and a layer's critic cell, and runs the whole end
    review in one call, which `SA-0157` wires into `saffron batch --stack`.
    It declares `depends_on: [SA-0153]`, so it
    is refused, since `SA-0153` has not run. The candidates are unmoved.

    Re-measured 2026-09-23, an eighty-seventh time: `SA-0153` queued for
    backlog item b-792ab2, the second of three for step 3's end review. It
    runs the end-review lenses over a stack, top down within a reserve, and
    records each layer's end review. It declares `depends_on: [SA-0146]`, so
    it is refused, since `SA-0146` has not run. The candidates are unmoved.

    Re-measured 2026-09-23, an eighty-sixth time: `SA-0146` queued for
    backlog item b-792ab2, the first of three for step 3's end review. It
    builds the Spec and Standards end-review lenses and fills their fields
    from the ledger. It declares `depends_on: [SA-0145]`, so it is refused,
    since `SA-0145` has not run. The candidates are unmoved.

    Re-measured 2026-09-23, an eighty-fifth time: `SA-0145` queued for
    backlog item b-792ab2, the last of four for a stack batch. It records
    each layer in a `stack_layers` table the fold rebuilds. It declares
    `depends_on: [SA-0144]`, so it is refused, since `SA-0144` has not run.
    The candidates are unmoved.

    Re-measured 2026-09-23, an eighty-fourth time: `SA-0143` and `SA-0144`
    queued for backlog item b-792ab2, the second and third of four for a
    stack batch. `SA-0143` hands each task its predecessor's branch, and
    `SA-0144` adds the `--stack` flags. `SA-0142` now declares
    `depends_on: [SA-0136]`, so `SA-0143`'s tree holds both chains. It moves
    from the candidates to the refusals, since `SA-0136` has not run.
    `SA-0143` depends on `SA-0142`, and `SA-0144` on `SA-0143`, so both are
    refused too.

    Re-measured 2026-09-23, an eighty-third time: `SA-0142` queued for
    backlog item b-792ab2, the first of three for a stack batch's order. It
    edits `saffron/scheduler.py` and `tests/test_scheduler.py`, which no
    queued spec touches, and declares no `depends_on`. At priority 1 it sorts
    after `SA-0140` by filename, so it is the second of six candidates. The
    refusals are unmoved.

    Re-measured 2026-09-25, an eighty-second time: the spec loop's run 16
    retired `SA-0133` to `SA-0139` to `done/`. `SA-0141` depends on
    `SA-0133`, `SA-0138`, `SA-0139` and `SA-0140`, which `done/` now
    satisfies, so it is the one candidate and nothing is refused.

    Re-measured 2026-09-23, an eighty-first time: the spec loop's run 16
    retired `SA-0140` (#501) and `SA-0129` (#502, taken by hand) to `done/`.
    `SA-0134` depends on `SA-0129`, which `done/` now satisfies, so it is a
    candidate.

    Re-measured 2026-09-23, an eightieth time: `SA-0141` queued for
    backlog item b-4e0868, which sends REBUT's two structured turns a schema
    through the SDK's `output_format`. It edits files `SA-0133`, `SA-0138`,
    `SA-0139` and `SA-0140` also touch, so it declares all four in
    `depends_on`. It is refused on that, since none has run. The candidates
    are unmoved.

    Re-measured 2026-09-23, a seventy-ninth time: the spec loop's run 16
    moved `SA-0133` onto `SA-0139`, since both edit
    `saffron/phases/implement.py`, `tests/test_implement.py` and
    `tests/test_session.py`. It is refused on that, since `SA-0139` has not
    run, and leaves the candidates.

    Re-measured 2026-09-23, a seventy-eighth time: `SA-0138` queued for
    backlog item b-19b255, which counts a vacuity probe killed only when a
    test the diff adds fails. It edits `saffron/cell/session.py` and
    `tests/test_session.py`, which `SA-0133` also touches, so it declares
    `depends_on: [SA-0133]`. It is refused on that, since `SA-0133` has not
    run. The candidates are unmoved.

    Re-measured 2026-09-23, a seventy-seventh time: `SA-0139` queued for
    backlog item b-6377cf, a `witness` survivor at base that the baseline no
    longer cancels. It also edits `saffron/phases/implement.py`,
    `tests/test_implement.py` and `tests/test_session.py`, which `SA-0133`
    touches too. Overlap refuses only against an open pull request, so both
    stay candidates, and it declares no `depends_on`. At priority 2 it is the
    fourth of five candidates. The refusals are unmoved.

    Re-measured 2026-09-23, a seventy-sixth time: `SA-0140` queued for
    backlog item b-8487de. The SDK gets the system prompt as a file, and a
    verdict session that never started ends REBUT `GATE_ERROR`. It edits
    `images/agent_runner.py`, `saffron/phases/rebut.py` and
    `tests/test_agent_runner.py`, which no queued spec touches, and declares
    no `depends_on`. At priority 1 it is the first of four candidates. The
    refusals are unmoved.

    Re-measured 2026-09-23, a seventy-fifth time: `SA-0137` queued for
    backlog item b-a9ee32, a pin on `attr.tree` in `git_argv`. It edits
    `saffron/cell/worktree.py` and `tests/test_worktree.py`, which no queued
    spec touches, and declares no `depends_on`. At priority 2 it is the
    second of three candidates. The refusals are unmoved.

    Re-measured 2026-09-23, a seventy-fourth time: `SA-0135` and `SA-0136`
    queued for backlog item b-602d00, the second and third of three.
    `SA-0135` adds the `consumes:` field and refuses a task whose entry does
    not resolve at its tree base. `SA-0136` refuses a malformed entry at
    load and an unreadable one before the cell. Each stacks on the one
    before, so `SA-0135` declares `depends_on: [SA-0134]` and `SA-0136`
    declares `depends_on: [SA-0135]`. Both are refused on that, since
    neither parent has run. The candidates are unmoved.

    Re-measured 2026-09-23, a seventy-third time: the spec loop's run 15
    retired `SA-0125`, `SA-0126`, `SA-0127`, `SA-0128`, `SA-0130` and
    `SA-0131` to `done/`. `SA-0129` and `SA-0133` depend on `SA-0128`, which
    `done/` now satisfies, so both are candidates. `SA-0134` is still refused
    on `SA-0129`.

    Re-measured 2026-09-22, a seventy-second time: `SA-0134` queued for
    backlog item b-602d00, a reader that says whether a tree base holds a
    path or a name. It is the first of two, and `SA-0135` wires it in. It
    edits `saffron/repos/mirror.py` and `tests/test_mirror.py`, which no
    queued spec touches. It declares `depends_on: [SA-0129]`, because its
    child edits `saffron/intake.py` after `SA-0129`. It is refused on that,
    since `SA-0129` has not run. The candidates are unmoved.

    Re-measured 2026-09-22, a seventy-first time: `SA-0133` queued for
    backlog item b-864a4d, a digest of each session's request and of the
    task's `CLAUDE.md` in the event log. It edits the cell session, the
    event table and `tests/test_session.py`, which `SA-0126` and `SA-0128`
    edit too, so it declares `depends_on: [SA-0128]`. It is refused on that,
    since `SA-0128` has not run. The candidates are unmoved.

    Re-measured 2026-09-22, a seventieth time: `SA-0131` queued for
    backlog item b-111c56, a parent merged by hand after `EXHAUSTED`. It
    edits the scheduler and the CLI, which no queued spec touches, so it
    declares no `depends_on`. It shares `SA-0130`'s priority and sorts after
    it on id, so it is candidate 4 of 4. The refusals are unmoved.

    Re-measured 2026-09-22, a sixty-ninth time: `SA-0130` queued for
    backlog item b-2dea1c, the IMPLEMENT prompt saying who runs wrong versions
    of the change. It edits `implement.md` and `tests/test_context.py`, which no
    queued spec touches, so it declares no `depends_on`. It sorts after
    `SA-0125` on priority and is candidate 3 of 3. The refusals are unmoved.

    Re-measured 2026-09-22, a sixty-eighth time: `SA-0123` (item
    b-fd1468) and `SA-0124` (item 171) merged and retire to `done/`. `SA-0123`
    was candidate 1, and `SA-0124` was refused on its `depends_on`. The
    candidates are `SA-0127` then `SA-0125`, and the refusals `SA-0126`,
    `SA-0128` and `SA-0129`.

    Re-measured 2026-09-22, a sixty-seventh time: `SA-0129` queued for
    backlog item b-db95e1, `driver.py check` refusing a spec whose declared
    estimate, priced in tokens, sits within 20% of its `size` ceiling. It
    reads `SA-0128`'s token ceilings and rate, so it declares
    `depends_on: [SA-0128]`. It is refused on that, since `SA-0128` has not
    run. The candidates are unmoved.

    Re-measured 2026-09-22, a sixty-sixth time: `SA-0128` queued for
    backlog item b-89ec93, `size` counting tokens rather than lines. It edits
    `tests/test_session.py`, which `SA-0126` edits too, so it declares
    `depends_on: [SA-0126]`. It is refused on that, since `SA-0126` has not
    run. The candidates are unmoved.

    Re-measured 2026-09-22, a sixty-fifth time: `SA-0126` queued for
    backlog item b-36b551, the salvage turn for a wall cut. It edits the cell
    session and the event table, which `SA-0125` edits too, so it declares
    `depends_on: [SA-0125]`. It is refused on that, since `SA-0125` has not
    run. The candidates are unmoved.

    Re-measured 2026-09-22, a sixty-fourth time: `SA-0125` queued for
    backlog item b-408cf5, the plan checkpoint refusing only where `size`
    blocks. It edits the checkpoint, the suite and the cell session, which
    no queued spec touches, so it declares no `depends_on`. It sorts after
    `SA-0127` on priority and is candidate 3 of 3.

    Re-measured 2026-09-22, a sixty-third time: `SA-0127` queued for
    backlog items 50 and 51, the `tests` gate reporting what became of each
    handed name. It edits the gate contract and `revert`, which no queued
    spec touches, so it declares no `depends_on` and is candidate 2 of 2.

    Re-measured 2026-09-22, a sixty-second time: `SA-0124` queued for
    backlog item 171, the diff stat in the ledger and the record. It edits
    `ledger.py` and two of its test files, which `SA-0123` edits too, so it
    declares `depends_on: [SA-0123]`. It is refused on that, since `SA-0123`
    has not run. The candidates are unmoved.

    Re-measured 2026-09-22, a sixty-first time: `SA-0123` queued for
    backlog item b-fd1468, the half that routes the write methods through
    `_apply`. Nothing else is queued, so it overlaps nothing, declares no
    `depends_on`, and is the one candidate. Nothing is refused.

    Re-measured 2026-09-22, a sixtieth time: the spec loop's run 13
    merged `SA-0119` (#431), `SA-0120` (#434), `SA-0122` (#436), `SA-0118`
    (#433) and `SA-0121` (#435), and all five retire to `done/`. Nothing is
    queued, so both lists are empty.

    Re-measured 2026-09-21, a fifty-ninth time: `SA-0121` and `SA-0122`
    queued together. `SA-0121` takes item 89's remainder, the two copies of
    `DIFF_FLAGS` in `harness/recovery.py` and `tests/test_package.py`. It
    overlaps nothing and declares no `depends_on`, so it is candidate 3 of 3.
    `SA-0122` takes item b-e403c1, the `probes.json` entry shape written twice.
    It declares `depends_on: [SA-0120]` and is refused on that.

    Re-measured 2026-09-21, a fifty-eighth time: `SA-0120` queued for
    backlog item b-2750d5, the half that applies each criterion probe and runs
    its criterion's witness over it. It edits `session.py` and its tests, which
    `SA-0119` edits too, so it declares `depends_on: [SA-0119]`. It is refused
    on that, since `SA-0119` has not run. The candidates are unmoved.

    Re-measured 2026-09-21, a fifty-seventh time: `SA-0118` queued for
    backlog item 103, the two attribute sources no override reaches. Its
    touches are `worktree.py` and its tests, which `SA-0119` forbids, so the
    two do not overlap. Neither declares `depends_on`, and both are candidates.
    Nothing is refused.

    Re-measured 2026-09-21, a fifty-sixth time: `SA-0119` queued for
    backlog item b-461729, the two rules that decide where a vacuity probe is
    applied, with item b-a70ec1 folded in. It edits `probe.py`, `session.py`,
    the lens-corpus driver and their tests, and nothing else is queued. So it
    has no `depends_on` and is the one candidate. Nothing is refused.

    Re-measured 2026-09-21, a fifty-fifth time: the spec loop's run 11
    merged `SA-0113` (#403), `SA-0114` (#404) and `SA-0115` (#406), and all
    three retire to `done/`. Nothing is queued, so both lists are empty.

    Re-measured 2026-09-21, a fifty-fourth time: the spec loop's run 12
    merged `SA-0117` (#418) and `SA-0116` (#416), and both retire to `done/`.
    `SA-0117` leaves the candidates. `SA-0116` leaves the refusals, where it
    waited on `SA-0115`. The three run 11 specs are unmoved.

    Re-measured 2026-09-20, a fifty-third time: `SA-0117` queued for
    backlog item b-fd1468, the fold that patches the rows the ledger's write
    methods make. It edits `ledger.py`, `record/fold.py` and their tests, which
    nothing else queued touches, so it has no `depends_on`. It joins the
    candidates at priority 1, after `SA-0113` by id and ahead of `SA-0114`.
    The refusals are unmoved.

    Re-measured 2026-09-20, a fifty-second time: `SA-0116` queued for
    backlog item b-7d3810, the four edits the commit that adds a spec owes to
    four other files. It edits the same two files as `SA-0114` and `SA-0115`,
    the spec loop's `driver.py` and `tests/test_spec_loop_driver.py`, so it
    declares `depends_on: [SA-0115]` — the later of the two — and is refused:
    that parent has no task at its current `spec_sha`. The candidates are
    unmoved, and the refusals are now two links of one chain.

    Re-measured 2026-09-20, a fifty-first time: `SA-0115` queued for the
    directory half of backlog item b-b69bb6, the tests that enumerate a
    directory a spec adds a file to. It edits the same two files as `SA-0114`,
    the spec loop's `driver.py` and `tests/test_spec_loop_driver.py`, so it
    declares `depends_on: [SA-0114]` and is refused: that parent has no task at
    its current `spec_sha`. The candidates are unmoved, and this is the
    seventeenth anchor's shape again, one link long.

    Re-measured 2026-09-20, a fiftieth time: `SA-0114` queued for the
    citation half of backlog item b-b69bb6, the `file:line` a spec review
    resolves by eye. It edits the spec loop's `driver.py` and
    `tests/test_spec_loop_driver.py`, which nothing else queued touches, so it
    has no `depends_on`. It joins `SA-0113` in the candidates, after it by
    priority. Nothing is refused. Its review cut the item's directory half out
    of it, which moves no `touches` entry and so no candidate.

    Re-measured 2026-09-20, a forty-ninth time: `SA-0113` queued for
    backlog item b-2750d5, the edit no session names for an acceptance claim.
    It edits `review.py`, `session.py`, two new prompt files and three test
    files, and nothing else is queued, so it has no `depends_on` and is the
    one candidate. Nothing is refused.

    Re-measured 2026-09-19, a forty-eighth time: the spec loop's run 10
    merged `SA-0111` (#381) and `SA-0112` (#382), and both retire to `done/`.
    Nothing is queued, so the candidate list is empty. The glob check below
    survives that: a glob that recursed into `done/` would offer the thirty-odd
    specs the precondition counts, and an empty list is the only thing they
    cannot produce.

    Re-measured 2026-09-19, a forty-seventh time: the spec loop's run 9
    merged `SA-0109` (#375) and `SA-0110` (#377), and both retire to `done/`.
    `SA-0111` and `SA-0112` are what is left, in that order.

    Re-measured 2026-09-19, a forty-sixth time: `SA-0112` queued for
    backlog item b-281f0a, the ceilings comparison no command judges. It edits
    the spec loop's `driver.py` and `tests/test_spec_loop_driver.py`, which
    nothing else queued touches, so it has no `depends_on` and joins the
    candidates last — priority 3, tied with `SA-0110` and after it by filename.

    Re-measured 2026-09-19, a forty-fifth time: `SA-0111` queued for
    backlog item 97's record half, the head a merging pull request is at. It
    edits `ledger.py` and `reconcile.py` and their tests, none of which
    anything else queued touches, so it has no `depends_on` and joins the
    candidates between `SA-0109` and `SA-0110` — priority 2, and ties run by
    filename.

    Re-measured 2026-09-19, a forty-fourth time: `SA-0110` queued for
    backlog item b-9ff0fd, the ADR record kind. It edits only `records/` and
    `tests/records/`, which nothing else queued touches, so it has no
    `depends_on` and joins the candidates after `SA-0109`.

    Re-measured 2026-09-19, a forty-third time: the spec loop's run 8 merged
    `SA-0101`, `SA-0102`, `SA-0107`, `SA-0108` and `SA-0106` (#351, #360, #355,
    #366, #353), and all five retire to `done/`. `SA-0109`'s parent `SA-0102` is
    merged, so it is the one candidate and nothing is refused.

    Re-measured 2026-09-18, a forty-second time: `SA-0109` queued for
    backlog item 117, the adequacy probe no task runs. It edits `session.py`
    and `test_session.py`, so it stacks on `SA-0102`, the tail of that chain,
    and is refused until `SA-0102` has a task. The candidates are unmoved.

    Re-measured 2026-09-18, a forty-first time: `SA-0107` and `SA-0108` queued
    for backlog item b-946f03 and Appendix T, the emitter reopened on
    the RATIONALE's own revisit clause. `SA-0107` creates two files and edits
    none, so it has no `depends_on` and joins the candidates at priority 2, after
    `SA-0101` by id. `SA-0108` is refused, and the refusal is correct: it stacks
    on `SA-0107`, which has no task at its current `spec_sha`. This is the
    seventeenth anchor's shape.

    Re-measured 2026-09-18, a fortieth time: the spec loop's run 7 merged
    `SA-0104`, `SA-0099`, `SA-0100`, `SA-0103` and `SA-0105` (#335, #338, #339,
    #342, #340), and all five retire to `done/`. `SA-0101`'s parent `SA-0099` is
    done, so it joins the candidates ahead of `SA-0106` by priority. `SA-0102`
    stays refused on `SA-0101`.

    Re-measured 2026-09-17, a thirty-ninth time: `SA-0106` queued for
    backlog item b-d6bff7, the batch's one scan. It edits `batch.py` and `cli.py`,
    which nothing else queued touches, so it has no `depends_on` and joins the
    candidates last, at priority 3 and after `SA-0105` by id.

    Re-measured 2026-09-17, a thirty-eighth time: `SA-0105` queued for
    backlog item 176, `mirror.diff_stat`'s bare read. Only it edits `mirror.py`,
    so it has no `depends_on` and joins the candidates last, at priority 3.

    Re-measured 2026-09-17, a thirty-seventh time: `SA-0104` queued for
    backlog item 154, the mutant write that cannot carry a file over 96 KiB. It
    edits `worktree.py`, which nothing else queued touches, so it has no
    `depends_on` and leads the candidates at priority 1.

    Re-measured 2026-09-17, a thirty-sixth time: `SA-0093`, `SA-0094`,
    `SA-0096` and `SA-0097` merged (PRs #303, #305, #320, #321) and retire to
    `done/`. `SA-0099` was refused on `SA-0094`, so it joins the candidates;
    `SA-0101` and `SA-0102` stay refused down its chain, `SA-0103` on `SA-0100`.

    Re-measured 2026-09-17, a thirty-fifth time: `SA-0098` merged as PR #323
    and is retired to `done/`, so it leaves the candidates. The refusals are
    unchanged: `SA-0101` named it as a second `depends_on`, and is still refused
    on its first, `SA-0099`.

    Re-measured 2026-09-17, a thirty-fourth time: five specs queued for
    backlog items 164 to 167 and 43, the observability gaps an inventory of what
    one execution can be seen through turned up. They form **two chains**, and
    only the head of one is a candidate.

    `SA-0100` (item 165, a task that never packaged reaching no index row) edits
    `saffron/task.py` and a `tests/test_task.py` that does not exist yet. Nothing
    else queued touches either, so it has `depends_on: []` and joins the
    candidates last — priority 2, and ties run by id. `SA-0103` (item 167, the
    unread `EventLog.failed`) stacks on it, because the reader belongs in the
    same closure at `task.py:251` and its witness goes in the file `SA-0100`
    creates.

    The other chain hangs off the existing `session.py` one. `SA-0099` (item 164,
    `runs.preflight`) is refused on `SA-0094`, then `SA-0101` (item 43's second
    half, the terminal announcement that reaches no log) on `SA-0099`, then
    `SA-0102` (item 166, the `GateResult` kind nothing constructs) on `SA-0101`.
    All four edit `saffron/cell/session.py`, so the chain is the thirty-first
    anchor's shape three links further down. `SA-0101` also carries a second
    `depends_on`, `SA-0098`, because both edit `saffron/events.py`: a second
    entry is a dependency rather than a base, and it refuses on the same terms.

    Every refusal here is the `depends_on` one and none is an overlap, because
    `_fake_gh([])` leaves `open_prs` empty. The chains are the operator's
    declaration, not the scheduler's inference.

    Re-measured 2026-09-17, a thirty-third time: `SA-0095` merged as PR #307
    and is retired to `done/`, so it leaves the queue and `SA-0094` is the only
    refusal left. The candidates are unmoved: `SA-0094` was refused on
    `SA-0093`, never on `SA-0095`, so retiring the child frees nothing.

    Re-measured 2026-09-16, a thirty-second time: `SA-0096`, `SA-0097` and
    `SA-0098` queued for backlog items 114, 115 and 63. No two queued specs
    share a `touches` file (`SA-0097` applies its mutants to `worktree.py`,
    which `SA-0096` edits, without listing it), so all three are independent
    and join the candidates behind `SA-0093`: every one is priority 2, and ties
    run by id. The refusals are unchanged.

    Re-measured 2026-09-16, a thirty-first time: `SA-0093`, `SA-0094` and
    `SA-0095` queued for backlog items 140, 143 and 141, the three cell-runnable
    items `SA-0089`'s review left open. `SA-0093` has `depends_on: []`, so it is
    the one candidate. The other two are refused, and both refusals are correct:
    all three edit `saffron/cell/session.py`, `SA-0094` stacks on `SA-0093` and
    `SA-0095` on `SA-0094`, and neither parent has a task at its current
    `spec_sha` yet.

    Re-measured 2026-09-16, a thirtieth time: the whole of item 118's chain
    and both harness-patterns specs merged in one spec loop (stack #285) and are
    retired to `done/`, so the live queue is **empty** — no candidate and no
    refusal. `SA-0088` (#277), `SA-0089` (#282), `SA-0091` (#284), `SA-0090`
    (#278) and `SA-0092` (#279) are all in `main`. An empty queue is the one
    shape that would also be produced by a glob that recursed into `done/` and
    then refused everything, so the `done/` population assertion below is what
    keeps this a check rather than a scan of nothing.

    Re-measured 2026-09-16, a twenty-ninth time: `SA-0087` merged as PR #274
    and is retired to `done/`, so item 118's chain advances by one. `SA-0088`
    becomes the candidate its parent was, because a parent in `done/` is the
    operator asserting that work is in `main` — the one thing a `spec_sha` task
    lookup cannot say on its own. `SA-0089` and `SA-0091` are still refused, now
    on `SA-0088` and `SA-0089`, and `SA-0090` and `SA-0092` are unmoved.

    Re-measured 2026-09-15, a twenty-eighth time: `SA-0092`, from backlog
    item 123. It edits the spec loop's driver and that file's tests, which
    nothing else queued touches, so it is refused by nothing and joins the
    candidates behind `SA-0087` and `SA-0090` — priority 3, and later by id.
    The refusals are unchanged.

    Re-measured 2026-09-15, a twenty-seventh time: `SA-0090` and `SA-0091`,
    from checking REVIEW and REBUT against a harness-patterns skill. `SA-0090`
    is independent and joins the candidates behind `SA-0087`, because it is
    priority 3. `SA-0091` is refused on `SA-0089`, which is correct: both edit
    `session.py`, and it also edits `rebut.py` after `SA-0088`.

    Re-measured 2026-09-14, a twenty-sixth time: `SA-0074` to `SA-0086`
    all merged to `main` and retired to `done/`, so the live queue holds only
    the tail of item 118's chain. `SA-0087` has `depends_on: []`, so it is the
    one candidate. `SA-0088` (`depends_on: [SA-0087]`) and `SA-0089`
    (`depends_on: [SA-0088]`) are both refused, and correctly: neither parent
    has a task at its current `spec_sha`, so nothing says it merged.

    Re-measured 2026-09-14, a twenty-fifth time: `SA-0086` to `SA-0089`
    queued for item 118. `SA-0086` and `SA-0087` are independent and join the
    candidates behind `SA-0074`, because candidates run in priority order and
    both are priority 1; refusals stay in file order. `SA-0088` stacks on
    `SA-0087` and `SA-0089` on `SA-0088`, because all three edit `session.py`.
    Neither parent has a task yet, so both are refused until the night after
    their parent packages.

    Re-measured 2026-09-13, a twenty-fourth time: four more specs. `SA-0082`
    (item 89) is independent and joins the candidates, ahead of `SA-0079` and
    `SA-0080` because it is priority 2 and they are 3. The other three are
    refused on a parent with no task yet, and each refusal is correct:
    `SA-0083` (item 110) stacks on `SA-0082` (both edit `worktree.py`),
    `SA-0084` (item 63) on `SA-0080` (both edit `events.py`), and `SA-0085`
    (item 23) on `SA-0084`.

    Re-measured 2026-09-13, a twenty-third time: `SA-0079` (item 111),
    `SA-0080` (item 62) and `SA-0081` (item 64) queued. The first two are
    independent and join the candidates. `SA-0081` is refused, which is
    correct: it stacks on `SA-0080`, both edit `saffron/watch.py`, and the
    parent has no task yet.

    Re-measured 2026-09-12, a twenty-second time: `SA-0078` (item 109)
    queued, independent of everything, so it joins the candidates. `SA-0075`
    is still refused on its parent.

    Re-measured 2026-09-12, a twenty-first time: `SA-0075` (item 103) and
    `SA-0076` (item 104) queued. `SA-0076` is independent, so it joins `SA-0074`
    as a candidate. `SA-0075` is refused, which is correct: it stacks on
    `SA-0074`, both edit `_git`, and the parent has no task yet, so it waits for
    the night after its parent packages. This is the seventeenth anchor's shape.

    Re-measured 2026-09-12, a twentieth time: `SA-0074` queued for backlog
    item 102, independent of everything, so it is the one candidate.

    Re-measured 2026-09-12, a nineteenth time: all eight specs below merged
    as stack #222 and were retired, so the live queue is empty again — the
    sixteenth anchor's shape, and the same non-recursive glob is what it checks.

    Re-measured 2026-09-10, an eighteenth time: three more specs, `SA-0071` to
    `SA-0073`, each independent of the rest, so all three are candidates.
    Nothing else moved.

    Re-measured 2026-09-10, a seventeenth time: five specs queued for a later
    night, `SA-0066` to `SA-0070`. Three are candidates. `SA-0067` and `SA-0070`
    are refused, and that is correct: each stacks on a parent (`SA-0066`,
    `SA-0068`) that has no task yet, and a night resolves its scan once, so a
    child waits for the night after its parent packages. `SA-0070` gained its
    parent in review, because both specs edit `saffron/events.py`.

    Re-measured 2026-09-10, a sixteenth time: every spec then in the tree
    had shipped and was retired, so the live queue was empty. The chain
    below merged as PRs #148, #150 and #154. What survives is the property the
    eleventh kept, the non-recursive glob.

    Re-measured 2026-09-06, a fifteenth time. `SA-0059` asked for item 71's
    whole seam in one spec, reached `EXHAUSTED` at $26.75, and is replaced by
    the sequence it named as its own contingency: `SA-0060` -> `SA-0061` ->
    `SA-0062`.

    So the shape is a chain three deep again, and the fourteenth anchor's
    "deliberately not a layer" is now wrong in a way worth leaving visible in
    the history rather than quietly overwriting. What changed is not the
    judgement that the seam is one thing — it is — but that one cell could not
    hold it. The order is what carries the lesson: the wiring lands second,
    against a stub, so the seam is exercised end to end before the expensive
    part exists.

    Retiring merged specs is not tidying either. `done/README.md` names the
    hazard: the ledger filter keys on `spec_sha`, so a merged spec left at the
    top level re-runs the moment anyone edits it, and nothing distinguishes a
    rewrite from a typo fix.

    Kept from the eleventh because it is the part that does not churn: the
    non-recursive glob. `done/` holds forty-odd shipped specs one directory
    down and the scan must see none of them — a real property with a real
    failure mode, and the reason `done/` retires a spec rather than deleting
    it.

    The dependency-chain assertion this carried through nine anchorings is gone
    with the chain that justified it, and the corpus-parses property it briefly
    carried belongs to `test_no_real_spec_is_refused_on_its_own_acceptance_
    criteria`, which moves `done/` up and scans all of it.

    Note what this does *not* exercise. `_fake_gh([])` means `open_prs` is
    empty, so the open-pull-request overlap refusal never runs here — which is
    why this test is untouched by backlog item 59's ancestor walk, and why the
    fixtures above are where that behaviour is pinned.
    """
    measured = {
        "SA-0200",
        "SA-0201",
        "SA-0202",
        "SA-0203",
        "SA-0204",
        "SA-0205",
        "SA-0206",
        "SA-0207",
        "SA-0208",
        "SA-0215",
        "SA-0216",
        "SA-0217",
        "SA-0218",
        "SA-0219",
        "SA-0220",
        "SA-0221",
        "SA-0222",
        "SA-0223",
        "SA-0224",
        "SA-0225",
        "SA-0226",
        "SA-0227",
        "SA-0228",
        "SA-0229",
        "SA-0230",
        "SA-0231",
        "SA-0232",
        "SA-0233",
        "SA-0234",
        "SA-0235",
        "SA-0237",
        "SA-0238",
        "SA-0239",
        "SA-0240",
        "SA-0242",
        "SA-0243",
        "SA-0244",
        "SA-0245",
        "SA-0246",
        "SA-0247",
        "SA-0248",
        "SA-0249",
        "SA-0250",
        "SA-0251",
        "SA-0252",
        "SA-0253",
        "SA-0254",
        "SA-0255",
        "SA-0258",
        "SA-0259",
        "SA-0260",
        "SA-0261",
        "SA-0262",
        "SA-0264",
        "SA-0265",
        "SA-0266",
        "SA-0267",
        "SA-0268",
        "SA-0269",
        "SA-0270",
        "SA-0271",
        "SA-0272",
        "SA-0273",
        "SA-0274",
        "SA-0275",
        "SA-0276",
        "SA-0277",
        "SA-0278",
        "SA-0279",
        "SA-0280",
        "SA-0281",
        "SA-0282",
        "SA-0283",
        "SA-0284",
        "SA-0285",
        "SA-0286",
        "SA-0287",
        "SA-0288",
        "SA-0289",
        "SA-0290",
        "SA-0291",
        "SA-0293",
        "SA-0298",
        "SA-0299",
        "SA-0300",
        "SA-0301",
        "SA-0302",
        "SA-0303",
        "SA-0304",
        "SA-0305",
        "SA-0306",
        "SA-0311",
        "SA-0312",
        "SA-0313",
        "SA-0314",
        "SA-0315",
        "SA-0316",
        "SA-0317",
        "SA-0318",
        "SA-0319",
        "SA-0320",
        "SA-0321",
        "SA-0322",
        "SA-0325",
        "SA-0327",
        "SA-0326",
        "SA-0328",
        "SA-0329",
        "SA-0331",
        "SA-0330",
        "SA-0333",
        "SA-0334",
        "SA-0335",
        "SA-0336",
        "SA-0337",
        "SA-0338",
        "SA-0339",
        "SA-0340",
        "SA-0341",
        "SA-0342",
        "SA-0343",
        "SA-0350",
        "SA-0351",
        "SA-0352",
        "SA-0353",
        "SA-0354",
        "SA-0355",
        "SA-0356",
        "SA-0360",
        "SA-0361",
        "SA-0362",
        "SA-0363",
        "SA-0364",
        "SA-0365",
        "SA-0368",
        "SA-0369",
        "SA-0371",
        "SA-0372",
        "SA-0373",
        "SA-0374",
        "SA-0375",
        "SA-0376",
        "SA-0377",
        "SA-0378",
        "SA-0380",
        "SA-0381",
        "SA-0384",
        "SA-0385",
        "SA-0386",
        "SA-0387",
        "SA-0388",
        "SA-0389",
        "SA-0390",
        "SA-0393",
        "SA-0394",
        "SA-0395",
        "SA-0396",
        "SA-0399",
        "SA-0400",
        "SA-0401",
        "SA-0402",
        "SA-0403",
        "SA-0404",
        "SA-0405",
        "SA-0406",
        "SA-0407",
        "SA-0408",
        "SA-0409",
        "SA-0410",
        "SA-0411",
        "SA-0414",
        "SA-0415",
        "SA-0416",
        "SA-0417",
        "SA-0418",
        "SA-0419",
        "SA-0421",
        "SA-0422",
        "SA-0423",
        "SA-0424",
        "SA-0425",
        "SA-0426",
        "SA-0427",
        "SA-0429",
        "SA-0430",
        "SA-0431",
        "SA-0432",
        "SA-0444",
        "SA-0445",
        "SA-0446",
        "SA-0455",
        "SA-0456",
        "SA-0457",
        "SA-0458",
        "SA-0462",
        "SA-0463",
        "SA-0464",
        "SA-0466",
        "SA-0467",
    }
    directory = tmp_path / "specs"
    _arrange_measured_queue(REAL_SPECS, directory, measured)
    repo_id = _repo(ledger)

    candidates, refusals = build_queue(
        directory, repo_id, ledger, repo_slug="joel/saffron", gh=_fake_gh([])
    )

    # A fresh ledger filters nothing, so a glob that recursed would offer every
    # spec in `done/` here as well. That is what makes the exact list a check.
    assert [c.spec.id for c in candidates] == [
        "SA-0220",
        "SA-0230",
        "SA-0232",
        "SA-0259",
        "SA-0328",
        "SA-0333",
        "SA-0337",
        "SA-0338",
        "SA-0466",
        "SA-0200",
        "SA-0208",
        "SA-0215",
        "SA-0238",
        "SA-0239",
        "SA-0245",
        "SA-0255",
        "SA-0261",
        "SA-0298",
        "SA-0314",
        "SA-0320",
        "SA-0321",
        "SA-0322",
        "SA-0325",
        "SA-0326",
        "SA-0360",
        "SA-0361",
        "SA-0362",
        "SA-0363",
        "SA-0364",
        "SA-0365",
        "SA-0368",
        "SA-0369",
        "SA-0371",
        "SA-0372",
        "SA-0373",
        "SA-0374",
        "SA-0375",
        "SA-0376",
        "SA-0380",
        "SA-0381",
        "SA-0384",
        "SA-0385",
        "SA-0408",
        "SA-0409",
        "SA-0410",
        "SA-0416",
        "SA-0417",
        "SA-0418",
        "SA-0421",
        "SA-0426",
        "SA-0430",
        "SA-0431",
        "SA-0432",
        "SA-0445",
        "SA-0457",
        "SA-0462",
        "SA-0464",
        "SA-0467",
        "SA-0225",
        "SA-0269",
        "SA-0300",
        "SA-0317",
        "SA-0386",
        "SA-0387",
        "SA-0388",
        "SA-0389",
        "SA-0390",
        "SA-0393",
        "SA-0394",
        "SA-0395",
        "SA-0400",
        "SA-0403",
        "SA-0405",
        "SA-0406",
        "SA-0415",
        "SA-0419",
        "SA-0427",
        "SA-0444",
        "SA-0456",
        "SA-0458",
        "SA-0463",
    ]
    assert [r.path.name[:7] for r in refusals] == [
        "SA-0201",
        "SA-0202",
        "SA-0203",
        "SA-0204",
        "SA-0205",
        "SA-0206",
        "SA-0207",
        "SA-0229",
        "SA-0231",
        "SA-0243",
        "SA-0247",
        "SA-0250",
        "SA-0251",
        "SA-0254",
        "SA-0260",
        "SA-0264",
        "SA-0265",
        "SA-0267",
        "SA-0270",
        "SA-0271",
        "SA-0276",
        "SA-0277",
        "SA-0282",
        "SA-0286",
        "SA-0287",
        "SA-0288",
        "SA-0290",
        "SA-0291",
        "SA-0293",
        "SA-0299",
        "SA-0302",
        "SA-0303",
        "SA-0306",
        "SA-0311",
        "SA-0312",
        "SA-0318",
        "SA-0319",
        "SA-0329",
        "SA-0330",
        "SA-0331",
        "SA-0334",
        "SA-0216",
        "SA-0217",
        "SA-0218",
        "SA-0219",
        "SA-0221",
        "SA-0222",
        "SA-0223",
        "SA-0224",
        "SA-0226",
        "SA-0227",
        "SA-0228",
        "SA-0233",
        "SA-0234",
        "SA-0235",
        "SA-0237",
        "SA-0240",
        "SA-0242",
        "SA-0244",
        "SA-0246",
        "SA-0248",
        "SA-0249",
        "SA-0252",
        "SA-0253",
        "SA-0258",
        "SA-0262",
        "SA-0266",
        "SA-0268",
        "SA-0272",
        "SA-0273",
        "SA-0274",
        "SA-0275",
        "SA-0278",
        "SA-0279",
        "SA-0280",
        "SA-0281",
        "SA-0283",
        "SA-0284",
        "SA-0285",
        "SA-0289",
        "SA-0301",
        "SA-0304",
        "SA-0305",
        "SA-0313",
        "SA-0315",
        "SA-0316",
        "SA-0327",
        "SA-0335",
        "SA-0336",
        "SA-0339",
        "SA-0340",
        "SA-0341",
        "SA-0342",
        "SA-0343",
        "SA-0350",
        "SA-0351",
        "SA-0352",
        "SA-0353",
        "SA-0354",
        "SA-0355",
        "SA-0356",
        "SA-0377",
        "SA-0378",
        "SA-0396",
        "SA-0399",
        "SA-0401",
        "SA-0402",
        "SA-0404",
        "SA-0407",
        "SA-0411",
        "SA-0414",
        "SA-0422",
        "SA-0423",
        "SA-0424",
        "SA-0425",
        "SA-0429",
        "SA-0446",
        "SA-0455",
    ]
    # A precondition, not the glob check: `done/` holds far more specs than the
    # queue above, so that exact list is a check rather than a scan of nothing.
    assert len(list((directory / "done").glob("*.md"))) > 30


def test_the_measured_queue_holds_when_its_specs_retire_and_a_new_one_lands(
    tmp_path, ledger, monkeypatch
):
    """The smoke test above is built against ids this repo measures by hand.
    A finishing commit retires every one of them and writes a new spec at
    the top, and the smoke test must survive both without edit.
    """
    # Read once: the monkeypatches below rebind `REAL_SPECS` before attempt 3.
    live = REAL_SPECS

    retired_source = tmp_path / "retired"
    shutil.copytree(live, retired_source)
    for path in sorted(retired_source.glob("SA-*.md")):
        shutil.move(str(path), retired_source / "done" / path.name)
    _write(retired_source, "SA-9999.md", id="SA-9999")
    monkeypatch.setattr("tests.test_scheduler.REAL_SPECS", retired_source)
    before_retired = _tree(retired_source)
    test_saffron_queue_smoke_reproduces_this_repos_measured_queue(
        tmp_path / "attempt-1", ledger
    )
    assert _tree(retired_source) == before_retired

    empty_source = tmp_path / "empty"
    (empty_source / "done").mkdir(parents=True)
    monkeypatch.setattr("tests.test_scheduler.REAL_SPECS", empty_source)
    with pytest.raises(AssertionError, match=r"\ASA-\d{4}\b"):
        test_saffron_queue_smoke_reproduces_this_repos_measured_queue(
            tmp_path / "attempt-2", ledger
        )

    unmoved_source = tmp_path / "unmoved"
    shutil.copytree(live, unmoved_source)
    monkeypatch.setattr("tests.test_scheduler.REAL_SPECS", unmoved_source)
    before_unmoved = _tree(unmoved_source)
    test_saffron_queue_smoke_reproduces_this_repos_measured_queue(
        tmp_path / "attempt-3", ledger
    )
    assert _tree(unmoved_source) == before_unmoved


def test_no_real_spec_names_a_criterion_path_its_touches_do_not_cover(tmp_path):
    """BACKLOG item 81: the property asserted directly, over every spec, with
    no ledger and no refusal ordering in front of it.

    The item's own diagnosis does not reproduce and is corrected in the
    backlog. It claims `_refuse` decides an unsatisfied `depends_on` *before*
    the criterion-path check, blinding
    `test_no_real_spec_is_refused_on_its_own_acceptance_criteria` to every
    chained spec — "53 specs, 31 preempted, 22 examined". The order is the
    other way round: `scheduler.py:687` is the criterion-path check and the
    `depends_on` loop is at 697. Measured 2026-09-08 by planting
    `saffron/nowhere/invented.py` in each spec's first checklist box in turn
    and reading what the queue refuses it for: of the **30** specs whose
    criteria `_criteria_texts` reads from the markdown checklist, **28 report
    the criterion-path refusal**. `SA-0016`, named in that test as one of the
    two it memorialises, is among the 28. The other two are probe-dependent
    rather than a second class: `SA-0021` stops on an earlier `depends_on`
    refusal, and `SA-0001` is not refused at all because its own `forbidden:
    saffron/**` covers the planted token, which is this check's documented
    citation escape.

    What is left of the item is still worth this test. That check reaches the
    property only because of an ordering nothing pins, and it asserts something
    weaker — that no refusal is a criterion-path refusal — so it goes silently
    blind the day the order changes. This asserts the property itself. The
    queue-shaped test keeps its own job, which is that the queue refuses
    nothing unexpected.

    Over *every* spec, which is not what the first version of this test did:
    it was built on `_real_corpus`, which copies `done/` alone, so it scanned
    49 of 54 and never saw the specs still at the top of `.saffron/specs` —
    the five most recent, and the likeliest to carry a defect nobody has met.
    Measured: planting `saffron/nowhere/invented.py` in `SA-0060`'s first
    acceptance claim fails this test and passed the retired-only corpus.
    """
    directory = _every_live_spec_flattened(tmp_path)

    specs, _ = discover_specs(directory, retired=True)
    # A loop that examined nothing would pass silently, which is the failure
    # mode this test exists to close rather than a stricter form of it. The
    # count is the guard, and it is also why the discovery failures are
    # dropped rather than asserted empty: a spec that does not parse cannot be
    # asked this question — unproven, not broken, the same distinction items
    # 83 and 84 turn on — while a corpus that stopped parsing *wholesale*
    # takes `len(specs)` down through this floor and fails here.
    assert len(specs) > 45, f"only {len(specs)} specs scanned"

    named = {
        found.spec.id: token
        for found in specs
        if (token := _unmatched_criterion_path(found.spec)) is not None
    }
    assert named == {}


# ---------------------------------------------------------- removed-name clash


def test_a_spec_removing_a_name_another_reads_refuses_the_later_id(tmp_path, ledger):
    """Two live specs sharing no path still clash when one removes a name
    the other reads (backlog item b-e773d9). Both orientations, and both
    scan modes, hold the same way: the later id, as a string."""
    for remover_is_later in (True, False):
        for stack in (False, True):
            remover_id, reader_id = (
                ("TE-2", "TE-1") if remover_is_later else ("TE-1", "TE-2")
            )
            name = f"orient-{remover_is_later}-{stack}"
            base = tmp_path / name
            base.mkdir()
            directory = _spec_dir(base)
            repo_id = _repo(ledger, origin=f"/{name}")
            _write_spec(
                directory,
                "reader.md",
                id=reader_id,
                touches=["a.py"],
                body="the reader's prose says runtime.GATEWAY directly",
            )
            _write_spec(
                directory,
                "remover.md",
                id=remover_id,
                touches=["b.py"],
                removes=["saffron/cell/runtime.py:GATEWAY"],
                body="the remover's own body names GATEWAY as well",
            )

            candidates, refusals = build_queue(directory, repo_id, ledger, stack=stack)

            held_id = max(remover_id, reader_id)
            kept_id = remover_id if held_id == reader_id else reader_id
            ids = [c.spec.id for c in candidates]
            assert kept_id in ids, (remover_is_later, stack, ids)
            assert held_id not in ids, (remover_is_later, stack, ids)
            held_refusal = next(
                r for r in refusals if load_spec(r.path)[0].id == held_id
            )
            assert remover_id in held_refusal.reason
            assert reader_id in held_refusal.reason
            assert "GATEWAY" in held_refusal.reason
            assert held_refusal.kind == "depends_on"


def test_a_waiting_partner_holds_a_candidate_through_a_rescan(tmp_path, ledger):
    """A partner is a candidate, or a live spec whose task still sits in
    `DEPENDENCY_WAITING_STATES` at its current spec_sha. Only a candidate is
    held, and a waiting partner holds one whatever its own id."""
    # The reader has already reached `READY_FOR_REVIEW`. The remover, still
    # a fresh candidate, is held on the next scan.
    base = tmp_path / "rescan"
    base.mkdir()
    directory = _spec_dir(base)
    _write_spec(
        directory, "reader.md", id="TE-1", touches=["a.py"], body="reads GATEWAY"
    )
    _write_spec(
        directory,
        "remover.md",
        id="TE-2",
        touches=["b.py"],
        removes=["saffron/cell/runtime.py:GATEWAY"],
    )
    repo_id = _repo(ledger, origin="/rescan")
    _task_at(
        ledger,
        repo_id,
        spec_id="TE-1",
        spec_sha=_sha(directory / "reader.md"),
        state="READY_FOR_REVIEW",
    )

    candidates, refusals = build_queue(directory, repo_id, ledger)

    assert candidates == []
    reason = next(r.reason for r in refusals if load_spec(r.path)[0].id == "TE-2")
    assert "TE-1" in reason
    assert "GATEWAY" in reason

    # Named here, not read off `DEPENDENCY_WAITING_STATES`, so a state
    # dropped from that set still gets driven and still fails this witness.
    named_waiting_states = frozenset(
        {
            "READY_FOR_REVIEW",
            "APPROVED",
            "MERGE_TRAIN",
            "REBUTTAL_UNJUDGED",
            "REVIEW_INCOMPLETE",
        }
    )
    assert named_waiting_states == DEPENDENCY_WAITING_STATES
    for state in sorted(named_waiting_states):
        name = f"wait-{state}"
        base = tmp_path / name
        base.mkdir()
        directory = _spec_dir(base)
        _write_spec(
            directory, "reader.md", id="TE-1", touches=["a.py"], body="reads GATEWAY"
        )
        _write_spec(
            directory,
            "remover.md",
            id="TE-2",
            touches=["b.py"],
            removes=["saffron/cell/runtime.py:GATEWAY"],
        )
        repo_id = _repo(ledger, origin=f"/{name}")
        _task_at(
            ledger,
            repo_id,
            spec_id="TE-2",
            spec_sha=_sha(directory / "remover.md"),
            state=state,
        )

        candidates, refusals = build_queue(directory, repo_id, ledger)

        assert candidates == [], state
        reason = next(r.reason for r in refusals if load_spec(r.path)[0].id == "TE-1")
        assert "TE-2" in reason
        assert "GATEWAY" in reason

    # A merged or exhausted remover holds nothing at all.
    for state in ("MERGED", "EXHAUSTED"):
        name = f"dead-{state}"
        base = tmp_path / name
        base.mkdir()
        directory = _spec_dir(base)
        _write_spec(
            directory, "reader.md", id="TE-1", touches=["a.py"], body="reads GATEWAY"
        )
        _write_spec(
            directory,
            "remover.md",
            id="TE-2",
            touches=["b.py"],
            removes=["saffron/cell/runtime.py:GATEWAY"],
        )
        repo_id = _repo(ledger, origin=f"/{name}")
        _task_at(
            ledger,
            repo_id,
            spec_id="TE-2",
            spec_sha=_sha(directory / "remover.md"),
            state=state,
        )

        candidates, refusals = build_queue(directory, repo_id, ledger)

        assert "TE-1" in [c.spec.id for c in candidates], state
        assert [r for r in refusals if load_spec(r.path)[0].id == "TE-1"] == [], state


def test_a_removed_name_is_read_from_the_body_the_claims_and_consumes(tmp_path, ledger):
    """The scan reads a removed name from the other spec's body, its
    acceptance claims and its `consumes`, each holding the name in one
    place only."""
    cases = [
        (
            "body-path",
            ["saffron/cell/old.py"],
            {"body": "touches saffron/cell/old.py directly"},
        ),
        (
            "claim-name",
            ["saffron/cell/runtime.py:GATEWAY"],
            {"claims": [("names GATEWAY in its own claim", "tests/test_x.py::test_a")]},
        ),
        (
            "consumes-name",
            ["saffron/cell/runtime.py:GATEWAY"],
            {
                "depends_on": ["TE-0"],
                "consumes": ["other/path.py:GATEWAY"],
            },
        ),
        (
            "consumes-bare-path",
            ["saffron/cell/old2.py"],
            {"depends_on": ["TE-0"], "consumes": ["saffron/cell/old2.py"]},
        ),
        (
            "consumes-path-half",
            ["saffron/cell/old3.py"],
            {"depends_on": ["TE-0"], "consumes": ["saffron/cell/old3.py:SOMENAME"]},
        ),
    ]

    for name, removes, reader_kwargs in cases:
        base = tmp_path / name
        base.mkdir()
        directory = _spec_dir(base)
        repo_id = _repo(ledger, origin=f"/{name}")
        if "depends_on" in reader_kwargs:
            _task_at(ledger, repo_id, spec_id="TE-0", spec_sha="0" * 64, state="MERGED")
        _write_spec(
            directory, "remover.md", id="TE-1", touches=["a.py"], removes=removes
        )
        _write_spec(
            directory, "reader.md", id="TE-2", touches=["b.py"], **reader_kwargs
        )

        _, refusals = build_queue(directory, repo_id, ledger)

        reason = next(
            (r.reason for r in refusals if load_spec(r.path)[0].id == "TE-2"), None
        )
        assert reason is not None, (name, [r.reason for r in refusals])
        assert "TE-1" in reason


def test_a_named_entry_naming_its_own_path_is_not_a_bare_path(tmp_path, ledger):
    """Only an entry with no colon is bare. `a.py:a.py` names a name, so a
    reader consuming another name under `a.py` does not clash with it."""
    directory = _spec_dir(tmp_path)
    repo_id = _repo(ledger)
    _task_at(ledger, repo_id, spec_id="TE-0", spec_sha="0" * 64, state="MERGED")
    _write_spec(
        directory, "remover.md", id="TE-1", touches=["x.py"], removes=["a.py:a.py"]
    )
    _write_spec(
        directory,
        "reader.md",
        id="TE-2",
        touches=["y.py"],
        depends_on=["TE-0"],
        consumes=["a.py:OTHER"],
    )

    candidates, refusals = build_queue(directory, repo_id, ledger)

    assert [r.reason for r in refusals] == []
    assert sorted(c.spec.id for c in candidates) == ["TE-1", "TE-2"]


def test_a_removed_name_matches_only_as_a_whole_word(tmp_path, ledger):
    """No letter, digit or underscore stands on either side of a removed
    name's match, and case must match. A match at the start or end of a
    claim still counts, since neither side needs a real character there."""
    no_match_cases = [
        (
            "name-v2",
            ["saffron/cell/runtime.py:GATEWAY"],
            {"body": "reads GATEWAY_V2 here"},
        ),
        (
            "no-name",
            ["saffron/cell/runtime.py:GATEWAY"],
            {"body": "reads NOGATEWAY here"},
        ),
        ("lower", ["saffron/cell/runtime.py:GATEWAY"], {"body": "reads gateway here"}),
        ("old-py", ["saffron/cell/old.py"], {"body": "reads saffron/cell/old_py here"}),
        (
            "old-pyc",
            ["saffron/cell/old.py"],
            {"body": "reads saffron/cell/old.pyc here"},
        ),
    ]
    for name, removes, reader_kwargs in no_match_cases:
        base = tmp_path / name
        base.mkdir()
        directory = _spec_dir(base)
        repo_id = _repo(ledger, origin=f"/{name}")
        _write_spec(
            directory, "remover.md", id="TE-1", touches=["a.py"], removes=removes
        )
        _write_spec(
            directory, "reader.md", id="TE-2", touches=["b.py"], **reader_kwargs
        )

        candidates, refusals = build_queue(directory, repo_id, ledger)

        assert {c.spec.id for c in candidates} == {"TE-1", "TE-2"}, (
            name,
            [r.reason for r in refusals],
        )

    match_cases = [
        ("claim-start", [("GATEWAY opens the batch", "tests/test_x.py::test_a")]),
        ("claim-end", [("the batch opens GATEWAY", "tests/test_x.py::test_b")]),
    ]
    for name, claims in match_cases:
        base = tmp_path / name
        base.mkdir()
        directory = _spec_dir(base)
        repo_id = _repo(ledger, origin=f"/{name}")
        _write_spec(
            directory,
            "remover.md",
            id="TE-1",
            touches=["a.py"],
            removes=["saffron/cell/runtime.py:GATEWAY"],
        )
        _write_spec(directory, "reader.md", id="TE-2", touches=["b.py"], claims=claims)

        candidates, refusals = build_queue(directory, repo_id, ledger)

        assert "TE-2" not in [c.spec.id for c in candidates], name
        reason = next(r.reason for r in refusals if load_spec(r.path)[0].id == "TE-2")
        assert "GATEWAY" in reason


def test_a_depends_on_path_either_way_lifts_the_removed_name_refusal(tmp_path, ledger):
    """No refusal names the removed name once a `depends_on` path joins the
    pair, walked over every entry of every live spec, in either direction.
    The same pair with no `depends_on` is still refused, in both modes."""

    def arrange(name, reader_deps, remover_deps, third_deps, merge_ids):
        base = tmp_path / name
        base.mkdir()
        directory = _spec_dir(base)
        repo_id = _repo(ledger, origin=f"/{name}")
        for spec_id in merge_ids:
            _task_at(
                ledger, repo_id, spec_id=spec_id, spec_sha="0" * 64, state="MERGED"
            )
        _write_spec(
            directory,
            "reader.md",
            id="TE-1",
            touches=["a.py"],
            depends_on=reader_deps,
            body="reads GATEWAY",
        )
        _write_spec(
            directory,
            "remover.md",
            id="TE-2",
            touches=["b.py"],
            depends_on=remover_deps,
            removes=["saffron/cell/runtime.py:GATEWAY"],
        )
        if third_deps is not None:
            _write_spec(
                directory,
                "third.md",
                id="TE-3",
                touches=["c.py"],
                depends_on=third_deps,
            )
        return directory, repo_id

    arrangements = [
        ("direct-reader-on-remover", ["TE-2"], [], None, ["TE-2"]),
        ("direct-remover-on-reader", [], ["TE-1"], None, ["TE-1"]),
        ("indirect-reader-third-remover", ["TE-3"], [], ["TE-2"], ["TE-3"]),
        ("indirect-remover-third-reader", [], ["TE-3"], ["TE-1"], ["TE-3"]),
        ("second-entry", ["TE-9", "TE-2"], [], None, ["TE-9", "TE-2"]),
    ]

    for name, reader_deps, remover_deps, third_deps, merge_ids in arrangements:
        for stack in (False, True):
            directory, repo_id = arrange(
                f"{name}-{stack}", reader_deps, remover_deps, third_deps, merge_ids
            )

            _, refusals = build_queue(directory, repo_id, ledger, stack=stack)

            assert not any("GATEWAY" in r.reason for r in refusals), (
                name,
                stack,
                [r.reason for r in refusals],
            )

    for stack in (False, True):
        directory, repo_id = arrange(f"no-link-{stack}", [], [], None, [])

        _, refusals = build_queue(directory, repo_id, ledger, stack=stack)

        assert any("GATEWAY" in r.reason for r in refusals), stack


def test_a_clash_adds_no_second_refusal_row_and_holds_beside_a_refused_partner(
    tmp_path, ledger
):
    """A clash adds no second refusal row. A partner `_refuse` already
    refused still clashes, so the later id is held beside it."""
    for stack in (False, True):
        name = f"beside-{stack}"
        base = tmp_path / name
        base.mkdir()
        directory = _spec_dir(base)
        _write_spec(
            directory,
            "remover.md",
            id="TE-1",
            touches=["protected/area.py"],
            removes=["saffron/cell/runtime.py:GATEWAY"],
        )
        _write_spec(
            directory,
            "reader.md",
            id="TE-2",
            touches=["b.py"],
            body="reads GATEWAY in its own prose",
        )
        repo_id = _repo(ledger, origin=f"/{name}")

        candidates, refusals = build_queue(
            directory,
            repo_id,
            ledger,
            protected=["protected/area.py"],
            stack=stack,
        )

        assert candidates == [], stack
        assert len(refusals) == 2, (stack, [r.reason for r in refusals])
        remover_refusals = [r for r in refusals if load_spec(r.path)[0].id == "TE-1"]
        reader_refusals = [r for r in refusals if load_spec(r.path)[0].id == "TE-2"]
        assert len(remover_refusals) == 1, stack
        assert len(reader_refusals) == 1, stack
        assert "protected list" in remover_refusals[0].reason
        assert "GATEWAY" not in remover_refusals[0].reason
        assert "GATEWAY" in reader_refusals[0].reason
        assert "TE-1" in reader_refusals[0].reason

    # The held id and the protected-touch id can be the *same* spec: it
    # still earns exactly one row, and it is the `protected_touch` one.
    for stack in (False, True):
        name = f"same-spec-{stack}"
        base = tmp_path / name
        base.mkdir()
        directory = _spec_dir(base)
        _write_spec(
            directory,
            "remover.md",
            id="TE-2",
            touches=["protected/area.py"],
            removes=["saffron/cell/runtime.py:GATEWAY"],
        )
        _write_spec(
            directory,
            "reader.md",
            id="TE-1",
            touches=["b.py"],
            body="reads GATEWAY in its own prose",
        )
        repo_id = _repo(ledger, origin=f"/{name}")

        candidates, refusals = build_queue(
            directory,
            repo_id,
            ledger,
            protected=["protected/area.py"],
            stack=stack,
        )

        assert [c.spec.id for c in candidates] == ["TE-1"], (stack, candidates)
        assert len(refusals) == 1, (stack, [r.reason for r in refusals])
        assert load_spec(refusals[0].path)[0].id == "TE-2", stack
        assert "protected list" in refusals[0].reason
        assert "GATEWAY" not in refusals[0].reason
        assert refusals[0].kind == "protected_touch"


def test_no_real_spec_is_refused_on_its_own_acceptance_criteria(tmp_path, ledger):
    """The half of the smoke check that catches a defect, pointed at the whole
    retired corpus — 36 specs rather than the 9 that happened to be in flight.

    No ledger, so nothing is filtered before `_refuse` runs and every spec reaches
    it. The criterion-path check shipped refusing `SA-0011` and `SA-0016` on their
    own criteria, and this is the assertion that catches that class. A `depends_on`
    refusal is the expected shape, since the corpus is one long dependency chain
    with no tasks behind it. So is a retired spec whose `touches` reach `.claude/`
    (`SA-0279`). A refusal on anything else is the bug.
    """
    directory = _every_retired_spec_at_top_level(tmp_path)

    _, refusals = build_queue(
        directory, None, ledger, repo_slug="joel/saffron", gh=_fake_gh([])
    )

    assert refusals, "the corpus refuses nothing, so this asserts nothing"
    assert [r for r in refusals if "acceptance criteria name" in r.reason] == []
    # One legitimate non-`depends_on` refusal, named rather than waved through
    # by a loose predicate: `SA-0063` discloses its own mutant (item 82). This
    # helper promotes it *out* of `done/`, where production keeps it, so the
    # refusal is an artifact of the arrangement — naming the single spec it may
    # apply to keeps a second one from slipping in behind it.
    disclosed = [r for r in refusals if "mutant names text" in r.reason]
    assert [r.path.name[:7] for r in disclosed] == ["SA-0063"]
    # Item 80: a promoted spec still declaring a mutant inline is refused on
    # it, checked against the corpus itself rather than a pinned id list.
    inline_mutant = [r for r in refusals if "declares a mutant inline" in r.reason]
    declared_inline, _ = discover_specs(directory, retired=True)
    assert {r.path.name[:7] for r in inline_mutant} == {
        s.spec.id for s in declared_inline if any(c.mutant for c in s.spec.acceptance)
    }
    assert len(inline_mutant) > 30
    # Nine more non-`depends_on` refusals, named by literal id rather
    # than by the rule under test (`SA-0279`, backlog item b-e471bd).
    claude_touching = [r for r in refusals if "b-e471bd" in r.reason]
    assert [r.path.name[:7] for r in claude_touching] == [
        "SA-0092",
        "SA-0112",
        "SA-0114",
        "SA-0115",
        "SA-0116",
        "SA-0129",
        "SA-0196",
        "SA-0280",
        "SA-0283",
    ]
    # Zero at this base: no retired spec declares `retired_first` yet. Named
    # here so a future declaration lands in its own shape (b-e7898b).
    retired_first_shaped = [r for r in refusals if "retired_first" in r.reason]
    assert [r.path.name[:7] for r in retired_first_shaped] == []
    # Promoted side by side, `SA-0151` and `SA-0399` both name
    # `RETIRED_DIRNAME`. Production keeps both in `done/`.
    shared_symbol = [r for r in refusals if "declare one a parent" in r.reason]
    assert [r.path.name[:7] for r in shared_symbol] == ["SA-0399"]
    assert all(
        "depends_on" in r.reason
        for r in refusals
        if r not in disclosed
        and r not in claude_touching
        and r not in inline_mutant
        and r not in retired_first_shaped
        and r not in shared_symbol
    )


def test_the_comment_above_stale_push_states_names_none_of_its_readers():
    """The comment above `STALE_PUSH_STATES` in `saffron/scheduler.py` names
    none of the modules or functions that read the set, found by `ast` over
    every module under `saffron/`. It still says a row in either state needs
    a push recorded in that same state (b-10db37)."""

    repo_root = Path(__file__).resolve().parents[1]
    saffron_dir = repo_root / "saffron"

    readers: set[str] = set()
    for path in sorted(saffron_dir.rglob("*.py")):
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.ImportFrom)
                and node.module == "saffron.scheduler"
                and any(alias.name == "STALE_PUSH_STATES" for alias in node.names)
            ):
                readers.add(path.stem)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for inner in ast.walk(node):
                    if isinstance(inner, ast.Name) and inner.id == "STALE_PUSH_STATES":
                        readers.add(node.name)
                        break

    assert readers

    def _matches_a_reader(text):
        return any(re.search(rf"\b{re.escape(reader)}\b", text) for reader in readers)

    base_second_line = (
        "# `_stale_push_state`, `reconcile`'s `MERGE_ONLY_STATES`, and the "
        "push guard in `phases/package.py` all read it."
    )
    assert _matches_a_reader(base_second_line)

    lines = (saffron_dir / "scheduler.py").read_text().splitlines()
    idx = next(
        n
        for n, line in enumerate(lines)
        if line.strip().startswith("STALE_PUSH_STATES =")
    )
    block = []
    i = idx - 1
    while i >= 0 and lines[i].strip().startswith("#"):
        block.insert(0, lines[i])
        i -= 1
    comment = "\n".join(block)

    assert not _matches_a_reader(comment)
    assert "same state" in comment


def test_each_text_listing_the_stale_push_states_names_the_set_or_both():
    """`push_unpackaged_work`'s docstring in `saffron/phases/package.py` and
    `saffron/record/migrate.py`'s module docstring each name
    `STALE_PUSH_STATES`, or both `REBUTTAL_UNJUDGED` and `REVIEW_INCOMPLETE`
    (b-10db37). `push_unpackaged_work`'s docstring is ten lines or fewer,
    counted as the `prose` gate counts them."""

    repo_root = Path(__file__).resolve().parents[1]

    def _names_the_set_or_both(text):
        return "STALE_PUSH_STATES" in text or (
            "REBUTTAL_UNJUDGED" in text and "REVIEW_INCOMPLETE" in text
        )

    package_tree = ast.parse((repo_root / "saffron/phases/package.py").read_text())
    push_doc = next(
        ast.get_docstring(node, clean=False)
        for node in ast.walk(package_tree)
        if isinstance(node, ast.FunctionDef) and node.name == "push_unpackaged_work"
    )
    migrate_tree = ast.parse((repo_root / "saffron/record/migrate.py").read_text())
    migrate_doc = ast.get_docstring(migrate_tree, clean=False)

    assert push_doc is not None
    assert migrate_doc is not None
    assert _names_the_set_or_both(push_doc)
    assert _names_the_set_or_both(migrate_doc)

    docstring_width = 88
    docstring_limit = 10
    wrapped = [
        line[i : i + docstring_width]
        for line in push_doc.split("\n")
        for i in range(0, max(len(line), 1), docstring_width)
    ]
    assert len(wrapped) <= docstring_limit
