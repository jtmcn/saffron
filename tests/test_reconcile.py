"""`saffron/reconcile.py`. No network, no cell: every `gh` here is a fake
`GhRunner`; `tests/conftest.py`'s `no_host_tool_exec` guard would raise on
a real one."""

from __future__ import annotations

import json
import subprocess

import pytest

from saffron.intake import load_spec
from saffron.ledger import Ledger
from saffron.reconcile import (
    IN_FLIGHT_STATES,
    PR_PENDING_STATES,
    HeadMoved,
    Regated,
    reconcile,
)


@pytest.fixture
def ledger(tmp_path):
    made = Ledger(tmp_path / "ledger.db")
    yield made
    made.close()


def _repo(ledger, origin="https://github.com/jtmcn/saffron.git"):
    return ledger.upsert_repo("saffron", origin, "/m.git", policy_sha="p" * 64)


def _task(ledger, repo_id, *, spec_id, state, pr_url=None, pushed_sha=None):
    run_id = ledger.create_run(repo_id, base_sha="a" * 40)
    task_id = ledger.create_task(
        run_id, spec_id=spec_id, spec_sha="s" * 40, branch=f"saffron/{spec_id}"
    )
    ledger.set_task_state(task_id, state)
    if pr_url is not None:
        ledger._db.execute(
            "UPDATE tasks SET pr_url = ? WHERE task_id = ?", (pr_url, task_id)
        )
        ledger._db.commit()
    if pushed_sha is not None:
        ledger.record_push(task_id, pushed_sha)
    return task_id


def _state(ledger, task_id):
    return ledger._db.execute(
        "SELECT state FROM tasks WHERE task_id = ?", (task_id,)
    ).fetchone()["state"]


class _FakeGh:
    """`answers[url]` is the JSON body `gh pr view` would print, or `None`
    on a failed call. Only the fields `--json` asked for show, like real
    `gh`, so a forgotten field reads absent. A `str` answer is returned as
    unparsed stdout, and a `list` answer as a wrong-shaped body.

    `default_branch` answers `gh repo view`, and `compare` answers `gh api
    .../compare/...` by merge commit, each keyed by this fake's own check.
    Only `gh pr view` urls reach `self.calls` (b-72892c)."""

    def __init__(
        self,
        answers: dict[str, dict | str | list | None],
        *,
        default_branch: str = "main",
        compare: dict[str, str] | None = None,
    ) -> None:
        self.answers = answers
        self.default_branch = default_branch
        self.compare = compare or {}
        self.calls: list[str] = []

    def __call__(self, argv: list[str]) -> subprocess.CompletedProcess[str]:
        if argv[:3] == ["gh", "repo", "view"]:
            assert "/pull/" not in argv[3]
            body = {"defaultBranchRef": {"name": self.default_branch}}
            return subprocess.CompletedProcess(argv, 0, json.dumps(body), "")
        if argv[:2] == ["gh", "api"]:
            _, _, tail = argv[2].partition("/compare/")
            default, _, commit = tail.partition("...")
            assert default == self.default_branch
            return subprocess.CompletedProcess(
                argv, 0, self.compare.get(commit, "identical"), ""
            )
        assert argv[:3] == ["gh", "pr", "view"]
        self.calls.append(argv[3])
        answer = self.answers.get(argv[3])
        if answer is None:
            return subprocess.CompletedProcess(argv, 1, "", "not found")
        if isinstance(answer, str):
            return subprocess.CompletedProcess(argv, 0, answer, "")
        if isinstance(answer, list):
            return subprocess.CompletedProcess(argv, 0, json.dumps(answer), "")
        asked = argv[argv.index("--json") + 1].split(",")
        shown = {key: value for key, value in answer.items() if key in asked}
        return subprocess.CompletedProcess(argv, 0, json.dumps(shown), "")


# This repo's own six recorded PR-carrying tasks, not invented: the ids and
# urls are the rows this machine's ledger held, and the five/one split is the
# spec's own `gh pr view` measurement of 2026-08-30. Not `git log --merges` —
# #51 was squash-merged, so that command does not list it.
_REAL_SIX = [
    ("SA-0013", "https://github.com/jtmcn/saffron/pull/51"),
    ("SA-0014", "https://github.com/jtmcn/saffron/pull/56"),
    ("SA-0015", "https://github.com/jtmcn/saffron/pull/59"),
    ("SA-0016", "https://github.com/jtmcn/saffron/pull/60"),
    ("SA-0017", "https://github.com/jtmcn/saffron/pull/64"),
    ("SA-0018", "https://github.com/jtmcn/saffron/pull/65"),
]


def test_the_real_six_tasks_reconcile_to_their_real_pull_request_states(ledger):
    """A fixture built to prove the happy path proves nothing about the
    caller — these are the repo's own tasks."""
    repo_id = _repo(ledger)
    task_ids = {
        spec_id: _task(
            ledger, repo_id, spec_id=spec_id, state="READY_FOR_REVIEW", pr_url=url
        )
        for spec_id, url in _REAL_SIX
    }
    answers: dict[str, dict | str | list | None] = {
        url: {"state": "MERGED", "reviewDecision": None, "baseRefName": "main"}
        for spec_id, url in _REAL_SIX
        if spec_id != "SA-0018"
    }
    answers["https://github.com/jtmcn/saffron/pull/65"] = {
        "state": "OPEN",
        "reviewDecision": None,
    }

    result = reconcile(ledger, repo_id, gh=_FakeGh(answers))

    for spec_id in ("SA-0013", "SA-0014", "SA-0015", "SA-0016", "SA-0017"):
        assert task_ids[spec_id] in result.merged
    assert task_ids["SA-0018"] not in result.merged
    assert _state(ledger, task_ids["SA-0018"]) == "READY_FOR_REVIEW"
    assert result.unasked == []


@pytest.mark.parametrize(
    "pr, bucket, expect_state",
    [
        ({"state": "CLOSED", "reviewDecision": None}, "rejected", "REJECTED"),
        (
            {"state": "OPEN", "reviewDecision": "CHANGES_REQUESTED"},
            "changes_requested",
            "CHANGES_REQUESTED",
        ),
        (
            {"state": "OPEN", "reviewDecision": None, "isDraft": False},
            "approved",
            "APPROVED",
        ),
        (
            {"state": "OPEN", "reviewDecision": None, "isDraft": True},
            None,
            "READY_FOR_REVIEW",
        ),
        ({"state": "OPEN", "reviewDecision": None}, None, "READY_FOR_REVIEW"),
        # The sixth mapping the module says it does not make: an unrecognised
        # `state` leaves the row exactly as it was, like an unanswerable `gh`.
        ({"state": "SOMETHING_NEW", "reviewDecision": None}, None, "READY_FOR_REVIEW"),
    ],
    ids=[
        "closed-unmerged",
        "open-changes-requested",
        "open-marked-ready",
        "open-draft",
        "open-undecided",
        "unrecognised-state",
    ],
)
def test_one_pull_request_outcome_maps_to_one_ledger_state(
    ledger, pr, bucket, expect_state
):
    repo_id = _repo(ledger)
    url = "https://github.com/jtmcn/saffron/pull/100"
    task_id = _task(
        ledger, repo_id, spec_id="SA-9001", state="READY_FOR_REVIEW", pr_url=url
    )

    result = reconcile(ledger, repo_id, gh=_FakeGh({url: pr}))

    if bucket:
        assert getattr(result, bucket) == [task_id]
    else:
        assert result.merged == result.rejected == result.changes_requested == []
        assert result.approved == []
    assert _state(ledger, task_id) == expect_state


@pytest.mark.parametrize(
    "pr, expect_state",
    [
        (
            {"state": "MERGED", "reviewDecision": None, "baseRefName": "main"},
            "MERGED",
        ),
        ({"state": "CLOSED", "reviewDecision": None}, "REJECTED"),
        (
            {"state": "OPEN", "reviewDecision": "CHANGES_REQUESTED", "isDraft": False},
            "CHANGES_REQUESTED",
        ),
        ({"state": "OPEN", "reviewDecision": None, "isDraft": False}, "APPROVED"),
        ({"state": "OPEN", "reviewDecision": None, "isDraft": True}, "APPROVED"),
    ],
    ids=["merged", "closed", "changes-requested", "still-ready", "back-to-draft"],
)
def test_an_approved_task_moves_on_and_never_back(ledger, pr, expect_state):
    """Item 52. A pull request returned to draft leaves `APPROVED` as it was."""
    repo_id = _repo(ledger)
    url = "https://github.com/jtmcn/saffron/pull/101"
    task_id = _task(ledger, repo_id, spec_id="SA-9002", state="APPROVED", pr_url=url)

    reconcile(ledger, repo_id, gh=_FakeGh({url: pr}))

    assert _state(ledger, task_id) == expect_state


@pytest.mark.parametrize(
    "broken_gh",
    [
        lambda argv: subprocess.CompletedProcess(argv, 1, "", "gh: not authenticated"),
        lambda argv: subprocess.CompletedProcess(argv, 0, "not json", ""),
        lambda argv: subprocess.CompletedProcess(argv, 0, "[]", ""),
    ],
    ids=["nonzero-exit", "unparseable", "wrong-shape"],
)
def test_a_gh_that_cannot_be_trusted_leaves_the_state_exactly_as_it_found_it(
    ledger, broken_gh
):
    """Absence of an answer is never "not merged"."""
    repo_id = _repo(ledger)
    url = "https://github.com/jtmcn/saffron/pull/103"
    task_id = _task(
        ledger, repo_id, spec_id="SA-9004", state="READY_FOR_REVIEW", pr_url=url
    )

    result = reconcile(ledger, repo_id, gh=broken_gh)

    assert result.unasked == [task_id]
    assert result.merged == result.rejected == result.changes_requested == []
    assert _state(ledger, task_id) == "READY_FOR_REVIEW"


def test_a_merged_task_never_moves_again(ledger):
    """`MERGED` is never asked about again, on this run or the next."""
    repo_id = _repo(ledger)
    url = "https://github.com/jtmcn/saffron/pull/104"
    task_id = _task(ledger, repo_id, spec_id="SA-9005", state="MERGED", pr_url=url)
    gh = _FakeGh({url: {"state": "CLOSED", "reviewDecision": None}})

    reconcile(ledger, repo_id, gh=gh)
    reconcile(ledger, repo_id, gh=gh)

    assert gh.calls == []
    assert _state(ledger, task_id) == "MERGED"


# --- A head past what PACKAGE pushed (backlog item 97) ---

_PUSHED = "a" * 40
_FIXED = "b" * 40


def test_a_head_other_than_what_package_pushed_is_reported_and_moves_no_state(
    ledger,
):
    """A review fix committed after PACKAGE reached no gate, critic or
    record. Reconcile is the one reader already asking GitHub about the pull
    request, so it names the gap — and writes nothing, because the row's
    state is still true."""
    repo_id = _repo(ledger)
    url = "https://github.com/jtmcn/saffron/pull/106"
    task_id = _task(
        ledger,
        repo_id,
        spec_id="SA-9301",
        state="READY_FOR_REVIEW",
        pr_url=url,
        pushed_sha=_PUSHED,
    )
    gh = _FakeGh({url: {"state": "OPEN", "reviewDecision": None, "headRefOid": _FIXED}})

    result = reconcile(ledger, repo_id, gh=gh)

    assert result.head_moved == [HeadMoved(task_id, _PUSHED, _FIXED)]
    assert _state(ledger, task_id) == "READY_FOR_REVIEW"


def test_a_merge_over_a_moved_head_is_reported_at_the_one_chance_there_is(ledger):
    """`MERGED` is never asked about again, so the run that sees the merge is
    the last that can say unjudged commits went in with it."""
    repo_id = _repo(ledger)
    url = "https://github.com/jtmcn/saffron/pull/107"
    task_id = _task(
        ledger,
        repo_id,
        spec_id="SA-9302",
        state="READY_FOR_REVIEW",
        pr_url=url,
        pushed_sha=_PUSHED,
    )
    gh = _FakeGh(
        {
            url: {
                "state": "MERGED",
                "reviewDecision": None,
                "headRefOid": _FIXED,
                "baseRefName": "main",
            }
        }
    )

    result = reconcile(ledger, repo_id, gh=gh)

    assert result.merged == [task_id]
    assert result.head_moved == [HeadMoved(task_id, _PUSHED, _FIXED)]


@pytest.mark.parametrize(
    "pushed, answer",
    [
        (_PUSHED, {"headRefOid": _PUSHED}),
        (_PUSHED, {}),
        (_PUSHED, {"headRefOid": ""}),
        (_PUSHED, {"headRefOid": 123}),
        (None, {"headRefOid": _FIXED}),
    ],
    ids=[
        "head-is-what-was-pushed",
        "no-head-answered",
        "empty-head",
        "head-not-a-string",
        "no-push-recorded",
    ],
)
def test_a_head_that_cannot_be_compared_is_never_called_moved(ledger, pushed, answer):
    """Absence of an answer is not a claim, here as everywhere in this module:
    only two real shas that differ say the head moved."""
    repo_id = _repo(ledger)
    url = "https://github.com/jtmcn/saffron/pull/108"
    _task(
        ledger,
        repo_id,
        spec_id="SA-9303",
        state="READY_FOR_REVIEW",
        pr_url=url,
        pushed_sha=pushed,
    )
    gh = _FakeGh({url: {"state": "OPEN", "reviewDecision": None, **answer}})

    assert reconcile(ledger, repo_id, gh=gh).head_moved == []


def _merged_head(ledger, task_id):
    return ledger._db.execute(
        "SELECT merged_head_sha FROM tasks WHERE task_id = ?", (task_id,)
    ).fetchone()["merged_head_sha"]


def _pushed_sha(ledger, task_id):
    return ledger._db.execute(
        "SELECT pushed_sha FROM tasks WHERE task_id = ?", (task_id,)
    ).fetchone()["pushed_sha"]


def test_a_merge_records_the_commit_its_pull_request_merged_at(ledger):
    """A `MERGED` row keeps the head GitHub reported for its pull request,
    whatever `pushed_sha` says: different, identical, or absent entirely
    (backlog item 97)."""
    repo_id = _repo(ledger)
    moved_url = "https://github.com/jtmcn/saffron/pull/201"
    moved = _task(
        ledger,
        repo_id,
        spec_id="SA-9401",
        state="READY_FOR_REVIEW",
        pr_url=moved_url,
        pushed_sha=_PUSHED,
    )
    same_url = "https://github.com/jtmcn/saffron/pull/202"
    same = _task(
        ledger,
        repo_id,
        spec_id="SA-9402",
        state="READY_FOR_REVIEW",
        pr_url=same_url,
        pushed_sha=_PUSHED,
    )
    unpushed_url = "https://github.com/jtmcn/saffron/pull/203"
    unpushed = _task(
        ledger,
        repo_id,
        spec_id="SA-9403",
        state="READY_FOR_REVIEW",
        pr_url=unpushed_url,
        pushed_sha=None,
    )
    gh = _FakeGh(
        {
            moved_url: {
                "state": "MERGED",
                "reviewDecision": None,
                "headRefOid": _FIXED,
                "baseRefName": "main",
            },
            same_url: {
                "state": "MERGED",
                "reviewDecision": None,
                "headRefOid": _PUSHED,
                "baseRefName": "main",
            },
            unpushed_url: {
                "state": "MERGED",
                "reviewDecision": None,
                "headRefOid": _FIXED,
                "baseRefName": "main",
            },
        }
    )

    result = reconcile(ledger, repo_id, gh=gh)

    assert set(result.merged) == {moved, same, unpushed}
    assert _merged_head(ledger, moved) == _FIXED
    assert _merged_head(ledger, same) == _PUSHED
    assert _merged_head(ledger, unpushed) == _FIXED


def test_a_head_is_recorded_only_for_an_observed_merge(ledger):
    """A merge GitHub answered with no usable head — absent, empty, or not a
    string — records nothing, and a real head over a non-merge move is left
    where `head_moved` alone already reports it (backlog item 97)."""
    repo_id = _repo(ledger)
    no_answer_url = "https://github.com/jtmcn/saffron/pull/204"
    no_answer = _task(
        ledger,
        repo_id,
        spec_id="SA-9404",
        state="READY_FOR_REVIEW",
        pr_url=no_answer_url,
        pushed_sha=_PUSHED,
    )
    empty_url = "https://github.com/jtmcn/saffron/pull/205"
    empty = _task(
        ledger,
        repo_id,
        spec_id="SA-9405",
        state="READY_FOR_REVIEW",
        pr_url=empty_url,
        pushed_sha=_PUSHED,
    )
    nonstring_url = "https://github.com/jtmcn/saffron/pull/206"
    nonstring = _task(
        ledger,
        repo_id,
        spec_id="SA-9406",
        state="READY_FOR_REVIEW",
        pr_url=nonstring_url,
        pushed_sha=_PUSHED,
    )
    changes_url = "https://github.com/jtmcn/saffron/pull/207"
    changes = _task(
        ledger,
        repo_id,
        spec_id="SA-9407",
        state="READY_FOR_REVIEW",
        pr_url=changes_url,
        pushed_sha=_PUSHED,
    )
    rejected_url = "https://github.com/jtmcn/saffron/pull/208"
    rejected = _task(
        ledger,
        repo_id,
        spec_id="SA-9408",
        state="READY_FOR_REVIEW",
        pr_url=rejected_url,
        pushed_sha=_PUSHED,
    )
    gh = _FakeGh(
        {
            no_answer_url: {
                "state": "MERGED",
                "reviewDecision": None,
                "baseRefName": "main",
            },
            empty_url: {
                "state": "MERGED",
                "reviewDecision": None,
                "headRefOid": "",
                "baseRefName": "main",
            },
            nonstring_url: {
                "state": "MERGED",
                "reviewDecision": None,
                "headRefOid": 123,
                "baseRefName": "main",
            },
            changes_url: {
                "state": "OPEN",
                "reviewDecision": "CHANGES_REQUESTED",
                "headRefOid": _FIXED,
            },
            rejected_url: {
                "state": "CLOSED",
                "reviewDecision": None,
                "headRefOid": _FIXED,
            },
        }
    )

    result = reconcile(ledger, repo_id, gh=gh)

    assert set(result.merged) == {no_answer, empty, nonstring}
    assert result.changes_requested == [changes]
    assert result.rejected == [rejected]
    # The claim is about the row, not the bucket: a merge with no usable head
    # still moves, and the head alone is what goes unrecorded.
    for task_id in (no_answer, empty, nonstring):
        assert _state(ledger, task_id) == "MERGED"
    for task_id in (no_answer, empty, nonstring, changes, rejected):
        assert _merged_head(ledger, task_id) is None


def test_a_regate_at_the_current_head_is_reported_and_moves_no_state(ledger):
    """A re-gate is read for every row asked about, before the state check
    (backlog item 97). It is reported only when its head matches the one
    GitHub answered, and it never moves a row."""
    from saffron.reconcile import Regated

    repo_id = _repo(ledger)

    def _url(n):
        return f"https://github.com/jtmcn/saffron/pull/{n}"

    moved_draft_green = _task(
        ledger,
        repo_id,
        spec_id="SA-9501",
        state="READY_FOR_REVIEW",
        pr_url=_url(501),
        pushed_sha=_PUSHED,
    )
    ledger.record_regate(
        moved_draft_green, head_sha=_FIXED, baseline_sha="z" * 40, new_failures=2
    )
    unmoved_at_pushed = _task(
        ledger,
        repo_id,
        spec_id="SA-9502",
        state="READY_FOR_REVIEW",
        pr_url=_url(502),
        pushed_sha=_PUSHED,
    )
    ledger.record_regate(
        unmoved_at_pushed, head_sha=_PUSHED, baseline_sha="z" * 40, new_failures=0
    )
    stale_regate = _task(
        ledger,
        repo_id,
        spec_id="SA-9503",
        state="READY_FOR_REVIEW",
        pr_url=_url(503),
        pushed_sha=_PUSHED,
    )
    ledger.record_regate(
        stale_regate, head_sha=_PUSHED, baseline_sha="z" * 40, new_failures=3
    )
    no_regate = _task(
        ledger,
        repo_id,
        spec_id="SA-9504",
        state="READY_FOR_REVIEW",
        pr_url=_url(504),
        pushed_sha=_PUSHED,
    )
    merged = _task(
        ledger,
        repo_id,
        spec_id="SA-9505",
        state="READY_FOR_REVIEW",
        pr_url=_url(505),
        pushed_sha=_PUSHED,
    )
    ledger.record_regate(merged, head_sha=_FIXED, baseline_sha="z" * 40, new_failures=1)
    approved = _task(
        ledger,
        repo_id,
        spec_id="SA-9506",
        state="READY_FOR_REVIEW",
        pr_url=_url(506),
        pushed_sha=_PUSHED,
    )
    ledger.record_regate(
        approved, head_sha=_FIXED, baseline_sha="z" * 40, new_failures=4
    )
    already_approved = _task(
        ledger,
        repo_id,
        spec_id="SA-9507",
        state="APPROVED",
        pr_url=_url(507),
        pushed_sha=_PUSHED,
    )
    ledger.record_regate(
        already_approved, head_sha=_FIXED, baseline_sha="z" * 40, new_failures=5
    )
    exhausted = _task(
        ledger,
        repo_id,
        spec_id="SA-9508",
        state="EXHAUSTED",
        pr_url=_url(508),
        pushed_sha=_PUSHED,
    )
    ledger.record_regate(
        exhausted, head_sha=_FIXED, baseline_sha="z" * 40, new_failures=6
    )
    not_implemented = _task(
        ledger,
        repo_id,
        spec_id="SA-9509",
        state="NOT_IMPLEMENTED",
        pr_url=_url(509),
        pushed_sha=_PUSHED,
    )
    ledger.record_regate(
        not_implemented, head_sha=_FIXED, baseline_sha="z" * 40, new_failures=7
    )
    changes_requested = _task(
        ledger,
        repo_id,
        spec_id="SA-9510",
        state="CHANGES_REQUESTED",
        pr_url=_url(510),
        pushed_sha=_PUSHED,
    )
    ledger.record_regate(
        changes_requested, head_sha=_FIXED, baseline_sha="z" * 40, new_failures=8
    )

    gh = _FakeGh(
        {
            _url(501): {
                "state": "OPEN",
                "reviewDecision": None,
                "isDraft": True,
                "headRefOid": _FIXED,
            },
            _url(502): {
                "state": "OPEN",
                "reviewDecision": None,
                "isDraft": True,
                "headRefOid": _PUSHED,
            },
            _url(503): {
                "state": "OPEN",
                "reviewDecision": None,
                "isDraft": True,
                "headRefOid": _FIXED,
            },
            _url(504): {
                "state": "OPEN",
                "reviewDecision": None,
                "isDraft": True,
                "headRefOid": _FIXED,
            },
            _url(505): {
                "state": "MERGED",
                "reviewDecision": None,
                "headRefOid": _FIXED,
                "baseRefName": "main",
            },
            _url(506): {
                "state": "OPEN",
                "reviewDecision": None,
                "isDraft": False,
                "headRefOid": _FIXED,
            },
            _url(507): {
                "state": "OPEN",
                "reviewDecision": None,
                "isDraft": False,
                "headRefOid": _FIXED,
            },
            _url(508): {
                "state": "OPEN",
                "reviewDecision": None,
                "isDraft": True,
                "headRefOid": _FIXED,
            },
            _url(509): {
                "state": "OPEN",
                "reviewDecision": None,
                "isDraft": True,
                "headRefOid": _FIXED,
            },
            _url(510): {
                "state": "OPEN",
                "reviewDecision": "CHANGES_REQUESTED",
                "headRefOid": _FIXED,
            },
        }
    )

    result = reconcile(ledger, repo_id, gh=gh)

    assert result.regated == [
        Regated(moved_draft_green, _FIXED, 2),
        Regated(unmoved_at_pushed, _PUSHED, 0),
        Regated(merged, _FIXED, 1),
        Regated(approved, _FIXED, 4),
        Regated(already_approved, _FIXED, 5),
        Regated(exhausted, _FIXED, 6),
        Regated(not_implemented, _FIXED, 7),
        Regated(changes_requested, _FIXED, 8),
    ]
    assert _state(ledger, moved_draft_green) == "READY_FOR_REVIEW"
    assert _state(ledger, unmoved_at_pushed) == "READY_FOR_REVIEW"
    assert _state(ledger, stale_regate) == "READY_FOR_REVIEW"
    assert _state(ledger, no_regate) == "READY_FOR_REVIEW"
    assert _state(ledger, merged) == "MERGED"
    assert _state(ledger, approved) == "APPROVED"
    assert _state(ledger, already_approved) == "APPROVED"
    assert _state(ledger, exhausted) == "EXHAUSTED"
    assert _state(ledger, not_implemented) == "NOT_IMPLEMENTED"
    assert _state(ledger, changes_requested) == "CHANGES_REQUESTED"


def test_the_merged_head_is_written_before_the_state_moves(ledger, monkeypatch):
    """A `MERGED` row is never asked about again, so a crash between the two
    writes must be able to lose only the second one: the head has to land
    on the ledger before the state does (backlog item 97)."""
    repo_id = _repo(ledger)
    url = "https://github.com/jtmcn/saffron/pull/209"
    _task(
        ledger,
        repo_id,
        spec_id="SA-9409",
        state="READY_FOR_REVIEW",
        pr_url=url,
        pushed_sha=_PUSHED,
    )
    gh = _FakeGh(
        {
            url: {
                "state": "MERGED",
                "reviewDecision": None,
                "headRefOid": _FIXED,
                "baseRefName": "main",
            }
        }
    )
    calls: list[str] = []
    real_record_head = ledger.record_merged_head
    real_set_state = ledger.set_task_state

    def spy_record_head(task_id, head):
        calls.append("head")
        return real_record_head(task_id, head)

    def spy_set_state(task_id, state):
        calls.append("state")
        return real_set_state(task_id, state)

    monkeypatch.setattr(ledger, "record_merged_head", spy_record_head)
    monkeypatch.setattr(ledger, "set_task_state", spy_set_state)

    reconcile(ledger, repo_id, gh=gh)

    assert calls == ["head", "state"]


def test_a_merge_a_crash_cut_short_completes_on_the_next_reconcile_without_asking(
    ledger, monkeypatch
):
    """A crash between `record_merged_head` and `set_task_state` leaves a
    merged head on a row still in a pending state. The next scan reads
    that head back and completes the row with no `gh` call, whatever
    pending state it was in (b-3e0dbe)."""
    repo_id = _repo(ledger)
    real_set_state = ledger.set_task_state

    def raising_set_state(task_id, state):
        raise RuntimeError("crash between the two writes")

    crashed = {}
    for i, state in enumerate(sorted(PR_PENDING_STATES)):
        spec_id = f"SA-95{10 + i}"
        url = f"https://github.com/jtmcn/saffron/pull/{310 + i}"
        task_id = _task(
            ledger,
            repo_id,
            spec_id=spec_id,
            state=state,
            pr_url=url,
            pushed_sha=_PUSHED,
        )
        crashed[spec_id] = (task_id, url, state)

        monkeypatch.setattr(ledger, "set_task_state", raising_set_state)
        gh = _FakeGh(
            {
                url: {
                    "state": "MERGED",
                    "reviewDecision": None,
                    "headRefOid": _FIXED,
                    "baseRefName": "main",
                }
            }
        )
        with pytest.raises(RuntimeError):
            reconcile(ledger, repo_id, gh=gh, spec_id=spec_id)
        monkeypatch.setattr(ledger, "set_task_state", real_set_state)

    for _spec_id, (task_id, _url, state) in crashed.items():
        assert _merged_head(ledger, task_id) == _FIXED
        assert _state(ledger, task_id) == state

    plain_url = "https://github.com/jtmcn/saffron/pull/399"
    plain_id = _task(
        ledger,
        repo_id,
        spec_id="SA-9599",
        state="READY_FOR_REVIEW",
        pr_url=plain_url,
        pushed_sha=_PUSHED,
    )

    dead_gh = _FakeGh({})
    result = reconcile(ledger, repo_id, gh=dead_gh)

    assert set(result.merged) == {task_id for task_id, _url, _was in crashed.values()}
    for _spec_id, (task_id, url, _was) in crashed.items():
        assert url not in dead_gh.calls
        assert _state(ledger, task_id) == "MERGED"
        assert _merged_head(ledger, task_id) == _FIXED
    assert result.unasked == [plain_id]
    assert _state(ledger, plain_id) == "READY_FOR_REVIEW"

    third = reconcile(ledger, repo_id, gh=dead_gh)
    assert third.merged == []


# --- An `EXHAUSTED` draft that merges anyway (backlog item b-8e30bd) ---


def test_a_merged_draft_moves_its_exhausted_task_to_merged(ledger):
    """A draft PACKAGE opened for a task that ran out of budget can still
    merge. The merged answer applies through the writes a pending row's
    merge already uses. A crash-recovered row with its head on the
    ledger completes with no `gh` call."""
    repo_id = _repo(ledger)
    moved_url = "https://github.com/jtmcn/saffron/pull/301"
    moved = _task(ledger, repo_id, spec_id="SA-9601", state="REVIEWING")
    ledger.set_task_package(
        moved,
        "EXHAUSTED",
        branch="saffron/SA-9601",
        pushed_sha=_PUSHED,
        pr_url=moved_url,
    )
    crashed_url = "https://github.com/jtmcn/saffron/pull/302"
    crashed = _task(ledger, repo_id, spec_id="SA-9602", state="REBUTTING")
    ledger.set_task_package(
        crashed,
        "EXHAUSTED",
        branch="saffron/SA-9602",
        pushed_sha=_PUSHED,
        pr_url=crashed_url,
    )
    ledger.record_merged_head(crashed, _FIXED)
    gh = _FakeGh(
        {
            moved_url: {
                "state": "MERGED",
                "reviewDecision": None,
                "headRefOid": _FIXED,
                "baseRefName": "main",
            }
        }
    )

    result = reconcile(ledger, repo_id, gh=gh)

    assert set(result.merged) == {moved, crashed}
    assert _state(ledger, moved) == "MERGED"
    assert _state(ledger, crashed) == "MERGED"
    assert _merged_head(ledger, moved) == _FIXED
    assert result.head_moved == [HeadMoved(moved, _PUSHED, _FIXED)]
    assert crashed_url not in gh.calls


def test_an_exhausted_task_moves_on_no_answer_but_a_merge(ledger):
    """Every other answer about an `EXHAUSTED` row's pull request leaves it
    `EXHAUSTED`. The nine rows with a pull request drive every answer
    `_pr_status` can give: the six it returns as an object, and the three
    it turns into `None`."""
    repo_id = _repo(ledger)

    def _exhausted(spec_id, url):
        task_id = _task(ledger, repo_id, spec_id=spec_id, state="REVIEWING")
        ledger.set_task_package(
            task_id,
            "EXHAUSTED",
            branch=f"saffron/{spec_id}",
            pushed_sha=_PUSHED,
            pr_url=url,
        )
        return task_id

    claimed = {
        "closed": ({"state": "CLOSED", "reviewDecision": None}, "SA-9701"),
        "changes-requested": (
            {"state": "OPEN", "reviewDecision": "CHANGES_REQUESTED"},
            "SA-9702",
        ),
        "marked-ready": (
            {"state": "OPEN", "reviewDecision": None, "isDraft": False},
            "SA-9703",
        ),
        "open-draft": (
            {"state": "OPEN", "reviewDecision": None, "isDraft": True},
            "SA-9704",
        ),
        "open-no-isdraft-field": ({"state": "OPEN", "reviewDecision": None}, "SA-9705"),
        "unrecognised-state": (
            {"state": "SOMETHING_NEW", "reviewDecision": None},
            "SA-9706",
        ),
    }
    answers: dict[str, dict | str | list | None] = {}
    task_ids: dict[str, int] = {}
    for i, (label, (pr, spec_id)) in enumerate(claimed.items()):
        url = f"https://github.com/jtmcn/saffron/pull/{700 + i}"
        task_ids[label] = _exhausted(spec_id, url)
        answers[url] = pr

    unanswerable = {
        "nonzero-exit": (None, "SA-9710"),
        "unparseable": ("not json", "SA-9711"),
        "wrong-shape": ([], "SA-9712"),
    }
    for i, (label, (answer, spec_id)) in enumerate(unanswerable.items()):
        url = f"https://github.com/jtmcn/saffron/pull/{710 + i}"
        task_ids[label] = _exhausted(spec_id, url)
        answers[url] = answer

    no_pr_null = _task(ledger, repo_id, spec_id="SA-9720", state="EXHAUSTED")
    no_pr_empty = _task(
        ledger, repo_id, spec_id="SA-9721", state="EXHAUSTED", pr_url=""
    )

    gh = _FakeGh(answers)
    result = reconcile(ledger, repo_id, gh=gh)

    for label in claimed:
        task_id = task_ids[label]
        assert _state(ledger, task_id) == "EXHAUSTED"
        assert task_id not in result.unasked
    for label in unanswerable:
        task_id = task_ids[label]
        assert _state(ledger, task_id) == "EXHAUSTED"
        assert task_id in result.unasked
    assert result.merged == result.rejected == result.changes_requested == []
    assert result.approved == []
    assert sorted(gh.calls) == sorted(answers)
    assert _state(ledger, no_pr_null) == "EXHAUSTED"
    assert _state(ledger, no_pr_empty) == "EXHAUSTED"


# --- A `REBUTTAL_UNJUDGED` row carrying a pull request (`SA-0331`) ---


def test_a_merged_pull_request_moves_its_rebuttal_unjudged_row_to_merged(ledger):
    """A pull request carried by a `REBUTTAL_UNJUDGED` row can merge like any
    other's. The merged answer applies through the writes a pending row's
    merge already uses. A crash-recovered row with its head on the ledger
    completes with no `gh` call."""
    repo_id = _repo(ledger)
    moved_url = "https://github.com/jtmcn/saffron/pull/811"
    moved = _task(ledger, repo_id, spec_id="SA-9801", state="REBUTTING")
    ledger.set_task_package(
        moved,
        "REBUTTAL_UNJUDGED",
        branch="saffron/SA-9801",
        pushed_sha=_PUSHED,
        pr_url=moved_url,
    )
    crashed_url = "https://github.com/jtmcn/saffron/pull/812"
    crashed = _task(ledger, repo_id, spec_id="SA-9802", state="REBUTTING")
    ledger.set_task_package(
        crashed,
        "REBUTTAL_UNJUDGED",
        branch="saffron/SA-9802",
        pushed_sha=_PUSHED,
        pr_url=crashed_url,
    )
    ledger.record_merged_head(crashed, _FIXED)
    gh = _FakeGh(
        {
            moved_url: {
                "state": "MERGED",
                "reviewDecision": None,
                "headRefOid": _FIXED,
                "baseRefName": "main",
            }
        }
    )

    result = reconcile(ledger, repo_id, gh=gh)

    assert set(result.merged) == {moved, crashed}
    assert _state(ledger, moved) == "MERGED"
    assert _state(ledger, crashed) == "MERGED"
    assert _merged_head(ledger, moved) == _FIXED
    assert result.head_moved == [HeadMoved(moved, _PUSHED, _FIXED)]
    assert crashed_url not in gh.calls


def test_a_rebuttal_unjudged_row_is_asked_and_moves_on_no_answer_but_a_merge(ledger):
    """Every other answer about a `REBUTTAL_UNJUDGED` row's pull request
    leaves it `REBUTTAL_UNJUDGED`. The nine rows with a pull request drive
    every answer `_pr_status` can give: the six it returns as an object, and
    the three it turns into `None`. One of the six also carries a moved
    head and a matching re-gate, reported without writing `pushed_sha`."""
    repo_id = _repo(ledger)

    def _rebutting(spec_id, url):
        task_id = _task(ledger, repo_id, spec_id=spec_id, state="REBUTTING")
        ledger.set_task_package(
            task_id,
            "REBUTTAL_UNJUDGED",
            branch=f"saffron/{spec_id}",
            pushed_sha=_PUSHED,
            pr_url=url,
        )
        return task_id

    claimed = {
        "closed": ({"state": "CLOSED", "reviewDecision": None}, "SA-9811"),
        "changes-requested": (
            {
                "state": "OPEN",
                "reviewDecision": "CHANGES_REQUESTED",
                "headRefOid": _FIXED,
            },
            "SA-9812",
        ),
        "marked-ready": (
            {"state": "OPEN", "reviewDecision": None, "isDraft": False},
            "SA-9813",
        ),
        "open-draft": (
            {"state": "OPEN", "reviewDecision": None, "isDraft": True},
            "SA-9814",
        ),
        "open-no-isdraft-field": ({"state": "OPEN", "reviewDecision": None}, "SA-9815"),
        "unrecognised-state": (
            {"state": "SOMETHING_NEW", "reviewDecision": None},
            "SA-9816",
        ),
    }
    answers: dict[str, dict | str | list | None] = {}
    task_ids: dict[str, int] = {}
    for i, (label, (pr, spec_id)) in enumerate(claimed.items()):
        url = f"https://github.com/jtmcn/saffron/pull/{800 + i}"
        task_ids[label] = _rebutting(spec_id, url)
        answers[url] = pr

    unanswerable = {
        "nonzero-exit": (None, "SA-9820"),
        "unparseable": ("not json", "SA-9821"),
        "wrong-shape": ([], "SA-9822"),
    }
    for i, (label, (answer, spec_id)) in enumerate(unanswerable.items()):
        url = f"https://github.com/jtmcn/saffron/pull/{810 + i}"
        task_ids[label] = _rebutting(spec_id, url)
        answers[url] = answer

    no_pr_null = _task(ledger, repo_id, spec_id="SA-9830", state="REBUTTAL_UNJUDGED")
    no_pr_empty = _task(
        ledger, repo_id, spec_id="SA-9831", state="REBUTTAL_UNJUDGED", pr_url=""
    )

    moved = task_ids["changes-requested"]
    ledger.record_regate(moved, head_sha=_FIXED, baseline_sha="z" * 40, new_failures=3)

    gh = _FakeGh(answers)
    result = reconcile(ledger, repo_id, gh=gh)

    for label in claimed:
        task_id = task_ids[label]
        assert _state(ledger, task_id) == "REBUTTAL_UNJUDGED"
        assert task_id not in result.unasked
    for label in unanswerable:
        task_id = task_ids[label]
        assert _state(ledger, task_id) == "REBUTTAL_UNJUDGED"
        assert task_id in result.unasked
    assert result.merged == result.rejected == result.changes_requested == []
    assert result.approved == []
    assert sorted(gh.calls) == sorted(answers)
    assert _state(ledger, no_pr_null) == "REBUTTAL_UNJUDGED"
    assert _state(ledger, no_pr_empty) == "REBUTTAL_UNJUDGED"

    # Reported, not acted on: the moved head and its matching re-gate show
    # up, and `pushed_sha` stays at the head this task pushed.
    assert HeadMoved(moved, _PUSHED, _FIXED) in result.head_moved
    assert Regated(moved, _FIXED, 3) in result.regated
    assert _pushed_sha(ledger, moved) == _PUSHED

    # A second scan reports both again.
    again = reconcile(ledger, repo_id, gh=gh)
    assert HeadMoved(moved, _PUSHED, _FIXED) in again.head_moved
    assert Regated(moved, _FIXED, 3) in again.regated


# --- A `REVIEW_INCOMPLETE` row carrying a pull request (`SA-0330`, `b-e9dd4c`) ---


def test_a_review_incomplete_row_is_asked_and_moves_on_no_answer_but_a_merge(ledger):
    """`reconcile` asks about a `REVIEW_INCOMPLETE` row carrying a pull
    request, and a merge is the one answer that moves it: `MERGED`, with
    the merged head recorded. A row a crash left with its merged head on
    the ledger completes with no `gh` call. Every other answer leaves the
    row `REVIEW_INCOMPLETE`: the six `_next_state` reads other than a
    merge, and the three `_pr_status` turns into `None`. A null and an
    empty `pr_url` are never asked."""
    repo_id = _repo(ledger)

    def _reviewing(spec_id, url):
        task_id = _task(ledger, repo_id, spec_id=spec_id, state="REVIEWING")
        ledger.set_task_package(
            task_id,
            "REVIEW_INCOMPLETE",
            branch=f"saffron/{spec_id}",
            pushed_sha=_PUSHED,
            pr_url=url,
        )
        return task_id

    merged_url = "https://github.com/jtmcn/saffron/pull/900"
    merged_task = _reviewing("SA-9901", merged_url)
    crashed_url = "https://github.com/jtmcn/saffron/pull/901"
    crashed_task = _reviewing("SA-9902", crashed_url)
    ledger.record_merged_head(crashed_task, _FIXED)

    claimed = {
        "closed": ({"state": "CLOSED", "reviewDecision": None}, "SA-9911"),
        "changes-requested": (
            {"state": "OPEN", "reviewDecision": "CHANGES_REQUESTED"},
            "SA-9912",
        ),
        "marked-ready": (
            {"state": "OPEN", "reviewDecision": None, "isDraft": False},
            "SA-9913",
        ),
        "open-draft": (
            {"state": "OPEN", "reviewDecision": None, "isDraft": True},
            "SA-9914",
        ),
        "open-no-isdraft-field": ({"state": "OPEN", "reviewDecision": None}, "SA-9915"),
        "unrecognised-state": (
            {"state": "SOMETHING_NEW", "reviewDecision": None},
            "SA-9916",
        ),
    }
    answers: dict[str, dict | str | list | None] = {
        merged_url: {
            "state": "MERGED",
            "reviewDecision": None,
            "headRefOid": _FIXED,
            "baseRefName": "main",
        }
    }
    task_ids: dict[str, int] = {}
    for i, (label, (pr, spec_id)) in enumerate(claimed.items()):
        url = f"https://github.com/jtmcn/saffron/pull/{910 + i}"
        task_ids[label] = _reviewing(spec_id, url)
        answers[url] = pr

    unanswerable = {
        "nonzero-exit": (None, "SA-9920"),
        "unparseable": ("not json", "SA-9921"),
        "wrong-shape": ([], "SA-9922"),
    }
    for i, (label, (answer, spec_id)) in enumerate(unanswerable.items()):
        url = f"https://github.com/jtmcn/saffron/pull/{930 + i}"
        task_ids[label] = _reviewing(spec_id, url)
        answers[url] = answer

    no_pr_null = _task(ledger, repo_id, spec_id="SA-9930", state="REVIEW_INCOMPLETE")
    no_pr_empty = _task(
        ledger, repo_id, spec_id="SA-9931", state="REVIEW_INCOMPLETE", pr_url=""
    )

    gh = _FakeGh(answers)
    result = reconcile(ledger, repo_id, gh=gh)

    assert set(result.merged) == {merged_task, crashed_task}
    assert _state(ledger, merged_task) == "MERGED"
    assert _state(ledger, crashed_task) == "MERGED"
    assert _merged_head(ledger, merged_task) == _FIXED
    assert HeadMoved(merged_task, _PUSHED, _FIXED) in result.head_moved
    assert crashed_url not in gh.calls

    for label in claimed:
        task_id = task_ids[label]
        assert _state(ledger, task_id) == "REVIEW_INCOMPLETE"
        assert task_id not in result.unasked
    for label in unanswerable:
        task_id = task_ids[label]
        assert _state(ledger, task_id) == "REVIEW_INCOMPLETE"
        assert task_id in result.unasked
    assert result.rejected == result.changes_requested == result.approved == []
    assert sorted(gh.calls) == sorted(answers)
    assert _state(ledger, no_pr_null) == "REVIEW_INCOMPLETE"
    assert _state(ledger, no_pr_empty) == "REVIEW_INCOMPLETE"


# --- `saffron adopt`'s row: a `NOT_IMPLEMENTED` task with a by-hand pull
# request named onto it (b-a7e5f3) ---


def test_a_not_implemented_task_with_an_adopted_pull_request_moves_only_on_a_merge(
    ledger,
):
    """A `NOT_IMPLEMENTED` row that `saffron adopt` named a pull request
    onto follows the same merge-only rule an `EXHAUSTED` draft does. Every
    answer but a merge leaves it exactly as it was, and a merge writes
    `MERGED` and records the reported head. Driven over the nine answers
    `_pr_status` can give, plus a null and an empty `pr_url` that must never
    be asked."""
    repo_id = _repo(ledger)

    def _adopted(spec_id, url):
        return _task(
            ledger, repo_id, spec_id=spec_id, state="NOT_IMPLEMENTED", pr_url=url
        )

    merged_url = "https://github.com/jtmcn/saffron/pull/502"
    merged_task = _adopted("SA-9601", merged_url)

    claimed = {
        "closed": ({"state": "CLOSED", "reviewDecision": None}, "SA-9611"),
        "changes-requested": (
            {"state": "OPEN", "reviewDecision": "CHANGES_REQUESTED"},
            "SA-9612",
        ),
        "marked-ready": (
            {"state": "OPEN", "reviewDecision": None, "isDraft": False},
            "SA-9613",
        ),
        "open-draft": (
            {"state": "OPEN", "reviewDecision": None, "isDraft": True},
            "SA-9614",
        ),
        "open-no-isdraft-field": ({"state": "OPEN", "reviewDecision": None}, "SA-9615"),
        "unrecognised-state": (
            {"state": "SOMETHING_NEW", "reviewDecision": None},
            "SA-9616",
        ),
    }
    answers: dict[str, dict | str | list | None] = {
        merged_url: {
            "state": "MERGED",
            "reviewDecision": None,
            "headRefOid": _FIXED,
            "baseRefName": "main",
        }
    }
    task_ids: dict[str, int] = {}
    for i, (label, (pr, spec_id)) in enumerate(claimed.items()):
        url = f"https://github.com/jtmcn/saffron/pull/{620 + i}"
        task_ids[label] = _adopted(spec_id, url)
        answers[url] = pr

    unanswerable = {
        "nonzero-exit": (None, "SA-9630"),
        "unparseable": ("not json", "SA-9631"),
        "wrong-shape": ([], "SA-9632"),
    }
    for i, (label, (answer, spec_id)) in enumerate(unanswerable.items()):
        url = f"https://github.com/jtmcn/saffron/pull/{630 + i}"
        task_ids[label] = _adopted(spec_id, url)
        answers[url] = answer

    no_pr_null = _task(ledger, repo_id, spec_id="SA-9640", state="NOT_IMPLEMENTED")
    no_pr_empty = _task(
        ledger, repo_id, spec_id="SA-9641", state="NOT_IMPLEMENTED", pr_url=""
    )

    gh = _FakeGh(answers)
    result = reconcile(ledger, repo_id, gh=gh)

    assert result.merged == [merged_task]
    assert _state(ledger, merged_task) == "MERGED"
    assert _merged_head(ledger, merged_task) == _FIXED
    for label in claimed:
        task_id = task_ids[label]
        assert _state(ledger, task_id) == "NOT_IMPLEMENTED"
        assert task_id not in result.unasked
    for label in unanswerable:
        task_id = task_ids[label]
        assert _state(ledger, task_id) == "NOT_IMPLEMENTED"
        assert task_id in result.unasked
    assert result.rejected == result.changes_requested == result.approved == []
    assert sorted(gh.calls) == sorted(answers)
    assert _state(ledger, no_pr_null) == "NOT_IMPLEMENTED"
    assert _state(ledger, no_pr_empty) == "NOT_IMPLEMENTED"


def test_a_merged_exhausted_parent_admits_its_child_to_the_queue(tmp_path, ledger):
    """`build_queue` refuses a child whose only parent row is a dead
    `EXHAUSTED` state. Once `reconcile` reads a merged answer for that
    parent's draft, the same scan admits the child and refuses nothing."""
    from saffron.scheduler import build_queue

    specs_dir = tmp_path / "specs"
    specs_dir.mkdir()
    parent_id, child_id = "SA-9801", "SA-9802"
    (specs_dir / "parent.md").write_text(
        f"---\nid: {parent_id}\ntitle: Parent\ntype: chore\n---\n\nParent body.\n"
    )
    (specs_dir / "child.md").write_text(
        f"---\nid: {child_id}\ntitle: Child\ntype: chore\n"
        f"depends_on: [{parent_id}]\n---\n\nChild body.\n"
    )

    parent_spec, parent_sha = load_spec(specs_dir / "parent.md")
    repo_id = _repo(ledger)
    run_id = ledger.create_run(repo_id, base_sha="a" * 40)
    parent_task = ledger.create_task(
        run_id, spec_id=parent_spec.id, spec_sha=parent_sha, branch="saffron/SA-9801"
    )
    url = "https://github.com/jtmcn/saffron/pull/901"
    ledger.set_task_package(
        parent_task,
        "EXHAUSTED",
        branch="saffron/SA-9801",
        pushed_sha=_PUSHED,
        pr_url=url,
    )

    before_candidates, before_refusals = build_queue(specs_dir, repo_id, ledger)
    assert [c.spec.id for c in before_candidates] == []
    assert len(before_refusals) == 1
    assert before_refusals[0].path == specs_dir / "child.md"
    assert "EXHAUSTED" in before_refusals[0].reason

    gh = _FakeGh(
        {url: {"state": "MERGED", "reviewDecision": None, "baseRefName": "main"}}
    )
    reconcile(ledger, repo_id, gh=gh)

    assert _state(ledger, parent_task) == "MERGED"
    after_candidates, after_refusals = build_queue(specs_dir, repo_id, ledger)
    assert [c.spec.id for c in after_candidates] == [child_id]
    assert after_refusals == []


def test_stamp_orphaned_only_fires_when_the_caller_asserts_the_premise(ledger):
    """Default `False` leaves in-flight rows untouched even while the
    pull-request half runs; `stamp_orphaned=True` stamps them all."""
    repo_id = _repo(ledger)
    in_flight_ids = [
        _task(ledger, repo_id, spec_id=f"SA-{9100 + i}", state=state)
        for i, state in enumerate(sorted(IN_FLIGHT_STATES))
    ]
    url = "https://github.com/jtmcn/saffron/pull/105"
    pr_task = _task(
        ledger, repo_id, spec_id="SA-9200", state="READY_FOR_REVIEW", pr_url=url
    )
    gh = _FakeGh(
        {url: {"state": "MERGED", "reviewDecision": None, "baseRefName": "main"}}
    )

    default = reconcile(ledger, repo_id, gh=gh)
    assert default.orphaned == []
    assert default.merged == [pr_task]
    for task_id in in_flight_ids:
        assert _state(ledger, task_id) in IN_FLIGHT_STATES

    asserted = reconcile(ledger, repo_id, gh=gh, stamp_orphaned=True)
    assert sorted(asserted.orphaned) == sorted(in_flight_ids)
    for task_id in in_flight_ids:
        assert _state(ledger, task_id) == "ORPHANED"


def test_each_state_reconcile_writes_reaches_the_origin_at_exit(routed_ledger):
    """Each state `reconcile` writes reaches the origin once
    `push_unpushed` runs, the way a command's own exit runs it. Driven
    for five: `MERGED` with its `task_merged_head`, `REJECTED`,
    `CHANGES_REQUESTED`, `APPROVED`, and the `ORPHANED` stamp
    `stamp_orphaned` writes."""
    from saffron.record.refs import RefsRecord
    from saffron.record.routed import RoutedRecord

    ledger, repo_id, origin = routed_ledger
    merged_url = "https://github.com/o/r/pull/501"
    rejected_url = "https://github.com/o/r/pull/502"
    changes_url = "https://github.com/o/r/pull/503"
    approved_url = "https://github.com/o/r/pull/504"

    merged = _task(
        ledger, repo_id, spec_id="SY-M", state="READY_FOR_REVIEW", pr_url=merged_url
    )
    rejected = _task(
        ledger, repo_id, spec_id="SY-J", state="READY_FOR_REVIEW", pr_url=rejected_url
    )
    changes = _task(
        ledger, repo_id, spec_id="SY-C", state="READY_FOR_REVIEW", pr_url=changes_url
    )
    approved = _task(
        ledger, repo_id, spec_id="SY-A", state="READY_FOR_REVIEW", pr_url=approved_url
    )
    orphan = _task(ledger, repo_id, spec_id="SY-O", state="IMPLEMENTING")

    assert isinstance(ledger._record, RoutedRecord)
    refused = ledger._record.push_unpushed()
    assert refused == []

    gh = _FakeGh(
        {
            merged_url: {
                "state": "MERGED",
                "reviewDecision": None,
                "headRefOid": "f" * 40,
                "baseRefName": "main",
            },
            rejected_url: {"state": "CLOSED", "reviewDecision": None},
            changes_url: {"state": "OPEN", "reviewDecision": "CHANGES_REQUESTED"},
            approved_url: {"state": "OPEN", "reviewDecision": None, "isDraft": False},
        }
    )

    reconcile(ledger, repo_id, gh=gh, stamp_orphaned=True)

    refused = ledger._record.push_unpushed()
    assert refused == []

    def kinds(task_id: int) -> list[str]:
        key = ledger.record_key(task_id)
        assert key is not None
        return [fact.kind for fact in RefsRecord(origin).read(key)]

    assert "task_merged_head" in kinds(merged)
    assert "task_state" in kinds(rejected)
    assert "task_state" in kinds(changes)
    assert "task_state" in kinds(approved)
    assert "task_state" in kinds(orphan)
    assert _state(ledger, merged) == "MERGED"
    assert _state(ledger, rejected) == "REJECTED"
    assert _state(ledger, changes) == "CHANGES_REQUESTED"
    assert _state(ledger, approved) == "APPROVED"
    assert _state(ledger, orphan) == "ORPHANED"


# --- A merge landed off the default branch (b-72892c) ---

_DEFAULT = "trunk"  # Not "main", to catch a hardcoded guess.
_MERGE_COMMIT = "e" * 40
_LANDING_HEAD = "f" * 40  # A left row must not record it as merged.


def _no_gh_call(argv):
    raise AssertionError(f"unexpected gh call: {argv}")


def _landing_gh(pr_body, *, repo_view=None, compare=None):
    """A `gh` double for one pull request's landing check. `pr_body`
    answers `gh pr view`. `repo_view` answers `gh repo view` with its
    stdout body, or fails outright on `None`. `compare` answers `gh api
    .../compare/...` with a status, or fails outright on `None`. Every
    `gh repo view` call is asserted to receive the cut repo url, never the
    pull request url, and every compare call to name `_DEFAULT` first."""

    def gh(argv):
        if argv[:3] == ["gh", "pr", "view"]:
            if isinstance(pr_body, str):
                return subprocess.CompletedProcess(argv, 0, pr_body, "")
            asked = argv[argv.index("--json") + 1].split(",")
            body = {"headRefOid": _LANDING_HEAD, **pr_body}
            shown = {k: v for k, v in body.items() if k in asked}
            return subprocess.CompletedProcess(argv, 0, json.dumps(shown), "")
        if argv[:3] == ["gh", "repo", "view"]:
            assert "/pull/" not in argv[3]
            if repo_view is None:
                return subprocess.CompletedProcess(argv, 1, "", "not found")
            body = repo_view if isinstance(repo_view, str) else json.dumps(repo_view)
            return subprocess.CompletedProcess(argv, 0, body, "")
        if argv[:2] == ["gh", "api"]:
            path = argv[2]
            assert path.startswith("repos/") and "/compare/" in path
            left = path.split("/compare/", 1)[1]
            assert left.startswith(f"{_DEFAULT}...{_MERGE_COMMIT}")
            if compare is None:
                return subprocess.CompletedProcess(argv, 1, "", "no such commit")
            return subprocess.CompletedProcess(argv, 0, compare, "")
        raise AssertionError(f"unexpected gh call: {argv}")

    return gh


_LANDED = {"defaultBranchRef": {"name": _DEFAULT}}

# Each case's `gh` double and outcome: `moved`, `left` or `unasked`. An
# unreadable default branch sits beside base `main`, so a guess of it dies.
_LANDING_CASES = [
    (
        "default-base-no-commit",
        _landing_gh({"state": "MERGED", "baseRefName": _DEFAULT}, repo_view=_LANDED),
        ("moved", None),
    ),
    (
        "default-base-with-commit",
        _landing_gh(
            {
                "state": "MERGED",
                "baseRefName": _DEFAULT,
                "mergeCommit": {"oid": _MERGE_COMMIT},
            },
            repo_view=_LANDED,
        ),
        ("moved", None),
    ),
    (
        "other-base-behind",
        _landing_gh(
            {
                "state": "MERGED",
                "baseRefName": "saffron/SA-0445",
                "mergeCommit": {"oid": _MERGE_COMMIT},
            },
            repo_view=_LANDED,
            compare="behind",
        ),
        ("moved", None),
    ),
    (
        "other-base-identical",
        _landing_gh(
            {
                "state": "MERGED",
                "baseRefName": "saffron/SA-0445",
                "mergeCommit": {"oid": _MERGE_COMMIT},
            },
            repo_view=_LANDED,
            compare="identical",
        ),
        ("moved", None),
    ),
    (
        "other-base-ahead",
        _landing_gh(
            {
                "state": "MERGED",
                "baseRefName": "saffron/SA-0445",
                "mergeCommit": {"oid": _MERGE_COMMIT},
            },
            repo_view=_LANDED,
            compare="ahead",
        ),
        ("left", "saffron/SA-0445"),
    ),
    (
        "other-base-diverged",
        _landing_gh(
            {
                "state": "MERGED",
                "baseRefName": "saffron/SA-0445",
                "mergeCommit": {"oid": _MERGE_COMMIT},
            },
            repo_view=_LANDED,
            compare="diverged",
        ),
        ("left", "saffron/SA-0445"),
    ),
    (
        "no-base-field",
        _landing_gh({"state": "MERGED"}),
        ("unasked", None),
    ),
    (
        "non-default-base-no-commit",
        _landing_gh(
            {"state": "MERGED", "baseRefName": "saffron/SA-0445"},
            repo_view=_LANDED,
        ),
        ("unasked", None),
    ),
    (
        "non-default-base-empty-commit",
        _landing_gh(
            {
                "state": "MERGED",
                "baseRefName": "saffron/SA-0445",
                "mergeCommit": {},
            },
            repo_view=_LANDED,
        ),
        ("unasked", None),
    ),
    (
        "repo-view-fails",
        _landing_gh({"state": "MERGED", "baseRefName": "main"}, repo_view=None),
        ("unasked", None),
    ),
    (
        "repo-view-unparseable",
        _landing_gh(
            {"state": "MERGED", "baseRefName": "main"},
            repo_view="not json",
        ),
        ("unasked", None),
    ),
    (
        "repo-view-wrong-shape",
        _landing_gh({"state": "MERGED", "baseRefName": "main"}, repo_view="[]"),
        ("unasked", None),
    ),
    (
        "repo-view-null-ref",
        _landing_gh(
            {"state": "MERGED", "baseRefName": "main"},
            repo_view=json.dumps({"defaultBranchRef": None}),
        ),
        ("unasked", None),
    ),
    (
        "repo-view-null-name",
        _landing_gh(
            {"state": "MERGED", "baseRefName": "main"},
            repo_view=json.dumps({"defaultBranchRef": {"name": None}}),
        ),
        ("unasked", None),
    ),
    (
        "compare-fails",
        _landing_gh(
            {
                "state": "MERGED",
                "baseRefName": "saffron/SA-0445",
                "mergeCommit": {"oid": _MERGE_COMMIT},
            },
            repo_view=_LANDED,
            compare=None,
        ),
        ("unasked", None),
    ),
    (
        "compare-unknown-status",
        _landing_gh(
            {
                "state": "MERGED",
                "baseRefName": "saffron/SA-0445",
                "mergeCommit": {"oid": _MERGE_COMMIT},
            },
            repo_view=_LANDED,
            compare="unknown",
        ),
        ("unasked", None),
    ),
]


def test_a_pull_request_merged_off_the_default_branch_leaves_its_task_as_it_was(
    ledger,
):
    """`reconcile` moves a row to `MERGED` only once the default branch is
    confirmed to hold the pull request's merge commit, never its head. An
    untrustworthy answer leaves the row as it was and counts it unasked.
    It is never moved, and never named as left off the default branch."""
    from saffron.reconcile import MERGE_ONLY_STATES, PR_PENDING_STATES, Left

    repo_id = _repo(ledger)
    asked = sorted(PR_PENDING_STATES | MERGE_ONLY_STATES)
    cases = [
        (f"{name}-{state}", gh, outcome, state)
        for name, gh, outcome in _LANDING_CASES
        for state in asked
    ]
    for i, (name, gh, (kind, base), state) in enumerate(cases):
        spec_id = f"SA-LAND-{name}"
        url = f"https://github.com/owner/repo/pull/{1000 + i}"
        task_id = _task(ledger, repo_id, spec_id=spec_id, state=state, pr_url=url)

        result = reconcile(ledger, repo_id, gh=gh, spec_id=spec_id)

        if kind == "moved":
            assert result.merged == [task_id], name
            assert result.left == [], name
            assert result.unasked == [], name
            assert _state(ledger, task_id) == "MERGED", name
            assert _merged_head(ledger, task_id) == _LANDING_HEAD, name
        elif kind == "left":
            assert base is not None, name
            assert result.merged == [], name
            assert result.left == [Left(task_id, base)], name
            assert result.unasked == [], name
            assert _state(ledger, task_id) == state, name
            assert _merged_head(ledger, task_id) is None, name
        else:
            assert result.merged == [], name
            assert result.left == [], name
            assert result.unasked == [task_id], name
            assert _state(ledger, task_id) == state, name
            assert _merged_head(ledger, task_id) is None, name

    for j, url in enumerate(_UNSPLITTABLE_URLS):
        spec_id = f"SA-LAND-url-{j}"
        task_id = _task(
            ledger, repo_id, spec_id=spec_id, state="READY_FOR_REVIEW", pr_url=url
        )
        result = reconcile(ledger, repo_id, gh=_pr_view_only_gh(), spec_id=spec_id)
        assert result.unasked == [task_id], url
        assert _state(ledger, task_id) == "READY_FOR_REVIEW", url


_UNSPLITTABLE_URLS = [
    "https://github.com/owner/repo",
    "https://github.com/owner/repo/pull/",
    "https://github.com/pull/42",
    "https://github.com/repo/pull/5",
]


def _pr_view_only_gh():
    """A merged answer whose landing check would move the row, refusing
    any `gh` call past `gh pr view`."""
    landing = _landing_gh(
        {
            "state": "MERGED",
            "baseRefName": "saffron/SA-0445",
            "mergeCommit": {"oid": _MERGE_COMMIT},
        },
        repo_view=_LANDED,
        compare="behind",
    )

    def gh(argv):
        assert argv[:3] == ["gh", "pr", "view"], argv
        return landing(argv)

    return gh


@pytest.mark.parametrize(
    "pr_url",
    _UNSPLITTABLE_URLS,
    ids=["no-pull-tail", "no-number", "no-owner-and-repo", "one-path-segment"],
)
def test_an_unsplittable_pull_request_url_is_unasked_with_no_gh_call(ledger, pr_url):
    """A `pr_url` the check cannot cut into a repo url and an owner/repo
    never raises, and never reaches `gh` at all (b-72892c)."""
    repo_id = _repo(ledger)
    task_id = _task(
        ledger, repo_id, spec_id="SA-9701", state="READY_FOR_REVIEW", pr_url=pr_url
    )
    result = reconcile(ledger, repo_id, gh=_pr_view_only_gh())

    assert result.unasked == [task_id]
    assert _state(ledger, task_id) == "READY_FOR_REVIEW"


def test_a_kept_orphaned_row_with_a_pull_request_moves_only_on_a_merge(ledger):
    """`ORPHANED` joins `MERGE_ONLY_STATES`, so a kept row carrying a
    `pr_url` is asked like `REBUTTAL_UNJUDGED` and `EXHAUSTED`. Every
    answer but a landed merge leaves it `ORPHANED`, and one with no
    `pr_url` at all is never asked."""
    repo_id = _repo(ledger)

    def _orphan(spec_id, url=None):
        return _task(ledger, repo_id, spec_id=spec_id, state="ORPHANED", pr_url=url)

    merged_url = "https://github.com/jtmcn/saffron/pull/701"
    merged_task = _orphan("SA-9710", merged_url)
    closed_url = "https://github.com/jtmcn/saffron/pull/702"
    closed_task = _orphan("SA-9711", closed_url)
    open_url = "https://github.com/jtmcn/saffron/pull/703"
    open_task = _orphan("SA-9712", open_url)
    changes_url = "https://github.com/jtmcn/saffron/pull/704"
    changes_task = _orphan("SA-9713", changes_url)
    ready_url = "https://github.com/jtmcn/saffron/pull/705"
    ready_task = _orphan("SA-9714", ready_url)
    no_pr = _orphan("SA-9715")
    rebut_url = "https://github.com/jtmcn/saffron/pull/706"
    rebut_task = _task(
        ledger, repo_id, spec_id="SA-9716", state="REBUTTAL_UNJUDGED", pr_url=rebut_url
    )
    exhausted_url = "https://github.com/jtmcn/saffron/pull/707"
    exhausted_task = _task(
        ledger, repo_id, spec_id="SA-9717", state="EXHAUSTED", pr_url=exhausted_url
    )
    merged_main = {"state": "MERGED", "reviewDecision": None, "baseRefName": "main"}

    gh = _FakeGh(
        {
            merged_url: {
                "state": "MERGED",
                "reviewDecision": None,
                "baseRefName": "main",
            },
            closed_url: {"state": "CLOSED", "reviewDecision": None},
            open_url: {"state": "OPEN", "reviewDecision": None, "isDraft": True},
            changes_url: {
                "state": "OPEN",
                "reviewDecision": "CHANGES_REQUESTED",
            },
            ready_url: {"state": "OPEN", "reviewDecision": None, "isDraft": False},
            rebut_url: merged_main,
            exhausted_url: merged_main,
        }
    )

    result = reconcile(ledger, repo_id, gh=gh)

    assert sorted(result.merged) == sorted([merged_task, rebut_task, exhausted_task])
    for task_id in (merged_task, rebut_task, exhausted_task):
        assert _state(ledger, task_id) == "MERGED"
    for task_id in (closed_task, open_task, changes_task, ready_task, no_pr):
        assert _state(ledger, task_id) == "ORPHANED"
    assert sorted(gh.calls) == sorted(
        (
            merged_url,
            closed_url,
            open_url,
            changes_url,
            ready_url,
            rebut_url,
            exhausted_url,
        )
    )
