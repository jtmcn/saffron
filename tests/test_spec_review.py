import copy
import json
from functools import partial

import pytest

from saffron.phases import implement


def _block(obj: object, *, lang: str = "json") -> str:
    return f"```{lang}\n{json.dumps(obj)}\n```"


def _fenced(body: str, *, lang: str = "json") -> str:
    """A fence around raw text, never `json.dumps`, so the criterion-5
    witness can tell the kept block apart from a re-serialized one."""
    return f"```{lang}\n{body}\n```"


def _session(text: str, *, cost: float = 0.5, error=None, resets_at=None):
    from saffron.spec_review import SpecReviewSession

    return SpecReviewSession(text=text, cost_usd=cost, error=error, resets_at=resets_at)


def _attempt(
    *,
    session_id=None,
    cost=0.0,
    num_turns=0,
    status=None,
    resets_at=None,
    structured_output=None,
    text="",
):
    """An `AttemptResult` as `run_agent` would return it. Pre-existing
    shape, never a name this spec adds, so it stays importable at module
    scope for a reverted run."""
    return implement.AttemptResult(
        session_id=session_id,
        subtype="success",
        terminal_reason=None,
        num_turns=num_turns,
        cost_usd_est=cost,
        text=text,
        is_error=False,
        bound="",
        rate_limit_status=status,
        rate_limit_resets_at=resets_at,
        structured_output=structured_output,
    )


_KILLED = object()


class _Agent:
    """Records each call and plays back one scripted outcome per call: an
    `AttemptResult` to return, an exception to raise, or `_KILLED`. The
    killed case builds the no-result-event failure from that call's own
    `last_cost_usd`, the way `run_agent` builds it."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        assert self.script, "unexpected call"
        outcome = self.script.pop(0)
        if outcome is _KILLED:
            killed = implement.AttemptResult(
                session_id=None,
                subtype="error",
                terminal_reason=None,
                num_turns=0,
                cost_usd_est=kwargs.get("last_cost_usd", 0.0),
                text="",
                is_error=True,
                bound="",
                rate_limit_status=None,
                rate_limit_resets_at=None,
                structured_output=None,
            )
            raise implement.AgentFailed("the agent produced no result event", killed)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


# A first-turn text: prose, a fenced block, then an <output> block. The
# session must never read it into `text`, its own extraction turn does.
_J_FINDING = {
    "claim": "c",
    "criterion": 1,
    "file": "f.py",
    "line": 1,
    "severity": "blocker",
    "fixes": "scope",
}
J = (
    "Some prose about the spec.\n\n"
    + _block({"findings": [_J_FINDING]})
    + "\n\n<output>\n"
    + json.dumps({"findings": [_J_FINDING]})
    + "\n</output>\n"
)

# The extraction turn's structured value, keys in the model's own order.
D = {
    "findings": [
        {
            "severity": "blocker",
            "claim": "naïve read",
            "criterion": 1,
            "file": "a.py",
            "line": 3,
            "fixes": "build",
        },
        {
            "severity": "note",
            "claim": "the title runs long",
            "criterion": None,
            "file": None,
            "line": None,
            "fixes": None,
        },
    ]
}

# `D`, with each finding's own keys in reverse order. Validating it still
# gives back `D`'s order, because a model normalizes to its own fields.
V = {"findings": [dict(reversed(list(f.items()))) for f in D["findings"]]}

# A second-turn text: prose, an <output> block, then a fenced json block.
# Each block holds one scope blocker, and each parses on its own.
T = (
    "Some review prose.\n\n"
    "<output>\n"
    + json.dumps({"findings": [_J_FINDING]})
    + "\n</output>\n\n"
    + _block({"findings": [_J_FINDING]})
)

# The host's own serialization of `D`: what a clean extraction turn gives.
F = "```json\n" + json.dumps(D, indent=2, ensure_ascii=False) + "\n```\n"

# `V`, dumped as a plain JSON string rather than validated as a value.
S = json.dumps(V)

# What the criteria 1, 2 and 5 witnesses pass `run_spec_review`. Each helper
# imports this spec's names inside its body, so a reverted run skips no test.
_CONTAINER = "c-1"
_SYSTEM_PROMPT = "sys"
_PROMPT = "p"


def _first_options():
    from saffron.spec_review import (
        SPEC_REVIEW_BUDGET_USD,
        SPEC_REVIEW_MAX_TURNS,
        SPEC_SESSION_TOOLS,
    )

    return implement.agent_options(
        system_prompt=_SYSTEM_PROMPT,
        max_turns=SPEC_REVIEW_MAX_TURNS,
        budget_usd=SPEC_REVIEW_BUDGET_USD,
        tools=SPEC_SESSION_TOOLS,
    )


def _extract_options():
    from saffron.spec_review import SPEC_REVIEW_EXTRACT_BUDGET_USD, SPEC_REVIEW_FORMAT

    return _first_options() | {
        "max_budget_usd": SPEC_REVIEW_EXTRACT_BUDGET_USD,
        "output_format": SPEC_REVIEW_FORMAT,
    }


def _run(double):
    from saffron.spec_review import run_spec_review

    return run_spec_review(
        _CONTAINER, system_prompt=_SYSTEM_PROMPT, prompt=_PROMPT, agent=double
    )


def _first(**overrides):
    return _attempt(
        **{"text": J, "cost": 0.5, "session_id": "s-1", "num_turns": 7} | overrides
    )


def _second(**overrides):
    base = {
        "text": T,
        "cost": 0.25,
        "session_id": "s-2",
        "num_turns": 2,
        "structured_output": V,
    }
    return _attempt(**base | overrides)


def _assert_first_call(double):
    args, kwargs = double.calls[0]
    assert args == (_CONTAINER,)
    assert kwargs == {"prompt": _PROMPT, "options": _first_options()}


def test_a_spec_review_routes_on_the_severities_in_its_last_json_block(monkeypatch):
    from saffron import spec_review as sr

    finding = {"claim": "c", "criterion": 1, "file": "f.py", "line": 1}

    rows = [
        (_session(_block({"findings": []})), "run"),
        (_session(_block({"findings": [{**finding, "severity": "note"}]})), "run"),
        (
            _session(
                _block(
                    {
                        "findings": [
                            {**finding, "severity": "concern", "fixes": "witness"}
                        ]
                    }
                )
            ),
            "revise",
        ),
        (
            _session(
                _block(
                    {
                        "findings": [
                            {**finding, "severity": "blocker", "fixes": "scope"},
                            {**finding, "severity": "blocker", "fixes": "build"},
                            {**finding, "severity": "blocker", "fixes": "witness"},
                        ]
                    }
                )
            ),
            "escalate",
        ),
        (
            _session(
                _block(
                    {
                        "findings": [
                            {**finding, "severity": "blocker", "fixes": None},
                            {**finding, "severity": "blocker"},
                        ]
                    }
                )
            ),
            "escalate",
        ),
        (
            _session(
                _block(
                    {"findings": [{**finding, "severity": "note", "evidence": "extra"}]}
                )
            ),
            "run",
        ),
        (_session(_block({"findings": []}), error="boom"), "error"),
        (_session("no fence here at all"), "error"),
        (_session(_block({"findings": []}, lang="text")), "error"),
        (_session("```json\nnot json at all\n```"), "error"),
        (_session(_block([{**finding, "severity": "blocker"}])), "error"),
        (_session(_block({"nope": []})), "error"),
        (_session(_block({"findings": ""})), "error"),
        (_session(_block({"findings": [{**finding, "severity": "Blocker"}]})), "error"),
        (
            _session(_block({"findings": [{**finding, "severity": "critical"}]})),
            "error",
        ),
        (
            _session(
                _block(
                    {
                        "findings": [
                            {**finding, "severity": "blocker", "fixes": "rewrite"}
                        ]
                    }
                )
            ),
            "error",
        ),
        (
            _session(
                _block(
                    {
                        "findings": [
                            {**finding, "severity": "concern", "fixes": "rewrite"}
                        ]
                    }
                )
            ),
            "error",
        ),
        (
            _session(_block({"findings": [{**finding, "severity": "note"}, "nope"]})),
            "error",
        ),
        (
            _session(
                _block(
                    {
                        "findings": [
                            {
                                "severity": "note",
                                "criterion": 1,
                                "file": "f",
                                "line": 1,
                            }
                        ]
                    }
                )
            ),
            "error",
        ),
        (
            _session(
                _block({"findings": [{**finding, "severity": "blocker"}]})
                + "\n"
                + _block({"findings": []})
            ),
            "run",
        ),
        (
            _session(
                _block({"findings": []})
                + "\n"
                + _block({"findings": [{**finding, "severity": "blocker"}]})
            ),
            "escalate",
        ),
        (
            _session(
                _block({"findings": [{**finding, "severity": "blocker"}]}),
                resets_at=1893456000,
            ),
            "wait",
        ),
        (
            _session("no fence here at all", error="boom", resets_at=1893456000),
            "wait",
        ),
    ]

    for session, expected in rows:
        review = sr.read_spec_review(session)
        assert sr.spec_review_route(review) == expected
        assert review.cost_usd == 0.5

    first, second = rows[0][0], rows[1][0]
    assert sr.read_spec_review(first).cost_usd == 0.5
    assert sr.read_spec_review(second).cost_usd == 0.5

    concern_review = sr.read_spec_review(rows[2][0])
    assert concern_review.findings[0].fixes == "witness"

    mid_claim = _session(
        _block(
            {
                "findings": [
                    {
                        **finding,
                        "severity": "note",
                        "claim": "output shows ``` embedded",
                    }
                ]
            }
        )
    )
    assert sr.spec_review_route(sr.read_spec_review(mid_claim)) == "run"

    assert sr.SPEC_REVIEW_TAGS == ("scope", "build", "witness")
    assert isinstance(sr.SPEC_REVIEW_TAGS, tuple)

    monkeypatch.setattr(sr, "SPEC_REVIEW_TAGS", (*sr.SPEC_REVIEW_TAGS, "rewrite"))
    patched = _session(
        _block({"findings": [{**finding, "severity": "blocker", "fixes": "rewrite"}]})
    )
    assert sr.spec_review_route(sr.read_spec_review(patched)) == "escalate"


def test_a_build_or_witness_blocker_and_a_witness_concern_route_to_a_revision(
    monkeypatch,
):
    """`spec_review_route`'s new `revise` outcome: a blocker whose `fixes`
    is every one `build` or `witness`, or any `concern` tagged
    `witness`. A blocker with any other tag, present anywhere, still
    escalates. A concern or a note tagged anything else still runs."""
    from saffron import spec_review as sr

    def _finding(severity: str, fixes, **over) -> dict:
        finding = {
            "severity": severity,
            "claim": "x",
            "criterion": 1,
            "file": "a.py",
            "line": 1,
        }
        if fixes != "__none__":
            finding["fixes"] = fixes
        finding.update(over)
        return finding

    def _b(fixes="__none__", **over) -> dict:
        return _finding("blocker", fixes, **over)

    def _c(fixes, **over) -> dict:
        return _finding("concern", fixes, **over)

    def _route(findings, **session_kwargs):
        session = _session(_block({"findings": findings}), **session_kwargs)
        return sr.spec_review_route(sr.read_spec_review(session))

    assert _route([_b("build")]) == "revise"
    assert _route([_b("witness")]) == "revise"
    assert _route([_b("build"), _b("witness")]) == "revise"
    assert _route([_b("build"), _b("scope")]) == "escalate"
    assert _route([_b("scope"), _b("witness")]) == "escalate"
    assert _route([_b("witness"), _b(None)]) == "escalate"
    assert _route([_b("build"), _b()]) == "escalate"

    monkeypatch.setattr(sr, "SPEC_REVIEW_TAGS", (*sr.SPEC_REVIEW_TAGS, "rewrite"))
    assert _route([_b("rewrite")]) == "escalate"

    assert _route([_c("witness")]) == "revise"
    assert _route([_c("build")]) == "run"
    assert _route([_c("scope")]) == "run"
    assert _route([_c(None)]) == "run"
    assert _route([_c(None, claim="Unmeasured: criterion 2's arrangement")]) == "run"
    assert _route([_finding("note", "witness")]) == "run"

    assert _route([_c("witness"), _b("build")]) == "revise"
    assert _route([_c("witness"), _b("scope")]) == "escalate"
    assert _route([_b(None), _c("witness")]) == "escalate"
    assert _route([_b("build"), _c(None), _finding("note", "__none__")]) == "revise"
    assert _route([_b("witness"), _c("scope")]) == "revise"
    assert (
        _route([_c("witness"), _c("scope"), _finding("note", "__none__")]) == "revise"
    )
    assert _route([_c("witness"), _c("__none__")]) == "revise"

    assert _route([_b("build")], resets_at=1893456000) == "wait"
    assert _route([_c("witness")], resets_at=1893456000) == "wait"
    assert _route([_b("build")], error="boom") == "error"
    assert _route([_c("witness")], error="boom") == "error"


def test_a_spec_review_carries_its_last_json_block_and_its_hash():
    from saffron.agents.artifacts import hash_artifact
    from saffron.spec_review import read_spec_review

    # Two spaces after the colon, so a block serialised again through
    # `json.dumps` reads differently from the text kept here.
    clean = '{"findings":  []}'
    blocker = (
        '{"findings": [{"severity": "blocker", "claim": "c", '
        '"criterion": 1, "file": "f", "line": 1}]}'
    )

    rows = [
        (_session(_fenced(clean)), clean),
        (_session(_fenced(blocker)), blocker),
        (_session(_fenced(clean), error="boom"), clean),
        (_session(_fenced(clean), resets_at=1893456000), clean),
        (_session(_fenced(blocker) + "\n" + _fenced(clean)), clean),
        (_session(_fenced(clean, lang="text")), None),
        (_session("no fence here at all"), None),
        (_session(_fenced("not json")), "not json"),
        (_session(_fenced(f"\n  {clean}  \n")), clean),
    ]

    for session, expected in rows:
        review = read_spec_review(session)
        assert review.block == expected
        expected_hash = hash_artifact(expected) if expected is not None else None
        assert review.block_sha256 == expected_hash


def test_a_spec_review_session_returns_a_rejected_window_as_a_reset_time():
    from saffron.spec_review import (
        SPEC_REVIEW_BUDGET_USD,
        SPEC_REVIEW_EXTRACT_BUDGET_USD,
        SPEC_REVIEW_MAX_TURNS,
        SPEC_REVIEW_SESSION_USD,
        SPEC_REVIEW_TIMEOUT_S,
        SPEC_SESSION_TOOLS,
        UNREADABLE_RESET,
        SpecReviewSession,
    )

    assert SPEC_REVIEW_MAX_TURNS == 150
    assert SPEC_REVIEW_BUDGET_USD == 6.0
    assert SPEC_REVIEW_EXTRACT_BUDGET_USD == 1.5
    assert SPEC_REVIEW_SESSION_USD == 9.0
    assert SPEC_REVIEW_TIMEOUT_S == 1800.0
    assert UNREADABLE_RESET == 1
    assert sorted(SPEC_SESSION_TOOLS) == ["Bash", "Glob", "Grep", "Read"]

    def _assert_one_call(double):
        assert len(double.calls) == 1
        _assert_first_call(double)
        assert "output_format" not in double.calls[0][1]["options"]

    # Returned, rejected.
    double = _Agent(
        [
            _attempt(
                text=J,
                cost=0.25,
                status="rejected",
                resets_at=1755800000,
                session_id="s-1",
                num_turns=7,
            )
        ]
    )
    result = _run(double)
    _assert_one_call(double)
    assert result == SpecReviewSession(
        text="",
        cost_usd=0.25,
        error=None,
        resets_at=1755800000,
        session_id="s-1",
        num_turns=7,
    )
    assert type(result.resets_at) is int

    # Raised, rejected, a huge but clean reset.
    double = _Agent(
        [
            implement.AgentFailed(
                "api_error",
                _attempt(
                    status="rejected",
                    resets_at=10**20,
                    cost=0.125,
                    session_id="s-1",
                    num_turns=3,
                ),
            )
        ]
    )
    result = _run(double)
    _assert_one_call(double)
    assert result == SpecReviewSession(
        text="",
        cost_usd=0.125,
        error=None,
        resets_at=10**20,
        session_id="s-1",
        num_turns=3,
    )
    assert type(result.resets_at) is int

    # The same, but the reset is unreadable or at or below 0.
    for bad_reset in (None, "soon", True, 1755800000.0, 0, -5):
        double = _Agent(
            [
                implement.AgentFailed(
                    "api_error",
                    _attempt(
                        status="rejected",
                        resets_at=bad_reset,
                        cost=0.125,
                        session_id="s-1",
                        num_turns=3,
                    ),
                )
            ]
        )
        result = _run(double)
        _assert_one_call(double)
        assert result == SpecReviewSession(
            text="",
            cost_usd=0.125,
            error=None,
            resets_at=UNREADABLE_RESET,
            session_id="s-1",
            num_turns=3,
        )
        assert type(result.resets_at) is int

    # Raised, not rejected, with an attempt.
    double = _Agent(
        [
            implement.AgentFailed(
                "idle bound",
                _attempt(text=J, cost=0.0625, session_id="s-1", num_turns=7),
            )
        ]
    )
    result = _run(double)
    _assert_one_call(double)
    assert result == SpecReviewSession(
        text="",
        cost_usd=0.0625,
        error="idle bound",
        resets_at=None,
        session_id="s-1",
        num_turns=7,
    )

    # Raised, with no attempt at all.
    double = _Agent([implement.AgentFailed("no result")])
    result = _run(double)
    _assert_one_call(double)
    assert result == SpecReviewSession(
        text="",
        cost_usd=0.0,
        error="no result",
        resets_at=None,
        session_id=None,
        num_turns=0,
    )

    # Any other exception propagates.
    double = _Agent([RuntimeError("runner died")])
    with pytest.raises(RuntimeError):
        _run(double)
    assert len(double.calls) == 1


def test_a_spec_review_extraction_turn_is_capped_at_a_dollar_fifty():
    """`SPEC_REVIEW_EXTRACT_BUDGET_USD` is 1.5, up from 1.0, and
    `SPEC_REVIEW_SESSION_USD` is still the review budget plus twice that
    cap, so 9.0 (b-298b1c). Every extraction turn a spec review sends
    carries `max_budget_usd` 1.5. The review turn keeps its own 6.0.
    Checked against the literals, never the constants themselves, across
    the first extraction turn, the refused-value re-ask and the
    raised-turn re-ask."""
    from saffron.spec_review import SPEC_REVIEW_EXTRACT_PROMPT, SPEC_REVIEW_SESSION_USD

    assert SPEC_REVIEW_SESSION_USD == 9.0

    def _options_at(double, i):
        return double.calls[i][1]["options"]

    # First extraction turn, then a refused value re-asked clean.
    double = _Agent([_first(), _second(structured_output=S), _second()])
    result = _run(double)
    assert len(double.calls) == 3
    assert _options_at(double, 0)["max_budget_usd"] == 6.0
    assert _options_at(double, 1)["max_budget_usd"] == 1.5
    assert _options_at(double, 2)["max_budget_usd"] == 1.5
    assert double.calls[1][1]["prompt"] == SPEC_REVIEW_EXTRACT_PROMPT
    assert result.error is None
    assert result.cost_usd == 1.0

    # First extraction turn raises, re-asked clean.
    double = _Agent(
        [
            _first(),
            implement.AgentFailed(
                "cut", _attempt(cost=0.25, session_id="s-2", num_turns=2)
            ),
            _second(),
        ]
    )
    result = _run(double)
    assert len(double.calls) == 3
    assert _options_at(double, 0)["max_budget_usd"] == 6.0
    assert _options_at(double, 1)["max_budget_usd"] == 1.5
    assert _options_at(double, 2)["max_budget_usd"] == 1.5
    assert result.error is None
    assert result.cost_usd == 1.0


def test_a_spec_review_returns_its_tags_from_a_separate_extraction_turn():
    from saffron.spec_review import (
        SPEC_REVIEW_EXTRACT_PROMPT,
        SPEC_REVIEW_FORMAT,
        SpecReviewSession,
        _SpecReviewFindings,
    )

    def _assert_second_call(double, *, last_cost_usd=0.5):
        args, kwargs = double.calls[1]
        assert args == (_CONTAINER,)
        assert kwargs == {
            "prompt": SPEC_REVIEW_EXTRACT_PROMPT,
            "options": _extract_options(),
            "resume": "s-1",
            "last_cost_usd": last_cost_usd,
        }

    # First status none, second returns.
    double = _Agent([_first(), _second()])
    result = _run(double)
    assert len(double.calls) == 2
    _assert_first_call(double)
    _assert_second_call(double)
    assert result == SpecReviewSession(
        text=F,
        cost_usd=0.75,
        error=None,
        resets_at=None,
        session_id="s-2",
        num_turns=9,
    )
    assert "scope" not in result.text

    # First status allowed, reset 9, the same second turn.
    double = _Agent([_first(status="allowed", resets_at=9), _second()])
    result = _run(double)
    assert len(double.calls) == 2
    _assert_second_call(double)
    assert result == SpecReviewSession(
        text=F,
        cost_usd=0.75,
        error=None,
        resets_at=None,
        session_id="s-2",
        num_turns=9,
    )

    # Second returns V with its first finding's `fixes` retagged.
    v_typo = copy.deepcopy(V)
    v_typo["findings"][0]["fixes"] = "typo"
    d_typo = copy.deepcopy(D)
    d_typo["findings"][0]["fixes"] = "typo"
    f_typo = "```json\n" + json.dumps(d_typo, indent=2, ensure_ascii=False) + "\n```\n"
    double = _Agent([_first(), _second(structured_output=v_typo)])
    result = _run(double)
    assert len(double.calls) == 2
    assert result == SpecReviewSession(
        text=f_typo,
        cost_usd=0.75,
        error=None,
        resets_at=None,
        session_id="s-2",
        num_turns=9,
    )
    assert "scope" not in result.text

    # Second returns with no session_id.
    double = _Agent([_first(), _second(session_id=None)])
    result = _run(double)
    assert len(double.calls) == 2
    assert result == SpecReviewSession(
        text=F,
        cost_usd=0.75,
        error=None,
        resets_at=None,
        session_id="s-1",
        num_turns=9,
    )

    # First returns no session_id: no second call.
    double = _Agent([_first(session_id=None)])
    result = _run(double)
    assert len(double.calls) == 1
    _assert_first_call(double)
    assert result == SpecReviewSession(
        text="",
        cost_usd=0.5,
        error="no session to extract from",
        resets_at=None,
        session_id=None,
        num_turns=7,
    )

    # Second returns rejected, reset 9.
    double = _Agent([_first(), _second(status="rejected", resets_at=9)])
    result = _run(double)
    assert len(double.calls) == 2
    _assert_second_call(double)
    assert result == SpecReviewSession(
        text="", cost_usd=0.75, error=None, resets_at=9, session_id="s-2", num_turns=9
    )
    assert type(result.resets_at) is int

    # Second returns rejected, reset -5.
    double = _Agent([_first(), _second(status="rejected", resets_at=-5)])
    result = _run(double)
    assert len(double.calls) == 2
    assert result == SpecReviewSession(
        text="", cost_usd=0.75, error=None, resets_at=1, session_id="s-2", num_turns=9
    )

    # Second raises AgentFailed("api_error"), rejected, reset "soon".
    double = _Agent(
        [
            _first(),
            implement.AgentFailed(
                "api_error",
                _attempt(
                    status="rejected",
                    resets_at="soon",
                    cost=0.25,
                    session_id="s-2",
                    num_turns=2,
                ),
            ),
        ]
    )
    result = _run(double)
    assert len(double.calls) == 2
    _assert_second_call(double)
    assert result == SpecReviewSession(
        text="", cost_usd=0.75, error=None, resets_at=1, session_id="s-2", num_turns=9
    )

    def _assert_third_call_after_raise(double, *, resume, last_cost_usd, message):
        args, kwargs = double.calls[2]
        assert args == (_CONTAINER,)
        assert kwargs == {
            "prompt": f"{message}\n\n{SPEC_REVIEW_EXTRACT_PROMPT}",
            "options": _extract_options(),
            "resume": resume,
            "last_cost_usd": last_cost_usd,
        }

    # Second raises AgentFailed("cut") with an attempt, third returns clean.
    double = _Agent(
        [
            _first(),
            implement.AgentFailed(
                "cut", _attempt(cost=0.25, session_id="s-2", num_turns=2)
            ),
            _second(),
        ]
    )
    result = _run(double)
    assert len(double.calls) == 3
    _assert_third_call_after_raise(
        double, resume="s-2", last_cost_usd=0.5, message="cut"
    )
    assert result == SpecReviewSession(
        text=F,
        cost_usd=1.0,
        error=None,
        resets_at=None,
        session_id="s-2",
        num_turns=11,
    )

    # Second raises AgentFailed("gone") with no attempt, third returns clean.
    double = _Agent([_first(), implement.AgentFailed("gone"), _second()])
    result = _run(double)
    assert len(double.calls) == 3
    _assert_third_call_after_raise(
        double, resume="s-1", last_cost_usd=0.5, message="gone"
    )
    assert result == SpecReviewSession(
        text=F,
        cost_usd=0.75,
        error=None,
        resets_at=None,
        session_id="s-2",
        num_turns=9,
    )

    # Second is the killed turn, third returns clean.
    double = _Agent([_first(), _KILLED, _second()])
    result = _run(double)
    assert len(double.calls) == 3
    _assert_second_call(double)
    _assert_third_call_after_raise(
        double,
        resume="s-1",
        last_cost_usd=0.5,
        message="the agent produced no result event",
    )
    assert result == SpecReviewSession(
        text=F,
        cost_usd=1.25,
        error=None,
        resets_at=None,
        session_id="s-2",
        num_turns=9,
    )

    # First at cost 4.0, second the killed turn: `last_cost_usd` caps at
    # 1.5, then a third turn returns clean.
    double = _Agent([_first(cost=4.0), _KILLED, _second()])
    result = _run(double)
    assert len(double.calls) == 3
    _assert_second_call(double, last_cost_usd=1.5)
    _assert_third_call_after_raise(
        double,
        resume="s-1",
        last_cost_usd=1.5,
        message="the agent produced no result event",
    )
    assert result == SpecReviewSession(
        text=F,
        cost_usd=5.75,
        error=None,
        resets_at=None,
        session_id="s-2",
        num_turns=9,
    )

    # Second raises an exception the module does not know about.
    double = _Agent([_first(), RuntimeError("boom")])
    with pytest.raises(RuntimeError):
        _run(double)
    assert len(double.calls) == 2

    # The schema itself.
    root = _SpecReviewFindings.model_json_schema()
    assert {"type": "json_schema", "schema": root} == SPEC_REVIEW_FORMAT
    assert root["type"] == "object"
    assert root["required"] == ["findings"]
    assert root["additionalProperties"] is False
    items = root["properties"]["findings"]["items"]
    ref = items["$ref"].removeprefix("#/$defs/")
    finding_schema = root["$defs"][ref]
    field_order = ["severity", "claim", "criterion", "file", "line", "fixes"]
    assert list(finding_schema["properties"]) == field_order
    assert finding_schema["required"] == field_order
    assert finding_schema["additionalProperties"] is False
    assert finding_schema["properties"]["severity"]["enum"] == [
        "blocker",
        "concern",
        "note",
    ]
    for name in ("criterion", "file", "line", "fixes"):
        any_of = finding_schema["properties"][name]["anyOf"]
        assert {"type": "null"} in any_of
    fixes_schema = json.dumps(finding_schema["properties"]["fixes"])
    assert "enum" not in fixes_schema
    assert "const" not in fixes_schema


def test_a_spec_review_re_asks_once_when_its_extraction_turn_raises():
    """A raised, non-rate-limited first extraction turn gets the one
    re-ask a refused value already gets. It resumes the latest session
    id with the raise's message, a blank line and the extraction
    prompt, floored at the first turn's own floor. A clean re-ask
    returns its findings, cost and turns summed, the raised turn's
    model named. A re-ask that raises or is refused returns an error.
    A rejected window on the re-ask, raised or returned, returns its
    reset. No failure earns a third turn. A rate-limited raise, or a
    rejected window, on the first turn still returns the reset with
    no re-ask."""
    from dataclasses import replace
    from typing import NamedTuple

    from saffron.spec_review import SPEC_REVIEW_EXTRACT_PROMPT, SpecReviewSession

    def _named(attempt, model):
        return replace(attempt, model=model)

    def _check_reask_call(double, *, resume, last_cost_usd, message):
        args, kwargs = double.calls[2]
        assert args == (_CONTAINER,)
        assert kwargs == {
            "prompt": f"{message}\n\n{SPEC_REVIEW_EXTRACT_PROMPT}",
            "options": _extract_options(),
            "resume": resume,
            "last_cost_usd": last_cost_usd,
        }

    class _Shape(NamedTuple):
        message: str
        sid_after: str
        cost_after: float
        turns_after: int
        model_after: str | None

    # The three shapes a raised, non-rate-limited first extraction turn
    # can take, and the state `_measure` leaves after each.
    shapes = [
        (
            lambda: implement.AgentFailed(
                "cut",
                _named(_attempt(cost=0.25, session_id="s-2", num_turns=2), "m-2"),
            ),
            _Shape(
                message="cut",
                sid_after="s-2",
                cost_after=0.75,
                turns_after=9,
                model_after="m-2",
            ),
        ),
        (
            lambda: implement.AgentFailed("gone"),
            _Shape(
                message="gone",
                sid_after="s-1",
                cost_after=0.5,
                turns_after=7,
                model_after=None,
            ),
        ),
        (
            lambda: _KILLED,
            _Shape(
                message="the agent produced no result event",
                sid_after="s-1",
                cost_after=1.0,
                turns_after=7,
                model_after=None,
            ),
        ),
    ]

    for raise_outcome, state in shapes:
        message = state.message
        sid_after = state.sid_after
        cost_after = state.cost_after
        turns_after = state.turns_after
        model_after = state.model_after

        # 1: a clean re-ask returns its findings, summed over all three turns.
        double = _Agent([_first(), raise_outcome(), _second()])
        result = _run(double)
        assert len(double.calls) == 3
        _check_reask_call(double, resume=sid_after, last_cost_usd=0.5, message=message)
        assert result == SpecReviewSession(
            text=F,
            cost_usd=cost_after + 0.25,
            error=None,
            resets_at=None,
            session_id="s-2",
            num_turns=turns_after + 2,
            model=model_after,
        )

        # 2: a re-ask that raises, not rate-limited, returns an error.
        double = _Agent(
            [
                _first(),
                raise_outcome(),
                implement.AgentFailed(
                    "also cut", _attempt(cost=0.1, session_id="s-3", num_turns=1)
                ),
            ]
        )
        result = _run(double)
        assert len(double.calls) == 3
        assert result == SpecReviewSession(
            text="",
            cost_usd=cost_after + 0.1,
            error="also cut",
            resets_at=None,
            session_id="s-3",
            num_turns=turns_after + 1,
            model=model_after,
        )

        # 3: a re-ask that is refused returns an error, no fourth call.
        double = _Agent([_first(), raise_outcome(), _second(structured_output=S)])
        result = _run(double)
        assert len(double.calls) == 3
        assert result.text == ""
        assert result.error is not None and result.error.startswith("not the schema: ")
        assert result.cost_usd == cost_after + 0.25
        assert result.resets_at is None
        assert result.session_id == "s-2"
        assert result.num_turns == turns_after + 2
        assert result.model == model_after

        # 4: a re-ask raised with a rejected window returns its reset.
        double = _Agent(
            [
                _first(),
                raise_outcome(),
                implement.AgentFailed(
                    "api_error",
                    _attempt(
                        status="rejected",
                        resets_at="soon",
                        cost=0.1,
                        session_id="s-3",
                        num_turns=1,
                    ),
                ),
            ]
        )
        result = _run(double)
        assert len(double.calls) == 3
        assert result == SpecReviewSession(
            text="",
            cost_usd=cost_after + 0.1,
            error=None,
            resets_at=1,
            session_id="s-3",
            num_turns=turns_after + 1,
            model=model_after,
        )

        # 5: a re-ask returned rejected, not raised, returns its reset.
        double = _Agent(
            [_first(), raise_outcome(), _second(status="rejected", resets_at=9)]
        )
        result = _run(double)
        assert len(double.calls) == 3
        assert result == SpecReviewSession(
            text="",
            cost_usd=cost_after + 0.25,
            error=None,
            resets_at=9,
            session_id="s-2",
            num_turns=turns_after + 2,
            model=model_after,
        )

    # A rate-limited raise on the first extraction turn still returns the
    # reset with no re-ask.
    double = _Agent(
        [
            _first(),
            implement.AgentFailed(
                "api_error",
                _attempt(
                    status="rejected",
                    resets_at="soon",
                    cost=0.25,
                    session_id="s-2",
                    num_turns=2,
                ),
            ),
        ]
    )
    result = _run(double)
    assert len(double.calls) == 2
    assert result == SpecReviewSession(
        text="", cost_usd=0.75, error=None, resets_at=1, session_id="s-2", num_turns=9
    )

    # A rejected window returned, not raised, on the first extraction turn
    # still returns the reset with no re-ask.
    double = _Agent([_first(), _second(status="rejected", resets_at=9)])
    result = _run(double)
    assert len(double.calls) == 2
    assert result == SpecReviewSession(
        text="", cost_usd=0.75, error=None, resets_at=9, session_id="s-2", num_turns=9
    )

    # A review turn of $4.00 shows the re-ask's floor capped at 1.5.
    double = _Agent([_first(cost=4.0), implement.AgentFailed("gone"), _second()])
    result = _run(double)
    assert len(double.calls) == 3
    _check_reask_call(double, resume="s-1", last_cost_usd=1.5, message="gone")
    assert result == SpecReviewSession(
        text=F,
        cost_usd=4.25,
        error=None,
        resets_at=None,
        session_id="s-2",
        num_turns=9,
    )


def test_a_spec_review_whose_extraction_fails_keeps_its_review_text(tmp_path):
    """`run_spec_review`'s `keep_dir` keeps the review turn's text,
    redacted with no token, as `review-<sha256 hex>.md` under
    `keep_dir`, made when missing. It keeps nothing but for a return
    whose error comes after the review turn itself returned. That
    error is renamed `<old>; review text kept at <dir name>/<file
    name>`, relative to `out_dir`, never absolute. An `OSError` on the
    write instead renames it `<old>; review text not kept: <exc>` and
    raises nothing. A clean extraction keeps nothing. So does a
    rejected window on any extraction turn, and the review turn's own
    raise or reset before it returns. `keep_dir=None` keeps nothing."""
    from saffron import credentials
    from saffron.agents.artifacts import hash_artifact
    from saffron.spec_review import run_spec_review

    _TOKEN = "ghp_" + "a" * 20
    _TEXT = J + f"\nleaked: {_TOKEN}\n"

    def _run_keep(script, keep_dir):
        return run_spec_review(
            _CONTAINER,
            system_prompt=_SYSTEM_PROMPT,
            prompt=_PROMPT,
            agent=_Agent(script),
            keep_dir=keep_dir,
        )

    def _expect_file(keep_dir):
        redacted, kinds = credentials.redact(_TEXT, token=None)
        assert "a GitHub token" in kinds
        assert _TOKEN not in redacted
        name = f"review-{hash_artifact(redacted)}.md"
        path = keep_dir / name
        assert path.exists(), f"expected a kept file at {path}"
        assert path.read_text() == redacted
        return f"{keep_dir.name}/{name}"

    # The five error returns after the review turn itself returned.
    scenarios = {
        "no-session": lambda: [_first(text=_TEXT, session_id=None)],
        "raised-then-raised": lambda: [
            _first(text=_TEXT),
            implement.AgentFailed("cut"),
            implement.AgentFailed("also cut"),
        ],
        "raised-then-refused": lambda: [
            _first(text=_TEXT),
            implement.AgentFailed("cut"),
            _second(structured_output=S),
        ],
        "refused-then-raised": lambda: [
            _first(text=_TEXT),
            _second(structured_output=S),
            implement.AgentFailed("also cut"),
        ],
        "refused-then-refused": lambda: [
            _first(text=_TEXT),
            _second(structured_output=S),
            _second(structured_output=S),
        ],
    }
    for name, build in scenarios.items():
        baseline = _run_keep(build(), None)
        assert baseline.error is not None
        assert baseline.text == ""
        keep_dir = tmp_path / f"{name}.spec-review"
        kept = _run_keep(build(), keep_dir)
        assert kept.text == ""
        rel = _expect_file(keep_dir)
        assert kept.error == f"{baseline.error}; review text kept at {rel}"
        assert kept.cost_usd == baseline.cost_usd
        assert kept.session_id == baseline.session_id
        assert kept.num_turns == baseline.num_turns
        assert kept.resets_at is None

    # Eleven returns that keep nothing: a clean extraction or clean
    # re-ask, each rejected window, and the review turn's own reset or raise.
    no_keep_scenarios = {
        "clean": lambda: [_first(text=_TEXT), _second()],
        "refused-then-clean": lambda: [
            _first(text=_TEXT),
            _second(structured_output=S),
            _second(),
        ],
        "raised-then-clean": lambda: [
            _first(text=_TEXT),
            implement.AgentFailed("cut"),
            _second(),
        ],
        "first-rejected-returned": lambda: [
            _first(text=_TEXT),
            _second(status="rejected", resets_at=9),
        ],
        "first-rejected-raised": lambda: [
            _first(text=_TEXT),
            implement.AgentFailed(
                "api_error",
                _attempt(status="rejected", resets_at=9, session_id="s-2"),
            ),
        ],
        "refused-reask-rejected-returned": lambda: [
            _first(text=_TEXT),
            _second(structured_output=S),
            _second(status="rejected", resets_at=9),
        ],
        "refused-reask-rejected-raised": lambda: [
            _first(text=_TEXT),
            _second(structured_output=S),
            implement.AgentFailed(
                "api_error",
                _attempt(status="rejected", resets_at=9, session_id="s-3"),
            ),
        ],
        "raise-reask-rejected-returned": lambda: [
            _first(text=_TEXT),
            implement.AgentFailed("cut"),
            _second(status="rejected", resets_at=9),
        ],
        "raise-reask-rejected-raised": lambda: [
            _first(text=_TEXT),
            implement.AgentFailed("cut"),
            implement.AgentFailed(
                "api_error",
                _attempt(status="rejected", resets_at=9, session_id="s-3"),
            ),
        ],
        "review-turn-rejected": lambda: [
            _first(text=_TEXT, status="rejected", resets_at=9)
        ],
        "review-turn-raised": lambda: [implement.AgentFailed("boom")],
    }
    assert len(no_keep_scenarios) == 11
    for name, build in no_keep_scenarios.items():
        baseline = _run_keep(build(), None)
        keep_dir = tmp_path / f"{name}.spec-review"
        kept = _run_keep(build(), keep_dir)
        assert kept.error == baseline.error
        assert not keep_dir.exists()

    # Two failed sessions for one spec: different texts, different files,
    # neither overwritten.
    shared_dir = tmp_path / "SA-77.spec-review"
    _run_keep([_first(text=_TEXT, session_id=None)], shared_dir)
    other_text = _TEXT + "a second failure\n"
    _run_keep([_first(text=other_text, session_id=None)], shared_dir)
    assert len(list(shared_dir.iterdir())) == 2

    # A directory path that is a file: the write raises `OSError`, kept
    # in the error, and nothing propagates.
    not_a_dir = tmp_path / "not-a-dir"
    not_a_dir.write_text("already a file\n")
    result = _run_keep([_first(text=_TEXT, session_id=None)], not_a_dir)
    assert result.error is not None
    assert result.error.startswith("no session to extract from; review text not kept: ")
    assert not_a_dir.read_text() == "already a file\n"


def test_a_spec_review_session_names_each_model_its_turns_named():
    """`SpecReviewSession.model` is every distinct model the session's own
    turns named, first-seen order, comma-joined. Every return path carries
    it, and `None` only when no turn named one (SA-0205)."""
    from dataclasses import replace

    def _named(attempt, model):
        return replace(attempt, model=model)

    _third = partial(_second, session_id="s-3")

    # 1: a rejected window on the first turn.
    double = _Agent([_named(_first(status="rejected", resets_at=9), "m-1")])
    assert _run(double).model == "m-1"

    # 2: a rejected window on the extraction turn.
    double = _Agent(
        [
            _named(_first(), "m-a"),
            _named(_second(status="rejected", resets_at=9), "m-b"),
        ]
    )
    assert _run(double).model == "m-a,m-b"

    # 3: a failed first turn, raised with an attempt naming a model.
    double = _Agent(
        [
            implement.AgentFailed(
                "cut",
                _named(
                    _attempt(text=J, cost=0.0625, session_id="s-1", num_turns=7), "m-3"
                ),
            )
        ]
    )
    assert _run(double).model == "m-3"

    # 4: a first turn with no session to extract from.
    double = _Agent([_named(_first(session_id=None), "m-4")])
    assert _run(double).model == "m-4"

    # 5: a failed extraction turn, raised with an attempt naming a model,
    # then a clean re-ask naming none.
    double = _Agent(
        [
            _named(_first(), "m-5a"),
            implement.AgentFailed(
                "cut", _named(_attempt(cost=0.25, session_id="s-2"), "m-5b")
            ),
            _KILLED,
        ]
    )
    assert _run(double).model == "m-5a,m-5b"

    # 6: a clean extraction, first-seen order against alphabetical.
    double = _Agent([_named(_first(), "m-b"), _named(_second(), "m-a")])
    assert _run(double).model == "m-b,m-a"

    # 7: a clean re-ask, a name repeated across turns is kept once.
    double = _Agent(
        [
            _named(_first(), "m-7"),
            _named(_second(structured_output=None), "m-7"),
            _named(_third(), "m-7b"),
        ]
    )
    assert _run(double).model == "m-7,m-7b"

    # 8: a re-ask still off the schema. The first turn's value is joined
    # with an empty segment, and the second repeats one of its names.
    double = _Agent(
        [
            _named(_first(), "m-a,,m-b"),
            _named(_second(structured_output=None), "m-b"),
            _named(_third(structured_output=None), "m-c"),
        ]
    )
    assert _run(double).model == "m-a,m-b,m-c"

    # 9: a second clean extraction whose turns name nothing at all.
    double = _Agent([_first(), _second()])
    assert _run(double).model is None


def test_the_spec_review_system_prompt_fills_the_repos_declarations_into_cores_template(
    tmp_path, monkeypatch
):
    import saffron.spec_review as sr
    from saffron.gates.core import size
    from saffron.repos.policy import GateDeclaration, Policy

    template_path = tmp_path / "spec-review.md"
    template_path.write_text(
        "G\n{gates}\nP\n{protected}\nE\n{elevate_on}\nC\n{ceilings}\nT\n{tags}\n"
    )

    policy = Policy(
        gates={
            "tests": GateDeclaration(blocking=True),
            "lint": GateDeclaration(blocking=False),
        },
        protected=["uv.lock", "docs/{a,b}.md"],
        elevate_on=["saffron/ledger.py"],
    )
    monkeypatch.setitem(size._CEILINGS, "feature", 2999)

    expected = (
        "G\n"
        "- `tests`\n"
        "- `lint` (advisory)\n"
        "P\n"
        "- `uv.lock`\n"
        "- `docs/{a,b}.md`\n"
        "E\n"
        "- `saffron/ledger.py`\n"
        "C\n"
        "- `bug`: 1300 changed tokens\n"
        "- `feature`: 2999 changed tokens\n"
        "- `refactor`: 4200 changed tokens\n"
        "- any other type: 4200 changed tokens\n"
        "T\n"
        "- `scope`\n"
        "- `build`\n"
        "- `witness`\n"
    )
    assert sr.spec_review_system_prompt(policy, prompts_dir=tmp_path) == expected
    assert sr.SPEC_REVIEW_PROMPT == "spec-review.md"

    empty_expected = (
        "G\n"
        "none\n"
        "P\n"
        "none\n"
        "E\n"
        "none\n"
        "C\n"
        "- `bug`: 1300 changed tokens\n"
        "- `feature`: 2999 changed tokens\n"
        "- `refactor`: 4200 changed tokens\n"
        "- any other type: 4200 changed tokens\n"
        "T\n"
        "- `scope`\n"
        "- `build`\n"
        "- `witness`\n"
    )
    assert (
        sr.spec_review_system_prompt(Policy(), prompts_dir=tmp_path) == empty_expected
    )

    monkeypatch.setattr(sr, "SPEC_REVIEW_TAGS", ("x", "y"))
    tagged_expected = expected.replace(
        "T\n- `scope`\n- `build`\n- `witness`\n", "T\n- `x`\n- `y`\n"
    )
    assert sr.spec_review_system_prompt(policy, prompts_dir=tmp_path) == tagged_expected

    template_path.write_text("only {tags}\n")
    assert (
        sr.spec_review_system_prompt(policy, prompts_dir=tmp_path)
        == "only - `x`\n- `y`\n"
    )


def test_cores_spec_review_prompts_fill_every_slot_and_name_no_repo_tool():
    from saffron.agents import artifacts, context
    from saffron.repos.policy import GateDeclaration, Policy
    from saffron.spec_review import (
        SPEC_REVIEW_EXTRACT_PROMPT,
        spec_review_system_prompt,
    )

    policy = Policy(
        gates={
            "tests": GateDeclaration(blocking=True),
            "lint": GateDeclaration(blocking=False),
        },
        protected=["uv.lock", "docs/{a,b}.md"],
        elevate_on=["saffron/ledger.py"],
    )
    rendered = spec_review_system_prompt(policy, prompts_dir=context.PROMPTS_DIR)
    for slot in ("{gates}", "{protected}", "{elevate_on}", "{ceilings}", "{tags}"):
        assert slot not in rendered
    for block in (
        "- `tests`",
        "- `lint` (advisory)",
        "- `uv.lock`",
        "- `docs/{a,b}.md`",
        "- `saffron/ledger.py`",
        "- `feature`: 3000 changed tokens",
        "- any other type: 4200 changed tokens",
        "- `scope`",
        "- `build`",
        "- `witness`",
    ):
        assert block in rendered

    assert context.turn_prompt("spec-review-extract") == SPEC_REVIEW_EXTRACT_PROMPT
    for name in (
        "findings",
        "severity",
        "claim",
        "fixes",
        "blocker",
        "concern",
        "note",
        "witness",
    ):
        assert name in SPEC_REVIEW_EXTRACT_PROMPT

    lines = SPEC_REVIEW_EXTRACT_PROMPT.splitlines()
    for line in (
        "Answer now in the required structured format.",
        "Do not change files.",
        "Do not run commands.",
    ):
        assert line in lines

    assert artifacts.EXTRACTION_PROMPT not in SPEC_REVIEW_EXTRACT_PROMPT
    raw_extract = (context.TURNS_DIR / "spec-review-extract.md").read_text()
    assert "{extraction}" not in raw_extract

    raw_review = (context.PROMPTS_DIR / "spec-review.md").read_text()
    flat_review = " ".join(raw_review.split())
    assert (
        "A concern that a criterion's witness cannot be measured carries "
        "`witness`." in flat_review
    )

    flat_extract = " ".join(raw_extract.split())
    assert (
        "Copy each finding's `fixes` exactly as your review gave it, and "
        "decide no tag from the prose." in flat_extract
    )

    forbidden = [
        ".claude",
        "CLAUDE.md",
        "DESIGN.md",
        "CONTEXT.md",
        "driver.py",
        "pytest",
        "uv run",
        "make check",
        "ruff",
        "prek",
        "saffron/",
        "docs/",
        "/opt/",
        "://",
        "the reviewer",
        "<output>",
        "output block",
    ]
    review_lower = raw_review.lower()
    extract_lower = raw_extract.lower()
    for word in forbidden:
        assert word.lower() not in review_lower
        assert word.lower() not in extract_lower


def test_a_spec_review_re_asks_once_when_its_extraction_is_not_the_schema():
    from saffron.spec_review import SPEC_REVIEW_EXTRACT_PROMPT, SpecReviewSession

    # The re-ask: the second turn answers with nothing structured by default.
    _second_null = partial(_second, structured_output=None)
    _third = partial(_second, session_id="s-3")

    def _assert_third_call(double, *, resume, last_cost_usd, prompt_text=None):
        """`prompt_text` `None` checks only the refusal's shape, for a row
        whose validation message the test does not spell out."""
        args, kwargs = double.calls[2]
        assert args == (_CONTAINER,)
        assert set(kwargs) == {"prompt", "options", "resume", "last_cost_usd"}
        assert kwargs["options"] == _extract_options()
        assert kwargs["resume"] == resume
        assert kwargs["last_cost_usd"] == last_cost_usd
        if prompt_text is None:
            assert kwargs["prompt"].startswith("not the schema: ")
            assert kwargs["prompt"].endswith("\n\n" + SPEC_REVIEW_EXTRACT_PROMPT)
        else:
            assert kwargs["prompt"] == prompt_text

    reask_prompt_null = (
        "not the schema: the turn returned no structured output"
        "\n\n" + SPEC_REVIEW_EXTRACT_PROMPT
    )

    v_no_claim = copy.deepcopy(V)
    del v_no_claim["findings"][0]["claim"]

    v_critical = copy.deepcopy(V)
    v_critical["findings"][0]["severity"] = "critical"

    v_extra_key = copy.deepcopy(V)
    v_extra_key["findings"][0]["note"] = "extra"

    # Every refused-value row: the second turn's own value, then a clean
    # third turn that returns `V`. All five give the same result.
    for bad_value in (v_no_claim, v_critical, v_extra_key, S):
        double = _Agent([_first(), _second_null(structured_output=bad_value), _third()])
        result = _run(double)
        assert len(double.calls) == 3
        _assert_third_call(double, resume="s-2", last_cost_usd=0.25)
        assert result == SpecReviewSession(
            text=F,
            cost_usd=1.0,
            error=None,
            resets_at=None,
            session_id="s-3",
            num_turns=11,
        )
        assert "scope" not in result.text

    # A null value, then a clean third turn.
    double = _Agent([_first(), _second_null(), _third()])
    result = _run(double)
    assert len(double.calls) == 3
    _assert_third_call(
        double, prompt_text=reask_prompt_null, resume="s-2", last_cost_usd=0.25
    )
    assert result == SpecReviewSession(
        text=F, cost_usd=1.0, error=None, resets_at=None, session_id="s-3", num_turns=11
    )
    assert "scope" not in result.text

    # A null value, second carries no session_id: the re-ask resumes the first.
    double = _Agent([_first(), _second_null(session_id=None), _third()])
    result = _run(double)
    assert len(double.calls) == 3
    _assert_third_call(
        double, prompt_text=reask_prompt_null, resume="s-1", last_cost_usd=0.25
    )
    assert result == SpecReviewSession(
        text=F, cost_usd=1.0, error=None, resets_at=None, session_id="s-3", num_turns=11
    )

    # Third also returns nothing structured: no fourth call.
    double = _Agent([_first(), _second_null(), _third(structured_output=None)])
    result = _run(double)
    assert len(double.calls) == 3
    assert result == SpecReviewSession(
        text="",
        cost_usd=1.0,
        error="not the schema: the turn returned no structured output",
        resets_at=None,
        session_id="s-3",
        num_turns=11,
    )

    # Third returns a refused value: no fourth call.
    double = _Agent([_first(), _second_null(), _third(structured_output=S)])
    result = _run(double)
    assert len(double.calls) == 3
    assert result.text == ""
    assert result.error is not None and result.error.startswith("not the schema: ")
    assert result.cost_usd == 1.0
    assert result.resets_at is None
    assert result.session_id == "s-3"
    assert result.num_turns == 11

    # Third returns V with no session_id.
    double = _Agent([_first(), _second_null(), _third(session_id=None)])
    result = _run(double)
    assert len(double.calls) == 3
    assert result == SpecReviewSession(
        text=F, cost_usd=1.0, error=None, resets_at=None, session_id="s-2", num_turns=11
    )

    # Third returns rejected, reset 9.
    double = _Agent([_first(), _second_null(), _third(status="rejected", resets_at=9)])
    result = _run(double)
    assert len(double.calls) == 3
    assert result == SpecReviewSession(
        text="", cost_usd=1.0, error=None, resets_at=9, session_id="s-3", num_turns=11
    )
    assert type(result.resets_at) is int

    # Third raises AgentFailed("api_error"), rejected, reset "soon".
    double = _Agent(
        [
            _first(),
            _second_null(),
            implement.AgentFailed(
                "api_error",
                _attempt(
                    status="rejected",
                    resets_at="soon",
                    cost=0.25,
                    session_id="s-3",
                    num_turns=2,
                ),
            ),
        ]
    )
    result = _run(double)
    assert len(double.calls) == 3
    assert result == SpecReviewSession(
        text="", cost_usd=1.0, error=None, resets_at=1, session_id="s-3", num_turns=11
    )

    # Third raises AgentFailed("cut") with an attempt.
    double = _Agent(
        [
            _first(),
            _second_null(),
            implement.AgentFailed(
                "cut", _attempt(cost=0.25, session_id="s-3", num_turns=2)
            ),
        ]
    )
    result = _run(double)
    assert len(double.calls) == 3
    assert result == SpecReviewSession(
        text="",
        cost_usd=1.0,
        error="cut",
        resets_at=None,
        session_id="s-3",
        num_turns=11,
    )

    # Third raises AgentFailed("gone") with no attempt.
    double = _Agent([_first(), _second_null(), implement.AgentFailed("gone")])
    result = _run(double)
    assert len(double.calls) == 3
    assert result == SpecReviewSession(
        text="",
        cost_usd=0.75,
        error="gone",
        resets_at=None,
        session_id="s-2",
        num_turns=9,
    )

    # Third is the killed turn.
    double = _Agent([_first(), _second_null(), _KILLED])
    result = _run(double)
    assert len(double.calls) == 3
    _assert_third_call(
        double, prompt_text=reask_prompt_null, resume="s-2", last_cost_usd=0.25
    )
    assert result == SpecReviewSession(
        text="",
        cost_usd=1.0,
        error="the agent produced no result event",
        resets_at=None,
        session_id="s-2",
        num_turns=9,
    )

    # Second at cost 3.0, third the killed turn: `last_cost_usd` caps at 1.5.
    double = _Agent([_first(), _second_null(cost=3.0), _KILLED])
    result = _run(double)
    assert len(double.calls) == 3
    _assert_third_call(
        double, prompt_text=reask_prompt_null, resume="s-2", last_cost_usd=1.5
    )
    assert result == SpecReviewSession(
        text="",
        cost_usd=5.0,
        error="the agent produced no result event",
        resets_at=None,
        session_id="s-2",
        num_turns=9,
    )

    # Third raises an exception the module does not know about.
    double = _Agent([_first(), _second_null(), RuntimeError("boom")])
    with pytest.raises(RuntimeError):
        _run(double)
    assert len(double.calls) == 3


def test_the_spec_writer_system_prompt_fills_the_same_declarations_as_the_reviews(
    tmp_path, monkeypatch
):
    import saffron.spec_review as sr
    from saffron.gates.core import size
    from saffron.repos.policy import GateDeclaration, Policy

    shared_template = "G\n{gates}\nP\n{protected}\nE\n{elevate_on}\nC\n{ceilings}\n"
    (tmp_path / "spec-review.md").write_text(shared_template)
    writer_path = tmp_path / "spec-writer.md"
    writer_path.write_text(shared_template)

    policy = Policy(
        gates={
            "tests": GateDeclaration(blocking=True),
            "lint": GateDeclaration(blocking=False),
        },
        protected=["uv.lock", "docs/{a,b}.md"],
        elevate_on=["saffron/ledger.py"],
    )
    monkeypatch.setitem(size._CEILINGS, "feature", 2999)

    assert sr.SPEC_WRITER_PROMPT == "spec-writer.md"

    for one_policy in (policy, Policy()):
        assert sr.spec_writer_system_prompt(
            one_policy, prompts_dir=tmp_path
        ) == sr.spec_review_system_prompt(one_policy, prompts_dir=tmp_path)

    filled = sr.spec_writer_system_prompt(policy, prompts_dir=tmp_path).splitlines()
    for line in (
        "- `lint` (advisory)",
        "- `docs/{a,b}.md`",
        "- `feature`: 2999 changed tokens",
    ):
        assert line in filled

    writer_path.write_text("W\n{gates}\n")
    assert sr.spec_writer_system_prompt(policy, prompts_dir=tmp_path) == (
        "W\n- `tests`\n- `lint` (advisory)\n"
    )


def test_cores_spec_writer_prompts_fill_every_slot_and_name_no_repo_tool():
    import re

    from saffron.agents import artifacts, context
    from saffron.repos.policy import GateDeclaration, Policy
    from saffron.spec_review import (
        SPEC_WRITER_EXTRACT_PROMPT,
        spec_writer_system_prompt,
    )

    policy = Policy(
        gates={
            "tests": GateDeclaration(blocking=True),
            "lint": GateDeclaration(blocking=False),
        },
        protected=["uv.lock", "docs/{a,b}.md"],
        elevate_on=["saffron/ledger.py"],
    )
    rendered = spec_writer_system_prompt(policy, prompts_dir=context.PROMPTS_DIR)
    for slot in ("{gates}", "{protected}", "{elevate_on}", "{ceilings}"):
        assert slot not in rendered
    for block in (
        "- `tests`\n- `lint` (advisory)",
        "- `uv.lock`\n- `docs/{a,b}.md`",
        "- `saffron/ledger.py`",
        "- `feature`: 3000 changed tokens",
    ):
        assert block in rendered

    raw_writer = (context.PROMPTS_DIR / "spec-writer.md").read_text()
    writer_lines = raw_writer.splitlines()
    for line in (
        "Your Bash runs as an account that can read /work but cannot write it.",
        "To run anything that writes, clone the tree first: "
        "git clone -q /work /tmp/w && cd /tmp/w",
        "Call a tool by its full path when its name does not resolve.",
        "Measure any list of wrong builds you add with a throwaway script.",
    ):
        assert line in writer_lines
    assert sorted(re.findall(r"\{[^{}]*\}", raw_writer)) == [
        "{ceilings}",
        "{elevate_on}",
        "{gates}",
        "{protected}",
    ]

    raw_extract = (context.TURNS_DIR / "spec-writer-extract.md").read_text()
    extract_lines = raw_extract.splitlines()
    for line in (
        "Put the whole spec file in the `spec` field, frontmatter first.",
        "Do not wrap the file in a code fence.",
    ):
        assert line in extract_lines
    nonblank = [line for line in extract_lines if line.strip()]
    assert nonblank[-3:] == [
        "Answer now in the required structured format.",
        "Do not change files.",
        "Do not run commands.",
    ]
    assert re.findall(r"\{[^{}]*\}", raw_extract) == []

    assert context.turn_prompt("spec-writer-extract") == SPEC_WRITER_EXTRACT_PROMPT
    assert artifacts.EXTRACTION_PROMPT not in SPEC_WRITER_EXTRACT_PROMPT

    forbidden = [
        ".claude",
        "CLAUDE.md",
        "DESIGN.md",
        "CONTEXT.md",
        "driver.py",
        "pytest",
        "uv run",
        "make check",
        "ruff",
        "prek",
        "saffron/",
        "docs/",
        "/opt/",
        "://",
        "the reviewer",
        "<output>",
        "output block",
    ]
    writer_lower = raw_writer.lower()
    extract_lower = raw_extract.lower()
    for word in forbidden:
        assert word.lower() not in writer_lower
        assert word.lower() not in extract_lower


def test_the_spec_writer_format_is_the_schema_of_one_string_field():
    import json

    import pydantic

    from saffron.spec_review import SPEC_WRITER_FORMAT, _SpecWriterReply

    root = _SpecWriterReply.model_json_schema()
    assert {"type": "json_schema", "schema": root} == SPEC_WRITER_FORMAT
    assert root["type"] == "object"
    assert root["required"] == ["spec"]
    assert set(root["properties"]) == {"spec"}
    assert root["properties"]["spec"]["type"] == "string"
    assert root["additionalProperties"] is False

    value = "---\nid: X\n---\n  body  \n"
    reply = _SpecWriterReply.model_validate({"spec": value})
    assert reply.spec == value

    refused = [
        {},
        {"spec": 3},
        {"spec": None},
        {"spec": "x", "extra": 1},
        json.dumps({"spec": "x"}),
    ]
    for bad in refused:
        with pytest.raises(pydantic.ValidationError):
            _SpecWriterReply.model_validate(bad)


# An `<output>` block sits inside the spec text, so a reader that parses
# text instead of the schema's value would still look right.
_WRITE_SPEC = "---\nid: SY-1\n---\nbody quotes <output>a</output> here\n"
_WRITE_V = {"spec": _WRITE_SPEC}
_WRITE_B = "<output>\n" + _WRITE_SPEC + "</output>"


def _write_options():
    from saffron.spec_review import (
        SPEC_SESSION_TOOLS,
        SPEC_WRITER_BUDGET_USD,
        SPEC_WRITER_MAX_TURNS,
    )

    return implement.agent_options(
        system_prompt=_SYSTEM_PROMPT,
        max_turns=SPEC_WRITER_MAX_TURNS,
        budget_usd=SPEC_WRITER_BUDGET_USD,
        tools=SPEC_SESSION_TOOLS,
    )


def _write_extract_options():
    from saffron.spec_review import SPEC_WRITER_EXTRACT_BUDGET_USD, SPEC_WRITER_FORMAT

    return _write_options() | {
        "max_budget_usd": SPEC_WRITER_EXTRACT_BUDGET_USD,
        "output_format": SPEC_WRITER_FORMAT,
    }


def _no_faults(text):
    from saffron.spec_review import DraftFaults

    return DraftFaults(parsed=True, lines=())


def _run_writer(double, *, faults=_no_faults, emit=lambda line: None):
    from saffron.spec_review import run_spec_writer

    return run_spec_writer(
        _CONTAINER,
        system_prompt=_SYSTEM_PROMPT,
        prompt=_PROMPT,
        agent=double,
        faults=faults,
        emit=emit,
    )


def _draft(**overrides):
    return _attempt(
        **{"text": "t", "cost": 0.5, "session_id": "s-1", "num_turns": 7} | overrides
    )


def _write_extract(session_id="s-2", **overrides):
    base = {
        "text": "t",
        "cost": 0.25,
        "session_id": session_id,
        "num_turns": 7,
        "structured_output": _WRITE_V,
    }
    return _attempt(**base | overrides)


def _assert_write_first_call(double):
    args, kwargs = double.calls[0]
    assert args == (_CONTAINER,)
    assert kwargs == {"prompt": _PROMPT, "options": _write_options()}
    assert "output_format" not in kwargs["options"]


def _assert_write_second_call(double, *, last_cost_usd=0.5, resume="s-1"):
    from saffron.spec_review import SPEC_WRITER_EXTRACT_PROMPT

    args, kwargs = double.calls[1]
    assert args == (_CONTAINER,)
    assert kwargs == {
        "prompt": SPEC_WRITER_EXTRACT_PROMPT,
        "options": _write_extract_options(),
        "resume": resume,
        "last_cost_usd": last_cost_usd,
    }


def _write_expected(text, cost, error, resets_at, session_id, turns):
    from saffron.agents.artifacts import hash_artifact
    from saffron.spec_review import SpecWriterSession

    return SpecWriterSession(
        text=text,
        cost_usd=cost,
        error=error,
        resets_at=resets_at,
        session_id=session_id,
        num_turns=turns,
        spec_sha=hash_artifact(text) if text else None,
    )


def _write_row(script, want, last_cost_usd=0.5):
    """Runs one row: one call per scripted turn, the first and second calls
    exact, and the session `want` describes, with an `int` reset."""
    double = _Agent(script)
    result = _run_writer(double)
    assert len(double.calls) == len(script)
    _assert_write_first_call(double)
    if len(script) > 1:
        _assert_write_second_call(double, last_cost_usd=last_cost_usd)
    assert result == _write_expected(*want)
    assert result.resets_at is None or type(result.resets_at) is int
    return double


_WRITE_KILLED = "the agent produced no result event"


def test_a_spec_writer_session_returns_the_extraction_turns_spec():
    from saffron.spec_review import (
        SPEC_WRITER_BUDGET_USD,
        SPEC_WRITER_EXTRACT_BUDGET_USD,
        SPEC_WRITER_MAX_TURNS,
        SPEC_WRITER_SESSION_USD,
        SPEC_WRITER_TIMEOUT_S,
    )

    assert SPEC_WRITER_MAX_TURNS == 200
    assert type(SPEC_WRITER_MAX_TURNS) is int
    assert SPEC_WRITER_BUDGET_USD == 17.0
    assert SPEC_WRITER_EXTRACT_BUDGET_USD == 1.5
    assert SPEC_WRITER_SESSION_USD == 23.0
    assert SPEC_WRITER_TIMEOUT_S == 3600

    final = _write_extract()
    padded = _write_extract(structured_output={"spec": "\n  " + _WRITE_SPEC + "\n\n"})
    conflicting = _write_extract(text="<output>\n---\nid: SY-9\n---\nwrong\n</output>")
    dear = _draft(cost=4.0)
    clean = (_WRITE_SPEC, 0.75, None, None, "s-2", 14)
    failed = implement.AgentFailed

    rows = [
        ([_draft(), final], clean),
        ([_draft(), padded], clean),
        ([_draft(), conflicting], clean),
        ([_draft(status="allowed", resets_at=9), final], clean),
        ([_draft(), _KILLED], ("", 1.0, _WRITE_KILLED, None, "s-1", 7)),
        # `last_cost_usd` caps at the extraction budget, 1.5.
        ([dear, _KILLED], ("", 5.5, _WRITE_KILLED, None, "s-1", 7)),
        (
            [_draft(), failed("api_error", _attempt(cost=0.5, num_turns=7))],
            ("", 1.0, "api_error", None, "s-1", 14),
        ),
        (
            [
                _draft(),
                _write_extract(
                    None, cost=0.0625, status="rejected", resets_at=1755800000
                ),
            ],
            ("", 0.5625, None, 1755800000, "s-1", 14),
        ),
        (
            [
                _draft(),
                _write_extract(None, cost=0.0625, status="rejected", resets_at=-5),
            ],
            ("", 0.5625, None, 1, "s-1", 14),
        ),
        (
            [
                _draft(),
                failed(
                    "api_error",
                    _attempt(status="rejected", cost=0.0625, num_turns=7),
                ),
            ],
            ("", 0.5625, None, 1, "s-1", 14),
        ),
        (
            [
                failed(
                    "idle bound",
                    _attempt(
                        cost=0.0625,
                        session_id="s-1",
                        num_turns=7,
                        structured_output=_WRITE_V,
                    ),
                )
            ],
            ("", 0.0625, "idle bound", None, "s-1", 7),
        ),
        ([failed("no result")], ("", 0.0, "no result", None, None, 0)),
        (
            [
                _draft(),
                failed(
                    "api_error",
                    _attempt(cost=0.125, num_turns=7, structured_output=_WRITE_V),
                ),
            ],
            ("", 0.625, "api_error", None, "s-1", 14),
        ),
        (
            [_draft(), failed("idle bound", _attempt(cost=0.125, num_turns=7))],
            ("", 0.625, "idle bound", None, "s-1", 14),
        ),
        ([_draft(), failed("no result")], ("", 0.5, "no result", None, "s-1", 7)),
        (
            [_draft(session_id=None)],
            ("", 0.5, "no session to extract from", None, None, 7),
        ),
    ]
    # A rejected first turn, returned then raised, for each reset value.
    for reset, given in (
        (1755800000, 1755800000),
        (10**20, 10**20),
        (None, 1),
        ("soon", 1),
        (True, 1),
        (1755800000.0, 1),
        (0, 1),
        (-5, 1),
    ):
        rows.append(
            (
                [_draft(cost=0.25, status="rejected", resets_at=reset)],
                ("", 0.25, None, given, "s-1", 7),
            )
        )
        rejected = _attempt(
            status="rejected",
            resets_at=reset,
            cost=0.125,
            session_id="s-1",
            num_turns=7,
        )
        rows.append(
            ([failed("api_error", rejected)], ("", 0.125, None, given, "s-1", 7))
        )

    for script, want in rows:
        _write_row(script, want, 1.5 if script[0] is dear else 0.5)

    # Any other exception propagates, from either turn.
    for script in ([RuntimeError("runner died")], [_draft(), RuntimeError("boom")]):
        double = _Agent(script)
        with pytest.raises(RuntimeError):
            _run_writer(double)
        assert len(double.calls) == len(script)


def test_a_spec_writer_re_asks_once_when_its_extraction_is_not_the_schema():
    from dataclasses import replace

    import pydantic

    from saffron.spec_review import SPEC_WRITER_EXTRACT_PROMPT, _SpecWriterReply

    m_null = "not the schema: the turn returned no structured output"

    def _validation_message(value):
        try:
            _SpecWriterReply.model_validate(value)
        except pydantic.ValidationError as exc:
            return f"not the schema: {exc}"
        raise AssertionError("value unexpectedly validated")

    k_value = {"spec": "x", "extra": 1}
    second_n = _write_extract(structured_output=None, text=_WRITE_B)
    second_k = _write_extract(structured_output=k_value, text=_WRITE_B)
    second_z = _write_extract(structured_output={"spec": 3}, text=_WRITE_B)
    second_j = _write_extract(structured_output=json.dumps(_WRITE_V), text=_WRITE_B)
    second_o = _write_extract(structured_output={}, text=_WRITE_B)
    dear = replace(second_n, cost_usd_est=3.0)
    failed = implement.AgentFailed

    fixed = (_WRITE_SPEC, 1.0, None, None, "s-3", 21)
    # The last refused second turn carries no session_id: the re-ask resumes s-1.
    rows = [
        (second, _write_extract("s-3"), fixed)
        for second in (
            second_n,
            second_k,
            second_z,
            second_j,
            second_o,
            replace(second_n, session_id=None),
        )
    ]
    rows += [
        (second_n, _write_extract(None), (_WRITE_SPEC, 1.0, None, None, "s-2", 21)),
        (
            second_n,
            _write_extract("s-3", structured_output=None),
            ("", 1.0, m_null, None, "s-3", 21),
        ),
        # The third turn's own message is kept, never the second's.
        (
            second_n,
            _write_extract("s-3", structured_output=k_value),
            ("", 1.0, _validation_message(k_value), None, "s-3", 21),
        ),
        (
            second_k,
            _write_extract("s-3", structured_output=None),
            ("", 1.0, m_null, None, "s-3", 21),
        ),
        (
            second_n,
            _write_extract("s-3", status="rejected", resets_at=9),
            ("", 1.0, None, 9, "s-3", 21),
        ),
        (
            second_n,
            _write_extract("s-3", status="rejected", resets_at=0),
            ("", 1.0, None, 1, "s-3", 21),
        ),
        (
            second_n,
            failed(
                "api_error",
                _attempt(
                    status="rejected",
                    resets_at="soon",
                    cost=0.25,
                    session_id="s-3",
                    num_turns=7,
                ),
            ),
            ("", 1.0, None, 1, "s-3", 21),
        ),
        (
            second_n,
            failed(
                "cut",
                _attempt(
                    cost=0.25, session_id="s-3", num_turns=7, structured_output=_WRITE_V
                ),
            ),
            ("", 1.0, "cut", None, "s-3", 21),
        ),
        (second_n, _KILLED, ("", 1.0, _WRITE_KILLED, None, "s-2", 14)),
        # `last_cost_usd` caps at the extraction budget, 1.5.
        (dear, _KILLED, ("", 5.0, _WRITE_KILLED, None, "s-2", 14)),
        (second_n, failed("gone"), ("", 0.75, "gone", None, "s-2", 14)),
    ]

    for second, third, want in rows:
        double = _write_row([_draft(), second, third], want)
        v = second.structured_output
        m = m_null if v is None else _validation_message(v)
        args, kwargs = double.calls[2]
        assert args == (_CONTAINER,)
        assert kwargs == {
            "prompt": m + "\n\n" + SPEC_WRITER_EXTRACT_PROMPT,
            "options": _write_extract_options(),
            "resume": second.session_id or "s-1",
            "last_cost_usd": 1.5 if second is dear else 0.25,
        }

    # Third raises an exception the module does not know about.
    double = _Agent([_draft(), second_n, RuntimeError("boom")])
    with pytest.raises(RuntimeError):
        _run_writer(double)
    assert len(double.calls) == 3


def test_a_spec_writer_session_names_each_model_its_turns_named():
    """`SpecWriterSession.model` is every distinct model the session's own
    turns named, by the same rule as the review's. First-seen order,
    comma-joined, `None` only when no turn named one (SA-0205)."""
    from dataclasses import replace

    def _named(attempt, model):
        return replace(attempt, model=model)

    _third = partial(_write_extract, session_id="s-3")

    # 1: a rejected window on the first turn.
    double = _Agent([_named(_draft(status="rejected", resets_at=9), "m-1")])
    assert _run_writer(double).model == "m-1"

    # 2: a rejected window on the extraction turn.
    double = _Agent(
        [
            _named(_draft(), "m-a"),
            _named(_write_extract(status="rejected", resets_at=9), "m-b"),
        ]
    )
    assert _run_writer(double).model == "m-a,m-b"

    # 3: a failed first turn, raised with an attempt naming a model.
    double = _Agent(
        [
            implement.AgentFailed(
                "cut", _named(_attempt(cost=0.5, session_id="s-1", num_turns=7), "m-3")
            )
        ]
    )
    assert _run_writer(double).model == "m-3"

    # 4: a first turn with no session to extract from.
    double = _Agent([_named(_draft(session_id=None), "m-4")])
    assert _run_writer(double).model == "m-4"

    # 5: a failed extraction turn, raised with an attempt naming a model.
    double = _Agent(
        [
            _named(_draft(), "m-5a"),
            implement.AgentFailed(
                "cut", _named(_attempt(cost=0.25, session_id="s-2"), "m-5b")
            ),
        ]
    )
    assert _run_writer(double).model == "m-5a,m-5b"

    # 6: a clean extraction, first-seen order against alphabetical.
    double = _Agent([_named(_draft(), "m-b"), _named(_write_extract(), "m-a")])
    assert _run_writer(double).model == "m-b,m-a"

    # 7: a clean re-ask, a name repeated across turns is kept once.
    double = _Agent(
        [
            _named(_draft(), "m-7"),
            _named(_write_extract(structured_output=None), "m-7"),
            _named(_third(), "m-7b"),
        ]
    )
    assert _run_writer(double).model == "m-7,m-7b"

    # 8: a re-ask still off the schema. The first turn's value is joined
    # with an empty segment, and the second repeats one of its names.
    double = _Agent(
        [
            _named(_draft(), "m-a,,m-b"),
            _named(_write_extract(structured_output=None), "m-b"),
            _named(_third(structured_output=None), "m-c"),
        ]
    )
    assert _run_writer(double).model == "m-a,m-b,m-c"

    # 9: a second clean extraction whose turns name nothing at all.
    double = _Agent([_draft(), _write_extract()])
    assert _run_writer(double).model is None


def _faults_double(results, calls):
    """A `faults` double that returns `results` in order and records each
    text it was handed in the closure list `calls`."""

    def faults(text):
        calls.append(text)
        return results[len(calls) - 1]

    return faults


_SECOND_SPEC = "---\nid: SY-2\n---\nfixed\n"
_SECOND_V = {"spec": _SECOND_SPEC}


def test_a_draft_with_faults_goes_back_to_the_same_session_naming_each_line(
    monkeypatch,
):
    from saffron.agents.artifacts import hash_artifact
    from saffron.spec_review import (
        SPEC_WRITER_EXTRACT_PROMPT,
        SPEC_WRITER_SEND_BACK_PROMPT,
        SPEC_WRITER_SESSION_USD,
        DraftFaults,
        SpecWriterSession,
        run_spec_writer,
    )

    # `extract_cost` and `work_cost` are the turns before the work turn and
    # the second extraction. Each row puts one above its cap, one below.
    for extract_cost, work_cost in ((0.25, 0.1), (5.0, 2.0)):
        first = _draft(cost=0.5, session_id="s-1", num_turns=7)
        extracted = _write_extract(session_id="s-2", cost=extract_cost, num_turns=7)
        work = _attempt(session_id="s-3", cost=work_cost, num_turns=3)
        resolved = _write_extract(
            session_id="s-4", cost=0.2, num_turns=2, structured_output=_SECOND_V
        )
        double = _Agent([first, extracted, work, resolved])

        calls: list[str] = []
        faults = _faults_double(
            [
                DraftFaults(parsed=True, lines=("line one", "line two")),
                DraftFaults(parsed=True, lines=()),
            ],
            calls,
        )
        emitted: list[str] = []

        result = _run_writer(double, faults=faults, emit=emitted.append)

        assert calls == [_WRITE_SPEC, _SECOND_SPEC]
        assert emitted == []
        assert len(double.calls) == 4
        _assert_write_first_call(double)
        _assert_write_second_call(double, last_cost_usd=0.5)

        work_args, work_kwargs = double.calls[2]
        assert work_args == (_CONTAINER,)
        assert work_kwargs == {
            "prompt": SPEC_WRITER_SEND_BACK_PROMPT + "\nline one\nline two",
            "options": _write_options() | {"max_budget_usd": 3.0},
            "resume": "s-2",
            "last_cost_usd": min(extract_cost, 3.0),
        }

        extract_args, extract_kwargs = double.calls[3]
        assert extract_args == (_CONTAINER,)
        assert extract_kwargs == {
            "prompt": SPEC_WRITER_EXTRACT_PROMPT,
            "options": _write_extract_options(),
            "resume": "s-3",
            "last_cost_usd": min(work_cost, 1.5),
        }

        assert result == SpecWriterSession(
            text=_SECOND_SPEC,
            cost_usd=0.5 + extract_cost + work_cost + 0.2,
            error=None,
            resets_at=None,
            session_id="s-4",
            num_turns=7 + 7 + 3 + 2,
            spec_sha=hash_artifact(_SECOND_SPEC),
        )

    # `faults` and `emit` are required: no default lets a caller omit either.
    from typing import Any

    incomplete: dict[str, Any] = {
        "system_prompt": _SYSTEM_PROMPT,
        "prompt": _PROMPT,
        "agent": _Agent([]),
    }
    with pytest.raises(TypeError, match="'faults'"):
        run_spec_writer(_CONTAINER, **incomplete, emit=lambda line: None)
    with pytest.raises(TypeError, match="'emit'"):
        run_spec_writer(_CONTAINER, **incomplete, faults=_no_faults)

    # A clean first draft never opens a send-back at all: two calls only.
    clean_double = _Agent(
        [_draft(cost=0.5, session_id="s-1", num_turns=7), _write_extract()]
    )
    clean_calls: list[str] = []
    clean_faults = _faults_double([DraftFaults(parsed=True, lines=())], clean_calls)
    clean_result = _run_writer(
        clean_double, faults=clean_faults, emit=lambda line: None
    )
    assert len(clean_double.calls) == 2
    assert clean_calls == [_WRITE_SPEC]
    assert clean_result.text == _WRITE_SPEC

    # Faults that never clear still stop at exactly `SPEC_WRITER_SEND_BACKS`
    # (1, unpatched): a fifth scripted call would raise "unexpected call".
    persistent_script = [
        _draft(cost=0.5, session_id="s-1", num_turns=7),
        _write_extract(session_id="s-2", cost=0.25, num_turns=7),
        _attempt(session_id="s-3", cost=0.1, num_turns=3),
        _write_extract(
            session_id="s-4", cost=0.2, num_turns=2, structured_output=_SECOND_V
        ),
    ]
    persistent_double = _Agent(persistent_script)
    persistent_calls: list[str] = []
    persistent_faults = _faults_double(
        [
            DraftFaults(parsed=True, lines=("line one", "line two")),
            DraftFaults(parsed=True, lines=("line one", "line two")),
        ],
        persistent_calls,
    )
    persistent_result = _run_writer(
        persistent_double, faults=persistent_faults, emit=lambda line: None
    )
    assert len(persistent_double.calls) == 4
    assert persistent_result.text == _SECOND_SPEC

    # A work turn naming no session keeps the extraction's own `resume` at
    # that turn's id, never the session's prior one.
    unnamed_script = [
        _draft(cost=0.5, session_id="s-1", num_turns=7),
        _write_extract(session_id="s-2", cost=0.25, num_turns=7),
        _attempt(session_id=None, cost=0.1, num_turns=3),
        _write_extract(
            session_id="s-4", cost=0.2, num_turns=2, structured_output=_SECOND_V
        ),
    ]
    unnamed_double = _Agent(unnamed_script)
    unnamed_calls: list[str] = []
    unnamed_faults = _faults_double(
        [
            DraftFaults(parsed=True, lines=("line one", "line two")),
            DraftFaults(parsed=True, lines=()),
        ],
        unnamed_calls,
    )
    _run_writer(unnamed_double, faults=unnamed_faults, emit=lambda line: None)
    assert unnamed_double.calls[3][1]["resume"] is None

    # A send-back whose own text does not parse never displaces an earlier
    # text that did, even once the loop has nowhere left to go.
    diverge_script = [
        _draft(cost=0.5, session_id="s-1", num_turns=7),
        _write_extract(session_id="s-2", cost=0.25, num_turns=7),
        _attempt(session_id="s-3", cost=0.1, num_turns=3),
        _write_extract(
            session_id="s-4", cost=0.2, num_turns=2, structured_output=_SECOND_V
        ),
    ]
    diverge_double = _Agent(diverge_script)
    diverge_calls: list[str] = []
    diverge_faults = _faults_double(
        [
            DraftFaults(parsed=True, lines=("line one", "line two")),
            DraftFaults(parsed=False, lines=("line one", "line two")),
        ],
        diverge_calls,
    )
    diverge_result = _run_writer(
        diverge_double, faults=diverge_faults, emit=lambda line: None
    )
    assert diverge_result.text == _WRITE_SPEC

    # Neither text parses: the newest text of all is the session's.
    unparsed_double = _Agent(list(diverge_script))
    unparsed_faults = _faults_double(
        [
            DraftFaults(parsed=False, lines=("line one",)),
            DraftFaults(parsed=False, lines=("line two",)),
        ],
        [],
    )
    unparsed_result = _run_writer(
        unparsed_double, faults=unparsed_faults, emit=lambda line: None
    )
    assert unparsed_result.text == _SECOND_SPEC
    assert unparsed_result.spec_sha == hash_artifact(_SECOND_SPEC)

    # A text the re-ask returns reaches `faults` and opens a send-back
    # resumed at the re-ask's own id.
    reask_double = _Agent(
        [
            _draft(cost=0.5, session_id="s-1", num_turns=7),
            _write_extract(session_id="s-2", structured_output=None),
            _write_extract(session_id="s-3", cost=0.25, num_turns=7),
            _attempt(session_id="s-4", cost=0.1, num_turns=3),
            _write_extract(
                session_id="s-5", cost=0.2, num_turns=2, structured_output=_SECOND_V
            ),
        ]
    )
    reask_calls: list[str] = []
    reask_faults = _faults_double(
        [
            DraftFaults(parsed=True, lines=("line one",)),
            DraftFaults(parsed=True, lines=()),
        ],
        reask_calls,
    )
    reask_result = _run_writer(
        reask_double, faults=reask_faults, emit=lambda line: None
    )
    assert reask_calls == [_WRITE_SPEC, _SECOND_SPEC]
    assert len(reask_double.calls) == 5
    assert reask_double.calls[3][1]["resume"] == "s-3"
    assert reask_double.calls[3][1]["last_cost_usd"] == 0.25
    assert reask_result.text == _SECOND_SPEC

    # The first turn, one extraction, one send-back's two turns.
    assert SPEC_WRITER_SESSION_USD == 23.0

    # Bound patched to 2: two full send-backs, read at call time.
    monkeypatch.setattr("saffron.spec_review.SPEC_WRITER_SEND_BACKS", 2)
    third_spec = "---\nid: SY-3\n---\nagain\n"
    twice_double = _Agent(
        [
            _draft(cost=0.5, session_id="s-1", num_turns=7),
            _write_extract(session_id="s-2", cost=0.25, num_turns=7),
            _attempt(session_id="s-3", cost=0.1, num_turns=3),
            _write_extract(
                session_id="s-4", cost=0.2, num_turns=2, structured_output=_SECOND_V
            ),
            _attempt(session_id="s-5", cost=0.3, num_turns=4),
            _write_extract(
                session_id="s-6",
                cost=0.4,
                num_turns=1,
                structured_output={"spec": third_spec},
            ),
        ]
    )
    twice_calls: list[str] = []
    twice_faults = _faults_double(
        [
            DraftFaults(parsed=True, lines=("line one",)),
            DraftFaults(parsed=True, lines=("line two",)),
            DraftFaults(parsed=True, lines=()),
        ],
        twice_calls,
    )
    twice_result = _run_writer(
        twice_double, faults=twice_faults, emit=lambda line: None
    )
    assert twice_calls == [_WRITE_SPEC, _SECOND_SPEC, third_spec]
    assert len(twice_double.calls) == 6
    assert twice_double.calls[4][1]["prompt"] == (
        SPEC_WRITER_SEND_BACK_PROMPT + "\nline two"
    )
    assert twice_double.calls[4][1]["resume"] == "s-4"
    assert twice_double.calls[5][1]["resume"] == "s-5"
    assert twice_result.text == third_spec
    assert twice_result.session_id == "s-6"
    assert twice_result.num_turns == 7 + 7 + 3 + 2 + 4 + 1
    assert twice_result.cost_usd == pytest.approx(0.5 + 0.25 + 0.1 + 0.2 + 0.3 + 0.4)


def test_a_failed_send_back_keeps_the_last_draft_that_parsed_and_says_why(
    monkeypatch,
):
    from saffron.agents.artifacts import hash_artifact
    from saffron.spec_review import DraftFaults, SpecWriterSession

    m_null = "not the schema: the turn returned no structured output"

    def _work_rejected():
        return [
            _attempt(
                status="rejected", resets_at=5, session_id="s-3", cost=0.3, num_turns=2
            )
        ]

    def _work_raised():
        failed = implement.AgentFailed(
            "boom", _attempt(session_id="s-3", cost=0.3, num_turns=2)
        )
        return [failed]

    def _extract_bad_schema():
        return [
            _attempt(session_id="s-3", cost=0.1, num_turns=2),
            _write_extract(
                session_id="s-4", cost=0.2, num_turns=1, structured_output=None
            ),
        ]

    def _extract_rejected():
        return [
            _attempt(session_id="s-3", cost=0.1, num_turns=2),
            _write_extract(
                session_id="s-4", cost=0.2, num_turns=1, status="rejected", resets_at=9
            ),
        ]

    def _extract_raised():
        failed = implement.AgentFailed(
            "boom2", _attempt(session_id="s-4", cost=0.2, num_turns=1)
        )
        return [_attempt(session_id="s-3", cost=0.1, num_turns=2), failed]

    rows = [
        (
            _work_rejected,
            "spec writer send-back's work turn rate limited",
            0.3,
            2,
            "s-3",
        ),
        (_work_raised, "spec writer send-back's work turn boom", 0.3, 2, "s-3"),
        (
            _extract_bad_schema,
            f"spec writer send-back's extraction {m_null}",
            0.3,
            3,
            "s-4",
        ),
        (
            _extract_rejected,
            "spec writer send-back's extraction turn rate limited",
            0.3,
            3,
            "s-4",
        ),
        (
            _extract_raised,
            "spec writer send-back's extraction turn boom2",
            0.3,
            3,
            "s-4",
        ),
    ]

    for make_tail, message, tail_cost, tail_turns, session_id in rows:
        for initial_parsed in (True, False):
            first = _draft(cost=0.5, session_id="s-1", num_turns=7)
            extracted = _write_extract(session_id="s-2", cost=0.25, num_turns=7)
            double = _Agent([first, extracted, *make_tail()])

            calls: list[str] = []
            faults = _faults_double(
                [DraftFaults(parsed=initial_parsed, lines=("line one", "line two"))],
                calls,
            )
            emitted: list[str] = []

            result = _run_writer(double, faults=faults, emit=emitted.append)

            assert calls == [_WRITE_SPEC]
            assert emitted == [message, "line one", "line two"]
            assert result == SpecWriterSession(
                text=_WRITE_SPEC,
                cost_usd=0.5 + 0.25 + tail_cost,
                error=None,
                resets_at=None,
                session_id=session_id,
                num_turns=7 + 7 + tail_turns,
                spec_sha=hash_artifact(_WRITE_SPEC),
                fault_lines=("line one", "line two"),
            )

    # Bound patched to 2: a first send-back whose text parses with faults,
    # then a second that fails. The first send-back's text survives.
    monkeypatch.setattr("saffron.spec_review.SPEC_WRITER_SEND_BACKS", 2)
    script = [
        _draft(cost=0.5, session_id="s-1", num_turns=7),
        _write_extract(session_id="s-2", cost=0.25, num_turns=7),
        _attempt(session_id="s-3", cost=0.1, num_turns=3),
        _write_extract(
            session_id="s-4", cost=0.2, num_turns=2, structured_output=_SECOND_V
        ),
        implement.AgentFailed(
            "boom3", _attempt(session_id="s-6", cost=0.15, num_turns=1)
        ),
    ]
    double = _Agent(script)
    calls: list[str] = []
    faults = _faults_double(
        [
            DraftFaults(parsed=True, lines=("line one", "line two")),
            DraftFaults(parsed=True, lines=("line three", "line four")),
        ],
        calls,
    )
    emitted: list[str] = []
    result = _run_writer(double, faults=faults, emit=emitted.append)

    assert calls == [_WRITE_SPEC, _SECOND_SPEC]
    assert emitted == [
        "spec writer send-back's work turn boom3",
        "line three",
        "line four",
    ]
    assert result == SpecWriterSession(
        text=_SECOND_SPEC,
        cost_usd=0.5 + 0.25 + 0.1 + 0.2 + 0.15,
        error=None,
        resets_at=None,
        session_id="s-6",
        num_turns=7 + 7 + 3 + 2 + 1,
        fault_lines=("line three", "line four"),
        spec_sha=hash_artifact(_SECOND_SPEC),
    )


def test_a_writer_session_names_the_fault_lines_its_returned_text_still_carries():
    from saffron.spec_review import DraftFaults, SpecWriterSession

    # The field itself defaults to empty, with no `fault_lines` given.
    bare = SpecWriterSession(
        text="t",
        cost_usd=0.0,
        error=None,
        resets_at=None,
        session_id=None,
        num_turns=0,
        spec_sha=None,
    )
    assert bare.fault_lines == ()

    # A clean first draft opens no send-back and carries no fault line.
    clean_double = _Agent(
        [_draft(cost=0.5, session_id="s-1", num_turns=7), _write_extract()]
    )
    clean_result = _run_writer(clean_double, faults=_no_faults)
    assert clean_result.fault_lines == ()

    def _send_back_script():
        return [
            _draft(cost=0.5, session_id="s-1", num_turns=7),
            _write_extract(session_id="s-2", cost=0.25, num_turns=7),
            _attempt(session_id="s-3", cost=0.1, num_turns=3),
            _write_extract(
                session_id="s-4", cost=0.2, num_turns=2, structured_output=_SECOND_V
            ),
        ]

    # A send-back that comes back clean carries no fault line either.
    clean_back_faults = _faults_double(
        [
            DraftFaults(parsed=True, lines=("line one", "line two")),
            DraftFaults(parsed=True, lines=()),
        ],
        [],
    )
    clean_back_result = _run_writer(
        _Agent(_send_back_script()), faults=clean_back_faults, emit=lambda line: None
    )
    assert clean_back_result.text == _SECOND_SPEC
    assert clean_back_result.fault_lines == ()

    # A send-back still faulted carries the second judgement's lines, not
    # the first's.
    still_faulted = _faults_double(
        [
            DraftFaults(parsed=True, lines=("line one", "line two")),
            DraftFaults(parsed=True, lines=("line three", "line four")),
        ],
        [],
    )
    still_faulted_result = _run_writer(
        _Agent(_send_back_script()), faults=still_faulted, emit=lambda line: None
    )
    assert still_faulted_result.text == _SECOND_SPEC
    assert still_faulted_result.fault_lines == ("line three", "line four")

    # A send-back whose own text does not parse leaves the first text
    # standing, with the first judgement's lines, not the send-back's own.
    unparsed_send_back = _faults_double(
        [
            DraftFaults(parsed=True, lines=("line one", "line two")),
            DraftFaults(parsed=False, lines=("line five", "line six")),
        ],
        [],
    )
    unparsed_send_back_result = _run_writer(
        _Agent(_send_back_script()),
        faults=unparsed_send_back,
        emit=lambda line: None,
    )
    assert unparsed_send_back_result.text == _WRITE_SPEC
    assert unparsed_send_back_result.fault_lines == ("line one", "line two")

    # Neither text parses: the newest text carries its own lines, not the
    # first's.
    neither_parsed = _faults_double(
        [
            DraftFaults(parsed=False, lines=("line one",)),
            DraftFaults(parsed=False, lines=("line two",)),
        ],
        [],
    )
    neither_parsed_result = _run_writer(
        _Agent(_send_back_script()), faults=neither_parsed, emit=lambda line: None
    )
    assert neither_parsed_result.text == _SECOND_SPEC
    assert neither_parsed_result.fault_lines == ("line two",)

    # A send-back whose work turn raises ends in `_give_up`, which hands
    # back the lines of the text it returns.
    raised_script = [
        _draft(cost=0.5, session_id="s-1", num_turns=7),
        _write_extract(session_id="s-2", cost=0.25, num_turns=7),
        implement.AgentFailed(
            "boom", _attempt(session_id="s-3", cost=0.1, num_turns=3)
        ),
    ]
    gave_up_faults = _faults_double(
        [DraftFaults(parsed=True, lines=("line one", "line two"))], []
    )
    gave_up_result = _run_writer(
        _Agent(raised_script), faults=gave_up_faults, emit=lambda line: None
    )
    assert gave_up_result.text == _WRITE_SPEC
    assert gave_up_result.fault_lines == ("line one", "line two")


def test_a_draft_intake_refuses_is_named_by_intakes_own_error_and_reaches_no_gate():
    from saffron import intake
    from saffron.spec_review import DraftFaults, draft_faults

    def _expected(text):
        try:
            spec = intake.parse_spec(text)
            intake.refuse_inline_mutants(spec)
        except intake.SpecError as exc:
            return str(exc)
        raise AssertionError("expected a SpecError")

    def _boom_judge(path, text):
        raise AssertionError("judge must not run on a draft intake refuses")

    object_wrong_version = (
        "---\nid: TE-1\ntitle: t\ntype: feature\n"
        "acceptance:\n"
        "  - claim: c\n    witness: t.py::test_w\n"
        "    wrong_versions:\n"
        "      - file: a.py\n"
        "---\n\nbody\n"
    )
    no_frontmatter = "no frontmatter here\n"
    both_criteria_forms = (
        "---\nid: TE-1\ntitle: t\ntype: feature\n"
        "acceptance:\n"
        "  - claim: c\n    witness: t.py::test_w\n"
        "---\n\n## Acceptance criteria\n- [ ] something\n"
    )
    inline_mutant = (
        "---\nid: TE-1\ntitle: t\ntype: feature\n"
        "acceptance:\n"
        "  - claim: the total is clamped at zero\n"
        "    witness: tests/test_billing.py::test_never_negative\n"
        "    mutant:\n"
        "      file: saffron/billing.py\n"
        "      find: 'max(total, 0)'\n"
        "      replace: 'total'\n"
        "---\n\nbody\n"
    )

    for text in (
        object_wrong_version,
        no_frontmatter,
        both_criteria_forms,
        inline_mutant,
    ):
        emitted: list[str] = []
        result = draft_faults(
            text, path="custom/path.md", judge=_boom_judge, emit=emitted.append
        )
        assert result == DraftFaults(parsed=False, lines=(_expected(text),))
        assert emitted == []


def test_a_draft_the_form_gates_fail_is_named_line_by_line_at_its_path():
    from saffron.spec_review import DraftFaults, draft_faults

    valid_text = (
        "---\nid: TE-2\ntitle: t\ntype: chore\n"
        "acceptance:\n"
        "  - claim: c\n    witness: t.py::test_w\n"
        "---\n\nbody\n"
    )

    calls: list[tuple[str, str]] = []

    def _judge_two(path, text):
        calls.append((path, text))
        return ["line a", "line b"]

    result = draft_faults(
        valid_text, path="given/path.md", judge=_judge_two, emit=lambda line: None
    )
    assert result == DraftFaults(parsed=True, lines=("line a", "line b"))
    assert calls == [("given/path.md", valid_text)]

    calls.clear()
    result = draft_faults(
        valid_text, path=None, judge=_judge_two, emit=lambda line: None
    )
    assert result == DraftFaults(parsed=True, lines=("line a", "line b"))
    assert calls == [(".saffron/specs/TE-2.md", valid_text)]

    def _judge_none(path, text):
        return []

    result = draft_faults(
        valid_text, path=None, judge=_judge_none, emit=lambda line: None
    )
    assert result == DraftFaults(parsed=True, lines=())

    result = draft_faults(valid_text, path=None, judge=None, emit=lambda line: None)
    assert result == DraftFaults(parsed=True, lines=())


def test_a_form_judgement_that_raises_sends_nothing_back_and_says_so():
    from saffron.spec_review import DraftFaults, draft_faults

    valid_text = (
        "---\nid: TE-3\ntitle: t\ntype: chore\n"
        "acceptance:\n"
        "  - claim: c\n    witness: t.py::test_w\n"
        "---\n\nbody\n"
    )

    def _judge_raises(path, text):
        raise RuntimeError("judge exploded")

    emitted: list[str] = []
    result = draft_faults(
        valid_text, path=None, judge=_judge_raises, emit=emitted.append
    )
    assert result == DraftFaults(parsed=True, lines=())
    assert len(emitted) == 1
    assert "RuntimeError" in emitted[0]
    assert "judge exploded" in emitted[0]
