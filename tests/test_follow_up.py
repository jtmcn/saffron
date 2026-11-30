"""`saffron.follow_up` (backlog item b-792ab2, step 7): turning a stack
batch's qualified end-review findings into follow-up spec candidates.

Imported inside each test body, never at module scope. The module does
not exist at this spec's own tree base, and a module-scope import would
fail collection under `revert`.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from saffron.agents.artifacts import hash_artifact
from saffron.agents.findings import Finding
from saffron.end_review import LayerFields, LayerReview, StackReview, layer_fields
from saffron.intake import Mutant
from saffron.ledger import Ledger
from saffron.phases import review
from saffron.qualify import FollowUpGroup, Qualification, Qualified
from saffron.record.memory import MemoryRecord

_GIT = ("-c", "user.email=t@example.com", "-c", "user.name=Test")


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *_GIT, "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def _write(repo: Path, path: str, text: str) -> None:
    full = repo / path
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_text(text)


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD").strip()


def _green_judge(path: str, text: str) -> list[str]:
    """The judge double every test but the judge's own uses: always green."""
    return []


def _mirror(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """`base`, `H1` and `H2`, as the spec's notes table describes them."""
    mirror = tmp_path / "mirror"
    mirror.mkdir()
    _git(mirror, "init", "-q")
    _write(mirror, "src/a.py", "alpha\n")
    _write(mirror, "src/b.py", "beta\nbeta_l2\n")
    _write(mirror, "src/c.py", "gamma\n")
    _write(mirror, "tests/test_a.py", "def test_a(): pass\n")
    _write(mirror, "tests/test_c.py", "def test_c(): pass\n")
    shas = {"base": _commit(mirror, "base")}
    _write(mirror, "src/a.py", "alpha_new\n")
    _write(mirror, "tests/test_a.py", "def test_a(): assert True\n")
    shas["H1"] = _commit(mirror, "H1")
    _write(mirror, "src/b.py", "beta\nbeta_rate\n")
    _write(mirror, "src/c.py", "gamma gamma\n")
    _write(mirror, "tests/test_b.py", "def test_b(): pass\n")
    shas["H2"] = _commit(mirror, "H2")
    return mirror, shas


def _spec_text(fields: dict, body: str = "Follow-up body.") -> str:
    front = yaml.safe_dump(fields, sort_keys=False)
    return f"---\n{front}---\n{body}\n"


_ONE_MD_FIELDS = {
    "id": "SA-0101",
    "title": "One",
    "type": "feature",
    "budget_usd": 12.0,
    "touches": ["src/a.py"],
}
ONE_MD_TEXT = _spec_text(_ONE_MD_FIELDS)


def _specs_dir(tmp_path: Path) -> Path:
    specs = tmp_path / "specs"
    specs.mkdir()
    _write(specs, "one.md", ONE_MD_TEXT)
    _write(
        specs,
        "SA-0102-two.md",
        _spec_text(
            {
                "id": "SA-0102",
                "title": "Two",
                "type": "feature",
                "budget_usd": 12.0,
                "touches": ["src/b.py"],
            }
        ),
    )
    _write(
        specs,
        "SB-0400-other.md",
        _spec_text({"id": "SB-0400", "title": "Other", "type": "feature"}),
    )
    (specs / "done").mkdir()
    _write(
        specs / "done",
        "SA-0105-old.md",
        _spec_text({"id": "SA-0105", "title": "Old", "type": "feature"}),
    )
    return specs


def _revision(spec_id: str, *, budget: float, body: str) -> str:
    return _spec_text(
        {
            "id": spec_id,
            "title": "Two",
            "type": "feature",
            "budget_usd": budget,
            "touches": ["src/b.py"],
        },
        body=body,
    )


def _build(
    tmp_path: Path, *, routed: bool = False, origin: str = "https://example/o"
) -> SimpleNamespace:
    """The arrangement every test in this module shares: the mirror's three
    commits, the four spec files, and the five tasks the spec's notes
    describe, in the order given.

    `routed`, `False` by default, builds a real `RoutedRecord` over
    `mirror` and `origin` instead of the usual `MemoryRecord` pair.
    """
    mirror, shas = _mirror(tmp_path)
    specs_dir = _specs_dir(tmp_path)
    if routed:
        from saffron.record.routed import RoutedRecord

        record = RoutedRecord(lambda key: ledger.record_home(key))
    else:
        record = MemoryRecord()
    ledger = Ledger(tmp_path / "ledger.db", record=record)
    repo_id = ledger.upsert_repo("acme", origin, str(mirror), policy_sha=None)
    batch_id = ledger.create_batch(100.0)

    run_before = ledger.create_run(repo_id, shas["base"])
    task_before = ledger.create_task(run_before, "SA-0102", "b" * 64, "saffron/before")
    ledger.record_spec_text(
        task_before,
        origin="revision",
        spec_id="SA-0102",
        path=".saffron/specs/SA-0102-two.md",
        text=_revision("SA-0102", budget=9.0, body="before"),
    )

    run_101 = ledger.create_run(repo_id, shas["base"], batch_id)
    task_101 = ledger.create_task(run_101, "SA-0101", "1" * 64, "saffron/SA-0101")
    attempt_101 = ledger.open_attempt(task_101, phase="IMPLEMENTING")
    ledger.close_attempt(
        attempt_101,
        session_id=None,
        subtype="success",
        terminal_reason=None,
        num_turns=5,
        cost_usd_est=0.5,
    )
    ledger.set_task_package(
        task_101, "READY_FOR_REVIEW", "saffron/SA-0101", shas["H1"], "https://pr/101"
    )
    ledger.record_stack_layer(
        task_101, position=1, predecessor_task_id=None, generation=1
    )

    run_102 = ledger.create_run(repo_id, shas["base"], batch_id)
    task_102 = ledger.create_task(run_102, "SA-0102", "2" * 64, "saffron/SA-0102")
    ledger.record_spec_text(
        task_102,
        origin="revision",
        spec_id="SA-0102",
        path=".saffron/specs/SA-0102-two.md",
        text=_revision("SA-0102", budget=9.0, body="draft body"),
    )
    ledger.record_spec_text(
        task_102,
        origin="revision",
        spec_id="SA-0102",
        path=".saffron/specs/SA-0102-two.md",
        text=_revision("SA-0102", budget=10.0, body="revised body"),
    )
    ledger.set_task_package(
        task_102, "READY_FOR_REVIEW", "saffron/SA-0102", shas["H2"], "https://pr/102"
    )
    ledger.record_stack_layer(
        task_102, position=2, predecessor_task_id=task_101, generation=1
    )

    run_after = ledger.create_run(repo_id, shas["base"])
    task_after = ledger.create_task(run_after, "SA-0102", "3" * 64, "saffron/after")
    ledger.record_spec_text(
        task_after,
        origin="revision",
        spec_id="SA-0102",
        path=".saffron/specs/SA-0102-two.md",
        text=_revision("SA-0102", budget=8.0, body="after"),
    )

    run_107 = ledger.create_run(repo_id, shas["base"])
    ledger.create_task(run_107, "SA-0107", "7" * 64, "saffron/SA-0107")

    return SimpleNamespace(
        record=record,
        ledger=ledger,
        repo_id=repo_id,
        batch_id=batch_id,
        mirror=mirror,
        shas=shas,
        specs_dir=specs_dir,
        task_101=task_101,
        task_102=task_102,
        task_before=task_before,
        task_after=task_after,
    )


def _stack(built: SimpleNamespace) -> StackReview:
    key_101 = built.ledger.record_key(built.task_101)
    key_102 = built.ledger.record_key(built.task_102)
    fields = {
        key_101: layer_fields(built.ledger, key_101),
        key_102: layer_fields(built.ledger, key_102),
    }
    return StackReview(
        join=review.LensReview("join", []),
        layers=[LayerReview(key_102, []), LayerReview(key_101, [])],
        fields=fields,
    )


def _finding(lens, severity, file, line, claim, probe=None, verdict=None) -> Finding:
    finding = Finding(
        lens=lens, severity=severity, file=file, line=line, claim=claim, probe=probe
    )
    if verdict is not None:
        finding.probe_verdict = verdict
    return finding


def _q(task_key: str, finding: Finding) -> Qualified:
    return Qualified(task_key=task_key, finding=finding, outcome="qualified", reason="")


def _candidate(
    id_: str,
    *,
    type_: str = "feature",
    budget: float = 10.0,
    touches: tuple[str, ...] = ("src/b.py", "tests/test_b.py"),
    depends_on: tuple[str, ...] = (),
    title: str = "A layer's rate, re-read",
    claims: tuple[str, ...] = ("claim-rate", "claim-concern-b"),
    mutant: tuple[str, str, str] | None = None,
) -> str:
    acceptance = []
    for i, claim in enumerate(claims):
        entry: dict = {"claim": claim, "witness": f"tests/test_b.py::test_w{i}"}
        if mutant is not None and i == 0:
            entry["mutant"] = {
                "file": mutant[0],
                "find": mutant[1],
                "replace": mutant[2],
            }
        acceptance.append(entry)
    fields: dict = {
        "id": id_,
        "title": title,
        "type": type_,
        "budget_usd": budget,
        "touches": list(touches),
        "acceptance": acceptance,
    }
    if depends_on:
        fields["depends_on"] = list(depends_on)
    return _spec_text(fields)


def _mint_stub(ledger: Ledger, repo_id: int, base_sha: str, calls: list):
    def mint(candidate):
        calls.append(candidate)
        run_id = ledger.create_run(repo_id, base_sha)
        return ledger.create_task(
            run_id,
            candidate.spec.id,
            candidate.spec_sha,
            f"saffron/{candidate.spec.id}",
            risk=candidate.spec.risk,
            budget_usd=candidate.spec.budget_usd,
        )

    return mint


def _write_stub(calls: list, turns: list):
    def write(group, prompt):
        calls.append((group, prompt))
        turn = turns[len(calls) - 1]
        if isinstance(turn, BaseException):
            raise turn
        from saffron import spec_review

        if isinstance(turn, spec_review.SpecWriterSession):
            return turn
        return spec_review.SpecWriterSession(
            text=turn,
            cost_usd=0.25,
            error=None,
            resets_at=None,
            session_id=f"s{len(calls)}",
            num_turns=3,
            spec_sha=hash_artifact(turn),
        )

    return write


def _qualify_stub(calls: list, groups: list[FollowUpGroup], pool: list[Qualified]):
    def qualify(layers, join):
        calls.append((layers, join))
        return Qualification(groups=list(groups), pool=list(pool))

    return qualify


def _eighteen_groups(
    key_101: str, key_102: str, *, findings: dict
) -> list[FollowUpGroup]:
    def g(file, *keyed):
        return FollowUpGroup(task_key=key_102, file=file, findings=tuple(keyed))

    return [
        g(
            "src/b.py",
            _q(key_102, findings["rate"]),
            _q(key_102, findings["concern_b"]),
            _q(key_102, findings["gone"]),
        ),  # 1
        FollowUpGroup(
            task_key=key_101,
            file="src/a.py",
            findings=(_q(key_101, findings["concern_a"]),),
        ),  # 2
        g("src/b.py", _q(key_102, findings["concern_b"])),  # 3
        g("src/b.py", _q(key_102, findings["concern_b"])),  # 4
        g("src/b.py", _q(key_102, findings["concern_b"])),  # 5
        g("src/b.py", _q(key_102, findings["concern_b"])),  # 6
        g("src/b.py", _q(key_102, findings["concern_b"])),  # 7
        g("src/b.py", _q(key_102, findings["concern_b"])),  # 8
        g(
            "src/b.py", _q(key_102, findings["rate"]), _q(key_102, findings["gone"])
        ),  # 9
        g("src/b.py", _q(key_102, findings["concern_b"])),  # 10
        g("src/b.py", _q(key_102, findings["concern_b"])),  # 11
        g("src/b.py", _q(key_102, findings["concern_b"])),  # 12
        g("src/b.py", _q(key_102, findings["concern_b"])),  # 13
        g("src/b.py", _q(key_102, findings["concern_b"])),  # 14
        FollowUpGroup(
            task_key=key_101,
            file="src/b.py",
            findings=(_q(key_101, findings["gone"]), _q(key_101, findings["lost"])),
        ),  # 15
        g("src/c.py", _q(key_102, findings["gamma"])),  # 16
        g("src/b.py", _q(key_102, findings["rate"])),  # 17
        g("src/b.py", _q(key_102, findings["concern_b"])),  # 18
    ]


def _shared_findings() -> dict:
    return {
        "rate": _finding(
            "spec",
            "blocker",
            "src/b.py",
            2,
            "claim-rate",
            Mutant(file="src/b.py", find="beta_rate", replace="beta_slow"),
            "survived",
        ),
        "gone": _finding(
            "spec",
            "blocker",
            "src/b.py",
            2,
            "claim-gone",
            Mutant(file="src/b.py", find="beta_l2", replace="beta_dead"),
            "survived",
        ),
        "lost": _finding(
            "spec",
            "blocker",
            "src/b.py",
            3,
            "claim-lost",
            Mutant(file="src/gone.py", find="alpha", replace="alpha_dead"),
            "survived",
        ),
        "concern_b": _finding("spec", "concern", "src/b.py", 1, "claim-concern-b"),
        "concern_a": _finding("spec", "concern", "src/a.py", 1, "claim-concern-a"),
        "gamma": _finding(
            "adequacy",
            "blocker",
            "src/c.py",
            1,
            "claim-gamma",
            Mutant(file="src/c.py", find="gamma", replace="delta"),
            "survived",
        ),
    }


def _eighteen_turns() -> list:
    from saffron import spec_review

    return [
        _candidate("SA-0108"),  # 1 accepted
        _candidate(
            "SA-0109",
            budget=11.0,
            touches=("src/a.py", "tests/test_b.py"),
            title="Alpha note",
            claims=("claim-concern-a",),
        ),  # 2 accepted
        _candidate("SA-0999", claims=("claim-concern-b",)),  # 3 id
        _candidate("SA-0110", type_="refactor", claims=("claim-concern-b",)),  # 4 type
        _candidate(
            "SA-0110",
            depends_on=("SA-0001",),
            budget=11.0,
            claims=("claim-concern-b",),
        ),  # 5 budget (depends_on alone would now be cut and let through)
        _candidate("SA-0110", budget=11.0, claims=("claim-concern-b",)),  # 6 budget
        _candidate(
            "SA-0110", touches=("src/**",), claims=("claim-concern-b",)
        ),  # 7 touches (glob)
        _candidate(
            "SA-0110", touches=(), claims=("claim-concern-b",)
        ),  # 8 touches (empty)
        _candidate(
            "SA-0110",
            claims=("claim-rate",),
            mutant=("src/b.py", "beta_rate", "beta_x"),
        ),  # 9 mutant
        _candidate(
            "SA-0110",
            touches=("src/b.py", "src/c.py"),
            claims=("claim-concern-b",),
        ),  # 10 touches (unchanged file)
        _candidate(
            "SA-0110",
            touches=("src/b.py", "tests/test_c.py"),
            claims=("claim-concern-b",),
        ),  # 11 touches (untouched test)
        "not a spec at all\n",  # 12 parse (first draft)
        "---\n- `broken\n---\nbody\n",  # 12 parse (second draft, sent back once)
        spec_review.SpecWriterSession(
            text="",
            cost_usd=0.25,
            error="idle bound",
            resets_at=None,
            session_id="s13",
            num_turns=3,
            spec_sha=None,
        ),  # 13 error
        RuntimeError("cell gone"),  # 14 raise
        _candidate(
            "SA-0110",
            title="(-)",
            claims=("claim-rate",),
        ),  # 17 accepted
    ]


def test_a_group_the_host_refuses_or_the_sub_cap_cannot_cover_goes_to_the_pool(
    tmp_path, monkeypatch
):
    from saffron import follow_up, spec_review

    monkeypatch.setattr(spec_review, "SPEC_WRITER_SESSION_USD", 1.0)

    built = _build(tmp_path)
    stack = _stack(built)
    key_101 = built.ledger.record_key(built.task_101)
    key_102 = built.ledger.record_key(built.task_102)
    findings = _shared_findings()
    groups = _eighteen_groups(key_101, key_102, findings=findings)
    pool = [
        Qualified(
            key_102,
            _finding("spec", "note", "src/z.py", 1, "stray-1"),
            "unanchored",
            "",
        ),
        Qualified(
            key_102, _finding("spec", "note", "src/z.py", 2, "stray-2"), "note", ""
        ),
    ]

    qualify_calls: list = []
    write_calls: list = []
    mint_calls: list = []
    pooled: list = []
    emitted: list = []

    candidates = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub(qualify_calls, groups, pool),
        write=_write_stub(write_calls, _eighteen_turns()),
        judge=_green_judge,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], mint_calls),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=4.5,
        emit=emitted.append,
        pooled=pooled,
    )

    assert qualify_calls == [(stack.layers, stack.join)]
    assert len(emitted) == 19
    assert "2" in emitted[0]
    assert len(write_calls) == 16
    assert len(candidates) == 3
    assert len(pooled) == 17

    got_claims = [tuple(q.finding.claim for q in p.group.findings) for p in pooled]
    assert got_claims == [
        ("claim-gone",),
        ("claim-concern-b",),
        ("claim-concern-b",),
        ("claim-concern-b",),
        ("claim-concern-b",),
        ("claim-concern-b",),
        ("claim-concern-b",),
        ("claim-gone",),
        ("claim-rate",),
        ("claim-concern-b",),
        ("claim-concern-b",),
        ("claim-concern-b",),
        ("claim-concern-b",),
        ("claim-concern-b",),
        ("claim-gone", "claim-lost"),
        ("claim-gamma",),
        ("claim-concern-b",),
    ]
    assert pooled[14].group.task_key == key_101
    for reason, needle in [
        (pooled[0].reason, "probe"),
        (pooled[1].reason, "id"),
        (pooled[2].reason, "type"),
        (pooled[3].reason, "budget"),
        (pooled[4].reason, "budget"),
        (pooled[5].reason, "touches"),
        (pooled[6].reason, "touches"),
        (pooled[7].reason, "probe"),
        (pooled[8].reason, "mutant"),
        (pooled[9].reason, "touches"),
        (pooled[10].reason, "touches"),
        (pooled[11].reason, "parse"),
        (pooled[12].reason, "error"),
        (pooled[13].reason, "raise"),
        (pooled[14].reason, "probe"),
        (pooled[15].reason, "probe"),
        (pooled[16].reason, "sub-cap"),
    ]:
        assert needle in reason, reason

    assert len(built.ledger.attempts(built.task_101)) == 1
    assert built.ledger.attempts(built.task_101)[0]["phase"] == "IMPLEMENTING"
    assert built.ledger.attempts(built.task_before) == []
    assert built.ledger.attempts(built.task_after) == []
    writing = [
        a
        for a in built.ledger.attempts(built.task_102)
        if a["phase"] == spec_review.WRITING_PHASE
    ]
    assert len(writing) == 12
    assert [a["subtype"] for a in writing].count("error") == 1
    assert built.ledger.batch_spend(built.batch_id) == pytest.approx(4.25)

    # SA-0110 is the highest id now, so the calls below start at SA-0111.

    # A reset time met earlier pools every later group with it too.
    reset_pool: list = []
    reset_calls: list = []
    reset_groups = [
        FollowUpGroup(key_102, "src/b.py", (_q(key_102, findings["concern_b"]),))
        for _ in range(3)
    ]
    reset_session = spec_review.SpecWriterSession(
        text="",
        cost_usd=0.1,
        error=None,
        resets_at=99999999,
        session_id="r1",
        num_turns=1,
        spec_sha=None,
    )
    reset_candidates = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], reset_groups, []),
        write=_write_stub(reset_calls, [reset_session]),
        judge=_green_judge,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], []),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=50.0,
        emit=lambda line: None,
        pooled=reset_pool,
    )
    assert reset_candidates == []
    assert len(reset_calls) == 1
    assert len(reset_pool) == 3
    assert all("rate limit" in p.reason for p in reset_pool)
    reset_writing = [
        a
        for a in built.ledger.attempts(built.task_102)
        if a["phase"] == spec_review.WRITING_PHASE
    ]
    assert len(reset_writing) == 13

    # `test_paths` that match nothing changed in the stack's range pools
    # every group with no write call at all.
    notest_pool: list = []
    notest_calls: list = []
    one_group = [
        FollowUpGroup(key_102, "src/b.py", (_q(key_102, findings["concern_b"]),))
    ]
    notest_candidates = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], one_group, []),
        write=_write_stub(notest_calls, []),
        judge=_green_judge,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], []),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["spec/**"],
        cap_usd=50.0,
        emit=lambda line: None,
        pooled=notest_pool,
    )
    assert notest_candidates == []
    assert notest_calls == []
    assert len(notest_pool) == 1
    assert "test path" in notest_pool[0].reason

    # `mint` raising propagates, leaving `pooled` holding whatever was
    # already decided.
    raise_pool: list = []
    two_groups = [
        FollowUpGroup(key_102, "src/b.py", (_q(key_102, findings["concern_b"]),)),
        FollowUpGroup(key_102, "src/b.py", (_q(key_102, findings["concern_b"]),)),
    ]
    turns = [
        _candidate("SA-0999", claims=("claim-concern-b",)),
        _candidate("SA-0111", claims=("claim-concern-b",)),
    ]

    def _raising_mint(candidate):
        raise RuntimeError("mint down")

    with pytest.raises(RuntimeError, match="mint down"):
        follow_up.write_follow_ups(
            built.ledger,
            stack,
            batch_key=str(built.batch_id),
            qualify=_qualify_stub([], two_groups, []),
            write=_write_stub([], turns),
            judge=_green_judge,
            mint=_raising_mint,
            mirror=built.mirror,
            specs_dir=built.specs_dir,
            repo_id=built.repo_id,
            test_paths=["tests/**"],
            cap_usd=50.0,
            emit=lambda line: None,
            pooled=raise_pool,
        )
    assert len(raise_pool) == 1
    assert "id" in raise_pool[0].reason


def test_an_accepted_follow_up_is_a_minted_task_with_its_text_and_its_writers_cost(
    tmp_path, monkeypatch
):
    from saffron import follow_up, spec_review

    monkeypatch.setattr(spec_review, "SPEC_WRITER_SESSION_USD", 1.0)

    built = _build(tmp_path)
    stack = _stack(built)
    key_101 = built.ledger.record_key(built.task_101)
    key_102 = built.ledger.record_key(built.task_102)
    findings = _shared_findings()
    groups = _eighteen_groups(key_101, key_102, findings=findings)
    turns = _eighteen_turns()

    write_calls: list = []
    mint_calls: list = []
    pooled: list = []

    candidates = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], groups, []),
        write=_write_stub(write_calls, turns),
        judge=_green_judge,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], mint_calls),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=4.5,
        emit=lambda line: None,
        pooled=pooled,
    )

    assert [c.spec.id for c in candidates] == ["SA-0108", "SA-0109", "SA-0110"]
    assert candidates[0].path == Path(
        ".saffron/specs/SA-0108-a-layer-s-rate-re-read.md"
    )
    assert candidates[2].path == Path(".saffron/specs/SA-0110-follow-up.md")
    assert candidates[1].path.name.startswith("SA-0109-")

    assert all(c.task_id is None for c in mint_calls)
    other_ids = {built.task_101, built.task_102, built.task_before, built.task_after}
    for c in candidates:
        assert c.task_id is not None
        assert c.task_id not in other_ids

    for c in candidates:
        attempts = built.ledger.attempts(c.task_id)
        assert len(attempts) == 1
        attempt = attempts[0]
        assert attempt["phase"] == spec_review.WRITING_PHASE
        assert attempt["cost_usd_est"] == pytest.approx(0.25)
        assert attempt["num_turns"] == 3
        assert attempt["session_id"].startswith("s")

        row = built.ledger.spec_text(c.task_id)
        assert row["origin"] == "follow_up"
        assert row["spec_id"] == c.spec.id
        assert row["path"] == str(c.path)
        assert row["spec_sha"] == hash_artifact(row["text"])

        facts = built.record.read(built.ledger.record_key(c.task_id))
        assert [f.kind for f in facts] == [
            "task_created",
            "run_created",
            "attempt_opened",
            "attempt_closed",
            "spec_text",
        ]
        assert facts[2].batch_key is None
        assert facts[3].batch_key is None
        assert facts[4].batch_key == str(built.batch_id)

    assert candidates[0].spec_sha == hash_artifact(turns[0])

    prompt1 = write_calls[0][1]
    assert "SA-0108" in prompt1
    assert "budget_usd must not exceed 10.0" in prompt1
    assert "tests/test_a.py" in prompt1
    assert "tests/test_b.py" in prompt1
    assert "claim-rate" in prompt1
    assert "claim-concern-b" in prompt1
    assert "src/b.py:2" in prompt1
    assert "beta_rate" in prompt1
    assert "beta_slow" in prompt1
    assert "survived" in prompt1
    assert "revised body" in prompt1
    assert "+beta_rate" in prompt1
    assert built.shas["H2"] in prompt1
    assert "claim-gone" not in prompt1
    assert "draft body" not in prompt1
    assert "before" not in prompt1
    assert "after" not in prompt1
    assert "alpha_new" not in prompt1

    prompt2 = write_calls[1][1]
    assert "SA-0109" in prompt2
    assert "src/a.py" in prompt2
    assert "tests/test_b.py" in prompt2
    assert "+alpha_new" in prompt2
    assert built.shas["H1"] in prompt2
    assert built.shas["H2"] in prompt2
    assert ONE_MD_TEXT in prompt2
    assert "+beta_rate" not in prompt2


def test_a_follow_up_writers_attempt_records_the_model_its_session_names(
    tmp_path, monkeypatch
):
    """`write_follow_ups`'s `_charge` closes each spec-writing attempt it
    opens with that writer session's own `model`. The accepted follow-up's
    charges its minted task, and every pooled group's charges the layer's
    own task (SA-0205)."""
    from saffron import follow_up, spec_review

    monkeypatch.setattr(spec_review, "SPEC_WRITER_SESSION_USD", 1.0)

    built = _build(tmp_path)
    stack = _stack(built)
    key_102 = built.ledger.record_key(built.task_102)
    findings = _shared_findings()

    def g() -> FollowUpGroup:
        return FollowUpGroup(
            task_key=key_102,
            file="src/b.py",
            findings=(_q(key_102, findings["concern_b"]),),
        )

    groups = [g() for _ in range(5)]

    accepted_text = _candidate("SA-0108")
    wrong_id_text = _candidate("SA-0999", claims=("claim-concern-b",))
    turns = [
        spec_review.SpecWriterSession(
            text=accepted_text,
            cost_usd=0.25,
            error=None,
            resets_at=None,
            session_id="s-accepted",
            num_turns=3,
            spec_sha=hash_artifact(accepted_text),
            model="wm-accepted",
        ),
        spec_review.SpecWriterSession(
            text="",
            cost_usd=0.25,
            error="idle bound",
            resets_at=None,
            session_id="s-error",
            num_turns=3,
            spec_sha=None,
            model="wm-error",
        ),
        spec_review.SpecWriterSession(
            text="not a spec at all\n",
            cost_usd=0.25,
            error=None,
            resets_at=None,
            session_id="s-parse",
            num_turns=3,
            spec_sha=hash_artifact("not a spec at all\n"),
            model="wm-parse",
        ),
        # The parse group's second (sent-back) draft, which fails to parse
        # too and so pools on its second refusal rather than being resent.
        spec_review.SpecWriterSession(
            text="---\n- `broken\n---\nbody\n",
            cost_usd=0.25,
            error=None,
            resets_at=None,
            session_id="s-parse2",
            num_turns=3,
            spec_sha=hash_artifact("---\n- `broken\n---\nbody\n"),
            model="wm-parse2",
        ),
        spec_review.SpecWriterSession(
            text=wrong_id_text,
            cost_usd=0.25,
            error=None,
            resets_at=None,
            session_id="s-wrongid",
            num_turns=3,
            spec_sha=hash_artifact(wrong_id_text),
            model="wm-wrongid",
        ),
        # Last, since a rate-limited writer session pools every later group.
        spec_review.SpecWriterSession(
            text="",
            cost_usd=0.25,
            error=None,
            resets_at=1893456000,
            session_id="s-rate",
            num_turns=0,
            spec_sha=None,
            model="wm-rate",
        ),
    ]

    write_calls: list = []
    mint_calls: list = []
    pooled: list = []

    candidates = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], groups, []),
        write=_write_stub(write_calls, turns),
        judge=_green_judge,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], mint_calls),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=10.0,
        emit=lambda line: None,
        pooled=pooled,
    )

    assert [c.spec.id for c in candidates] == ["SA-0108"]
    accepted_attempts = built.ledger.attempts(candidates[0].task_id)
    assert len(accepted_attempts) == 1
    assert accepted_attempts[0]["model"] == "wm-accepted"

    pooled_attempts = built.ledger.attempts(built.task_102)
    assert [a["model"] for a in pooled_attempts] == [
        "wm-error",
        "wm-parse",
        "wm-parse2",
        "wm-wrongid",
        "wm-rate",
    ]


def test_a_follow_up_writers_facts_reach_the_origin_at_exit(tmp_path, monkeypatch):
    """The facts `write_follow_ups` writes reach the origin once
    `push_unpushed` runs, the way a command's own exit runs it: the
    accepted follow-up's attempt and `spec_text` facts on its minted
    task, and the attempts it charges to a pooled layer an earlier
    command already pushed."""
    from saffron import follow_up, spec_review
    from saffron.record.refs import RefsRecord
    from saffron.record.routed import RoutedRecord
    from tests.conftest import bare_repo

    monkeypatch.setattr(spec_review, "SPEC_WRITER_SESSION_USD", 1.0)

    origin = bare_repo(tmp_path / "origin.git")

    built = _build(tmp_path, routed=True, origin=str(origin))
    assert isinstance(built.ledger._record, RoutedRecord)
    refused = built.ledger._record.push_unpushed()
    assert refused == []

    stack = _stack(built)
    key_102 = built.ledger.record_key(built.task_102)
    assert key_102 is not None
    findings = _shared_findings()

    def g() -> FollowUpGroup:
        return FollowUpGroup(
            task_key=key_102,
            file="src/b.py",
            findings=(_q(key_102, findings["concern_b"]),),
        )

    groups = [g() for _ in range(5)]

    accepted_text = _candidate("SA-0108")
    wrong_id_text = _candidate("SA-0999", claims=("claim-concern-b",))
    turns = [
        spec_review.SpecWriterSession(
            text=accepted_text,
            cost_usd=0.25,
            error=None,
            resets_at=None,
            session_id="s-accepted",
            num_turns=3,
            spec_sha=hash_artifact(accepted_text),
            model="wm-accepted",
        ),
        spec_review.SpecWriterSession(
            text="",
            cost_usd=0.25,
            error="idle bound",
            resets_at=None,
            session_id="s-error",
            num_turns=3,
            spec_sha=None,
            model="wm-error",
        ),
        spec_review.SpecWriterSession(
            text="not a spec at all\n",
            cost_usd=0.25,
            error=None,
            resets_at=None,
            session_id="s-parse",
            num_turns=3,
            spec_sha=hash_artifact("not a spec at all\n"),
            model="wm-parse",
        ),
        # The parse group's second (sent-back) draft, which fails to parse
        # too and so pools on its second refusal rather than being resent.
        spec_review.SpecWriterSession(
            text="---\n- `broken\n---\nbody\n",
            cost_usd=0.25,
            error=None,
            resets_at=None,
            session_id="s-parse2",
            num_turns=3,
            spec_sha=hash_artifact("---\n- `broken\n---\nbody\n"),
            model="wm-parse2",
        ),
        spec_review.SpecWriterSession(
            text=wrong_id_text,
            cost_usd=0.25,
            error=None,
            resets_at=None,
            session_id="s-wrongid",
            num_turns=3,
            spec_sha=hash_artifact(wrong_id_text),
            model="wm-wrongid",
        ),
        # Last, since a rate-limited writer session pools every later group.
        spec_review.SpecWriterSession(
            text="",
            cost_usd=0.25,
            error=None,
            resets_at=1893456000,
            session_id="s-rate",
            num_turns=0,
            spec_sha=None,
            model="wm-rate",
        ),
    ]

    candidates = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], groups, []),
        write=_write_stub([], turns),
        judge=_green_judge,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], []),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=10.0,
        emit=lambda line: None,
        pooled=[],
    )
    assert [c.spec.id for c in candidates] == ["SA-0108"]

    refused = built.ledger._record.push_unpushed()
    assert refused == []

    accepted_key = built.ledger.record_key(candidates[0].task_id)
    assert accepted_key is not None
    accepted_kinds = [fact.kind for fact in RefsRecord(origin).read(accepted_key)]
    assert "attempt_opened" in accepted_kinds
    assert "attempt_closed" in accepted_kinds
    assert "spec_text" in accepted_kinds

    pooled_kinds = [fact.kind for fact in RefsRecord(origin).read(key_102)]
    assert pooled_kinds.count("attempt_opened") == 5
    assert pooled_kinds.count("attempt_closed") == 5


_NO_FRONTMATTER = "not a spec at all\n"
_BAD_YAML = "---\n- `broken\n---\nbody\n"


def _concern_group(task_key: str, file: str, claim: str) -> FollowUpGroup:
    return FollowUpGroup(
        task_key=task_key,
        file=file,
        findings=(_q(task_key, _finding("spec", "concern", file, 1, claim)),),
    )


def test_a_draft_that_does_not_parse_is_sent_back_once_with_its_error_and_then_minted(
    tmp_path, monkeypatch
):
    from saffron import follow_up, intake, spec_review

    monkeypatch.setattr(spec_review, "SPEC_WRITER_SESSION_USD", 1.0)

    built = _build(tmp_path)
    stack = _stack(built)
    key_102 = built.ledger.record_key(built.task_102)

    groups = [
        _concern_group(key_102, "src/b.py", "claim-no-frontmatter"),
        _concern_group(key_102, "src/b.py", "claim-bad-yaml"),
        _concern_group(key_102, "src/b.py", "claim-no-title"),
    ]
    no_title = _spec_text(
        {"id": "SA-0999", "type": "feature", "budget_usd": 5.0, "touches": ["src/b.py"]}
    )
    bad_drafts = [_NO_FRONTMATTER, _BAD_YAML, no_title]

    expected_errors = []
    for bad in bad_drafts:
        with pytest.raises(intake.SpecError) as exc_info:
            intake.parse_spec(bad)
        expected_errors.append(str(exc_info.value))

    write_calls: list = []

    def write(group, prompt):
        write_calls.append((group, prompt))
        i = len(write_calls) - 1
        if i % 2 == 0:
            text = bad_drafts[i // 2]
        else:
            match = re.search(r"^id: (\S+)$", prompt, re.MULTILINE)
            assert match is not None
            text = _candidate(match.group(1), touches=(group.file, "tests/test_b.py"))
        return spec_review.SpecWriterSession(
            text=text,
            cost_usd=0.5,
            error=None,
            resets_at=None,
            session_id=f"s{i + 1}",
            num_turns=2,
            spec_sha=hash_artifact(text),
        )

    emitted: list = []
    mint_calls: list = []
    pooled: list = []
    before = built.ledger.batch_spend(built.batch_id)

    candidates = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], groups, []),
        write=write,
        judge=_green_judge,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], mint_calls),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=50.0,
        emit=emitted.append,
        pooled=pooled,
    )

    assert pooled == []
    assert len(candidates) == 3
    assert len(write_calls) == 6

    for i, error in enumerate(expected_errors):
        first_prompt = write_calls[2 * i][1]
        second_prompt = write_calls[2 * i + 1][1]
        reason = f"follow-up text did not parse: {error}"
        assert second_prompt.startswith(first_prompt)
        rest = second_prompt[len(first_prompt) :]
        assert rest.index(reason) < rest.index(bad_drafts[i])
        assert any(
            key_102 in line and "src/b.py" in line and reason in line
            for line in emitted
        )

    writing = [
        a
        for a in built.ledger.attempts(built.task_102)
        if a["phase"] == spec_review.WRITING_PHASE
    ]
    assert len(writing) == 3
    assert all(a["cost_usd_est"] == pytest.approx(0.5) for a in writing)

    for c in candidates:
        attempts = built.ledger.attempts(c.task_id)
        assert len(attempts) == 1
        assert attempts[0]["cost_usd_est"] == pytest.approx(0.5)

    after = built.ledger.batch_spend(built.batch_id)
    assert after - before == pytest.approx(3.0)


def test_a_draft_sent_back_once_pools_on_its_second_refusal_and_never_past_the_sub_cap(
    tmp_path, monkeypatch
):
    from saffron import follow_up, spec_review

    built = _build(tmp_path)
    stack = _stack(built)
    key_102 = built.ledger.record_key(built.task_102)

    groups_a = [
        _concern_group(key_102, "src/b.py", f"claim-a{i}") for i in range(1, 12)
    ]

    type_test_draft = _candidate("SA-0108", type_="test", claims=("claim-a2b",))
    wrong_id_draft = _candidate("SA-0999", claims=("claim-a5",))
    type_refusal_draft = _candidate("SA-0108", type_="refactor", claims=("claim-a6",))
    depends_on_draft = _candidate(
        "SA-0108", depends_on=("SA-0001",), budget=999.0, claims=("claim-a7",)
    )
    budget_draft = _candidate("SA-0108", budget=999.0, claims=("claim-a8",))
    touches_draft = _candidate(
        "SA-0108", touches=("src/nope.py",), claims=("claim-a9",)
    )
    error_session = spec_review.SpecWriterSession(
        text="",
        cost_usd=0.25,
        error="idle bound",
        resets_at=None,
        session_id="s-a3b",
        num_turns=1,
        spec_sha=None,
    )
    reset_session = spec_review.SpecWriterSession(
        text="",
        cost_usd=0.1,
        error=None,
        resets_at=99999999,
        session_id="s-a10",
        num_turns=0,
        spec_sha=None,
    )
    turns_a = [
        _NO_FRONTMATTER,  # g1 call1 - parse fail
        _BAD_YAML,  # g1 call2 - parse fail again -> pooled
        _NO_FRONTMATTER,  # g2 call1 - parse fail
        type_test_draft,  # g2 call2 - validate (type) refusal -> pooled
        _NO_FRONTMATTER,  # g3 call1 - parse fail
        error_session,  # g3 call2 - error -> pooled
        _NO_FRONTMATTER,  # g4 call1 - parse fail
        RuntimeError("cell gone"),  # g4 call2 - raise -> pooled
        wrong_id_draft,  # g5 call1 - id refusal -> pooled
        type_refusal_draft,  # g6 call1 - type refusal -> pooled
        depends_on_draft,  # g7 call1 - cut depends_on, budget refusal -> pooled
        budget_draft,  # g8 call1 - budget refusal -> pooled
        touches_draft,  # g9 call1 - touches refusal -> pooled
        reset_session,  # g10 call1 - reset -> pooled, propagates to g11
    ]

    write_calls_a: list = []
    pooled_a: list = []
    candidates_a = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], groups_a, []),
        write=_write_stub(write_calls_a, turns_a),
        judge=_green_judge,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], []),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=50.0,
        emit=lambda line: None,
        pooled=pooled_a,
    )

    assert candidates_a == []
    assert len(pooled_a) == 11
    writing_a = [
        a["session_id"]
        for a in built.ledger.attempts(built.task_102)
        if a["phase"] == spec_review.WRITING_PHASE
    ]
    assert writing_a == [
        "s1",
        "s2",
        "s3",
        "s4",
        "s5",
        "s-a3b",
        "s7",
        "s9",
        "s10",
        "s11",
        "s12",
        "s13",
        "s-a10",
    ]
    assert pooled_a[3].reason.startswith("write raised ")
    expected_sequence = (
        [groups_a[0]] * 2
        + [groups_a[1]] * 2
        + [groups_a[2]] * 2
        + [groups_a[3]] * 2
        + [groups_a[4]]
        + [groups_a[5]]
        + [groups_a[6]]
        + [groups_a[7]]
        + [groups_a[8]]
        + [groups_a[9]]
    )
    assert [call[0] for call in write_calls_a] == expected_sequence

    # The second run tightens the sub-cap so group 2's own send-back is
    # priced against `spent` *after* group 1's second session is counted.
    monkeypatch.setattr(spec_review, "SPEC_WRITER_SESSION_USD", 1.0)
    groups_b = [
        _concern_group(key_102, "src/b.py", "claim-b1"),
        _concern_group(key_102, "src/b.py", "claim-b2"),
    ]
    turns_b = [_NO_FRONTMATTER, _BAD_YAML, _NO_FRONTMATTER]
    write_calls_b: list = []
    pooled_b: list = []
    candidates_b = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], groups_b, []),
        write=_write_stub(write_calls_b, turns_b),
        judge=_green_judge,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], []),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=1.5,
        emit=lambda line: None,
        pooled=pooled_b,
    )

    assert candidates_b == []
    assert len(write_calls_b) == 3
    assert len(pooled_b) == 2
    # Both pool with the parse reason: `send_back`'s sub-cap check pools
    # with the refusal `reason` it was given, never a message of its own.
    assert "did not parse" in pooled_b[0].reason
    assert "did not parse" in pooled_b[1].reason

    # A reset on a *second* (sent-back) session propagates to every later
    # group too, exactly as a first session's reset already does.
    reset_session_2 = spec_review.SpecWriterSession(
        text="",
        cost_usd=0.1,
        error=None,
        resets_at=99999999,
        session_id="s-c1b",
        num_turns=0,
        spec_sha=None,
    )
    groups_c = [
        _concern_group(key_102, "src/b.py", "claim-c1"),
        _concern_group(key_102, "src/b.py", "claim-c2"),
    ]
    turns_c = [_NO_FRONTMATTER, reset_session_2]
    write_calls_c: list = []
    pooled_c: list = []
    candidates_c = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], groups_c, []),
        write=_write_stub(write_calls_c, turns_c),
        judge=_green_judge,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], []),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=50.0,
        emit=lambda line: None,
        pooled=pooled_c,
    )

    assert candidates_c == []
    assert [call[0] for call in write_calls_c] == [groups_c[0], groups_c[0]]
    assert len(pooled_c) == 2
    assert "rate limit" in pooled_c[0].reason
    assert pooled_c[1].group == groups_c[1]
    assert "rate limit" in pooled_c[1].reason


def test_a_send_back_is_priced_at_its_boundary_and_logged_before_its_call(
    tmp_path, monkeypatch
):
    from saffron import follow_up, spec_review

    monkeypatch.setattr(spec_review, "SPEC_WRITER_SESSION_USD", 1.0)

    built = _build(tmp_path)
    stack = _stack(built)
    key_102 = built.ledger.record_key(built.task_102)
    group = _concern_group(key_102, "src/b.py", "claim-boundary")

    events: list = []

    def write(group_, prompt):
        events.append(("write", group_, prompt))
        turn_index = sum(1 for e in events if e[0] == "write") - 1
        text = [_NO_FRONTMATTER, _BAD_YAML][turn_index]
        return spec_review.SpecWriterSession(
            text=text,
            cost_usd=0.25,
            error=None,
            resets_at=None,
            session_id=f"se{turn_index + 1}",
            num_turns=1,
            spec_sha=hash_artifact(text),
        )

    def emit(line):
        events.append(("emit", line))

    pooled: list = []
    candidates = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], [group], []),
        write=write,
        judge=_green_judge,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], []),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=1.25,
        emit=emit,
        pooled=pooled,
    )

    assert candidates == []
    assert len(pooled) == 1
    assert events[0][0] == "emit"  # "N qualified findings joined no group"
    kinds = [kind for kind, *_ in events[1:]]
    assert kinds == ["write", "emit", "write", "emit"]
    assert "did not parse" in events[2][1]
    assert key_102 in events[2][1] and "src/b.py" in events[2][1]
    assert pooled[0].reason.startswith("follow-up text did not parse")
    # The pooled reason names the second draft's own parse error, never
    # the first's: the loop must rebind `session` to the resend's reply.
    assert "not valid YAML" in pooled[0].reason
    assert "no YAML frontmatter block" not in pooled[0].reason

    writing = [
        a
        for a in built.ledger.attempts(built.task_102)
        if a["phase"] == spec_review.WRITING_PHASE
    ]
    assert [a["session_id"] for a in writing] == ["se1", "se2"]


def test_a_draft_the_finishing_suite_fails_is_sent_back_once_with_its_failures_and_then_minted(
    tmp_path, monkeypatch
):
    from saffron import follow_up, spec_review

    monkeypatch.setattr(spec_review, "SPEC_WRITER_SESSION_USD", 1.0)

    built = _build(tmp_path)
    stack = _stack(built)
    key_102 = built.ledger.record_key(built.task_102)

    group_green = _concern_group(key_102, "src/b.py", "claim-g1")
    group_red = _concern_group(key_102, "src/b.py", "claim-r1")
    group_parse = _concern_group(key_102, "src/b.py", "claim-p1")
    group_refused = _concern_group(key_102, "src/b.py", "claim-v1")
    groups = [group_green, group_red, group_parse, group_refused]

    write_calls: list = []

    def write(group, prompt):
        write_calls.append((group, prompt))
        i = len(write_calls) - 1
        if i == 3:  # group_parse's first draft never parses.
            text = _NO_FRONTMATTER
        else:
            match = re.search(r"^id: (\S+)$", prompt, re.MULTILINE)
            assert match is not None
            candidate_id = match.group(1)
            claim = {
                0: "claim-g1-ok",  # group_green: judged green
                1: "claim-r1-bad",  # group_red call 1: judged red
                2: "claim-r1-good",  # group_red call 2 (resend): judged green
                4: "claim-p1-good",  # group_parse call 2 (resend): judged green
                5: "claim-v1",  # group_refused: wrong type, never judged
            }[i]
            type_ = "refactor" if i == 5 else "feature"
            text = _candidate(candidate_id, type_=type_, claims=(claim,))
        return spec_review.SpecWriterSession(
            text=text,
            cost_usd=0.5,
            error=None,
            resets_at=None,
            session_id=f"s{i + 1}",
            num_turns=2,
            spec_sha=hash_artifact(text),
        )

    judge_calls: list = []

    def judge(path: str, text: str) -> list[str]:
        judge_calls.append((path, text))
        if "claim-r1-bad" in text:
            return ["[tests] a.py:1 E1: boom", "[lint] b.py:2 E2: bad"]
        return []

    emitted: list = []
    mint_calls: list = []
    pooled: list = []

    candidates = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], groups, []),
        write=write,
        judge=judge,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], mint_calls),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=50.0,
        emit=emitted.append,
        pooled=pooled,
    )

    assert len(write_calls) == 6
    # group_parse's first draft and group_refused's draft are never judged.
    assert len(judge_calls) == 4
    # Each judged draft is judged at the path its mint would use.
    judged_green = [p for p, t in judge_calls if "claim-r1-bad" not in t]
    assert judged_green == [str(c.path) for c in mint_calls]
    assert len(candidates) == 3
    assert len(pooled) == 1
    assert pooled[0].group == group_refused
    assert "neither bug nor feature" in pooled[0].reason

    reason = (
        "the finishing suite failed it: [tests] a.py:1 E1: boom; [lint] b.py:2 E2: bad"
    )
    first_prompt = write_calls[1][1]
    second_prompt = write_calls[2][1]
    assert second_prompt.startswith(first_prompt)
    rest = second_prompt[len(first_prompt) :]
    # The two lines join with "; ", never ", ". A single failure could not
    # tell the two separators apart.
    assert ", ".join(["[tests] a.py:1 E1: boom", "[lint] b.py:2 E2: bad"]) not in rest
    assert rest.index(reason) < rest.index("claim-r1-bad")
    assert any(
        key_102 in line and "src/b.py" in line and reason in line for line in emitted
    )

    writing = [
        a
        for a in built.ledger.attempts(built.task_102)
        if a["phase"] == spec_review.WRITING_PHASE
    ]
    # The refused first session of group_red, group_parse's first (its
    # parse failure) and group_refused's only session, each charged once.
    assert [a["session_id"] for a in writing] == ["s2", "s4", "s6"]


def test_a_draft_the_finishing_suite_fails_twice_pools_with_its_second_failures_and_never_a_third_call(
    tmp_path, monkeypatch
):
    from saffron import follow_up, spec_review

    built = _build(tmp_path)
    stack = _stack(built)
    key_102 = built.ledger.record_key(built.task_102)

    gA, gB, gC, gD, gE, gF = [
        _concern_group(key_102, "src/b.py", f"claim-a{i}") for i in range(1, 7)
    ]
    draft_a1 = _candidate("SA-0108", claims=("claim-a1-try1",))
    draft_a2 = _candidate("SA-0108", claims=("claim-a1-try2",))
    draft_b1 = _candidate("SA-0108", claims=("claim-a2-try1",))
    draft_c1 = _candidate("SA-0108", claims=("claim-a3-try1",))
    draft_c2 = _candidate("SA-0108", type_="refactor", claims=("claim-a3-try2",))
    draft_d1 = _candidate("SA-0108", claims=("claim-a4-try1",))
    draft_e1 = _candidate("SA-0108", claims=("claim-a5-try1",))

    turns_a = [
        draft_a1,  # gA call1 - judge fails
        draft_a2,  # gA call2 (resend) - judge fails again -> pooled
        draft_b1,  # gB call1 - judge fails
        _NO_FRONTMATTER,  # gB call2 (resend) - parse fail -> pooled
        draft_c1,  # gC call1 - judge fails
        draft_c2,  # gC call2 (resend) - validate refuses -> pooled
        draft_d1,  # gD call1 - judge fails
        RuntimeError("cell gone"),  # gD call2 (resend) - write raises -> pooled
        draft_e1,  # gE call1 - the judge itself raises -> pooled, and gF too
    ]

    write_calls_a: list = []
    judge_calls_a: list = []

    def judge_a(path: str, text: str) -> list[str]:
        judge_calls_a.append((path, text))
        if "claim-a5-try1" in text:
            raise RuntimeError("judge cell gone")
        if "claim-a1-try1" in text:
            return ["[tests] a.py:1 E1: first-a1"]
        if "claim-a1-try2" in text:
            return ["[tests] a.py:1 E1: second-a1"]
        if "claim-a2-try1" in text:
            return ["[tests] a.py:1 E1: first-a2"]
        if "claim-a3-try1" in text:
            return ["[tests] a.py:1 E1: first-a3"]
        if "claim-a4-try1" in text:
            return ["[tests] a.py:1 E1: first-a4"]
        raise AssertionError(f"unexpected judge text: {text[:120]!r}")

    pooled_a: list = []
    candidates_a = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], [gA, gB, gC, gD, gE, gF], []),
        write=_write_stub(write_calls_a, turns_a),
        judge=judge_a,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], []),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=50.0,
        emit=lambda line: None,
        pooled=pooled_a,
    )

    assert candidates_a == []
    assert len(write_calls_a) == 9
    assert len(judge_calls_a) == 6
    assert len(pooled_a) == 6
    assert pooled_a[0].group == gA
    assert "the finishing suite failed it: " in pooled_a[0].reason
    assert "second-a1" in pooled_a[0].reason
    assert "first-a1" not in pooled_a[0].reason
    assert pooled_a[1].group == gB
    assert "did not parse" in pooled_a[1].reason
    assert pooled_a[2].group == gC
    assert "neither bug nor feature" in pooled_a[2].reason
    assert pooled_a[3].group == gD
    assert pooled_a[3].reason.startswith("write raised RuntimeError: cell gone")
    assert pooled_a[4].group == gE
    assert pooled_a[4].reason == "judge raised RuntimeError: judge cell gone"
    assert pooled_a[5].group == gF
    assert pooled_a[5].reason == pooled_a[4].reason

    writing_a = [
        a["session_id"]
        for a in built.ledger.attempts(built.task_102)
        if a["phase"] == spec_review.WRITING_PHASE
    ]
    assert writing_a == ["s1", "s2", "s3", "s4", "s5", "s6", "s7", "s9"]

    # A red first draft the sub-cap cannot cover pools with its own judge
    # reason, after one call: no resend is ever attempted.
    monkeypatch.setattr(spec_review, "SPEC_WRITER_SESSION_USD", 1.0)
    gG = _concern_group(key_102, "src/b.py", "claim-g1")
    draft_g1 = _candidate("SA-0108", claims=("claim-g1-try1",))

    write_calls_b: list = []
    judge_calls_b: list = []

    def judge_b(path: str, text: str) -> list[str]:
        judge_calls_b.append((path, text))
        return ["[tests] a.py:1 E1: g1-red"]

    pooled_b: list = []
    candidates_b = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], [gG], []),
        write=_write_stub(write_calls_b, [draft_g1]),
        judge=judge_b,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], []),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=1.2,
        emit=lambda line: None,
        pooled=pooled_b,
    )

    assert candidates_b == []
    assert len(write_calls_b) == 1
    assert len(judge_calls_b) == 1
    assert len(pooled_b) == 1
    assert "the finishing suite failed it: " in pooled_b[0].reason
    assert "g1-red" in pooled_b[0].reason
    assert "sub-cap" not in pooled_b[0].reason

    # A reset on the *second* (judge-sent-back) session propagates to every
    # later group too, exactly as it already does after a parse send-back.
    reset_session = spec_review.SpecWriterSession(
        text="",
        cost_usd=0.1,
        error=None,
        resets_at=99999999,
        session_id="s-h1b",
        num_turns=0,
        spec_sha=None,
    )
    gH, gI = [_concern_group(key_102, "src/b.py", f"claim-h{i}") for i in (1, 2)]
    draft_h1 = _candidate("SA-0108", claims=("claim-h1-try1",))

    write_calls_c: list = []
    judge_calls_c: list = []

    def judge_c(path: str, text: str) -> list[str]:
        judge_calls_c.append((path, text))
        return ["[tests] a.py:1 E1: h1-red"]

    pooled_c: list = []
    candidates_c = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], [gH, gI], []),
        write=_write_stub(write_calls_c, [draft_h1, reset_session]),
        judge=judge_c,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], []),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=50.0,
        emit=lambda line: None,
        pooled=pooled_c,
    )

    assert candidates_c == []
    assert [call[0] for call in write_calls_c] == [gH, gH]
    assert len(judge_calls_c) == 1
    assert len(pooled_c) == 2
    assert pooled_c[0].group == gH
    assert "rate limit" in pooled_c[0].reason
    assert pooled_c[1].group == gI
    assert "rate limit" in pooled_c[1].reason

    # A parse send-back spends the group's one send-back: a red judgement
    # on the resend pools it, and no third draft is written.
    gP = _concern_group(key_102, "src/b.py", "claim-p1")
    draft_p_red = _candidate("SA-0108", claims=("claim-p1-red",))
    draft_p_green = _candidate("SA-0108", claims=("claim-p1-green",))
    write_calls_d: list = []

    def judge_d(path: str, text: str) -> list[str]:
        return ["[tests] a.py:1 E1: p1-red"] if "claim-p1-red" in text else []

    pooled_d: list = []
    candidates_d = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], [gP], []),
        write=_write_stub(write_calls_d, [_NO_FRONTMATTER, draft_p_red, draft_p_green]),
        judge=judge_d,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], []),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=50.0,
        emit=lambda line: None,
        pooled=pooled_d,
    )

    assert candidates_d == []
    assert len(write_calls_d) == 2
    assert len(pooled_d) == 1
    assert pooled_d[0].reason.startswith("the finishing suite failed it: ")
    assert "p1-red" in pooled_d[0].reason


def test_a_draft_whose_citations_do_not_resolve_is_sent_back_once_then_minted_or_pooled(
    tmp_path, monkeypatch
):
    from saffron import follow_up, spec_review

    monkeypatch.setattr(spec_review, "SPEC_WRITER_SESSION_USD", 1.0)

    built = _build(tmp_path)
    stack = _stack(built)
    key_102 = built.ledger.record_key(built.task_102)

    group_c1 = _concern_group(key_102, "src/b.py", "claim-c1")
    group_c2 = _concern_group(key_102, "src/b.py", "claim-c2")
    group_c3 = _concern_group(key_102, "src/b.py", "claim-c3")
    group_c4 = _concern_group(key_102, "src/b.py", "claim-c4")
    group_c5 = _concern_group(key_102, "src/b.py", "claim-c5")
    group_c6 = _concern_group(key_102, "src/b.py", "claim-c6")
    groups = [group_c1, group_c2, group_c3, group_c4, group_c5, group_c6]

    write_calls: list = []

    def write(group, prompt):
        write_calls.append((group, prompt))
        i = len(write_calls) - 1
        match = re.search(r"^id: (\S+)$", prompt, re.MULTILINE)
        assert match is not None
        candidate_id = match.group(1)
        if i == 4:  # group_c3's first draft never parses.
            text = _NO_FRONTMATTER
        elif i == 6:  # group_c4's only draft declares a refused type.
            text = _candidate(candidate_id, type_="refactor", claims=("claim-c4-try1",))
        else:
            claim = {
                0: "claim-c1-try1",  # group_c1 call 1: cited red, judged green
                1: "claim-c1-try2",  # group_c1 call 2 (resend): green, minted
                2: "claim-c2-try1",  # group_c2 call 1: cited red, judged red
                3: "claim-c2-try2",  # group_c2 call 2 (resend): cited red again
                5: "claim-c3-try2",  # group_c3 call 2 (resend): cited red
                7: "claim-c5-try1",  # group_c5 call 1: cite raises
            }[i]
            text = _candidate(candidate_id, claims=(claim,))
        return spec_review.SpecWriterSession(
            text=text,
            cost_usd=0.5,
            error=None,
            resets_at=None,
            session_id=f"s{i + 1}",
            num_turns=2,
            spec_sha=hash_artifact(text),
        )

    cite_calls: list = []

    def cite(text: str) -> list[str]:
        cite_calls.append(text)
        if "claim-c1-try1" in text:
            return ["src/b.py:7-9: cite one", "src/b.py:9-10: cite one-b"]
        if "claim-c2-try1" in text:
            return ["src/b.py:20-25: cite two"]
        if "claim-c2-try2" in text:
            return ["src/b.py:20-25: cite two again"]
        if "claim-c3-try2" in text:
            return ["src/b.py:40-41: cite three"]
        if "claim-c5-try1" in text:
            raise RuntimeError("cite cell gone")
        return []

    judge_calls: list = []

    def judge(path: str, text: str) -> list[str]:
        judge_calls.append((path, text))
        if "claim-c2-try1" in text:
            return ["[tests] a.py:1 E1: c2-first"]
        return []

    emitted: list = []
    mint_calls: list = []
    pooled: list = []

    candidates = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], groups, []),
        write=write,
        judge=judge,
        cite=cite,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], mint_calls),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=50.0,
        emit=emitted.append,
        pooled=pooled,
    )

    assert len(write_calls) == 8
    assert len(candidates) == 1
    assert len(pooled) == 5

    # group_c1's own drafts were judged, read before the check that
    # group_c5's draft never reached a judge call.
    judged_texts = [t for _, t in judge_calls]
    assert any("claim-c1-try1" in t for t in judged_texts)
    assert any("claim-c1-try2" in t for t in judged_texts)
    assert not any("claim-c5-try1" in t for t in judged_texts)

    # groups one through three were each cited, read before the check
    # that group_c4's refused draft never reached a cite call.
    assert any("claim-c1-try1" in t for t in cite_calls)
    assert any("claim-c2-try1" in t for t in cite_calls)
    assert any("claim-c3-try2" in t for t in cite_calls)
    assert not any("claim-c4-try1" in t for t in cite_calls)

    reason_c1_first = (
        "2 citation(s) do not resolve: src/b.py:7-9: cite one; "
        "src/b.py:9-10: cite one-b"
    )
    g1_prompts = [p for g, p in write_calls if g == group_c1]
    assert reason_c1_first in g1_prompts[1]
    # The two lines join with "; ", never ", ".
    assert reason_c1_first.replace("; src", ", src") not in g1_prompts[1]

    # group_c2 was sent exactly one second draft.
    g2_prompts = [p for g, p in write_calls if g == group_c2]
    assert len(g2_prompts) == 2

    reason_c2_first = (
        "1 citation(s) do not resolve: src/b.py:20-25: cite two; "
        "the finishing suite failed it: [tests] a.py:1 E1: c2-first"
    )
    assert reason_c2_first in g2_prompts[1]
    # The two parts join with "; ", never ", ".
    assert reason_c2_first.replace("; the", ", the") not in g2_prompts[1]

    assert pooled[0].group == group_c2
    assert (
        pooled[0].reason
        == "1 citation(s) do not resolve: src/b.py:20-25: cite two again"
    )
    assert pooled[1].group == group_c3
    assert (
        pooled[1].reason == "1 citation(s) do not resolve: src/b.py:40-41: cite three"
    )
    assert pooled[2].group == group_c4
    assert "neither bug nor feature" in pooled[2].reason
    assert pooled[3].group == group_c5
    assert pooled[3].reason == "cite raised RuntimeError: cite cell gone"
    assert pooled[4].group == group_c6
    assert pooled[4].reason == pooled[3].reason

    writing = [
        a["session_id"]
        for a in built.ledger.attempts(built.task_102)
        if a["phase"] == spec_review.WRITING_PHASE
    ]
    # group_c1's resend minted under a new task, so only sessions charged
    # against the origin appear here, including group_c5's raising draft.
    assert writing == ["s1", "s3", "s4", "s5", "s6", "s7", "s8"]


def test_a_draft_citing_only_dev_null_is_minted_with_no_send_back(
    tmp_path, monkeypatch
):
    """b-296f38: a diff header's `/dev/null` is no citation at all, so a
    draft that cites only one with a range resolves on its first write. A
    draft citing a missing file still goes back to the writer once, in the
    same call. So does a draft citing `pkg/dev/null`, a near miss whose own
    defect line's text holds `/dev/null` as a substring: a send-back on it
    is lost if anything downstream drops a cite line by that substring
    instead of trusting the parse that already refused it."""
    from saffron import follow_up, spec_review
    from saffron.spec_citations import citation_defects

    monkeypatch.setattr(spec_review, "SPEC_WRITER_SESSION_USD", 1.0)

    built = _build(tmp_path)
    stack = _stack(built)
    key_102 = built.ledger.record_key(built.task_102)

    group_null = _concern_group(key_102, "src/b.py", "claim-null")
    group_missing = _concern_group(key_102, "src/b.py", "claim-missing")
    group_near_miss = _concern_group(key_102, "src/b.py", "claim-near-miss")
    groups = [group_null, group_missing, group_near_miss]

    def _cited(id_: str, claim: str, body: str) -> str:
        fields = {
            "id": id_,
            "title": "A layer's rate, re-read",
            "type": "feature",
            "budget_usd": 10.0,
            "touches": ["src/b.py", "tests/test_b.py"],
            "acceptance": [{"claim": claim, "witness": "tests/test_b.py::test_w0"}],
        }
        return _spec_text(fields, body=body)

    null_body = "The diff header holds its old side at `/dev/null:10-20` here."
    missing_body_1 = "The check reads `src/missing.py:3` for its shape."
    missing_body_2 = "The check reads `src/b.py:2` for its shape instead."
    near_miss_body_1 = "The check reads `pkg/dev/null:6` for its shape."
    near_miss_body_2 = "The check reads `src/b.py:1` for its shape instead."

    write_calls: list = []

    def write(group, prompt):
        write_calls.append((group, prompt))
        n = sum(1 for g, _ in write_calls if g == group)
        match = re.search(r"^id: (\S+)$", prompt, re.MULTILINE)
        assert match is not None
        candidate_id = match.group(1)
        if group == group_null:
            body = null_body if n == 1 else null_body + " again"
            claim = "claim-null"
        elif group == group_missing:
            body = missing_body_1 if n == 1 else missing_body_2
            claim = "claim-missing"
        else:
            body = near_miss_body_1 if n == 1 else near_miss_body_2
            claim = "claim-near-miss"
        text = _cited(candidate_id, claim, body)
        return spec_review.SpecWriterSession(
            text=text,
            cost_usd=0.5,
            error=None,
            resets_at=None,
            session_id=f"s{len(write_calls)}",
            num_turns=2,
            spec_sha=hash_artifact(text),
        )

    def cite(text: str) -> list[str]:
        return [str(d) for d in citation_defects(built.mirror, built.shas["H2"], text)]

    emitted: list = []
    mint_calls: list = []
    pooled: list = []

    candidates = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], groups, []),
        write=write,
        judge=_green_judge,
        cite=cite,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], mint_calls),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=50.0,
        emit=emitted.append,
        pooled=pooled,
    )

    assert [g for g, _ in write_calls] == [
        group_null,
        group_missing,
        group_missing,
        group_near_miss,
        group_near_miss,
    ]
    resent = [p for g, p in write_calls if g == group_missing][1]
    sha = built.shas["H2"]
    assert (
        f"1 citation(s) do not resolve: src/missing.py:3: no such file at {sha}"
        in resent
    )
    assert pooled == []
    assert len(candidates) == 3


def test_the_writers_prompt_names_bug_and_feature_as_the_only_types(tmp_path):
    from saffron import follow_up, intake

    built = _build(tmp_path)
    stack = _stack(built)
    key_102 = built.ledger.record_key(built.task_102)
    group = _concern_group(key_102, "src/b.py", "claim-types")

    write_calls: list = []
    candidates = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], [group], []),
        write=_write_with_assigned_id(write_calls),
        judge=_green_judge,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], []),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=50.0,
        emit=lambda line: None,
        pooled=[],
    )
    assert len(candidates) == 1

    from typing import get_args

    prompt = write_calls[0][1]
    names = get_args(intake.SpecType)
    patterns = {name: re.compile(rf"\b{name}\b") for name in names}

    type_lines = [
        line
        for line in prompt.splitlines()
        if any(p.search(line) for p in patterns.values())
    ]
    matched_sets = [
        {name for name, p in patterns.items() if p.search(line)} for line in type_lines
    ]
    assert {"bug", "feature"} in matched_sets


def test_a_hundred_dollar_night_writes_one_follow_up_at_the_writer_ceiling(tmp_path):
    from saffron import follow_up, spec_review

    assert follow_up.WRITER_SHARE == 0.25

    built = _build(tmp_path)
    stack = _stack(built)
    key_102 = built.ledger.record_key(built.task_102)
    concern = _finding("spec", "concern", "src/b.py", 1, "claim-concern-b")
    groups = [
        FollowUpGroup(key_102, "src/b.py", (_q(key_102, concern),)) for _ in range(3)
    ]
    ids = ["SA-0108", "SA-0109", "SA-0110"]

    def write(group, prompt):
        text = _candidate(ids[len(calls)], claims=("claim-concern-b",))
        calls.append(text)
        return spec_review.SpecWriterSession(
            text=text,
            cost_usd=spec_review.SPEC_WRITER_SESSION_USD,
            error=None,
            resets_at=None,
            session_id=f"w{len(calls)}",
            num_turns=2,
            spec_sha=hash_artifact(text),
        )

    calls: list = []
    pooled: list = []
    candidates = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], groups, []),
        write=write,
        judge=_green_judge,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], []),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=25.0,  # a $100 night's share, pinned apart from WRITER_SHARE itself
        emit=lambda line: None,
        pooled=pooled,
    )
    assert [c.spec.id for c in candidates] == ["SA-0108"]
    assert len(pooled) == 2


@pytest.mark.parametrize("share, expected", [(0.18, []), (0.37, ["SA-0108"])])
def test_a_sub_cap_of_18_dollars_writes_none_and_37_writes_two(
    tmp_path, share, expected
):
    """$18 is under one `SPEC_WRITER_SESSION_USD` ($23 today), so nothing
    is written. $37 covers one session but not a second, so only one is."""
    from saffron import follow_up, spec_review

    built = _build(tmp_path)
    stack = _stack(built)
    key_102 = built.ledger.record_key(built.task_102)
    concern = _finding("spec", "concern", "src/b.py", 1, "claim-concern-b")
    groups = [
        FollowUpGroup(key_102, "src/b.py", (_q(key_102, concern),)) for _ in range(3)
    ]
    ids = ["SA-0108", "SA-0109", "SA-0110"]

    def write(group, prompt):
        text = _candidate(ids[len(calls)], claims=("claim-concern-b",))
        calls.append(text)
        return spec_review.SpecWriterSession(
            text=text,
            cost_usd=spec_review.SPEC_WRITER_SESSION_USD,
            error=None,
            resets_at=None,
            session_id=f"w{len(calls)}",
            num_turns=2,
            spec_sha=hash_artifact(text),
        )

    calls: list = []
    pooled: list = []
    candidates = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], groups, []),
        write=write,
        judge=_green_judge,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], []),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=100.0 * share,
        emit=lambda line: None,
        pooled=pooled,
    )
    assert [c.spec.id for c in candidates] == expected


def test_the_next_spec_id_reads_both_spec_directories_and_the_repos_tasks(tmp_path):
    from saffron.follow_up import next_spec_id

    specs = tmp_path / "specs"
    specs.mkdir()
    (specs / "SA-0003-x.md").write_text("not a real spec\n")
    (specs / "SB-0900-x.md").write_text("not a real spec\n")
    # A name that carries "SA-0950" past its own start, so a pattern not
    # anchored on the prefix would read 950 as an SA number here.
    (specs / "ZSA-0950-decoy.md").write_text("not a real spec\n")
    (specs / "SA9999-nohyphen.md").write_text("not a real spec\n")
    ledger = Ledger(tmp_path / "ledger.db", record=MemoryRecord())
    repo_id = ledger.upsert_repo("acme", "https://example/o", "/m.git", policy_sha=None)
    other_repo_id = ledger.upsert_repo(
        "other", "https://example/o2", "/m2.git", policy_sha=None
    )

    assert next_spec_id("SA-0001", specs, ledger, repo_id) == "SA-0004"

    (specs / "done").mkdir()
    (specs / "done" / "SA-0012-y.md").write_text("not a real spec\n")
    assert next_spec_id("SA-0001", specs, ledger, repo_id) == "SA-0013"

    run = ledger.create_run(other_repo_id, base_sha="a" * 40)
    ledger.create_task(run, "SA-0090", "s" * 64, "saffron/SA-0090")
    assert next_spec_id("SA-0001", specs, ledger, repo_id) == "SA-0013"

    run = ledger.create_run(repo_id, base_sha="a" * 40)
    ledger.create_task(run, "SA-0020", "s" * 64, "saffron/SA-0020")
    assert next_spec_id("SA-0001", specs, ledger, repo_id) == "SA-0021"

    assert next_spec_id("SB-01", specs, ledger, repo_id) == "SB-901"


def test_the_next_spec_id_reads_the_default_branchs_spec_paths(tmp_path):
    """b-cbb6e7: finish 72 minted `SA-0356`, already merged on `main` by hand
    after the batch cut its base. A spec at the default branch's head counts,
    live or retired, and a tree with none changes nothing."""
    import subprocess

    from saffron.follow_up import next_spec_id

    mirror = tmp_path / "mirror"
    mirror.mkdir()

    def git(*args):
        return subprocess.run(
            ["git", *args], cwd=mirror, check=True, capture_output=True, text=True
        ).stdout.strip()

    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    (mirror / "README").write_text("r\n")
    git("add", "README")
    git("commit", "-qm", "bare")
    bare = git("rev-parse", "HEAD")
    done = mirror / ".saffron" / "specs" / "done"
    done.mkdir(parents=True)
    (done / "SA-0040-old.md").write_text("x\n")
    (mirror / ".saffron" / "specs" / "SA-0356-hand.md").write_text("x\n")
    git("add", ".saffron")
    git("commit", "-qm", "a spec merged by hand")
    head = git("rev-parse", "HEAD")
    specs = tmp_path / "specs"
    specs.mkdir()
    (specs / "SA-0355-x.md").write_text("x\n")

    assert next_spec_id("SA-0001", specs, None, None) == "SA-0356"
    assert next_spec_id("SA-0001", specs, None, None, tree=(mirror, head)) == "SA-0357"
    assert next_spec_id("SA-0001", specs, None, None, tree=(mirror, bare)) == "SA-0356"


def test_owning_specs_whole_word_check_calls_mirrors_word_pattern_not_a_restated_copy(
    monkeypatch,
):
    """`_owning_spec`'s whole-word check is `mirror`'s own `_word_pattern`,
    the one `unresolved_consumes` and `removed_name_readers` already call,
    not a restated copy of the same regex (SA-0450)."""
    from saffron import follow_up
    from saffron.repos import mirror as mirror_module

    assert follow_up._word_pattern is mirror_module._word_pattern
    assert not hasattr(follow_up, "_names_as_whole_word")

    calls: list[str] = []
    real_pattern = follow_up._word_pattern

    def spy(name):
        calls.append(name)
        return real_pattern(name)

    monkeypatch.setattr(follow_up, "_word_pattern", spy)

    unretired = [
        ("SA-0001", ["src/a.py"]),
        ("SA-00010", ["src/b.py"]),
    ]

    owner = follow_up._owning_spec(
        "fixed by SA-0001 for this file", "src/a.py", unretired
    )
    assert owner == "SA-0001"
    assert calls == ["SA-0001"]

    # SA-0001 is no whole-word match inside SA-00010, and SA-00010's touches
    # do not hold this file, so no spec owns it.
    calls.clear()
    long_id = "SA-00010"
    claim = "fixed by " + long_id
    assert follow_up._owning_spec(claim, "src/a.py", unretired) is None
    assert calls == ["SA-0001", long_id]

    # The pattern `_word_pattern` returns decides, so a second regex cannot.
    monkeypatch.setattr(follow_up, "_word_pattern", lambda name: re.compile("(?!)"))
    claim = "fixed by SA-0001 for this file"
    assert follow_up._owning_spec(claim, "src/a.py", unretired) is None


def test_a_stack_with_no_layers_writes_nothing_and_raises_nothing(tmp_path):
    from saffron import follow_up

    built = _build(tmp_path)
    lines: list[str] = []
    candidates = follow_up.write_follow_ups(
        built.ledger,
        StackReview(join=None, layers=[]),
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], [], []),
        write=lambda group, prompt: pytest.fail("no layer, no session"),
        judge=_green_judge,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], []),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=50.0,
        emit=lines.append,
        pooled=[],
    )
    assert candidates == []
    assert lines == ["0 qualified findings joined no group"]


def _write_with_assigned_id(calls: list):
    """A `write` double that reads the prompt's own `id:` line, rather
    than a fixed one: a sub-case that mints after an earlier one has
    already taken the next few ids needs whatever id `next_spec_id`
    assigned."""

    def write(group, prompt):
        from saffron import spec_review

        calls.append((group, prompt))
        match = re.search(r"^id: (\S+)$", prompt, re.MULTILINE)
        assert match is not None
        text = _candidate(match.group(1), touches=(group.file, "tests/test_b.py"))
        return spec_review.SpecWriterSession(
            text=text,
            cost_usd=0.25,
            error=None,
            resets_at=None,
            session_id=f"s{len(calls)}",
            num_turns=3,
            spec_sha=hash_artifact(text),
        )

    return write


def _extend_graded(mirror: Path, shas: dict[str, str]) -> None:
    """Extends `_mirror`'s `base`/`H1`/`H2` with a graded branch forking
    off `base`. `D` adds a test file, and `H1r` rebases `H1`'s own change
    onto it. `R1` is the bottom layer's own review commit, `H2r` restacks
    `H2`'s own change onto it, and `R2` is the top layer's own review
    commit. Mutates `shas` in place and leaves the working tree at `H2`.
    """

    def commit(message: str) -> str:
        _git(mirror, "add", "-A")
        _git(mirror, "commit", "-q", "-m", message)
        return _git(mirror, "rev-parse", "HEAD").strip()

    _git(mirror, "checkout", "-q", shas["base"])
    _write(mirror, "tests/test_d.py", "def test_d(): pass\n")
    shas["D"] = commit("D")

    _write(mirror, "src/a.py", "alpha_new\n")
    _write(mirror, "tests/test_a.py", "def test_a(): assert True\n")
    shas["H1r"] = commit("H1r")

    _write(mirror, "tests/test_e.py", "def test_e(): pass\n")
    shas["R1"] = commit("R1")

    _write(mirror, "src/b.py", "beta\nbeta_rate\n")
    _write(mirror, "src/c.py", "gamma gamma\n")
    _write(mirror, "tests/test_b.py", "def test_b(): pass\n")
    shas["H2r"] = commit("H2r")

    _write(mirror, "tests/test_f.py", "def test_f(): pass\n")
    shas["R2"] = commit("R2")

    _git(mirror, "checkout", "-q", shas["H2"])


def _graded_fields(
    built: SimpleNamespace, key_101: str, key_102: str
) -> dict[str, LayerFields]:
    bottom = replace(
        layer_fields(built.ledger, key_101),
        base=built.shas["H1"],
        diff_base=built.shas["D"],
        head=built.shas["R1"],
    )
    top = replace(
        layer_fields(built.ledger, key_102),
        base=built.shas["H1"],
        diff_base=built.shas["R1"],
        head=built.shas["R2"],
    )
    return {key_101: bottom, key_102: top}


def test_a_follow_up_is_written_from_the_heads_and_ranges_the_end_review_graded(
    tmp_path, monkeypatch
):
    """`write_follow_ups` reads every head and range from `stack.fields`,
    through `qualify.graded_fields`, with the same packaged-head fallback
    for a layer `stack.fields` lacks. An in-cell concern's line in the
    prompt still names the origin's *packaged* head, the head its line
    number was recorded against. An end-review finding's line names none."""
    from saffron import follow_up, spec_review
    from saffron.repos import mirror as mirror_module

    monkeypatch.setattr(spec_review, "SPEC_WRITER_SESSION_USD", 1.0)

    built = _build(tmp_path)
    _extend_graded(built.mirror, built.shas)
    key_101 = built.ledger.record_key(built.task_101)
    key_102 = built.ledger.record_key(built.task_102)
    fields = _graded_fields(built, key_101, key_102)
    stack = StackReview(
        join=review.LensReview("join", []),
        layers=[LayerReview(key_102, []), LayerReview(key_101, [])],
        fields=fields,
    )

    changed_calls: list[tuple[str, str]] = []
    real_changed_files = mirror_module.changed_files

    def _spy_changed_files(mirror, base, head):
        changed_calls.append((base, head))
        return real_changed_files(mirror, base, head)

    monkeypatch.setattr(follow_up, "changed_files", _spy_changed_files)

    # `probe_finding`'s own text exists only at `R2`, the top's graded
    # head. Reading the packaged `H2` instead drops it, since `H2` lacks it.
    probe_finding = _finding(
        "spec",
        "blocker",
        "src/b.py",
        1,
        "r2-only",
        Mutant(file="tests/test_f.py", find="def test_f", replace="def test_g"),
        "survived",
    )
    concern = _finding("conventions", "concern", "src/b.py", 1, "ic-concern")
    top_group = FollowUpGroup(
        task_key=key_102,
        file="src/b.py",
        findings=(_q(key_102, probe_finding), _q(key_102, concern)),
    )
    bottom_concern = _finding("spec", "concern", "src/a.py", 1, "bottom-concern")
    bottom_group = FollowUpGroup(
        task_key=key_101, file="src/a.py", findings=(_q(key_101, bottom_concern),)
    )

    qualify_calls: list = []
    write_calls: list = []
    mint_calls: list = []
    pooled: list = []
    turns = [
        _candidate("SA-0108", claims=("claim-concern-b",)),
        _candidate(
            "SA-0109",
            touches=("src/a.py", "tests/test_b.py"),
            claims=("claim-concern-a",),
        ),
    ]

    candidates = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub(qualify_calls, [top_group, bottom_group], []),
        write=_write_stub(write_calls, turns),
        judge=_green_judge,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], mint_calls),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=4.25,
        emit=lambda line: None,
        pooled=pooled,
    )

    assert len(candidates) == 2
    assert changed_calls == [(built.shas["D"], built.shas["R2"])]

    prompt_top = write_calls[0][1]
    assert f"{built.shas['R1']}..{built.shas['R2']}" in prompt_top
    assert f"the origin head {built.shas['R2']}" in prompt_top
    assert f"the top of the stack, head {built.shas['R2']}" in prompt_top
    assert f"cites head {built.shas['H2']}" in prompt_top
    assert "r2-only" in prompt_top
    assert "ic-concern" in prompt_top
    # The end-review finding's own line names no head at all.
    assert "- src/b.py:1: r2-only (probe" in prompt_top
    assert f"cites head {built.shas['H1']}" not in prompt_top
    # `R1` lacks this change, `H2r` (the head's parent) already has it:
    # reading from `H2r` instead of `R1` would drop it from the diff.
    assert "+beta_rate" in prompt_top

    prompt_bottom = write_calls[1][1]
    assert f"{built.shas['D']}..{built.shas['R1']}" in prompt_bottom
    assert f"the origin head {built.shas['R1']}" in prompt_bottom
    assert f"the top of the stack, head {built.shas['R2']}" in prompt_bottom
    assert "bottom-concern" in prompt_bottom
    # `D` lacks this change, `H1r` (the head's parent) already has it:
    # reading from `H1r` instead of `D` would drop it from the diff.
    assert "+alpha_new" in prompt_bottom

    # --- a top layer missing from `fields` falls back to the packaged head ---
    changed_calls.clear()
    fields_missing_top = {key_101: fields[key_101]}
    stack_missing_top = StackReview(
        join=review.LensReview("join", []),
        layers=[LayerReview(key_102, []), LayerReview(key_101, [])],
        fields=fields_missing_top,
    )
    write_calls_mt: list = []
    pooled_mt: list = []
    candidates_mt = follow_up.write_follow_ups(
        built.ledger,
        stack_missing_top,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], [top_group, bottom_group], []),
        write=_write_with_assigned_id(write_calls_mt),
        judge=_green_judge,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], []),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=4.25,
        emit=lambda line: None,
        pooled=pooled_mt,
    )
    assert changed_calls == [(built.shas["D"], built.shas["H2"])]
    # `probe_finding`'s text does not exist at the packaged `H2`, so it is
    # dropped before a write for the top group is ever attempted.
    assert any("no longer matches" in p.reason for p in pooled_mt)
    assert len(candidates_mt) == 2
    assert "ic-concern" in write_calls_mt[0][1]
    assert "r2-only" not in write_calls_mt[0][1]

    # --- a bottom layer missing from `fields` falls back to the packaged head ---
    changed_calls.clear()
    fields_missing_bottom = {key_102: fields[key_102]}
    stack_missing_bottom = StackReview(
        join=review.LensReview("join", []),
        layers=[LayerReview(key_102, []), LayerReview(key_101, [])],
        fields=fields_missing_bottom,
    )
    write_calls_mb: list = []
    candidates_mb = follow_up.write_follow_ups(
        built.ledger,
        stack_missing_bottom,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], [top_group, bottom_group], []),
        write=_write_with_assigned_id(write_calls_mb),
        judge=_green_judge,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], []),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=4.25,
        emit=lambda line: None,
        pooled=[],
    )
    # `layer_fields`'s own `diff_base` is always the literal `pushed_sha^`,
    # never pre-resolved, so the fallback hands that literal ref through.
    assert changed_calls == [(f"{built.shas['H1']}^", built.shas["R2"])]
    assert len(candidates_mb) == 2
    prompt_bottom_fallback = write_calls_mb[1][1]
    assert f"{built.shas['H1']}^..{built.shas['H1']}" in prompt_bottom_fallback


def test_a_follow_up_declaring_any_mutant_inline_is_refused():
    """`_validate` refuses a candidate whatever criterion carries an
    inline mutant. A mutant now lives on the ref, and `run_task` refuses
    every candidate that still spells one out. The spec-writer prompt
    tells the writer to declare none."""
    from saffron import follow_up
    from saffron.agents import context
    from saffron.intake import parse_spec

    origin = parse_spec(
        "---\nid: SA-0100\ntitle: Origin\ntype: feature\nbudget_usd: 20\n---\n\nbody\n"
    )
    allowed = {"src/b.py", "tests/test_b.py"}

    on_first = parse_spec(_candidate("SA-0108", mutant=("src/b.py", "not_here", "y")))
    reason = follow_up._validate(
        on_first, candidate_id="SA-0108", origin=origin, allowed=allowed
    )
    assert reason is not None
    assert "mutant" in reason
    assert "tests/test_b.py::test_w0" in reason

    on_second = parse_spec(
        _spec_text(
            {
                "id": "SA-0109",
                "title": "Two",
                "type": "feature",
                "budget_usd": 10.0,
                "touches": ["src/b.py", "tests/test_b.py"],
                "acceptance": [
                    {"claim": "claim-rate", "witness": "tests/test_b.py::test_w0"},
                    {
                        "claim": "claim-concern-b",
                        "witness": "tests/test_b.py::test_w1",
                        "mutant": {
                            "file": "src/b.py",
                            "find": "beta_rate",
                            "replace": "beta_x",
                        },
                    },
                ],
            }
        )
    )
    reason2 = follow_up._validate(
        on_second,
        candidate_id="SA-0109",
        origin=origin,
        allowed=allowed,
    )
    assert reason2 is not None
    assert "mutant" in reason2
    assert "tests/test_b.py::test_w1" in reason2

    clean = parse_spec(_candidate("SA-0108"))
    assert (
        follow_up._validate(
            clean, candidate_id="SA-0108", origin=origin, allowed=allowed
        )
        is None
    )

    prompt = (context.PROMPTS_DIR / "spec-writer.md").read_text()
    assert "Declare no mutant in the spec" in " ".join(prompt.split())


_FOLDED_CLAIM = (
    "  - claim: >\n"
    "      This claim folds across two lines, and one of them reads\n"
    "      depends_on:\n"
    "        as folded prose inside the claim, never a real key.\n"
    "    witness: tests/test_b.py::test_w0\n"
)
_BODY_WITH_KEY_LOOKALIKE = (
    "Prose about the change.\n"
    "\n"
    "depends_on: this paragraph starts like a key, and must stay as body text.\n"
)


def _hand_draft(*, title: str, extra: str, budget: float = 9.0) -> str:
    """A hand-written draft, sharing one shape.

    It carries an `ID_PLACEHOLDER` id and the allowed touches. A folded
    claim names `depends_on:` indented inside its own text. A body
    paragraph starts with the same bare word. `extra` is the
    frontmatter between `touches:` and `acceptance:`.
    """
    return (
        "---\n"
        "id: ID_PLACEHOLDER\n"
        f"title: {title}\n"
        "type: feature\n"
        f"budget_usd: {budget}\n"
        "touches:\n"
        "  - src/b.py\n"
        "  - tests/test_b.py\n"
        f"{extra}"
        "acceptance:\n"
        f"{_FOLDED_CLAIM}"
        "---\n"
        f"{_BODY_WITH_KEY_LOOKALIKE}"
    )


def test_a_draft_declaring_depends_on_is_judged_minted_and_recorded_with_those_lines_cut(
    tmp_path, monkeypatch
):
    """`write_follow_ups` cuts a draft's `depends_on` and `consumes`
    lines from its frontmatter. It keeps the cut only where the result
    round trips to the draft's own spec with both keys emptied.
    `_validate`, `cite`, `judge`, a resend and the recorded text then
    all read the cut text (b-4a9207).
    """
    from saffron import follow_up, intake, spec_review

    monkeypatch.setattr(spec_review, "SPEC_WRITER_SESSION_USD", 1.0)

    built = _build(tmp_path)
    stack = _stack(built)
    key_102 = built.ledger.record_key(built.task_102)

    group_flow = _concern_group(key_102, "src/b.py", "claim-flow")
    group_block = _concern_group(key_102, "src/b.py", "claim-block")
    group_indentless = _concern_group(key_102, "src/b.py", "claim-indentless")
    group_budget = _concern_group(key_102, "src/b.py", "claim-budget")
    group_alias = _concern_group(key_102, "src/b.py", "claim-alias")
    group_empty = _concern_group(key_102, "src/b.py", "claim-empty")
    group_comment = _concern_group(key_102, "src/b.py", "claim-comment")
    groups = [
        group_flow,
        group_block,
        group_indentless,
        group_budget,
        group_alias,
        group_empty,
        group_comment,
    ]

    # This anchor matches no alias, so cutting it loses nothing.
    draft_flow = _hand_draft(
        title="Flow form follow-up",
        extra="depends_on: &flow_deps [SA-0378]\nconsumes: [src/a.py:alpha]\n",
    )
    cut_flow = _hand_draft(title="Flow form follow-up", extra="")

    # A comment and a glob outside the cut keys stay, so the cut still holds.
    kept = "# kept note\nforbidden:\n  - docs/**\n"
    draft_block = _hand_draft(
        title="Block form follow-up",
        extra=f"{kept}depends_on:\n  - SA-0378\nconsumes:\n  - src/a.py:alpha\n",
    )
    cut_block = _hand_draft(title="Block form follow-up", extra=kept)

    draft_budget = _hand_draft(
        title="Budget over origin follow-up",
        extra="depends_on: [SA-0378]\n",
        budget=11.0,
    )

    draft_alias = _hand_draft(
        title="Alias follow-up",
        extra="depends_on: &parents [SA-0378]\nforbidden: *parents\n",
    )

    draft_empty = _hand_draft(
        title="Empty list follow-up",
        extra="depends_on: []\n",
    )

    draft_comment = _hand_draft(
        title="Comment follow-up",
        extra="forbidden:\n  - docs/**\ndepends_on:\n# top layer\n  - SA-0378\n",
    )

    indentless_try1 = _candidate(
        "ID_PLACEHOLDER", depends_on=("SA-0378",), claims=("claim-indentless-try1",)
    )
    indentless_try2 = _candidate(
        "ID_PLACEHOLDER", depends_on=("SA-0378",), claims=("claim-indentless-try2",)
    )
    cut_indentless_try1 = _candidate(
        "ID_PLACEHOLDER", claims=("claim-indentless-try1",)
    )
    cut_indentless_try2 = _candidate(
        "ID_PLACEHOLDER", claims=("claim-indentless-try2",)
    )

    templates = [
        draft_flow,
        draft_block,
        indentless_try1,
        indentless_try2,
        draft_budget,
        draft_alias,
        draft_empty,
        draft_comment,
    ]

    write_calls: list = []

    def write(group, prompt):
        write_calls.append((group, prompt))
        i = len(write_calls) - 1
        match = re.search(r"^id: (\S+)$", prompt, re.MULTILINE)
        assert match is not None
        text = templates[i].replace("ID_PLACEHOLDER", match.group(1))
        return spec_review.SpecWriterSession(
            text=text,
            cost_usd=0.5,
            error=None,
            resets_at=None,
            session_id=f"s{i + 1}",
            num_turns=2,
            spec_sha=hash_artifact(text),
        )

    cite_calls: list = []

    def cite(text: str) -> list[str]:
        cite_calls.append(text)
        return []

    judge_calls: list = []

    def judge(path: str, text: str) -> list[str]:
        judge_calls.append((path, text))
        if "claim-indentless-try1" in text:
            return ["[tests] a.py:1 E1: indentless-red"]
        return []

    emitted: list = []
    mint_calls: list = []
    pooled: list = []

    candidates = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], groups, []),
        write=write,
        judge=judge,
        cite=cite,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], mint_calls),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=50.0,
        emit=emitted.append,
        pooled=pooled,
    )

    assert len(write_calls) == 8
    assert len(candidates) == 4

    ids = []
    for _group, call_prompt in write_calls:
        match = re.search(r"^id: (\S+)$", call_prompt, re.MULTILINE)
        assert match is not None
        ids.append(match.group(1))
    id_flow, id_block, id_indentless, _, id_budget, id_alias, id_empty, id_comment = ids

    expected_flow = cut_flow.replace("ID_PLACEHOLDER", id_flow)
    expected_block = cut_block.replace("ID_PLACEHOLDER", id_block)
    expected_indentless_try1 = cut_indentless_try1.replace(
        "ID_PLACEHOLDER", id_indentless
    )
    expected_indentless_try2 = cut_indentless_try2.replace(
        "ID_PLACEHOLDER", id_indentless
    )
    expected_empty = draft_empty.replace("ID_PLACEHOLDER", id_empty)

    # The positive half: groups one through three's four cut texts, then
    # the sixth (empty-list) draft, read exactly as the writer sent it.
    expected_seen = [
        expected_flow,
        expected_block,
        expected_indentless_try1,
        expected_indentless_try2,
        expected_empty,
    ]
    assert cite_calls == expected_seen
    assert [t for _p, t in judge_calls] == expected_seen

    # The negative half: groups four, five and seven, each refused before
    # a citation or a judgement was ever requested.
    assert not any("Budget over origin" in t for t in cite_calls)
    assert not any("Alias follow-up" in t for t in cite_calls)
    assert not any("Comment follow-up" in t for t in cite_calls)

    assert [c.spec.id for c in candidates] == [
        id_flow,
        id_block,
        id_indentless,
        id_empty,
    ]
    for candidate, expected_text in zip(
        candidates,
        [expected_flow, expected_block, expected_indentless_try2, expected_empty],
        strict=True,
    ):
        assert candidate.spec == intake.parse_spec(expected_text)
        assert candidate.spec_sha == hash_artifact(expected_text)
        row = built.ledger.spec_text(candidate.task_id)
        assert row["text"] == expected_text
        assert row["spec_sha"] == hash_artifact(expected_text)

    for mint_call, expected_text in zip(
        mint_calls,
        [expected_flow, expected_block, expected_indentless_try2, expected_empty],
        strict=True,
    ):
        assert mint_call.spec == intake.parse_spec(expected_text)
        assert mint_call.spec_sha == hash_artifact(expected_text)

    assert len(pooled) == 3
    budget_pooled, alias_pooled, comment_pooled = pooled
    assert budget_pooled.group == group_budget
    assert "budget" in budget_pooled.reason
    assert "depends_on" not in budget_pooled.reason
    assert alias_pooled.group == group_alias
    assert alias_pooled.reason == "declares a depends_on entry"
    assert comment_pooled.group == group_comment
    assert comment_pooled.reason == "declares a depends_on entry"

    # The resend for the indentless group quotes its own cut first draft,
    # never the uncut text the writer sent.
    resend_prompt = write_calls[3][1]
    assert expected_indentless_try1 in resend_prompt
    appended = resend_prompt.split("The reply above was refused.", 1)[1]
    assert "SA-0378" not in appended


def test_a_finding_an_unretired_spec_names_and_touches_gets_no_writer_session(
    tmp_path, monkeypatch
):
    """`write_follow_ups` pulls an owned finding out of its group before
    the writer ever sees it. The rest of the group drafts exactly as
    before (SA-0440, b-cc87b1)."""
    from saffron import follow_up, intake, spec_review

    monkeypatch.setattr(spec_review, "SPEC_WRITER_SESSION_USD", 1.0)

    discover_calls: list = []
    real_discover = intake.discover_specs

    def counting_discover(*args, **kwargs):
        discover_calls.append((args, kwargs))
        return real_discover(*args, **kwargs)

    monkeypatch.setattr(intake, "discover_specs", counting_discover)

    built = _build(tmp_path)
    key_101 = built.ledger.record_key(built.task_101)
    key_102 = built.ledger.record_key(built.task_102)

    # Unretired specs outside the stack: two exact touches entries, one
    # glob, and one whose touches lack the finding's own file.
    _write(
        built.specs_dir,
        "SA-0103-bare.md",
        _spec_text(
            {
                "id": "SA-0103",
                "title": "Bare",
                "type": "feature",
                "touches": ["src/a.py", "src/b.py"],
            }
        ),
    )
    _write(
        built.specs_dir,
        "SA-0104-glob.md",
        _spec_text(
            {
                "id": "SA-0104",
                "title": "Glob",
                "type": "feature",
                "touches": ["src/*.py"],
            }
        ),
    )
    _write(
        built.specs_dir,
        "SA-0170-apostrophe.md",
        _spec_text(
            {
                "id": "SA-0170",
                "title": "Apostrophe",
                "type": "feature",
                "touches": ["src/b.py"],
            }
        ),
    )
    _write(
        built.specs_dir,
        "SA-0106-other-file.md",
        _spec_text(
            {
                "id": "SA-0106",
                "title": "Other file",
                "type": "feature",
                "touches": ["src/c.py"],
            }
        ),
    )
    _write(
        built.specs_dir,
        "SA-0130-high.md",
        _spec_text(
            {
                "id": "SA-0130",
                "title": "High",
                "type": "feature",
                "touches": ["src/b.py"],
            }
        ),
    )
    _write(
        built.specs_dir,
        "inline.md",
        _candidate(
            "SA-0120",
            touches=("src/b.py",),
            claims=("claim-inline",),
            mutant=("src/b.py", "beta", "betax"),
        ),
    )
    _write(
        built.specs_dir / "done",
        "SA-0105-old.md",
        _spec_text(
            {
                "id": "SA-0105",
                "title": "Old",
                "type": "feature",
                "touches": ["src/b.py"],
            }
        ),
    )
    # The stack's own two layers, rewritten so their own touches would
    # otherwise look like they own the finding's file too.
    _write(
        built.specs_dir,
        "one.md",
        _spec_text(
            {
                "id": "SA-0101",
                "title": "One",
                "type": "feature",
                "budget_usd": 12.0,
                "touches": ["src/a.py", "src/b.py"],
            }
        ),
    )
    _write(
        built.specs_dir,
        "SA-0102-two.md",
        _spec_text(
            {
                "id": "SA-0102",
                "title": "Two",
                "type": "feature",
                "budget_usd": 12.0,
                "touches": ["src/a.py", "src/b.py"],
            }
        ),
    )

    # A third layer above key_102. Its file SA-0130-high.md touches src/b.py,
    # so only the stack filter keeps it from owning the finding.
    run_130 = built.ledger.create_run(built.repo_id, built.shas["base"], built.batch_id)
    task_130 = built.ledger.create_task(run_130, "SA-0130", "0" * 64, "saffron/SA-0130")
    key_130 = built.ledger.record_key(task_130)

    base_fields = layer_fields(built.ledger, key_102)
    fields = {
        key_101: layer_fields(built.ledger, key_101),
        key_102: base_fields,
        key_130: replace(base_fields, spec_id="SA-0130", branch="saffron/SA-0130"),
    }
    stack = StackReview(
        join=review.LensReview("join", []),
        layers=[
            LayerReview(key_130, []),
            LayerReview(key_102, []),
            LayerReview(key_101, []),
        ],
        fields=fields,
    )

    owned_bare = _finding(
        "spec", "concern", "src/b.py", 1, "already the real fix lives in SA-0103"
    )
    owned_backtick = _finding(
        "spec", "concern", "src/b.py", 2, "see `SA-0104` for the actual change"
    )
    owned_apostrophe = _finding(
        "spec", "concern", "src/b.py", 3, "this gap is SA-0170's own concern to close"
    )
    kept_lacks_touches = _finding(
        "spec", "concern", "src/b.py", 4, "SA-0106 covers something else, not this file"
    )
    kept_no_spec = _finding(
        "spec", "concern", "src/b.py", 5, "this needs its own fix regardless of specs"
    )
    kept_longer_id = _finding(
        "spec", "concern", "src/b.py", 6, "the follow-up for SA-0103x tracks this"
    )
    kept_done = _finding(
        "spec", "concern", "src/b.py", 7, "SA-0105 already retired this behavior"
    )
    kept_inline = _finding(
        "spec", "concern", "src/b.py", 8, "SA-0120 names the same defect inline"
    )
    kept_own_layer = _finding(
        "spec", "concern", "src/b.py", 9, "already tracked under SA-0102 itself"
    )
    kept_lower_layer = _finding(
        "spec", "concern", "src/b.py", 10, "SA-0101 already handles the related piece"
    )
    kept_higher_layer = _finding(
        "spec", "concern", "src/b.py", 11, "SA-0130 will subsume this change"
    )

    kept_in_order = [
        kept_lacks_touches,
        kept_no_spec,
        kept_longer_id,
        kept_done,
        kept_inline,
        kept_own_layer,
        kept_lower_layer,
        kept_higher_layer,
    ]

    group1 = FollowUpGroup(
        task_key=key_102,
        file="src/b.py",
        findings=(
            _q(key_102, kept_lacks_touches),
            _q(key_102, owned_bare),
            _q(key_102, kept_no_spec),
            _q(key_102, owned_backtick),
            _q(key_102, kept_longer_id),
            _q(key_102, kept_done),
            _q(key_102, owned_apostrophe),
            _q(key_102, kept_inline),
            _q(key_102, kept_own_layer),
            _q(key_102, kept_lower_layer),
            _q(key_102, kept_higher_layer),
        ),
    )
    group2 = FollowUpGroup(
        task_key=key_102,
        file="src/b.py",
        findings=(
            _q(
                key_102,
                _finding(
                    "spec", "concern", "src/b.py", 12, "SA-0103 already fixed this one"
                ),
            ),
        ),
    )

    write_calls: list = []

    def write(group, prompt):
        write_calls.append((group, prompt))
        match = re.search(r"^id: (\S+)$", prompt, re.MULTILINE)
        assert match is not None
        text = _candidate(match.group(1))
        return spec_review.SpecWriterSession(
            text=text,
            cost_usd=0.25,
            error=None,
            resets_at=None,
            session_id="s1",
            num_turns=3,
            spec_sha=hash_artifact(text),
        )

    mint_calls: list = []
    pooled: list = []

    candidates = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], [group1, group2], []),
        write=write,
        judge=_green_judge,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], mint_calls),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=50.0,
        emit=lambda line: None,
        pooled=pooled,
    )

    assert len(discover_calls) == 1

    assert len(write_calls) == 1
    got_group, prompt = write_calls[0]
    # The writer reads the prompt, so no owned claim reaches it.
    for f in kept_in_order:
        assert f.claim in prompt
    for f in (owned_bare, owned_backtick, owned_apostrophe):
        assert f.claim not in prompt
    assert got_group.task_key == key_102
    assert got_group.file == "src/b.py"
    assert [q.finding.claim for q in got_group.findings] == [
        f.claim for f in kept_in_order
    ]

    assert len(candidates) == 1

    assert len(pooled) == 4
    for p in pooled:
        assert len(p.group.findings) == 1
    assert pooled[0].group.findings[0].finding.claim == owned_bare.claim
    assert "SA-0103" in pooled[0].reason
    assert "src/b.py" in pooled[0].reason
    assert pooled[1].group.findings[0].finding.claim == owned_backtick.claim
    assert "SA-0104" in pooled[1].reason
    assert "src/b.py" in pooled[1].reason
    assert pooled[2].group.findings[0].finding.claim == owned_apostrophe.claim
    assert "SA-0170" in pooled[2].reason
    assert "src/b.py" in pooled[2].reason
    assert "SA-0103" in pooled[3].reason
    assert "src/b.py" in pooled[3].reason


def test_a_finding_an_unretired_spec_owns_is_pooled_alone_naming_that_spec(
    tmp_path, monkeypatch
):
    """Each finding an unretired spec owns pools alone, one `Pooled` per
    finding. Ownership is decided ahead of the sub-cap, so it never pools
    under the sub-cap's own reason instead (SA-0440, b-cc87b1).
    `finish.write_findings` then shows the same reason."""
    from saffron import finish, follow_up, spec_review

    monkeypatch.setattr(spec_review, "SPEC_WRITER_SESSION_USD", 1.0)

    built = _build(tmp_path)
    stack = _stack(built)
    key_102 = built.ledger.record_key(built.task_102)

    _write(
        built.specs_dir,
        "SA-0170-first-owner.md",
        _spec_text(
            {
                "id": "SA-0170",
                "title": "First owner",
                "type": "feature",
                "touches": ["src/b.py"],
            }
        ),
    )
    _write(
        built.specs_dir,
        "SA-0180-second-owner.md",
        _spec_text(
            {
                "id": "SA-0180",
                "title": "Second owner",
                "type": "feature",
                "touches": ["src/b.py"],
            }
        ),
    )

    filler = _finding("spec", "concern", "src/b.py", 1, "claim-filler")
    owned_first_a = _finding(
        "spec", "concern", "src/b.py", 2, "SA-0170 already covers this"
    )
    owned_first_b = _finding(
        "spec", "concern", "src/b.py", 3, "SA-0170 covers this one too"
    )
    owned_second = _finding(
        "spec", "concern", "src/b.py", 4, "`SA-0180` finishes the job"
    )
    unowned = _finding("spec", "concern", "src/b.py", 5, "nothing else explains this")

    filler_group = FollowUpGroup(
        task_key=key_102, file="src/b.py", findings=(_q(key_102, filler),)
    )
    target_group = FollowUpGroup(
        task_key=key_102,
        file="src/b.py",
        findings=(
            _q(key_102, owned_first_a),
            _q(key_102, owned_first_b),
            _q(key_102, owned_second),
            _q(key_102, unowned),
        ),
    )

    write_calls: list = []

    def write(group, prompt):
        write_calls.append((group, prompt))
        match = re.search(r"^id: (\S+)$", prompt, re.MULTILINE)
        assert match is not None
        text = _candidate(match.group(1), claims=("claim-filler-draft",))
        return spec_review.SpecWriterSession(
            text=text,
            cost_usd=0.25,
            error=None,
            resets_at=None,
            session_id="s-filler",
            num_turns=1,
            spec_sha=hash_artifact(text),
        )

    mint_calls: list = []
    pooled: list = []
    emitted: list = []

    candidates = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], [filler_group, target_group], []),
        write=write,
        judge=_green_judge,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], mint_calls),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        # Enough for the filler's one session, and nothing left for a
        # second: the target group's own sub-cap check must then fail.
        cap_usd=1.2,
        emit=emitted.append,
        pooled=pooled,
    )

    # The filler group's own claim never names a spec, so it drafts and
    # mints as any ordinary group would.
    assert len(write_calls) == 1
    assert len(candidates) == 1

    assert len(pooled) == 4
    owned_pooled, pooled_b, pooled_c, subcap_pooled = pooled
    assert len(owned_pooled.group.findings) == 1
    assert owned_pooled.group.findings[0].finding.claim == owned_first_a.claim
    assert "SA-0170" in owned_pooled.reason and "src/b.py" in owned_pooled.reason
    assert len(pooled_b.group.findings) == 1
    assert pooled_b.group.findings[0].finding.claim == owned_first_b.claim
    assert "SA-0170" in pooled_b.reason
    assert len(pooled_c.group.findings) == 1
    assert pooled_c.group.findings[0].finding.claim == owned_second.claim
    assert "SA-0180" in pooled_c.reason and "src/b.py" in pooled_c.reason
    assert len(subcap_pooled.group.findings) == 1
    assert subcap_pooled.group.findings[0].finding.claim == unowned.claim
    assert "sub-cap" in subcap_pooled.reason

    # `_pool` emits its own reason on the `pooled` line for an owned
    # finding too, not only in the `Pooled` record itself.
    for p in (owned_pooled, pooled_b, pooled_c, subcap_pooled):
        prefix = f"pooled {p.group.task_key} {p.group.file}: "
        assert any(
            line.startswith(prefix) and line[len(prefix) :] == p.reason
            for line in emitted
        ), p.reason

    # Each finding is recorded `qualified`, as a real `qualify.qualify` call
    # would leave it. `write_findings` remaps the owned and sub-capped rows to `pooled` here.
    for finding in (owned_first_a, owned_first_b, owned_second, unowned):
        built.ledger.record_qualification(
            built.task_102,
            finding=finding,
            filed=finding.severity,
            outcome="qualified",
            reason="",
        )

    dest = finish.write_findings(
        built.ledger,
        built.batch_id,
        [],
        tmp_path / "findings.json",
        pooled=pooled,
    )
    written = json.loads(dest.read_text())
    by_claim = {entry["claim"]: entry for entry in written["findings"]}
    assert by_claim[owned_first_a.claim]["outcome"] == "pooled"
    assert by_claim[owned_first_a.claim]["reason"] == owned_pooled.reason
    assert by_claim[owned_first_b.claim]["outcome"] == "pooled"
    assert by_claim[owned_first_b.claim]["reason"] == pooled_b.reason
    assert by_claim[owned_second.claim]["outcome"] == "pooled"
    assert by_claim[owned_second.claim]["reason"] == pooled_c.reason
    assert by_claim[unowned.claim]["outcome"] == "pooled"
    assert by_claim[unowned.claim]["reason"] == subcap_pooled.reason


def test_a_group_after_an_all_owned_group_still_reaches_the_writer(
    tmp_path, monkeypatch
):
    """An all-owned group is skipped and the loop goes on, so the unowned
    group after it still drafts (b-b6f5ad)."""
    from saffron import follow_up, spec_review

    monkeypatch.setattr(spec_review, "SPEC_WRITER_SESSION_USD", 1.0)

    built = _build(tmp_path)
    stack = _stack(built)
    key_102 = built.ledger.record_key(built.task_102)

    _write(
        built.specs_dir,
        "SA-0170-owner.md",
        _spec_text(
            {
                "id": "SA-0170",
                "title": "Owner",
                "type": "feature",
                "touches": ["src/b.py"],
            }
        ),
    )

    owned = _finding("spec", "concern", "src/b.py", 2, "SA-0170 already covers this")
    later = _finding("spec", "concern", "src/b.py", 3, "claim-after-owned")
    owned_group = FollowUpGroup(
        task_key=key_102, file="src/b.py", findings=(_q(key_102, owned),)
    )
    later_group = FollowUpGroup(
        task_key=key_102, file="src/b.py", findings=(_q(key_102, later),)
    )

    write_calls: list = []

    def write(group, prompt):
        write_calls.append((group, prompt))
        match = re.search(r"^id: (\S+)$", prompt, re.MULTILINE)
        assert match is not None
        text = _candidate(match.group(1), claims=("claim-after-owned-draft",))
        return spec_review.SpecWriterSession(
            text=text,
            cost_usd=0.25,
            error=None,
            resets_at=None,
            session_id="s-later",
            num_turns=1,
            spec_sha=hash_artifact(text),
        )

    mint_calls: list = []
    pooled: list = []
    candidates = follow_up.write_follow_ups(
        built.ledger,
        stack,
        batch_key=str(built.batch_id),
        qualify=_qualify_stub([], [owned_group, later_group], []),
        write=write,
        judge=_green_judge,
        mint=_mint_stub(built.ledger, built.repo_id, built.shas["base"], mint_calls),
        mirror=built.mirror,
        specs_dir=built.specs_dir,
        repo_id=built.repo_id,
        test_paths=["tests/**"],
        cap_usd=1.2,
        emit=lambda line: None,
        pooled=pooled,
    )

    assert len(write_calls) == 1
    assert write_calls[0][0].findings[0].finding.claim == later.claim
    assert len(candidates) == 1
    assert [p.group.findings[0].finding.claim for p in pooled] == [owned.claim]
