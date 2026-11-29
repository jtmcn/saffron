"""SA-0029/SA-0040: the host event vocabulary, its durable log, and
`describe()` — the renderer that proves the kinds are sufficient for the
64 `watch(...)` call sites. `SA-0030` is the first real producer — the tests
from "The seam" heading down drive `saffron.cell.session.run_one_cell` for
real (stubbed runtime, no network, no cell) and read back what it emitted.
"""

from __future__ import annotations

import ast
import ipaddress
import json
import re
import typing
from dataclasses import fields as dc_fields
from pathlib import Path

import pytest

from saffron.cell import runtime as _runtime
from saffron.cell import session
from saffron.events import (
    _KINDS,
    FAMILIES,
    FINDINGS,
    Agent,
    Attempt,
    Baseline,
    Budget,
    Ceiling,
    Ceilings,
    Event,
    EventLog,
    GateResult,
    GateStatus,
    LineLabel,
    Phase,
    PhaseStart,
    Preflight,
    RecordAppend,
    TaskOutcome,
    Teardown,
    Terminal,
    TerminalReason,
    _describe_agent_event,
    describe,
    read_log,
    when,
)
from saffron.gates.contract import Failure
from saffron.phases import review
from tests.test_session import (
    _HIDDEN_DIFF,
    _INTEGRITY_POLICY,
    _PLAN,
    _block,
    _drive,
    _grow_the_diff_after_the_first_turn,
    _results,
    _spec,
    _stub_the_runtime,
    _turn,
)


def _read[E: Event](tmp_path, kind: type[E]) -> list[E]:
    """`read_log` returns the `Event` union; every test here knows the kind it
    wrote. Narrowing at the read is what lets the `types` gate see an
    attribute read off the wrong kind — the union is the whole point of the
    module, so a test that reads it untyped gives that up."""
    narrowed: list[E] = []
    for event in read_log(tmp_path):
        assert isinstance(event, kind), f"log holds a {type(event).__name__}"
        narrowed.append(event)
    return narrowed


_ONE_OF_EACH = [
    Preflight(timestamp=1.0, spec_id="SA-0029", step="proxy_start", detail="up"),
    Ceilings(
        timestamp=1.5,
        spec_id="SA-0029",
        budget_usd=5.0,
        max_attempts=3,
        max_turns=42,
        budget_source="flag",
        attempts_source="default",
        turns_source="spec",
    ),
    Baseline(timestamp=2.0, spec_id="SA-0029", aborted=("tests",)),
    PhaseStart(
        timestamp=3.0,
        spec_id="SA-0029",
        phase="IMPLEMENT",
        label="SALVAGE",
        detail="3 commits",
    ),
    Attempt(
        timestamp=4.0,
        spec_id="SA-0029",
        phase="GATE",
        attempt=1,
        # Unmeasured on a gate attempt: `None` must survive the wire (item 47).
        commits=None,
        spent_usd_est=None,
        new_failures=0,
        decision="green",
    ),
    GateResult(
        timestamp=5.0, spec_id="SA-0029", gate="lint", status="fail", against="attempt"
    ),
    Budget(timestamp=6.0, spec_id="SA-0029", ceiling="max_turns", value=141, limit=120),
    Agent(timestamp=7.0, spec_id="SA-0029", raw=False, event={"type": "text"}),
    Terminal(
        timestamp=8.0, spec_id="SA-0029", reason="finished_empty", spent_usd_est=0.5
    ),
    TaskOutcome(
        timestamp=8.5,
        spec_id="SA-0029",
        outcome="READY_FOR_REVIEW",
        spent_usd_est=1.25,
        session_id="sess-9",
    ),
    Teardown(timestamp=9.0, spec_id="SA-0029", step="container", ok=True),
    RecordAppend(
        timestamp=9.5, spec_id="SA-0029", fact_kind="task_state", task_key="k" * 32
    ),
]


@pytest.mark.parametrize("event", _ONE_OF_EACH, ids=lambda e: type(e).__name__)
def test_round_trips_every_kind(tmp_path, event):
    log = EventLog(tmp_path)
    log.append(event)
    assert read_log(tmp_path) == [event]


def test_gate_result_error_and_fail_are_distinguishable(tmp_path):
    """`error` means the gate broke and is charged to nobody; `fail` means the
    repo's code is wrong. They must never collapse into one another."""
    log = EventLog(tmp_path)
    log.append(
        GateResult(
            timestamp=1.0, spec_id="SA", gate="tests", status="error", against="attempt"
        )
    )
    log.append(
        GateResult(
            timestamp=2.0, spec_id="SA", gate="tests", status="fail", against="attempt"
        )
    )
    statuses = [e.status for e in _read(tmp_path, GateResult)]
    assert statuses == ["error", "fail"]


def test_gate_result_carries_all_four_statuses(tmp_path):
    log = EventLog(tmp_path)
    for status in ("pass", "fail", "skip", "error"):
        log.append(
            GateResult(
                timestamp=1.0, spec_id="SA", gate="g", status=status, against="attempt"
            )
        )
    assert [e.status for e in _read(tmp_path, GateResult)] == [
        "pass",
        "fail",
        "skip",
        "error",
    ]


def test_budget_ceilings_round_trip_distinctly(tmp_path):
    """SA-0005 died at the turn ceiling with 56% of budget unspent, and
    nothing said which of the three ceilings had fired. All three must
    survive the log as distinct, reconstructible facts."""
    log = EventLog(tmp_path)
    events = [
        Budget(timestamp=1.0, spec_id="SA", ceiling="budget_usd", value=9.0, limit=9.0),
        Budget(timestamp=2.0, spec_id="SA", ceiling="max_attempts", value=4, limit=4),
        Budget(timestamp=3.0, spec_id="SA", ceiling="max_turns", value=141, limit=120),
    ]
    for event in events:
        log.append(event)
    loaded = _read(tmp_path, Budget)
    assert loaded == events
    assert [e.ceiling for e in loaded] == ["budget_usd", "max_attempts", "max_turns"]
    assert len({e.ceiling for e in loaded}) == 3


def test_a_rebut_overrun_budget_line_names_rebut_and_survives_the_log(tmp_path):
    """SA-0203: `describe` renders REBUT's own line only when the field that
    carries its spend is set, and the base stopping line otherwise. Both
    shapes round-trip through the log unchanged."""
    overrun = Budget(
        timestamp=1.0,
        spec_id="SA",
        ceiling="budget_usd",
        value=63.10,
        limit=37.00,
        rebut_spent_usd_est=5.74,
    )
    stopping = Budget(
        timestamp=2.0, spec_id="SA", ceiling="budget_usd", value=9.0, limit=9.0
    )
    assert describe(overrun) == (
        "budget: $63.10 of $37.00 — REBUT ran past it, spending $5.74"
    )
    assert describe(stopping) == "budget: $9.00 of $9.00 — stopping"
    log = EventLog(tmp_path)
    log.append(overrun)
    log.append(stopping)
    assert read_log(tmp_path) == [overrun, stopping]


def test_terminal_distinguishes_all_five_zero_commit_endings(tmp_path):
    """The supervisor separates five ways an implement turn ends with no
    commits; a boolean would re-collapse them. 'Cut off and recovered' is
    deliberately absent — that branch has commits and belongs to `Attempt`."""
    log = EventLog(tmp_path)
    events = [
        Terminal(
            timestamp=1.0,
            spec_id="SA",
            reason="cut_off_no_salvage_room",
            spent_usd_est=9.0,
        ),
        Terminal(
            timestamp=2.0,
            spec_id="SA",
            reason="cut_off_salvage_failed",
            spent_usd_est=9.5,
        ),
        Terminal(
            timestamp=3.0,
            spec_id="SA",
            reason="ended_without_finishing",
            spent_usd_est=1.0,
            subtype="error",
            terminal_reason="api_error",
        ),
        Terminal(
            timestamp=4.0, spec_id="SA", reason="finished_empty", spent_usd_est=0.2
        ),
        Terminal(
            timestamp=5.0, spec_id="SA", reason="plan_rejected", spent_usd_est=0.1
        ),
    ]
    for event in events:
        log.append(event)
    loaded = _read(tmp_path, Terminal)
    assert loaded == events
    assert len({e.reason for e in loaded}) == 5


def test_agent_raw_line_round_trips_still_marked_as_raw(tmp_path):
    """The quarantine is the point: a line that was not an event must survive
    the log still flagged `raw=True`, not only on the terminal."""
    log = EventLog(tmp_path)
    event = Agent(timestamp=1.0, spec_id="SA", raw=True, line="not json at all")
    log.append(event)
    [loaded] = _read(tmp_path, Agent)
    assert loaded.raw is True
    assert loaded == event


def test_agent_carries_a_parsed_dict_verbatim(tmp_path):
    log = EventLog(tmp_path)
    cell_event = {"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}
    event = Agent(timestamp=1.0, spec_id="SA", raw=False, event=cell_event)
    log.append(event)
    [loaded] = _read(tmp_path, Agent)
    assert loaded.event == cell_event
    assert loaded.raw is False


@pytest.mark.parametrize(
    ("commits", "spent"),
    [(0, 0.0), (None, None)],
    ids=["before-item-47", "since-item-47"],
)
def test_on_disk_shape_is_pinned_by_a_hand_written_line(tmp_path, commits, spent):
    """Pinned by hand-written lines, not by the writer's own output: both shapes
    a GATE line has had — the unmeasured `0` written before item 47, which old
    logs still carry and must still parse, and `null` since."""
    events_path = tmp_path / "events.jsonl"
    events_path.write_text(
        json.dumps(
            {
                "kind": "Attempt",
                "timestamp": 1735689600.0,
                "spec_id": "SA-0029",
                "phase": "GATE",
                "attempt": 1,
                "commits": commits,
                "spent_usd_est": spent,
                "new_failures": 0,
                "decision": "green",
            }
        )
        + "\n"
    )
    [loaded] = read_log(tmp_path)
    assert loaded == Attempt(
        timestamp=1735689600.0,
        spec_id="SA-0029",
        phase="GATE",
        attempt=1,
        commits=commits,
        spent_usd_est=spent,
        new_failures=0,
        decision="green",
    )


def test_read_log_drops_a_truncated_final_line(tmp_path):
    events_path = tmp_path / "events.jsonl"
    good = json.dumps(
        {
            "kind": "Teardown",
            "timestamp": 1.0,
            "spec_id": "SA",
            "step": "container",
            "ok": True,
        }
    )
    events_path.write_text(good + "\n" + good + "\n" + '{"kind": "Teardown", "time')
    loaded = read_log(tmp_path)
    assert loaded == [
        Teardown(timestamp=1.0, spec_id="SA", step="container", ok=True),
        Teardown(timestamp=1.0, spec_id="SA", step="container", ok=True),
    ]


def test_both_readers_drop_an_undecodable_line_and_keep_its_neighbours(tmp_path):
    """A line that is not UTF-8 costs that line in either reader, never the log."""
    from saffron.events import read_log_since

    good = json.dumps(
        {"kind": "Teardown", "timestamp": 1.0, "spec_id": "SA", "step": "c", "ok": True}
    ).encode()
    (tmp_path / "events.jsonl").write_bytes(good + b"\n\xff\xfe\n" + good + b"\n")
    kept = [Teardown(timestamp=1.0, spec_id="SA", step="c", ok=True)] * 2

    assert read_log(tmp_path) == kept
    assert read_log_since(tmp_path, 0)[0] == kept


def test_read_log_tolerates_an_unknown_kind(tmp_path):
    events_path = tmp_path / "events.jsonl"
    known = json.dumps(
        {
            "kind": "Teardown",
            "timestamp": 1.0,
            "spec_id": "SA",
            "step": "network",
            "ok": False,
        }
    )
    unknown = json.dumps({"kind": "FromTheFuture", "timestamp": 2.0, "spec_id": "SA"})
    events_path.write_text(unknown + "\n" + known + "\n")
    assert read_log(tmp_path) == [
        Teardown(timestamp=1.0, spec_id="SA", step="network", ok=False)
    ]


def test_read_log_on_a_missing_file_returns_no_events(tmp_path):
    assert read_log(tmp_path / "nowhere") == []


def test_read_log_since_returns_only_events_after_the_offset(tmp_path):
    # SA-0080: local, never at module scope, or a reverted run collects with
    # an error rather than failing clean.
    from saffron.events import read_log_since

    log = EventLog(tmp_path)
    events_path = tmp_path / "events.jsonl"
    first = Teardown(timestamp=1.0, spec_id="SA", step="start", ok=True)
    log.append(first)
    first_offset = events_path.stat().st_size
    second = Teardown(timestamp=2.0, spec_id="SA", step="network", ok=True)
    log.append(second)
    end = events_path.stat().st_size

    assert read_log_since(tmp_path, 0) == ([first, second], end)
    assert read_log_since(tmp_path, first_offset) == ([second], end)


def test_read_log_since_leaves_a_partial_final_line_unconsumed(tmp_path):
    """The offset resumes before a half-written line, never past it."""
    # local: kept out of the revert's collection
    from saffron.events import read_log_since

    log = EventLog(tmp_path)
    events_path = tmp_path / "events.jsonl"
    whole = Teardown(timestamp=1.0, spec_id="SA", step="start", ok=True)
    log.append(whole)
    size_before_partial = events_path.stat().st_size

    # `late` split in half and appended one half at a time — a write caught
    # mid-object.
    late = Teardown(timestamp=2.0, spec_id="SA", step="network", ok=False, detail="x")
    scratch = tmp_path / "scratch"
    EventLog(scratch).append(late)
    written = (scratch / "events.jsonl").read_text()
    half = len(written) // 2
    with events_path.open("a") as handle:
        handle.write(written[:half])

    events, offset = read_log_since(tmp_path, 0)
    assert (events, offset) == ([whole], size_before_partial)

    with events_path.open("a") as handle:
        handle.write(written[half:])

    assert read_log_since(tmp_path, offset) == ([late], events_path.stat().st_size)


def test_read_log_since_shares_read_logs_per_line_tolerance(tmp_path):
    """An unknown `kind` and a wrong-shaped field drop identically for both
    readers — one parser, never a second reimplemented for the offset path."""
    # local: kept out of the revert's collection
    from saffron.events import read_log_since

    events_path = tmp_path / "events.jsonl"
    unknown = json.dumps({"kind": "FromTheFuture", "timestamp": 1.0, "spec_id": "SA"})
    wrong_shape = json.dumps(
        {"kind": "Agent", "timestamp": 2.0, "spec_id": "SA", "raw": False, "event": "x"}
    )
    good = json.dumps(
        {"kind": "Teardown", "timestamp": 3.0, "spec_id": "SA", "step": "s", "ok": True}
    )
    events_path.write_text(unknown + "\n" + wrong_shape + "\n" + good + "\n")
    expected = [Teardown(timestamp=3.0, spec_id="SA", step="s", ok=True)]

    events, offset = read_log_since(tmp_path, 0)
    assert events == expected == read_log(tmp_path)
    assert offset == events_path.stat().st_size


def test_read_log_since_on_a_missing_file_returns_the_offset_unchanged(tmp_path):
    # local: kept out of the revert's collection
    from saffron.events import read_log_since

    assert read_log_since(tmp_path / "nowhere", 42) == ([], 42)


def test_event_log_write_failure_raises_nothing(tmp_path):
    """A cell that cannot write its own log must not lose the caller to it."""
    unwritable = tmp_path / "not-a-directory"
    unwritable.write_text("occupied by a file, not a directory")
    log = EventLog(unwritable)  # events.jsonl would live *inside* a file
    log.append(
        Teardown(timestamp=1.0, spec_id="SA", step="container", ok=True)
    )  # does not raise


def test_event_log_appends_one_line_per_event(tmp_path):
    log = EventLog(tmp_path)
    log.append(Teardown(timestamp=1.0, spec_id="SA", step="container", ok=True))
    log.append(Teardown(timestamp=2.0, spec_id="SA", step="network", ok=True))
    lines = (tmp_path / "events.jsonl").read_text().splitlines()
    assert len(lines) == 2
    assert all(json.loads(line)["kind"] == "Teardown" for line in lines)


# --- The criteria an independent review found were held up by a comment, and
# --- the two whole-file-loss defects it found by fuzzing (PR #91 review).


def test_a_gate_that_never_ran_records_no_failure_count(tmp_path):
    """`skip`/`error` never had a count computed, and `0` would be a lie.

    Mutating this back to `int = 0` left the suite green before this existed.
    """
    log = EventLog(tmp_path)
    log.append(
        GateResult(
            timestamp=1.0,
            spec_id="SA-0029",
            gate="types",
            status="skip",
            against="attempt",
        )
    )
    log.append(
        GateResult(
            timestamp=2.0,
            spec_id="SA-0029",
            gate="tests",
            status="fail",
            against="attempt",
            new_failures=0,
        )
    )
    skipped, failed = _read(tmp_path, GateResult)
    assert skipped.new_failures is None, "a skipped gate must not report a counted zero"
    assert failed.new_failures == 0, "a counted zero must survive as zero"
    assert skipped.new_failures != failed.new_failures


def test_a_gate_result_says_which_tree_it_ran_against(tmp_path):
    """Three trees emit these lines and one log holds all three."""
    log = EventLog(tmp_path)
    for against in ("baseline", "attempt", "rebuttal"):
        log.append(
            GateResult(
                timestamp=1.0,
                spec_id="SA-0029",
                gate="tests",
                status="pass",
                against=against,
            )
        )
    assert [e.against for e in _read(tmp_path, GateResult)] == [
        "baseline",
        "attempt",
        "rebuttal",
    ]


def test_a_baseline_naming_a_green_witness_renders_it(tmp_path):
    """SA-0085, backlog item 23. The naming travels on the
    baseline's own event and is rendered by `describe`, so it reaches
    `events.jsonl` and `saffron watch`, not only the attended terminal that
    watched it live.

    Not a `_CASES` row: `green_at_base` is new, and building it at import would
    make the reverted run a collection error rather than this test failing."""
    event = Baseline(
        timestamp=1.0,
        spec_id="x",
        gates=("tests",),
        statuses=("pass",),
        green_at_base=("t.py::test_a",),
    )
    log = EventLog(tmp_path)
    log.append(event)
    (round_tripped,) = _read(tmp_path, Baseline)
    assert round_tripped.green_at_base == ("t.py::test_a",)
    assert describe(round_tripped).splitlines()[-1] == (
        "baseline: ['t.py::test_a'] already green at base_sha — named "
        "before the first turn, since no repair can rename or delete an "
        "existing test"
    )
    # A log written before this field existed carries no such key, and
    # `read_log` must keep reading it: the default is what stands in.
    (tmp_path / "events.jsonl").write_text(
        json.dumps(
            {"kind": "Baseline", "timestamp": 1.0, "spec_id": "x", "gates": ["tests"]}
        )
        + "\n"
    )
    (old_log,) = _read(tmp_path, Baseline)
    assert old_log.green_at_base == ()


def test_an_attempt_names_its_phase(tmp_path):
    """CONTEXT.md: "'Attempt 3' without a phase is ambiguous — name both.\""""
    log = EventLog(tmp_path)
    log.append(
        Attempt(
            timestamp=1.0,
            spec_id="SA-0029",
            phase="REPAIR",
            attempt=3,
            commits=1,
            spent_usd_est=1.0,
        )
    )
    (loaded,) = _read(tmp_path, Attempt)
    assert (loaded.phase, loaded.attempt) == ("REPAIR", 3)


def test_the_enumerations_are_pinned(tmp_path):
    """What the `types` gate cannot see, and why this stays beside it.

    Measured against the gate: a member *removed* from one of these literals
    fails both. A member quietly *added* fails only this — the gate is happy,
    because a wider literal breaks no existing call. And widening the field
    itself (`ceiling: Ceiling` to `ceiling: str`) is invisible to both, in any
    checker, because nothing exercises the wider value (BACKLOG item 39)."""
    assert typing.get_args(Ceiling) == ("budget_usd", "max_attempts", "max_turns")
    assert typing.get_args(GateStatus) == ("pass", "fail", "skip", "error")
    assert set(typing.get_args(Phase)) == {
        "DIAGNOSE",
        "IMPLEMENT",
        "GATE",
        "REPAIR",
        "REVIEW",
        "REBUT",
        "PACKAGE",
    }
    assert "PLAN" not in typing.get_args(Phase), (
        "CONTEXT.md's plan-checkpoint entry lists 'PLAN' on its own _Avoid_ line "
        "and says the checkpoint is deliberately not a phase"
    )
    assert len(typing.get_args(TerminalReason)) == 5


@pytest.mark.parametrize("event", _ONE_OF_EACH, ids=lambda e: type(e).__name__)
def test_the_wire_keys_are_pinned_for_every_kind(tmp_path, event):
    """`test_round_trips_every_kind` writes and reads with the same code, so a
    coordinated rename survives it. This reads the keys off the line."""
    EventLog(tmp_path).append(event)
    written = json.loads((tmp_path / "events.jsonl").read_text())
    assert set(written) == {"kind"} | {f.name for f in dc_fields(type(event))}
    assert "spent_usd" not in written, "DESIGN.md §4.1: a stored figure keeps _est"


def test_the_union_and_the_wire_table_cannot_drift(tmp_path):
    """Both are hand-maintained lists of the same kinds."""
    assert set(typing.get_args(Event)) == set(_KINDS.values())
    assert len(_KINDS) == 12
    for cls in _KINDS.values():
        assert "kind" not in {f.name for f in dc_fields(cls)}, "would clobber the tag"


def test_every_kind_is_frozen():
    for cls in _KINDS.values():
        assert cls.__dataclass_params__.frozen, f"{cls.__name__} is not frozen"


def test_an_unhashable_kind_does_not_take_the_file_down(tmp_path):
    """`dict.get` raises TypeError on an unhashable key, losing the file."""
    good = json.dumps(
        {
            "kind": "Teardown",
            "timestamp": 1.0,
            "spec_id": "X",
            "step": "s",
            "ok": True,
            "detail": "",
        }
    )
    for bad in (
        '{"kind": ["a"]}',
        '{"kind": {"a": 1}}',
        '{"kind": 7}',
        '{"kind": null}',
    ):
        (tmp_path / "events.jsonl").write_text(f"{good}\n{bad}\n{good}\n")
        assert len(read_log(tmp_path)) == 2, f"{bad} cost the file its good events"


def test_a_field_a_newer_saffron_added_does_not_delete_the_event(tmp_path):
    """An added field must not delete every event of its kind."""
    v2 = json.dumps(
        {
            "kind": "Teardown",
            "timestamp": 2.0,
            "spec_id": "X",
            "step": "s",
            "ok": True,
            "detail": "",
            "added_by_a_later_saffron": 1,
        }
    )
    (tmp_path / "events.jsonl").write_text(v2 + "\n")
    (loaded,) = _read(tmp_path, Teardown)
    assert (loaded.step, loaded.ok) == ("s", True)


def test_a_line_missing_a_required_field_is_still_dropped(tmp_path):
    """The tolerance above must not become "accept anything"."""
    (tmp_path / "events.jsonl").write_text('{"kind": "Teardown", "timestamp": 1.0}\n')
    assert read_log(tmp_path) == []


def test_a_field_of_the_wrong_shape_drops_its_event_not_the_file(tmp_path):
    """Item 61, measured: `read_log` is `cls(**obj)` onto a plain dataclass,
    so a hand-edited or corrupt line with a right-shaped-looking field of the
    wrong type — `Agent(event='x')`, where `event` is `dict | None` — used to
    round-trip, and `describe` then raised `AttributeError` on it. A field
    present with the wrong shape now drops its event, exactly like one that
    is missing outright, and the lines around it survive."""

    def _write(*lines: str) -> None:
        (tmp_path / "events.jsonl").write_text("\n".join(lines) + "\n")

    good = json.dumps(
        {"kind": "Teardown", "timestamp": 1.0, "spec_id": "SA", "step": "s", "ok": True}
    )

    # The measured defect itself.
    wrong_shape = json.dumps(
        {"kind": "Agent", "timestamp": 2.0, "spec_id": "SA", "raw": False, "event": "x"}
    )
    _write(good, wrong_shape, good)
    assert read_log(tmp_path) == [
        Teardown(timestamp=1.0, spec_id="SA", step="s", ok=True),
        Teardown(timestamp=1.0, spec_id="SA", step="s", ok=True),
    ]

    # `bool` is an `int` subclass in Python, not in JSON: an `int` field must
    # not silently accept `true` as `1`.
    bool_as_int = json.dumps(
        {
            "kind": "Ceilings",
            "timestamp": 3.0,
            "spec_id": "SA",
            "budget_usd": 5.0,
            "max_attempts": True,
            "max_turns": 1,
            "budget_source": "flag",
            "attempts_source": "flag",
            "turns_source": "flag",
        }
    )
    _write(good, bool_as_int)
    assert read_log(tmp_path) == [
        Teardown(timestamp=1.0, spec_id="SA", step="s", ok=True)
    ]

    # Nor a JSON float: `3.5` attempts is not a count, and an `int` field that
    # widened to accept it would round-trip a corrupt line silently.
    float_as_int = json.dumps(
        {
            "kind": "Ceilings",
            "timestamp": 3.5,
            "spec_id": "SA",
            "budget_usd": 5.0,
            "max_attempts": 3.5,
            "max_turns": 1,
            "budget_source": "flag",
            "attempts_source": "flag",
            "turns_source": "flag",
        }
    )
    _write(good, float_as_int)
    assert read_log(tmp_path) == [
        Teardown(timestamp=1.0, spec_id="SA", step="s", ok=True)
    ]

    # One rule per case, each against a valid twin so the drop is the bad
    # field's and not a missing one's: a `float` refuses `true` and an int past
    # float range, a `bool` refuses a string, a `Literal` refuses a number, and
    # a tuple refuses a bare string.
    budget = {
        "kind": "Budget",
        "timestamp": 5.0,
        "spec_id": "SA",
        "ceiling": "budget_usd",
        "value": 1.0,
        "limit": 1.0,
    }
    cases = [
        (budget, "value", True),
        (budget, "value", 10**400),
        (
            {"kind": "Agent", "timestamp": 5.0, "spec_id": "SA", "raw": False},
            "raw",
            "yes",
        ),
        (
            {
                "kind": "GateResult",
                "timestamp": 5.0,
                "spec_id": "SA",
                "gate": "lint",
                "status": "pass",
                "against": "baseline",
            },
            "status",
            7,
        ),
        (
            {
                "kind": "Baseline",
                "timestamp": 5.0,
                "spec_id": "SA",
                "gates": ["a", "b"],
                "statuses": ["pass", "pass"],
            },
            "gates",
            "ab",
        ),
    ]
    for valid, name, bad in cases:
        _write(json.dumps(valid))
        assert len(read_log(tmp_path)) == 1, valid
        _write(good, json.dumps({**valid, name: bad}))
        assert read_log(tmp_path) == [
            Teardown(timestamp=1.0, spec_id="SA", step="s", ok=True)
        ], (name, bad)

    # An integer past 4300 digits is a plain `ValueError` from `json.loads`,
    # and must cost its own line only.
    _write(good, '{"kind": "Teardown", "timestamp": ' + "9" * 5000 + "}", good)
    assert read_log(tmp_path) == [
        Teardown(timestamp=1.0, spec_id="SA", step="s", ok=True),
        Teardown(timestamp=1.0, spec_id="SA", step="s", ok=True),
    ]

    # `tuple[str, ...]` is coerced from a JSON list, but each element is
    # still checked — one non-string entry is the wrong shape, not a tuple
    # missing one member.
    bad_tuple_element = json.dumps(
        {
            "kind": "Baseline",
            "timestamp": 4.0,
            "spec_id": "SA",
            "gates": ["lint", 7],
            "statuses": ["pass", "pass"],
        }
    )
    _write(good, bad_tuple_element)
    assert read_log(tmp_path) == [
        Teardown(timestamp=1.0, spec_id="SA", step="s", ok=True)
    ]

    # A `float` field accepts a JSON integer — that is the wire format, not
    # a wrong shape: `1` is what a hand-written log carries where a writer
    # meant `1.0`. This must not be dropped.
    int_for_float = json.dumps(
        {
            "kind": "Terminal",
            "timestamp": 5.0,
            "spec_id": "SA",
            "reason": "finished_empty",
            "spent_usd_est": 5,
        }
    )
    _write(int_for_float)
    [loaded] = _read(tmp_path, Terminal)
    assert loaded.spent_usd_est == 5


def test_append_never_raises_on_a_dict_a_cell_authored(tmp_path):
    """`asdict` deep-copies before `json.dumps` is reached, and `Agent.event`
    comes from an untrusted cell."""
    # The shape a cell can actually emit, at a measured depth: `json.loads`
    # accepts it and `asdict`'s deepcopy cannot walk it. 500 is fine, 1000
    # raises — the recursion limit. `json.dumps` alone handles 5000, so
    # `asdict` is the only statement here that raises, which is why it moved
    # inside the try. A hand-built cycle is unreachable by contrast.
    deep = json.loads("[" * 1000 + "]" * 1000)
    log = EventLog(tmp_path)
    log.append(
        Agent(timestamp=1.0, spec_id="X", raw=False, event={"d": deep}, line=None)
    )
    assert log.failed, "a swallowed write must leave a breadcrumb"
    log.append(
        Agent(timestamp=2.0, spec_id="X", raw=False, event={"s": {1, 2}}, line=None)
    )
    log.append(Teardown(timestamp=3.0, spec_id="X", step="done", ok=True))
    assert [type(e).__name__ for e in read_log(tmp_path)] == ["Teardown"]


class _Boom(Exception):
    """A kind `append`'s own `except` does not name, so it must leave."""


def test_a_log_tells_a_write_it_could_not_make_from_an_event_it_could_not_serialize(
    tmp_path, monkeypatch
):
    """`EventLog` gains a `path`, the file `append` writes, and two flags.
    `write_refused` holds once a fault raised while `append` made the task
    directory, opened the file or wrote to it. `unserializable` holds once a
    fault raised before that, while `append` bounded or serialized one
    event, and the next event still lands. `failed` is true once either
    holds, and both can hold together. A raise of a kind `append` does not
    catch still leaves it."""
    from saffron.events import BOUND_CHARS  # local: kept out of the revert's collection

    clean_dir = tmp_path / "clean"
    log = EventLog(clean_dir)
    assert log.path == clean_dir / "events.jsonl"
    first = Teardown(timestamp=1.0, spec_id="SA", step="container", ok=True)
    log.append(first)
    assert read_log(clean_dir) == [first]
    assert (log.write_refused, log.unserializable, log.failed) == (False, False, False)

    # Six events fail before any write: four on `event`, two on
    # `usage` with no `event`, so only the payload's own `json.dumps` meets it.
    deep = json.loads("[" * 1000 + "]" * 1000)
    # Built by arithmetic: converting to a string hits the same digit
    # limit the size bound's `json.dumps` trips, before `append` runs.
    huge = 10**5000
    unserializable_cases = [
        Agent(timestamp=1.0, spec_id="X", raw=False, event={"s": {1, 2}}),
        # Past the bound, so only the bound's own `json.dumps` can meet the set.
        Agent(
            timestamp=1.5,
            spec_id="X",
            raw=False,
            event={"s": {1, 2}, "pad": "x" * BOUND_CHARS},
        ),
        Agent(timestamp=2.0, spec_id="X", raw=False, event={"n": huge}),
        Agent(timestamp=3.0, spec_id="X", raw=False, event={"d": deep}),
        Agent(timestamp=4.0, spec_id="X", raw=False, usage={"s": {1, 2}}),
        Agent(timestamp=5.0, spec_id="X", raw=False, usage={"n": huge}),
    ]
    for i, bad in enumerate(unserializable_cases):
        case_dir = tmp_path / f"unserializable-{i}"
        log = EventLog(case_dir)
        log.append(bad)
        assert (log.unserializable, log.write_refused, log.failed) == (
            True,
            False,
            True,
        ), bad
        later = Teardown(timestamp=9.0, spec_id="X", step="later", ok=True)
        log.append(later)
        assert read_log(case_dir) == [later]

    # Four faults land at or after the write. A directory at the file, a
    # file for the task directory, a NUL byte in its name, or a disk OSError.
    dir_case = tmp_path / "dir-case"
    dir_case.mkdir()
    (dir_case / "events.jsonl").mkdir()
    log = EventLog(dir_case)
    log.append(Teardown(timestamp=1.0, spec_id="X", step="s", ok=True))
    assert (log.write_refused, log.unserializable, log.failed) == (True, False, True)

    file_case = tmp_path / "file-case"
    file_case.write_text("occupied by a file, not a directory")
    log = EventLog(file_case)
    log.append(Teardown(timestamp=1.0, spec_id="X", step="s", ok=True))
    assert (log.write_refused, log.unserializable, log.failed) == (True, False, True)

    nul_case = tmp_path / "nul-case\x00bad"
    log = EventLog(nul_case)
    log.append(Teardown(timestamp=1.0, spec_id="X", step="s", ok=True))
    assert (log.write_refused, log.unserializable, log.failed) == (True, False, True)

    class _FullDiskHandle:
        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            return False

        def write(self, data):
            raise OSError(28, "No space left on device")

        def flush(self):
            pass

    full_disk_case = tmp_path / "full-disk-case"
    log = EventLog(full_disk_case)
    with monkeypatch.context() as patched:
        patched.setattr(Path, "open", lambda self, *a, **k: _FullDiskHandle())
        log.append(Teardown(timestamp=1.0, spec_id="X", step="s", ok=True))
    assert (log.write_refused, log.unserializable, log.failed) == (True, False, True)

    # Both flags on one log, each order: unserializable then refused, and
    # refused then unserializable.
    both_a = tmp_path / "both-a"
    log = EventLog(both_a)
    log.append(Agent(timestamp=1.0, spec_id="X", raw=False, event={"s": {1, 2}}))
    assert (log.unserializable, log.write_refused) == (True, False)
    both_a.mkdir(parents=True, exist_ok=True)
    (both_a / "events.jsonl").mkdir()
    log.append(Teardown(timestamp=2.0, spec_id="X", step="s", ok=True))
    assert (log.unserializable, log.write_refused, log.failed) == (True, True, True)

    both_b = tmp_path / "both-b"
    both_b.mkdir()
    (both_b / "events.jsonl").mkdir()
    log = EventLog(both_b)
    log.append(Teardown(timestamp=1.0, spec_id="X", step="s", ok=True))
    assert (log.write_refused, log.unserializable) == (True, False)
    log.append(Agent(timestamp=2.0, spec_id="X", raw=False, event={"s": {1, 2}}))
    assert (log.write_refused, log.unserializable, log.failed) == (True, True, True)

    # A kind `append` does not catch still leaves it, from both sides of the
    # flag: before the directory is made, and at the write itself.
    boom_dir = tmp_path / "boom"
    log = EventLog(boom_dir)
    with monkeypatch.context() as patched:
        patched.setattr(
            "saffron.events.asdict", lambda *a, **k: (_ for _ in ()).throw(_Boom())
        )
        with pytest.raises(_Boom):
            log.append(Teardown(timestamp=1.0, spec_id="X", step="s", ok=True))
    assert (log.write_refused, log.unserializable, log.failed) == (False, False, False)

    with monkeypatch.context() as patched:
        patched.setattr(
            Path, "open", lambda self, *a, **k: (_ for _ in ()).throw(_Boom())
        )
        with pytest.raises(_Boom):
            log.append(Teardown(timestamp=2.0, spec_id="X", step="s", ok=True))
    assert (log.write_refused, log.unserializable, log.failed) == (False, False, False)


# --- SA-0068: an oversized `Agent.event` is bounded, not just the raw line --


def test_an_oversized_agent_event_is_bounded_on_disk(tmp_path):
    """5 MB of ordinary text and 5 MB of `"` both take the `Agent.event`
    route, wrapped in nine bytes of JSON — the route the raw-line bound never
    reaches. Neither may write anywhere near 5 MB."""
    from saffron.events import BOUND_CHARS  # local: kept out of the revert's collection

    log = EventLog(tmp_path)
    log.append(
        Agent(
            timestamp=1.0,
            spec_id="X",
            raw=False,
            event={"type": "text", "text": "a" * 5_000_000},
        )
    )
    log.append(
        Agent(
            timestamp=2.0,
            spec_id="X",
            raw=False,
            event={"type": "text", "text": '"' * 5_000_000},
        )
    )
    lines = (tmp_path / "events.jsonl").read_text().splitlines()
    assert len(lines) == 2
    for line in lines:
        # Writing escapes each stored character once: 2.02x measured for `"`,
        # plus the envelope.
        assert len(line) < BOUND_CHARS * 2 + 1024


def test_a_bounded_agent_event_says_it_was_bounded(tmp_path):
    """Truncating in silence makes a record that looks complete and is not.
    A reader must be able to tell a cut event from a whole one, and how large
    it really was."""
    from saffron.events import BOUND_CHARS  # local: kept out of the revert's collection

    log = EventLog(tmp_path)
    huge = "z" * (BOUND_CHARS * 3)
    log.append(
        Agent(
            timestamp=1.0, spec_id="X", raw=False, event={"type": "text", "text": huge}
        )
    )
    (loaded,) = _read(tmp_path, Agent)
    assert loaded.bounded is True
    assert loaded.event is None
    assert loaded.original_chars == len(json.dumps({"type": "text", "text": huge}))
    assert loaded.line is not None and len(loaded.line) <= BOUND_CHARS


def test_the_cut_starts_one_character_past_the_bound(tmp_path):
    """Every other witness is 3x the bound or 5 MB, which a threshold anywhere
    below that would also pass."""
    from saffron.events import BOUND_CHARS  # local: kept out of the revert's collection

    def event_of(size: int) -> dict:
        padding = size - len(json.dumps({"type": "text", "text": ""}))
        return {"type": "text", "text": "a" * padding}

    log = EventLog(tmp_path)
    for timestamp, size in ((1.0, BOUND_CHARS), (2.0, BOUND_CHARS + 1)):
        log.append(
            Agent(timestamp=timestamp, spec_id="X", raw=False, event=event_of(size))
        )
    at, over = _read(tmp_path, Agent)
    assert at.bounded is False and at.event == event_of(BOUND_CHARS)
    assert over.bounded is True
    assert over.line is not None and len(over.line) == BOUND_CHARS


def test_a_bounded_event_renders_its_size_and_a_terminal_cut():
    """Not a `_CASES` row: `bounded` is new, and building it at import would make
    the reverted run a collection error."""
    agent = Agent(
        timestamp=1.0,
        spec_id="X",
        raw=False,
        line="b" * 8192,
        bounded=True,
        original_chars=20000,
    )
    assert describe(agent) == "agent: (bounded, 20000 chars) " + "b" * 160


# --- item 146: a bounded event's own per-message counts survive in `usage` -


def test_a_bounded_event_keeps_its_per_turn_counts_and_model(tmp_path):
    """The per-message counts and `model` a cell event carried ride on the
    event most likely to be cut by `BOUND_CHARS`. `usage` keeps each one
    verbatim: present or absent, never by truthiness. A null count and a
    lone `0` both survive. An uncarried key is never backfilled."""
    from saffron.events import BOUND_CHARS  # local: kept out of the revert's collection

    huge = "z" * (BOUND_CHARS * 2)
    carried = {
        "input_tokens": 101,
        "cache_read_input_tokens": 202,
        "cache_creation_input_tokens": 303,
        "model": "claude-sonnet-5",
    }
    nulled = {
        "input_tokens": None,
        "cache_read_input_tokens": None,
        "cache_creation_input_tokens": None,
        "model": None,
    }
    lone_zero = {"input_tokens": 0}

    log = EventLog(tmp_path)
    for extra in (carried, nulled, lone_zero):
        log.append(
            Agent(
                timestamp=1.0,
                spec_id="X",
                raw=False,
                event={"type": "text", "text": huge, **extra},
            )
        )
    first, second, third = _read(tmp_path, Agent)
    assert first.usage == carried
    assert second.usage == nulled
    assert third.usage == lone_zero


def test_only_a_bounded_event_with_counts_carries_them(tmp_path):
    """A bounded event whose cell event carried none of the four keys has a
    null `usage`. An event under the bound is written as before: its
    counts stay inside `event`, and `usage` is null there too."""
    from saffron.events import BOUND_CHARS  # local: kept out of the revert's collection

    huge = "z" * (BOUND_CHARS * 2)
    small_event = {
        "type": "text",
        "text": "hi",
        "input_tokens": 7,
        "model": "claude-sonnet-5",
    }

    log = EventLog(tmp_path)
    log.append(
        Agent(
            timestamp=1.0, spec_id="X", raw=False, event={"type": "text", "text": huge}
        )
    )
    log.append(Agent(timestamp=2.0, spec_id="X", raw=False, event=small_event))

    bounded, unbounded = _read(tmp_path, Agent)
    assert bounded.usage is None
    assert unbounded.bounded is False
    assert unbounded.event == small_event
    assert unbounded.usage is None


def test_carried_counts_are_held_to_their_own_bound(tmp_path):
    """The kept keys are held to their own bound: 512, separate from
    `BOUND_CHARS`. An oversized `usage` is dropped rather than reaching
    `asdict`'s own deepcopy, which raises past 1000 levels of nesting. A
    list nested 256 deep already serializes to 512 characters, computed."""
    from saffron.events import BOUND_CHARS  # local: kept out of the revert's collection

    def model_of(total: int) -> str:
        base = len(json.dumps({"model": ""}))
        return "m" * (total - base)

    huge = "z" * (BOUND_CHARS * 2)
    deep = json.loads("[" * 1000 + "]" * 1000)

    log = EventLog(tmp_path)
    log.append(
        Agent(
            timestamp=1.0,
            spec_id="X",
            raw=False,
            event={"type": "text", "text": huge, "model": model_of(512)},
        )
    )
    log.append(
        Agent(
            timestamp=2.0,
            spec_id="X",
            raw=False,
            event={"type": "text", "text": huge, "model": model_of(513)},
        )
    )
    log.append(
        Agent(
            timestamp=3.0,
            spec_id="X",
            raw=False,
            event={"type": "text", "text": huge, "input_tokens": deep},
        )
    )
    log.append(
        Agent(
            timestamp=4.0,
            spec_id="X",
            raw=False,
            event={"type": "text", "text": huge, "model": "m" * 5_000_000},
        )
    )

    assert log.failed is False
    at_512, at_513, deep_case, huge_model = _read(tmp_path, Agent)
    assert at_512.usage == {"model": model_of(512)}
    assert at_513.usage is None
    assert deep_case.usage is None
    assert huge_model.usage is None

    for line in (tmp_path / "events.jsonl").read_text().splitlines():
        assert len(line) < BOUND_CHARS * 2 + 1024


def test_a_bounded_event_renders_the_same_line_with_counts():
    """`describe` renders a bounded event that carries a `usage` exactly as
    it renders one without. The counts never reach the terminal line."""
    agent = Agent(
        timestamp=1.0,
        spec_id="X",
        raw=False,
        line="b" * 8192,
        bounded=True,
        original_chars=20000,
        usage={"input_tokens": 1, "model": "m"},
    )
    assert describe(agent) == "agent: (bounded, 20000 chars) " + "b" * 160


# --- SA-0040: `describe()` and the mapping table ---------------------------

# One event per render branch `describe()` has — the exact-line proof
# `AC1` asks for. `test_every_family_has_a_kind_and_renders` below checks
# every kind used in `FAMILIES` appears at least once here.
_CASES: list[tuple[Event, str]] = [
    (
        Preflight(timestamp=1.0, spec_id="x", step="proxy_start", detail="up"),
        "preflight: up",
    ),
    (
        Preflight(timestamp=1.0, spec_id="x", step="cell_up", detail="c up"),
        "cell: c up",
    ),
    (
        Ceilings(
            timestamp=1.0,
            spec_id="x",
            budget_usd=5.0,
            max_attempts=3,
            max_turns=42,
            budget_source="flag",
            attempts_source="default",
            turns_source="spec",
        ),
        "ceilings: budget_usd=5.0 (flag), max_attempts=3 (default), "
        "max_turns=42 (spec)",
    ),
    (
        Preflight(timestamp=1.0, spec_id="x", step="unstacked", detail="gone"),
        "unstacked: gone",
    ),
    (
        Baseline(timestamp=1.0, spec_id="x", gates=("lint",), statuses=("pass",)),
        "baseline: lint=pass",
    ),
    (
        # Both fields set, as the real call site leaves them: the gate-status
        # line always prints, and the aborted-gate line joins it as a second
        # line from the *same* event — never one or the other.
        Baseline(
            timestamp=1.0,
            spec_id="x",
            gates=("lint", "tests"),
            statuses=("pass", "error"),
            aborted=("tests",),
        ),
        "baseline: lint=pass, tests=error\n"
        "baseline errored in ['tests'] — the toolchain is broken, not the code",
    ),
    (
        PhaseStart(
            timestamp=1.0,
            spec_id="x",
            phase="IMPLEMENT",
            label="PLAN",
            detail="accepted, sha256 abc",
        ),
        "PLAN: accepted, sha256 abc",
    ),
    (
        Attempt(
            timestamp=1.0,
            spec_id="x",
            phase="GATE",
            attempt=1,
            commits=None,
            spent_usd_est=None,
            aborted=("tests",),
        ),
        "gates: ['tests'] errored — infrastructure, not the task",
    ),
    (
        Attempt(
            timestamp=1.0,
            spec_id="x",
            phase="GATE",
            attempt=1,
            commits=None,
            spent_usd_est=None,
            drift=("tests: pass->skip",),
        ),
        "gates: ['tests: pass->skip'] — distrusting the subtraction",
    ),
    (
        Attempt(
            timestamp=1.0,
            spec_id="x",
            phase="GATE",
            attempt=2,
            commits=None,
            spent_usd_est=None,
            new_failures=1,
            decision="repair",
        ),
        "gates: attempt 2, 1 new failures -> repair",
    ),
    (
        Attempt(
            timestamp=1.0,
            spec_id="x",
            phase="REBUT",
            attempt=1,
            commits=None,
            spent_usd_est=None,
            new_failures=0,
        ),
        "gates: 0 new failures after the rebuttal",
    ),
    (
        Attempt(
            timestamp=1.0,
            spec_id="x",
            phase="IMPLEMENT",
            attempt=1,
            commits=3,
            spent_usd_est=1.5,
        ),
        "IMPLEMENT: 3 commit(s), $1.50 spent",
    ),
    (
        # Nothing measured and no gate fields: the fallthrough must not print
        # "None commit(s)" or raise on formatting a missing figure.
        Attempt(
            timestamp=1.0,
            spec_id="x",
            phase="IMPLEMENT",
            attempt=1,
            commits=None,
            spent_usd_est=None,
        ),
        "IMPLEMENT: attempt 1",
    ),
    (
        GateResult(
            timestamp=1.0, spec_id="x", gate="lint", status="pass", against="attempt"
        ),
        "gates: lint=pass",
    ),
    (
        Budget(timestamp=1.0, spec_id="x", ceiling="budget_usd", value=9.0, limit=9.0),
        "budget: $9.00 of $9.00 — stopping",
    ),
    (Agent(timestamp=1.0, spec_id="x", raw=True, line="oops"), "agent: (raw) oops"),
    (
        # The render bound, which capture-time truncation stopped witnessing:
        # `implement` now stores at most QUARANTINE_BYTES, so an assertion
        # written as `line[:160]` is a no-op. Measured — deleting `[:160]`
        # from `describe`'s raw branch passed all 1160 tests.
        Agent(timestamp=1.0, spec_id="x", raw=True, line="q" * 300),
        "agent: (raw) " + "q" * 160,
    ),
    (
        Agent(
            timestamp=1.0,
            spec_id="x",
            raw=False,
            event={"type": "error", "error": "boom"},
        ),
        "agent: error boom",
    ),
    (
        Agent(
            timestamp=1.0,
            spec_id="x",
            raw=False,
            detail="reaped the cell after the kill",
        ),
        "agent: reaped the cell after the kill",
    ),
    (
        Terminal(
            timestamp=1.0,
            spec_id="x",
            reason="cut_off_no_salvage_room",
            spent_usd_est=9.0,
            detail="$9.00 of $9.00 — cut off at the turn ceiling",
        ),
        "budget: $9.00 of $9.00 — cut off at the turn ceiling with nothing "
        "committed, no room left to salvage",
    ),
    (
        Terminal(
            timestamp=1.0,
            spec_id="x",
            reason="cut_off_salvage_failed",
            spent_usd_est=9.5,
        ),
        "SALVAGE: cut off and could not be salvaged, $9.50 spent",
    ),
    (
        Terminal(
            timestamp=1.0,
            spec_id="x",
            reason="ended_without_finishing",
            spent_usd_est=1.0,
            subtype="error",
            terminal_reason="api_error",
        ),
        "IMPLEMENT: the turn ended without finishing and produced nothing "
        "(error/api_error)",
    ),
    (
        Terminal(
            timestamp=1.0, spec_id="x", reason="finished_empty", spent_usd_est=0.2
        ),
        "IMPLEMENT: finished and produced nothing",
    ),
    (
        Terminal(
            timestamp=1.0,
            spec_id="x",
            reason="plan_rejected",
            spent_usd_est=0.1,
            detail="not the schema",
        ),
        "PLAN: rejected, $0.10 spent — not the schema",
    ),
    (
        TaskOutcome(
            timestamp=1.0,
            spec_id="x",
            outcome="READY_FOR_REVIEW",
            spent_usd_est=0.5,
            session_id="sess-1",
        ),
        "READY_FOR_REVIEW: $0.50 spent, session sess-1",
    ),
    (Teardown(timestamp=1.0, spec_id="x", step="start", ok=True), "teardown"),
    (
        Teardown(
            timestamp=1.0,
            spec_id="x",
            step="export",
            ok=True,
            detail="exported 42 bytes to /x/patch.diff",
        ),
        "teardown: exported 42 bytes to /x/patch.diff",
    ),
    (
        RecordAppend(
            timestamp=1.0, spec_id="x", fact_kind="task_state", task_key="ab12"
        ),
        "record: appended task_state under ab12",
    ),
]


@pytest.mark.parametrize(
    "event,expected",
    _CASES,
    ids=lambda v: (
        getattr(v, "__class__", type(v)).__name__ if not isinstance(v, str) else v[:24]
    ),
)
def test_describe_renders_every_kind_and_variant(event, expected):
    """AC1: `describe(event)` is the exact line the call site prints today,
    for every kind and every render branch — never a `type` string switch."""
    assert describe(event) == expected


def test_every_kind_is_round_tripped_and_its_wire_keys_pinned():
    """The guard `_CASES` has and `_ONE_OF_EACH` did not.

    `test_every_family_has_a_kind_and_renders` forces a render case for every
    kind, which is why `Ceilings` could not be added without one. Nothing
    forced the same for `_ONE_OF_EACH`, so the tenth kind reached `main`
    round-tripped by neither `test_round_trips_every_kind` nor
    `test_the_wire_keys_are_pinned_for_every_kind` — its three `*_source` keys
    unpinned, so renaming one would invalidate every `events.jsonl` already on
    disk with the suite still green. Caught in review, not by a test; this is
    the test."""
    assert {type(event) for event in _ONE_OF_EACH} == set(_KINDS.values())


def test_every_family_has_a_kind_and_renders():
    """AC2: every row in the module's own table names a real kind, and that
    kind is proven to render by `_CASES` above."""
    kinds_with_a_render_example = {type(event) for event, _ in _CASES}
    assert kinds_with_a_render_example == set(_KINDS.values())
    for family in FAMILIES:
        assert family.kind in _KINDS.values(), family.prefix


def test_every_row_cites_a_file_and_symbol_that_exist():
    """AC2, the half the assertion above cannot make. `family.kind in
    _KINDS.values()` is true of *any* row carrying any of the kinds, so
    the table could cite anything: a row reading
    `_Family("QQQQ", "no/such/file.py:nope", Teardown)` passed every check
    here. Resolve each citation instead — the file exists, and the symbol is
    defined in it."""
    root = Path(__file__).resolve().parents[1] / "saffron"
    cited = {(f.prefix, f.where) for f in FAMILIES}
    cited |= {(prefix, where) for prefix, where, _ in FINDINGS}
    for prefix, where in sorted(cited):
        rel, _, symbol = where.partition(":")
        path = root / rel
        assert path.exists(), f"{prefix!r} cites a file that does not exist: {rel}"
        defined = {
            node.name
            for node in ast.walk(ast.parse(path.read_text()))
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
        }
        assert symbol in defined, f"{prefix!r} cites {rel}, which defines no {symbol}"


def test_the_table_did_not_quietly_lose_a_row():
    """AC2 again, and the mutation neither assertion above catches: deleting
    three rows — `unstacked:`, `baseline errored in`, `PACKAGE: (pr_url)` —
    left every test in this file passing. The table is the proof the
    kinds cover every call site, and losing a row silently is the failure
    that matters.

    `SA-0085`, `SA-0125` and `SA-0126` each moved this count. `SA-0133`
    and `SA-0186` each move it again, by two. `SA-0203` moves it again,
    by one. `SA-0235` moves it again, by one. `SA-0278` and `SA-0341`
    each move it again, by one. `SA-0368` and `SA-0436` each move it again, by one."""
    assert len(FAMILIES) == 75
    assert len({f.prefix for f in FAMILIES}) == 75


def test_the_duplicated_agent_renderer_still_matches_its_original():
    """`_describe_agent_event` was duplicated as `phases.implement._describe`,
    kept in step by nothing but a test. `SA-0041` deletes the copy, so this
    test's job changed: there is no longer a second renderer to compare
    against, and comparing `describe(Agent(event=e))` to
    `_describe_agent_event(e)` asserts nothing — `describe`'s Agent branch
    *is* `return _describe_agent_event(event.event)`, so that reads
    `f(e) == f(e)` and cannot fail. Measured: rewriting the `rate_limit` and
    `result` branches left 1156 tests passing.

    That matters more now than before. While `Agent.event` was always `None`
    this renderer was unreachable in production; it is now the sole renderer
    for every `agent:` line an operator sees and every one `events.jsonl`
    keeps, and the golden fixture excludes all of them by construction. So
    each branch is pinned to the literal line it must produce.
    """
    cases = [
        ({"type": "text", "text": "  a   b  "}, "agent: a b"),
        # The 160/120 bounds are the whole reason a cell's output is safe to
        # print: pin them, or shortening one is invisible. Measured — with
        # only the short case above, `text[:160]` -> `text[:80]` passed.
        ({"type": "text", "text": "x" * 400}, "agent: " + "x" * 160),
        (
            {"type": "tool_use", "name": "Bash", "input": {"command": "y" * 400}},
            "agent: Bash " + json.dumps({"command": "y" * 400})[:120],
        ),
        (
            {"type": "tool_use", "name": "Bash", "input": {"command": "ls"}},
            'agent: Bash {"command": "ls"}',
        ),
        ({"type": "tool_result", "is_error": False}, "agent: tool ok"),
        ({"type": "tool_result", "is_error": True}, "agent: tool error"),
        (
            {
                "type": "result",
                "subtype": "success",
                "num_turns": 3,
                "total_cost_usd": 0.5,
                "terminal_reason": None,
            },
            "agent: success in 3 turns, $0.5 (None)",
        ),
        ({"type": "rate_limit", "status": "allowed"}, "agent: rate limit allowed"),
        (
            {"type": "rate_limit", "status": "rejected", "utilization": 0.5},
            "agent: rate limit rejected, 50% used",
        ),
        ({"type": "error", "error": "boom"}, "agent: error boom"),
        (
            {"type": "system", "subtype": "thinking_tokens"},
            "agent: system thinking_tokens",
        ),
        ({"type": "unknown_to_both"}, "agent: unknown_to_both"),
    ]
    for event, expected in cases:
        assert _describe_agent_event(event) == expected, event
        # And the wrapped form an operator actually meets renders identically.
        assert (
            describe(Agent(timestamp=1.0, spec_id="x", raw=False, event=event))
            == expected
        )

    # `resets_at` renders a local clock time, so only its stable half is
    # pinned; `when`'s own formatting is covered by its call sites above.
    resets = _describe_agent_event(
        {"type": "rate_limit", "status": "rejected", "resets_at": 1_700_000_000}
    )
    assert resets.startswith("agent: rate limit rejected, resets ")
    assert resets != "agent: rate limit rejected, resets "


def test_describe_renders_whatever_it_is_handed():
    """Item 61's second half, measured when this spec was reviewed: a
    right-shaped `Baseline` and a right-shaped `rate_limit` payload both
    raised, though neither is a shape `read_log` refuses — they are values.
    `Baseline(gates=('a', 'b'), statuses=('pass',))` raised `ValueError` at
    `zip(..., strict=True)`; a `rate_limit` `resets_at` that is a string, a
    list, an integer too large for a timestamp, or `NaN` raised `TypeError`,
    `OverflowError` or `ValueError` in `when`. `describe` must tolerate
    both."""
    mismatched = Baseline(
        timestamp=1.0, spec_id="x", gates=("a", "b"), statuses=("pass",)
    )
    assert describe(mismatched) == "baseline: a=pass"

    for resets_at in ("soon", [1], 10**20, float("nan")):
        line = describe(
            Agent(
                timestamp=1.0,
                spec_id="x",
                raw=False,
                event={
                    "type": "rate_limit",
                    "status": "rejected",
                    "resets_at": resets_at,
                },
            )
        )
        assert line == "agent: rate limit rejected, resets unknown", resets_at

    # `utilization` from the same live event: an int past float range raised
    # at `:.0%`, and a huge finite float rendered a share nothing clipped.
    for used in (10**400, 1e300):
        line = describe(
            Agent(
                timestamp=1.0,
                spec_id="x",
                raw=False,
                event={"type": "rate_limit", "status": "rejected", "utilization": used},
            )
        )
        assert line.startswith("agent: rate limit rejected"), used
        assert len(line) <= len("agent: rate limit rejected, ") + 160 + len(" used")


def test_when_renders_a_readable_reset_time_in_local_time(monkeypatch):
    # Pinned to UTC+9 so local and UTC disagree on the day: a formatter that
    # returned "unknown", or used gmtime, both passed the whole suite before this.
    import time

    monkeypatch.setenv("TZ", "XXX-9")
    time.tzset()
    try:
        assert when(1755800000) == "Fri 22 Aug 03:13 local"
    finally:
        monkeypatch.undo()
        time.tzset()


def test_when_renders_each_reset_stamp_in_both_forms(monkeypatch):
    """`when` keeps two conversions. Without `now` it reads `time.localtime`,
    the host's own zone, dropping the day when the stamp falls on today and
    suffixing " local". With `now` it reads `datetime`'s own timestamp
    constructor in `now`'s own zone, always with the day and no suffix. The
    two part on `10**12`: a date in the first form, `unknown` in the
    second, since `datetime.fromtimestamp` cannot carry that year."""
    import time
    from datetime import datetime, timedelta, timezone

    monkeypatch.setenv("TZ", "XXX-9")
    time.tzset()
    try:
        naive_now = datetime(2025, 8, 22, 1, 0)
        minus7_now = datetime(2025, 8, 21, 9, 0, tzinfo=timezone(timedelta(hours=-7)))
        plus545_now = datetime(
            2025, 8, 21, 20, 0, tzinfo=timezone(timedelta(hours=5, minutes=45))
        )
        unreadable = ("unknown", "unknown", "unknown", "unknown")
        cases = [
            (
                1755800000,
                (
                    "Fri 22 Aug 03:13 local",
                    "Fri 22 Aug 03:13",
                    "Thu 21 Aug 11:13",
                    "Thu 21 Aug 23:58",
                ),
            ),
            (
                1755800000.0,
                (
                    "Fri 22 Aug 03:13 local",
                    "Fri 22 Aug 03:13",
                    "Thu 21 Aug 11:13",
                    "Thu 21 Aug 23:58",
                ),
            ),
            (10**12, ("Fri 27 Sep 10:46 local", "unknown", "unknown", "unknown")),
            (None, unreadable),
            (True, unreadable),
            (False, unreadable),
            ("soon", unreadable),
            ([1], unreadable),
            (float("nan"), unreadable),
            (10**17, unreadable),
            (10**20, unreadable),
            (10**400, unreadable),
        ]
        for stamp, expected in cases:
            actual = (
                when(stamp),
                when(stamp, now=naive_now),
                when(stamp, now=minus7_now),
                when(stamp, now=plus545_now),
            )
            assert actual == expected, stamp

        today = time.localtime()
        noon_today = time.mktime(
            (
                today.tm_year,
                today.tm_mon,
                today.tm_mday,
                12,
                0,
                0,
                today.tm_wday,
                today.tm_yday,
                today.tm_isdst,
            )
        )
        assert when(noon_today) == "12:00 local"
        naive_noon = datetime.fromtimestamp(noon_today)
        assert when(noon_today, now=naive_noon) == naive_noon.strftime("%a %d %b 12:00")
    finally:
        monkeypatch.undo()
        time.tzset()


def test_every_cell_authored_field_is_clipped():
    """Item 63: `_describe_agent_event` clipped only `text` (160) and
    `tool_use`'s input (120). `tool_use.name`, the `result` branch, the
    `error` branch, the `rate_limit` branch and the fallback clipped
    nothing, so a five-thousand-character error from a cell reached the
    terminal whole. Each is now clipped at 160, the bound `text` already
    used — `tool_use`'s json-dumped input keeps its existing 120 bound."""
    long = "x" * 5000
    clipped = "x" * 160

    assert _describe_agent_event(
        {"type": "tool_use", "name": long, "input": {}}
    ) == f"agent: {clipped} " + json.dumps({})

    assert (
        _describe_agent_event(
            {
                "type": "result",
                "subtype": long,
                "num_turns": 1,
                "total_cost_usd": 0.1,
                "terminal_reason": long,
            }
        )
        == f"agent: {clipped} in 1 turns, $0.1 ({clipped})"
    )
    # The numeric fields too: the SDK sends numbers, but the cell writes them.
    assert (
        _describe_agent_event(
            {
                "type": "result",
                "subtype": "s",
                "num_turns": long,
                "total_cost_usd": long,
                "terminal_reason": "r",
            }
        )
        == f"agent: s in {clipped} turns, ${clipped} (r)"
    )

    bounded = Agent(
        timestamp=1.0,
        spec_id="x",
        raw=False,
        line=long,
        bounded=True,
        original_chars=9000,
    )
    assert describe(bounded) == f"agent: (bounded, 9000 chars) {clipped}"

    assert (
        _describe_agent_event({"type": "error", "error": long})
        == f"agent: error {clipped}"
    )

    assert (
        _describe_agent_event({"type": "rate_limit", "status": long})
        == f"agent: rate limit {clipped}"
    )

    assert (
        _describe_agent_event({"type": long, "subtype": long})
        == f"agent: {clipped} {clipped}"
    )


def test_an_agent_payload_cannot_put_control_characters_on_a_terminal():
    """Item 63: an error event carrying an escape sequence currently clears
    the operator's screen and retitles their terminal, and `saffron watch`
    can replay that into a fresh terminal long after the run. Each character
    from U+0000 to U+001F, and U+007F, in cell-authored content is replaced
    with a space — checked directly against the new helper, and against
    every one of `Agent`'s three cell-authored shapes (`event`, raw `line`,
    bounded `line`) through `describe` itself."""
    from saffron.events import _clean  # local: kept out of the revert's collection

    for code in (*range(0x20), 0x7F):
        assert _clean(chr(code) + "A", 160) == " A"

    evil = "\x1b[2J\x1b]0;pwned\x07" + "A" * 20
    event_line = describe(
        Agent(
            timestamp=1.0,
            spec_id="x",
            raw=False,
            event={"type": "error", "error": evil},
        )
    )
    assert all(chr(code) not in event_line for code in (*range(0x20), 0x7F))
    assert "AAAAAAAAAAAAAAAAAAAA" in event_line

    # Every branch, every field a cell writes: a strip dropped from any one of
    # them must fail here, not only the three shapes above.
    hostile = "\x1b[2J\x07\x7f"
    for payload in (
        {"type": "text", "text": hostile},
        {"type": "tool_use", "name": hostile, "input": {"k": hostile}},
        {
            "type": "result",
            "subtype": hostile,
            "num_turns": hostile,
            "total_cost_usd": hostile,
            "terminal_reason": hostile,
        },
        {"type": "rate_limit", "status": hostile},
        {"type": "error", "error": hostile},
        {"type": hostile, "subtype": hostile},
        {"type": hostile, "kind": hostile},
    ):
        line = describe(Agent(timestamp=1.0, spec_id="x", raw=False, event=payload))
        assert all(chr(code) not in line for code in (*range(0x20), 0x7F)), payload

    raw_line = describe(Agent(timestamp=1.0, spec_id="x", raw=True, line="\x1bnormal"))
    assert "\x1b" not in raw_line and "normal" in raw_line

    bounded_line = describe(
        Agent(
            timestamp=1.0,
            spec_id="x",
            raw=False,
            line="\x07boom",
            bounded=True,
            original_chars=100,
        )
    )
    assert "\x07" not in bounded_line and "boom" in bounded_line


def test_a_phase_line_cannot_put_control_characters_on_a_terminal():
    """Item 63: `describe()` cleaned an `Agent` payload's control characters
    and printed a `PhaseStart`'s `detail` verbatim, though the same kind of
    cell-authored text reaches it — `plan_checkpoint`'s re-prompt lines
    among others (`not the schema, re-prompting once — {exc}`, `proposal
    refused, re-prompting once — {exc}`), where `exc` quotes an artifact a
    cell wrote. Modeled on
    `test_an_agent_payload_cannot_put_control_characters_on_a_terminal`: every
    code point from U+0000 to U+001F, and U+007F, must not reach the
    rendered line, and the surrounding text must survive."""
    # Each code point through `describe` itself, not `_clean` alone: a render
    # that stripped only ESC and BEL would pass a fixture holding only those.
    for code in (*range(0x20), 0x7F):
        line = describe(
            PhaseStart(
                timestamp=1.0,
                spec_id="x",
                phase="IMPLEMENT",
                label="PLAN",
                detail=f"re-prompting once — A{chr(code)}B",
            )
        )
        assert chr(code) not in line, hex(code)
        assert line == "PLAN: re-prompting once — A B"


def test_a_terminal_line_cannot_put_control_characters_on_a_terminal():
    """The sibling above, for `Terminal`. A rejected plan's `detail` is the
    rejection's own text, which names the paths the plan proposed. Every
    `Terminal` branch that renders cell text is covered: `plan_rejected` and
    `cut_off_no_salvage_room` through `detail`, and `ended_without_finishing`
    through the runtime's own `subtype` and `terminal_reason`."""
    for code in (*range(0x20), 0x7F):
        evil = f"A{chr(code)}B"
        lines = [
            describe(
                Terminal(
                    timestamp=1.0,
                    spec_id="x",
                    reason=reason,
                    spent_usd_est=0.1,
                    detail=evil,
                )
            )
            for reason in ("plan_rejected", "cut_off_no_salvage_room")
        ]
        # `ended_without_finishing` renders the cell's own `subtype` and
        # `terminal_reason` rather than a `detail`.
        lines.append(
            describe(
                Terminal(
                    timestamp=1.0,
                    spec_id="x",
                    reason="ended_without_finishing",
                    spent_usd_est=0.1,
                    subtype=evil,
                    terminal_reason=evil,
                )
            )
        )
        for line in lines:
            assert chr(code) not in line, (hex(code), line)
            assert "A B" in line


def test_a_phase_or_terminal_detail_is_clipped():
    """Item 63: the bound exists so a five-thousand-character validation
    error renders as one bounded line rather than whole — proven by clipping
    a `detail` longer than the bound, for both kinds that carry one, and
    checking the render actually stops there rather than merely tolerating
    a short one."""
    # local: kept out of the revert's collection
    from saffron.events import _DETAIL_BOUND

    # A distinct head, so a clip that kept the tail instead would not match.
    long_detail = "HEAD " + "x" * (_DETAIL_BOUND + 400)
    clipped = long_detail[:_DETAIL_BOUND]

    phase_line = describe(
        PhaseStart(
            timestamp=1.0,
            spec_id="x",
            phase="IMPLEMENT",
            label="PLAN",
            detail=long_detail,
        )
    )
    assert phase_line == f"PLAN: {clipped}"

    # A literal five thousand, not one built from the bound: a bound raised
    # past it would print the criterion's own example whole.
    five_thousand = PhaseStart(
        timestamp=1.0, spec_id="x", phase="IMPLEMENT", label="PLAN", detail="y" * 5000
    )
    assert len(describe(five_thousand)) < 5000

    rejected_line = describe(
        Terminal(
            timestamp=1.0,
            spec_id="x",
            reason="plan_rejected",
            spent_usd_est=0.1,
            detail=long_detail,
        )
    )
    assert rejected_line == f"PLAN: rejected, $0.10 spent — {clipped}"

    cut_off_line = describe(
        Terminal(
            timestamp=1.0,
            spec_id="x",
            reason="cut_off_no_salvage_room",
            spent_usd_est=9.0,
            detail=long_detail,
        )
    )
    assert (
        cut_off_line
        == f"budget: {clipped} with nothing committed, no room left to salvage"
    )


def test_a_teardown_detail_is_stripped_and_clipped():
    """Item 63 (deferred part): `cell_down` reports the proxy's own denials
    as a `Teardown.detail` (`proxy DENIED …`, naming a host the cell tried to
    reach), and `export_patch`'s failure detail quotes an exception — both
    cell-influenced. Every non-`start` `Teardown` line must strip control
    characters from its detail and clip it to `_DETAIL_BOUND`, the same as a
    `PhaseStart`."""
    from saffron.events import _DETAIL_BOUND

    for code in (*range(0x20), 0x7F):
        line = describe(
            Teardown(
                timestamp=1.0,
                spec_id="x",
                step="proxy_denied",
                ok=False,
                detail=f"proxy DENIED A{chr(code)}B",
            )
        )
        assert chr(code) not in line, hex(code)
        assert line == "teardown: proxy DENIED A B"

    long_detail = "HEAD " + "x" * (_DETAIL_BOUND + 400)
    clipped = long_detail[:_DETAIL_BOUND]
    clipped_line = describe(
        Teardown(
            timestamp=1.0, spec_id="x", step="network", ok=False, detail=long_detail
        )
    )
    assert clipped_line == f"teardown: {clipped}"


def test_a_preflight_detail_is_stripped_and_clipped():
    """Item 63 (deferred part): the `cell_up`, `unstacked`, and general
    `Preflight` branches all render a `detail` that can carry cell-influenced
    text — `str(gone)` from a `ParentGone` on `unstacked` and a spec-drift
    description on the general branch. `cell_up` carries only host text today
    and is driven so every branch that renders a detail stays alike. Each must
    strip control characters and clip to `_DETAIL_BOUND`."""
    from saffron.events import _DETAIL_BOUND

    branches = {
        "cell_up": "cell",
        "unstacked": "unstacked",
        "spec_drift": "preflight",
    }
    for step, prefix in branches.items():
        for code in (*range(0x20), 0x7F):
            line = describe(
                Preflight(
                    timestamp=1.0,
                    spec_id="x",
                    step=step,
                    detail=f"A{chr(code)}B",
                )
            )
            assert chr(code) not in line, (step, hex(code))
            assert line == f"{prefix}: A B", (step, line)

        long_detail = "HEAD " + "x" * (_DETAIL_BOUND + 400)
        clipped = long_detail[:_DETAIL_BOUND]
        clipped_line = describe(
            Preflight(timestamp=1.0, spec_id="x", step=step, detail=long_detail)
        )
        assert clipped_line == f"{prefix}: {clipped}"


def test_an_agent_detail_is_stripped_and_clipped():
    """Item 63 (deferred part): an `Agent` event with no cell event behind it
    at all — `implement.py`'s `the cell would not reap — {reaped.stderr…}`
    among others — carries a host `detail` that quotes cell-influenced text
    (the cell runtime's own stderr). It must strip control characters and
    clip to `_DETAIL_BOUND`, the same as a `PhaseStart`."""
    from saffron.events import _DETAIL_BOUND

    for code in (*range(0x20), 0x7F):
        line = describe(
            Agent(
                timestamp=1.0,
                spec_id="x",
                raw=False,
                detail=f"the cell would not reap — A{chr(code)}B",
            )
        )
        assert chr(code) not in line, hex(code)
        assert line == "agent: the cell would not reap — A B"

    long_detail = "HEAD " + "x" * (_DETAIL_BOUND + 400)
    clipped = long_detail[:_DETAIL_BOUND]
    clipped_line = describe(
        Agent(timestamp=1.0, spec_id="x", raw=False, detail=long_detail)
    )
    assert clipped_line == f"agent: {clipped}"


def test_findings_name_what_the_table_could_not_type():
    """Any call-site shape `FAMILIES` refuses to force into a `message: str`
    is named, not silently dropped. `SA-0436` folded the one entry this
    held into `LineLabel`, so today it holds none."""
    assert FINDINGS == ()
    for prefix, where, note in FINDINGS:
        assert prefix and where and note


def test_the_re_verify_line_is_a_typed_row_and_no_finding_is_left():
    """`SA-0436`: the one shape `FINDINGS` named now fits `LineLabel`."""
    assert "re-verify" in typing.get_args(LineLabel)
    rows = [
        f
        for f in FAMILIES
        if f.kind is PhaseStart and f.where == "phases/package.py:reverify"
    ]
    assert len(rows) == 1
    assert rows[0].prefix == "re-verify:"
    assert FINDINGS == ()


# --- The fixture's normaliser -----------------------------------------------

_IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
# Each declared network's gateway is stable, so the probe line keeps them,
# every pool /24's included, since that is where a task's own networks move.
_POOL = ipaddress.ip_network(_runtime.SUBNETS["pool"])
_GATEWAYS = {_runtime.gateway(subnet) for subnet in _runtime.SUBNETS.values()} | {
    *(_runtime.gateway(str(net)) for net in _POOL.subnets(new_prefix=24)),
}
# A stand-in for whichever pool /24 a probe line's own run claimed.
_SAMPLE_GATEWAY = _runtime.gateway(str(next(_POOL.subnets(new_prefix=24))))
_PATCH_PATH = re.compile(r"\S*/patch\.diff\b")
_PROMPT_CHARS = re.compile(r"system prompt \d+ chars")


def _normalise(line: str) -> str:
    """What the fixture's capture and its assertion both run every line
    through. Three things move between hosts and runs and nothing else does:
    the LAN address `preflight.probe_addresses()` reports (the stable gateway
    is left alone), pytest's absolute `tmp_path` ahead of `patch.diff`, and a
    system prompt's `CONTEXT.md`-dependent character count."""
    line = _IPV4.sub(
        lambda m: m.group(0) if m.group(0) in _GATEWAYS else "<LAN-ADDR>", line
    )
    line = _PATCH_PATH.sub("<TASK_DIR>/patch.diff", line)
    return _PROMPT_CHARS.sub("system prompt <N> chars", line)


def test_normalise_replaces_exactly_the_three_volatile_substrings():
    port_line = (
        f"preflight: probing 1 host ports at {_SAMPLE_GATEWAY}, 192.168.1.42; "
        "tolerating nothing"
    )
    assert _normalise(port_line) == (
        f"preflight: probing 1 host ports at {_SAMPLE_GATEWAY}, <LAN-ADDR>; "
        "tolerating nothing"
    )
    path_line = "teardown: exported 12 bytes to /tmp/xyz/out/SY-1/patch.diff"
    assert (
        _normalise(path_line) == "teardown: exported 12 bytes to <TASK_DIR>/patch.diff"
    )
    prompt_line = "IMPLEMENT: system prompt 4821 chars"
    assert _normalise(prompt_line) == "IMPLEMENT: system prompt <N> chars"
    untouched = "REVIEW: no blockers, 0 concern(s)"
    assert _normalise(untouched) == untouched
    assert _normalise(_normalise(untouched)) == _normalise(untouched)


# --- The golden fixture: driven, not typed ----------------------------------
#
# AC6. `SA-0030` and `SA-0031` are specified to trust this file, so what it
# does *not* prove is stated at the granularity that matters — the render
# branch, not the kind. A kind appearing here does not mean its branches do.
#
# Captured: `preflight:` (5 of 6 steps), `cell:`, `baseline:` (the joined
# line only), `gates: {gate}={status}` (one per gate, at baseline and each
# attempt), `PLAN: accepted`, `IMPLEMENT: system prompt`, `IMPLEMENT: N
# commit(s)`, `gates: attempt N …` (green, repair, no-progress), `REVIEW:`
# per-lens and summary, the outcome line, `teardown` and `teardown: exported
# N bytes`.
#
# Not captured, because the harness monkeypatches the agent and never touches
# a real cell: `agent:` in every form; `SCOPE:`/`SCOPE_REVIEW:`; `SALVAGE:`;
# `REPAIR:`; `REBUT:`; `unstacked:`; and every `PACKAGE:` line, which runs
# after `run_one_cell` returns.
#
# Not captured though the kind above it is — the gaps easiest to mistake for
# coverage:
#   * `Baseline`'s `aborted` variant — both driven runs have every declared
#     gate report, so the second `baseline errored in [...]` line never
#     appears. Proven only by the `describe` case above.
#   * `Attempt`'s `aborted`, `drift` and `after the rebuttal` branches.
#   * every `PLAN:` branch except `accepted`, and both `IMPLEMENT:` session
#     failures (`the session failed`, `cut off … spending one turn`).
#   * `Budget`'s stopping line and all five `Terminal` reasons.
#   * every `teardown:` line except `exported N bytes` — no `no commits`, no
#     `patch export FAILED`, no `commit subjects unreadable`, no `proxy
#     DENIED`/`FAILED`, no `survived`.


def _golden_fixture_path() -> Path:
    return Path(__file__).parent / "fixtures" / "watch-golden.txt"


def test_watch_output_matches_the_golden_fixture(monkeypatch, tmp_path):
    cell_a = _stub_the_runtime(monkeypatch, suites=([], []))
    outcome_a, _ = _drive(
        monkeypatch,
        tmp_path / "a",
        cell=cell_a,
        # The fourth lens scripted at $0.00, so the golden run's total spend
        # stays $0.50. Every other turn keeps its own default cost.
        turns=[
            _turn(_block(_PLAN)),
            _turn(),
            _turn(_block({"findings": []})),
            _turn(_block({"findings": []})),
            _turn(_block({"findings": []})),
            _turn(_block({"findings": []}), cost=0.0),
        ],
    )
    assert outcome_a.state == "READY_FOR_REVIEW"

    failing = Failure(file="a.py", code="E501", message="too long")
    cell_b = _stub_the_runtime(
        monkeypatch, suites=([], _results(failing), _results(failing))
    )
    outcome_b, _ = _drive(
        monkeypatch,
        tmp_path / "b",
        cell=cell_b,
        turns=[_turn(_block(_PLAN)), _turn(), _turn()],
    )
    assert outcome_b.state == "EXHAUSTED"

    captured = "\n".join(
        [
            "# green: PLAN -> IMPLEMENT -> gates green -> REVIEW",
            *(_normalise(line) for line in cell_a.watched),
            "",
            "# failing gate, repaired once, then no-progress -> EXHAUSTED",
            *(_normalise(line) for line in cell_b.watched),
        ]
    )
    assert captured == _golden_fixture_path().read_text().rstrip("\n")


# --- The join: `describe` against lines the fixture actually captured -------
#
# `_CASES` above are literals, typed beside the code that produces them; the
# fixture is captured from real `watch(...)` call sites. Nothing compared the
# two, so `describe` could drift from `cell/session.py` and every test here
# stayed green — measured: rewriting the `gates: attempt …` branch and its
# `_CASES` literal together passed 67 tests. That is the one drift `SA-0030`
# cannot survive, because it replaces those call sites with
# `watch(describe(event))` and its only acceptance criterion is that the
# output does not change. Asserting the line is one the fixture *carries*, and
# that `describe` reproduces it, is what ties the two halves of this spec
# together.
#
# Not joinable, and deliberately absent: the normalised lines (`<LAN-ADDR>`,
# `<N>`, `<TASK_DIR>`), where `describe` renders the real value the normaliser
# replaced.
_JOINED: tuple[tuple[Event, str], ...] = (
    (
        Preflight(
            timestamp=1.0, spec_id="x", step="proxy", detail="starting the proxy"
        ),
        "preflight: starting the proxy",
    ),
    (
        Preflight(
            timestamp=1.0,
            spec_id="x",
            step="upstream",
            detail="proxy reaches api.anthropic.com (401)",
        ),
        "preflight: proxy reaches api.anthropic.com (401)",
    ),
    (
        Preflight(
            timestamp=1.0,
            spec_id="x",
            step="critic_egress",
            detail="proxy reaches api.anthropic.com from the critic network (401)",
        ),
        "preflight: proxy reaches api.anthropic.com from the critic network (401)",
    ),
    (
        Preflight(
            timestamp=1.0,
            spec_id="x",
            step="image",
            detail="building saffron/cell:repo",
        ),
        "preflight: building saffron/cell:repo",
    ),
    (
        Preflight(
            timestamp=1.0,
            spec_id="x",
            step="cell_up",
            detail="saffron-cell-SY-1 up, worktree at bbbbbbbb",
        ),
        "cell: saffron-cell-SY-1 up, worktree at bbbbbbbb",
    ),
    (
        Baseline(
            timestamp=1.0,
            spec_id="x",
            gates=("scope", "integrity", "size", "committed", "census", "criteria"),
            statuses=("pass", "skip", "pass", "pass", "skip", "skip"),
        ),
        "baseline: scope=pass, integrity=skip, size=pass, committed=pass, "
        "census=skip, criteria=skip",
    ),
    (
        PhaseStart(
            timestamp=1.0,
            spec_id="x",
            phase="IMPLEMENT",
            label="PLAN",
            detail="accepted, sha256 976f16ce8e85",
        ),
        "PLAN: accepted, sha256 976f16ce8e85",
    ),
    (
        Attempt(
            timestamp=1.0,
            spec_id="x",
            phase="IMPLEMENT",
            attempt=1,
            commits=1,
            spent_usd_est=0.2,
        ),
        "IMPLEMENT: 1 commit(s), $0.20 spent",
    ),
    (
        Attempt(
            timestamp=1.0,
            spec_id="x",
            phase="GATE",
            attempt=1,
            commits=None,
            spent_usd_est=None,
            new_failures=0,
            decision="green",
        ),
        "gates: attempt 1, 0 new failures -> green",
    ),
    (
        Attempt(
            timestamp=1.0,
            spec_id="x",
            phase="GATE",
            attempt=1,
            commits=None,
            spent_usd_est=None,
            new_failures=1,
            decision="repair",
        ),
        "gates: attempt 1, 1 new failures -> repair",
    ),
    (
        Attempt(
            timestamp=1.0,
            spec_id="x",
            phase="GATE",
            attempt=2,
            commits=None,
            spent_usd_est=None,
            new_failures=1,
            decision="no-progress",
        ),
        "gates: attempt 2, 1 new failures -> no-progress",
    ),
    (
        PhaseStart(
            timestamp=1.0,
            spec_id="x",
            phase="REVIEW",
            label="REVIEW",
            detail="correctness: 0 blocker, 0 concern, 0 note, drop rate 0% of 0, $0.10",
        ),
        "REVIEW: correctness: 0 blocker, 0 concern, 0 note, drop rate 0% of 0, $0.10",
    ),
    (
        PhaseStart(
            timestamp=1.0,
            spec_id="x",
            phase="REVIEW",
            label="REVIEW",
            detail="contract: 0 blocker, 0 concern, 0 note, drop rate 0% of 0, $0.10",
        ),
        "REVIEW: contract: 0 blocker, 0 concern, 0 note, drop rate 0% of 0, $0.10",
    ),
    (
        PhaseStart(
            timestamp=1.0,
            spec_id="x",
            phase="REVIEW",
            label="REVIEW",
            detail="no blockers, 0 concern(s)",
        ),
        "REVIEW: no blockers, 0 concern(s)",
    ),
    (
        Teardown(timestamp=1.0, spec_id="x", step="start", ok=True),
        "teardown",
    ),
    # Appended, not inserted with the other REVIEW lines above: `census`
    # identifies a parametrized case by its positional index, and every
    # index already existed by name before this lens shipped. Slotting this
    # tuple in between `contract` and the summary line renumbered the two
    # cases after it, which reads as one test removed and one added rather
    # than as the one line actually gained.
    (
        PhaseStart(
            timestamp=1.0,
            spec_id="x",
            phase="REVIEW",
            label="REVIEW",
            detail="adequacy: 0 blocker, 0 concern, 0 note, drop rate 0% of 0, $0.10",
        ),
        "REVIEW: adequacy: 0 blocker, 0 concern, 0 note, drop rate 0% of 0, $0.10",
    ),
    # Appended: same renumbering hazard as the `adequacy` row above.
    (
        TaskOutcome(
            timestamp=1.0,
            spec_id="x",
            outcome="READY_FOR_REVIEW",
            spent_usd_est=0.5,
            session_id="sess-1",
        ),
        "READY_FOR_REVIEW: $0.50 spent, session sess-1",
    ),
    (
        TaskOutcome(
            timestamp=1.0,
            spec_id="x",
            outcome="EXHAUSTED",
            spent_usd_est=0.3,
            session_id="sess-1",
        ),
        "EXHAUSTED: $0.30 spent, session sess-1",
    ),
)


@pytest.mark.parametrize("event,line", _JOINED)
def test_describe_reproduces_a_line_the_fixture_captured(event, line):
    """AC1 + AC3, joined. The expected string must be a line the capture
    really produced — not one typed here — and `describe` must reproduce it
    exactly."""
    captured = _golden_fixture_path().read_text().splitlines()
    assert line in captured, f"not a captured line: {line!r}"
    assert describe(event) == line


def test_the_join_covers_every_captured_line_a_kind_renders():
    """A join that silently shrinks proves less each time it is edited. Every
    fixture line is either joined above, normalised, named in `FINDINGS`, or
    joined here inline as `GateResult`'s own per-gate render — not a new
    `_JOINED` row, which would pass with the source reverted (the renderer
    already exists at base)."""
    captured = [
        line
        for line in _golden_fixture_path().read_text().splitlines()
        if line and not line.startswith("#")
    ]
    joined = {line for _, line in _JOINED}
    per_gate = {
        describe(
            GateResult(
                timestamp=1.0,
                spec_id="x",
                gate=gate,
                status=status,
                against="baseline",
            )
        )
        for gate, status in (
            ("scope", "pass"),
            ("integrity", "skip"),
            ("size", "pass"),
            ("committed", "pass"),
            ("census", "skip"),
            ("criteria", "skip"),
            ("lint", "fail"),
        )
    }
    # Both cells declare no CLAUDE.md. The catch-all `Preflight` branch
    # already exists at base, so this is inline, not a new `_JOINED` row.
    no_claude_md = describe(
        Preflight(
            timestamp=1.0,
            spec_id="x",
            step="claude_md",
            detail="CLAUDE.md: none found at base_sha",
        )
    )
    # The conventions lens's own line, inline rather than a new `_JOINED`
    # row: a row inserted there renumbers every positional id after it.
    conventions_line = describe(
        PhaseStart(
            timestamp=1.0,
            spec_id="x",
            phase="REVIEW",
            label="REVIEW",
            detail="conventions: 0 blocker, 0 concern, 0 note, drop rate 0% of 0, $0.00",
        )
    )
    # The reviewed diff's own line (`SA-0375`), inline for the same reason.
    reviewed_diff_line = describe(
        PhaseStart(
            timestamp=1.0,
            spec_id="x",
            phase="REVIEW",
            label="REVIEW",
            detail=(
                "reviewed diff recorded, sha256 "
                "73886d584add3f96214d238c9bf1452c8eb756e448be5579496fb33c1c8eca04"
            ),
        )
    )
    # The failing `lint` gate's one new failure, beneath each counted line.
    beneath = describe(
        Attempt(
            timestamp=1.0,
            spec_id="x",
            phase="GATE",
            attempt=1,
            commits=None,
            spent_usd_est=None,
            new_failures=1,
            decision="repair",
            failures=("[lint] a.py:? E501: too long",),
        )
    ).splitlines()[1]
    unchecked = [
        line
        for line in captured
        if line not in joined
        and line not in per_gate
        and line != no_claude_md
        and line != conventions_line
        and line != reviewed_diff_line
        and line != beneath
        and "<" not in line
    ]
    assert unchecked == [], f"captured but joined to no kind: {unchecked}"


# --- The seam: SA-0030 drives run_one_cell for real ------------------------
#
# Everything above proves `describe()` is sufficient once an `Event` exists.
# These five drive `saffron.cell.session.run_one_cell` — the same stubbed
# runtime `tests/test_session.py` uses everywhere, no network, no cell — to
# prove something actually constructs one now.


def test_run_one_cell_with_no_emit_argument_still_prints(monkeypatch, tmp_path, capsys):
    """AC3: `cli.py` is forbidden to this spec and never passes `emit` — every
    direct caller today gets `run_one_cell`'s default, which must still print
    for the operator watching, exactly as the golden fixture's own run does."""
    cell = _stub_the_runtime(monkeypatch)
    outcome, _ledger = _drive(
        monkeypatch,
        tmp_path,
        cell=cell,
        turns=[_turn(_block(_PLAN)), _turn()],
        use_default_emit=True,
    )
    assert outcome.state == "READY_FOR_REVIEW"
    printed = capsys.readouterr().out
    assert "preflight: starting the proxy" in printed
    assert "READY_FOR_REVIEW: $0.60 spent, session sess-1" in printed


def test_events_jsonl_reproduces_what_the_terminal_printed(
    monkeypatch, tmp_path, capsys
):
    """AC4: `read_log` + `describe` reproduce the same sequence `capsys`
    captured, the task's own outcome line included."""
    cell = _stub_the_runtime(monkeypatch)
    outcome, _ledger = _drive(
        monkeypatch,
        tmp_path,
        cell=cell,
        turns=[_turn(_block(_PLAN)), _turn()],
        use_default_emit=True,
    )
    assert outcome.state == "READY_FOR_REVIEW"
    printed = [line for line in capsys.readouterr().out.split("\n") if line]
    logged = [
        line
        for event in read_log(tmp_path / "out" / "SY-1")
        for line in describe(event).split("\n")
        if line
    ]
    assert printed == logged

    # `spec_id` is written at 21 sites in `session.py` and read by no test:
    # measured, replacing every one with a wrong literal passed all 1149.
    # `describe` never renders it, so the golden fixture cannot cover it
    # either, and today the log's own path makes it redundant. `SA-0042`
    # gives `cli.py` one fan-out across a task's phases, at which point this
    # field is the only thing saying which task a row belongs to.
    assert {event.spec_id for event in read_log(tmp_path / "out" / "SY-1")} == {"SY-1"}


def test_a_gate_error_is_recorded_distinctly_from_a_gate_failure(monkeypatch, tmp_path):
    """AC6: `error` — the gate itself broke — must never blur into `fail`,
    the repo's code being wrong. `Attempt.aborted` (an errored gate) and
    `Attempt.new_failures`/`decision` (a real failure, repaired or not) are
    the two shapes `repair_loop` never lets collide on one event; this is
    what proves the *events* carry the distinction, not just the line."""
    errored: list[Event] = []
    cell = _stub_the_runtime(monkeypatch)
    _grow_the_diff_after_the_first_turn(monkeypatch, cell, big=_HIDDEN_DIFF)
    outcome, _ledger = _drive(
        monkeypatch,
        tmp_path,
        cell=cell,
        turns=[_turn(_block(_PLAN)), _turn()],
        spec=_spec(spec_type="bug"),
        policy=_INTEGRITY_POLICY,
        capture=errored,
    )
    assert outcome.state == "GATE_ERROR"
    (error_attempt,) = [e for e in errored if isinstance(e, Attempt) and e.aborted]
    assert error_attempt.aborted == ("integrity",)
    assert error_attempt.new_failures is None
    assert error_attempt.decision is None

    failing = Failure(file="a.py", code="E501", message="too long")
    failed: list[Event] = []
    cell_b = _stub_the_runtime(
        monkeypatch, suites=([], _results(failing), _results(failing))
    )
    outcome_b, _ledger_b = _drive(
        monkeypatch,
        tmp_path / "b",
        cell=cell_b,
        turns=[_turn(_block(_PLAN)), _turn(), _turn()],
        capture=failed,
    )
    assert outcome_b.state == "EXHAUSTED"
    (fail_attempt,) = [
        e for e in failed if isinstance(e, Attempt) and e.decision == "no-progress"
    ]
    assert fail_attempt.aborted == ()
    assert fail_attempt.new_failures == 1


def test_an_unwritable_event_log_does_not_abort_the_run(monkeypatch, tmp_path):
    """AC7: `EventLog.append` never raises, and neither does a disk-full
    night take the run down with it. `events.jsonl` pre-created as a
    directory breaks only the log's own write — `open(path, "a")` raises
    `IsADirectoryError`, caught by `EventLog.append`'s own `except (OSError,
    ...)` — while every other `task_dir` file the run writes is untouched."""
    cell = _stub_the_runtime(monkeypatch)
    task_dir = tmp_path / "out" / "SY-1"
    task_dir.mkdir(parents=True)
    (task_dir / "events.jsonl").mkdir()
    outcome, _ledger = _drive(
        monkeypatch,
        tmp_path,
        cell=cell,
        turns=[_turn(_block(_PLAN)), _turn()],
        use_default_emit=True,
    )
    assert outcome.state == "READY_FOR_REVIEW"
    assert (task_dir / "baseline.json").is_file()
    assert (task_dir / "plan.json").is_file()
    assert (task_dir / "events.jsonl").is_dir()


def test_no_spec_id_the_supervisor_passes_is_a_literal():
    """Third instance of one defect tonight: `repair_loop`'s `spec_id` was
    defaultable, the `run_agent` partial's was droppable, and `run_rebut`'s can
    be set to `""` with 1156 tests still green. Each was found by a different
    reviewer and patched separately.

    They share a shape — a required argument whose *value* nothing reads —
    and the events it labels are how `SA-0042`'s single fan-out will tell one
    task's rows from another's in a shared log.

    What this catches and what it does not. It catches a literal, which is the
    `run_rebut` case no driven test reaches. It does **not** catch omission, a
    wrong variable, or a default on a `def` — a default lives in a
    `FunctionDef`, not a `Call` keyword, so instance one of the three above
    would slip past it. Those are caught dynamically instead, by
    `tests/test_session.py`'s `cell.spec_ids` assertion and by
    `test_events_jsonl_reproduces_what_the_terminal_printed`. This is the
    narrow backstop for the seam neither of those drives."""
    import ast

    tree = ast.parse(Path(session.__file__).read_text())
    literals = [
        ast.unparse(kw.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        for kw in node.keywords
        if kw.arg == "spec_id" and not isinstance(kw.value, ast.Name | ast.Attribute)
    ]
    assert literals == [], f"spec_id passed as a literal: {literals}"


def test_the_supervisor_hands_the_adapter_to_the_agent_it_calls(monkeypatch, tmp_path):
    """AC8's other half, which the isolated test below cannot reach: it proves
    `_phase_watch` renders correctly, not that `session.py` threads it into
    anything. Measured — replacing `watch=` with a live no-op at all six
    `agent(...)` call sites, so every `agent:` line during PLAN, IMPLEMENT,
    SALVAGE and REPAIR vanishes from the terminal *and* `events.jsonl`, left
    218 tests passing. The golden fixture cannot catch it either: its harness
    stubs the agent and captures no `agent:` line, which its own header
    records.

    Four *calls*, not four of the six `agent(...)` sites. A green run reaches
    two of those — `plan_checkpoint`'s turn and `_drive_cell`'s IMPLEMENT turn
    — and the other two calls arrive through `review.run_review`, one per
    lens, which is a `watch=` site rather than an `agent(...)` one. SALVAGE and
    REPAIR are reached only by a failing run: `test_the_repair_seam_is_also_
    threaded` below drives one. The `REVIEW:`/`REBUT:` *lines* are covered by
    the golden fixture instead.
    """
    spoken = 'agent: Bash {"command": "ls"}'
    cell = _stub_the_runtime(monkeypatch, suites=([], []))
    outcome, _ = _drive(
        monkeypatch,
        tmp_path,
        cell=cell,
        turns=[_turn(_block(_PLAN)), _turn()],
        agent_says=spoken,
    )
    assert outcome.state == "READY_FOR_REVIEW"
    # Exact and derived: two turns plus one session per lens. A dropped seam
    # fails here, and a new lens does not.
    assert cell.watched.count(spoken) == 2 + len(review.LENSES), cell.watched


def test_the_repair_seam_is_also_threaded(monkeypatch, tmp_path):
    """The sibling above drives a green run, which never reaches the SALVAGE or
    REPAIR `agent(...)` sites. Measured: severing `watch=` at only those two
    left 1129 tests passing, so every `agent:` line during REPAIR — the phase
    an operator most needs to watch — could vanish from the terminal and the
    log unnoticed. A failing run reaches REPAIR, so it is witnessed here."""
    spoken = 'agent: Bash {"command": "pytest"}'
    failing = Failure(file="a.py", code="E501", message="too long")
    cell = _stub_the_runtime(
        monkeypatch, suites=([], _results(failing), _results(failing))
    )
    outcome, _ = _drive(
        monkeypatch,
        tmp_path,
        cell=cell,
        turns=[_turn(_block(_PLAN)), _turn(), _turn()],
        agent_says=spoken,
    )
    assert outcome.state == "EXHAUSTED"
    # The plan turn, IMPLEMENT, and one REPAIR turn per failed attempt. No
    # lens runs: REVIEW is never reached on a red loop.
    assert cell.watched.count(spoken) == 3, cell.watched


def _lines_from_cell(*raw_lines: str):
    """A minimal `exec_stream` double: hands each line to `on_line`, in order,
    then reports a clean exit — enough to drive `implement.run_agent` without
    a real cell."""

    def _exec(container, command, *, stdin_data, on_line, **kwargs):
        for line in raw_lines:
            on_line(line)
        return _runtime.Completed(0, "", "")

    return _exec


def _scripted_agent(*turns):
    """`Callable[..., implement.AttemptResult]`: one canned turn per entry, for
    driving `review.run_review`/`rebut.run_rebut` without a real agent. A
    string becomes a text turn. An `AttemptResult` passes through unchanged,
    for a caller scripting a structured turn (§5.3, backlog b-4e0868)."""
    from saffron.phases.implement import AttemptResult

    scripted = iter(turns)

    def run(container, *, prompt, options, **kwargs):
        turn = next(scripted)
        return turn if isinstance(turn, AttemptResult) else _turn(turn)

    return run


def test_the_watch_shaped_callable_phases_still_receive_does_not_raise():
    """`_phase_watch` used to recover a typed event from a line
    `phases/implement.py`, `phases/review.py` and `phases/rebut.py` had
    already rendered to prose, by matching its prefix. There is no adapter
    left to test — those three files construct `Agent`/`PhaseStart` events
    directly now, at the point the dict or the fact is still available, and
    `describe()` of what they construct is what used to be asserted here
    byte for byte. Each of the four lines below is a real call site, driven
    directly, not decoded from a hand-written string — the same "receives an
    event-shaped callable and does not raise" property this test's name
    promises, proven the other way around now that there is no longer a
    watch-shaped one to feed it (SA-0041)."""
    from saffron.agents.findings import Finding
    from saffron.phases import implement, rebut

    prompts_dir = Path(review.__file__).resolve().parents[1] / "agents" / "prompts"
    context_md = (Path(review.__file__).resolve().parents[2] / "CONTEXT.md").read_text()
    diff = "diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n"

    # "agent: (raw) ..." and "agent: Bash ..." — implement.run_agent's own
    # _consume, fed a non-JSON line and a real cell event.
    implement_captured: list[Event] = []
    implement.run_agent(
        "cell",
        prompt="p",
        options={},
        spec_id="s",
        emit=implement_captured.append,
        exec_stream=_lines_from_cell(
            "some stray stdout",
            json.dumps(
                {"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}
            ),
            json.dumps(
                {
                    "type": "result",
                    "subtype": "success",
                    "num_turns": 1,
                    "total_cost_usd": 0.1,
                    "session_id": "s1",
                    "terminal_reason": "completed",
                    "is_error": False,
                }
            ),
        ),
    )
    implement_lines = [describe(e) for e in implement_captured]
    assert "agent: (raw) some stray stdout" in implement_lines
    assert 'agent: Bash {"command": "ls"}' in implement_lines

    # "REVIEW: ..." — review.run_review's own PhaseStart, four clean lenses.
    review_captured: list[Event] = []
    review.run_review(
        "cell",
        diff=diff,
        read_head=lambda _p: None,
        spec_body="fix it",
        gates="",
        context_md=context_md,
        claude_md=None,
        prompts_dir=prompts_dir,
        max_turns=5,
        pool=review.ReviewPool(remaining=1.0, floor=0.0),
        agent=_scripted_agent(
            _block({"findings": []}),
            _block({"findings": []}),
            _block({"findings": []}),
            _block({"findings": []}),
        ),
        spec_id="s",
        emit=review_captured.append,
    )
    review_lines = [describe(e) for e in review_captured]
    assert (
        "REVIEW: correctness: 0 blocker, 0 concern, 0 note, drop rate 0% of 0, $0.10"
        in review_lines
    )

    # "REBUT: ..." — rebut.run_rebut's own PhaseStart, one fixed blocker.
    rebut_captured: list[Event] = []
    blocker = Finding(
        lens="correctness",
        severity="blocker",
        file="x.py",
        line=1,
        claim="c",
        anchored=True,
    )
    options = implement.agent_options(system_prompt="s", max_turns=5, budget_usd=1.0)
    rebut.run_rebut(
        "cell",
        blockers=[blocker],
        concerns=[],
        acceptance=[],
        options=options,
        session_id="sess-1",
        spec_body="fix it",
        context_md=context_md,
        claude_md=None,
        prompts_dir=prompts_dir,
        max_turns=5,
        budget_usd=1.0,
        head_moved=lambda: True,
        rerun_gates=lambda _session_id: None,
        critic_container=lambda: "critic-cell",
        diff=lambda _critic: diff,
        agent=_scripted_agent(
            "ok",
            _turn(
                structured_output={
                    "rebuttals": [{"finding": 1, "action": "fixed", "argument": "done"}]
                }
            ),
            _turn(
                structured_output={
                    "verdicts": [{"finding": 1, "verdict": "withdrawn", "reason": "ok"}]
                }
            ),
        ),
        spec_id="s",
        reviewed_diff=diff,
        emit=rebut_captured.append,
    )
    rebut_lines = [describe(e) for e in rebut_captured]
    assert "REBUT: 1 rebuttal(s), HEAD moved" in rebut_lines


def _identifier_watch_appears(source: str) -> bool:
    """Structural, not textual: a docstring saying `watch=` for history's
    sake (this file has several) must not make the check below pass by
    accident. `watch` as a parameter name, a call keyword, or a bare name
    reference are the only three shapes the old seam could have left behind;
    a string literal is none of them."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.arg) and node.arg == "watch":
            return True
        if isinstance(node, ast.keyword) and node.arg == "watch":
            return True
        if isinstance(node, ast.Name) and node.id == "watch":
            return True
    return False


def test_no_phase_this_spec_owns_still_takes_a_watch():
    """Every `watch(...)` in these three files is an `emit(<Event>)` now, and
    none of the three carries a `watch` parameter — checked structurally so a
    prose mention of the old name cannot pass this by accident."""
    root = Path(__file__).resolve().parents[1] / "saffron" / "phases"
    for name in ("implement.py", "review.py", "rebut.py"):
        source = (root / name).read_text()
        assert not _identifier_watch_appears(source), name


def test_the_supervisor_no_longer_adapts_events_to_prose():
    """`_phase_watch` existed only to adapt `emit` to the `watch(str)` these
    three phases used to expect. Both constructions — `plan_checkpoint`'s and
    `_drive_cell`'s — are gone along with the function itself: checked by
    attribute absence, and by a source scan so a reintroduction under the
    same name anywhere in the module still fails this, not only a call site
    this test happened to look at."""
    assert not hasattr(session, "_phase_watch")
    source = Path(session.__file__).read_text()
    assert "_phase_watch" not in source


def test_a_driven_agent_turn_logs_the_event_not_its_rendering():
    """`Agent.event` carries the parsed cell event dict verbatim again.
    `SA-0030`'s adapter was handed a string `_consume` had already rendered,
    so every per-turn line landed in `Agent.detail` as prose and `Agent.event`
    was permanently `None` — the inverse of what `events.Agent` documents.
    Driven through the real call site, not constructed by hand, so this
    fails if `_consume` ever goes back to rendering before it emits."""
    from saffron.phases import implement

    captured: list[Event] = []
    implement.run_agent(
        "cell",
        prompt="p",
        options={},
        spec_id="s",
        emit=captured.append,
        exec_stream=_lines_from_cell(
            json.dumps(
                {"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}
            ),
            json.dumps(
                {
                    "type": "result",
                    "subtype": "success",
                    "num_turns": 1,
                    "total_cost_usd": 0.1,
                    "session_id": "s1",
                    "terminal_reason": "completed",
                    "is_error": False,
                }
            ),
        ),
    )
    (tool_use,) = [
        e
        for e in captured
        if isinstance(e, Agent) and e.event and e.event.get("type") == "tool_use"
    ]
    assert tool_use.event == {
        "type": "tool_use",
        "name": "Bash",
        "input": {"command": "ls"},
    }
    assert tool_use.raw is False
    assert tool_use.detail == ""


def test_an_unknown_cell_event_kind_does_not_raise(tmp_path):
    """The runner degrades to a `passthrough`-shaped dict for a message shape
    it has never seen, rather than asserting (`test_an_unknown_message_
    passes_through_rather_than_crashing` in `test_agent_runner.py`). The host
    side has to match: an unknown `type` must still reach `describe()` and
    `EventLog.append` without raising."""
    from saffron.phases import implement

    captured: list[Event] = []
    implement.run_agent(
        "cell",
        prompt="p",
        options={},
        spec_id="s",
        emit=captured.append,
        exec_stream=_lines_from_cell(
            json.dumps({"type": "something_nobody_has_seen_before"}),
            json.dumps(
                {
                    "type": "result",
                    "subtype": "success",
                    "num_turns": 1,
                    "total_cost_usd": 0.1,
                    "session_id": "s1",
                    "terminal_reason": "completed",
                    "is_error": False,
                }
            ),
        ),
    )
    (unknown,) = [
        e
        for e in captured
        if isinstance(e, Agent)
        and e.event
        and e.event.get("type") == "something_nobody_has_seen_before"
    ]
    # Reaches the terminal without raising.
    assert "something_nobody_has_seen_before" in describe(unknown)
    # Reaches the log without raising.
    log = EventLog(tmp_path)
    log.append(unknown)
    assert not log.failed
    [loaded] = _read(tmp_path, Agent)
    assert loaded.event == unknown.event


def test_no_test_this_spec_owns_still_passes_a_watch():
    """No `watch=` remains in any test file this spec owns — the five the
    `criteria`/`tests` gate actually collects. `test_agent_runner.py` is
    cell-marked and excluded from both (`SA-0041`'s own notes), so it is
    migrated by hand rather than named here; `SA-0042` claims the other
    three the parent required this of."""
    root = Path(__file__).resolve().parent
    for name in (
        "test_implement.py",
        "test_review.py",
        "test_rebut.py",
        "test_session.py",
        "test_events.py",
    ):
        source = (root / name).read_text()
        assert not _identifier_watch_appears(source), name


def test_the_label_comment_agrees_with_phasestart_on_what_context_names():
    """`SA-0436` narrowed `PhaseStart`'s docstring (`events.py:203-205`).
    It now says only `PLAN:` is the label CONTEXT.md's plan-checkpoint
    entry names. `SALVAGE:` and `SCOPE:` stay apart by this module's own
    design instead. The comment above `LineLabel` (`events.py:81-87`)
    still claimed the wider scope, that CONTEXT.md covers all three
    together. Read as source text, not `ast`, since comments are not
    nodes it keeps. The comment must now state the same narrow scope
    the docstring states. Both must agree with CONTEXT.md's own
    `_Avoid_` line (`CONTEXT.md:377`), which names only `PLAN`."""
    from saffron import events

    source = Path(events.__file__).read_text()
    start = source.index("# The prefix a progress line actually carries")
    end = source.index("LineLabel = Literal[")
    comment = " ".join(
        line.strip().lstrip("#").strip()
        for line in source[start:end].splitlines()
        if line.strip()
    )

    phasestart_doc = PhaseStart.__doc__
    assert phasestart_doc is not None
    docstring = " ".join(phasestart_doc.split())

    context_md = (Path(review.__file__).resolve().parents[2] / "CONTEXT.md").read_text()
    (avoid_line,) = (
        line
        for line in context_md.splitlines()
        if line.startswith('_Avoid_: "the planning phase"')
    )
    assert '"PLAN"' in avoid_line
    assert "SALVAGE" not in avoid_line
    assert "SCOPE" not in avoid_line

    def sentence_with(text: str, needle: str) -> str:
        # The one sentence naming `needle`: a pronoun like "that same rule"
        # defeats a window, so only a sentence boundary names the clause.
        sentences = re.split(r"(?<=[.!?])\s+", text)
        (found,) = (s for s in sentences if needle in s)
        return found

    # Each sentence boundary below, so a swap of which clause governs
    # `PLAN` and which governs `SALVAGE`/`SCOPE` fails this.
    for text in (comment, docstring):
        assert "PLAN" in text
        assert "SALVAGE" in text
        assert "SCOPE" in text

        plan_sentence = sentence_with(text, "CONTEXT.md")
        assert "design" not in plan_sentence
        assert "module" not in plan_sentence

        design_sentence = sentence_with(text, "stay apart")
        assert "design" in design_sentence
        assert "CONTEXT.md" not in design_sentence
        # A reversal keeps "design" but ties `SALVAGE`/`SCOPE` to the rule too.
        assert "too" not in design_sentence
        assert "also" not in design_sentence
        assert "only" not in design_sentence

    assert "SA-0040" in comment
