"""`run_task` end to end: what reaches the queue store for a task that never
packaged (`DESIGN.md` §6). `run_one_cell`, `push_unpackaged_work` and
`package` are replaced at module scope."""

from __future__ import annotations

import ast
import errno
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import get_args

import pytest

from saffron import task as task_module
from saffron.agents.findings import Finding
from saffron.cell.session import CellOutcome
from saffron.events import Agent, Ceilings, Event, PhaseStart, Teardown, read_log
from saffron.gates.contract import GateResult
from saffron.intake import History, Spec, parse_spec
from saffron.ledger import Ledger, TaskState
from saffron.phases import package as package_phase
from saffron.phases.rebut import (
    LensVerdicts,
    RebutResult,
    Rebuttal,
    RebuttalTurn,
    Verdict,
)
from saffron.phases.review import LensReview
from saffron.repos.mirror import GitError
from saffron.repos.policy import PolicyError
from saffron.task import PinnedBase, Refused, ResolvedCeilings

_NO_COMMITS = "no commits, nothing to push"


def _drive(
    tmp_path: Path,
    monkeypatch,
    *,
    spec_id: str,
    state: str,
    task_id: int,
    out_dir: Path,
    spent_usd: float = 1.0,
    attempts: int = 0,
    events: Sequence[Event] | None = None,
    on_cell: Callable[[dict], None] | None = None,
    history: History | None = None,
    token: str | None = None,
    **outcome_fields,
) -> CellOutcome:
    """One `run_task` call whose cell ends in `state`.

    `events`, when given, are emitted through the `emit` the `run_one_cell`
    double is handed, before it returns — the only way to drive the
    default `emit` closure `run_task` builds when a caller passes none, since
    that closure lives inside `run_task` itself and is never returned.

    `on_cell`, when given, runs on the keyword arguments `run_task` hands
    the double, before it returns. It is the one way to write to the
    `ledger` `run_task` passes, as the real cell does."""
    outcome = CellOutcome(
        state=state,
        task_id=task_id,
        run_id=task_id,
        task_dir=out_dir / spec_id,
        spent_usd=spent_usd,
        attempts=attempts,
        **outcome_fields,
    )

    def _run_one_cell(*a, **k):
        for event in events or ():
            k["emit"](event)
        if on_cell is not None:
            on_cell(k)
        return outcome

    monkeypatch.setattr(task_module, "run_one_cell", _run_one_cell)
    result = task_module.run_task(
        Spec(
            id=spec_id,
            title="A spec",
            type="feature",
            touches=["src/**"],
            acceptance_criteria=["it works"],
            history=history,
        ),
        "s" * 40,
        ceilings=ResolvedCeilings(
            budget_usd=12.0,
            max_attempts=4,
            max_turns=60,
            budget_source="default",
            attempts_source="default",
            turns_source="default",
        ),
        base=PinnedBase(
            mirror=tmp_path / "mirror.git",
            url="https://github.com/o/r.git",
            base_sha="a" * 40,
        ),
        repo_id=1,
        repo=tmp_path / "target-repo",
        ledger=Ledger(tmp_path / f"{spec_id}.db"),
        out_dir=out_dir,
        token=token,
    )
    # None of this module's specs declare `consumes`, so `run_task` never
    # refuses here.
    assert isinstance(result, CellOutcome)
    return result


def _push(monkeypatch, result: package_phase.PushResult) -> None:
    monkeypatch.setattr(package_phase, "push_unpackaged_work", lambda *a, **k: result)


def _rows(out_dir: Path) -> list[dict]:
    store = out_dir / "queue.json"
    return json.loads(store.read_text()) if store.is_file() else []


def test_run_task_hands_its_cell_the_task_it_was_given(tmp_path, monkeypatch):
    """`run_task` takes a keyword `task_id`, forwarded onto the `CellSpec` it
    builds. A caller that passes none still gets the old shape: no task
    named, so `_drive_cell` mints its own."""
    import functools

    built: list[int | None] = []
    real_cell_spec = task_module.CellSpec

    def _recording_cell_spec(**kwargs):
        built.append(kwargs.get("task_id"))
        return real_cell_spec(**kwargs)

    monkeypatch.setattr(task_module, "CellSpec", _recording_cell_spec)
    real_run_task = task_module.run_task
    out_dir = tmp_path / "out"
    _push(monkeypatch, package_phase.PushResult(pushed=False, note=_NO_COMMITS))

    # `task_id=9` names no task here, and SA-0182's `spec_text` raises
    # `ValueError` for one. A stand-in returning `None` covers that case.
    monkeypatch.setattr(Ledger, "spec_text", lambda self, task_id: None)
    monkeypatch.setattr(
        task_module, "run_task", functools.partial(real_run_task, task_id=9)
    )
    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-1",
        state="EXHAUSTED",
        task_id=1,
        out_dir=out_dir,
    )

    monkeypatch.setattr(task_module, "run_task", real_run_task)
    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-2",
        state="EXHAUSTED",
        task_id=2,
        out_dir=out_dir,
    )

    assert built == [9, None]


def test_run_task_hands_its_cell_the_token_it_was_given(tmp_path, monkeypatch):
    """`run_task` hands `run_one_cell` the token it was given, never the
    environment's own `CLAUDE_CODE_OAUTH_TOKEN`."""
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "env-token-unused-by-run-task")
    seen: list[str | None] = []

    def _capture(kwargs: dict) -> None:
        seen.append(kwargs.get("token"))

    _drive(
        tmp_path,
        monkeypatch,
        spec_id="TK-1",
        state="NOT_IMPLEMENTED",
        task_id=1,
        out_dir=tmp_path / "out1",
        on_cell=_capture,
        token="given-token",
    )
    _drive(
        tmp_path,
        monkeypatch,
        spec_id="TK-2",
        state="NOT_IMPLEMENTED",
        task_id=2,
        out_dir=tmp_path / "out2",
        on_cell=_capture,
        token=None,
    )

    assert seen == ["given-token", None]


def test_the_cell_spec_carries_the_specs_history_declaration(tmp_path, monkeypatch):
    """`run_task` passes `spec.history` straight onto the `CellSpec` it
    builds (backlog item b-a8270f). A spec with no `history` still reaches
    the cell with `None` there. One that leaves `batches` undeclared still
    carries its default of `False`."""
    from saffron.intake import History

    built: list[History | None] = []
    real_cell_spec = task_module.CellSpec

    def _recording_cell_spec(**kwargs):
        built.append(kwargs.get("history"))
        return real_cell_spec(**kwargs)

    monkeypatch.setattr(task_module, "CellSpec", _recording_cell_spec)
    out_dir = tmp_path / "out"
    _push(monkeypatch, package_phase.PushResult(pushed=False, note=_NO_COMMITS))

    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-3",
        state="EXHAUSTED",
        task_id=3,
        out_dir=out_dir,
        history=History(command="saffron chains", batches=True),
    )
    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-4",
        state="EXHAUSTED",
        task_id=4,
        out_dir=out_dir,
        history=History(command="saffron chains"),
    )
    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-5",
        state="EXHAUSTED",
        task_id=5,
        out_dir=out_dir,
        history=None,
    )

    assert built == [
        History(command="saffron chains", batches=True),
        History(command="saffron chains", batches=False),
        None,
    ]


def test_a_task_that_never_packaged_still_reaches_the_index(tmp_path, monkeypatch):
    """Two unpackaged states, for two specs, each land their own row."""
    out_dir = tmp_path / "out"
    _push(monkeypatch, package_phase.PushResult(pushed=False, note=_NO_COMMITS))

    for spec_id, state, task_id, spent, attempts in (
        ("SY-1", "EXHAUSTED", 1, 3.5, 4),
        ("SY-2", "NOT_IMPLEMENTED", 2, 1.25, 2),
    ):
        _drive(
            tmp_path,
            monkeypatch,
            spec_id=spec_id,
            state=state,
            task_id=task_id,
            out_dir=out_dir,
            spent_usd=spent,
            attempts=attempts,
        )

    rows = {row["spec_id"]: row for row in _rows(out_dir)}
    assert rows.keys() == {"SY-1", "SY-2"}
    assert rows["SY-1"]["state"] == "EXHAUSTED"
    assert rows["SY-1"]["cost_usd_est"] == 3.5
    assert rows["SY-1"]["attempts"] == 4
    assert rows["SY-1"]["note"] == _NO_COMMITS
    assert rows["SY-2"]["state"] == "NOT_IMPLEMENTED"
    assert rows["SY-2"]["cost_usd_est"] == 1.25
    assert rows["SY-2"]["attempts"] == 2


def test_an_unpackaged_row_carries_no_pull_request_link(tmp_path, monkeypatch):
    """The link is empty, and the pushed branch is in the note."""
    out_dir = tmp_path / "out"
    note = f"pushed saffron/SY-3 @ {'b' * 12}"
    _push(
        monkeypatch,
        package_phase.PushResult(
            pushed=True, branch="saffron/SY-3", pushed_sha="b" * 40, note=note
        ),
    )

    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-3",
        state="RATE_LIMITED",
        task_id=3,
        out_dir=out_dir,
    )

    rows = _rows(out_dir)
    assert len(rows) == 1
    assert rows[0]["link"] == ""
    assert rows[0]["note"] == note
    assert rows[0]["repo"] == (tmp_path / "target-repo").name


def test_both_queue_writers_put_the_trailing_accept_rate_in_the_header(
    tmp_path, monkeypatch
):
    """`run_task`'s unpackaged branch and `PACKAGE._finish` each read
    `trailing_accept_rate` off their own ledger. Each reads it after that
    ledger's own task reaches its final state, then passes it through
    `append_queue_line`'s `header` kwarg (`DESIGN.md` §6)."""
    out_dir = tmp_path / "out"
    spec_id = "SY-9"
    seed = Ledger(tmp_path / f"{spec_id}.db")
    repo_id = seed.upsert_repo("r", "https://github.com/o/r.git", "/m.git", None)
    run_id = seed.create_run(repo_id, base_sha="a" * 40)
    for n in range(2):
        merged = seed.create_task(
            run_id, spec_id=f"X-{n}", spec_sha="s" * 64, branch=f"saffron/X-{n}"
        )
        seed.set_task_state(merged, "MERGED")
    not_implemented = seed.create_task(
        run_id, spec_id="X-2", spec_sha="s" * 64, branch="saffron/X-2"
    )
    seed.set_task_state(not_implemented, "NOT_IMPLEMENTED")
    fourth = seed.create_task(
        run_id, spec_id=spec_id, spec_sha="s" * 64, branch=f"saffron/{spec_id}"
    )
    seed.set_task_state(fourth, "IMPLEMENTING")
    seed.close()

    _push(monkeypatch, package_phase.PushResult(pushed=False, note=_NO_COMMITS))

    def _set_exhausted(kwargs: dict) -> None:
        kwargs["ledger"].set_task_state(fourth, "EXHAUSTED")

    _drive(
        tmp_path,
        monkeypatch,
        spec_id=spec_id,
        state="EXHAUSTED",
        task_id=fourth,
        out_dir=out_dir,
        on_cell=_set_exhausted,
    )

    page = (out_dir / "index.html").read_text()
    assert "trailing accept rate <strong>50% of 4</strong>" in page

    finish_ledger = Ledger(tmp_path / "finish.db")
    finish_repo_id = finish_ledger.upsert_repo(
        "r2", "https://github.com/o/r2.git", "/m2.git", None
    )
    finish_run_id = finish_ledger.create_run(finish_repo_id, base_sha="a" * 40)
    for n in range(3):
        merged = finish_ledger.create_task(
            finish_run_id, spec_id=f"Y-{n}", spec_sha="s" * 64, branch=f"saffron/Y-{n}"
        )
        finish_ledger.set_task_state(merged, "MERGED")
    reviewing = finish_ledger.create_task(
        finish_run_id, spec_id="Y-9", spec_sha="s" * 64, branch="saffron/Y-9"
    )
    finish_ledger.set_task_state(reviewing, "REVIEWING")

    finish_out_dir = tmp_path / "finish-out"
    outcome = CellOutcome(
        state="REVIEWING",
        task_id=reviewing,
        run_id=reviewing,
        task_dir=finish_out_dir / "Y-9",
        spent_usd=1.0,
        attempts=1,
    )
    spec = Spec(
        id="Y-9",
        title="A spec",
        type="feature",
        touches=["src/**"],
        acceptance_criteria=["it works"],
    )
    result = package_phase.PackageResult(state="MERGE_FAILED", branch="saffron/Y-9")
    package_phase._finish(
        finish_ledger, outcome, finish_out_dir, spec, "r2", result, say=print
    )

    finish_page = (finish_out_dir / "index.html").read_text()
    assert "trailing accept rate <strong>75% of 4</strong>" in finish_page


def test_a_later_package_replaces_the_unpackaged_row_and_keeps_its_link(
    tmp_path, monkeypatch
):
    """One row survives, holding the packaged outcome and its link, and a
    PACKAGE that raises leaves no row."""
    from saffron.report import index as index_report

    out_dir = tmp_path / "out"
    _push(monkeypatch, package_phase.PushResult(pushed=False, note=_NO_COMMITS))

    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-4",
        state="EXHAUSTED",
        task_id=4,
        out_dir=out_dir,
    )
    rows = _rows(out_dir)
    assert [r["spec_id"] for r in rows] == ["SY-4"]
    assert rows[0]["state"] == "EXHAUSTED"
    assert rows[0]["link"] == ""

    def _package_ok(outcome, *, spec, repo, **kwargs):
        """Stands in for `_finish`, which writes the packaged row itself."""
        result = package_phase.PackageResult(
            state="READY_FOR_REVIEW",
            pr_url="https://github.com/o/r/pull/9",
            pushed_sha="c" * 40,
            branch=f"saffron/{spec.id}",
        )
        index_report.append_queue_line(
            out_dir,
            index_report.QueueLine(
                repo=repo.name,
                spec_id=spec.id,
                state=result.state,
                attempts=outcome.attempts,
                cost_usd_est=outcome.spent_usd,
                concerns=0,
                added=0,
                removed=0,
                link=result.pr_url,
            ),
        )
        return result

    monkeypatch.setattr(package_phase, "package", _package_ok)
    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-4",
        state="READY_FOR_REVIEW",
        task_id=5,
        out_dir=out_dir,
    )
    rows = _rows(out_dir)
    assert [r["spec_id"] for r in rows] == ["SY-4"]
    assert rows[0]["state"] == "READY_FOR_REVIEW"
    assert rows[0]["link"] == "https://github.com/o/r/pull/9"

    def _package_raises(outcome, *, spec, repo, **kwargs):
        raise package_phase.PackageError("gh is unavailable")

    def _mint_sy5(kwargs: dict) -> None:
        """The raise path's write needs this row (b-dce9a4). `run_one_cell`
        is replaced here, so nothing else creates it."""
        ledger = kwargs["ledger"]
        repo_id = ledger.upsert_repo("r", "o-sy5", "m-sy5", None)
        run_id = ledger.create_run(repo_id, "a" * 40)
        ledger._db.execute(
            "INSERT INTO tasks "
            "(task_id, run_id, spec_id, spec_sha, state, branch, record_key) "
            "VALUES (6, ?, 'SY-5', ?, 'READY_FOR_REVIEW', 'saffron/SY-5', 'seed-sy5')",
            (run_id, "a" * 64),
        )
        ledger._db.commit()

    monkeypatch.setattr(package_phase, "package", _package_raises)
    with pytest.raises(package_phase.PackageError):
        _drive(
            tmp_path,
            monkeypatch,
            spec_id="SY-5",
            state="READY_FOR_REVIEW",
            task_id=6,
            out_dir=out_dir,
            on_cell=_mint_sy5,
        )
    assert {row["spec_id"] for row in _rows(out_dir)} == {"SY-4"}


def test_an_unpackaged_row_counts_its_review_and_rebuttal(tmp_path, monkeypatch):
    """Concerns, sustained blockers and unkept fixes each reach the row as
    their own count, as `_finish` counts them for a packaged task."""
    from saffron.agents.findings import Finding
    from saffron.phases import rebut
    from saffron.phases.review import LensReview

    concern = Finding(
        lens="correctness",
        severity="concern",
        file="a.py",
        line=1,
        claim="c",
        anchored=True,
    )
    verdicts = [
        rebut.Verdict(finding=n, verdict="confirmed", reason="r") for n in (1, 2, 3)
    ]
    rebut_result = rebut.RebutResult(
        state="REBUTTING",
        why="halted",
        rebuttal=rebut.RebuttalTurn(
            rebuttals=[
                rebut.Rebuttal(finding=1, action="argued", argument="wrong"),
                rebut.Rebuttal(finding=2, action="fixed", argument="fixed it"),
                rebut.Rebuttal(finding=3, action="fixed", argument="fixed it"),
            ]
        ),
        verdicts=[rebut.LensVerdicts(lens="correctness", verdicts=verdicts)],
        moved=False,
        cost_usd=0.0,
    )
    assert (
        rebut.sustained_blockers(rebut_result),
        rebut.unkept_fixes(rebut_result),
    ) == (1, 2)
    out_dir = tmp_path / "out"
    _push(monkeypatch, package_phase.PushResult(pushed=False, note=_NO_COMMITS))

    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-6",
        state="REBUTTING",
        task_id=7,
        out_dir=out_dir,
        reviews=[LensReview(lens="correctness", findings=[concern] * 3)],
        rebut_result=rebut_result,
    )

    (row,) = _rows(out_dir)
    assert (row["concerns"], row["sustained"], row["unkept"]) == (3, 1, 2)


def test_a_log_that_stopped_writing_says_so_and_a_clean_one_does_not(
    tmp_path, monkeypatch, capsys
):
    """`run_task`'s default `emit` warns the terminal, naming the log that
    stopped growing, when the log cannot be written; a log that writes
    cleanly leaves no such line."""
    _push(monkeypatch, package_phase.PushResult(pushed=False, note=_NO_COMMITS))

    broken_dir = tmp_path / "broken"
    log_path = broken_dir / "SY-7" / "events.jsonl"
    log_path.parent.mkdir(parents=True)
    log_path.mkdir()  # events.jsonl occupied by a directory, not a file
    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-7",
        state="EXHAUSTED",
        task_id=8,
        out_dir=broken_dir,
    )
    broken_output = capsys.readouterr().out
    assert f"{log_path} refused a write" in broken_output

    clean_dir = tmp_path / "clean"
    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-8",
        state="EXHAUSTED",
        task_id=9,
        out_dir=clean_dir,
    )
    clean_output = capsys.readouterr().out
    assert "refused a write" not in clean_output


def test_a_log_that_refused_every_write_warns_once(tmp_path, monkeypatch, capsys):
    """Several events, every append failing, still carries exactly one
    warning line — not one per lost event."""

    _push(monkeypatch, package_phase.PushResult(pushed=False, note=_NO_COMMITS))

    out_dir = tmp_path / "out"
    log_path = out_dir / "SY-9" / "events.jsonl"
    log_path.parent.mkdir(parents=True)
    log_path.mkdir()  # events.jsonl occupied by a directory, not a file

    events = [
        Teardown(timestamp=float(i), spec_id="SY-9", step=f"step-{i}", ok=True)
        for i in range(3)
    ]
    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-9",
        state="EXHAUSTED",
        task_id=10,
        out_dir=out_dir,
        events=events,
    )
    output = capsys.readouterr().out
    assert output.count("refused a write") == 1


def test_a_log_that_failed_on_its_first_write_still_warns(
    tmp_path, monkeypatch, capsys
):
    """A log unwritable from the very first append — the task's own
    `Ceilings` line — still warns once, and the warning is never appended to
    the log: `events.jsonl` ends up holding exactly the events the
    `run_one_cell` double emitted, in order, and nothing else."""

    class _FailFirst(task_module.EventLog):
        """The first `append` fails without writing; every later one is the
        real thing. `saffron.task.EventLog` is what `run_task` builds from,
        so this is where the substitution has to land."""

        def __init__(self, task_dir, **kwargs):
            super().__init__(task_dir, **kwargs)
            self._first = True

        def append(self, event):
            if self._first:
                self._first = False
                self.write_refused = True
                return event
            return super().append(event)

    monkeypatch.setattr(task_module, "EventLog", _FailFirst)
    _push(monkeypatch, package_phase.PushResult(pushed=False, note=_NO_COMMITS))

    out_dir = tmp_path / "out"
    events = [
        Teardown(timestamp=float(i), spec_id="SY-10", step=f"step-{i}", ok=True)
        for i in range(3)
    ]
    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-10",
        state="EXHAUSTED",
        task_id=11,
        out_dir=out_dir,
        events=events,
    )
    output = capsys.readouterr().out
    log_path = out_dir / "SY-10" / "events.jsonl"
    assert f"{log_path} refused a write" in output
    assert output.count("refused a write") == 1
    assert read_log(out_dir / "SY-10") == events


def test_a_log_that_starts_failing_partway_through_still_warns(
    tmp_path, monkeypatch, capsys
):
    """The disk filling partway through the task, not at the first line: several appends
    succeed for real, and only later ones start refusing. A check that only
    ever looks at the very first `emit` call — and never again after — would
    see that first call succeed here and print nothing, so this is the case
    that check would miss."""

    class _FailAfterTwo(task_module.EventLog):
        """The first two appends — the task's own `Ceilings` line, then the
        double's first event — write for real; every append from the third
        onward fails without writing, as a disk that fills partway through a
        night would."""

        def __init__(self, task_dir, **kwargs):
            super().__init__(task_dir, **kwargs)
            self._count = 0

        def append(self, event):
            self._count += 1
            if self._count <= 2:
                return super().append(event)
            self.write_refused = True
            return event

    monkeypatch.setattr(task_module, "EventLog", _FailAfterTwo)
    _push(monkeypatch, package_phase.PushResult(pushed=False, note=_NO_COMMITS))

    out_dir = tmp_path / "out"
    events = [
        Teardown(timestamp=float(i), spec_id="SY-11", step=f"step-{i}", ok=True)
        for i in range(4)
    ]
    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-11",
        state="EXHAUSTED",
        task_id=12,
        out_dir=out_dir,
        events=events,
    )
    output = capsys.readouterr().out
    log_path = out_dir / "SY-11" / "events.jsonl"
    assert f"{log_path} refused a write" in output
    assert output.count("refused a write") == 1

    logged = read_log(out_dir / "SY-11")
    assert len(logged) == 2, "only the two appends that ran before the flip land"
    assert logged[1] == events[0]


def test_run_tasks_log_warnings_name_its_path_and_say_which_fault(
    tmp_path, monkeypatch, capsys
):
    """`run_task`'s own `emit` closure names its log by the `EventLog` it
    built, never a path rederived from `out_dir` and the spec id. One
    warning per fault prints once per log, on the line right after the
    event that raised it. The serialize warning never lands in the log,
    and neither does the refusal's."""

    class _OneBelow(task_module.EventLog):
        """Writes one directory below the task's own, so a warning that
        named `out_dir / spec.id / "events.jsonl"` would point at a file
        that never exists."""

        def __init__(self, task_dir, **kwargs):
            super().__init__(Path(task_dir) / "sub", **kwargs)

    monkeypatch.setattr(task_module, "EventLog", _OneBelow)
    _push(monkeypatch, package_phase.PushResult(pushed=False, note=_NO_COMMITS))

    out_dir = tmp_path / "out"

    def _phase(ts: float, detail: str) -> PhaseStart:
        return PhaseStart(
            timestamp=ts,
            spec_id="irrelevant",
            phase="PACKAGE",
            label="PACKAGE",
            detail=detail,
        )

    def _raw_set(ts: float, line: str) -> Agent:
        return Agent(
            timestamp=ts, spec_id="irrelevant", raw=True, line=line, event={"s": {1, 2}}
        )

    def _raw_huge(ts: float, line: str) -> Agent:
        return Agent(
            timestamp=ts,
            spec_id="irrelevant",
            raw=True,
            line=line,
            event={"n": 10**5000},
        )

    # --- Task 1: both faults, the second on-disk corruption happening mid-task.
    one, two = _raw_set(1.0, "one"), _raw_huge(2.0, "two")
    first_phase, last_phase = _phase(3.0, "first"), _phase(4.0, "last")
    log_dir = out_dir / "SY-21" / "sub"

    def _on_cell_1(kwargs):
        logged = read_log(log_dir)
        assert [type(e).__name__ for e in logged] == ["Ceilings", "PhaseStart"]
        (log_dir / "events.jsonl").unlink()
        (log_dir / "events.jsonl").mkdir()
        kwargs["emit"](last_phase)

    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-21",
        state="EXHAUSTED",
        task_id=1,
        out_dir=out_dir,
        events=[one, two, first_phase],
        on_cell=_on_cell_1,
    )
    out1 = capsys.readouterr().out
    lines1 = out1.splitlines()
    path1 = str(log_dir / "events.jsonl")
    refused1 = f"warning: {path1} refused a write; events may be missing"
    serialize1 = f"warning: {path1} could not serialize an event and left it out"

    def _index(line: str) -> int:
        return lines1.index(line)

    # The whole set of warnings, so one naming another path fails too.
    assert [w for w in lines1 if w.startswith("warning:")] == [serialize1, refused1]
    assert _index("agent: (raw) one") < _index(serialize1)
    assert _index(serialize1) < _index("agent: (raw) two")
    assert _index("agent: (raw) two") < _index("PACKAGE: first")
    assert _index("PACKAGE: first") < _index("PACKAGE: last")
    assert _index("PACKAGE: last") < _index(refused1)

    # --- Task 2: one fault only, no corruption.
    phase_two, bad_two = _phase(1.0, "only"), _raw_set(2.0, "last-line")
    log_dir2 = out_dir / "SY-22" / "sub"
    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-22",
        state="EXHAUSTED",
        task_id=2,
        out_dir=out_dir,
        events=[phase_two, bad_two],
    )
    out2 = capsys.readouterr().out
    lines2 = out2.splitlines()
    path2 = str(log_dir2 / "events.jsonl")
    serialize2 = f"warning: {path2} could not serialize an event and left it out"
    assert [w for w in lines2 if w.startswith("warning:")] == [serialize2]
    assert lines2.index("agent: (raw) last-line") < lines2.index(serialize2)

    # --- Task 3: the log already refusing before the task's own Ceilings line.
    log_dir3 = out_dir / "SY-23" / "sub"
    log_dir3.mkdir(parents=True)
    (log_dir3 / "events.jsonl").mkdir()
    bad_three = _raw_set(1.0, "only-bad")
    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-23",
        state="EXHAUSTED",
        task_id=3,
        out_dir=out_dir,
        events=[bad_three],
    )
    out3 = capsys.readouterr().out
    lines3 = out3.splitlines()
    path3 = str(log_dir3 / "events.jsonl")
    refused3 = f"warning: {path3} refused a write; events may be missing"
    serialize3 = f"warning: {path3} could not serialize an event and left it out"
    ceilings_idx = next(
        i for i, line in enumerate(lines3) if line.startswith("ceilings:")
    )
    assert lines3[ceilings_idx + 1] == refused3
    bad_idx = lines3.index("agent: (raw) only-bad")
    assert lines3[bad_idx + 1] == serialize3
    assert [w for w in lines3 if w.startswith("warning:")] == [refused3, serialize3]


def test_run_task_redacts_the_cells_own_token_from_its_log(
    tmp_path, monkeypatch, capsys
):
    """`run_task` hands its log the token it was given, never the
    environment's. The cell's own token, printed on a raw stdout line,
    reaches `events.jsonl` redacted rather than verbatim."""
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    from saffron.events import Agent

    token = "tkn-" + "9f2c7a1e5b"
    _push(monkeypatch, package_phase.PushResult(pushed=False, note=_NO_COMMITS))

    out_dir = tmp_path / "out"
    events = [
        Agent(timestamp=1.0, spec_id="SY-12", raw=True, line=f"before {token} after")
    ]
    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-12",
        state="EXHAUSTED",
        task_id=13,
        out_dir=out_dir,
        events=events,
        token=token,
    )
    capsys.readouterr()

    written = (out_dir / "SY-12" / "events.jsonl").read_text()
    assert token not in written

    logged = [e for e in read_log(out_dir / "SY-12") if isinstance(e, Agent)]
    assert len(logged) == 1
    (only,) = logged
    assert only.redacted == ("the cell's own CLAUDE_CODE_OAUTH_TOKEN",)
    assert only.line is not None
    assert "before " in only.line and " after" in only.line
    assert token not in only.line


def test_run_tasks_default_emit_prints_no_credential(tmp_path, monkeypatch, capsys):
    """The `emit` `run_task` builds when handed none prints `describe` of
    what the log already redacted, the same contract `_default_emit` keeps
    (b-0f5493)."""
    from saffron.credentials import OWN_TOKEN_DESCRIPTION
    from saffron.events import Agent, describe

    _push(monkeypatch, package_phase.PushResult(pushed=False, note=_NO_COMMITS))

    token = "cct-" + "5a9f3e7c21d4b8"
    github = "gh" + "p_" + "a" * 20
    aws = "AKIA" + "A" * 16
    api_key = "sk-ant-" + "api03-" + "a" * 20
    pad = "x" * 150

    def _unredacted(text: str) -> bool:
        return any(s in text for s in (token, token[:10], "ghp_", github, aws, api_key))

    def _events(spec_id: str) -> list[Agent]:
        return [
            Agent(
                timestamp=1.0,
                spec_id=spec_id,
                raw=False,
                event={"type": "text", "text": f"before {token} and {github} after"},
            ),
            Agent(
                timestamp=2.0,
                spec_id=spec_id,
                raw=False,
                event={
                    "type": "tool_use",
                    "name": "Bash",
                    "input": {"command": f"{token} {github}"},
                },
            ),
            Agent(
                timestamp=3.0,
                spec_id=spec_id,
                raw=True,
                line=f"before {token} and {aws} after",
            ),
            Agent(
                timestamp=4.0,
                spec_id=spec_id,
                raw=False,
                detail=f"before {token} and {api_key} after",
            ),
            Agent(timestamp=5.0, spec_id=spec_id, raw=True, line=pad + token),
            Agent(timestamp=6.0, spec_id=spec_id, raw=True, line=pad + github),
        ]

    out_dir = tmp_path / "out"
    events = _events("SY-20")
    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-20",
        state="NOT_IMPLEMENTED",
        task_id=20,
        out_dir=out_dir,
        events=events,
        token=token,
    )
    printed = [
        line
        for line in capsys.readouterr().out.splitlines()
        if line.startswith("agent: ")
    ]
    assert len(printed) == len(events)
    for line in printed:
        assert not _unredacted(line)
        assert "(redacted: " in line
    for line in printed[:5]:
        assert OWN_TOKEN_DESCRIPTION in line
    stored = [e for e in read_log(out_dir / "SY-20") if isinstance(e, Agent)]
    assert len(stored) == len(events)
    for line, logged in zip(printed, stored, strict=True):
        assert line == describe(logged)

    # `events.jsonl` pre-created as a directory: every write is refused, and
    # the same six lines still print redacted, beside one warning.
    dir_out_dir = tmp_path / "out-dir"
    dir_task_dir = dir_out_dir / "SY-21"
    dir_task_dir.mkdir(parents=True)
    (dir_task_dir / "events.jsonl").mkdir()
    dir_events = _events("SY-21")
    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-21",
        state="NOT_IMPLEMENTED",
        task_id=21,
        out_dir=dir_out_dir,
        events=dir_events,
        token=token,
    )
    output = capsys.readouterr().out
    printed_refused = [
        line for line in output.splitlines() if line.startswith("agent: ")
    ]
    assert len(printed_refused) == len(dir_events)
    for line in printed_refused:
        assert not _unredacted(line)
        assert "(redacted: " in line
    for line in printed_refused[:5]:
        assert OWN_TOKEN_DESCRIPTION in line
    assert output.count("refused a write") == 1

    # Handed no token, the log still redacts the three shapes, and the
    # token prints as it came.
    none_out_dir = tmp_path / "out-none"
    none_events = _events("SY-22")
    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-22",
        state="NOT_IMPLEMENTED",
        task_id=22,
        out_dir=none_out_dir,
        events=none_events,
        token=None,
    )
    printed_none = [
        line
        for line in capsys.readouterr().out.splitlines()
        if line.startswith("agent: ")
    ]
    assert len(printed_none) == len(none_events)
    for line in printed_none[:5]:
        assert token[:10] in line
    for line in printed_none:
        assert not any(s in line for s in ("ghp_", github, aws, api_key))


def test_a_handoff_carries_both_halves_or_neither():
    """`Handoff` is not imported at module scope: it does not exist at the
    tree base, and a module-scope import would fail collection there."""
    from saffron.task import Handoff

    Handoff(stacked_on="d" * 40, target_branch="saffron/TE-8")
    Handoff(stacked_on=None, target_branch=None)
    with pytest.raises(ValueError):
        Handoff(stacked_on="d" * 40, target_branch=None)
    with pytest.raises(ValueError):
        Handoff(stacked_on=None, target_branch="saffron/TE-9")


def test_a_handoff_replaces_the_stacking_resolver(tmp_path, monkeypatch):
    """Given a `Handoff`, `run_task` trusts it outright and never asks the
    ledger. Given none, it resolves the parent the old way, once."""
    from saffron.task import Handoff

    resolver_calls: list[None] = []

    def _resolver(*_a, **_k):
        resolver_calls.append(None)
        return "c" * 40, "saffron/TE-9"

    monkeypatch.setattr(task_module, "_resolve_stacked_on", _resolver)

    captured: dict = {}

    def _run_one_cell(cell_spec, **_kwargs):
        captured["spec"] = cell_spec
        return CellOutcome(
            state="READY_FOR_REVIEW",
            task_id=1,
            run_id=1,
            task_dir=tmp_path / "out" / "TE-1",
        )

    monkeypatch.setattr(task_module, "run_one_cell", _run_one_cell)

    def _package(_outcome, **kwargs):
        captured["parent_branch"] = kwargs["parent_branch"]
        return package_phase.PackageResult(state="READY_FOR_REVIEW", pr_url="u")

    monkeypatch.setattr(package_phase, "package", _package)

    def _call(handoff, db_name):
        resolver_calls.clear()
        captured.clear()
        ledger = Ledger(tmp_path / db_name)
        task_module.run_task(
            Spec(
                id="TE-1",
                title="t",
                type="feature",
                touches=["src/**"],
                acceptance_criteria=["it works"],
                depends_on=["TE-9"],
            ),
            "s" * 40,
            ceilings=ResolvedCeilings(
                budget_usd=12.0,
                max_attempts=4,
                max_turns=60,
                budget_source="default",
                attempts_source="default",
                turns_source="default",
            ),
            base=PinnedBase(
                mirror=tmp_path / "mirror.git",
                url="https://github.com/o/r.git",
                base_sha="a" * 40,
            ),
            repo_id=1,
            repo=tmp_path / "target-repo",
            ledger=ledger,
            out_dir=tmp_path / "out",
            token=None,
            handoff=handoff,
        )
        ledger.close()
        return (
            len(resolver_calls),
            captured["spec"].stacked_on,
            captured["parent_branch"],
        )

    calls, stacked_on, parent_branch = _call(
        Handoff(stacked_on="d" * 40, target_branch="saffron/TE-8"), "one.db"
    )
    assert calls == 0
    assert stacked_on == "d" * 40
    assert parent_branch == "saffron/TE-8"

    calls, stacked_on, parent_branch = _call(
        Handoff(stacked_on=None, target_branch=None), "two.db"
    )
    assert calls == 0
    assert stacked_on is None
    assert parent_branch is None

    calls, stacked_on, parent_branch = _call(None, "three.db")
    assert calls == 1
    assert stacked_on == "c" * 40
    assert parent_branch == "saffron/TE-9"


def test_the_cell_spec_carries_the_tier_the_spec_declared_and_none_where_it_declared_none(
    tmp_path, monkeypatch
):
    """`run_task` hands `run_one_cell` a `CellSpec` whose `declared_risk` is
    the spec's `declared_risk`. That is `None` where the frontmatter declared
    no tier. The `CellSpec`'s `risk` is still the spec's `risk` (item 170)."""
    from saffron.task import Handoff

    captured: dict = {}

    def _run_one_cell(cell_spec, **_kwargs):
        captured["spec"] = cell_spec
        return CellOutcome(
            state="READY_FOR_REVIEW",
            task_id=1,
            run_id=1,
            task_dir=tmp_path / "out" / "TE-1",
        )

    monkeypatch.setattr(task_module, "run_one_cell", _run_one_cell)

    def _package(_outcome, **kwargs):
        return package_phase.PackageResult(state="READY_FOR_REVIEW", pr_url="u")

    monkeypatch.setattr(package_phase, "package", _package)

    head = "---\nid: TE-1\ntitle: t\ntype: feature\ntouches:\n  - src/**\n"
    tail = "---\n\n## Acceptance criteria\n- [ ] it works\n"
    cases = [
        (head + tail, None, "standard"),
        (head + "risk:\n" + tail, None, "standard"),
        (head + "risk: standard\n" + tail, "standard", "standard"),
        (head + "risk: elevated\n" + tail, "elevated", "elevated"),
    ]

    for i, (text, declared, risk) in enumerate(cases):
        spec = parse_spec(text)
        ledger = Ledger(tmp_path / f"cell-spec-{i}.db")
        task_module.run_task(
            spec,
            "s" * 40,
            ceilings=ResolvedCeilings(
                budget_usd=12.0,
                max_attempts=4,
                max_turns=60,
                budget_source="default",
                attempts_source="default",
                turns_source="default",
            ),
            base=PinnedBase(
                mirror=tmp_path / "mirror.git",
                url="https://github.com/o/r.git",
                base_sha="a" * 40,
            ),
            repo_id=1,
            repo=tmp_path / "target-repo",
            ledger=ledger,
            out_dir=tmp_path / "out",
            token=None,
            handoff=Handoff(stacked_on=None, target_branch=None),
        )
        ledger.close()
        assert captured["spec"].declared_risk == declared
        assert captured["spec"].risk == risk


# --- SA-0150: run_task on a stack batch's recorded spec text -------------

_SY1_TEXT = (
    "---\n"
    "id: SY-1\n"
    "title: File\n"
    "type: feature\n"
    "depends_on: [SY-8, SY-9]\n"
    "touches: ['src/**']\n"
    "max_turns: 55\n"
    "---\n"
    "file body\n"
)
_SY5_TEXT = _SY1_TEXT.replace("id: SY-1", "id: SY-5", 1)
_DEFAULT_PATH = ".saffron/specs/SY-1-x.md"
_OTHER_PATH = ".saffron/specs/SY-5-other.md"
_LATE_PATH = ".saffron/specs/SY-1-late.md"


def _rev_text(
    *,
    id="SY-1",
    title="Rev",
    type="bug",
    depends_on="[SY-8, SY-9]",
    touches="['src/**', 'tests/**']",
    forbidden="['docs/**']",
    risk="elevated",
    budget_usd="9.5",
    max_attempts="4",
    max_turns="50",
    claim="`src/a.py` returns 2",
    witness="tests/test_a.py::test_two",
    mutant_find=None,
    body="revised body\n",
    extra_frontmatter="",
):
    """One revised spec text, built field by field. A case holds every
    field at the spec's own defaults and overrides only the one it drives."""
    fields = {
        "id": id,
        "title": title,
        "type": type,
        "depends_on": depends_on,
        "touches": touches,
        "forbidden": forbidden,
        "risk": risk,
        "budget_usd": budget_usd,
        "max_attempts": max_attempts,
        "max_turns": max_turns,
    }
    lines = ["---"]
    for key, value in fields.items():
        if value is not None:
            lines.append(f"{key}: {value}")
    if claim is not None:
        lines.append("acceptance:")
        lines.append(f"  - claim: '{claim}'")
        lines.append(f"    witness: {witness}")
        if mutant_find is not None:
            lines.append("    mutant:")
            lines.append("      file: src/a.py")
            lines.append(f"      find: '{mutant_find}'")
    if extra_frontmatter:
        lines.append(extra_frontmatter.rstrip("\n"))
    lines.append("---")
    return "\n".join(lines) + "\n" + body


_REV_TEXT = _rev_text()
_OLDER_TEXT = _rev_text(budget_usd="5.0", touches="['src/**']")


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    )


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(
        repo,
        "-c",
        "user.email=t@example.com",
        "-c",
        "user.name=T",
        "commit",
        "-qm",
        message,
    )
    return subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _marker_line(spec_id: str) -> str:
    # Built apart from "SY-1" so the literal marker never sits in this
    # file's own source, which a real scan would read as a dangling one.
    return f"# saffron:retired-by {spec_id}\n"


def _recorded_mirror(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """The mirror both new witnesses share: four commits shaped as the
    spec's own table, named `bare`, `base`, `broken` and `HEAD`."""
    repo = tmp_path / "recorded-mirror"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "src").mkdir()
    (repo / "src" / "old.py").write_text("x = 1\n")
    bare = _commit(repo, "bare")

    (repo / ".saffron").mkdir()
    (repo / ".saffron" / "policy.yaml").write_text(
        "gates: {}\nprotected: [DESIGN.md]\n"
    )
    (repo / "src" / "old.py").write_text(_marker_line("SY-1") + "x = 1\n")
    specs = repo / ".saffron" / "specs"
    specs.mkdir()
    (specs / "SY-1-x.md").write_text(_SY1_TEXT)
    (specs / "SY-5-other.md").write_text(_SY5_TEXT)
    base = _commit(repo, "base")

    (repo / ".saffron" / "policy.yaml").write_text("gates: [\n")
    (repo / "src" / "old.py").write_text("x = 1\n")
    broken = _commit(repo, "broken")

    (repo / ".saffron" / "policy.yaml").write_text("gates: {}\nprotected: []\n")
    (specs / "SY-1-late.md").write_text(_SY1_TEXT)
    head = _commit(repo, "HEAD")

    return repo, {"bare": bare, "base": base, "broken": broken, "HEAD": head}


def _recorded_ledger(
    tmp_path: Path,
) -> tuple[Ledger, int, int, Path, dict[str, str]]:
    """The shared arrangement both new witnesses build: one ledger, one
    repo, one run at `base`."""
    mirror, shas = _recorded_mirror(tmp_path)
    ledger = Ledger(tmp_path / "ledger.db")
    repo_id = ledger.upsert_repo(
        "recorded", str(mirror), str(mirror), policy_sha="p" * 64
    )
    run_id = ledger.create_run(repo_id, base_sha=shas["base"])
    return ledger, run_id, repo_id, mirror, shas


def _new_task(ledger: Ledger, run_id: int) -> int:
    return ledger.create_task(
        run_id, spec_id="SY-1", spec_sha="f" * 64, branch="saffron/SY-1"
    )


def _record(
    ledger: Ledger,
    task_id: int,
    text: str,
    *,
    origin: str = "revision",
    path: str = _DEFAULT_PATH,
) -> int:
    return ledger.record_spec_text(
        task_id, origin=origin, spec_id="SY-1", path=path, text=text
    )


def _mutants_commit(mirror: Path, content: str) -> str:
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


def _set_mutants_ref(mirror: Path, commit: str) -> None:
    _git(mirror, "update-ref", "refs/saffron/mutants", commit)


def _handed_spec() -> tuple[Spec, str, ResolvedCeilings]:
    ceilings = ResolvedCeilings(
        budget_usd=12.0,
        max_attempts=4,
        max_turns=60,
        budget_source="default",
        attempts_source="default",
        turns_source="default",
    )
    return (
        parse_spec(_SY1_TEXT),
        hashlib.sha256(_SY1_TEXT.encode()).hexdigest(),
        ceilings,
    )


def _assert_text_ceilings(events: list[Event], *, max_attempts: int) -> None:
    # The handed ceilings are 12.0, 4 and 60 from defaults, so each value
    # and source here can only come from the recorded text.
    ceiling_events = [e for e in events if isinstance(e, Ceilings)]
    assert len(ceiling_events) == 1
    event = ceiling_events[0]
    assert (event.budget_usd, event.max_attempts, event.max_turns) == (
        9.5,
        max_attempts,
        50,
    )
    assert (event.budget_source, event.attempts_source, event.turns_source) == (
        "spec",
        "spec",
        "spec",
    )


def test_a_task_with_a_recorded_spec_text_runs_its_latest_text(tmp_path, monkeypatch):
    """`run_task` runs a task's latest recorded spec text (SA-0182, ADR 7)
    in place of the spec it was handed, once gate 0 passes it. It rebinds
    every ceiling and downstream read to that text."""
    ledger, run_id, repo_id, mirror, shas = _recorded_ledger(tmp_path)
    spec, spec_sha, ceilings = _handed_spec()
    out_dir = tmp_path / "out"

    built: list = []
    states = ["READY_FOR_REVIEW"]

    def _run_one_cell(cell_spec, **_kwargs):
        built.append(cell_spec)
        return CellOutcome(
            state=states[-1],
            task_id=cell_spec.task_id,
            run_id=cell_spec.task_id,
            task_dir=out_dir / cell_spec.spec_id,
        )

    package_calls: list = []
    push_calls: list = []

    def _package(_outcome, *, spec, **_kwargs):
        package_calls.append(spec)
        return package_phase.PackageResult(
            state="READY_FOR_REVIEW", pr_url="https://example.invalid/pull/1"
        )

    def _recording_push(_outcome, *, spec, **_kwargs):
        push_calls.append(spec)
        return package_phase.PushResult(pushed=False, note=_NO_COMMITS)

    monkeypatch.setattr(task_module, "run_one_cell", _run_one_cell)
    monkeypatch.setattr(package_phase, "package", _package)
    monkeypatch.setattr(package_phase, "push_unpackaged_work", _recording_push)

    def _run(task_id, *, base_sha=None):
        events: list[Event] = []
        result = task_module.run_task(
            spec,
            spec_sha,
            ceilings=ceilings,
            base=PinnedBase(
                mirror=mirror,
                url="https://example.invalid/o/r.git",
                base_sha=base_sha or shas["base"],
            ),
            repo_id=repo_id,
            repo=tmp_path / "target-repo",
            ledger=ledger,
            out_dir=out_dir,
            token=None,
            task_id=task_id,
            emit=events.append,
        )
        return result, events

    # `older` then `REV`, a task whose cell reports `READY_FOR_REVIEW`.
    task_a = _new_task(ledger, run_id)
    _record(ledger, task_a, _OLDER_TEXT)
    _record(ledger, task_a, _REV_TEXT)
    states[:] = ["READY_FOR_REVIEW"]
    result_a, events_a = _run(task_a)
    assert isinstance(result_a, CellOutcome)
    spec_a = built[-1]
    assert spec_a.spec_sha == hashlib.sha256(_REV_TEXT.encode()).hexdigest()
    assert spec_a.body == "revised body\n"
    assert spec_a.touches == ["src/**", "tests/**"]
    assert spec_a.forbidden == ["docs/**"]
    assert len(spec_a.acceptance) == 1
    assert spec_a.risk == "elevated"
    assert spec_a.spec_type == "bug"
    assert spec_a.budget_usd == 9.5
    assert spec_a.max_turns == 50
    assert spec_a.max_attempts == 4
    _assert_text_ceilings(events_a, max_attempts=4)
    assert package_calls[-1] == parse_spec(_REV_TEXT)

    # A fresh task: `older` then `REV` with `max_attempts: 3`, `EXHAUSTED`.
    task_b = _new_task(ledger, run_id)
    _record(ledger, task_b, _OLDER_TEXT)
    rev_max3 = _rev_text(max_attempts="3")
    _record(ledger, task_b, rev_max3)
    states[:] = ["EXHAUSTED"]
    built.clear()
    result_b, events_b = _run(task_b)
    assert isinstance(result_b, CellOutcome)
    _assert_text_ceilings(events_b, max_attempts=3)
    spec_b = built[-1]
    assert spec_b.max_attempts == 3
    assert push_calls[-1] == parse_spec(rev_max3)
    assert push_calls[-1].max_attempts == 3

    # A follow-up task holding `REV` alone, at its own follow-up path.
    task_c = _new_task(ledger, run_id)
    _record(
        ledger, task_c, _REV_TEXT, origin="follow_up", path=".saffron/specs/SY-1-g.md"
    )
    built.clear()
    states[:] = ["EXHAUSTED"]
    result_c, _ = _run(task_c)
    assert isinstance(result_c, CellOutcome)
    assert len(built) == 1
    assert built[0].spec_sha == hashlib.sha256(_REV_TEXT.encode()).hexdigest()

    # A follow-up task later revised, both at the same follow-up path.
    task_d = _new_task(ledger, run_id)
    _record(
        ledger, task_d, _REV_TEXT, origin="follow_up", path=".saffron/specs/SY-1-f.md"
    )
    _record(
        ledger, task_d, _REV_TEXT, origin="revision", path=".saffron/specs/SY-1-f.md"
    )
    built.clear()
    result_d, _ = _run(task_d)
    assert isinstance(result_d, CellOutcome)
    assert len(built) == 1
    assert built[0].spec_sha == hashlib.sha256(_REV_TEXT.encode()).hexdigest()

    # A task with no recorded text, at a sha the mirror does not hold.
    task_e = _new_task(ledger, run_id)
    built.clear()
    result_e, _ = _run(task_e, base_sha="a" * 40)
    assert isinstance(result_e, CellOutcome)
    assert built[-1].body == "file body\n"

    # `Ledger.spec_text` must never be read when no `task_id` is given.
    def _fails(self, task_id):
        raise AssertionError("spec_text read with no task_id")

    monkeypatch.setattr(Ledger, "spec_text", _fails)
    built.clear()
    events_f: list[Event] = []
    result_f = task_module.run_task(
        spec,
        spec_sha,
        ceilings=ceilings,
        base=PinnedBase(
            mirror=mirror, url="https://example.invalid/o/r.git", base_sha=shas["base"]
        ),
        repo_id=repo_id,
        repo=tmp_path / "target-repo",
        ledger=ledger,
        out_dir=out_dir,
        token=None,
        emit=events_f.append,
    )
    assert isinstance(result_f, CellOutcome)
    assert built[-1].spec_sha == hashlib.sha256(_SY1_TEXT.encode()).hexdigest()


def test_gate_zero_refuses_a_recorded_spec_text_before_its_cell(
    tmp_path, monkeypatch, capsys
):
    """`run_task` re-runs gate 0 against a task's latest recorded spec text
    before any cell starts. A refused text is refused the same way a queued
    spec at `base_sha` would be, and nothing else is read once it is."""
    ledger, run_id, repo_id, mirror, shas = _recorded_ledger(tmp_path)
    spec, spec_sha, ceilings = _handed_spec()
    out_dir = tmp_path / "out"

    def _run_one_cell(*_a, **_k):
        raise AssertionError("run_one_cell must not run for a refused task")

    monkeypatch.setattr(task_module, "run_one_cell", _run_one_cell)

    def _run(task_id, *, base_sha=None):
        return task_module.run_task(
            spec,
            spec_sha,
            ceilings=ceilings,
            base=PinnedBase(
                mirror=mirror,
                url="https://example.invalid/o/r.git",
                base_sha=base_sha or shas["base"],
            ),
            repo_id=repo_id,
            repo=tmp_path / "target-repo",
            ledger=ledger,
            out_dir=out_dir,
            token=None,
            task_id=task_id,
            emit=lambda _event: None,
        )

    def _assert_refused(task_id: int, phrase: str) -> None:
        result = _run(task_id)
        assert isinstance(result, Refused), phrase
        assert phrase in result.reason, result.reason
        assert "  " not in result.reason, result.reason
        out = capsys.readouterr().out
        assert out == f"{'SY-1':<10} refused  {result.reason}\n"
        row = ledger._db.execute(
            "SELECT state FROM tasks WHERE task_id = ?", (task_id,)
        ).fetchone()
        assert row["state"] == "QUEUED"
        assert ledger.attempts(task_id) == []

    single_row_cases = [
        ("no frontmatter", "revised body\n", "does not parse"),
        ("yaml", "---\n: [\n---\n\nbody\n", "does not parse"),
        ("list", "---\n- a\n---\n\nbody\n", "does not parse"),
        ("reserved", _rev_text(extra_frontmatter="body: x"), "does not parse"),
        ("invalid", _rev_text(type="nope"), "does not parse"),
        (
            "both",
            _rev_text(body="revised body\n\n## Acceptance criteria\n- [ ] it works\n"),
            "does not parse",
        ),
        (
            "mutant",
            _rev_text(mutant_find="return 2", body="it does return 2\n"),
            "does not parse",
        ),
        ("id", _rev_text(id="SY-2"), "declares SY-2"),
        ("added", _rev_text(depends_on="[SY-8, SY-9, SY-7]"), "depends_on"),
        ("dropped", _rev_text(depends_on="[SY-8]"), "depends_on"),
        ("reordered", _rev_text(depends_on="[SY-9, SY-8]"), "depends_on"),
        ("budget", _rev_text(budget_usd="12.5"), "budget_usd"),
        ("attempts", _rev_text(max_attempts="5"), "max_attempts"),
        ("turns", _rev_text(max_turns="56"), "max_turns"),
        ("undeclared", _rev_text(max_turns=None), "max_turns"),
        (
            "protected",
            _rev_text(touches="['src/**', 'tests/**', 'DESIGN.md']"),
            "protected",
        ),
        ("criterion", _rev_text(claim="`lib/a.py` returns 2"), "lib/a.py"),
        ("marker", _rev_text(touches="['src/a.py', 'tests/**']"), "src/old.py"),
        (
            "consumes",
            _rev_text(extra_frontmatter="consumes: [src/missing.py]"),
            "src/missing.py",
        ),
    ]
    for _name, text, phrase in single_row_cases:
        task = _new_task(ledger, run_id)
        _record(ledger, task, text)
        _assert_refused(task, phrase)

    # tampered: a row whose stored hash disagrees with its own text.
    task = _new_task(ledger, run_id)
    n = _record(ledger, task, _REV_TEXT)
    ledger._db.execute(
        "UPDATE spec_texts SET spec_sha = ? WHERE task_key = ? AND n = ?",
        ("0" * 64, ledger.record_key(task), n),
    )
    ledger._db.commit()
    _assert_refused(task, "does not hash to its spec_sha")

    # other spec / late: a revision's path names a file at `base_sha` that
    # is not the task's own spec, or one that only exists past `base_sha`.
    task = _new_task(ledger, run_id)
    _record(ledger, task, _REV_TEXT, path=_OTHER_PATH)
    _assert_refused(task, "not the task's spec file")

    task = _new_task(ledger, run_id)
    _record(ledger, task, _REV_TEXT, path=_LATE_PATH)
    _assert_refused(task, "not the task's spec file")

    # widened: a follow-up task's later revision cannot grow its touches.
    task = _new_task(ledger, run_id)
    _record(
        ledger, task, _REV_TEXT, origin="follow_up", path=".saffron/specs/SY-1-w.md"
    )
    _record(
        ledger,
        task,
        _rev_text(touches="['src/**', 'tests/**', 'lib/**']"),
        origin="revision",
        path=".saffron/specs/SY-1-w.md",
    )
    _assert_refused(task, "widens")

    # The latest revision repeats the earlier one's widened touches, so only
    # a check against the first row refuses it.
    task = _new_task(ledger, run_id)
    _record(
        ledger,
        task,
        _rev_text(touches="['src/**']"),
        origin="follow_up",
        path=".saffron/specs/SY-1-wc.md",
    )
    _record(
        ledger,
        task,
        _rev_text(touches="['src/**', 'lib/**']"),
        origin="revision",
        path=".saffron/specs/SY-1-wc.md",
    )
    _record(
        ledger,
        task,
        _rev_text(touches="['src/**', 'lib/**']"),
        origin="revision",
        path=".saffron/specs/SY-1-wc.md",
    )
    _assert_refused(task, "widens")

    # A follow-up first row that does not parse refuses its valid revision.
    task = _new_task(ledger, run_id)
    first_n = _record(
        ledger,
        task,
        "revised body\n",
        origin="follow_up",
        path=".saffron/specs/SY-1-u.md",
    )
    _record(ledger, task, _REV_TEXT, origin="revision", path=".saffron/specs/SY-1-u.md")
    _assert_refused(task, f"follows first text {first_n}, which does not parse")

    # An earlier row at the same path needs no read at all. Three broken
    # bases still raise, and one good base reaches the export cleanly.
    task = _new_task(ledger, run_id)
    _record(
        ledger, task, _REV_TEXT, origin="follow_up", path=".saffron/specs/SY-1-z.md"
    )
    _record(ledger, task, _REV_TEXT, origin="revision", path=".saffron/specs/SY-1-z.md")

    for bad_base in ("b" * 40, shas["bare"]):
        with pytest.raises(GitError):
            _run(task, base_sha=bad_base)
    with pytest.raises(PolicyError):
        _run(task, base_sha=shas["broken"])

    ok = task_module._recorded_spec_text(
        ledger,
        task,
        spec,
        PinnedBase(
            mirror=mirror, url="https://example.invalid/o/r.git", base_sha=shas["base"]
        ),
    )
    assert isinstance(ok, tuple)
    assert ok[0].id == "SY-1"
    assert ok[0].budget_usd == 9.5


def test_gate_zero_refuses_a_recorded_spec_text_touching_claude(
    tmp_path, monkeypatch, capsys
):
    """`SA-0279`'s own witness (backlog item b-e471bd): a recorded spec text
    whose `touches` add `.claude/x.md` is refused by `run_task` before any
    cell starts. This is the same gate 0 the queue scan and `saffron cell`
    share."""
    ledger, run_id, repo_id, mirror, shas = _recorded_ledger(tmp_path)
    spec, spec_sha, ceilings = _handed_spec()
    out_dir = tmp_path / "out"

    def _run_one_cell(*_a, **_k):
        raise AssertionError("run_one_cell must not run for a refused task")

    monkeypatch.setattr(task_module, "run_one_cell", _run_one_cell)

    task = _new_task(ledger, run_id)
    _record(ledger, task, _rev_text(touches="['src/**', 'tests/**', '.claude/x.md']"))

    result = task_module.run_task(
        spec,
        spec_sha,
        ceilings=ceilings,
        base=PinnedBase(
            mirror=mirror, url="https://example.invalid/o/r.git", base_sha=shas["base"]
        ),
        repo_id=repo_id,
        repo=tmp_path / "target-repo",
        ledger=ledger,
        out_dir=out_dir,
        token=None,
        task_id=task,
        emit=lambda _event: None,
    )

    assert isinstance(result, Refused)
    assert "'.claude/x.md'" in result.reason
    assert "lands by hand" in result.reason
    out = capsys.readouterr().out
    assert out == f"{'SY-1':<10} refused  {result.reason}\n"
    assert ledger.attempts(task) == []


def test_run_task_hands_the_cell_the_specs_own_estimate_in_lines(tmp_path, monkeypatch):
    """A spec's own `estimated_lines` is already in the plan's own unit
    (b-43a061). It never reached IMPLEMENT, REVIEW or REBUT, because
    `CellSpec.body` carried the spec's raw body alone (b-efdf1f). `run_task`
    must append the author's own estimate."""
    _push(monkeypatch, package_phase.PushResult(pushed=False, note=_NO_COMMITS))
    body = "the spec's own body text.\n"

    def _call(estimated_lines: int | None, db_name: str) -> str:
        captured: dict = {}

        def _run_one_cell(cell_spec, **_kwargs):
            captured["body"] = cell_spec.body
            return CellOutcome(
                state="EXHAUSTED",
                task_id=1,
                run_id=1,
                task_dir=tmp_path / "out" / "TE-1",
            )

        monkeypatch.setattr(task_module, "run_one_cell", _run_one_cell)
        ledger = Ledger(tmp_path / db_name)
        task_module.run_task(
            Spec(
                id="TE-1",
                title="t",
                type="feature",
                touches=["src/**"],
                acceptance_criteria=["it works"],
                body=body,
                estimated_lines=estimated_lines,
            ),
            "s" * 40,
            ceilings=ResolvedCeilings(
                budget_usd=12.0,
                max_attempts=4,
                max_turns=60,
                budget_source="default",
                attempts_source="default",
                turns_source="default",
            ),
            base=PinnedBase(
                mirror=tmp_path / "mirror.git",
                url="https://github.com/o/r.git",
                base_sha="a" * 40,
            ),
            repo_id=1,
            repo=tmp_path / "target-repo",
            ledger=ledger,
            out_dir=tmp_path / "out",
            token=None,
        )
        ledger.close()
        return captured["body"]

    assert _call(None, "unset.db") == body

    for estimated_lines in (37, 1210):
        result = _call(estimated_lines, f"{estimated_lines}.db")
        assert result.startswith(body)
        assert result.endswith("\n")
        tail = result[len(body) :]
        assert tail.startswith("\n")
        assert re.search(
            rf"\b{estimated_lines}\b\W+(?:changed\W+)?lines?\b", tail, re.I
        )
        assert not re.search(
            rf"\b{estimated_lines}\b\W+(?:changed\W+)?tokens?\b", tail, re.I
        )
        sentences = re.split(r"\.|\n", tail)
        assert any(
            re.search(rf"\b{estimated_lines}\b", s)
            and "estimat" in s.lower().replace("estimated_lines", "")
            for s in sentences
        )


def _ceilings() -> ResolvedCeilings:
    return ResolvedCeilings(
        budget_usd=12.0,
        max_attempts=4,
        max_turns=60,
        budget_source="default",
        attempts_source="default",
        turns_source="default",
    )


def _pinned(tmp_path: Path) -> PinnedBase:
    return PinnedBase(
        mirror=tmp_path / "mirror.git",
        url="https://github.com/o/r.git",
        base_sha="a" * 40,
    )


def _one_spec(spec_id: str, **overrides) -> Spec:
    return Spec(
        id=spec_id,
        title="t",
        type="feature",
        touches=["src/**"],
        acceptance_criteria=["it works"],
        **overrides,
    )


def _seed_one_merged(ledger: Ledger) -> None:
    """One settled task, so `trailing_accept_rate` reads `100% of 1`.
    An empty ledger reads a placeholder a bare key check cannot tell apart
    from a real rate."""
    repo_id = ledger.upsert_repo(
        "other", "https://github.com/o/other.git", "/o.git", None
    )
    run_id = ledger.create_run(repo_id, base_sha="a" * 40)
    merged = ledger.create_task(
        run_id, spec_id="M-1", spec_sha="s" * 64, branch="saffron/M-1"
    )
    ledger.set_task_state(merged, "MERGED")


def test_a_running_task_holds_one_queue_row_that_its_end_replaces(
    tmp_path, monkeypatch
):
    """Each phase start writes a live row under the task's own repo and
    spec key. The task's end replaces it last, leaving one row (DESIGN.md
    §6, §5.7 step 4)."""
    from dataclasses import asdict

    from saffron.report import index as index_report

    def _expect_live(spec_id: str, state: str) -> dict:
        return asdict(
            index_report.QueueLine(
                repo="target-repo",
                spec_id=spec_id,
                state=state,
                attempts=0,
                cost_usd_est=None,
                concerns=0,
                added=0,
                removed=0,
                link="",
                risk="elevated",
            )
        )

    def _run_case(name: str, spec_id: str, *, end_state: str, package_ok: bool):
        out_dir = tmp_path / name
        other = index_report.QueueLine(
            repo="target-repo",
            spec_id="OTHER-1",
            state="READY_FOR_REVIEW",
            attempts=1,
            cost_usd_est=1.0,
            concerns=0,
            added=0,
            removed=0,
            link="",
        )
        index_report.append_queue_line(out_dir, other, header={})
        other_row = asdict(other)
        assert _rows(out_dir) == [other_row]

        ledger = Ledger(tmp_path / f"{name}.db")
        _seed_one_merged(ledger)
        reads: list[list[dict]] = []
        rates: list[str] = []

        def _run_one_cell(*a, **k):
            # Captured on entry, before any `on_state` call, so a row
            # written early, such as `QUEUED`, still shows up here.
            reads.append(_rows(out_dir))
            for state in ("IMPLEMENTING", "REVIEWING"):
                k["on_state"](state)
                reads.append(_rows(out_dir))
                page = (out_dir / "index.html").read_text()
                assert f"<code>{state}</code>" in page
                match = re.search(
                    r"trailing accept rate <strong>([^<]+)</strong>", page
                )
                assert match is not None
                rates.append(match.group(1))
                # A second settled task lands between the two writes, so a
                # header cached once would show the same rate twice.
                if state == "IMPLEMENTING":
                    _seed_one_merged(ledger)
            return CellOutcome(
                state=end_state,
                task_id=1,
                run_id=1,
                task_dir=out_dir / spec_id,
                spent_usd=2.0,
                attempts=3,
            )

        monkeypatch.setattr(task_module, "run_one_cell", _run_one_cell)
        if package_ok:

            def _package_ok(outcome, *, spec, repo, **kwargs):
                result = package_phase.PackageResult(
                    state="READY_FOR_REVIEW",
                    pr_url="https://github.com/o/r/pull/1",
                    pushed_sha="c" * 40,
                    branch=f"saffron/{spec.id}",
                )
                index_report.append_queue_line(
                    out_dir,
                    index_report.QueueLine(
                        repo=repo.name,
                        spec_id=spec.id,
                        state=result.state,
                        attempts=outcome.attempts,
                        cost_usd_est=outcome.spent_usd,
                        concerns=0,
                        added=0,
                        removed=0,
                        link=result.pr_url,
                    ),
                )
                return result

            monkeypatch.setattr(package_phase, "package", _package_ok)
        else:
            monkeypatch.setattr(
                package_phase,
                "push_unpackaged_work",
                lambda *a, **k: package_phase.PushResult(
                    pushed=False, note=_NO_COMMITS
                ),
            )

        result = task_module.run_task(
            _one_spec(spec_id, risk="elevated"),
            "s" * 40,
            ceilings=_ceilings(),
            base=_pinned(tmp_path),
            repo_id=1,
            repo=tmp_path / "target-repo",
            ledger=ledger,
            out_dir=out_dir,
            token=None,
        )
        ledger.close()
        assert isinstance(result, CellOutcome)
        assert reads[0] == [other_row]
        assert reads[1] == [other_row, _expect_live(spec_id, "IMPLEMENTING")]
        assert reads[2] == [other_row, _expect_live(spec_id, "REVIEWING")]
        assert rates == ["100% of 1", "100% of 2"]
        return result, _rows(out_dir), other_row

    result, final, _other = _run_case(
        "exhausted", "SY-30", end_state="EXHAUSTED", package_ok=False
    )
    assert result.state == "EXHAUSTED"
    assert [row["spec_id"] for row in final] == ["OTHER-1", "SY-30"]
    assert final[1]["state"] == "EXHAUSTED"

    result, final, other_row = _run_case(
        "ready", "SY-31", end_state="READY_FOR_REVIEW", package_ok=True
    )
    assert result.state == "READY_FOR_REVIEW"
    assert final[0] == other_row
    assert final[1]["spec_id"] == "SY-31"
    assert final[1]["state"] == "READY_FOR_REVIEW"
    assert final[1]["link"] == "https://github.com/o/r/pull/1"


def test_a_cell_that_raises_leaves_its_running_row_orphaned(tmp_path, monkeypatch):
    """A raise past at least one landed write orphans that row and
    re-raises the same exception object. A raise before any write leaves no
    row and no page behind (DESIGN.md §6)."""

    live_rows: dict[str, list[dict]] = {}

    def _drive(spec_id, out_dir, error, *, after_write):
        ledger = Ledger(tmp_path / f"{spec_id}.db")
        _seed_one_merged(ledger)

        def _run_one_cell(*a, **k):
            if after_write:
                k["on_state"]("REVIEWING")
                live_rows[spec_id] = json.loads((out_dir / "queue.json").read_text())
            raise error

        monkeypatch.setattr(task_module, "run_one_cell", _run_one_cell)

        with pytest.raises(type(error)) as raised:
            task_module.run_task(
                _one_spec(spec_id, risk="elevated"),
                "s" * 40,
                ceilings=_ceilings(),
                base=_pinned(tmp_path),
                repo_id=1,
                repo=tmp_path / "target-repo",
                ledger=ledger,
                out_dir=out_dir,
                token=None,
            )
        assert raised.value is error
        ledger.close()

    # A write landed: the raise orphans that row. Every other field,
    # the spec's declared `risk` included, stays as it was.
    out_dir = tmp_path / "out-write"
    error = RuntimeError("boom")
    _drive("SY-40", out_dir, error, after_write=True)
    rows = json.loads((out_dir / "queue.json").read_text())
    assert [live["risk"] for live in live_rows["SY-40"]] == ["elevated"]
    assert rows == [{**live, "state": "ORPHANED"} for live in live_rows["SY-40"]]
    page = (out_dir / "index.html").read_text()
    assert "trailing accept rate <strong>100% of 1</strong>" in page

    # A `KeyboardInterrupt`, caught the same way.
    out_dir2 = tmp_path / "out-write-interrupt"
    interrupt = KeyboardInterrupt()
    _drive("SY-41", out_dir2, interrupt, after_write=True)
    rows2 = json.loads((out_dir2 / "queue.json").read_text())
    assert rows2 == [{**live, "state": "ORPHANED"} for live in live_rows["SY-41"]]

    # No write landed before the raise: no row, no page, but the task's own
    # `events.jsonl` directory is there.
    out_dir3 = tmp_path / "out-no-write"
    error2 = RuntimeError("early")
    _drive("SY-42", out_dir3, error2, after_write=False)
    assert not (out_dir3 / "queue.json").exists()
    assert not (out_dir3 / "index.html").exists()
    assert (out_dir3 / "SY-42" / "events.jsonl").is_file()


def test_a_failed_live_row_write_never_stops_the_cell(tmp_path, monkeypatch):
    """A live row's own write never stops the cell. A state whose write
    failed does not count as written, for `ORPHANED`'s own sake (DESIGN.md
    §6)."""
    from saffron.report import index as index_report

    real_append = index_report.append_queue_line
    printed: list[str] = []
    monkeypatch.setattr(
        "builtins.print", lambda *a, **k: printed.append(" ".join(str(x) for x in a))
    )

    def _flaky(fails_on: set[str]):
        def _append(out, line, **kwargs):
            # Not an `OSError`, so a catch narrowed to one fails this test.
            if line.state in fails_on:
                raise ValueError(f"disk full writing {line.state}")
            return real_append(out, line, **kwargs)

        return _append

    def _prepare(spec_id, out_dir, *, fails_on):
        ledger = Ledger(tmp_path / f"{spec_id}.db")
        monkeypatch.setattr(
            task_module.index_report, "append_queue_line", _flaky(fails_on)
        )
        monkeypatch.setattr(
            package_phase,
            "push_unpackaged_work",
            lambda *a, **k: package_phase.PushResult(pushed=False, note=_NO_COMMITS),
        )
        return ledger

    # `IMPLEMENTING` fails: the cell goes on, and the end row still lands.
    out_dir = tmp_path / "out-implementing"
    ledger = _prepare("SY-50", out_dir, fails_on={"IMPLEMENTING"})
    went_on = False

    def _run_one_cell_a(*a, **k):
        nonlocal went_on
        k["on_state"]("IMPLEMENTING")
        went_on = True
        return CellOutcome(
            state="EXHAUSTED",
            task_id=1,
            run_id=1,
            task_dir=out_dir / "SY-50",
            spent_usd=1.0,
            attempts=1,
        )

    monkeypatch.setattr(task_module, "run_one_cell", _run_one_cell_a)
    result = task_module.run_task(
        _one_spec("SY-50"),
        "s" * 40,
        ceilings=_ceilings(),
        base=_pinned(tmp_path),
        repo_id=1,
        repo=tmp_path / "target-repo",
        ledger=ledger,
        out_dir=out_dir,
        token=None,
    )
    ledger.close()
    assert isinstance(result, CellOutcome)
    assert result.state == "EXHAUSTED"
    assert went_on is True
    rows = json.loads((out_dir / "queue.json").read_text())
    assert len(rows) == 1
    assert rows[0]["state"] == "EXHAUSTED"
    hits = [
        p for p in printed if "SY-50" in p and "IMPLEMENTING" in p and "disk full" in p
    ]
    assert len(hits) == 1

    # `ORPHANED` fails: the cell's own exception still propagates, and the
    # store keeps the live `REVIEWING` row.
    out_dir2 = tmp_path / "out-orphaned"
    ledger2 = _prepare("SY-51", out_dir2, fails_on={"ORPHANED"})
    error = RuntimeError("boom")

    def _run_one_cell_b(*a, **k):
        k["on_state"]("REVIEWING")
        raise error

    monkeypatch.setattr(task_module, "run_one_cell", _run_one_cell_b)
    with pytest.raises(RuntimeError) as raised:
        task_module.run_task(
            _one_spec("SY-51"),
            "s" * 40,
            ceilings=_ceilings(),
            base=_pinned(tmp_path),
            repo_id=1,
            repo=tmp_path / "target-repo",
            ledger=ledger2,
            out_dir=out_dir2,
            token=None,
        )
    ledger2.close()
    assert raised.value is error
    rows2 = json.loads((out_dir2 / "queue.json").read_text())
    assert len(rows2) == 1
    assert rows2[0]["state"] == "REVIEWING"
    orphan_hits = [
        p for p in printed if "SY-51" in p and "ORPHANED" in p and "disk full" in p
    ]
    assert len(orphan_hits) == 1

    # `REVIEWING` fails mid-run: the exception still propagates, and the
    # store holds no row at all.
    out_dir3 = tmp_path / "out-reviewing"
    ledger3 = _prepare("SY-52", out_dir3, fails_on={"REVIEWING"})
    error2 = RuntimeError("boom2")

    def _run_one_cell_c(*a, **k):
        k["on_state"]("REVIEWING")
        raise error2

    monkeypatch.setattr(task_module, "run_one_cell", _run_one_cell_c)
    with pytest.raises(RuntimeError) as raised2:
        task_module.run_task(
            _one_spec("SY-52"),
            "s" * 40,
            ceilings=_ceilings(),
            base=_pinned(tmp_path),
            repo_id=1,
            repo=tmp_path / "target-repo",
            ledger=ledger3,
            out_dir=out_dir3,
            token=None,
        )
    ledger3.close()
    assert raised2.value is error2
    assert not (out_dir3 / "queue.json").exists()


def test_an_exhausted_task_whose_rebuttal_was_never_paid_for_is_packaged(
    tmp_path, monkeypatch
):
    """`run_task` hands a cell to `package()` in the `EXHAUSTED` mode exactly
    when the cell ended `EXHAUSTED` with an anchored blocker and no
    `rebut_result`. That call passes the same `parent_branch` a
    `READY_FOR_REVIEW` cell's call does. Every other shape goes to
    `push_unpackaged_work`, never to `package()`."""
    from saffron.task import Handoff

    blocker = Finding(
        lens="correctness",
        severity="blocker",
        file="a.py",
        line=3,
        claim="broken",
        anchored=True,
    )
    unanchored = Finding.model_validate(blocker.model_dump() | {"anchored": False})
    concern = Finding.model_validate(blocker.model_dump() | {"severity": "concern"})
    cut_short_rebuttal = RebutResult(
        state="REBUTTED",
        why="budget",
        rebuttal=RebuttalTurn(),
        verdicts=[],
        moved=False,
        cost_usd=1.0,
    )

    handoff = Handoff(stacked_on="d" * 40, target_branch="saffron/TE-8")
    out_dir = tmp_path / "out"

    cases = [
        ("exhausted-unrebutted", "EXHAUSTED", [blocker], None, True, False),
        ("ready", "READY_FOR_REVIEW", [], None, True, False),
        ("exhausted-no-review", "EXHAUSTED", [], None, False, True),
        ("exhausted-rebutted", "EXHAUSTED", [blocker], cut_short_rebuttal, False, True),
        ("reviewing", "REVIEWING", [blocker], None, False, True),
        ("rebutting", "REBUTTING", [blocker], None, False, True),
        ("exhausted-unanchored", "EXHAUSTED", [unanchored], None, False, True),
        ("exhausted-concern", "EXHAUSTED", [concern], None, False, True),
    ]

    for n, (
        name,
        state,
        findings,
        rebut_result,
        expect_package,
        expect_push,
    ) in enumerate(cases):
        task_id = 100 + n

        def _run_one_cell(
            *a,
            _findings=findings,
            _state=state,
            _rebut=rebut_result,
            _task_id=task_id,
            _name=name,
            **k,
        ):
            return CellOutcome(
                state=_state,
                task_id=_task_id,
                run_id=_task_id,
                task_dir=out_dir / _name,
                spent_usd=1.0,
                attempts=1,
                reviews=(
                    [LensReview(lens="correctness", findings=_findings)]
                    if _findings
                    else []
                ),
                rebut_result=_rebut,
            )

        monkeypatch.setattr(task_module, "run_one_cell", _run_one_cell)

        package_calls: list[dict] = []

        def _package(_outcome, *, _calls=package_calls, _state=state, **kwargs):
            _calls.append(kwargs)
            # A pull request every time: this test checks only whether
            # `package()` is called. Criterion 4 covers push-after-refusal.
            return package_phase.PackageResult(state=_state, pr_url="https://x/pull/1")

        monkeypatch.setattr(package_phase, "package", _package)

        push_calls: list[dict] = []

        def _push(_outcome, *, _calls=push_calls, **kwargs):
            _calls.append(kwargs)
            return package_phase.PushResult(pushed=False, note="nothing to push")

        monkeypatch.setattr(package_phase, "push_unpackaged_work", _push)

        ledger = Ledger(tmp_path / f"{name}.db")
        task_module.run_task(
            _one_spec(f"TE-{n}"),
            "s" * 40,
            ceilings=_ceilings(),
            base=_pinned(tmp_path),
            repo_id=1,
            repo=tmp_path / "target-repo",
            ledger=ledger,
            out_dir=out_dir,
            token=None,
            handoff=handoff,
        )
        ledger.close()

        assert bool(package_calls) == expect_package, name
        assert bool(push_calls) == expect_push, name
        if expect_package:
            assert package_calls[0]["parent_branch"] == "saffron/TE-8", name
            assert package_calls[0]["exhausted"] == (state == "EXHAUSTED"), name


def test_both_run_task_rows_carry_the_outcomes_unread_and_unanswered_counts(
    tmp_path, monkeypatch
):
    """Item 42: both queue lines `run_task` writes itself carry the
    outcome's two counts. One is for an `EXHAUSTED` task whose PACKAGE
    opened nothing, as a pool-cut REBUT leaves it. The other is for a task
    PACKAGE never ran. Neither recounts from `rebut_result`, which both
    outcomes carry none of."""
    out_dir = tmp_path / "out"

    # PACKAGE never ran: no anchored blocker, so `exhausted_package` is
    # False and `run_task` takes the plain "never packaged" branch.
    _push(monkeypatch, package_phase.PushResult(pushed=False, note=_NO_COMMITS))
    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-1",
        state="EXHAUSTED",
        task_id=1,
        out_dir=out_dir,
        unread=5,
        unanswered=6,
    )
    row1 = next(r for r in _rows(out_dir) if r["spec_id"] == "SY-1")
    assert (row1["unread"], row1["unanswered"]) == (5, 6)

    # PACKAGE opened nothing: an anchored blocker and no `rebut_result` make
    # `exhausted_package` True, and `package()` returns no `pr_url`.
    blocker = Finding(
        lens="correctness",
        severity="blocker",
        file="a.py",
        line=3,
        claim="broken",
        anchored=True,
    )
    monkeypatch.setattr(
        package_phase,
        "package",
        lambda _outcome, **kwargs: package_phase.PackageResult(
            state="EXHAUSTED", note="conflicts with main"
        ),
    )
    _push(monkeypatch, package_phase.PushResult(pushed=True, note="pushed"))
    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-2",
        state="EXHAUSTED",
        task_id=2,
        out_dir=out_dir,
        reviews=[LensReview(lens="correctness", findings=[blocker])],
        rebut_result=None,
        unread=2,
        unanswered=3,
    )
    row2 = next(r for r in _rows(out_dir) if r["spec_id"] == "SY-2")
    assert (row2["unread"], row2["unanswered"]) == (2, 3)


def test_both_rows_after_a_push_carry_the_pushed_branchs_diff_stat(
    tmp_path, monkeypatch
):
    """Both queue lines `run_task` writes after `push_unpackaged_work` carry
    the `added` and `removed` its `PushResult` holds, never PACKAGE's own
    stat (`SA-0423`)."""
    out_dir = tmp_path / "out"

    # PACKAGE never ran: no anchored blocker, so `exhausted_package` is
    # False and `run_task` takes the plain "never packaged" branch.
    _push(
        monkeypatch,
        package_phase.PushResult(
            pushed=True,
            branch="saffron/SY-1",
            pushed_sha="a" * 40,
            note="pushed",
            added=2,
            removed=1,
        ),
    )
    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-1",
        state="EXHAUSTED",
        task_id=1,
        out_dir=out_dir,
    )
    row1 = next(r for r in _rows(out_dir) if r["spec_id"] == "SY-1")
    assert (row1["added"], row1["removed"]) == (2, 1)

    # PACKAGE's own refusal carries a different stat than the push, and
    # the push's own stat is what `run_task` writes on this line.
    blocker = Finding(
        lens="correctness",
        severity="blocker",
        file="a.py",
        line=3,
        claim="broken",
        anchored=True,
    )
    monkeypatch.setattr(
        package_phase,
        "package",
        lambda _outcome, **kwargs: package_phase.PackageResult(
            state="EXHAUSTED", note="conflicts with main", added=9, removed=9
        ),
    )
    _push(
        monkeypatch,
        package_phase.PushResult(
            pushed=True,
            branch="saffron/SY-2",
            pushed_sha="b" * 40,
            note="pushed",
            added=2,
            removed=1,
        ),
    )
    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-2",
        state="EXHAUSTED",
        task_id=2,
        out_dir=out_dir,
        reviews=[LensReview(lens="correctness", findings=[blocker])],
        rebut_result=None,
    )
    row2 = next(r for r in _rows(out_dir) if r["spec_id"] == "SY-2")
    assert (row2["added"], row2["removed"]) == (2, 1)


def test_an_exhausted_package_that_opened_nothing_still_pushes_its_work(
    tmp_path, monkeypatch
):
    """When `package()` in the `EXHAUSTED` mode returns no `pr_url`, or
    raises a `PackageError`, `run_task` still calls `push_unpackaged_work`,
    handing it `package()`'s note or the error's text. A `PackageError` from
    a `READY_FOR_REVIEW` cell's `package()` still raises, and nothing is
    pushed."""
    from saffron.report import index as index_report
    from saffron.task import Handoff

    out_dir = tmp_path / "out"
    blocker = Finding(
        lens="correctness",
        severity="blocker",
        file="a.py",
        line=3,
        claim="broken",
        anchored=True,
    )

    def _exhausted_outcome(task_id: int, name: str) -> CellOutcome:
        return CellOutcome(
            state="EXHAUSTED",
            task_id=task_id,
            run_id=task_id,
            task_dir=out_dir / name,
            spent_usd=1.0,
            attempts=1,
            reviews=[LensReview(lens="correctness", findings=[blocker])],
            rebut_result=None,
        )

    def _run(spec_id, task_id, name, outcome, package_fn, push_fn, seed=None):
        monkeypatch.setattr(task_module, "run_one_cell", lambda *a, **k: outcome)
        monkeypatch.setattr(package_phase, "package", package_fn)
        monkeypatch.setattr(package_phase, "push_unpackaged_work", push_fn)
        ledger = Ledger(tmp_path / f"{name}.db")
        if seed is not None:
            seed(ledger)
        result = task_module.run_task(
            _one_spec(spec_id),
            "s" * 40,
            ceilings=_ceilings(),
            base=_pinned(tmp_path),
            repo_id=1,
            repo=tmp_path / "target-repo",
            ledger=ledger,
            out_dir=out_dir,
            token=None,
            handoff=Handoff(stacked_on="d" * 40, target_branch="saffron/TE-8"),
        )
        ledger.close()
        return result

    # 1) A refusing fake: a `PackageResult` in `EXHAUSTED` whose note says it
    # conflicts, and no `pr_url`.
    push_calls_1: list[dict] = []

    def _package_refuses(_outcome, **kwargs):
        return package_phase.PackageResult(
            state="EXHAUSTED", note="conflicts with main"
        )

    def _push_records_1(_outcome, *, package_refusal=None, **kwargs):
        push_calls_1.append({"package_refusal": package_refusal, **kwargs})
        return package_phase.PushResult(
            pushed=True, branch="saffron/TE-1", pushed_sha="c" * 40, note="pushed"
        )

    result1 = _run(
        "TE-1",
        101,
        "refuses",
        _exhausted_outcome(101, "refuses"),
        _package_refuses,
        _push_records_1,
    )
    assert push_calls_1 and push_calls_1[0]["package_refusal"] == "conflicts with main"
    row1 = _rows(out_dir)
    row1 = next(r for r in row1 if r["spec_id"] == "TE-1")
    assert row1["state"] == "EXHAUSTED"
    assert row1["link"] == ""
    assert "conflicts with main" in row1["note"] and "pushed" in row1["note"]
    assert result1.state == "EXHAUSTED"

    # 2) An opening fake: writes its own row with `append_queue_line` and
    # returns a `pr_url`. No push must run.
    push_calls_2: list[dict] = []

    def _package_opens(_outcome, **kwargs):
        index_report.append_queue_line(
            out_dir,
            index_report.QueueLine(
                repo=(tmp_path / "target-repo").name,
                spec_id="TE-2",
                state="EXHAUSTED",
                attempts=1,
                cost_usd_est=1.0,
                concerns=0,
                added=1,
                removed=0,
                link="https://x/pull/2",
                risk="standard",
            ),
            header={},
        )
        return package_phase.PackageResult(state="EXHAUSTED", pr_url="https://x/pull/2")

    def _push_records_2(_outcome, **kwargs):
        push_calls_2.append(kwargs)
        return package_phase.PushResult(pushed=False, note="unused")

    result2 = _run(
        "TE-2",
        102,
        "opens",
        _exhausted_outcome(102, "opens"),
        _package_opens,
        _push_records_2,
    )
    assert push_calls_2 == []
    row2 = next(r for r in _rows(out_dir) if r["spec_id"] == "TE-2")
    assert row2["state"] == "EXHAUSTED"
    assert row2["link"] == "https://x/pull/2"
    assert result2.state == "EXHAUSTED"

    # 3) A raising fake: `run_task` catches it, pushes, and raises nothing.
    push_calls_3: list[dict] = []

    def _package_raises(_outcome, **kwargs):
        raise package_phase.PackageError("gh is unavailable")

    def _push_records_3(_outcome, *, package_refusal=None, **kwargs):
        push_calls_3.append({"package_refusal": package_refusal, **kwargs})
        return package_phase.PushResult(
            pushed=True, branch="saffron/TE-3", pushed_sha="d" * 40, note="pushed"
        )

    result3 = _run(
        "TE-3",
        103,
        "raises",
        _exhausted_outcome(103, "raises"),
        _package_raises,
        _push_records_3,
    )
    assert push_calls_3 and push_calls_3[0]["package_refusal"] == "gh is unavailable"
    row3 = next(r for r in _rows(out_dir) if r["spec_id"] == "TE-3")
    assert row3["state"] == "EXHAUSTED"
    assert row3["link"] == ""
    assert "gh is unavailable" in row3["note"] and "pushed" in row3["note"]
    assert result3.state == "EXHAUSTED"

    # Last: a `READY_FOR_REVIEW` cell's `PackageError` through the same
    # raising fake still raises, and no push runs.
    push_calls_4: list[dict] = []

    def _push_records_4(_outcome, **kwargs):
        push_calls_4.append(kwargs)
        return package_phase.PushResult(pushed=False, note="unused")

    ready_outcome = CellOutcome(
        state="READY_FOR_REVIEW",
        task_id=104,
        run_id=104,
        task_dir=out_dir / "raises-ready",
        spent_usd=1.0,
        attempts=1,
    )

    def _mint_te4(ledger: Ledger) -> None:
        """The raise path's write needs this row (b-dce9a4). The outcome
        here is canned, so nothing else creates it."""
        repo_id = ledger.upsert_repo("r", "o-te4", "m-te4", None)
        run_id = ledger.create_run(repo_id, "a" * 40)
        ledger._db.execute(
            "INSERT INTO tasks "
            "(task_id, run_id, spec_id, spec_sha, state, branch, record_key) "
            "VALUES (104, ?, 'TE-4', ?, 'READY_FOR_REVIEW', 'saffron/TE-4', 'seed-te4')",
            (run_id, "a" * 64),
        )
        ledger._db.commit()

    with pytest.raises(package_phase.PackageError):
        _run(
            "TE-4",
            104,
            "raises-ready",
            ready_outcome,
            _package_raises,
            _push_records_4,
            seed=_mint_te4,
        )
    assert push_calls_4 == []


def test_a_raise_that_escapes_run_task_from_package_is_marked_and_kept(
    tmp_path, monkeypatch
):
    """`run_task` marks every exception that escapes it from its own
    `package_phase.package` call for a `READY_FOR_REVIEW` cell, or a
    `run_one_cell` raise whose task `ready_task` would admit. The mark is
    `saffron.task.mark_raised_in_package`, and the same object re-raises
    with its type unchanged. `saffron.task.raised_in_package(exc)` reads
    the mark. An exhausted-mode raise, a `GATE_ERROR` cell's own
    `push_unpackaged_work` raise, and a fresh, never-raised exception, all
    read as unmarked. So does a `run_one_cell` raise here, since this case
    mints no task for `ready_task` to admit (`b-066901`)."""
    # Imported here, not at module scope, or the reverted run collects as
    # an error, which `revert` reads as `skip` rather than `fail`.
    from saffron.cell.runtime import CellRuntimeError
    from saffron.task import mark_raised_in_package, raised_in_package

    out_dir = tmp_path / "out"

    def _mint(task_id: int, spec_id: str) -> Callable[[dict], None]:
        def _on_cell(kwargs: dict) -> None:
            ledger = kwargs["ledger"]
            repo_id = ledger.upsert_repo(spec_id, f"o-{spec_id}", f"m-{spec_id}", None)
            run_id = ledger.create_run(repo_id, "a" * 40)
            ledger._db.execute(
                "INSERT INTO tasks "
                "(task_id, run_id, spec_id, spec_sha, state, branch, record_key) "
                "VALUES (?, ?, ?, ?, 'READY_FOR_REVIEW', ?, ?)",
                (
                    task_id,
                    run_id,
                    spec_id,
                    "a" * 64,
                    f"saffron/{spec_id}",
                    f"seed-{spec_id}",
                ),
            )
            ledger._db.commit()

        return _on_cell

    # 1) A `READY_FOR_REVIEW` cell whose `package()` raises `PackageError`.
    package_error = package_phase.PackageError("gh is unavailable")

    def _package_raises_package_error(*a, **k):
        raise package_error

    monkeypatch.setattr(package_phase, "package", _package_raises_package_error)
    with pytest.raises(package_phase.PackageError) as excinfo1:
        _drive(
            tmp_path,
            monkeypatch,
            spec_id="MK-1",
            state="READY_FOR_REVIEW",
            task_id=201,
            out_dir=out_dir,
            on_cell=_mint(201, "MK-1"),
        )
    assert excinfo1.value is package_error
    assert type(excinfo1.value) is package_phase.PackageError
    assert raised_in_package(excinfo1.value)

    # 2) A `READY_FOR_REVIEW` cell whose `package()` raises `CellRuntimeError`.
    runtime_error = CellRuntimeError("the proxy could not be started")

    def _package_raises_runtime_error(*a, **k):
        raise runtime_error

    monkeypatch.setattr(package_phase, "package", _package_raises_runtime_error)
    with pytest.raises(CellRuntimeError) as excinfo2:
        _drive(
            tmp_path,
            monkeypatch,
            spec_id="MK-2",
            state="READY_FOR_REVIEW",
            task_id=202,
            out_dir=out_dir,
            on_cell=_mint(202, "MK-2"),
        )
    assert excinfo2.value is runtime_error
    assert type(excinfo2.value) is CellRuntimeError
    assert raised_in_package(excinfo2.value)

    # 3) The exhausted mode: `package()` refuses, `push_unpackaged_work`
    # raises, and that raise stays unmarked.
    blocker = Finding(
        lens="correctness",
        severity="blocker",
        file="a.py",
        line=1,
        claim="broken",
        anchored=True,
    )

    def _package_refuses(*a, **k):
        return package_phase.PackageResult(state="EXHAUSTED", note="conflicts")

    push_error = CellRuntimeError("the registry could not be reached")

    def _push_raises(*a, **k):
        raise push_error

    monkeypatch.setattr(package_phase, "package", _package_refuses)
    monkeypatch.setattr(package_phase, "push_unpackaged_work", _push_raises)
    with pytest.raises(CellRuntimeError) as excinfo3:
        _drive(
            tmp_path,
            monkeypatch,
            spec_id="MK-3",
            state="EXHAUSTED",
            task_id=203,
            out_dir=out_dir,
            reviews=[LensReview(lens="correctness", findings=[blocker])],
            rebut_result=None,
        )
    assert excinfo3.value is push_error
    assert not raised_in_package(excinfo3.value)

    # 3b) The exhausted mode: `package()` itself raises a `CellRuntimeError`,
    # caught by `except BaseException`, and that raise stays unmarked too.
    exhausted_runtime_error = CellRuntimeError("the registry could not be reached")

    def _package_raises_runtime_error_exhausted(*a, **k):
        raise exhausted_runtime_error

    monkeypatch.setattr(
        package_phase, "package", _package_raises_runtime_error_exhausted
    )
    with pytest.raises(CellRuntimeError) as excinfo3b:
        _drive(
            tmp_path,
            monkeypatch,
            spec_id="MK-6",
            state="EXHAUSTED",
            task_id=2031,
            out_dir=out_dir,
            reviews=[LensReview(lens="correctness", findings=[blocker])],
            rebut_result=None,
        )
    assert excinfo3b.value is exhausted_runtime_error
    assert not raised_in_package(excinfo3b.value)

    # 4) `run_one_cell` itself raises, before any PACKAGE call.
    run_one_cell_error = CellRuntimeError("seeding the worktree failed")

    def _run_one_cell_raises(*a, **k):
        raise run_one_cell_error

    monkeypatch.setattr(task_module, "run_one_cell", _run_one_cell_raises)
    with pytest.raises(CellRuntimeError) as excinfo4:
        task_module.run_task(
            _one_spec("MK-4"),
            "s" * 40,
            ceilings=_ceilings(),
            base=_pinned(tmp_path),
            repo_id=1,
            repo=tmp_path / "target-repo",
            ledger=Ledger(tmp_path / "MK-4.db"),
            out_dir=out_dir,
            token=None,
        )
    assert excinfo4.value is run_one_cell_error
    assert not raised_in_package(excinfo4.value)

    # 5) A `GATE_ERROR` cell's own `push_unpackaged_work` raise still
    # escapes unmarked. The write after it is guarded now (`SA-0423`).
    push_error = CellRuntimeError("the registry could not be reached")

    def _push_raises_gate_error(*a, **k):
        raise push_error

    monkeypatch.setattr(package_phase, "push_unpackaged_work", _push_raises_gate_error)
    with pytest.raises(CellRuntimeError) as excinfo5:
        _drive(
            tmp_path,
            monkeypatch,
            spec_id="MK-5",
            state="GATE_ERROR",
            task_id=205,
            out_dir=out_dir,
        )
    assert excinfo5.value is push_error
    assert not raised_in_package(excinfo5.value)

    # 6) A fresh exception of either type, never raised, is unmarked too.
    assert not raised_in_package(package_phase.PackageError("fresh"))
    assert not raised_in_package(CellRuntimeError("fresh"))

    # `mark_raised_in_package` is the only writer: a fresh instance stays
    # unmarked until it is handed to it.
    fresh = RuntimeError("fresh")
    assert not raised_in_package(fresh)
    mark_raised_in_package(fresh)
    assert raised_in_package(fresh)


def test_a_failed_end_row_write_is_said_and_run_task_still_returns(
    tmp_path, monkeypatch, capsys
):
    """An `Exception` raised while `run_task` writes either of its own
    end-of-task queue lines is printed and never leaves `run_task`
    (`SA-0423`). It returns its outcome exactly as it does when the write
    lands, so `saffron cell`'s exit code still reads from the outcome's own
    state. This covers a raise out of `append_queue_line` and one out of
    `accept_rate_header`. Both reach the line for a task PACKAGE never ran
    and the `EXHAUSTED` line. A `KeyboardInterrupt` still leaves `run_task`
    from either line."""
    from saffron.cell.runtime import CellRuntimeError
    from saffron.cli import CELL_EXIT
    from saffron.report import index as index_report

    class _Unlisted(Exception):
        pass

    out_dir = tmp_path / "out"
    real_append = index_report.append_queue_line
    real_header = index_report.accept_rate_header
    next_task_id = [2000]

    def _raiser(exc):
        def _raise(*_a, **_k):
            raise exc

        return _raise

    def _reset_write() -> None:
        monkeypatch.setattr(index_report, "append_queue_line", real_append)
        monkeypatch.setattr(index_report, "accept_rate_header", real_header)

    blocker = Finding(
        lens="correctness",
        severity="blocker",
        file="a.py",
        line=1,
        claim="broken",
        anchored=True,
    )

    def _run_case(
        *, spec_id: str, state: str, where: str, exc: Exception, exhausted: bool
    ) -> CellOutcome:
        _reset_write()
        if where == "append_queue_line":
            monkeypatch.setattr(index_report, "append_queue_line", _raiser(exc))
        else:
            monkeypatch.setattr(index_report, "accept_rate_header", _raiser(exc))
        if exhausted:
            monkeypatch.setattr(
                package_phase,
                "package",
                lambda _outcome, **kwargs: package_phase.PackageResult(
                    state="EXHAUSTED", note="conflicts with main"
                ),
            )
            _push(monkeypatch, package_phase.PushResult(pushed=True, note="pushed"))
        else:
            _push(monkeypatch, package_phase.PushResult(pushed=False, note=_NO_COMMITS))
        capsys.readouterr()
        next_task_id[0] += 1
        if exhausted:
            result = _drive(
                tmp_path,
                monkeypatch,
                spec_id=spec_id,
                state=state,
                task_id=next_task_id[0],
                out_dir=out_dir,
                reviews=[LensReview(lens="correctness", findings=[blocker])],
                rebut_result=None,
            )
        else:
            result = _drive(
                tmp_path,
                monkeypatch,
                spec_id=spec_id,
                state=state,
                task_id=next_task_id[0],
                out_dir=out_dir,
            )
        out = capsys.readouterr().out
        guard_line = f"{spec_id}: the {state} row could not be written: {exc}"
        status_marker = f"{spec_id:<10} {state}"
        assert guard_line in out, out
        assert status_marker in out, out
        assert out.index(guard_line) < out.rindex(status_marker), out
        _reset_write()
        return result

    # Five on a `NOT_IMPLEMENTED` task, the line for a task PACKAGE never ran.
    for exc, where in [
        (OSError("disk fell over"), "append_queue_line"),
        (ValueError("bad value"), "append_queue_line"),
        (CellRuntimeError("the queue store is locked"), "append_queue_line"),
        (_Unlisted("an exception nobody declared"), "append_queue_line"),
        (sqlite3.OperationalError("database is locked"), "accept_rate_header"),
    ]:
        result = _run_case(
            spec_id="NI-1",
            state="NOT_IMPLEMENTED",
            where=where,
            exc=exc,
            exhausted=False,
        )
        assert CELL_EXIT.get(result.state, 1) == 1

    # Five on an `EXHAUSTED` task whose PACKAGE refused.
    for exc, where in [
        (OSError("disk fell over"), "append_queue_line"),
        (ValueError("bad value"), "append_queue_line"),
        (_Unlisted("an exception nobody declared"), "append_queue_line"),
        (sqlite3.OperationalError("database is locked"), "accept_rate_header"),
        (RuntimeError("the header broke"), "accept_rate_header"),
    ]:
        result = _run_case(
            spec_id="EX-1", state="EXHAUSTED", where=where, exc=exc, exhausted=True
        )
        assert CELL_EXIT.get(result.state, 1) == 1

    # One on a `GATE_ERROR` task.
    result = _run_case(
        spec_id="GE-1",
        state="GATE_ERROR",
        where="append_queue_line",
        exc=OSError("disk fell over"),
        exhausted=False,
    )
    assert CELL_EXIT.get(result.state, 1) == 2

    # A `KeyboardInterrupt` subclass from `append_queue_line` still leaves
    # `run_task`, once on each line.
    class _Stop(KeyboardInterrupt):
        pass

    for spec_id, state, exhausted in [
        ("KI-1", "NOT_IMPLEMENTED", False),
        ("KI-2", "EXHAUSTED", True),
    ]:
        _reset_write()
        interrupt = _Stop("operator pressed Ctrl-C")
        monkeypatch.setattr(index_report, "append_queue_line", _raiser(interrupt))
        if exhausted:
            monkeypatch.setattr(
                package_phase,
                "package",
                lambda _outcome, **kwargs: package_phase.PackageResult(
                    state="EXHAUSTED", note="conflicts with main"
                ),
            )
            _push(monkeypatch, package_phase.PushResult(pushed=True, note="pushed"))
        else:
            _push(monkeypatch, package_phase.PushResult(pushed=False, note=_NO_COMMITS))
        next_task_id[0] += 1
        with pytest.raises(_Stop) as excinfo:
            if exhausted:
                _drive(
                    tmp_path,
                    monkeypatch,
                    spec_id=spec_id,
                    state=state,
                    task_id=next_task_id[0],
                    out_dir=out_dir,
                    reviews=[LensReview(lens="correctness", findings=[blocker])],
                    rebut_result=None,
                )
            else:
                _drive(
                    tmp_path,
                    monkeypatch,
                    spec_id=spec_id,
                    state=state,
                    task_id=next_task_id[0],
                    out_dir=out_dir,
                )
        assert excinfo.value is interrupt
    _reset_write()


def test_a_task_bound_for_package_reads_its_state_only_once_package_ends(
    tmp_path, monkeypatch
):
    """b-dce9a4: `run_task` settles a `READY_FOR_REVIEW` row only once
    PACKAGE ends, whichever way it ends. An `EXHAUSTED` row is the cell's
    own last write, and PACKAGE never revises it, whether it returns or
    raises. Every `READY_FOR_REVIEW` case rolls the task's spend up from its
    closed attempts. PACKAGE sees the row as the cell left it."""
    from saffron.task import Handoff

    blocker = Finding(
        lens="correctness",
        severity="blocker",
        file="a.py",
        line=1,
        claim="broken",
        anchored=True,
    )

    # name, spec_id, seed state, exhausted, a return value or a raised
    # one (one of the last two always `None`), the row's final state.
    cases: list[
        tuple[
            str,
            str,
            str,
            bool,
            package_phase.PackageResult | None,
            BaseException | None,
            str,
        ]
    ] = [
        (
            "returns",
            "TE-1",
            "REVIEWING",
            False,
            package_phase.PackageResult(
                state="READY_FOR_REVIEW",
                pr_url="https://x/pull/1",
                pushed_sha="c" * 40,
                branch="saffron/TE-1",
            ),
            None,
            "READY_FOR_REVIEW",
        ),
        (
            "merge-failed",
            "TE-2",
            "REVIEWING",
            False,
            package_phase.PackageResult(state="MERGE_FAILED", branch="saffron/TE-2"),
            None,
            "MERGE_FAILED",
        ),
        (
            "package-error",
            "TE-3",
            "REVIEWING",
            False,
            None,
            package_phase.PackageError("gh is unavailable"),
            "READY_FOR_REVIEW",
        ),
        (
            "keyboard-interrupt",
            "TE-4",
            "REVIEWING",
            False,
            None,
            KeyboardInterrupt(),
            "READY_FOR_REVIEW",
        ),
        (
            "exhausted-returns",
            "TE-5",
            "EXHAUSTED",
            True,
            package_phase.PackageResult(state="EXHAUSTED", note="refused"),
            None,
            "EXHAUSTED",
        ),
        (
            "exhausted-package-error",
            "TE-6",
            "EXHAUSTED",
            True,
            None,
            package_phase.PackageError("gh is unavailable"),
            "EXHAUSTED",
        ),
        (
            "exhausted-runtime-error",
            "TE-7",
            "EXHAUSTED",
            True,
            None,
            RuntimeError("boom"),
            "EXHAUSTED",
        ),
    ]

    for name, spec_id, seed_state, exhausted, result, exc, final_state in cases:
        ledger = Ledger(tmp_path / f"{name}.db")
        repo_id = ledger.upsert_repo("r", f"o-{name}", "/m.git", None)
        run_id = ledger.create_run(repo_id, "a" * 40)
        task_id = ledger.create_task(
            run_id, spec_id, "a" * 64, branch=f"saffron/{spec_id}"
        )
        ledger.set_task_state(task_id, seed_state)
        for cost in (1.0, 2.0):
            attempt_id = ledger.open_attempt(task_id, phase="REVIEW")
            ledger.close_attempt(
                attempt_id,
                session_id="s",
                subtype="success",
                terminal_reason="completed",
                num_turns=1,
                cost_usd_est=cost,
            )

        outcome = CellOutcome(
            state="EXHAUSTED" if exhausted else "READY_FOR_REVIEW",
            task_id=task_id,
            run_id=run_id,
            task_dir=tmp_path / "out" / spec_id,
            spent_usd=3.0,
            attempts=2,
            reviews=[LensReview(lens="correctness", findings=[blocker])]
            if exhausted
            else [],
            rebut_result=None,
        )
        monkeypatch.setattr(
            task_module, "run_one_cell", lambda *a, outcome=outcome, **k: outcome
        )

        seen: list[str] = []

        def _package(
            _outcome, *, ledger, spec, repo, result=result, exc=exc, seen=seen, **kwargs
        ):
            (now,) = [r for r in ledger.queue_lines() if r["spec_id"] == spec.id]
            seen.append(now["state"])
            if exc is not None:
                raise exc
            assert result is not None
            ledger.set_task_package(
                _outcome.task_id,
                result.state,
                result.branch,
                result.pushed_sha,
                result.pr_url,
                added=result.added,
                removed=result.removed,
            )
            return result

        monkeypatch.setattr(package_phase, "package", _package)
        monkeypatch.setattr(
            package_phase,
            "push_unpackaged_work",
            lambda *a, **k: package_phase.PushResult(pushed=False, note="unused"),
        )

        run_kwargs: dict = dict(
            ceilings=_ceilings(),
            base=_pinned(tmp_path),
            repo_id=repo_id,
            repo=tmp_path / "target-repo",
            ledger=ledger,
            out_dir=tmp_path / "out",
            token=None,
            handoff=Handoff(stacked_on=None, target_branch=None),
        )
        spec = _one_spec(spec_id)

        # `EXHAUSTED` absorbs its own `PackageError`. A `RuntimeError` reaches
        # the `BaseException` handler, which re-raises it.
        propagates = exc is not None and not (
            exhausted and isinstance(exc, package_phase.PackageError)
        )
        if propagates:
            with pytest.raises(BaseException) as excinfo:
                task_module.run_task(spec, "s" * 40, **run_kwargs)
            assert excinfo.value is exc
        else:
            task_module.run_task(spec, "s" * 40, **run_kwargs)

        (row,) = [r for r in ledger.queue_lines() if r["spec_id"] == spec_id]
        assert row["state"] == final_state
        assert seen == [seed_state]
        if not exhausted:
            assert row["spent_usd_est"] == pytest.approx(3.0)
        ledger.close()


# --- SA-0266: `ready_task` rebuilds a raised PACKAGE's outcome ---------

_RT_TEXT = (
    "---\nid: RT-1\ntitle: Ready\ntype: feature\ntouches: ['src/**']\n---\nbody\n"
)


def _rt_ledger(tmp_path: Path, name: str = "ready.db") -> tuple[Ledger, int]:
    ledger = Ledger(tmp_path / name)
    repo_id = ledger.upsert_repo(
        "r", "https://github.com/o/r.git", str(tmp_path / "m.git"), None
    )
    return ledger, repo_id


def _rt_task(
    ledger: Ledger,
    repo_id: int,
    *,
    spec_id: str,
    spec_sha: str,
    base_sha: str = "a" * 40,
) -> int:
    run_id = ledger.create_run(repo_id, base_sha=base_sha)
    return ledger.create_task(
        run_id, spec_id=spec_id, spec_sha=spec_sha, branch=f"saffron/{spec_id}"
    )


def _rt_attempt(
    ledger: Ledger,
    task_id: int,
    *,
    phase: str,
    cost: float,
    earned_risk: str | None = None,
    with_gate: bool = False,
) -> int:
    attempt_id = ledger.open_attempt(task_id, phase=phase)
    ledger.close_attempt(
        attempt_id,
        session_id=None,
        subtype="success",
        terminal_reason=None,
        num_turns=1,
        cost_usd_est=cost,
    )
    if with_gate:
        ledger.record_gate_result(
            GateResult(gate="tests", status="pass", tool="pytest 1"),
            attempt_id=attempt_id,
            baseline=[],
            earned_risk=earned_risk,
        )
    return attempt_id


def _rt_backdate(ledger: Ledger, attempt_ids: Sequence[int], started_at: str) -> None:
    for attempt_id in attempt_ids:
        ledger._db.execute(
            "UPDATE attempts SET started_at = ? WHERE attempt_id = ?",
            (started_at, attempt_id),
        )
    ledger._db.commit()


def _rt_write_patch(
    task_dir: Path, *, base_sha: str, tree_base: str, head_sha: str
) -> None:
    task_dir.mkdir(parents=True, exist_ok=True)
    (task_dir / "patch.diff").write_text("diff --git a/x b/x\n")
    (task_dir / "patch.json").write_text(
        json.dumps(
            {
                "base_sha": base_sha,
                "tree_base": tree_base,
                "head_sha": head_sha,
                "files": ["x"],
            }
        )
    )


def _rt_tasks_snapshot(ledger: Ledger) -> list[tuple]:
    """Every row of `tasks`, sorted, so a refusal can show it wrote nothing."""
    return sorted(
        tuple(row) for row in ledger._db.execute("SELECT * FROM tasks").fetchall()
    )


def _rt_set_mtime(path: Path, when: float) -> None:
    os.utime(path, (when, when))


def _rt_seed_records(task_dir: Path, *, when: float | None = None) -> None:
    """`baseline.json` and an empty `findings.json`. Every required file's
    mtime is pinned to `when`, the current time by default, so none reads
    as stale against the others."""
    when = time.time() if when is None else when
    baseline_path = task_dir / "baseline.json"
    baseline_path.write_text("{}")
    findings_path = task_dir / "findings.json"
    findings_path.write_text("[]")
    for path in (
        baseline_path,
        task_dir / "patch.diff",
        task_dir / "patch.json",
        findings_path,
    ):
        _rt_set_mtime(path, when)


def test_ready_task_rebuilds_every_field_package_reads_from_the_cells_record(
    tmp_path, monkeypatch
):
    """Every field `package()` reads off a live `CellOutcome` comes back the
    same from the ledger and the task directory alone. A dead cell's own
    turns and a spec session's spend are both excluded."""
    ledger, repo_id = _rt_ledger(tmp_path)
    spec_sha = hashlib.sha256(_RT_TEXT.encode()).hexdigest()
    task_id = _rt_task(ledger, repo_id, spec_id="RT-1", spec_sha=spec_sha)
    ledger.record_spec_text(
        task_id,
        origin="revision",
        spec_id="RT-1",
        path=".saffron/specs/RT-1.md",
        text=_RT_TEXT,
    )

    # An earlier, dead cell's own turns, backdated below once the plan
    # turn's own second is known.
    dead_impl = _rt_attempt(
        ledger, task_id, phase="IMPLEMENTING", cost=8.0, with_gate=True
    )
    dead_repair = _rt_attempt(
        ledger, task_id, phase="REPAIRING", cost=16.0, with_gate=True
    )
    dead_review = _rt_attempt(ledger, task_id, phase="REVIEWING", cost=32.0)
    dead_spec_review = _rt_attempt(ledger, task_id, phase="SPEC_REVIEW", cost=64.0)

    # The current cell's own plan turn, with no suite.
    plan = _rt_attempt(ledger, task_id, phase="IMPLEMENTING", cost=1.0)
    plan_started = next(
        a["started_at"] for a in ledger.attempts(task_id) if a["attempt_id"] == plan
    )
    plan_dt = datetime.strptime(plan_started, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
    dead_at = (plan_dt - timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M:%S")
    _rt_backdate(
        ledger, [dead_impl, dead_repair, dead_review, dead_spec_review], dead_at
    )

    _rt_attempt(
        ledger,
        task_id,
        phase="IMPLEMENTING",
        cost=2.0,
        earned_risk="standard",
        with_gate=True,
    )
    _rt_attempt(
        ledger,
        task_id,
        phase="REPAIRING",
        cost=0.5,
        earned_risk="standard",
        with_gate=True,
    )
    _rt_attempt(ledger, task_id, phase="REVIEWING", cost=0.25)
    # The rebuttal's re-run stamps `earned_risk` too, and as the newest it wins.
    _rt_attempt(
        ledger,
        task_id,
        phase="REBUTTING",
        cost=0.125,
        earned_risk="elevated",
        with_gate=True,
    )
    _rt_attempt(ledger, task_id, phase="SPEC_WRITING", cost=4.0)

    ledger.set_task_state(task_id, "READY_FOR_REVIEW")

    out_dir = tmp_path / "out"
    task_dir = out_dir / "RT-1"
    _rt_write_patch(task_dir, base_sha="a" * 40, tree_base="a" * 40, head_sha="c" * 40)

    plan_epoch = plan_dt.timestamp()
    baseline_path = task_dir / "baseline.json"
    baseline_path.write_text("{}")
    _rt_set_mtime(baseline_path, plan_epoch + 0.5)
    for name in ("patch.diff", "patch.json"):
        _rt_set_mtime(task_dir / name, plan_epoch + 1.0)

    finding = Finding(
        lens="correctness",
        severity="note",
        file="src/x.py",
        line=1,
        claim="ok",
        anchored=True,
    )
    review_ok = LensReview(
        lens="correctness", findings=[finding], cost_usd=0.0, error=None
    )
    review_err = LensReview(
        lens="adequacy", findings=[], cost_usd=0.0, error="the turn failed"
    )
    findings_path = task_dir / "findings.json"
    findings_path.write_text(json.dumps([review_ok.as_dict(), review_err.as_dict()]))
    _rt_set_mtime(findings_path, plan_epoch + 1.0)

    rebuttal_turn = RebuttalTurn(
        rebuttals=[Rebuttal(finding=1, action="fixed", argument="done")]
    )
    verdict = Verdict(finding=1, verdict="confirmed", reason="ok")
    lens_verdicts = LensVerdicts(lens="correctness", verdicts=[verdict], cost_usd=0.0)
    rebut_result = RebutResult(
        state="EXHAUSTED",
        why="still red",
        rebuttal=rebuttal_turn,
        verdicts=[lens_verdicts],
        moved=True,
        cost_usd=0.3,
    )
    rebuttal_path = task_dir / "rebuttal.json"
    rebuttal_path.write_text(json.dumps(rebut_result.as_dict(blockers=[])))
    _rt_set_mtime(rebuttal_path, plan_epoch + 1.0)

    wrong_versions_payload = [{"id": 1, "survived": False}]
    wrong_versions_path = task_dir / "wrong-versions.json"
    wrong_versions_path.write_text(json.dumps(wrong_versions_payload))
    _rt_set_mtime(wrong_versions_path, plan_epoch + 1.0)

    notes_path = task_dir / "notes.json"
    notes_path.write_text(
        json.dumps({"raw": "watch the forbidden list", "sha256": "x"})
    )
    _rt_set_mtime(notes_path, plan_epoch + 1.0)

    mirror_path = tmp_path / "mirror-unused.git"
    monkeypatch.setenv("TZ", "JST-9")
    time.tzset()
    try:
        result = task_module.ready_task(
            "RT-1",
            repo=tmp_path / "target-repo",
            repo_id=repo_id,
            ledger=ledger,
            out_dir=out_dir,
            mirror_path=mirror_path,
        )
    finally:
        monkeypatch.delenv("TZ", raising=False)
        time.tzset()

    assert isinstance(result, task_module.ReadyTask)
    outcome = result.outcome
    assert outcome.task_id == task_id
    assert outcome.task_dir == task_dir
    assert outcome.cell_head_sha == "c" * 40
    assert outcome.new_failures == []
    assert outcome.reviews == [review_ok, review_err]
    assert outcome.rebut_result == rebut_result
    assert outcome.wrong_versions == wrong_versions_payload
    assert outcome.notes == "watch the forbidden list"
    assert outcome.spent_usd == pytest.approx(3.875)
    assert outcome.attempts == 2
    assert outcome.effective_risk == "elevated"
    assert result.parent_branch is None
    assert result.spec.id == "RT-1"
    assert not mirror_path.exists()
    ledger.close()


def _rt_ready_with_exempt(
    ledger: Ledger,
    repo_id: int,
    *,
    spec_id: str,
    out_root: Path,
    tree_base: str = "a" * 40,
    base_sha: str = "a" * 40,
) -> tuple[Path, Path]:
    """A `READY_FOR_REVIEW` task of `spec_id`, with a patch and a baseline
    already seeded, ready for the caller to drop its own
    `revert-exempt.json` beside them."""
    spec_sha = hashlib.sha256(_RT_TEXT.encode()).hexdigest()
    task_id = _rt_task(
        ledger, repo_id, spec_id=spec_id, spec_sha=spec_sha, base_sha=base_sha
    )
    ledger.record_spec_text(
        task_id,
        origin="revision",
        spec_id=spec_id,
        path=".saffron/specs/RT.md",
        text=_RT_TEXT,
    )
    ledger.set_task_state(task_id, "READY_FOR_REVIEW")
    out_dir = out_root / f"out-{spec_id}"
    task_dir = out_dir / spec_id
    _rt_write_patch(task_dir, base_sha=base_sha, tree_base=tree_base, head_sha="c" * 40)
    _rt_seed_records(task_dir)
    return out_dir, task_dir


def test_a_rebuilt_outcome_counts_the_unread_and_unanswered_blockers_its_record_holds(
    tmp_path, monkeypatch
):
    """Item 42: `ready_task` sets `unread` and `unanswered` on the outcome
    it rebuilds, from the rebuilt `rebut_result` over `anchored_blockers`
    of the rebuilt reviews. A host-filed survivor counts, and a concern and
    an unanchored blocker do not. The witness rebuilds an unread turn, then
    a readable turn that answers the first blocker, from the same task
    directory."""
    from saffron.phases import review

    ledger, repo_id = _rt_ledger(tmp_path)
    out_dir, task_dir = _rt_ready_with_exempt(
        ledger, repo_id, spec_id="RT-1", out_root=tmp_path
    )
    baseline_mtime = (task_dir / "baseline.json").stat().st_mtime

    # `anchored_blockers` numbers these 1, 2, 3: the survivor, then the
    # two anchored blockers. The concern and unanchored blocker get none.
    survivor = Finding(
        lens="correctness",
        severity="blocker",
        file="x",
        line=1,
        claim=f"{review.HOST_FILED}already covered",
        anchored=False,
    )
    blocker1 = Finding(
        lens="correctness",
        severity="blocker",
        file="x",
        line=1,
        claim="first",
        anchored=True,
    )
    blocker2 = Finding(
        lens="correctness",
        severity="blocker",
        file="x",
        line=1,
        claim="second",
        anchored=True,
    )
    concern = Finding(
        lens="correctness",
        severity="concern",
        file="x",
        line=1,
        claim="a concern",
        anchored=True,
    )
    unanchored = Finding(
        lens="correctness",
        severity="blocker",
        file="x",
        line=1,
        claim="dropped",
        anchored=False,
    )
    review_one = LensReview(
        lens="correctness",
        findings=[survivor, blocker1, blocker2, concern, unanchored],
        cost_usd=0.0,
        error=None,
    )
    findings_path = task_dir / "findings.json"
    findings_path.write_text(json.dumps([review_one.as_dict()]))
    _rt_set_mtime(findings_path, baseline_mtime + 1.0)

    rebuttal_path = task_dir / "rebuttal.json"
    unread = RebutResult(
        state="REBUTTAL_UNJUDGED",
        why="unread",
        rebuttal=RebuttalTurn(error="boom"),
        verdicts=[],
        moved=False,
        cost_usd=0.1,
    )
    rebuttal_path.write_text(json.dumps(unread.as_dict(blockers=[])))
    _rt_set_mtime(rebuttal_path, baseline_mtime + 1.0)

    result = task_module.ready_task(
        "RT-1",
        repo=tmp_path / "target-repo",
        repo_id=repo_id,
        ledger=ledger,
        out_dir=out_dir,
        mirror_path=tmp_path / "mirror.git",
    )
    assert isinstance(result, task_module.ReadyTask)
    assert (result.outcome.unread, result.outcome.unanswered) == (3, 0)

    readable = RebutResult(
        state="READY_FOR_REVIEW",
        why="argued",
        rebuttal=RebuttalTurn(
            rebuttals=[Rebuttal(finding=1, action="argued", argument="ok")]
        ),
        verdicts=[
            LensVerdicts(
                lens="correctness",
                verdicts=[Verdict(finding=1, verdict="withdrawn", reason="r")],
                cost_usd=0.0,
            )
        ],
        moved=True,
        cost_usd=0.1,
    )
    rebuttal_path.write_text(json.dumps(readable.as_dict(blockers=[])))
    _rt_set_mtime(rebuttal_path, baseline_mtime + 2.0)

    result2 = task_module.ready_task(
        "RT-1",
        repo=tmp_path / "target-repo",
        repo_id=repo_id,
        ledger=ledger,
        out_dir=out_dir,
        mirror_path=tmp_path / "mirror2.git",
    )
    assert isinstance(result2, task_module.ReadyTask)
    assert (result2.outcome.unread, result2.outcome.unanswered) == (0, 2)
    ledger.close()


def test_a_rebuilt_outcome_carries_the_exemption_its_task_directory_holds(
    tmp_path, monkeypatch
):
    """The outcome `ready_task` rebuilds carries `read_revert_exempt`'s own
    answer for the task directory: `[]` with no file, a current file's own
    list, and `[]` again for a file older than `baseline.json`.

    Replacing the reader shows the call reaches it through
    `package_phase`, over the task directory and not `out_dir`."""
    ledger, repo_id = _rt_ledger(tmp_path)

    # No exemption file at all.
    out_dir_none, task_dir_none = _rt_ready_with_exempt(
        ledger, repo_id, spec_id="RT-NONE", out_root=tmp_path
    )
    result_none = task_module.ready_task(
        "RT-NONE",
        repo=tmp_path / "target-repo",
        repo_id=repo_id,
        ledger=ledger,
        out_dir=out_dir_none,
        mirror_path=tmp_path / "mirror-none.git",
    )
    assert isinstance(result_none, task_module.ReadyTask)
    assert result_none.outcome.revert_exempt == []

    # A current file, unsorted and repeating a name.
    out_dir_cur, task_dir_cur = _rt_ready_with_exempt(
        ledger, repo_id, spec_id="RT-CUR", out_root=tmp_path
    )
    current = [
        "t/test_b.py::test_two",
        "t/test_a.py::test_one",
        "t/test_a.py::test_one",
    ]
    exempt_cur = task_dir_cur / "revert-exempt.json"
    exempt_cur.write_text(json.dumps(current))
    baseline_mtime = (task_dir_cur / "baseline.json").stat().st_mtime
    _rt_set_mtime(exempt_cur, baseline_mtime + 1.0)
    result_cur = task_module.ready_task(
        "RT-CUR",
        repo=tmp_path / "target-repo",
        repo_id=repo_id,
        ledger=ledger,
        out_dir=out_dir_cur,
        mirror_path=tmp_path / "mirror-cur.git",
    )
    assert isinstance(result_cur, task_module.ReadyTask)
    assert result_cur.outcome.revert_exempt == current

    # A file older than baseline.json: another cell's, read as no exemption.
    out_dir_stale, task_dir_stale = _rt_ready_with_exempt(
        ledger, repo_id, spec_id="RT-STALE", out_root=tmp_path
    )
    exempt_stale = task_dir_stale / "revert-exempt.json"
    exempt_stale.write_text(json.dumps(["t/test_c.py::test_three"]))
    baseline_mtime = (task_dir_stale / "baseline.json").stat().st_mtime
    _rt_set_mtime(exempt_stale, baseline_mtime - 1.0)
    result_stale = task_module.ready_task(
        "RT-STALE",
        repo=tmp_path / "target-repo",
        repo_id=repo_id,
        ledger=ledger,
        out_dir=out_dir_stale,
        mirror_path=tmp_path / "mirror-stale.git",
    )
    assert isinstance(result_stale, task_module.ReadyTask)
    assert result_stale.outcome.revert_exempt == []

    # Replacing the reader has its own answer reach the rebuilt outcome,
    # called with the task directory itself, never `out_dir`.
    out_dir_repl, task_dir_repl = _rt_ready_with_exempt(
        ledger, repo_id, spec_id="RT-REPL", out_root=tmp_path
    )
    calls: list[Path] = []

    def _fake_reader(given: Path) -> list[str]:
        calls.append(given)
        return ["replaced::node"]

    monkeypatch.setattr(package_phase, "read_revert_exempt", _fake_reader)
    result_repl = task_module.ready_task(
        "RT-REPL",
        repo=tmp_path / "target-repo",
        repo_id=repo_id,
        ledger=ledger,
        out_dir=out_dir_repl,
        mirror_path=tmp_path / "mirror-repl.git",
    )
    assert isinstance(result_repl, task_module.ReadyTask)
    assert result_repl.outcome.revert_exempt == ["replaced::node"]
    assert calls == [task_dir_repl]
    ledger.close()


def test_a_rebuilt_outcome_refuses_an_exemption_it_cannot_read(tmp_path, monkeypatch):
    """`ready_task` turns `RevertExemptUnreadable` into a `Refused` whose
    reason carries the exception's own text and so names the file. That
    covers invalid JSON, the wrong JSON shape, and a directory at the path.

    On a task whose `tree_base` differs from its `base_sha` and that no
    task pushed, the refusal reaches the reader before the fallback.
    Otherwise it would fetch from the mirror, which stays untouched.

    A host failure reading the file is no refusal: it escapes through
    `ready_task` as the identical object raised."""
    ledger, repo_id = _rt_ledger(tmp_path)

    def _damage(spec_id: str, payload: str | None, *, as_dir: bool = False) -> Path:
        out_dir, task_dir = _rt_ready_with_exempt(
            ledger, repo_id, spec_id=spec_id, out_root=tmp_path
        )
        exempt_path = task_dir / "revert-exempt.json"
        if as_dir:
            exempt_path.mkdir()
        else:
            assert payload is not None
            exempt_path.write_text(payload)
        baseline_mtime = (task_dir / "baseline.json").stat().st_mtime
        _rt_set_mtime(exempt_path, baseline_mtime + 1.0)
        return out_dir

    for spec_id, payload, as_dir in (
        ("RT-A", "not json", False),
        ("RT-B", "{}", False),
        ("RT-C", json.dumps(["t.py::a", 3]), False),
        ("RT-D", None, True),
    ):
        out_dir = _damage(spec_id, payload, as_dir=as_dir)
        with pytest.raises(package_phase.RevertExemptUnreadable) as info:
            package_phase.read_revert_exempt(out_dir / spec_id)
        expected_reason = str(info.value)
        result = task_module.ready_task(
            spec_id,
            repo=tmp_path / "target-repo",
            repo_id=repo_id,
            ledger=ledger,
            out_dir=out_dir,
            mirror_path=tmp_path / f"mirror-{spec_id}.git",
        )
        assert isinstance(result, task_module.Refused)
        # Equal, not a path substring: a fixed sentence naming only the
        # file would pass a looser check but fails this one.
        assert result.reason == expected_reason

    # Stacked, with no task holding `tree_base` as its own `pushed_sha`.
    # The refusal comes before the fallback, so the mirror stays untouched.
    checkout, shas = _rt_parent_chain(tmp_path)
    out_dir, task_dir = _rt_ready_with_exempt(
        ledger, repo_id, spec_id="RT-E", out_root=tmp_path, tree_base=shas["P"]
    )
    exempt_path = task_dir / "revert-exempt.json"
    exempt_path.write_text("not json")
    baseline_mtime = (task_dir / "baseline.json").stat().st_mtime
    _rt_set_mtime(exempt_path, baseline_mtime + 1.0)
    with pytest.raises(package_phase.RevertExemptUnreadable) as info:
        package_phase.read_revert_exempt(task_dir)
    expected_reason = str(info.value)
    mirror_path = tmp_path / "mirror-E.git"
    result = task_module.ready_task(
        "RT-E",
        repo=checkout,
        repo_id=repo_id,
        ledger=ledger,
        out_dir=out_dir,
        mirror_path=mirror_path,
    )
    assert not mirror_path.exists()
    assert isinstance(result, task_module.Refused)
    assert result.reason == expected_reason

    # A host failure is no refusal.
    out_dir, _ = _rt_ready_with_exempt(
        ledger, repo_id, spec_id="RT-F", out_root=tmp_path
    )

    # A replaced reader's own text is the reason, unrebuilt.
    def _own_text(_task_dir: Path) -> list[str]:
        raise package_phase.RevertExemptUnreadable("the reader's own text")

    monkeypatch.setattr(package_phase, "read_revert_exempt", _own_text)
    result = task_module.ready_task(
        "RT-F",
        repo=tmp_path / "target-repo",
        repo_id=repo_id,
        ledger=ledger,
        out_dir=out_dir,
        mirror_path=tmp_path / "mirror-F.git",
    )
    assert isinstance(result, task_module.Refused)
    assert result.reason == "the reader's own text"

    for fault in (PermissionError("denied"), OSError(errno.EIO, "io error")):

        def _raising(_task_dir: Path, fault=fault) -> list[str]:
            raise fault

        monkeypatch.setattr(package_phase, "read_revert_exempt", _raising)
        with pytest.raises(type(fault)) as info:
            task_module.ready_task(
                "RT-F",
                repo=tmp_path / "target-repo",
                repo_id=repo_id,
                ledger=ledger,
                out_dir=out_dir,
                mirror_path=tmp_path / "mirror-F.git",
            )
        assert info.value is fault
    ledger.close()


def test_ready_task_stacks_on_the_branch_of_the_task_that_pushed_its_tree_base(
    tmp_path,
):
    """A patch stacks on the branch of whichever task pushed its
    `tree_base`. Among every task that pushed it, the newest wins, read
    off that exact task rather than the newest task of its own spec. A
    newer, unrelated push of another spec is ignored. `effective_risk`
    falls back to the spec's own `risk` when no attempt carries an
    `earned_risk`."""
    ledger, repo_id = _rt_ledger(tmp_path)
    tree_base = "b" * 40

    # An older task of a different spec that also pushed `tree_base`: the
    # match must be the *newest* of every task that pushed it, not this one.
    older_match_id = _rt_task(ledger, repo_id, spec_id="RT-5", spec_sha="o" * 64)
    ledger.set_task_package(
        older_match_id, "READY_FOR_REVIEW", "saffron/RT-5-old", tree_base, ""
    )

    parent_id = _rt_task(ledger, repo_id, spec_id="RT-2", spec_sha="p" * 64)
    ledger.set_task_package(
        parent_id, "READY_FOR_REVIEW", "saffron/RT-2", tree_base, ""
    )

    # A later re-run of the same spec pushed a different sha, so the
    # branch must come from the task that pushed `tree_base`, not the newest.
    stale_rerun_id = _rt_task(ledger, repo_id, spec_id="RT-2", spec_sha="p" * 64)
    ledger.set_task_package(
        stale_rerun_id, "READY_FOR_REVIEW", "saffron/RT-2-v2", "f" * 40, ""
    )

    decoy_id = _rt_task(ledger, repo_id, spec_id="RT-3", spec_sha="q" * 64)
    ledger.set_task_package(decoy_id, "READY_FOR_REVIEW", "saffron/RT-3", "d" * 40, "")

    # A declared tier the default is not, so the fallback cannot be a literal.
    text = _RT_TEXT.replace("type: feature\n", "type: feature\nrisk: elevated\n")
    spec_sha = hashlib.sha256(text.encode()).hexdigest()
    task_id = _rt_task(ledger, repo_id, spec_id="RT-1", spec_sha=spec_sha)
    ledger.record_spec_text(
        task_id,
        origin="revision",
        spec_id="RT-1",
        path=".saffron/specs/RT-1.md",
        text=text,
    )
    ledger.set_task_state(task_id, "READY_FOR_REVIEW")

    out_dir = tmp_path / "out"
    task_dir = out_dir / "RT-1"
    _rt_write_patch(task_dir, base_sha="a" * 40, tree_base=tree_base, head_sha="c" * 40)
    _rt_seed_records(task_dir)

    mirror_path = tmp_path / "mirror-unused.git"
    result = task_module.ready_task(
        "RT-1",
        repo=tmp_path / "target-repo",
        repo_id=repo_id,
        ledger=ledger,
        out_dir=out_dir,
        mirror_path=mirror_path,
    )

    assert isinstance(result, task_module.ReadyTask)
    assert result.parent_branch == "saffron/RT-2"
    assert result.outcome.effective_risk == "elevated"
    assert not mirror_path.exists()
    ledger.close()


_RT_DONE_TEXT = _RT_TEXT.replace("title: Ready", "title: Done version", 1)
_RT_LIVE_TEXT = _RT_TEXT.replace("title: Ready", "title: Live version", 1)
_RT_RECORDED_TEXT = _RT_TEXT.replace("title: Ready", "title: Recorded version", 1)


def test_ready_task_reads_the_spec_text_the_task_ran(tmp_path):
    """A task with no recorded text resolves through the spec file whose
    bytes hash to its own `spec_sha`, under `.saffron/specs/` or its
    `done/` subdirectory. A task that holds a recorded text reads that
    text instead, with no file search at all."""
    repo = tmp_path / "target-repo"
    specs_dir = repo / ".saffron" / "specs"
    done_dir = specs_dir / "done"
    done_dir.mkdir(parents=True)
    (done_dir / "RT-1-old.md").write_text(_RT_DONE_TEXT)
    (specs_dir / "RT-1-new.md").write_text(_RT_LIVE_TEXT)

    ledger, repo_id = _rt_ledger(tmp_path)
    out_dir = tmp_path / "out"
    task_dir = out_dir / "RT-1"
    _rt_write_patch(task_dir, base_sha="a" * 40, tree_base="a" * 40, head_sha="c" * 40)
    _rt_seed_records(task_dir)

    done_sha = hashlib.sha256(_RT_DONE_TEXT.encode()).hexdigest()
    task1 = _rt_task(ledger, repo_id, spec_id="RT-1", spec_sha=done_sha)
    ledger.set_task_state(task1, "READY_FOR_REVIEW")
    result1 = task_module.ready_task(
        "RT-1",
        repo=repo,
        repo_id=repo_id,
        ledger=ledger,
        out_dir=out_dir,
        mirror_path=tmp_path / "mirror-unused.git",
    )
    assert isinstance(result1, task_module.ReadyTask)
    assert result1.spec.title == "Done version"

    live_sha = hashlib.sha256(_RT_LIVE_TEXT.encode()).hexdigest()
    task2 = _rt_task(ledger, repo_id, spec_id="RT-1", spec_sha=live_sha)
    ledger.set_task_state(task2, "READY_FOR_REVIEW")
    result2 = task_module.ready_task(
        "RT-1",
        repo=repo,
        repo_id=repo_id,
        ledger=ledger,
        out_dir=out_dir,
        mirror_path=tmp_path / "mirror-unused.git",
    )
    assert isinstance(result2, task_module.ReadyTask)
    assert result2.spec.title == "Live version"

    task3 = _rt_task(ledger, repo_id, spec_id="RT-1", spec_sha="z" * 64)
    ledger.record_spec_text(
        task3,
        origin="revision",
        spec_id="RT-1",
        path=".saffron/specs/RT-1.md",
        text=_RT_RECORDED_TEXT,
    )
    ledger.set_task_state(task3, "READY_FOR_REVIEW")
    result3 = task_module.ready_task(
        "RT-1",
        repo=repo,
        repo_id=repo_id,
        ledger=ledger,
        out_dir=out_dir,
        mirror_path=tmp_path / "mirror-unused.git",
    )
    assert isinstance(result3, task_module.ReadyTask)
    assert result3.spec.title == "Recorded version"
    ledger.close()


def test_ready_task_reads_a_record_older_than_the_cells_baseline_as_absent(tmp_path):
    """`rebuttal.json`, `wrong-versions.json` and `notes.json` read as
    unset when each is older than `baseline.json`, left behind by an
    earlier cell, or when each is absent."""
    ledger, repo_id = _rt_ledger(tmp_path)
    spec_sha = hashlib.sha256(_RT_TEXT.encode()).hexdigest()
    task_id = _rt_task(ledger, repo_id, spec_id="RT-1", spec_sha=spec_sha)
    ledger.record_spec_text(
        task_id,
        origin="revision",
        spec_id="RT-1",
        path=".saffron/specs/RT-1.md",
        text=_RT_TEXT,
    )
    ledger.set_task_state(task_id, "READY_FOR_REVIEW")

    out_dir = tmp_path / "out"
    task_dir = out_dir / "RT-1"
    _rt_write_patch(task_dir, base_sha="a" * 40, tree_base="a" * 40, head_sha="c" * 40)

    now = time.time()
    rebuttal_path = task_dir / "rebuttal.json"
    wrong_versions_path = task_dir / "wrong-versions.json"
    notes_path = task_dir / "notes.json"
    stale_rebut = RebutResult(
        state="EXHAUSTED",
        why="x",
        rebuttal=RebuttalTurn(),
        verdicts=[],
        moved=False,
        cost_usd=0.1,
    )
    rebuttal_path.write_text(json.dumps(stale_rebut.as_dict(blockers=[])))
    wrong_versions_path.write_text(json.dumps([{"id": 1}]))
    notes_path.write_text(json.dumps({"raw": "stale note", "sha256": "x"}))
    for path in (rebuttal_path, wrong_versions_path, notes_path):
        _rt_set_mtime(path, now - 10)

    _rt_seed_records(task_dir, when=now)

    result = task_module.ready_task(
        "RT-1",
        repo=tmp_path / "target-repo",
        repo_id=repo_id,
        ledger=ledger,
        out_dir=out_dir,
        mirror_path=tmp_path / "mirror-unused.git",
    )
    assert isinstance(result, task_module.ReadyTask)
    assert result.outcome.rebut_result is None
    assert result.outcome.wrong_versions == []
    assert result.outcome.notes == ""

    for path in (rebuttal_path, wrong_versions_path, notes_path):
        path.unlink()
    result_absent = task_module.ready_task(
        "RT-1",
        repo=tmp_path / "target-repo",
        repo_id=repo_id,
        ledger=ledger,
        out_dir=out_dir,
        mirror_path=tmp_path / "mirror-unused.git",
    )
    assert isinstance(result_absent, task_module.ReadyTask)
    assert result_absent.outcome.rebut_result is None
    assert result_absent.outcome.wrong_versions == []
    assert result_absent.outcome.notes == ""
    ledger.close()


def test_ready_task_refuses_with_a_reason_and_writes_nothing(tmp_path):
    """Every refusal names why, and leaves the `tasks` table exactly as it
    found it. The causes: no task for the spec, a wrong state, an open
    pull request, a missing or stale file, and an unmatched `spec_sha`.
    None of them ever touches `mirror_path`, the one path the `tree_base`
    fallback reads."""
    ledger, repo_id = _rt_ledger(tmp_path)
    repo = tmp_path / "target-repo"
    out_dir = tmp_path / "out"
    mirror_path = tmp_path / "mirror-unused.git"

    before = _rt_tasks_snapshot(ledger)
    result = task_module.ready_task(
        "RT-0",
        repo=repo,
        repo_id=None,
        ledger=ledger,
        out_dir=out_dir,
        mirror_path=mirror_path,
    )
    assert isinstance(result, Refused)
    assert "RT-0" in result.reason
    assert _rt_tasks_snapshot(ledger) == before
    assert not mirror_path.exists()

    result = task_module.ready_task(
        "RT-0",
        repo=repo,
        repo_id=repo_id,
        ledger=ledger,
        out_dir=out_dir,
        mirror_path=mirror_path,
    )
    assert isinstance(result, Refused)
    assert "RT-0" in result.reason
    assert _rt_tasks_snapshot(ledger) == before
    assert not mirror_path.exists()

    # `ORPHANED` is left out: criteria 2 and 3 drive it, with no state
    # named for a task missing `baseline.json`.
    other_states = [
        s for s in get_args(TaskState) if s not in ("READY_FOR_REVIEW", "ORPHANED")
    ]
    for n, state in enumerate(other_states):
        spec_id = f"RS-{n}"
        older = _rt_task(ledger, repo_id, spec_id=spec_id, spec_sha="a" * 64)
        ledger.set_task_state(older, "READY_FOR_REVIEW")
        newer = _rt_task(ledger, repo_id, spec_id=spec_id, spec_sha="a" * 64)
        ledger.set_task_state(newer, state)

        before = _rt_tasks_snapshot(ledger)
        result = task_module.ready_task(
            spec_id,
            repo=repo,
            repo_id=repo_id,
            ledger=ledger,
            out_dir=out_dir,
            mirror_path=mirror_path,
        )
        assert isinstance(result, Refused)
        assert state in result.reason
        assert _rt_tasks_snapshot(ledger) == before
        assert not mirror_path.exists()

    pr_task = _rt_task(ledger, repo_id, spec_id="RT-PR", spec_sha="a" * 64)
    ledger.set_task_package(
        pr_task, "READY_FOR_REVIEW", "saffron/RT-PR", "c" * 40, "https://example/pr/1"
    )
    before = _rt_tasks_snapshot(ledger)
    result = task_module.ready_task(
        "RT-PR",
        repo=repo,
        repo_id=repo_id,
        ledger=ledger,
        out_dir=out_dir,
        mirror_path=mirror_path,
    )
    assert isinstance(result, Refused)
    assert "https://example/pr/1" in result.reason
    assert _rt_tasks_snapshot(ledger) == before
    assert not mirror_path.exists()

    file_spec = "RT-FILE"
    spec_sha = hashlib.sha256(_RT_TEXT.encode()).hexdigest()
    task_dir = out_dir / file_spec

    def _fresh_task() -> None:
        tid = _rt_task(ledger, repo_id, spec_id=file_spec, spec_sha=spec_sha)
        ledger.set_task_state(tid, "READY_FOR_REVIEW")

    def _clear(directory: Path) -> None:
        if directory.exists():
            for leftover in directory.iterdir():
                leftover.unlink()
        else:
            directory.mkdir(parents=True)

    _fresh_task()
    _clear(task_dir)
    _rt_write_patch(task_dir, base_sha="a" * 40, tree_base="a" * 40, head_sha="c" * 40)
    (task_dir / "findings.json").write_text("[]")
    before = _rt_tasks_snapshot(ledger)
    result = task_module.ready_task(
        file_spec,
        repo=repo,
        repo_id=repo_id,
        ledger=ledger,
        out_dir=out_dir,
        mirror_path=mirror_path,
    )
    assert isinstance(result, Refused)
    assert "baseline.json" in result.reason
    assert _rt_tasks_snapshot(ledger) == before
    assert not mirror_path.exists()

    for name in ("patch.diff", "patch.json", "findings.json"):
        for mode in ("missing", "stale"):
            _fresh_task()
            _clear(task_dir)
            _rt_write_patch(
                task_dir, base_sha="a" * 40, tree_base="a" * 40, head_sha="c" * 40
            )
            _rt_seed_records(task_dir)
            target = task_dir / name
            if mode == "missing":
                target.unlink()
            else:
                baseline_mtime = (task_dir / "baseline.json").stat().st_mtime
                _rt_set_mtime(target, baseline_mtime - 10)

            before = _rt_tasks_snapshot(ledger)
            result = task_module.ready_task(
                file_spec,
                repo=repo,
                repo_id=repo_id,
                ledger=ledger,
                out_dir=out_dir,
                mirror_path=mirror_path,
            )
            assert isinstance(result, Refused)
            assert name in result.reason
            assert _rt_tasks_snapshot(ledger) == before
            assert not mirror_path.exists()

    # An unresolved `spec_sha`, paired with a `tree_base` that differs
    # from `base_sha`: `_spec_for_task` must still refuse first.
    sha_task_id = _rt_task(ledger, repo_id, spec_id="RT-SHA", spec_sha="f" * 64)
    ledger.set_task_state(sha_task_id, "READY_FOR_REVIEW")
    sha_dir = out_dir / "RT-SHA"
    _rt_write_patch(sha_dir, base_sha="a" * 40, tree_base="d" * 40, head_sha="c" * 40)
    _rt_seed_records(sha_dir)
    before = _rt_tasks_snapshot(ledger)
    result = task_module.ready_task(
        "RT-SHA",
        repo=repo,
        repo_id=repo_id,
        ledger=ledger,
        out_dir=out_dir,
        mirror_path=mirror_path,
    )
    assert isinstance(result, Refused)
    assert "f" * 12 in result.reason
    assert _rt_tasks_snapshot(ledger) == before
    assert not mirror_path.exists()

    ledger.close()


# --- b-f582ee: `ready_task` and `run_task` over an `ORPHANED` task ------


def _rt_orphaned_task(
    ledger: Ledger,
    repo_id: int,
    out_dir: Path,
    *,
    spec_id: str,
    reviews: Sequence[LensReview] = (),
    rebuttal: RebutResult | None = None,
    rebuttal_fresh: bool = True,
    criterion_probes: Sequence[dict] | None = None,
    criterion_probes_fresh: bool = True,
    wrong_versions: Sequence[dict] | None = None,
    wrong_versions_fresh: bool = True,
    with_turn: bool = True,
) -> int:
    """An `ORPHANED` task with a patch, a baseline, and `findings.json`
    holding `reviews`. Each of `rebuttal.json`, `criterion-probes.json`
    and `wrong-versions.json` the caller names lands at the baseline's own
    mtime. It lands ten seconds before that instead when its own `fresh`
    flag is false. A `REVIEWING` turn lands after the baseline unless
    `with_turn` is false."""
    spec_sha = hashlib.sha256(_RT_TEXT.encode()).hexdigest()
    task_id = _rt_task(ledger, repo_id, spec_id=spec_id, spec_sha=spec_sha)
    ledger.record_spec_text(
        task_id,
        origin="revision",
        spec_id=spec_id,
        path=f".saffron/specs/{spec_id}.md",
        text=_RT_TEXT,
    )
    ledger.set_task_state(task_id, "ORPHANED")

    task_dir = out_dir / spec_id
    _rt_write_patch(task_dir, base_sha="a" * 40, tree_base="a" * 40, head_sha="c" * 40)
    _rt_seed_records(task_dir, when=time.time() - 5)
    baseline_mtime = (task_dir / "baseline.json").stat().st_mtime

    findings_path = task_dir / "findings.json"
    findings_path.write_text(json.dumps([r.as_dict() for r in reviews]))
    _rt_set_mtime(findings_path, baseline_mtime)

    if with_turn:
        _rt_attempt(ledger, task_id, phase="REVIEWING", cost=0.1)

    for name, payload, fresh in (
        (
            "rebuttal.json",
            rebuttal.as_dict(blockers=[]) if rebuttal else None,
            rebuttal_fresh,
        ),
        ("criterion-probes.json", criterion_probes, criterion_probes_fresh),
        ("wrong-versions.json", wrong_versions, wrong_versions_fresh),
    ):
        if payload is None:
            continue
        path = task_dir / name
        path.write_text(json.dumps(payload))
        _rt_set_mtime(path, baseline_mtime + (1.0 if fresh else -10.0))

    return task_id


def _rt_pool_cut_entry(witness: str) -> dict:
    """A probe-file entry REVIEW's pool cut. Its `error` is built by
    calling `review._review_pool_cut` itself, not a copy of its wording,
    so a wording change there is never silently missed here."""
    from saffron.phases.review import ReviewPool, _review_pool_cut

    pool = ReviewPool(remaining=0.10, floor=1.00)
    return {
        "witness": witness,
        "claim": "c",
        "cost_usd": 0.0,
        "error": _review_pool_cut(pool, witness),
        "probes": [],
    }


def test_ready_task_rebuilds_an_orphaned_task_whose_cell_went_green(tmp_path):
    """Criterion 1: an `ORPHANED` task whose cell reached REVIEW, with one
    anchored concern, rebuilds the same `ReadyTask` its `READY_FOR_REVIEW`
    twin does. Neither rebuild writes a `tasks` row of its own."""
    ledger, repo_id = _rt_ledger(tmp_path)
    out_dir = tmp_path / "out"
    repo = tmp_path / "target-repo"
    mirror_path = tmp_path / "mirror-unused.git"

    concern = Finding(
        lens="correctness",
        severity="concern",
        file="src/x.py",
        line=1,
        claim="a concern",
        anchored=True,
    )
    review_ok = LensReview(lens="correctness", findings=[concern], cost_usd=0.0)
    task_id = _rt_orphaned_task(
        ledger, repo_id, out_dir, spec_id="RT-GREEN", reviews=[review_ok]
    )

    before_orphaned = _rt_tasks_snapshot(ledger)
    orphaned_result = task_module.ready_task(
        "RT-GREEN",
        repo=repo,
        repo_id=repo_id,
        ledger=ledger,
        out_dir=out_dir,
        mirror_path=mirror_path,
    )
    assert isinstance(orphaned_result, task_module.ReadyTask)
    assert orphaned_result.outcome.state == "READY_FOR_REVIEW"
    # The `REVIEWING` turn `_rt_orphaned_task` records is this cell's own,
    # so the rebuilt spend counts it rather than dropping it.
    assert orphaned_result.outcome.spent_usd == pytest.approx(0.1)
    assert _rt_tasks_snapshot(ledger) == before_orphaned

    ledger.set_task_state(task_id, "READY_FOR_REVIEW")
    before = _rt_tasks_snapshot(ledger)
    ready_result = task_module.ready_task(
        "RT-GREEN",
        repo=repo,
        repo_id=repo_id,
        ledger=ledger,
        out_dir=out_dir,
        mirror_path=mirror_path,
    )
    assert isinstance(ready_result, task_module.ReadyTask)
    assert orphaned_result == ready_result
    assert _rt_tasks_snapshot(ledger) == before
    ledger.close()


def test_ready_task_refuses_an_orphaned_task_whose_cell_recorded_no_review_turn(
    tmp_path,
):
    """Criterion 2: an `ORPHANED` task is refused when this cell holds no
    `REVIEWING` turn. Suite turns with gate results do not count, and
    neither does a `REVIEWING` turn only before the cutoff. The same
    task admits once a `REVIEWING` turn lands after it."""
    ledger, repo_id = _rt_ledger(tmp_path)
    out_dir = tmp_path / "out"
    repo = tmp_path / "target-repo"
    mirror_path = tmp_path / "mirror-unused.git"

    def _ready(spec_id: str):
        return task_module.ready_task(
            spec_id,
            repo=repo,
            repo_id=repo_id,
            ledger=ledger,
            out_dir=out_dir,
            mirror_path=mirror_path,
        )

    task_a = _rt_orphaned_task(
        ledger, repo_id, out_dir, spec_id="RT-NOTURN", with_turn=False
    )
    _rt_attempt(ledger, task_a, phase="IMPLEMENTING", cost=1.0, with_gate=True)
    _rt_attempt(ledger, task_a, phase="REPAIRING", cost=1.0, with_gate=True)
    result_a = _ready("RT-NOTURN")
    assert isinstance(result_a, Refused)
    assert str(task_a) in result_a.reason
    assert "ORPHANED" in result_a.reason
    assert "REVIEWING" in result_a.reason

    task_b = _rt_orphaned_task(
        ledger, repo_id, out_dir, spec_id="RT-OLDTURN", with_turn=False
    )
    old_turn = _rt_attempt(ledger, task_b, phase="REVIEWING", cost=0.1)
    _rt_backdate(ledger, [old_turn], "2000-01-01 00:00:00")
    result_b = _ready("RT-OLDTURN")
    assert isinstance(result_b, Refused)
    assert str(task_b) in result_b.reason
    assert "ORPHANED" in result_b.reason
    assert "REVIEWING" in result_b.reason

    _rt_attempt(ledger, task_b, phase="REVIEWING", cost=0.1)
    result_b2 = _ready("RT-OLDTURN")
    assert isinstance(result_b2, task_module.ReadyTask)

    # A turn started in the same second as `baseline.json`'s own mtime is
    # still this cell's: the cutoff is inclusive, not strictly-after.
    task_c = _rt_orphaned_task(
        ledger, repo_id, out_dir, spec_id="RT-ATCUTOFF", with_turn=False
    )
    cutoff = task_module._cell_cutoff(out_dir / "RT-ATCUTOFF" / "baseline.json")
    at_cutoff_turn = _rt_attempt(ledger, task_c, phase="REVIEWING", cost=0.1)
    _rt_backdate(ledger, [at_cutoff_turn], cutoff)
    result_c = _ready("RT-ATCUTOFF")
    assert isinstance(result_c, task_module.ReadyTask)

    ledger.close()


def test_ready_task_refuses_an_orphaned_task_whose_review_would_not_end_ready(
    tmp_path,
):
    """Criterion 3: an `ORPHANED` task is refused whenever its rebuilt
    review would not end `READY_FOR_REVIEW`. That covers an errored lens
    and an anchored blocker with no covering fresh `READY_FOR_REVIEW`
    rebuttal, a `HOST_FILED` survivor included. It also covers a fresh
    pool-cut entry in either probe file. A stale cut, another failure
    there, and a covering rebuttal are each admitted, and the rebuttal is
    carried onto the outcome. Flipping the row to `READY_FOR_REVIEW`
    admits the errored lens, the survivor and the fresh cut again."""
    from saffron.phases import review

    ledger, repo_id = _rt_ledger(tmp_path)
    out_dir = tmp_path / "out"
    repo = tmp_path / "target-repo"
    mirror_path = tmp_path / "mirror-unused.git"

    def _ready(spec_id: str):
        return task_module.ready_task(
            spec_id,
            repo=repo,
            repo_id=repo_id,
            ledger=ledger,
            out_dir=out_dir,
            mirror_path=mirror_path,
        )

    blocker = Finding(
        lens="correctness",
        severity="blocker",
        file="x",
        line=1,
        claim="broken",
        anchored=True,
    )
    survivor = Finding(
        lens="correctness",
        severity="blocker",
        file="x",
        line=1,
        claim=f"{review.HOST_FILED}stayed green",
        anchored=False,
    )
    errored_review = [
        LensReview(lens="adequacy", findings=[], cost_usd=0.0, error="the turn failed")
    ]
    blocker_review = [LensReview(lens="correctness", findings=[blocker])]
    survivor_review = [LensReview(lens="correctness", findings=[survivor])]

    def _rebuttal(state: str) -> RebutResult:
        return RebutResult(
            state=state,
            why="x",
            rebuttal=RebuttalTurn(
                rebuttals=[Rebuttal(finding=1, action="argued", argument="a")]
            ),
            verdicts=[
                LensVerdicts(
                    lens="correctness",
                    verdicts=[Verdict(finding=1, verdict="withdrawn", reason="r")],
                    cost_usd=0.0,
                )
            ],
            moved=True,
            cost_usd=0.1,
        )

    # A: an errored lens.
    task_a = _rt_orphaned_task(
        ledger, repo_id, out_dir, spec_id="RT-A", reviews=errored_review
    )
    result_a = _ready("RT-A")
    assert isinstance(result_a, Refused)
    assert "ORPHANED" in result_a.reason and "adequacy" in result_a.reason

    # B: an anchored blocker, no rebuttal at all.
    _rt_orphaned_task(ledger, repo_id, out_dir, spec_id="RT-B", reviews=blocker_review)
    result_b = _ready("RT-B")
    assert isinstance(result_b, Refused)
    assert "ORPHANED" in result_b.reason and "REBUT" in result_b.reason

    # C: an anchored blocker, a stale READY_FOR_REVIEW rebuttal.
    _rt_orphaned_task(
        ledger,
        repo_id,
        out_dir,
        spec_id="RT-C",
        reviews=blocker_review,
        rebuttal=_rebuttal("READY_FOR_REVIEW"),
        rebuttal_fresh=False,
    )
    result_c = _ready("RT-C")
    assert isinstance(result_c, Refused)
    assert "ORPHANED" in result_c.reason and "REBUT" in result_c.reason

    # D/E/F: a fresh rebuttal in each non-READY_FOR_REVIEW state.
    for n, state in enumerate(("EXHAUSTED", "REBUTTAL_UNJUDGED", "GATE_ERROR")):
        spec_id = f"RT-DEF{n}"
        _rt_orphaned_task(
            ledger,
            repo_id,
            out_dir,
            spec_id=spec_id,
            reviews=blocker_review,
            rebuttal=_rebuttal(state),
        )
        result = _ready(spec_id)
        assert isinstance(result, Refused)
        assert "ORPHANED" in result.reason and "REBUT" in result.reason

    # G: an unanchored HOST_FILED survivor, no rebuttal.
    task_g = _rt_orphaned_task(
        ledger, repo_id, out_dir, spec_id="RT-G", reviews=survivor_review
    )
    result_g = _ready("RT-G")
    assert isinstance(result_g, Refused)
    assert "ORPHANED" in result_g.reason and "REBUT" in result_g.reason

    # H: an anchored blocker with a fresh READY_FOR_REVIEW rebuttal, admitted.
    readable = _rebuttal("READY_FOR_REVIEW")
    _rt_orphaned_task(
        ledger,
        repo_id,
        out_dir,
        spec_id="RT-H",
        reviews=blocker_review,
        rebuttal=readable,
    )
    result_h = _ready("RT-H")
    assert isinstance(result_h, task_module.ReadyTask)
    assert result_h.outcome.rebut_result == readable

    cut = _rt_pool_cut_entry("tests/x.py::test_w")
    other = {
        "witness": "tests/x.py::test_w",
        "claim": "c",
        "cost_usd": 0.0,
        "error": "the turn failed",
        "probes": [],
    }

    # I/J/K: in criterion-probes.json, a fresh cut, a stale cut, another error.
    _rt_orphaned_task(ledger, repo_id, out_dir, spec_id="RT-I", criterion_probes=[cut])
    result_i = _ready("RT-I")
    assert isinstance(result_i, Refused)
    assert "ORPHANED" in result_i.reason and "tests/x.py::test_w" in result_i.reason

    _rt_orphaned_task(
        ledger,
        repo_id,
        out_dir,
        spec_id="RT-J",
        criterion_probes=[cut],
        criterion_probes_fresh=False,
    )
    assert isinstance(_ready("RT-J"), task_module.ReadyTask)

    _rt_orphaned_task(
        ledger, repo_id, out_dir, spec_id="RT-K", criterion_probes=[other]
    )
    assert isinstance(_ready("RT-K"), task_module.ReadyTask)

    # L/M/N: the same three shapes, in wrong-versions.json instead.
    task_l = _rt_orphaned_task(
        ledger, repo_id, out_dir, spec_id="RT-L", wrong_versions=[cut]
    )
    result_l = _ready("RT-L")
    assert isinstance(result_l, Refused)
    assert "ORPHANED" in result_l.reason and "tests/x.py::test_w" in result_l.reason

    _rt_orphaned_task(
        ledger,
        repo_id,
        out_dir,
        spec_id="RT-M",
        wrong_versions=[cut],
        wrong_versions_fresh=False,
    )
    assert isinstance(_ready("RT-M"), task_module.ReadyTask)

    _rt_orphaned_task(ledger, repo_id, out_dir, spec_id="RT-N", wrong_versions=[other])
    assert isinstance(_ready("RT-N"), task_module.ReadyTask)

    # O/P: an error sharing one end of the cut text only, admitted.
    prefix_only = {
        **_rt_pool_cut_entry("tests/x.py::other"),
        "witness": "tests/x.py::test_w",
    }
    suffix_only = {**other, "error": "x — tests/x.py::test_w never started"}
    _rt_orphaned_task(
        ledger, repo_id, out_dir, spec_id="RT-O", criterion_probes=[prefix_only]
    )
    assert isinstance(_ready("RT-O"), task_module.ReadyTask)
    _rt_orphaned_task(
        ledger, repo_id, out_dir, spec_id="RT-P", wrong_versions=[suffix_only]
    )
    assert isinstance(_ready("RT-P"), task_module.ReadyTask)

    # Flipping the row to READY_FOR_REVIEW rebuilds each refused case.
    for task_id, spec_id in ((task_a, "RT-A"), (task_g, "RT-G"), (task_l, "RT-L")):
        ledger.set_task_state(task_id, "READY_FOR_REVIEW")
        assert isinstance(_ready(spec_id), task_module.ReadyTask)

    ledger.close()


def test_ready_task_refuses_an_orphaned_task_on_a_cut_pool_before_an_errored_lens_or_a_blocker(
    tmp_path,
):
    """A fresh pool-cut entry reaches `review_state`'s own `cut` branch
    first, ahead of its errored-lens branch and its blocker branch.
    That is the order the live cell's own call gives it
    (`saffron/cell/session.py:3591`). The refusal names the cut witness
    with `review_state`'s own cut-branch wording, not the errored lens
    and not `REBUT`."""
    from saffron.phases import review

    ledger, repo_id = _rt_ledger(tmp_path)
    out_dir = tmp_path / "out"
    repo = tmp_path / "target-repo"
    mirror_path = tmp_path / "mirror-unused.git"

    def _ready(spec_id: str):
        return task_module.ready_task(
            spec_id,
            repo=repo,
            repo_id=repo_id,
            ledger=ledger,
            out_dir=out_dir,
            mirror_path=mirror_path,
        )

    cut = _rt_pool_cut_entry("tests/x.py::test_w")
    expected_why = review.review_state([], cut="tests/x.py::test_w")[1]

    errored_review = [
        LensReview(lens="adequacy", findings=[], cost_usd=0.0, error="the turn failed")
    ]
    blocker = Finding(
        lens="correctness",
        severity="blocker",
        file="x",
        line=1,
        claim="broken",
        anchored=True,
    )
    blocker_review = [LensReview(lens="correctness", findings=[blocker])]

    _rt_orphaned_task(
        ledger,
        repo_id,
        out_dir,
        spec_id="RT-CUT-ERRORED",
        reviews=errored_review,
        criterion_probes=[cut],
    )
    result_errored = _ready("RT-CUT-ERRORED")
    assert isinstance(result_errored, Refused)
    assert "ORPHANED" in result_errored.reason
    assert expected_why in result_errored.reason
    assert "adequacy" not in result_errored.reason

    _rt_orphaned_task(
        ledger,
        repo_id,
        out_dir,
        spec_id="RT-CUT-BLOCKER",
        reviews=blocker_review,
        wrong_versions=[cut],
    )
    result_blocker = _ready("RT-CUT-BLOCKER")
    assert isinstance(result_blocker, Refused)
    assert "ORPHANED" in result_blocker.reason
    assert expected_why in result_blocker.reason
    assert "REBUT" not in result_blocker.reason

    ledger.close()


def test_a_raising_cell_whose_orphaned_task_is_green_names_saffron_package(
    tmp_path, monkeypatch, capsys
):
    """Criterion 6: `run_task` prints `saffron package <spec id>` and marks
    the raise with `mark_raised_in_package` whenever `ready_task` would
    admit the task its own `run_one_cell` call wrote. That holds for a
    `CellRuntimeError` and for a bare `RuntimeError` alike. It holds for
    neither an interrupt, a task with no `REVIEWING` turn, nor while `ready_task`
    itself raises a `GitError` or a `KeyError`. No live row is written in
    any case."""
    from saffron.cell.runtime import CellRuntimeError
    from saffron.task import raised_in_package

    out_dir = tmp_path / "out"

    def _seed(ledger: Ledger, task_id: int, spec_id: str, *, with_turn: bool) -> None:
        repo_id = ledger.upsert_repo(spec_id, f"o-{spec_id}", f"m-{spec_id}", None)
        run_id = ledger.create_run(repo_id, "a" * 40)
        ledger._db.execute(
            "INSERT INTO tasks "
            "(task_id, run_id, spec_id, spec_sha, state, branch, record_key) "
            "VALUES (?, ?, ?, ?, 'ORPHANED', ?, ?)",
            (
                task_id,
                run_id,
                spec_id,
                "a" * 64,
                f"saffron/{spec_id}",
                f"seed-{spec_id}",
            ),
        )
        ledger._db.commit()
        ledger.record_spec_text(
            task_id,
            origin="revision",
            spec_id=spec_id,
            path=f".saffron/specs/{spec_id}.md",
            text=_RT_TEXT,
        )
        task_dir = out_dir / spec_id
        _rt_write_patch(
            task_dir, base_sha="a" * 40, tree_base="a" * 40, head_sha="c" * 40
        )
        _rt_seed_records(task_dir, when=time.time() - 5)
        if with_turn:
            _rt_attempt(ledger, task_id, phase="REVIEWING", cost=0.1)

    def _run(
        spec_id: str, task_id: int, exc: BaseException, *, with_turn: bool
    ) -> None:
        def _run_one_cell(*a, **k):
            _seed(k["ledger"], task_id, spec_id, with_turn=with_turn)
            raise exc

        monkeypatch.setattr(task_module, "run_one_cell", _run_one_cell)
        with pytest.raises(type(exc)) as excinfo:
            task_module.run_task(
                _one_spec(spec_id),
                "s" * 40,
                ceilings=_ceilings(),
                base=_pinned(tmp_path),
                repo_id=1,
                repo=tmp_path / "target-repo",
                ledger=Ledger(tmp_path / f"{spec_id}.db"),
                out_dir=out_dir,
                token=None,
            )
        assert excinfo.value is exc

    # 1) A CellRuntimeError past an admitted, green task.
    err1 = CellRuntimeError("the proxy died")
    _run("MK-301", 301, err1, with_turn=True)
    printed = capsys.readouterr().out
    assert "ORPHANED" in printed
    assert "saffron package MK-301" in printed
    assert raised_in_package(err1)

    # 2) A bare RuntimeError past an admitted, green task.
    err2 = RuntimeError("something else broke")
    _run("MK-302", 302, err2, with_turn=True)
    printed = capsys.readouterr().out
    assert "saffron package MK-302" in printed
    assert raised_in_package(err2)

    # 3) A CellRuntimeError past a task with no REVIEWING turn.
    err3 = CellRuntimeError("missed review entirely")
    _run("MK-303", 303, err3, with_turn=False)
    printed = capsys.readouterr().out
    assert "saffron package" not in printed
    assert not raised_in_package(err3)

    # 3b) An interrupt past an admitted, green task asks nothing.
    err3b = KeyboardInterrupt()
    _run("MK-306", 306, err3b, with_turn=True)
    printed = capsys.readouterr().out
    assert "saffron package" not in printed
    assert not raised_in_package(err3b)

    # 4) A CellRuntimeError while `ready_task` itself raises `GitError`.
    def _ready_raises_git(*a, **k):
        raise GitError("the mirror is unreadable")

    monkeypatch.setattr(task_module, "ready_task", _ready_raises_git)
    err4 = CellRuntimeError("during a GitError from ready_task")
    _run("MK-304", 304, err4, with_turn=True)
    printed = capsys.readouterr().out
    assert "saffron package" not in printed
    assert not raised_in_package(err4)

    # 5) A CellRuntimeError while `ready_task` itself raises `KeyError`.
    def _ready_raises_key(*a, **k):
        raise KeyError("state")

    monkeypatch.setattr(task_module, "ready_task", _ready_raises_key)
    err5 = CellRuntimeError("during a KeyError from ready_task")
    _run("MK-305", 305, err5, with_turn=True)
    printed = capsys.readouterr().out
    assert "saffron package" not in printed
    assert not raised_in_package(err5)

    assert _rows(out_dir) == []


# --- SA-0315: `ready_task`'s `tree_base` fallback reads the mirror -----


def _rt_parent_chain(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """The bare origin, the checkout `ready_task`'s mirror is cut from,
    and the `B -> P -> R -> R2 -> R3` line with `B -> X` beside it.
    A second clone pushes every commit past `B` straight to origin.
    The checkout, and the mirror cut from it, lack each one until a
    fetch names its branch."""
    origin = tmp_path / "origin.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))

    checkout = tmp_path / "checkout"
    _git(tmp_path, "clone", "-q", str(origin), str(checkout))
    (checkout / "b.txt").write_text("b\n")
    b_sha = _commit(checkout, "B")
    _git(checkout, "push", "-q", "origin", "main")

    second = tmp_path / "second"
    _git(tmp_path, "clone", "-q", str(origin), str(second))
    _git(second, "checkout", "-q", "-b", "line")
    (second / "p.txt").write_text("p\n")
    p_sha = _commit(second, "P")
    (second / "r.txt").write_text("r\n")
    r_sha = _commit(second, "R")
    (second / "r2.txt").write_text("r2\n")
    r2_sha = _commit(second, "R2")
    (second / "r3.txt").write_text("r3\n")
    r3_sha = _commit(second, "R3")
    _git(second, "checkout", "-q", "main")
    (second / "x.txt").write_text("x\n")
    x_sha = _commit(second, "X")
    _git(second, "push", "-q", "origin", "main")
    for branch, sha in (
        ("saffron/RT-2", r2_sha),
        ("saffron/RT-3", r2_sha),
        ("saffron/RT-5-old", r2_sha),
        ("saffron/RT-4", p_sha),
        ("saffron/RT-8", r3_sha),
    ):
        _git(second, "push", "-q", "origin", f"{sha}:refs/heads/{branch}")

    return checkout, {
        "B": b_sha,
        "P": p_sha,
        "R": r_sha,
        "R2": r2_sha,
        "R3": r3_sha,
        "X": x_sha,
    }


def test_ready_task_stacks_on_the_newest_branch_that_carries_its_tree_base_above_a_pushed_sha(
    tmp_path,
):
    """The fallback walks every `pushed_sha`-carrying task newest first.
    The parent `RT-2` wins over four newer decoys and an older match.
    `RT-3`'s branch carries `tree_base`, but its own `pushed_sha` sits
    off its history. `RT-4`'s `pushed_sha` is an ancestor, but its
    branch never reaches `tree_base`. `RT-8`'s `pushed_sha` is
    `tree_base`'s own descendant. `RT-5` also qualifies, but is older.
    Driven once with `tree_base` one commit above the parent's
    `pushed_sha`, and once equal to its branch head."""
    checkout, shas = _rt_parent_chain(tmp_path)
    ledger, repo_id = _rt_ledger(tmp_path)

    def _decoy(spec_id: str, spec_sha: str, pushed_sha: str, branch: str) -> None:
        tid = _rt_task(ledger, repo_id, spec_id=spec_id, spec_sha=spec_sha)
        ledger.set_task_package(tid, "READY_FOR_REVIEW", branch, pushed_sha, "")

    # Oldest first: `tasks_by_repo` orders by `task_id`, and the newest
    # of these decoys must still lose to the parent `RT-2`.
    _decoy("RT-5", "o" * 64, shas["B"], "saffron/RT-5-old")
    _decoy("RT-2", "p" * 64, shas["P"], "saffron/RT-2")
    _decoy("RT-3", "q" * 64, shas["X"], "saffron/RT-3")
    _decoy("RT-4", "r" * 64, shas["P"], "saffron/RT-4")
    _decoy("RT-8", "s" * 64, shas["R3"], "saffron/RT-8")

    mirror_path = tmp_path / "mirror.git"
    spec_sha = hashlib.sha256(_RT_TEXT.encode()).hexdigest()
    for label, tree_base in (("r", shas["R"]), ("r2", shas["R2"])):
        task_id = _rt_task(ledger, repo_id, spec_id="RT-1", spec_sha=spec_sha)
        ledger.record_spec_text(
            task_id,
            origin="revision",
            spec_id="RT-1",
            path=".saffron/specs/RT-1.md",
            text=_RT_TEXT,
        )
        ledger.set_task_state(task_id, "READY_FOR_REVIEW")

        out_dir = tmp_path / f"out-{label}"
        task_dir = out_dir / "RT-1"
        _rt_write_patch(
            task_dir, base_sha="a" * 40, tree_base=tree_base, head_sha="c" * 40
        )
        _rt_seed_records(task_dir)

        result = task_module.ready_task(
            "RT-1",
            repo=checkout,
            repo_id=repo_id,
            ledger=ledger,
            out_dir=out_dir,
            mirror_path=mirror_path,
        )
        assert isinstance(result, task_module.ReadyTask)
        assert result.parent_branch == "saffron/RT-2"

    ledger.close()


def _rt_unreachable_branches(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """The bare origin and checkout for the refusal witness below, with
    three branches that origin no longer carries: one the checkout
    alone ever held, one the checkout's own copy outran, and one origin
    has since deleted."""
    origin = tmp_path / "origin2.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))

    checkout = tmp_path / "checkout2"
    _git(tmp_path, "clone", "-q", str(origin), str(checkout))
    (checkout / "b.txt").write_text("b\n")
    b_sha = _commit(checkout, "B")
    _git(checkout, "push", "-q", "origin", "main")

    second = tmp_path / "second2"
    _git(tmp_path, "clone", "-q", str(origin), str(second))

    # Checkout-only: never reaches origin at all.
    _git(checkout, "checkout", "-q", "-b", "saffron/RT-ONLY")
    (checkout / "q.txt").write_text("q\n")
    q_sha = _commit(checkout, "Q")
    _git(checkout, "checkout", "-q", "main")

    # Stale-ahead: origin keeps `S1`, the checkout's own copy runs on to `S2`.
    _git(second, "checkout", "-q", "-b", "saffron/RT-STALE")
    (second / "s1.txt").write_text("s1\n")
    s1_sha = _commit(second, "S1")
    _git(second, "push", "-q", "origin", "saffron/RT-STALE")
    _git(
        checkout,
        "fetch",
        "-q",
        "origin",
        "saffron/RT-STALE:refs/heads/saffron/RT-STALE",
    )
    _git(checkout, "checkout", "-q", "saffron/RT-STALE")
    (checkout / "s2.txt").write_text("s2\n")
    s2_sha = _commit(checkout, "S2")
    _git(checkout, "checkout", "-q", "main")

    # Deleted: origin held it, the checkout fetched it, then origin dropped it.
    _git(second, "checkout", "-q", "main")
    _git(second, "checkout", "-q", "-b", "saffron/RT-GONE")
    (second / "d.txt").write_text("d\n")
    d_sha = _commit(second, "D")
    _git(second, "push", "-q", "origin", "saffron/RT-GONE")
    _git(
        checkout,
        "fetch",
        "-q",
        "origin",
        "saffron/RT-GONE:refs/remotes/origin/saffron/RT-GONE",
    )
    _git(origin, "update-ref", "-d", "refs/heads/saffron/RT-GONE")

    return checkout, {"B": b_sha, "Q": q_sha, "S1": s1_sha, "S2": s2_sha, "D": d_sha}


def test_ready_task_refuses_a_tree_base_no_branch_at_origin_carries(tmp_path):
    """Four `tree_base` values that no branch at origin carries all
    refuse, naming each one's own first twelve characters, and leave
    the `tasks` table untouched. One sits on a branch only the checkout
    ever held. One sits on the checkout's own branch, ahead of where
    origin's copy stops. One sits on a branch origin has since deleted.
    One is an unknown sha. With the checkout's `origin` remote pointed
    at a path that does not exist, `ready_task` raises instead."""
    checkout, shas = _rt_unreachable_branches(tmp_path)
    ledger, repo_id = _rt_ledger(tmp_path)

    def _decoy(spec_id: str, branch: str) -> None:
        tid = _rt_task(ledger, repo_id, spec_id=spec_id, spec_sha="e" * 64)
        ledger.set_task_package(tid, "READY_FOR_REVIEW", branch, shas["B"], "")

    _decoy("RT-C1", "saffron/RT-ONLY")
    _decoy("RT-C2", "saffron/RT-STALE")
    _decoy("RT-C3", "saffron/RT-GONE")

    mirror_path = tmp_path / "mirror2.git"
    spec_sha = hashlib.sha256(_RT_TEXT.encode()).hexdigest()
    cases = (
        ("only", shas["Q"]),
        ("stale", shas["S2"]),
        ("gone", shas["D"]),
        ("unknown", "f" * 40),
    )
    for label, tree_base in cases:
        task_id = _rt_task(ledger, repo_id, spec_id="RT-1", spec_sha=spec_sha)
        ledger.record_spec_text(
            task_id,
            origin="revision",
            spec_id="RT-1",
            path=".saffron/specs/RT-1.md",
            text=_RT_TEXT,
        )
        ledger.set_task_state(task_id, "READY_FOR_REVIEW")

        out_dir = tmp_path / f"out-{label}"
        task_dir = out_dir / "RT-1"
        _rt_write_patch(
            task_dir, base_sha="a" * 40, tree_base=tree_base, head_sha="c" * 40
        )
        _rt_seed_records(task_dir)

        before = _rt_tasks_snapshot(ledger)
        result = task_module.ready_task(
            "RT-1",
            repo=checkout,
            repo_id=repo_id,
            ledger=ledger,
            out_dir=out_dir,
            mirror_path=mirror_path,
        )
        assert isinstance(result, Refused)
        assert tree_base[:12] in result.reason
        assert "no branch at origin carries it" in result.reason
        assert _rt_tasks_snapshot(ledger) == before

    _git(checkout, "remote", "set-url", "origin", str(tmp_path / "does-not-exist"))
    with pytest.raises(GitError):
        task_module.ready_task(
            "RT-1",
            repo=checkout,
            repo_id=repo_id,
            ledger=ledger,
            out_dir=tmp_path / "out-unknown",
            mirror_path=mirror_path,
        )

    ledger.close()


# --- backlog item 80: run_task reads each criterion's mutant from the ref ---


def test_run_task_hands_its_cell_the_mutants_the_ref_holds_at_the_tasks_commit(
    tmp_path, monkeypatch
):
    """`run_task` attaches each criterion's mutant from `refs/saffron/mutants`.
    A given task reads it at the commit its own row pins. A fresh one
    reads the ref's current head instead."""
    from saffron.intake import Mutant

    ledger, run_id, repo_id, mirror, shas = _recorded_ledger(tmp_path)
    out_dir = tmp_path / "out"
    witness = "tests/test_a.py::test_two"

    built: list = []

    def _run_one_cell(cell_spec, **_kwargs):
        built.append(cell_spec)
        return CellOutcome(
            state="EXHAUSTED",
            task_id=cell_spec.task_id,
            run_id=cell_spec.task_id,
            task_dir=out_dir / cell_spec.spec_id,
        )

    monkeypatch.setattr(task_module, "run_one_cell", _run_one_cell)
    _push(monkeypatch, package_phase.PushResult(pushed=False, note=_NO_COMMITS))

    def _run(task_id=None):
        return task_module.run_task(
            parse_spec(_rev_text()),
            hashlib.sha256(_rev_text().encode()).hexdigest(),
            ceilings=ResolvedCeilings(
                budget_usd=12.0,
                max_attempts=4,
                max_turns=60,
                budget_source="default",
                attempts_source="default",
                turns_source="default",
            ),
            base=PinnedBase(
                mirror=mirror,
                url="https://example.invalid/o/r.git",
                base_sha=shas["base"],
            ),
            repo_id=repo_id,
            repo=tmp_path / "target-repo",
            ledger=ledger,
            out_dir=out_dir,
            token=None,
            task_id=task_id,
        )

    # A mirror with no ref runs with no mutants, and `None` on the `CellSpec`.
    built.clear()
    result = _run()
    assert isinstance(result, CellOutcome)
    assert built[-1].mutants_commit is None
    assert built[-1].acceptance[0].mutant is None

    commit_1 = _mutants_commit(
        mirror, f"{witness}:\n  file: src/a.py\n  find: alpha_edit\n"
    )
    commit_2 = _mutants_commit(
        mirror, f"{witness}:\n  file: src/a.py\n  find: beta_edit\n"
    )
    _set_mutants_ref(mirror, commit_1)

    # No task given: reads the ref's current head.
    built.clear()
    result = _run()
    assert isinstance(result, CellOutcome)
    assert built[-1].mutants_commit == commit_1
    assert built[-1].acceptance[0].mutant == Mutant(file="src/a.py", find="alpha_edit")

    # A given task keeps the commit its own row recorded, once the ref moves on.
    task_a = ledger.create_task(
        run_id,
        spec_id="SY-1",
        spec_sha="f" * 64,
        branch="saffron/SY-1",
        mutants_commit=commit_1,
    )
    _set_mutants_ref(mirror, commit_2)
    built.clear()
    result = _run(task_id=task_a)
    assert isinstance(result, CellOutcome)
    assert built[-1].mutants_commit == commit_1
    assert built[-1].acceptance[0].mutant == Mutant(file="src/a.py", find="alpha_edit")

    # A given task whose row records no commit runs with no mutants.
    task_b = ledger.create_task(
        run_id, spec_id="SY-1", spec_sha="f" * 64, branch="saffron/SY-1"
    )
    built.clear()
    result = _run(task_id=task_b)
    assert isinstance(result, CellOutcome)
    assert built[-1].mutants_commit is None
    assert built[-1].acceptance[0].mutant is None

    ledger.close()


def test_run_task_refuses_an_inline_mutant_or_an_unreadable_mutants_file_before_its_cell(
    tmp_path, monkeypatch, capsys
):
    """`run_task` returns `Refused` before any cell starts. The cause is
    an inline mutant, a `<spec id>.yaml` that cannot parse, a mutant it
    discloses, or a recorded commit the mirror does not hold."""
    ledger, run_id, repo_id, mirror, shas = _recorded_ledger(tmp_path)
    out_dir = tmp_path / "out"

    def _run_one_cell(*_a, **_k):
        raise AssertionError("a refused task must never reach a cell")

    monkeypatch.setattr(task_module, "run_one_cell", _run_one_cell)
    _push(monkeypatch, package_phase.PushResult(pushed=False, note=_NO_COMMITS))

    def _run(spec, spec_sha, *, task_id=None, base_sha=None):
        return task_module.run_task(
            spec,
            spec_sha,
            ceilings=ResolvedCeilings(
                budget_usd=12.0,
                max_attempts=4,
                max_turns=60,
                budget_source="default",
                attempts_source="default",
                turns_source="default",
            ),
            base=PinnedBase(
                mirror=mirror,
                url="https://example.invalid/o/r.git",
                base_sha=base_sha or shas["base"],
            ),
            repo_id=repo_id,
            repo=tmp_path / "target-repo",
            ledger=ledger,
            out_dir=out_dir,
            token=None,
            task_id=task_id,
        )

    # 1. A handed spec declaring a mutant inline.
    inline_text = _rev_text(mutant_find="an edit this text spells nowhere else")
    result = _run(
        parse_spec(inline_text), hashlib.sha256(inline_text.encode()).hexdigest()
    )
    assert isinstance(result, Refused)
    assert "tests/test_a.py::test_two" in result.reason
    printed = capsys.readouterr().out
    assert printed == f"{'SY-1':<10} refused  {result.reason}\n"
    assert "\n" not in result.reason
    assert "tests/test_a.py::test_two" in printed

    # 2. A task's recorded text declaring a mutant inline: the handed spec
    # is clean, so only the recorded text can be the source of the refusal.
    task_a = ledger.create_task(
        run_id, spec_id="SY-1", spec_sha="f" * 64, branch="saffron/SY-1"
    )
    _record(ledger, task_a, inline_text)
    result = _run(parse_spec(_rev_text()), "f" * 64, task_id=task_a)
    assert isinstance(result, Refused)
    assert "tests/test_a.py::test_two" in result.reason
    printed = capsys.readouterr().out
    assert printed == f"{'SY-1':<10} refused  {result.reason}\n"
    assert "\n" not in result.reason
    assert "tests/test_a.py::test_two" in printed

    # 3. A `<spec id>.yaml` that is not valid YAML.
    task_b = ledger.create_task(
        run_id,
        spec_id="SY-1",
        spec_sha="f" * 64,
        branch="saffron/SY-1",
        mutants_commit=_mutants_commit(mirror, "key: [\n"),
    )
    clean_text = _rev_text()
    result = _run(
        parse_spec(clean_text),
        hashlib.sha256(clean_text.encode()).hexdigest(),
        task_id=task_b,
    )
    assert isinstance(result, Refused)
    assert "SY-1.yaml" in result.reason
    printed = capsys.readouterr().out
    assert printed == f"{'SY-1':<10} refused  {result.reason}\n"
    assert "\n" not in result.reason
    assert "SY-1.yaml" in printed

    # 4. A mutant on the ref whose `find` the spec's body spells out.
    task_c = ledger.create_task(
        run_id,
        spec_id="SY-1",
        spec_sha="f" * 64,
        branch="saffron/SY-1",
        mutants_commit=_mutants_commit(
            mirror,
            "tests/test_a.py::test_two:\n  file: src/a.py\n  find: revised body\n",
        ),
    )
    result = _run(
        parse_spec(clean_text),
        hashlib.sha256(clean_text.encode()).hexdigest(),
        task_id=task_c,
    )
    assert isinstance(result, Refused)
    assert "tests/test_a.py::test_two" in result.reason
    printed = capsys.readouterr().out
    assert printed == f"{'SY-1':<10} refused  {result.reason}\n"
    assert "\n" not in result.reason
    assert "tests/test_a.py::test_two" in printed

    # 5. A given task whose recorded commit the mirror does not hold.
    missing = "f" * 40
    task_d = ledger.create_task(
        run_id,
        spec_id="SY-1",
        spec_sha="f" * 64,
        branch="saffron/SY-1",
        mutants_commit=missing,
    )
    result = _run(
        parse_spec(clean_text),
        hashlib.sha256(clean_text.encode()).hexdigest(),
        task_id=task_d,
    )
    assert isinstance(result, Refused)
    assert missing[:12] in result.reason
    printed = capsys.readouterr().out
    assert printed == f"{'SY-1':<10} refused  {result.reason}\n"
    assert "\n" not in result.reason
    assert missing[:12] in printed

    # 6. A declared inline mutant, plus a task pinning an unreadable
    # commit: the inline reason wins, not the missing commit's (b-c5da95).
    missing2 = "e" * 40
    task_e = ledger.create_task(
        run_id,
        spec_id="SY-1",
        spec_sha="f" * 64,
        branch="saffron/SY-1",
        mutants_commit=missing2,
    )
    result = _run(
        parse_spec(inline_text),
        hashlib.sha256(inline_text.encode()).hexdigest(),
        task_id=task_e,
    )
    assert isinstance(result, Refused)
    assert "tests/test_a.py::test_two" in result.reason
    assert missing2[:12] not in result.reason
    printed = capsys.readouterr().out
    assert printed == f"{'SY-1':<10} refused  {result.reason}\n"
    assert "\n" not in result.reason

    ledger.close()


def _package_case(
    case_root: Path,
    monkeypatch,
    *,
    ledger: Ledger,
    run_id: int,
    repo_id: int,
    mirror: Path,
    mutants_commit: str | None,
    spec_text: str,
) -> tuple[object, list, list]:
    """`task.package_ready_task`, over a task whose own row pins
    `mutants_commit` (`b-c5da95`). `ready_task`, the mirror, the image,
    the network and the host probe are each faked the way
    `test_package_probes_the_host_then_runs_package_on_the_rebuilt_task`
    fakes them in `tests/test_cli.py`. `ledger`, `run_id`, `repo_id` and
    `mirror` are the caller's own `_recorded_ledger`, so a mutants commit
    it built beforehand lands in the same object store this reads."""
    from saffron import preflight
    from saffron.cell import runtime
    from saffron.repos import image as repo_image

    out_dir = case_root / "out"
    task_id = ledger.create_task(
        run_id,
        spec_id="SY-1",
        spec_sha="f" * 64,
        branch="saffron/SY-1",
        mutants_commit=mutants_commit,
    )
    outcome = CellOutcome(
        state="READY_FOR_REVIEW",
        task_id=task_id,
        run_id=run_id,
        task_dir=out_dir / "SY-1",
    )
    ready = task_module.ReadyTask(
        outcome=outcome, spec=parse_spec(spec_text), parent_branch=None
    )
    monkeypatch.setattr(task_module, "ready_task", lambda *a, **k: ready)
    monkeypatch.setattr(
        preflight,
        "prepare_mirror",
        lambda repo_arg, mirror_path: (
            mirror,
            "https://example.invalid/o/r.git",
            "b" * 40,
        ),
    )
    build_calls: list = []
    monkeypatch.setattr(
        repo_image,
        "build_cell_image",
        lambda repo_arg: build_calls.append(repo_arg) or "image:tag",
    )
    monkeypatch.setattr(
        runtime,
        "remove_network",
        lambda name: subprocess.CompletedProcess([name], 0, "", ""),
    )
    monkeypatch.setattr(runtime, "create_network", lambda name, *a, **k: None)
    monkeypatch.setattr(preflight, "host_probe_ports", lambda: ([], [], []))
    monkeypatch.setattr(preflight, "probe_addresses", lambda gateway: [gateway])
    monkeypatch.setattr(preflight, "assert_host_is_unreachable", lambda *a, **k: None)

    package_calls: list = []

    def _fake_package(outcome_arg, **kwargs):
        package_calls.append(kwargs)
        return package_phase.PackageResult(
            state="READY_FOR_REVIEW",
            pr_url="https://example.invalid/pull/1",
            branch="saffron/SY-1",
        )

    monkeypatch.setattr(package_phase, "package", _fake_package)

    result = task_module.package_ready_task(
        "SY-1",
        repo=case_root / "target-repo",
        repo_id=repo_id,
        ledger=ledger,
        out_dir=out_dir,
        mirror_path=mirror,
        token=None,
    )
    return result, build_calls, package_calls


def test_package_hands_package_the_mutants_the_tasks_row_pins(tmp_path, monkeypatch):
    """`saffron package` hands `package()` the spec with the mutants the
    task's row pins (`b-c5da95`). A row pinning a commit packages that
    commit's mutant and builds the image, even once the ref moves on. A
    row pinning none packages no mutant, though the ref holds one. A spec
    declaring its mutant inline packages that inline mutant, though its row
    pins a commit the mirror lacks."""
    from saffron.intake import Mutant

    witness = "tests/test_a.py::test_two"

    # A row pinning a commit: that commit's mutant reaches `package()`,
    # though a later commit exists too.
    case_a = tmp_path / "pinned"
    case_a.mkdir()
    ledger, run_id, repo_id, mirror, _shas = _recorded_ledger(case_a)
    commit_1 = _mutants_commit(
        mirror, f"{witness}:\n  file: src/a.py\n  find: alpha_edit\n"
    )
    commit_2 = _mutants_commit(
        mirror, f"{witness}:\n  file: src/a.py\n  find: beta_edit\n"
    )
    _set_mutants_ref(mirror, commit_2)
    result, build_calls, package_calls = _package_case(
        case_a,
        monkeypatch,
        ledger=ledger,
        run_id=run_id,
        repo_id=repo_id,
        mirror=mirror,
        mutants_commit=commit_1,
        spec_text=_REV_TEXT,
    )
    ledger.close()
    assert isinstance(result, package_phase.PackageResult)
    assert build_calls == [case_a / "target-repo"]
    assert len(package_calls) == 1
    attached = package_calls[0]["spec"].acceptance[0].mutant
    assert attached == Mutant(file="src/a.py", find="alpha_edit")

    # A row pinning no commit: none reaches `package()`, though the ref
    # holds one.
    case_b = tmp_path / "unpinned"
    case_b.mkdir()
    ledger, run_id, repo_id, mirror_b, _shas = _recorded_ledger(case_b)
    _set_mutants_ref(
        mirror_b,
        _mutants_commit(mirror_b, f"{witness}:\n  file: src/a.py\n  find: gamma\n"),
    )
    result, _build_calls, package_calls = _package_case(
        case_b,
        monkeypatch,
        ledger=ledger,
        run_id=run_id,
        repo_id=repo_id,
        mirror=mirror_b,
        mutants_commit=None,
        spec_text=_REV_TEXT,
    )
    ledger.close()
    assert isinstance(result, package_phase.PackageResult)
    assert package_calls[0]["spec"].acceptance[0].mutant is None

    # An inline mutant: kept, though the row pins a commit the mirror lacks.
    case_c = tmp_path / "inline"
    case_c.mkdir()
    ledger, run_id, repo_id, mirror_c, _shas = _recorded_ledger(case_c)
    inline_text = _rev_text(mutant_find="an edit this text spells nowhere else")
    result, build_calls, package_calls = _package_case(
        case_c,
        monkeypatch,
        ledger=ledger,
        run_id=run_id,
        repo_id=repo_id,
        mirror=mirror_c,
        mutants_commit="f" * 40,
        spec_text=inline_text,
    )
    ledger.close()
    assert isinstance(result, package_phase.PackageResult)
    assert package_calls[0]["spec"].acceptance[0].mutant == Mutant(
        file="src/a.py", find="an edit this text spells nowhere else"
    )


def test_package_refuses_a_mutants_commit_it_cannot_read_before_the_image(
    tmp_path, monkeypatch
):
    """`package_ready_task` returns `Refused` for a pinned mutants commit it
    cannot read, for a spec declaring no mutant inline: a commit the mirror
    lacks, and one whose `<spec id>.yaml` does not parse. Neither builds
    the image or calls `package()`. A readable pinned commit regated first
    in the same witness builds the image and reaches `package()`
    (`b-c5da95`)."""
    witness = "tests/test_a.py::test_two"

    # A readable pinned commit, run first: builds the image and reaches
    # `package()`.
    case_readable = tmp_path / "readable"
    case_readable.mkdir()
    ledger, run_id, repo_id, mirror, _shas = _recorded_ledger(case_readable)
    readable_commit = _mutants_commit(
        mirror, f"{witness}:\n  file: src/a.py\n  find: alpha_edit\n"
    )
    result, build_calls, package_calls = _package_case(
        case_readable,
        monkeypatch,
        ledger=ledger,
        run_id=run_id,
        repo_id=repo_id,
        mirror=mirror,
        mutants_commit=readable_commit,
        spec_text=_REV_TEXT,
    )
    ledger.close()
    assert isinstance(result, package_phase.PackageResult)
    assert build_calls == [case_readable / "target-repo"]
    assert len(package_calls) == 1

    # A commit the mirror lacks.
    case_a = tmp_path / "missing"
    case_a.mkdir()
    missing = "f" * 40
    ledger, run_id, repo_id, mirror, _shas = _recorded_ledger(case_a)
    result, build_calls, package_calls = _package_case(
        case_a,
        monkeypatch,
        ledger=ledger,
        run_id=run_id,
        repo_id=repo_id,
        mirror=mirror,
        mutants_commit=missing,
        spec_text=_REV_TEXT,
    )
    ledger.close()
    assert isinstance(result, Refused)
    assert missing[:12] in result.reason
    assert "\n" not in result.reason
    assert build_calls == []
    assert package_calls == []

    # A `<spec id>.yaml` that parses as YAML but is not a mapping of
    # witness to mutant.
    case_b = tmp_path / "unparseable"
    case_b.mkdir()
    ledger, run_id, repo_id, mirror, _shas = _recorded_ledger(case_b)
    bad_commit = _mutants_commit(mirror, "not a mapping at all\n")
    result, build_calls, package_calls = _package_case(
        case_b,
        monkeypatch,
        ledger=ledger,
        run_id=run_id,
        repo_id=repo_id,
        mirror=mirror,
        mutants_commit=bad_commit,
        spec_text=_REV_TEXT,
    )
    ledger.close()
    assert isinstance(result, Refused)
    assert "SY-1.yaml" in result.reason
    assert "\n" not in result.reason
    assert build_calls == []
    assert package_calls == []

    # A YAML syntax error, whose parser message spans several lines.
    case_c = tmp_path / "syntax"
    case_c.mkdir()
    ledger, run_id, repo_id, mirror, _shas = _recorded_ledger(case_c)
    syntax_commit = _mutants_commit(mirror, "key: [\n")
    result, build_calls, package_calls = _package_case(
        case_c,
        monkeypatch,
        ledger=ledger,
        run_id=run_id,
        repo_id=repo_id,
        mirror=mirror,
        mutants_commit=syntax_commit,
        spec_text=_REV_TEXT,
    )
    ledger.close()
    assert isinstance(result, Refused)
    assert "SY-1.yaml is not valid YAML" in result.reason
    assert "\n" not in result.reason
    assert build_calls == []
    assert package_calls == []


def test_claude_md_command_table_names_the_cells_raise_not_just_its_green_review():
    repo_root = Path(__file__).resolve().parents[1]
    text = (repo_root / "CLAUDE.md").read_text()

    table_anchor = "run PACKAGE alone on a task whose own PACKAGE raised"
    table_line_start = text.index(table_anchor)
    table_line_end = text.index("\n", table_line_start)
    table_line = text[table_line_start:table_line_end]
    assert "whose cell raised but rebuilds green" in table_line
    assert "went green" not in table_line

    bullet_anchor = "- `saffron/task.py` — `run_task` drives one task end to end"
    bullet_start = text.index(bullet_anchor)
    next_bullet_start = text.index("- `saffron/agents/`", bullet_start)
    bullet_text = text[bullet_start:next_bullet_start]
    assert "whose cell raised but rebuilds green" in bullet_text


def _criterion_1_findings() -> list[Finding]:
    """Two anchored concerns, one unanchored concern, one anchored note and
    one anchored blocker (b-990bd9's own test shape)."""
    return [
        Finding(
            lens="correctness",
            severity="concern",
            file="a.py",
            line=1,
            claim="c1",
            anchored=True,
        ),
        Finding(
            lens="correctness",
            severity="concern",
            file="a.py",
            line=2,
            claim="c2",
            anchored=True,
        ),
        Finding(
            lens="correctness",
            severity="concern",
            file="a.py",
            line=3,
            claim="c3",
            anchored=False,
        ),
        Finding(
            lens="correctness",
            severity="note",
            file="a.py",
            line=4,
            claim="c4",
            anchored=True,
        ),
        Finding(
            lens="correctness",
            severity="blocker",
            file="a.py",
            line=5,
            claim="c5",
            anchored=True,
        ),
    ]


def _criterion_1_rebuttal() -> RebutResult:
    """Argues findings 1-3, fixes 4-8, confirms all eight: 3 sustained,
    5 unkept (`_confirmed_with`, `saffron/phases/rebut.py:747`)."""
    rebuttals = [
        Rebuttal(finding=n, action="argued", argument="wrong") for n in (1, 2, 3)
    ] + [
        Rebuttal(finding=n, action="fixed", argument="fixed it")
        for n in (4, 5, 6, 7, 8)
    ]
    verdicts = [
        Verdict(finding=n, verdict="confirmed", reason="r") for n in range(1, 9)
    ]
    return RebutResult(
        state="REBUTTING",
        why="halted",
        rebuttal=RebuttalTurn(rebuttals=rebuttals),
        verdicts=[LensVerdicts(lens="correctness", verdicts=verdicts)],
        moved=False,
        cost_usd=0.0,
    )


def _criterion_1_outcome_kwargs(rebut_result: RebutResult | None) -> dict:
    """13 attempts, $17.50, `elevated`, 7 unread, 11 unanswered, and the
    five-finding review every criterion-2 drive shares."""
    return dict(
        spent_usd=17.5,
        attempts=13,
        effective_risk="elevated",
        unread=7,
        unanswered=11,
        reviews=[LensReview(lens="correctness", findings=_criterion_1_findings())],
        rebut_result=rebut_result,
    )


def test_queue_line_builds_a_tasks_row_from_its_outcome():
    """`package_phase.queue_line` derives eight fields from a `CellOutcome`
    and takes every other field from its own caller (b-990bd9)."""
    rebutted = _criterion_1_outcome_kwargs(_criterion_1_rebuttal())
    outcome = CellOutcome(
        state="READY_FOR_REVIEW",
        task_id=1,
        run_id=1,
        task_dir=Path("/tmp/t"),
        **rebutted,
    )

    full = package_phase.queue_line(
        outcome,
        repo_name="r",
        spec_id="SY-1",
        state="READY_FOR_REVIEW",
        note="opened",
        added=19,
        removed=23,
        link="https://x/pull/1",
    )
    assert asdict(full) == {
        "repo": "r",
        "spec_id": "SY-1",
        "state": "READY_FOR_REVIEW",
        "attempts": 13,
        "cost_usd_est": 17.5,
        "concerns": 2,
        "added": 19,
        "removed": 23,
        "link": "https://x/pull/1",
        "note": "opened",
        "risk": "elevated",
        "sustained": 3,
        "unkept": 5,
        "unread": 7,
        "unanswered": 11,
    }

    defaulted = package_phase.queue_line(
        outcome, repo_name="r", spec_id="SY-1", state="READY_FOR_REVIEW"
    )
    assert asdict(defaulted) == {
        "repo": "r",
        "spec_id": "SY-1",
        "state": "READY_FOR_REVIEW",
        "attempts": 13,
        "cost_usd_est": 17.5,
        "concerns": 2,
        "added": 0,
        "removed": 0,
        "link": "",
        "note": "",
        "risk": "elevated",
        "sustained": 3,
        "unkept": 5,
        "unread": 7,
        "unanswered": 11,
    }

    no_rebuttal = replace(outcome, rebut_result=None)
    bare = package_phase.queue_line(
        no_rebuttal, repo_name="r", spec_id="SY-1", state="READY_FOR_REVIEW"
    )
    assert asdict(bare) == {
        "repo": "r",
        "spec_id": "SY-1",
        "state": "READY_FOR_REVIEW",
        "attempts": 13,
        "cost_usd_est": 17.5,
        "concerns": 2,
        "added": 0,
        "removed": 0,
        "link": "",
        "note": "",
        "risk": "elevated",
        "sustained": 0,
        "unkept": 0,
        "unread": 7,
        "unanswered": 11,
    }


def test_every_row_a_tasks_end_writes_comes_from_queue_line(tmp_path, monkeypatch):
    """Three sites build their `QueueLine` with `package_phase.queue_line`:
    `run_task`'s unpackaged row, its `EXHAUSTED` row and `_finish`'s row.
    Every stored row equals the row that call returned (b-990bd9)."""
    real_queue_line = package_phase.queue_line
    calls: list[dict] = []

    def spy(outcome, **kwargs):
        row = real_queue_line(outcome, **kwargs)
        calls.append({"row": row})
        return row

    monkeypatch.setattr(package_phase, "queue_line", spy)
    monkeypatch.setattr(task_module, "queue_line", spy, raising=False)

    rebutted = _criterion_1_rebuttal()

    # 1) The unpackaged row, rebutted.
    out_dir_1 = tmp_path / "out1"
    _push(monkeypatch, package_phase.PushResult(pushed=False, note=_NO_COMMITS))
    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-1",
        state="NOT_IMPLEMENTED",
        task_id=1,
        out_dir=out_dir_1,
        **_criterion_1_outcome_kwargs(rebutted),
    )

    # 2) The unpackaged row, with no rebuttal.
    out_dir_2 = tmp_path / "out2"
    _push(monkeypatch, package_phase.PushResult(pushed=False, note=_NO_COMMITS))
    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-1",
        state="NOT_IMPLEMENTED",
        task_id=2,
        out_dir=out_dir_2,
        **_criterion_1_outcome_kwargs(None),
    )

    # 3) The `EXHAUSTED` row, for a refused PACKAGE with no rebuttal.
    out_dir_3 = tmp_path / "out3"
    monkeypatch.setattr(
        package_phase,
        "package",
        lambda *a, **k: package_phase.PackageResult(
            state="EXHAUSTED", note="conflicts with main"
        ),
    )
    _push(monkeypatch, package_phase.PushResult(pushed=False, note=_NO_COMMITS))
    _drive(
        tmp_path,
        monkeypatch,
        spec_id="SY-1",
        state="EXHAUSTED",
        task_id=3,
        out_dir=out_dir_3,
        **_criterion_1_outcome_kwargs(None),
    )

    # 4) `_finish`'s row, `READY_FOR_REVIEW`, over the rebutted outcome.
    out_dir_4 = tmp_path / "out4"
    ledger_4 = Ledger(tmp_path / "finish4.db")
    repo_id_4 = ledger_4.upsert_repo(
        "target-repo", "https://github.com/o/r.git", "/m.git", None
    )
    run_id_4 = ledger_4.create_run(repo_id_4, base_sha="a" * 40)
    task_id_4 = ledger_4.create_task(
        run_id_4, spec_id="SY-1", spec_sha="s" * 64, branch="saffron/SY-1"
    )
    outcome_4 = CellOutcome(
        state="REVIEWING",
        task_id=task_id_4,
        run_id=task_id_4,
        task_dir=out_dir_4 / "SY-1",
        **_criterion_1_outcome_kwargs(rebutted),
    )
    spec_4 = Spec(
        id="SY-1",
        title="t",
        type="feature",
        touches=["src/**"],
        acceptance_criteria=["it works"],
    )
    result_4 = package_phase.PackageResult(
        state="READY_FOR_REVIEW",
        note="opened",
        pr_url="https://x/pull/1",
        branch="saffron/SY-1",
        added=19,
        removed=23,
    )
    package_phase._finish(
        ledger_4, outcome_4, out_dir_4, spec_4, "target-repo", result_4, say=print
    )
    ledger_4.close()

    # 5) `_finish`'s row, `MERGE_FAILED`, over the same rebutted outcome.
    out_dir_5 = tmp_path / "out5"
    ledger_5 = Ledger(tmp_path / "finish5.db")
    repo_id_5 = ledger_5.upsert_repo(
        "target-repo", "https://github.com/o/r.git", "/m.git", None
    )
    run_id_5 = ledger_5.create_run(repo_id_5, base_sha="a" * 40)
    task_id_5 = ledger_5.create_task(
        run_id_5, spec_id="SY-1", spec_sha="s" * 64, branch="saffron/SY-1"
    )
    outcome_5 = CellOutcome(
        state="REVIEWING",
        task_id=task_id_5,
        run_id=task_id_5,
        task_dir=out_dir_5 / "SY-1",
        **_criterion_1_outcome_kwargs(rebutted),
    )
    spec_5 = Spec(
        id="SY-1",
        title="t",
        type="feature",
        touches=["src/**"],
        acceptance_criteria=["it works"],
    )
    result_5 = package_phase.PackageResult(
        state="MERGE_FAILED", note="gone", branch="saffron/SY-1"
    )
    package_phase._finish(
        ledger_5, outcome_5, out_dir_5, spec_5, "target-repo", result_5, say=print
    )
    ledger_5.close()

    assert len(calls) == 5
    assert [call["row"].state for call in calls] == [
        "NOT_IMPLEMENTED",
        "NOT_IMPLEMENTED",
        "EXHAUSTED",
        "READY_FOR_REVIEW",
        "MERGE_FAILED",
    ]

    rows = [
        _rows(d)[0] for d in (out_dir_1, out_dir_2, out_dir_3, out_dir_4, out_dir_5)
    ]
    for row, call in zip(rows, calls, strict=True):
        assert row == asdict(call["row"])

    # Literal values, not the spy's own return: a bug inside `queue_line`
    # would carry the same wrong answer on both sides.
    shared = (
        "repo",
        "spec_id",
        "attempts",
        "cost_usd_est",
        "concerns",
        "risk",
        "sustained",
        "unkept",
        "unread",
        "unanswered",
    )

    def _shared(row: dict) -> dict:
        return {k: row[k] for k in shared}

    rebutted_shared = {
        "repo": "target-repo",
        "spec_id": "SY-1",
        "attempts": 13,
        "cost_usd_est": 17.5,
        "concerns": 2,
        "risk": "elevated",
        "sustained": 3,
        "unkept": 5,
        "unread": 7,
        "unanswered": 11,
    }
    bare_shared = {**rebutted_shared, "sustained": 0, "unkept": 0}

    assert _shared(rows[0]) == _shared(rows[3]) == _shared(rows[4]) == rebutted_shared
    assert _shared(rows[1]) == _shared(rows[2]) == bare_shared

    # Each site's own fields, read off the stored row, not the spy's return.
    assert rows[0]["note"] == _NO_COMMITS
    assert (rows[0]["added"], rows[0]["removed"], rows[0]["link"]) == (0, 0, "")

    assert rows[1]["note"] == _NO_COMMITS
    assert (rows[1]["added"], rows[1]["removed"], rows[1]["link"]) == (0, 0, "")

    # No trace of `package()`'s refusal would mean it never ran.
    assert rows[2]["note"] == f"conflicts with main; {_NO_COMMITS}"
    assert (rows[2]["added"], rows[2]["removed"], rows[2]["link"]) == (0, 0, "")

    assert rows[3]["note"] == "opened"
    assert (rows[3]["added"], rows[3]["removed"]) == (19, 23)
    assert rows[3]["link"] == "https://x/pull/1"

    assert rows[4]["note"] == "gone"
    assert (rows[4]["added"], rows[4]["removed"]) == (0, 0)
    assert rows[4]["link"] == ""


def _queue_line_call_sites(path: Path) -> list[str | None]:
    """The innermost enclosing `FunctionDef`/`AsyncFunctionDef` name for every
    `QueueLine(...)` call `ast` finds in `path`. `None` for one at module
    scope (b-990bd9's own criterion 3)."""
    tree = ast.parse(path.read_text(), filename=str(path))
    found: list[str | None] = []
    stack: list[str] = []

    class _Visitor(ast.NodeVisitor):
        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            stack.append(node.name)
            self.generic_visit(node)
            stack.pop()

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
            stack.append(node.name)
            self.generic_visit(node)
            stack.pop()

        def visit_Call(self, node: ast.Call) -> None:
            func = node.func
            name = None
            if isinstance(func, ast.Name):
                name = func.id
            elif isinstance(func, ast.Attribute):
                name = func.attr
            if name == "QueueLine":
                found.append(stack[-1] if stack else None)
            self.generic_visit(node)

    _Visitor().visit(tree)
    return found


def test_only_queue_line_and_the_live_row_construct_a_queue_line():
    """`QueueLine` is constructed in exactly two functions across
    `saffron/task.py` and `saffron/phases/package.py`: `queue_line` and
    `_live_row` (b-990bd9)."""
    repo_root = Path(__file__).resolve().parents[1]
    found = [
        (rel, name)
        for rel in ("saffron/task.py", "saffron/phases/package.py")
        for name in _queue_line_call_sites(repo_root / rel)
    ]

    assert sorted(found) == sorted(
        [
            ("saffron/phases/package.py", "queue_line"),
            ("saffron/task.py", "_live_row"),
        ]
    )


def test_a_one_parent_refusal_names_a_kept_adopts_untrusted_push(tmp_path):
    """`task._resolve_stacked_on`'s one-parent stale refusal names a head
    that a kept `saffron adopt` recorded untrusted (b-10db37). A newest
    waiting row raises the new wording when `pushed_in_state` is `None`
    and `pushed_sha` is a resolved sha. Any other stale row keeps the
    base wording. A kept-adopt row with its own `MERGED` row is not
    refused, and the resolver fetches its branch. Driven with no `gh`
    and with a `gh` that answers the pull request open.
    """

    def _gh_open(_argv):
        return subprocess.CompletedProcess(
            _argv,
            0,
            stdout=json.dumps({"state": "OPEN", "reviewDecision": None}),
            stderr="",
        )

    def _seed(name):
        ledger = Ledger(tmp_path / f"{name}.db")
        repo_id = ledger.upsert_repo(
            "r", f"https://example.invalid/{name}.git", "/m.git", None
        )
        return ledger, repo_id

    def _new_task(ledger, repo_id, parent_id, spec_sha="s"):
        run_id = ledger.create_run(repo_id, base_sha="a" * 40)
        return ledger.create_task(
            run_id, spec_id=parent_id, spec_sha=spec_sha, branch=f"saffron/{parent_id}"
        )

    def _adopted(ledger, repo_id, parent_id, state, sha):
        task_id = _new_task(ledger, repo_id, parent_id)
        ledger.set_task_package(
            task_id,
            "READY_FOR_REVIEW",
            f"saffron/{parent_id}",
            "1" * 40,
            f"https://example.invalid/{parent_id}-first",
        )
        ledger.set_task_state(task_id, state)
        ledger.adopt_pull_request(
            task_id, f"https://example.invalid/{parent_id}-adopted"
        )
        ledger.record_push(task_id, sha, trusted=False)
        return task_id

    def _bare_adopted(ledger, repo_id, parent_id, state, sha):
        """Adopted untrusted in the stale state, over no earlier push."""
        task_id = _new_task(ledger, repo_id, parent_id)
        ledger.set_task_state(task_id, state)
        ledger.adopt_pull_request(
            task_id, f"https://example.invalid/{parent_id}-adopted"
        )
        ledger.record_push(task_id, sha, trusted=False)
        return task_id

    def _no_push(ledger, repo_id, parent_id, state):
        task_id = _new_task(ledger, repo_id, parent_id)
        ledger.set_task_state(task_id, state)
        return task_id

    def _earlier_push(ledger, repo_id, parent_id, state):
        task_id = _new_task(ledger, repo_id, parent_id)
        ledger.set_task_package(
            task_id,
            "READY_FOR_REVIEW",
            f"saffron/{parent_id}",
            "2" * 40,
            f"https://example.invalid/{parent_id}",
        )
        ledger.set_task_state(task_id, state)
        return task_id

    def _unresolved_adopted(ledger, repo_id, parent_id, state):
        task_id = _new_task(ledger, repo_id, parent_id)
        ledger.set_task_state(task_id, state)
        ledger.adopt_pull_request(
            task_id, f"https://example.invalid/{parent_id}-adopted"
        )
        ledger.record_push(task_id, "abc", trusted=False)
        return task_id

    def _call(ledger, repo_id, parent_id, *, gh):
        return task_module._resolve_stacked_on(
            ledger,
            repo_id,
            [parent_id],
            mirror=tmp_path,
            url="https://example.invalid/repo.git",
            spec_id="CHILD-1",
            emit=lambda _e: None,
            gh=gh,
            base_sha=None,
        )

    for gh_label, gh in (("none", None), ("open", _gh_open)):
        for state in ("REBUTTAL_UNJUDGED", "REVIEW_INCOMPLETE"):
            # Adopted and untrusted: the new wording.
            parent_id = f"PA-{gh_label}-{state}-1"
            ledger, repo_id = _seed(f"adopted-{gh_label}-{state}")
            _adopted(ledger, repo_id, parent_id, state, "a" * 40)
            try:
                with pytest.raises(task_module._StackingRefused) as excinfo:
                    _call(ledger, repo_id, parent_id, gh=gh)
                assert str(excinfo.value) == (
                    f"{parent_id} is {state} and its latest push was "
                    "adopted and is untrusted"
                )
            finally:
                ledger.close()

            # Adopted untrusted over no earlier push: the new wording.
            parent_id = f"PF-{gh_label}-{state}-1"
            ledger, repo_id = _seed(f"bare-{gh_label}-{state}")
            _bare_adopted(ledger, repo_id, parent_id, state, "b" * 40)
            try:
                with pytest.raises(task_module._StackingRefused) as excinfo:
                    _call(ledger, repo_id, parent_id, gh=gh)
                assert str(excinfo.value) == (
                    f"{parent_id} is {state} and its latest push was "
                    "adopted and is untrusted"
                )
            finally:
                ledger.close()

            # No push at all: the base wording.
            parent_id = f"PB-{gh_label}-{state}-1"
            ledger, repo_id = _seed(f"nopush-{gh_label}-{state}")
            _no_push(ledger, repo_id, parent_id, state)
            try:
                with pytest.raises(task_module._StackingRefused) as excinfo:
                    _call(ledger, repo_id, parent_id, gh=gh)
                assert str(excinfo.value) == (
                    f"{parent_id} is {state} and its latest run pushed nothing"
                )
            finally:
                ledger.close()

            # Pushed in an earlier state, or adopted with a sha that never
            # resolves: the base wording.
            for tag, seed in (("PC", _earlier_push), ("PD", _unresolved_adopted)):
                parent_id = f"{tag}-{gh_label}-{state}-1"
                ledger, repo_id = _seed(f"{tag}-{gh_label}-{state}")
                seed(ledger, repo_id, parent_id, state)
                try:
                    with pytest.raises(task_module._StackingRefused) as excinfo:
                        _call(ledger, repo_id, parent_id, gh=gh)
                    assert str(excinfo.value) == (
                        f"{parent_id} is {state} and its latest run pushed nothing"
                    )
                finally:
                    ledger.close()

        # Adopted and untrusted, but already landed by a MERGED row: not refused.
        parent_id = f"PE-{gh_label}-1"
        ledger, repo_id = _seed(f"landed-{gh_label}")
        landed_task = _new_task(ledger, repo_id, parent_id)
        ledger.set_task_state(landed_task, "MERGED")
        _adopted(ledger, repo_id, parent_id, "REBUTTAL_UNJUDGED", "a" * 40)
        try:
            calls = []

            def _fetch_double(branch, pushed_sha, _calls=calls, **kwargs):
                _calls.append((branch, pushed_sha))
                return "f" * 40, branch

            with pytest.MonkeyPatch.context() as mp:
                mp.setattr(task_module, "_fetch_parent_head", _fetch_double)
                try:
                    result = _call(ledger, repo_id, parent_id, gh=gh)
                except task_module._StackingRefused as exc:
                    pytest.fail(
                        "a landed parent must never be refused, adopted or "
                        f"not, but the resolver raised {exc!r}"
                    )
            assert result == ("f" * 40, f"saffron/{parent_id}")
            assert calls == [(f"saffron/{parent_id}", "a" * 40)]
        finally:
            ledger.close()
