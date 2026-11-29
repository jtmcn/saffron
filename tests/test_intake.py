import ast
import json
import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from saffron.intake import Spec, SpecError, discover_specs, load_spec, parse_spec

REPO = Path(__file__).resolve().parents[1]

VALID = """---
id: TE-9001
title: NWS forecast ingest has produced no rows since 2026-08-11
type: bug
priority: 2
depends_on: [TE-9000]
envelope:
  - thermal_edge/**
touches:
  - thermal_edge/weather/**
forbidden:
  - alembic/versions/**
budget_usd: 12
max_attempts: 4
risk: standard
---

## Context
Some prose.

## Acceptance criteria
- [ ] A regression test exists that fails on the current `main`
- [ ] The silent-success path is removed

## Out of scope
Kalshi sync errors.
"""


def test_parses_the_frontmatter():
    spec = parse_spec(VALID)
    assert spec.id == "TE-9001"
    assert spec.type == "bug"
    assert spec.priority == 2
    assert spec.touches == ["thermal_edge/weather/**"]
    assert spec.forbidden == ["alembic/versions/**"]
    assert spec.depends_on == ["TE-9000"]
    assert spec.budget_usd == 12
    assert spec.max_attempts == 4
    assert spec.risk == "standard"


def test_extracts_the_acceptance_criteria_as_a_checklist():
    spec = parse_spec(VALID)
    assert spec.acceptance_criteria == [
        "A regression test exists that fails on the current `main`",
        "The silent-success path is removed",
    ]


def test_the_body_survives_for_the_pr_body():
    assert "Kalshi sync errors." in parse_spec(VALID).body


def test_defaults_are_the_documented_ones():
    spec = parse_spec("---\nid: TE-1\ntitle: t\ntype: chore\n---\n")
    assert spec.priority == 3
    assert spec.risk == "standard"
    assert spec.max_attempts == 4
    assert spec.touches == []
    assert spec.acceptance_criteria == []


def test_a_spec_declares_a_tier_only_where_its_frontmatter_sets_one():
    """`declared_risk` is `risk` where the frontmatter set it, and `None`
    otherwise. `risk` keeps reading `standard` for an undeclared spec either
    way, so the gate suite's `effective_risk(spec.risk, ...)` call still gets
    a string (item 170)."""
    head = "---\nid: TE-1\ntitle: t\ntype: chore\n"

    omitted = parse_spec(head + "---\n")
    empty = parse_spec(head + "risk:\n---\n")
    standard = parse_spec(head + "risk: standard\n---\n")
    elevated = parse_spec(head + "risk: elevated\n---\n")

    assert omitted.declared_risk is None and omitted.risk == "standard"
    assert empty.declared_risk is None and empty.risk == "standard"
    assert standard.declared_risk == "standard" and standard.risk == "standard"
    assert elevated.declared_risk == "elevated" and elevated.risk == "elevated"


def test_a_spec_reads_as_version_1_and_refuses_any_other():
    head = "---\nid: TE-1\ntitle: t\ntype: chore\n"

    for text in (head + "---\n", head + "schema_version: 1\n---\n"):
        spec = parse_spec(text)
        assert spec.schema_version == 1
        assert type(spec.schema_version) is int

    for literal, value in (("2", 2), ("true", True), ("1.0", 1.0)):
        with pytest.raises(SpecError) as excinfo:
            parse_spec(head + f"schema_version: {literal}\n---\n")
        assert f"schema_version {value!r} " in str(excinfo.value)
        assert "[1]" in str(excinfo.value)


def test_a_missing_frontmatter_block_is_rejected():
    with pytest.raises(SpecError, match="frontmatter"):
        parse_spec("# Just a heading\n")


def test_an_unknown_type_is_rejected():
    with pytest.raises(SpecError):
        parse_spec("---\nid: TE-1\ntitle: t\ntype: epic\n---\n")


def test_an_unknown_risk_tier_is_rejected():
    with pytest.raises(SpecError):
        parse_spec("---\nid: TE-1\ntitle: t\ntype: bug\nrisk: critical\n---\n")


def test_an_unknown_frontmatter_key_is_rejected():
    """A typo'd key that is silently ignored is a spec that builds the wrong thing."""
    with pytest.raises(SpecError):
        parse_spec("---\nid: TE-1\ntitle: t\ntype: bug\ntouchs: [a]\n---\n")


def test_malformed_yaml_is_rejected():
    with pytest.raises(SpecError):
        parse_spec("---\nid: [unclosed\n---\n")


def test_a_reserved_body_key_is_rejected():
    with pytest.raises(SpecError, match="body"):
        parse_spec("---\nid: TE-1\ntitle: t\ntype: bug\nbody: nope\n---\n")


def test_a_reserved_acceptance_criteria_key_is_rejected():
    with pytest.raises(SpecError, match="acceptance_criteria"):
        parse_spec(
            "---\nid: TE-1\ntitle: t\ntype: bug\nacceptance_criteria: [nope]\n---\n"
        )


def test_load_spec_returns_a_stable_content_sha(tmp_path):
    path = tmp_path / "TE-9001-gap.md"
    path.write_text(VALID)
    spec, sha = load_spec(path)
    assert spec.id == "TE-9001"
    assert len(sha) == 64
    assert load_spec(path)[1] == sha


def test_editing_a_spec_moves_its_sha(tmp_path):
    path = tmp_path / "TE-9001-gap.md"
    path.write_text(VALID)
    _, before = load_spec(path)
    path.write_text(VALID + "\nAn added line.\n")
    _, after = load_spec(path)
    assert before != after


def test_an_id_that_is_a_url_scheme_is_rejected():
    """`id` reaches an href in the index; a javascript: id renders a live link."""
    with pytest.raises(SpecError):
        parse_spec("---\nid: 'javascript:alert(1)'\ntitle: t\ntype: bug\n---\n")


def test_an_id_that_traverses_the_filesystem_is_rejected():
    """`id` also reaches a path: out_dir / spec.id."""
    with pytest.raises(SpecError):
        parse_spec("---\nid: ../../etc/passwd\ntitle: t\ntype: bug\n---\n")


def test_the_acceptance_criteria_heading_is_matched_whatever_its_case():
    spec = parse_spec(
        "---\nid: TE-1\ntitle: t\ntype: bug\n---\n\n"
        "## Acceptance Criteria\n- [ ] It holds\n"
    )
    assert spec.acceptance_criteria == ["It holds"]


def test_a_missing_spec_path_is_a_specerror(tmp_path):
    with pytest.raises(SpecError, match="could not be read"):
        load_spec(tmp_path / "nope.md")


def test_an_unreadable_spec_path_is_a_specerror(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("root reads everything")
    path = tmp_path / "TE-9001-gap.md"
    path.write_text(VALID)
    path.chmod(0o000)
    try:
        with pytest.raises(SpecError, match="could not be read"):
            load_spec(path)
    finally:
        path.chmod(0o644)


def test_a_non_string_frontmatter_key_is_a_specerror():
    """`on:` is YAML 1.1 for the boolean True, and ** on a non-string key
    raises TypeError before pydantic ever sees the mapping."""
    with pytest.raises(SpecError, match="invalid"):
        parse_spec("---\non: nightly\nid: TE-1\ntitle: t\ntype: bug\n---\n")


def test_a_non_utf8_spec_file_is_a_specerror(tmp_path):
    path = tmp_path / "TE-9002-bytes.md"
    path.write_bytes(b"---\nid: TE-9002\ntitle: \xff\xfe\ntype: bug\n---\n")
    with pytest.raises(SpecError, match="could not be read"):
        load_spec(path)


def test_a_ceiling_of_zero_is_refused_rather_than_reaching_the_loop():
    """These are read now. `max_attempts: 0` reaches `repair_loop`, skips
    `range(1, 1)` entirely and raises the unreachable assertion — a spec typo
    surfacing to the operator as an infrastructure abort."""
    for field in ("budget_usd", "max_attempts", "max_turns"):
        with pytest.raises(SpecError):
            parse_spec(
                "---\nid: SY-1\ntitle: One\ntype: feature\n"
                f"{field}: 0\n---\n\n## Acceptance criteria\n- [ ] it works\n"
            )


def test_a_declared_acceptance_block_parses_into_structured_criteria():
    spec = parse_spec(
        "---\nid: TE-1\ntitle: t\ntype: feature\n"
        "acceptance:\n"
        "  - claim: the gate reports skip with no witnesses\n"
        "    witness: tests/test_criteria.py::test_no_witnesses_skips\n"
        "  - claim: today's parse is unchanged\n"
        "    witness: tests/test_intake.py::test_extracts_the_acceptance_criteria_as_a_checklist\n"
        "    preserves: true\n"
        "---\n\nbody only\n"
    )
    assert [c.claim for c in spec.acceptance] == [
        "the gate reports skip with no witnesses",
        "today's parse is unchanged",
    ]
    assert (
        spec.acceptance[0].witness == "tests/test_criteria.py::test_no_witnesses_skips"
    )
    assert (spec.acceptance[0].preserves, spec.acceptance[1].preserves) == (False, True)


def test_a_spec_with_no_acceptance_block_parses_exactly_as_it_does_today():
    """Ten specs predate this key. Absent, nothing changes — and the markdown
    section still populates `acceptance_criteria`."""
    spec = parse_spec(
        "---\nid: TE-1\ntitle: t\ntype: bug\n---\n\n"
        "## Acceptance criteria\n- [ ] it works\n"
    )
    assert spec.acceptance == []
    assert spec.acceptance_criteria == ["it works"]


def test_a_spec_declaring_both_lists_is_refused_as_malformed():
    """Two lists of criteria with nothing keeping them in sync, and no way for
    `pr_body` to say which one it is ticking."""
    with pytest.raises(SpecError, match="both"):
        parse_spec(
            "---\nid: TE-1\ntitle: t\ntype: feature\n"
            "acceptance:\n"
            "  - claim: c\n    witness: t.py::test_w\n"
            "---\n\n## Acceptance criteria\n- [ ] it works\n"
        )


def test_an_unknown_key_inside_a_criterion_is_refused():
    """A typo in a witness key is a validation error, not a silent mis-parse —
    which is the whole reason the witness is not hung off the checklist line."""
    with pytest.raises(SpecError):
        parse_spec(
            "---\nid: TE-1\ntitle: t\ntype: feature\n"
            "acceptance:\n"
            "  - claim: c\n    witness: t.py::test_w\n    preserve: true\n"
            "---\n\nbody\n"
        )


def test_a_criterion_missing_its_witness_is_refused():
    with pytest.raises(SpecError):
        parse_spec(
            "---\nid: TE-1\ntitle: t\ntype: feature\n"
            "acceptance:\n  - claim: c\n---\n\nbody\n"
        )


def test_a_wrapped_acceptance_criterion_keeps_its_continuation_lines():
    """`_CRITERION` used to be line-anchored under re.MULTILINE, so a wrapped
    criterion kept only its first line. The fixture is SA-0016's third
    criterion copied verbatim — the refusal gate's own spec — which the old
    regex cut at "...an injected runner in the", dropping both path tokens
    from the continuation lines that name them."""
    spec = parse_spec(
        "---\nid: TE-1\ntitle: t\ntype: feature\n---\n\n"
        "## Acceptance criteria\n"
        "- [ ] The two refusals needing GitHub take an injected runner in the\n"
        "      `GhRunner` shape `saffron/phases/package.py` already uses, and every\n"
        "      test in `tests/test_scheduler.py` runs with no network and no cell\n"
        "- [ ] A second, unrelated criterion on one line\n"
    )
    assert spec.acceptance_criteria == [
        "The two refusals needing GitHub take an injected runner in the "
        "`GhRunner` shape `saffron/phases/package.py` already uses, and every "
        "test in `tests/test_scheduler.py` runs with no network and no cell",
        "A second, unrelated criterion on one line",
    ]
    assert "saffron/phases/package.py" in spec.acceptance_criteria[0]
    assert "tests/test_scheduler.py" in spec.acceptance_criteria[0]


def test_every_checklist_marker_is_its_own_criterion_however_indented():
    """A continuation line must not itself be a marker. Every other test here
    asserts a criterion's *text*; none asserted the count, which is how an
    indented list collapsing into one criterion passed both the suite and a
    review lens. A text-less `- [ ]` must not swallow the next marker either."""

    def criteria(section: str) -> list[str]:
        return parse_spec(
            "---\nid: TE-1\ntitle: t\ntype: feature\n---\n\n"
            "## Acceptance criteria\n" + section
        ).acceptance_criteria

    assert criteria("  - [ ] one\n  - [ ] two\n  - [ ] three\n") == [
        "one",
        "two",
        "three",
    ]
    assert criteria("- [ ] parent\n  - [ ] nested child\n- [ ] second\n") == [
        "parent",
        "nested child",
        "second",
    ]
    assert criteria("- [ ]\n- [ ] second\n") == ["second"]


def test_discover_specs_orders_by_filename_not_by_priority(tmp_path):
    """A tie in priority must resolve the same way on every machine — by the
    scan's own order, which is filename, not directory-entry order."""
    (tmp_path / "b-second.md").write_text(
        "---\nid: TE-2\ntitle: t\ntype: chore\npriority: 1\n---\n"
    )
    (tmp_path / "a-first.md").write_text(
        "---\nid: TE-1\ntitle: t\ntype: chore\npriority: 9\n---\n"
    )
    specs, failures = discover_specs(tmp_path)
    assert failures == []
    assert [d.spec.id for d in specs] == ["TE-1", "TE-2"]
    assert [d.path.name for d in specs] == ["a-first.md", "b-second.md"]


def test_discover_specs_reports_a_malformed_spec_without_raising(tmp_path):
    (tmp_path / "a-good.md").write_text("---\nid: TE-1\ntitle: t\ntype: chore\n---\n")
    (tmp_path / "b-broken.md").write_text("no frontmatter here\n")
    (tmp_path / "c-good.md").write_text("---\nid: TE-3\ntitle: t\ntype: chore\n---\n")

    specs, failures = discover_specs(tmp_path)

    assert [d.spec.id for d in specs] == ["TE-1", "TE-3"]
    assert len(failures) == 1
    assert failures[0].path.name == "b-broken.md"
    assert "frontmatter" in failures[0].reason


def test_discover_specs_returns_the_spec_sha_alongside_each_spec(tmp_path):
    path = tmp_path / "a.md"
    path.write_text("---\nid: TE-1\ntitle: t\ntype: chore\n---\n")

    specs, _ = discover_specs(tmp_path)
    _, sha = load_spec(path)

    assert specs[0].spec_sha == sha


def test_discover_specs_on_an_empty_directory_returns_nothing(tmp_path):
    assert discover_specs(tmp_path) == ([], [])


def test_a_queued_spec_declaring_an_inline_mutant_is_refused_and_a_retired_one_parses(
    tmp_path,
):
    """Item 80: a mutant now lives on `refs/saffron/mutants`, so a queued
    spec that still declares one inline is refused before any cell starts.
    A `retired=True` scan, as `done/` gets, keeps a shipped spec's history."""
    from saffron.intake import InlineMutantError, refuse_inline_mutants

    text = (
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
    (tmp_path / "a.md").write_text(text)

    specs, failures = discover_specs(tmp_path)
    assert specs == []
    assert len(failures) == 1
    failure = failures[0]
    assert failure.spec is not None
    assert failure.spec.id == "TE-1"
    assert "tests/test_billing.py::test_never_negative" in failure.reason

    specs, failures = discover_specs(tmp_path, retired=True)
    assert failures == []
    assert specs[0].spec.acceptance[0].mutant is not None

    with pytest.raises(InlineMutantError) as excinfo:
        refuse_inline_mutants(parse_spec(text))
    assert excinfo.value.spec.id == "TE-1"
    assert isinstance(excinfo.value, SpecError)

    # The mutant sits on the second criterion, never the first: the check
    # must not stop looking after one.
    on_second = parse_spec(
        "---\nid: TE-1\ntitle: t\ntype: feature\n"
        "acceptance:\n"
        "  - claim: c1\n    witness: t.py::test_w1\n"
        "  - claim: c2\n    witness: t.py::test_w2\n"
        "    mutant:\n"
        "      file: a.py\n"
        "      find: unrelated_edit\n"
        "---\n\nbody\n"
    )
    with pytest.raises(InlineMutantError) as second_excinfo:
        refuse_inline_mutants(on_second)
    assert "t.py::test_w2" in str(second_excinfo.value)
    assert isinstance(second_excinfo.value, SpecError)

    subject_only = parse_spec(
        "---\nid: TE-1\ntitle: t\ntype: feature\n"
        "acceptance:\n"
        "  - claim: c\n    witness: t.py::test_w\n"
        "    subject: a/b.py\n"
        "---\n\nbody\n"
    )
    refuse_inline_mutants(subject_only)


def test_discovery_refuses_a_directory_that_is_not_there(tmp_path):
    """A wrong base commit, a repo that never had the directory, or a path
    assembled with the wrong join all produce a missing path. `Path.glob`
    would answer that exactly as it answers an empty directory, so the scan
    must refuse rather than report an empty queue."""
    with pytest.raises(SpecError, match="does not exist"):
        discover_specs(tmp_path / "nope" / "nothing")


def test_discovery_refuses_a_path_that_is_not_a_directory(tmp_path):
    """The same silent nothing arriving by a different route: a caller handed
    a file where it meant a directory has made the same class of mistake as
    one handed nothing at all."""
    path = tmp_path / "not-a-directory.md"
    path.write_text("---\nid: TE-1\ntitle: t\ntype: chore\n---\n")
    with pytest.raises(SpecError, match="not a directory"):
        discover_specs(path)


def test_a_criterion_stops_at_prose_that_is_not_its_continuation():
    """Joining continuation lines must not absorb whatever sits between two
    checklist items. A criterion's text is what a refusal gate scans for path
    tokens, so an over-greedy join injects tokens as readily as the old
    line-anchored regex dropped them."""
    spec = parse_spec(
        "---\nid: TE-1\ntitle: t\ntype: feature\n---\n\n"
        "## Acceptance criteria\n"
        "- [ ] first\n"
        "\n"
        "Note: commentary naming `saffron/cli.py`.\n"
        "\n"
        "- [ ] second\n"
    )
    assert spec.acceptance_criteria == ["first", "second"]


def test_a_criterion_may_declare_the_edit_that_falsifies_it():
    """A criterion without a `mutant` parses exactly as it does today — every
    spec in this repo has none, and none may be rewritten to gain one."""
    spec = parse_spec(
        "---\nid: TE-1\ntitle: t\ntype: feature\n"
        "acceptance:\n"
        "  - claim: the total is clamped at zero\n"
        "    witness: tests/test_billing.py::test_never_negative\n"
        "    mutant:\n"
        "      file: saffron/billing.py\n"
        "      find: 'max(total, 0)'\n"
        "      replace: 'total'\n"
        "  - claim: unrelated, no mutant declared\n"
        "    witness: tests/test_billing.py::test_unrelated\n"
        "---\n\nbody\n"
    )
    declared, undeclared = spec.acceptance
    assert declared.mutant is not None
    assert declared.mutant.file == "saffron/billing.py"
    assert declared.mutant.find == "max(total, 0)"
    assert declared.mutant.replace == "total"
    assert undeclared.mutant is None


def test_a_mutant_with_nothing_to_find_is_refused_at_parse():
    """An empty `find` matches at every position in the file, so it is not a
    weak mutant but an unrunnable one — refused here, not discovered at gate
    time. A mutant naming no file is refused the same way."""
    with pytest.raises(SpecError):
        parse_spec(
            "---\nid: TE-1\ntitle: t\ntype: feature\n"
            "acceptance:\n"
            "  - claim: c\n    witness: t.py::test_w\n"
            "    mutant:\n      file: a.py\n      find: ''\n"
            "---\n\nbody\n"
        )
    with pytest.raises(SpecError):
        parse_spec(
            "---\nid: TE-1\ntitle: t\ntype: feature\n"
            "acceptance:\n"
            "  - claim: c\n    witness: t.py::test_w\n"
            "    mutant:\n      file: ''\n      find: x\n"
            "---\n\nbody\n"
        )


def test_a_criterion_declares_its_wrong_versions_and_parse_refuses_an_empty_or_repeated_one():
    """`wrong_versions` (backlog item b-7e69d0) parses in declared order, and
    an omitted field reads as an empty list, exactly as `mutant` does."""
    refused = [
        "    wrong_versions: []\n",
        '    wrong_versions:\n      - ""\n',
        '    wrong_versions:\n      - "   "\n',
        "    wrong_versions:\n      - v one\n      - v one\n",
    ]
    for wrong_versions_yaml in refused:
        text = (
            "---\nid: TE-1\ntitle: t\ntype: feature\n"
            "acceptance:\n"
            "  - claim: c\n"
            "    witness: t.py::test_x\n"
            f"{wrong_versions_yaml}"
            "---\n\nbody\n"
        )
        with pytest.raises(SpecError):
            parse_spec(text)

    spec = parse_spec(
        "---\nid: TE-1\ntitle: t\ntype: feature\n"
        "acceptance:\n"
        "  - claim: first\n"
        "    witness: t.py::test_a\n"
        "    wrong_versions:\n"
        "      - v four\n"
        "      - v two\n"
        "      - v five\n"
        "      - v one\n"
        "      - v three\n"
        "  - claim: second\n"
        "    witness: t.py::test_b\n"
        "    wrong_versions:\n"
        "      - v one\n"
        "  - claim: third\n"
        "    witness: t.py::test_c\n"
        "---\n\nbody\n"
    )
    first, second, third = spec.acceptance
    assert first.wrong_versions == ["v four", "v two", "v five", "v one", "v three"]
    assert second.wrong_versions == ["v one"]
    assert third.wrong_versions == []


def test_a_criterion_stops_at_a_subsection_of_its_own_section():
    """`_CRITERIA_SECTION` ends only at `##`, so an `###` subsection and its
    table sit inside the criteria span. Measured on SA-0001, whose last
    criterion ran to 758 characters, 640 of them the table below."""
    spec = parse_spec(
        "---\nid: TE-1\ntitle: t\ntype: feature\n---\n\n"
        "## Acceptance criteria\n"
        "- [ ] No file under `saffron/` is changed\n"
        "\n"
        "### The five queries\n"
        "| | Question it answers |\n"
        "|---|---|\n"
        "| Q1 | which criteria failed |\n"
    )
    assert spec.acceptance_criteria == ["No file under `saffron/` is changed"]


def test_a_mutant_whose_find_text_the_spec_dictates_is_refused():
    """BACKLOG item 82, and the mistake `SA-0063` made. A `Mutant` applies only
    where `find` matches exactly once, so for a spec that builds code which
    does not exist yet the operator cannot know the text the agent will
    produce. `SA-0063` solved that by mandating the literal in its own body —
    and the body *is* prompt text: `build_system_prompt` passes it as the
    substituted `{spec}` value, so every literal a spec pins is a literal the
    implementer reads.

    Its verdict ("2 of 2 witnesses died under their own mutant") is therefore
    sound evidence that the mechanism works and no evidence that the tests are
    honest: a test written to kill a known mutant is the theater the gate
    exists to refuse. No reviewer caught it — both lenses that read that diff
    missed it, and it was found only by reading the agent's own reasoning as it
    worked. One string search catches it at parse, before money is spent."""
    with pytest.raises(SpecError, match="mutant"):
        parse_spec(
            "---\nid: TE-1\ntitle: t\ntype: feature\n"
            "acceptance:\n"
            "  - claim: the constant is declared\n"
            "    witness: tests/test_billing.py::test_declared\n"
            "    mutant:\n"
            "      file: saffron/billing.py\n"
            "      find: 'CEILING = 60'\n"
            "      replace: 'CEILING = 0'\n"
            "---\n\nDeclare `CEILING = 60` at module scope.\n"
        )


def test_a_mutant_a_claim_discloses_is_refused_too():
    """A claim is prompt text by the same route: `context.witnesses_block`
    hands the implementer each criterion's claim, and `criteria_section`
    appends them for the critic. Disclosing there is the same defect one field
    over."""
    with pytest.raises(SpecError, match="mutant"):
        parse_spec(
            "---\nid: TE-1\ntitle: t\ntype: feature\n"
            "acceptance:\n"
            "  - claim: the module declares CEILING = 60\n"
            "    witness: tests/test_billing.py::test_declared\n"
            "    mutant:\n"
            "      file: saffron/billing.py\n"
            "      find: 'CEILING = 60'\n"
            "      replace: 'CEILING = 0'\n"
            "---\n\nbody\n"
        )


def test_a_mutant_a_sibling_claim_discloses_is_refused_too():
    """`witnesses_block` hands the implementer *every* claim, not the one
    beside the mutant.

    So a criterion can pin text that the criterion below it spells out, and the
    implementer reads both. Checking a mutant against its own claim alone
    leaves that open, which is the same hole one criterion over.
    """
    with pytest.raises(SpecError, match="the claim for"):
        parse_spec(
            "---\nid: TE-1\ntitle: t\ntype: feature\n"
            "acceptance:\n"
            "  - claim: the ceiling is declared\n"
            "    witness: tests/test_billing.py::test_declared\n"
            "    mutant:\n"
            "      file: saffron/billing.py\n"
            "      find: 'CEILING = 60'\n"
            "      replace: 'CEILING = 0'\n"
            "  - claim: nothing else changes, and CEILING = 60 stays put\n"
            "    witness: tests/test_billing.py::test_unchanged\n"
            "---\n\nbody\n"
        )


def test_a_mutant_a_wrong_version_discloses_is_refused_too():
    """A wrong version's text discloses a mutant too (b-7e69d0), since
    `witnesses_block` hands the implementer every one. The first row's
    holder is the mutant's own criterion. The second row's holder is a
    sibling declared first, and the mutant's own criterion declares a
    version without the text."""
    from saffron.intake import DisclosedMutantError

    rows = [
        (
            "---\nid: TE-1\ntitle: t\ntype: feature\n"
            "acceptance:\n"
            "  - claim: the constant is declared\n"
            "    witness: tests/test_billing.py::test_declared\n"
            "    mutant:\n"
            "      file: saffron/billing.py\n"
            "      find: 'CEILING = 60'\n"
            "      replace: 'CEILING = 0'\n"
            "    wrong_versions:\n"
            "      - a CEILING = 60 that stays at 60\n"
            "  - claim: nothing else changes\n"
            "    witness: tests/test_billing.py::test_unchanged\n"
            "---\n\nDeclare the constant.\n",
            "tests/test_billing.py::test_declared",
            "tests/test_billing.py::test_declared",
        ),
        (
            "---\nid: TE-1\ntitle: t\ntype: feature\n"
            "acceptance:\n"
            "  - claim: nothing else changes\n"
            "    witness: tests/test_billing.py::test_unchanged\n"
            "    wrong_versions:\n"
            "      - a CEILING = 60 that stays at 60\n"
            "  - claim: the constant is declared\n"
            "    witness: tests/test_billing.py::test_declared\n"
            "    mutant:\n"
            "      file: saffron/billing.py\n"
            "      find: 'CEILING = 60'\n"
            "      replace: 'CEILING = 0'\n"
            "    wrong_versions:\n"
            "      - a version with no ceiling text at all\n"
            "---\n\nDeclare the constant.\n",
            "tests/test_billing.py::test_declared",
            "tests/test_billing.py::test_unchanged",
        ),
    ]
    for spec_text, mutant_witness, holder_witness in rows:
        with pytest.raises(DisclosedMutantError) as excinfo:
            parse_spec(spec_text)
        exc = excinfo.value
        assert exc.spec.id == "TE-1"
        assert str(exc) == (
            f"{mutant_witness}'s mutant names text this spec also puts in "
            f"the wrong versions of {holder_witness} ('CEILING = 60'); the "
            "implementer reads that, so the witness would be written "
            "to kill a known edit. Pin text the existing code already "
            "determines, or declare a witness and no mutant"
        )


def test_a_mutant_pinning_text_the_code_determines_parses():
    """The shape item 82 recommends and `SA-0064` used: pin what the existing
    code already determines, so the natural spelling is close to forced and no
    disclosure is needed to make it match. The verdict then means something."""
    spec = parse_spec(
        "---\nid: TE-1\ntitle: t\ntype: feature\n"
        "acceptance:\n"
        "  - claim: the total is clamped at zero\n"
        "    witness: tests/test_billing.py::test_never_negative\n"
        "    mutant:\n"
        "      file: saffron/billing.py\n"
        "      find: 'max(total, 0)'\n"
        "      replace: 'total'\n"
        "---\n\nThe clamp in `billing.total` is the subject; do not restate it.\n"
    )
    declared = spec.acceptance[0]
    assert declared.mutant is not None


def test_a_subject_needs_a_mutant_and_a_canonical_path():
    """A `subject` narrows the `revert` exemption only when the mutant's own
    file is not what a claim leans on (backlog item b-000d04)."""
    spec = parse_spec(
        "---\nid: TE-1\ntitle: t\ntype: feature\n"
        "acceptance:\n"
        "  - claim: the prompt names the right bullets\n"
        "    witness: tests/test_review.py::test_prompt\n"
        "    mutant:\n"
        "      file: saffron/phases/review.py\n"
        "      find: LENSES\n"
        "      replace: LENSES2\n"
        "    subject: saffron/agents/prompts/review.md\n"
        "  - claim: unrelated, no subject declared\n"
        "    witness: tests/test_review.py::test_unrelated\n"
        "---\n\nbody\n"
    )
    declared, undeclared = spec.acceptance
    assert declared.subject == "saffron/agents/prompts/review.md"
    assert undeclared.subject is None

    # A bare `subject` with no mutant now parses: the mutant arrives later,
    # from the ref, and `attach_mutants` is where this pairing is enforced.
    bare = parse_spec(
        "---\nid: TE-1\ntitle: t\ntype: feature\n"
        "acceptance:\n"
        "  - claim: c\n    witness: t.py::test_w\n"
        "    subject: a/b.py\n"
        "---\n\nbody\n"
    )
    assert bare.acceptance[0].subject == "a/b.py"
    assert bare.acceptance[0].mutant is None

    bad_paths = ["", "/a", "a/./b", "a/../b", "a/b/", "a//b"]
    for path in bad_paths:
        with pytest.raises(SpecError) as excinfo:
            parse_spec(
                "---\nid: TE-1\ntitle: t\ntype: feature\n"
                "acceptance:\n"
                "  - claim: c\n    witness: t.py::test_w\n"
                "    mutant:\n      file: a.py\n      find: x\n"
                f"    subject: {json.dumps(path)}\n"
                "---\n\nbody\n"
            )
        cause = excinfo.value.__cause__
        assert isinstance(cause, ValidationError)
        msg = cause.errors()[0]["msg"]
        assert repr(path) in msg


def test_a_spec_defers_the_symbols_it_will_bring_into_use():
    spec = parse_spec(
        "---\nid: TE-1\ntitle: t\ntype: chore\n"
        "pending_symbols:\n  - saffron/events.py::GateResult\n---\n"
    )
    assert spec.pending_symbols == ["saffron/events.py::GateResult"]


def test_a_spec_defers_nothing_by_default():
    assert (
        parse_spec("---\nid: TE-1\ntitle: t\ntype: chore\n---\n").pending_symbols == []
    )


@pytest.mark.parametrize(
    "entry",
    ["GateResult", "saffron/events.py:GateResult", "saffron/events.py::1x", "a b::c"],
)
def test_a_pending_symbol_not_of_the_form_path_and_name_is_rejected(entry):
    with pytest.raises(SpecError):
        parse_spec(
            f"---\nid: TE-1\ntitle: t\ntype: chore\npending_symbols: ['{entry}']\n---\n"
        )


def test_a_history_declaration_parses_and_a_malformed_one_is_refused():
    """`history` is `None` by default, and parses with its `command` and
    `batches` where the frontmatter declares them (backlog item b-a8270f).
    `batches` defaults false, and a spec cannot declare a lax truthy value, a
    blank or missing `command`, or an unknown key under `history`."""
    from saffron.intake import History

    bare = parse_spec("---\nid: TE-1\ntitle: t\ntype: chore\n---\n")
    assert bare.history is None

    declared = parse_spec(
        "---\nid: TE-1\ntitle: t\ntype: chore\n"
        "history:\n  command: saffron chains\n  batches: true\n---\n"
    )
    assert declared.history == History(command="saffron chains", batches=True)

    defaulted = parse_spec(
        "---\nid: TE-1\ntitle: t\ntype: chore\n"
        "history:\n  command: saffron chains\n---\n"
    )
    assert defaulted.history == History(command="saffron chains", batches=False)

    blank_command = (
        "---\nid: TE-1\ntitle: t\ntype: chore\nhistory:\n  command: '   '\n---\n"
    )
    with pytest.raises(SpecError):
        parse_spec(blank_command)

    missing_command = (
        "---\nid: TE-1\ntitle: t\ntype: chore\nhistory:\n  batches: true\n---\n"
    )
    with pytest.raises(SpecError):
        parse_spec(missing_command)

    quoted_yes = (
        "---\nid: TE-1\ntitle: t\ntype: chore\n"
        "history:\n  command: saffron chains\n  batches: 'yes'\n---\n"
    )
    with pytest.raises(SpecError):
        parse_spec(quoted_yes)

    integer_batches = (
        "---\nid: TE-1\ntitle: t\ntype: chore\n"
        "history:\n  command: saffron chains\n  batches: 1\n---\n"
    )
    with pytest.raises(SpecError):
        parse_spec(integer_batches)

    unknown_key = (
        "---\nid: TE-1\ntitle: t\ntype: chore\n"
        "history:\n  command: saffron chains\n  frequency: nightly\n---\n"
    )
    with pytest.raises(SpecError):
        parse_spec(unknown_key)


# Every shape `consumes` refuses: an empty entry, an empty path, an empty
# name, an absolute path, a `.` segment, a `..` segment, a trailing `/` and a `//`.
_MALFORMED_ENTRY_SHAPES = [
    "",
    ":name",
    "a.py:",
    "/a.py",
    "a/./b.py",
    "a/../b.py",
    "a.py/",
    "a//b.py",
]


def _entry_field_frontmatter(field: str, entry: str) -> str:
    """A spec declaring one `consumes` or `removes` entry. `consumes` needs a
    `depends_on` to load at all, and `removes` needs none."""
    depends = "depends_on: [TE-0]\n" if field == "consumes" else ""
    return (
        "---\nid: TE-1\ntitle: t\ntype: chore\n"
        f"{depends}{field}:\n  - {json.dumps(entry)}\n---\n"
    )


def test_a_removes_entry_is_refused_on_each_shape_consumes_refuses():
    for field in ("consumes", "removes"):
        for entry in _MALFORMED_ENTRY_SHAPES:
            text = _entry_field_frontmatter(field, entry)
            with pytest.raises(SpecError) as excinfo:
                parse_spec(text)
            cause = excinfo.value.__cause__
            assert isinstance(cause, ValidationError), (field, entry)
            msg = cause.errors()[0]["msg"]
            assert field in msg, (field, entry, msg)
            other = "removes" if field == "consumes" else "consumes"
            assert other not in msg, (field, entry, msg)

    # `removes` loads with no `depends_on`, a bare path and a `path:name`
    # entry both well-formed for both fields.
    bare = parse_spec(
        "---\nid: TE-1\ntitle: t\ntype: chore\nremoves:\n  - a/b.py\n---\n"
    )
    assert bare.removes == ["a/b.py"]
    assert bare.depends_on == []

    named = parse_spec(
        "---\nid: TE-1\ntitle: t\ntype: chore\n"
        "depends_on: [TE-0]\n"
        "removes:\n  - a/b.py:NAME\nconsumes:\n  - c/d.py\n---\n"
    )
    assert named.removes == ["a/b.py:NAME"]
    assert named.consumes == ["c/d.py"]

    # `consumes` with no `depends_on` still refuses, unlike `removes`.
    with pytest.raises(SpecError):
        parse_spec("---\nid: TE-1\ntitle: t\ntype: chore\nconsumes:\n  - a/b.py\n---\n")


def test_retired_first_loads_as_a_list_of_ids_with_no_depends_on():
    """A spec declares `retired_first`, a list of spec ids this spec's own
    change needs retired first (backlog item b-e7898b). It loads as the
    declared list, in order, and needs no `depends_on` to parse."""
    ordered = parse_spec(
        "---\nid: TE-1\ntitle: t\ntype: chore\n"
        "retired_first:\n  - TE-9\n  - TE-2\n---\n"
    )
    assert ordered.retired_first == ["TE-9", "TE-2"]
    assert ordered.depends_on == []

    omitted = parse_spec("---\nid: TE-1\ntitle: t\ntype: chore\n---\n")
    assert omitted.retired_first == []

    with_parent = parse_spec(
        "---\nid: TE-1\ntitle: t\ntype: chore\n"
        "depends_on: [TE-0]\nretired_first:\n  - TE-0\n---\n"
    )
    assert with_parent.retired_first == ["TE-0"]

    with pytest.raises(SpecError) as excinfo:
        parse_spec("---\nid: TE-1\ntitle: t\ntype: chore\nretired_first: TE-1\n---\n")
    assert isinstance(excinfo.value.__cause__, ValidationError)


def test_renames_loads_as_a_mapping_and_refuses_a_blank_or_shared_new_name():
    """A spec declares `renames`, a mapping from an old collected test name
    to its new one (`DESIGN.md` §5.4, `SA-0387`). It loads as that mapping,
    every name whole and in declared order, and as an empty mapping when
    the key is omitted."""
    declared = parse_spec(
        "---\nid: TE-1\ntitle: t\ntype: chore\n"
        "renames:\n"
        "  tests/test_b.py::test_two[1]: tests/test_b.py::check_two[1]\n"
        "  tests/test_a.py::test_one: tests/test_a.py::check_one\n"
        "---\n"
    )
    assert list(declared.renames.items()) == [
        ("tests/test_b.py::test_two[1]", "tests/test_b.py::check_two[1]"),
        ("tests/test_a.py::test_one", "tests/test_a.py::check_one"),
    ]

    omitted = parse_spec("---\nid: TE-1\ntitle: t\ntype: chore\n---\n")
    assert omitted.renames == {}

    # Each shape below refuses to load: a blank name, a shared new name, a
    # list for the mapping, and a non-string name.
    refused_shapes = [
        "renames:\n  '': a\n",
        "renames:\n  ' ': a\n",
        "renames:\n  a: ''\n",
        "renames:\n  a: ' '\n",
        "renames:\n  a: x\n  b: x\n",
        "renames:\n  - [a, b]\n",
        "renames:\n  a: 1\n",
    ]
    for shape in refused_shapes:
        with pytest.raises(SpecError):
            parse_spec(f"---\nid: TE-1\ntitle: t\ntype: chore\n{shape}---\n")


def test_a_criterion_declares_the_sets_its_claim_covers_and_its_positive_case():
    """`covers` (backlog item b-c12d39) parses as a list of named sets, each
    a list of members, each an opaque text with an optional `driven_by`.
    `positive_case` parses as one sentence. Both are absent by default, and
    an omitted criterion parses exactly as it did before either field
    existed."""
    # Each deciding entry sits behind a valid first set, and a blank or
    # repeated member sits past the first member, so no edge-only check passes.
    valid_first = (
        "    covers:\n      - set: a\n        members:\n          - member: m\n"
    )
    refused = [
        ("    covers: []\n", "covers is declared but empty"),
        (
            valid_first
            + '      - set: "  "\n        members:\n          - member: m\n',
            "covers set name is blank",
        ),
        (
            valid_first + "      - set: s\n        members: []\n",
            "covers set 's' has no members",
        ),
        (
            valid_first + "      - set: s\n"
            "        members:\n"
            "          - member: a\n"
            '          - member: "   "\n'
            "          - member: b\n",
            "covers set 's' has a blank member",
        ),
        (
            valid_first + "      - set: s\n"
            "        members:\n"
            "          - member: a\n"
            "          - member: dup\n"
            "            driven_by: a\n"
            "          - member: other\n"
            "          - member: dup\n"
            "            driven_by: b\n",
            "covers set 's' member 'dup' is declared twice",
        ),
        (
            valid_first + "      - set: s\n"
            "        members:\n"
            "          - member: m1\n"
            "      - set: other\n"
            "        members:\n"
            "          - member: m2\n"
            "      - set: s\n"
            "        members:\n"
            "          - member: m3\n",
            "covers set 's' is declared twice",
        ),
        ('    positive_case: "   "\n', "positive_case is blank"),
        (
            valid_first + "      - set: s\n"
            "        members:\n"
            "          - member: a\n"
            "          - member: b\n"
            "            driver: x\n",
            "members.1.driver",
        ),
        (
            valid_first + "      - set: s\n"
            "        extra: x\n"
            "        members:\n"
            "          - member: m\n",
            "covers.1.extra",
        ),
    ]
    for covers_yaml, message in refused:
        text = (
            "---\nid: TE-1\ntitle: t\ntype: feature\n"
            "acceptance:\n"
            "  - claim: c\n"
            "    witness: t.py::test_x\n"
            f"{covers_yaml}"
            "---\n\nbody\n"
        )
        with pytest.raises(SpecError) as excinfo:
            parse_spec(text)
        assert message in str(excinfo.value)

    spec = parse_spec(
        "---\nid: TE-1\ntitle: t\ntype: feature\n"
        "acceptance:\n"
        "  - claim: first\n"
        "    witness: t.py::test_a\n"
        "    covers:\n"
        "      - set: zeta\n"
        "        members:\n"
        "          - member: m two\n"
        "            driven_by: t.py::test_a\n"
        "          - member: m one\n"
        "          - member: m three\n"
        "      - set: alpha\n"
        "        members:\n"
        "          - member: m three\n"
        "    positive_case: the case where it does happen\n"
        "  - claim: second\n"
        "    witness: t.py::test_b\n"
        "  - claim: third\n"
        "    witness: t.py::test_c\n"
        "    covers:\n"
        "      - set: zeta\n"
        "        members:\n"
        "          - member: m four\n"
        "---\n\nbody\n"
    )
    first, second, third = spec.acceptance
    assert [(s.set, [m.member for m in s.members]) for s in first.covers] == [
        ("zeta", ["m two", "m one", "m three"]),
        ("alpha", ["m three"]),
    ]
    assert first.covers[0].members[0].driven_by == "t.py::test_a"
    assert first.covers[0].members[1].driven_by is None
    assert first.positive_case == "the case where it does happen"
    assert second.covers == []
    assert second.positive_case is None
    assert second.model_fields_set == {"claim", "witness"}
    # `m three` recurs in two sets of one criterion, and `zeta` recurs as a
    # set name in two criteria. Neither repeat is refused.
    assert [(s.set, [m.member for m in s.members]) for s in third.covers] == [
        ("zeta", ["m four"]),
    ]


def test_coverage_problems_names_each_declared_member_no_driver_reaches():
    """`intake.coverage_problems` (backlog item b-c12d39) reports one line
    per declared member whose `driven_by` reaches neither its own
    criterion's witness nor one of its own criterion's `wrong_versions`.
    The comparison is on whole strings."""
    from saffron.intake import coverage_problems

    text = (
        "---\nid: TE-1\ntitle: t\ntype: feature\n"
        "acceptance:\n"
        "  - claim: criterion one claim\n"
        "    witness: t.py::test_c1\n"
        "    wrong_versions:\n"
        "      - c1 wrong a\n"
        "      - c1 wrong b\n"
        "    covers:\n"
        "      - set: s1\n"
        "        members:\n"
        "          - member: c1 m1\n"
        "            driven_by: t.py::test_c1\n"
        "          - member: c1 m2\n"
        "            driven_by: c1 wrong a\n"
        "  - claim: criterion two claim\n"
        "    witness: t.py::test_c2\n"
        "    wrong_versions:\n"
        "      - c2 wrong a\n"
        "      - c2 wrong b\n"
        "      - c2 wrong c\n"
        "    covers:\n"
        "      - set: zeta\n"
        "        members:\n"
        "          - member: flag no driver\n"
        "          - member: driven by witness one\n"
        "            driven_by: t.py::test_c2\n"
        "          - member: flag first witness\n"
        "            driven_by: t.py::test_c1\n"
        "      - set: alpha\n"
        "        members:\n"
        "          - member: flag own wrong case\n"
        '            driven_by: "C2 wrong a"\n'
        "          - member: driven by middle wrong\n"
        "            driven_by: c2 wrong b\n"
        "          - member: flag first wrong\n"
        "            driven_by: c1 wrong a\n"
        "          - member: driven by witness two\n"
        "            driven_by: t.py::test_c2\n"
        "          - member: flag prefix\n"
        "            driven_by: t.py::test_c\n"
        "          - member: driven by last wrong\n"
        "            driven_by: c2 wrong c\n"
        "          - member: flag suffix\n"
        "            driven_by: t.py::test_c2x\n"
        "          - member: flag trailing space\n"
        '            driven_by: "c2 wrong a "\n'
        "  - claim: criterion three claim\n"
        "    witness: t.py::test_c3\n"
        "    covers:\n"
        "      - set: s3\n"
        "        members:\n"
        "          - member: c3 m1\n"
        "---\n\nbody\n"
    )
    spec = parse_spec(text)
    assert coverage_problems(spec) == [
        "criterion 2: 'zeta' member 'flag no driver' names no driver",
        "criterion 2: 'zeta' member 'flag first witness' names "
        "'t.py::test_c1', which is neither its witness nor one of its "
        "wrong versions",
        "criterion 2: 'alpha' member 'flag own wrong case' names "
        "'C2 wrong a', which is neither its witness nor one of its "
        "wrong versions",
        "criterion 2: 'alpha' member 'flag first wrong' names "
        "'c1 wrong a', which is neither its witness nor one of its "
        "wrong versions",
        "criterion 2: 'alpha' member 'flag prefix' names "
        "'t.py::test_c', which is neither its witness nor one of its "
        "wrong versions",
        "criterion 2: 'alpha' member 'flag suffix' names "
        "'t.py::test_c2x', which is neither its witness nor one of its "
        "wrong versions",
        "criterion 2: 'alpha' member 'flag trailing space' names "
        "'c2 wrong a ', which is neither its witness nor one of its "
        "wrong versions",
        "criterion 3: 's3' member 'c3 m1' names no driver",
    ]


def test_coverage_problems_names_each_negative_claim_that_declares_no_positive_case():
    """`coverage_problems` also reports one line per criterion whose claim
    holds a word of `NEGATION_WORDS` and that declares no `positive_case`
    (backlog item b-c12d39). A criterion with an undriven member yields the
    member's line first. A word directly before a full stop still matches."""
    from saffron.intake import NEGATION_WORDS, coverage_problems

    assert sorted(NEGATION_WORDS) == sorted(
        [
            "no",
            "not",
            "never",
            "nothing",
            "none",
            "neither",
            "nor",
            "without",
            "cannot",
        ]
    )

    criteria = [
        ("Another path writes the record once.", None, ""),
        ("No retry happens after this step.", None, ""),
        ("A normal batch finishes within the window.", None, ""),
        ("The retry does not happen, no matter the input.", None, ""),
        ("A notable batch finishes within the window.", None, ""),
        ("The queue NEVER drops a record.", None, ""),
        ("A record survives nevertheless through the retry.", None, ""),
        ("Nothing is retried twice in the same window.", None, ""),
        ("A shard reaches nothingness only once.", None, ""),
        ("None of the shards double count.", None, ""),
        ("A shard stays nonempty through the merge.", None, ""),
        ("Neither replica writes the same row twice.", None, ""),
        ("A neithermost replica stays idle.", None, ""),
        ("The merge nor the rebase touches the lock file.", None, ""),
        ("Nobody retries a finished task.", None, ""),
        ("The merge finishes `without` a manual step.", None, ""),
        ("A withoutmost replica stays idle.", None, ""),
        ("The scheduler cannot retry the same task twice.", None, ""),
        ("A cannotical replica stays idle.", None, ""),
        ("A knot in the queue stays tied twice.", None, ""),
        (
            "The retry never drops a shard, without warning.",
            None,
            (
                "    covers:\n"
                "      - set: ord\n"
                "        members:\n"
                "          - member: m order\n"
            ),
        ),
        ("The queue drops nothing.", None, ""),
        ("A note on the queue stays pinned twice.", None, ""),
        (
            "The retry queue never loses a record without an operator retry.",
            "the case where a record is lost and then retried by the operator",
            ("    covers:\n      - set: s\n        members:\n          - member: m1\n"),
        ),
        ("The retry queue never loses a record without an operator retry.", None, ""),
    ]
    entries = []
    for i, (claim, positive_case, covers_yaml) in enumerate(criteria):
        entry = f"  - claim: {claim}\n    witness: t.py::test_c{i}\n"
        if positive_case is not None:
            entry += f"    positive_case: {positive_case}\n"
        entry += covers_yaml
        entries.append(entry)

    spec = parse_spec(
        "---\nid: TE-1\ntitle: t\ntype: feature\nacceptance:\n"
        + "".join(entries)
        + "---\n\nbody\n"
    )
    assert len(spec.acceptance) == len(criteria)
    assert coverage_problems(spec) == [
        "criterion 2: its claim says 'no' and it declares no positive_case",
        "criterion 4: its claim says 'not' and it declares no positive_case",
        "criterion 6: its claim says 'never' and it declares no positive_case",
        "criterion 8: its claim says 'nothing' and it declares no positive_case",
        "criterion 10: its claim says 'none' and it declares no positive_case",
        "criterion 12: its claim says 'neither' and it declares no positive_case",
        "criterion 14: its claim says 'nor' and it declares no positive_case",
        "criterion 16: its claim says 'without' and it declares no positive_case",
        "criterion 18: its claim says 'cannot' and it declares no positive_case",
        "criterion 21: 'ord' member 'm order' names no driver",
        "criterion 21: its claim says 'never' and it declares no positive_case",
        "criterion 22: its claim says 'nothing' and it declares no positive_case",
        "criterion 24: 's' member 'm1' names no driver",
        "criterion 25: its claim says 'never' and it declares no positive_case",
    ]


def test_a_spec_coverage_problems_flags_still_parses_and_is_discovered(tmp_path):
    """`coverage_problems` refuses no spec (backlog item b-c12d39). One it
    flags still parses with `parse_spec` and still reaches `discover_specs`
    as a candidate, beside a spec that scan refuses for declaring a mutant
    inline."""
    from saffron.intake import coverage_problems

    judge_flagged = (
        "---\nid: TE-1\ntitle: t\ntype: feature\n"
        "acceptance:\n"
        "  - claim: c\n"
        "    witness: t.py::test_x\n"
        "    covers:\n"
        "      - set: s\n"
        "        members:\n"
        "          - member: m\n"
        "---\n\nbody\n"
    )
    spec = parse_spec(judge_flagged)
    assert coverage_problems(spec) == [
        "criterion 1: 's' member 'm' names no driver",
    ]

    inline_mutant = (
        "---\nid: TE-2\ntitle: t\ntype: feature\n"
        "acceptance:\n"
        "  - claim: c\n"
        "    witness: t.py::test_y\n"
        "    mutant:\n"
        "      file: a.py\n"
        "      find: x\n"
        "---\n\nbody\n"
    )
    (tmp_path / "a-judge.md").write_text(judge_flagged)
    (tmp_path / "b-mutant.md").write_text(inline_mutant)

    specs, failures = discover_specs(tmp_path)
    assert [d.spec.id for d in specs] == ["TE-1"]
    assert [f.path.name for f in failures] == ["b-mutant.md"]


def test_coverage_problems_docstring_says_it_cannot_know_a_set_is_complete():
    """The docstring names the two limits a judge over declared text alone
    must carry: it cannot know a declared set is complete, and its word list
    is a heuristic rather than a rule (backlog item b-c12d39)."""
    from saffron.intake import coverage_problems

    doc = coverage_problems.__doc__
    assert doc is not None
    assert "cannot know" in doc
    assert "complete" in doc
    assert "`NEGATION_WORDS` is a heuristic" in doc
    assert "rule" not in doc


def _wrong_version_spec(notes: str, context: str, flags: tuple[bool, ...]) -> Spec:
    """A spec of `len(flags)` criteria, `context` under `## Context` and
    `notes` under `## Notes for the agent` (backlog item b-ef8543). Criterion
    `i` declares one `wrong_versions` entry where `flags[i - 1]` is true."""
    entries = []
    for i, flagged in enumerate(flags, start=1):
        entry = f"  - claim: criterion {i} claim\n    witness: t.py::test_c{i}\n"
        if flagged:
            entry += f"    wrong_versions:\n      - c{i} wrong build\n"
        entries.append(entry)
    text = (
        "---\nid: TE-1\ntitle: t\ntype: feature\nacceptance:\n"
        + "".join(entries)
        + "---\n\n## Context\n"
        + context
        + "\n\n## Notes for the agent\n"
        + notes
        + "\n"
    )
    return parse_spec(text)


def test_prose_wrong_version_lines_names_each_criterion_that_declares_none():
    """`intake.prose_wrong_version_lines` (backlog item b-ef8543) reports one
    line per criterion with no declared `wrong_versions`, naming the first
    lead `WRONG_VERSION_LEAD` matches in the notes section. Only the second
    of three criteria declares, so criteria 1 and 3 each get a line. Each
    line quotes the lead with whitespace collapsed, in the section's own
    case."""
    from saffron.intake import prose_wrong_version_lines

    bodies = [
        (
            "Some context.",
            "Each of these failed its witness. These fail them:",
            "Each of these failed",
        ),
        ("Some context.", "These fail\nit, each measured:", "These fail it"),
        ("Some context.", "These\tfail it, each measured:", "These fail it"),
        ("Some context.", "Beyond those, these fail it too:", "these fail it"),
        ("Some context.", "These builds fail it:", "These builds fail it"),
        (
            "Some context.",
            "These sample builds fail it:",
            "These sample builds fail it",
        ),
        ("Some context.", "These fail them nonetheless:", "These fail them"),
        ("Some context.", "These\nfail it, noted below:", "These fail it"),
    ]
    for context, notes, lead in bodies:
        spec = _wrong_version_spec(notes, context, (False, True, False))
        expected = [
            f"TE-1 criterion 1: its notes say {lead!r} and it declares no wrong_versions",
            f"TE-1 criterion 3: its notes say {lead!r} and it declares no wrong_versions",
        ]
        assert prose_wrong_version_lines(spec) == expected
        assert prose_wrong_version_lines(spec) == expected


def test_prose_wrong_version_lines_ignores_a_lead_outside_the_notes_section():
    """`prose_wrong_version_lines` reads only `## Notes for the agent`
    (backlog item b-ef8543). A lead sitting under `## Context` instead, with
    the notes section holding none, is never found."""
    from saffron.intake import prose_wrong_version_lines

    spec = _wrong_version_spec(
        "Nothing follows here.",
        "Each of these failed its own guard, so watch closely.",
        (False, True, False),
    )
    assert prose_wrong_version_lines(spec) == []
    assert prose_wrong_version_lines(spec) == []

    # The section ends at the next heading, and only a heading opens it.
    later = parse_spec(
        "---\nid: TE-3\ntitle: t\ntype: feature\nacceptance:\n"
        "  - claim: criterion 1 claim\n    witness: t.py::test_c1\n"
        "---\n\n## Context\nRead on to ## Notes for the agent\n"
        "Each of these failed its own guard, so watch closely.\n\n"
        "## Notes for the agent\nNothing follows here.\n\n"
        "## Out of scope\nEach of these failed its own guard, so watch closely.\n"
    )
    assert prose_wrong_version_lines(later) == []
    assert prose_wrong_version_lines(later) == []


def test_prose_wrong_version_lines_is_empty_with_no_notes_section_at_all():
    """`prose_wrong_version_lines` returns an empty list where the body
    holds no notes section (backlog item b-ef8543). `## Context` carries a
    lead a notes section would match, and this ignores it too."""
    from saffron.intake import prose_wrong_version_lines

    text = (
        "---\nid: TE-2\ntitle: t\ntype: feature\nacceptance:\n"
        "  - claim: criterion 1 claim\n    witness: t.py::test_c1\n"
        "---\n\n## Context\n"
        "Each of these failed its own guard, so watch closely.\n"
    )
    spec = parse_spec(text)
    assert prose_wrong_version_lines(spec) == []
    assert prose_wrong_version_lines(spec) == []


def test_prose_wrong_version_lines_finds_the_notes_heading_in_any_case():
    """`_NOTES_SECTION` finds the heading without regard to case (backlog
    item b-ef8543), the same as `_CRITERIA_SECTION` does for its own
    heading. A heading spelled `## NOTES FOR THE AGENT` still bounds the
    section the lead is read from."""
    from saffron.intake import prose_wrong_version_lines

    text = (
        "---\nid: TE-3\ntitle: t\ntype: feature\nacceptance:\n"
        "  - claim: criterion 1 claim\n    witness: t.py::test_c1\n"
        "---\n\n## Context\nSome context.\n\n## NOTES FOR THE AGENT\n"
        "These fail it:\n"
    )
    spec = parse_spec(text)
    expected = [
        "TE-3 criterion 1: its notes say 'These fail it' and it declares no wrong_versions"
    ]
    assert prose_wrong_version_lines(spec) == expected
    assert prose_wrong_version_lines(spec) == expected


def test_prose_wrong_version_lines_is_empty_without_a_lead_or_an_undeclared_criterion():
    """`prose_wrong_version_lines` returns an empty list in three cases
    (backlog item b-ef8543). The notes section holds no lead. Every criterion
    already declares `wrong_versions`. The spec declares no `acceptance:`
    at all. A fourth case, with a lead present, is checked against the
    non-empty literal list it must return. Each case is checked twice
    against the same literal list, ruling out a judge that remembers
    what it already answered or miscounts a criterion's place."""
    from saffron.intake import prose_wrong_version_lines

    no_lead_bodies = [
        "These pass it, and a fold fail it:",
        "These three wrong builds fail it:",
        "These fail its witness:",
        "Synthese fail it:",
    ]
    for notes in no_lead_bodies:
        spec = _wrong_version_spec(notes, "Some context.", (False, False, False))
        assert prose_wrong_version_lines(spec) == []
        assert prose_wrong_version_lines(spec) == []

    declared = _wrong_version_spec(
        "These fail it:", "Some context.", (True, True, True)
    )
    assert prose_wrong_version_lines(declared) == []
    assert prose_wrong_version_lines(declared) == []

    flagged = _wrong_version_spec(
        "These fail it:", "Some context.", (False, True, False)
    )
    expected = [
        "TE-1 criterion 1: its notes say 'These fail it' and it declares no wrong_versions",
        "TE-1 criterion 3: its notes say 'These fail it' and it declares no wrong_versions",
    ]
    assert prose_wrong_version_lines(flagged) == expected
    assert prose_wrong_version_lines(flagged) == expected

    checklist = parse_spec(
        "---\nid: TE-1\ntitle: t\ntype: feature\n---\n\n"
        "## Acceptance criteria\n- [ ] A thing happens\n\n"
        "## Notes for the agent\nThese fail it:\n"
    )
    assert checklist.acceptance_criteria
    assert prose_wrong_version_lines(checklist) == []
    assert prose_wrong_version_lines(checklist) == []


def _done_hits(source: str) -> list[tuple[int, str]]:
    """Each string constant whose value, split on `/` and compared with no
    stripping, holds a part equal to `done`. An f-string's literal segments
    are constants too. A string standing alone as a statement, docstring or
    not, is skipped (backlog item b-e447ea)."""
    tree = ast.parse(source)
    docstrings = {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    }
    hits = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        if id(node) in docstrings:
            continue
        if "done" in node.value.split("/"):
            hits.append((node.lineno, node.value))
    return hits


_DONE_SAMPLE_LINES = [
    '"""A docstring naming specs/done/ in prose."""',
    "",
    'A = "done"',
    "B = 'done'",
    'C = ".saffron/specs/done"',
    'D = "done/x.md"',
    'E = f"{a}/done"',
    'F = "outside done/, found"',
    'G = "undone"',
    'H = "done_dir"',
    'I = "specs/ done /x"',
]
_DONE_SAMPLE = "\n".join(_DONE_SAMPLE_LINES) + "\n"


def test_only_intake_spells_the_retired_directory_in_saffron_source():
    """`saffron/intake.py` is the one module under `saffron/` holding a
    bare `done` path-part literal (backlog item b-e447ea). Its one hit
    sits on the `RETIRED_DIRNAME` assignment, and `worktree.SPEC_ID_DIRS`
    still names the same two directories built from it.

    Proves `_done_hits` on a declared sample first: every line the spec
    lists as a positive is flagged, and every line it lists as a
    negative, docstring included, is not.
    """
    assert [line for line, _value in _done_hits(_DONE_SAMPLE)] == [3, 4, 5, 6, 7]

    from saffron.cell import worktree

    saffron_root = REPO / "saffron"
    found = {
        str(path.relative_to(REPO)): hits
        for path in sorted(saffron_root.rglob("*.py"))
        for hits in [_done_hits(path.read_text())]
        if hits
    }
    assert set(found) == {"saffron/intake.py"}, (
        f"{sorted(found)}: if a hit is not the retired directory, narrow this test"
    )
    [(line, value)] = found["saffron/intake.py"]
    assert value == "done"

    intake_tree = ast.parse((saffron_root / "intake.py").read_text())
    assignment_line = next(
        node.lineno
        for node in ast.walk(intake_tree)
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == "RETIRED_DIRNAME"
    )
    assert line == assignment_line
    assert worktree.SPEC_ID_DIRS == (".saffron/specs", ".saffron/specs/done")


def _retired_dirname_routes(
    source: str,
) -> tuple[list[str], list[str], int, int]:
    """Every way `RETIRED_DIRNAME` is read or bound in one file: each
    import's module, each attribute read's dotted owner, a count of
    plain-name assignments to it, and a count of its bare-name reads
    (backlog item b-e447ea). A bare import with no bare-name read is an
    import the file never reads."""
    tree = ast.parse(source)
    imports: list[str] = []
    attributes: list[str] = []
    assigns = 0
    uses = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and any(
            alias.name == "RETIRED_DIRNAME" for alias in node.names
        ):
            imports.append(node.module or "")
        elif isinstance(node, ast.Attribute) and node.attr == "RETIRED_DIRNAME":
            attributes.append(ast.unparse(node.value))
        elif isinstance(node, ast.Assign):
            assigns += sum(
                1
                for target in node.targets
                if isinstance(target, ast.Name) and target.id == "RETIRED_DIRNAME"
            )
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "RETIRED_DIRNAME"
        ):
            assigns += 1
        elif (
            isinstance(node, ast.Name)
            and node.id == "RETIRED_DIRNAME"
            and isinstance(node.ctx, ast.Load)
        ):
            uses += 1
    return imports, attributes, assigns, uses


_ROUTES_SAMPLE = (
    "\n".join(
        [
            "from saffron.intake import RETIRED_DIRNAME",
            "from saffron.scheduler import RETIRED_DIRNAME",
            "import saffron.intake as intake",
            "import saffron.scheduler as scheduler",
            "x = intake.RETIRED_DIRNAME",
            "y = saffron.intake.RETIRED_DIRNAME",
            "z = scheduler.RETIRED_DIRNAME",
            "w = RETIRED_DIRNAME",
            'RETIRED_DIRNAME = "done"',
        ]
    )
    + "\n"
)


def test_every_reader_of_the_retired_directory_name_imports_it_from_intake():
    """Every file under `saffron/` and `tests/` that reads `RETIRED_DIRNAME`
    reads it through `saffron.intake`, and only `saffron/intake.py` assigns
    it (backlog item b-e447ea). A file that imports the bare name also
    reads it somewhere, so an import left unconsulted does not pass as a
    route.

    Proves `_retired_dirname_routes` on a declared sample first: it sees
    an attribute read, an import from another module, one bare-name
    read, and one assignment.
    """
    imports, attributes, assigns, uses = _retired_dirname_routes(_ROUTES_SAMPLE)
    assert imports == ["saffron.intake", "saffron.scheduler"]
    assert attributes == ["intake", "saffron.intake", "scheduler"]
    assert assigns == 1
    assert uses == 1

    files = {
        str(path.relative_to(REPO)): path.read_text()
        for root in ("saffron", "tests")
        for path in sorted((REPO / root).rglob("*.py"))
    }
    assigning_files: list[str] = []
    foreign_imports: list[tuple[str, str]] = []
    foreign_attributes: list[tuple[str, str]] = []
    reads_through_intake: set[str] = set()
    unconsulted_imports: list[str] = []
    for path, source in files.items():
        imports, attributes, assigns, uses = _retired_dirname_routes(source)
        if assigns:
            assigning_files.append(path)
        if imports and not uses:
            unconsulted_imports.append(path)
        for module in imports:
            if module in ("saffron.intake", "intake"):
                reads_through_intake.add(path)
            else:
                foreign_imports.append((path, module))
        for owner in attributes:
            if owner in ("saffron.intake", "intake"):
                reads_through_intake.add(path)
            else:
                foreign_attributes.append((path, owner))

    assert assigning_files == ["saffron/intake.py"]
    assert foreign_imports == []
    assert foreign_attributes == []
    assert unconsulted_imports == []
    expected_readers = {
        "saffron/scheduler.py",
        "saffron/draft.py",
        "saffron/follow_up.py",
        "saffron/cli.py",
        "saffron/cell/worktree.py",
        "tests/test_cli.py",
    }
    assert expected_readers <= reads_through_intake
