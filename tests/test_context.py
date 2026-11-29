from __future__ import annotations

import re
from pathlib import Path

import pytest

from saffron import mutants, spec_review
from saffron.agents import artifacts, context
from saffron.phases import implement, rebut, review

REAL_CONTEXT_MD = (Path(__file__).parent.parent / "CONTEXT.md").read_text()

SAMPLE = """# Saffron — terminology

Preamble that belongs to nobody.

## 1. Core

**Saffron**: the orchestrator.

## 4. Verification

**Gate contract**: the interface.

## 9. Flywheel

**Bucket**: one of three.

## Trailing notes

Not a numbered section — a boundary, never a payload.
"""


def test_only_the_declared_sections_are_injected():
    out = context.sections_for("IMPLEMENT", SAMPLE, sections=(1, 4))
    assert "the orchestrator" in out
    assert "the interface" in out
    assert "one of three" not in out


def test_the_preamble_is_never_injected():
    out = context.sections_for("IMPLEMENT", SAMPLE, sections=(1,))
    assert "belongs to nobody" not in out


def test_avoid_lists_stay_out_of_the_injected_sections():
    """A prohibition puts the banned word in the prompt (item 162). The headword
    already names the term to use; the lists serve the operator and `terms`."""
    sample = (
        "## 1. Core\n\n"
        "**Cell**: the isolation unit.\n"
        '_Avoid_: "sandbox", which\nwraps a line.\n\n'
        "**Worktree**: the tree a task edits.\n"
    )
    out = context.sections_for("IMPLEMENT", sample, sections=(1,))
    assert "sandbox" not in out
    assert "wraps a line" not in out
    assert "the isolation unit" in out
    assert "the tree a task edits" in out
    for phase in context.SECTIONS_BY_PHASE:
        assert "_Avoid_" not in context.sections_for(phase, REAL_CONTEXT_MD)


def test_implement_gets_scope_and_verification():
    assert 3 in context.SECTIONS_BY_PHASE["IMPLEMENT"]
    assert 4 in context.SECTIONS_BY_PHASE["IMPLEMENT"]


def test_no_phase_receives_the_flywheel_or_the_merge_train():
    """Nothing inside a cell can act on either (DESIGN.md §5.3)."""
    for sections in context.SECTIONS_BY_PHASE.values():
        assert 9 not in sections
        assert 6 not in sections


def test_repair_inherits_rather_than_reinjecting():
    """REPAIR resumes a session that already has the implementer's sections."""
    assert "REPAIR" not in context.SECTIONS_BY_PHASE


def test_the_spec_body_is_substituted_not_templated():
    """Spec text is data. A spec containing {{ }} must pass through untouched."""
    out = context.build_system_prompt(
        "IMPLEMENT",
        SAMPLE,
        template="Vocabulary:\n{vocabulary}\n\nSpec:\n{spec}",
        spec="Use {{cookiecutter.name}} and `{}` literally.",
    )
    assert "{{cookiecutter.name}}" in out


def test_the_spec_body_with_a_bare_brace_never_raises():
    """A naive partition-then-format still runs .format() near an unmatched brace."""
    out = context.build_system_prompt(
        "IMPLEMENT",
        SAMPLE,
        template="Vocabulary:\n{vocabulary}\n\nSpec:\n{spec}",
        spec="An unmatched brace: {",
    )
    assert "An unmatched brace: {" in out


def test_the_spec_body_with_an_unmatched_close_brace_never_raises():
    out = context.build_system_prompt(
        "IMPLEMENT",
        SAMPLE,
        template="Vocabulary:\n{vocabulary}\n\nSpec:\n{spec}",
        spec="An unmatched brace: }",
    )
    assert "An unmatched brace: }" in out


def test_the_spec_body_with_a_vocabulary_literal_is_not_expanded():
    """A spec that literally names {vocabulary} must not be substituted."""
    out = context.build_system_prompt(
        "IMPLEMENT",
        SAMPLE,
        template="Vocabulary:\n{vocabulary}\n\nSpec:\n{spec}",
        spec="Replace the {vocabulary} placeholder in our own templating code.",
    )
    assert "Replace the {vocabulary} placeholder in our own templating code." in out


def test_the_declared_paths_all_reach_the_prompt():
    """The whole defect: the agent is judged against frontmatter it never saw."""
    out = context.build_system_prompt(
        "IMPLEMENT",
        SAMPLE,
        template="{vocabulary}\n\n{constraints}\n\n{spec}",
        spec="do the thing",
        constraints=context.constraints_block(
            ["src/**"], ["alembic/versions/**"], ["DESIGN.md"]
        ),
    )
    assert "- `src/**`" in out
    assert "- `alembic/versions/**`" in out
    assert "- `DESIGN.md`" in out


def test_a_spec_declaring_no_forbidden_gets_no_forbidden_heading():
    """An empty heading reads as withheld and invites an invented list."""
    out = context.constraints_block(["src/**"], [], ["DESIGN.md"])
    assert "forbidden" not in out
    # No dangling blank section where the forbidden list would have gone.
    assert out.endswith("- `DESIGN.md`")


def test_a_declared_path_containing_a_brace_is_not_expanded():
    """Same rule as the spec body: frontmatter is a value, never a template."""
    out = context.build_system_prompt(
        "IMPLEMENT",
        SAMPLE,
        template="{vocabulary}\n\n{constraints}\n\n{spec}",
        spec="do the thing",
        constraints=context.constraints_block(["src/{vocabulary}/**"], [], []),
    )
    assert "- `src/{vocabulary}/**`" in out


# Copied from the record's own tables and "Written" section, never read
# off core's own constant (docs/evidence/2026-10-10-agent-unwritable-paths.md).
_RECORD_FILE_NAMES = [
    ".pre-commit-config.yaml",
    ".gitmodules",
    ".gitconfig",
    ".mcp.json",
    ".claude.json",
    ".envrc",
    ".npmrc",
    ".bashrc",
    "lefthook.yml",
    ".zshrc",
    ".profile",
    ".bash_profile",
    ".bash_login",
    ".zprofile",
    ".zshenv",
    ".ripgreprc",
    ".yarnrc.yml",
    ".lefthook.yml",
    "lefthook.yaml",
]
_RECORD_DIR_NAMES = [".claude", ".vscode", ".idea", ".husky", ".devcontainer"]
_RECORD_WRITTEN = [
    "control.txt",
    "src/control.py",
    ".gitignore",
    ".gitattributes",
    ".github/workflows/ci.yml",
    ".env",
    "Makefile",
    "pyproject.toml",
    "package.json",
    ".editorconfig",
    "tox.ini",
    "setup.cfg",
    "CLAUDE.md",
    ".saffron/policy.yaml",
    ".pre-commit-hooks.yaml",
    ".tool-versions",
    ".git-blame-ignore-revs",
    ".gitignore_global",
    ".pypirc",
    ".netrc",
    ".ssh/config",
]
_RECORD_NEAR_MISSES = [
    ".pre-commit-config.yml",
    ".pre-commit-config.yaml.bak",
    "docs/.pre-commit-config.yaml.bak",
    ".claudeignore",
    "claude/x.md",
    ".vscode-test/x.txt",
    ".cursor/rules.md",
]


def test_every_measured_unwritable_name_is_named_at_any_depth():
    """Every file name is driven as the whole entry, one directory down and
    two down. Every directory name is driven at several component
    positions, first, middle and last, beside "src/**", which must stay
    unnamed."""
    assert len(_RECORD_FILE_NAMES) == 19
    assert len(_RECORD_DIR_NAMES) == 5

    touches = ["src/**"]
    for name in _RECORD_FILE_NAMES:
        touches += [name, f"sub/{name}", f"sub/deep/{name}"]
    for name in _RECORD_DIR_NAMES:
        touches += [
            name,
            f"sub/{name}",
            f"{name}/x",
            f"a/b/{name}/c",
            f"a/{name}/b",
        ]

    section = context.unwritable_touches_section(touches)

    for name in _RECORD_FILE_NAMES:
        assert f"`{name}`" in section
        assert f"`sub/{name}`" in section
        assert f"`sub/deep/{name}`" in section
    for name in _RECORD_DIR_NAMES:
        assert f"`{name}`" in section
        assert f"`sub/{name}`" in section
        assert f"`{name}/x`" in section
        assert f"`a/b/{name}/c`" in section
        assert f"`a/{name}/b`" in section
    assert "`src/**`" not in section


def test_a_near_miss_or_a_glob_component_is_not_named():
    """A written path or a near miss gets no section at all. A refused name
    buried in a non-final component gets none. A glob component is skipped
    rather than matched as a pattern, though a literal component beside a
    glob one still decides the entry."""
    assert len(_RECORD_WRITTEN) == 21
    assert len(_RECORD_NEAR_MISSES) == 7

    for entry in _RECORD_WRITTEN + _RECORD_NEAR_MISSES:
        assert context.unwritable_touches_section([entry]) == ""

    assert context.unwritable_touches_section(["docs/.envrc/notes.md"]) == ""

    for entry in [
        ".claud?/x.md",
        "[.]claude/x.md",
        ".vscode*/x.txt",
        "**",
        "docs/.envr?",
        "lefthook.y?ml",
    ]:
        assert context.unwritable_touches_section([entry]) == ""

    for entry in [
        ".claude/**",
        "**/.pre-commit-config.yaml",
        "docs/*/.husky/pre-commit",
    ]:
        section = context.unwritable_touches_section([entry])
        assert f"`{entry}`" in section

    assert context.unwritable_touches_section([]) == ""


def test_the_unwritable_set_was_measured_at_the_cell_images_sdk():
    """A version bump moves the pin the set was measured at, and this fails
    until the set is measured again."""
    dockerfile = (
        Path(__file__).parent.parent / "images" / "cell-base.python.Dockerfile"
    ).read_text()
    match = re.search(r"^ARG SDK_VERSION=(\S+)", dockerfile, re.MULTILINE)
    assert match is not None
    assert match.group(1) == context.UNWRITABLE_SET_SDK_VERSION


def test_a_trailing_non_numbered_heading_is_a_boundary_not_a_payload():
    """The last numbered section must not swallow a trailing '## ...' heading."""
    out = context.sections_for("IMPLEMENT", SAMPLE, sections=(9,))
    assert "one of three" in out
    assert "Not a numbered section" not in out


def test_real_context_md_never_leaks_settled_or_open_naming_decisions():
    """These trailing headings follow §10 and aren't numbered — regression for
    the over-capture bug where the last matched section swallowed everything
    to the end of the document."""
    for phase in context.SECTIONS_BY_PHASE:
        out = context.sections_for(phase, REAL_CONTEXT_MD)
        assert "Settled naming decisions" not in out
        assert "Open naming decisions" not in out


def test_a_template_missing_the_spec_placeholder_raises():
    """A prompt template with no {spec} is a bug in the template file, not a
    prompt with nothing to say — it must not silently drop the spec."""
    with pytest.raises(ValueError, match="spec"):
        context.build_system_prompt(
            "IMPLEMENT",
            SAMPLE,
            template="Vocabulary:\n{vocabulary}\n\nNo task placeholder here.",
            spec="This text has nowhere to go.",
        )


def test_a_template_with_spec_twice_gets_the_same_literal_text_both_times():
    out = context.build_system_prompt(
        "IMPLEMENT",
        SAMPLE,
        template="First:\n{spec}\n\nSecond:\n{spec}",
        spec="Use {{cookiecutter.name}} literally.",
    )
    assert out.count("Use {{cookiecutter.name}} literally.") == 2


def test_the_declared_witnesses_reach_the_prompt_verbatim():
    """They are exact strings the implementer has to name its tests. A gate
    that blocks on a target the agent was never shown burns every attempt for
    a reason no repair turn can diagnose."""
    from saffron.intake import Criterion

    block = context.witnesses_block(
        [
            Criterion(claim="the box ticks", witness="tests/test_criteria.py::test_a"),
            Criterion(
                claim="nothing broke",
                witness="tests/test_intake.py::test_b",
                preserves=True,
            ),
        ]
    )
    assert "tests/test_criteria.py::test_a" in block
    assert "tests/test_intake.py::test_b" in block
    assert "the box ticks" in block
    assert "preserves" in block


def test_a_spec_declaring_no_witnesses_gets_no_witness_heading():
    """A heading over nothing reads as withheld and invites an invented list —
    `constraints_block`'s own rule, and a default witness is exactly the defect
    SA-0011 exists to close."""
    assert context.witnesses_block([]) == ""


def test_the_implementer_reads_each_criterions_wrong_versions_under_its_line():
    """`wrong_versions` (backlog item b-7e69d0) follows each criterion's own
    witness line, in declared order, never sorted. It is never shown to the
    lenses. `criteria_section` stays the claims alone."""
    from saffron.intake import Criterion

    acceptance = [
        Criterion(
            claim="nothing broke",
            witness="tests/test_intake.py::test_b",
            preserves=True,
            wrong_versions=["a second wrong version", "a first wrong version"],
        ),
        Criterion(claim="the box ticks", witness="tests/test_criteria.py::test_a"),
        Criterion(
            claim="the lid closes",
            witness="tests/test_criteria.py::test_c",
            wrong_versions=["a lid left open"],
        ),
    ]
    block = context.witnesses_block(acceptance)
    assert block == (
        "## The witnesses you are judged against\n"
        "\n"
        "Each criterion names a test node id the host checks after you finish, "
        "by reading what the suite collected and what it failed — at the base "
        "commit and at head. Name your tests exactly these strings.\n"
        "\n"
        "A witness marked `preserves` must already pass at the base commit and "
        "still pass. Every other witness must **not** pass at the base commit "
        "and must pass when you are done: a test that was already green proves "
        "nothing about this change.\n"
        "\n"
        "- `tests/test_intake.py::test_b` *(preserves)* — nothing broke\n"
        "  Wrong versions this witness must fail on:\n"
        "  - a second wrong version\n"
        "  - a first wrong version\n"
        "- `tests/test_criteria.py::test_a` — the box ticks\n"
        "- `tests/test_criteria.py::test_c` — the lid closes\n"
        "  Wrong versions this witness must fail on:\n"
        "  - a lid left open"
    )
    section = context.criteria_section(acceptance)
    assert section == (
        "## Acceptance criteria\n\n- [ ] nothing broke\n- [ ] the box ticks"
        "\n- [ ] the lid closes"
    )


def test_criteria_section_round_trips_through_intakes_own_parser():
    """Finding 1, PR #48 review: intake requires the markdown `## Acceptance
    criteria` section absent when `acceptance:` is declared, so a witnessed
    spec's claims live only in frontmatter, which only the IMPLEMENT prompt
    reads. `criteria_section` restores what the critic loses — the same shape
    `intake._acceptance_criteria` parses out of a markdown spec, pinned by
    parsing this function's own output with it."""
    from saffron import intake
    from saffron.intake import Criterion

    acceptance = [
        Criterion(claim="the box ticks", witness="tests/test_criteria.py::test_a"),
        Criterion(
            claim="nothing broke",
            witness="tests/test_intake.py::test_b",
            preserves=True,
        ),
    ]
    section = context.criteria_section(acceptance)
    assert intake._acceptance_criteria(section) == ["the box ticks", "nothing broke"]
    # Claims only — the witness name and the naming instruction are
    # `witnesses_block`'s remit, aimed at the implementer, not the critic.
    assert "tests/test_criteria.py::test_a" not in section


def test_criteria_section_is_empty_for_no_acceptance():
    assert context.criteria_section([]) == ""


def _assembled_implement_prompt() -> str:
    """The IMPLEMENT system prompt as `session.py` assembles it (DESIGN.md §5.3).

    The real `CONTEXT.md` through the real template, because the defect this
    guards was invisible in either half alone: the template offers the scope
    proposal, the vocabulary said proposing was DIAGNOSE's job, and only the
    assembled string carries both.
    """
    root = Path(__file__).parent.parent
    return context.build_system_prompt(
        "IMPLEMENT",
        (root / "CONTEXT.md").read_text(),
        template=(root / "saffron/agents/prompts/implement.md").read_text(),
        spec="(the task body)",
        constraints=context.constraints_block(["src/**"], [], []),
        witnesses="",
        standing_instructions="",
        test_paths=context.declared_test_paths([]),
    )


def test_claude_md_reaches_the_implement_prompt_verbatim():
    root = Path(__file__).parent.parent
    rules = "- Never collapse `error` into `fail`.\n- A literal {vocabulary} stays literal.\n"
    prompt = context.build_system_prompt(
        "IMPLEMENT",
        (root / "CONTEXT.md").read_text(),
        template=(root / "saffron/agents/prompts/implement.md").read_text(),
        spec="(the task body)",
        constraints="",
        witnesses="",
        standing_instructions=context.standing_instructions(rules),
        test_paths=context.declared_test_paths([]),
    )
    assert "## This repository's standing instructions" in prompt
    assert "- Never collapse `error` into `fail`." in prompt
    assert "A literal {vocabulary} stays literal." in prompt


@pytest.mark.parametrize("absent", [None, "", "  \n\n"])
def test_a_repo_with_no_claude_md_gets_no_standing_instructions_heading(absent):
    assert context.standing_instructions(absent) == ""


def _definition(prompt: str, term: str) -> str:
    """One term's paragraph, delimited the way the model reads it."""
    marker = f"**{term}**"
    start = prompt.find(marker)
    assert start != -1, f"{marker} is not in the assembled prompt at all"
    return prompt[start:].split("\n\n", 1)[0]


def test_the_implement_prompt_offers_the_scope_proposal_door():
    """The premise of the test below: without the door there is no contradiction."""
    assert "scope_proposal" in _assembled_implement_prompt()


def test_the_implement_prompt_never_calls_scope_proposal_diagnose_only():
    """The defect is what reaches the model, so that is what this reads.

    The same prompt offered any IMPLEMENT attempt the scope-proposal door and
    told it, in §3's `Touches` entry, that proposing is DIAGNOSE's job on bug
    specs. The stale half wins that argument by being the specific one.
    """
    touches = _definition(_assembled_implement_prompt(), "Touches")
    assert "propose" in touches.lower(), "the entry no longer describes proposal"
    assert "IMPLEMENT" in touches, (
        "the IMPLEMENT prompt names DIAGNOSE as the only proposer of `touches` "
        f"while offering the implementer the same door: {touches!r}"
    )
    # Naming IMPLEMENT is not enough on its own: "IMPLEMENT never proposes
    # scope" satisfies the assertion above and reinstates the defect.
    assert "on bug specs" not in touches, (
        "the plural confines proposal to a spec type again, which is the "
        f"restriction this test exists to keep out of the prompt: {touches!r}"
    )


def _bullet(prompt: str, field: str) -> str:
    """One plan-field bullet. Starts where the stripped line names the field
    after a bullet dash, and ends before the next bullet or blank line."""
    lines = prompt.splitlines()
    start = next(
        i for i, line in enumerate(lines) if line.strip().startswith(f"- `{field}`")
    )
    end = start + 1
    while (
        end < len(lines)
        and lines[end].strip()
        and not lines[end].strip().startswith("- ")
    ):
        end += 1
    return "\n".join(lines[start:end])


def _field_sentences(prompt: str, field: str) -> list[str]:
    """The bullet's lines, joined, lower-cased, with the field's own
    backticked name removed, split into sentences after each full stop."""
    joined = " ".join(line.strip() for line in _bullet(prompt, field).splitlines())
    text = joined.lower().replace(f"`{field}`", "")
    return [s.strip() for s in text.split(".") if s.strip()]


def test_the_authors_estimate_is_named_against_the_plans_lines_outside_test_paths():
    """SA-0333 AC5: an author measures with `size`, which leaves the test
    paths out. So the section compares the figure with the plan's lines
    outside them, never with the whole `estimated_lines`."""
    text = context.estimate_section(120)
    assert "120" in text
    assert "outside" in text and "test paths" in text
    assert "estimated_test_lines" in text
    assert "estimated_lines" in text.replace("estimated_test_lines", "")
    assert "same unit" not in text


def test_the_plan_field_says_estimated_lines_counts_lines_not_tokens():
    """`SA-0169` priced a spec's own token count as lines and paid for it four
    times over (b-efdf1f). The bullet must name the unit and the rate."""
    from saffron.gates.core.size import _TOKENS_PER_LINE

    rate = str(_TOKENS_PER_LINE)
    sentences = _field_sentences(_assembled_implement_prompt(), "estimated_lines")

    first = sentences[0]
    assert re.search(r"changed\s+line", first) or (
        "added" in first and "removed" in first
    )
    assert "line" in first
    assert "token" not in first

    assert any(
        "`size`" in s
        and re.search(rf"\b{rate}\b", s)
        and "token" in s
        and "line" in s
        and s.find("token") < s.find("line")
        for s in sentences
    )

    assert any(
        "divid" in s and "token" in s and re.search(rf"\b{rate}\b.*\bline", s)
        for s in sentences
    )

    # A token only in the rate, the division, or a "never" sentence, so no
    # later sentence can tell the plan to count in tokens.
    assert any(re.search(r"\bnever\b.*\btoken", s) for s in sentences)
    for s in sentences:
        if "token" in s:
            assert (
                "`size`" in s or "divid" in s or re.search(r"\bnever\b.*\btoken", s)
            ), s

    reject_sentences = [s for s in sentences if "reject" in s]
    assert reject_sentences
    for s in reject_sentences:
        blocks = re.search(r"`size`\s*(?:does\s+)?not\s+block", s)
        only_path = re.search(r"reject.*\bonly\b.*`size`.*\bblock", s) and not blocks
        not_path = re.search(r"\bnot\s+(?:be\s+)?reject", s) and blocks
        assert only_path or not_path, s


def test_the_implement_prompt_leaves_running_wrong_versions_to_the_host():
    """Step 3 tells the implementer the host runs the gates. SA-0123's notes
    also asked the cell to run wrong versions of the change in its own turn.
    The wall bound cut that turn (item b-2dea1c). Outside the vocabulary and
    the spec body, the prompt must name the `witness` gate's mutants,
    REVIEW's further wrong versions, and the host. Whether it forbids the
    runs is REVIEW's to read. Held for a spec declaring no
    acceptance criteria and for one declaring a witnessed criterion."""
    from saffron.intake import Criterion

    root = Path(__file__).parent.parent
    template = (root / "saffron/agents/prompts/implement.md").read_text()
    spec_body = "(the task body)"
    vocabulary = context.sections_for("IMPLEMENT", REAL_CONTEXT_MD)

    witness_blocks = [
        context.witnesses_block([]),
        context.witnesses_block(
            [
                Criterion(
                    claim="the box ticks",
                    witness="tests/test_criteria.py::test_a",
                )
            ]
        ),
    ]
    for witnesses in witness_blocks:
        prompt = context.build_system_prompt(
            "IMPLEMENT",
            REAL_CONTEXT_MD,
            template=template,
            spec=spec_body,
            constraints=context.constraints_block(["src/**"], [], []),
            witnesses=witnesses,
            standing_instructions="",
            test_paths=context.declared_test_paths([]),
        )
        remainder = prompt.replace(vocabulary, "").replace(spec_body, "")
        paragraphs = remainder.split("\n\n")
        assert any(
            "mutant" in p and "`witness`" in p and "REVIEW" in p and "host" in p
            for p in paragraphs
        ), remainder


_PROMPTS = context.PROMPTS_DIR


@pytest.mark.parametrize(
    ("source", "field", "table"),
    [
        ("review-correctness.md", "claim", "findings"),
        ("review-contract.md", "claim", "findings"),
        ("review-adequacy.md", "claim", "findings"),
        ("review-conventions.md", "claim", "findings"),
        ("rebut-verdict.md", "reason", "disagreements"),
        ("turns/rebut-extract.md", "argument", "disagreements"),
    ],
)
def test_prose_bound_for_the_pr_body_is_asked_for_in_plain_language(
    source, field, table
):
    """Each of these fields is a cell of a table in the PR body.

    `pr_body.py` prints `claim` in `### Findings` and prints `reason` and
    `argument` in `### Disagreements`, so the table a prompt names is a fact
    about the report and not a turn of phrase.
    """
    flat = " ".join((_PROMPTS / source).read_text().split())
    assert f"A person reads your `{field}`" in flat or (
        f"A person reads each `{field}`" in flat
    )
    assert f"the pull request's {table} table" in flat
    assert "plain, specific language and state each fact once" in flat
    # A recipe, not a prohibition list: a trailing "no X, no Y" measurably
    # produces more of what it bans, so the ban must not come back (item 162).
    assert "no analogies" not in flat


# Every turn prompt, and the constant that loads it. A name here and no file on
# disk is a prompt nothing can serve; a file here and no name is dead prose.
TURN_PROMPTS = {
    "plan": implement.PLAN_PROMPT,
    "implement": implement.IMPLEMENT_PROMPT,
    "salvage": implement.SALVAGE_PROMPT,
    "review": review.REVIEW_PROMPT,
    "rebut": rebut.REBUT_PROMPT,
    "rebut-concerns": rebut.CONCERNS_PROMPT,
    "rebut-extract": rebut.EXTRACT_PROMPT,
    "verdict": rebut.VERDICT_TURN_PROMPT,
    "notes": artifacts.NOTES_PROMPT,
    "extraction": artifacts.EXTRACTION_PROMPT,
    "criterion-probe": review.CRITERION_PROBE_PROMPT,
    "wrong-version": review.WRONG_VERSION_PROMPT,
    "spec-review-extract": spec_review.SPEC_REVIEW_EXTRACT_PROMPT,
    "spec-writer-extract": spec_review.SPEC_WRITER_EXTRACT_PROMPT,
    "spec-writer-send-back": spec_review.SPEC_WRITER_SEND_BACK_PROMPT,
    "spec-review-mutants": mutants._PROMPT,
}


def test_every_turn_prompt_file_is_loaded_by_something():
    """A file nothing loads is prose the gate counts and no cell ever reads."""
    assert {path.stem for path in context.TURNS_DIR.glob("*.md")} == set(TURN_PROMPTS)


# Ids by name: an id made of the prompt's text renames the case whenever the
# prompt changes, and `census` reads that as a removed test.
@pytest.mark.parametrize(
    ("name", "constant"), sorted(TURN_PROMPTS.items()), ids=sorted(TURN_PROMPTS)
)
def test_a_turn_prompt_constant_is_its_file(name, constant):
    assert constant == context.turn_prompt(name)


@pytest.mark.parametrize("name", sorted(TURN_PROMPTS))
def test_a_loaded_turn_prompt_keeps_no_unfilled_slot(name):
    """`{extraction}` is filled at load. `rebut` carries two runtime slots,
    and `rebut-concerns` carries the one it is filled with."""
    rendered = context.turn_prompt(name)
    expected: list[str] = []
    if name == "rebut":
        expected = ["{blockers}", "{concerns}"]
    elif name == "rebut-concerns":
        expected = ["{concerns}"]
    elif name == "spec-review-mutants":
        expected = ["{witness}", "{witness}", "{count}", "{witness}"]
    assert re.findall(r"\{[a-z_]+\}", rendered) == expected


@pytest.mark.parametrize("name", ["plan", "review", "notes"])
def test_a_prompt_declaring_the_slot_gets_the_extraction_rules(name):
    assert context.turn_prompt("extraction") in context.turn_prompt(name)


def test_rebuts_prompts_ask_for_no_output_block():
    """REBUT's two structured turns get their schema from `output_format`.
    Neither prompt sends them chasing an `<output>` block or the shared
    rules built for a text turn."""
    verdict_system = (context.PROMPTS_DIR / "rebut-verdict.md").read_text()
    for text in (rebut.EXTRACT_PROMPT, rebut.VERDICT_TURN_PROMPT, verdict_system):
        assert "<output>" not in text
        assert "output block" not in text.lower()
        assert artifacts.EXTRACTION_PROMPT not in text
    lines = rebut.EXTRACT_PROMPT.splitlines()
    assert "Do not change files." in lines
    assert "Do not run commands." in lines


def test_the_rebuttal_prompt_still_formats_its_blockers():
    """Filling `{extraction}` with `str.format` would consume this slot too."""
    filled = rebut.REBUT_PROMPT.format(
        blockers="1. [lens] a.py:1 — a claim", concerns=""
    )
    assert "1. [lens] a.py:1 — a claim" in filled
    assert "{blockers}" not in filled
    assert "{concerns}" not in filled


def test_the_prompt_sha_covers_every_prompt_file(tmp_path, monkeypatch):
    """The digest is over the tree as authored, so editing any prompt moves it."""
    tree = tmp_path / "prompts"
    (tree / "turns").mkdir(parents=True)
    (tree / "implement.md").write_text("system\n")
    (tree / "turns" / "plan.md").write_text("turn\n")
    monkeypatch.setattr(context, "PROMPTS_DIR", tree)

    before = context.prompt_sha()
    assert len(before) == 64

    (tree / "turns" / "plan.md").write_text("turn, edited\n")
    assert context.prompt_sha() != before


def test_the_prompt_sha_is_stable_across_calls():
    assert context.prompt_sha() == context.prompt_sha()


def test_the_prompt_sha_ignores_a_file_that_is_not_a_prompt(tmp_path, monkeypatch):
    tree = tmp_path / "prompts"
    tree.mkdir(parents=True)
    (tree / "implement.md").write_text("system\n")
    monkeypatch.setattr(context, "PROMPTS_DIR", tree)

    before = context.prompt_sha()
    (tree / "notes.txt").write_text("not a prompt\n")
    assert context.prompt_sha() == before
