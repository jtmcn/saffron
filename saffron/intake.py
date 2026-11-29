"""Spec discovery, parse and validation (DESIGN.md §3.2).

A spec is the input; a task is the execution. This module only knows about the
former.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)

SpecType = Literal["feature", "bug", "refactor", "test", "docs", "chore"]
RiskTier = Literal["standard", "elevated"]

# The one name for the directory the operator moves a retired spec to (b-e447ea).
RETIRED_DIRNAME = "done"

_FRONTMATTER = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?(.*)\Z", re.DOTALL)
# A criterion is its marker line plus the *indented, non-marker* lines that
# follow it. A blank line or a column-0 line ends it: `_CRITERIA_SECTION` stops
# only at `##`, so an `###` subsection would otherwise be absorbed into the last
# criterion (measured: SA-0001's ran to 758 chars, 640 of them a table). The
# lookahead keeps an indented or nested checklist from collapsing into one
# criterion, and `[ \t]*` after the `]` keeps a text-less `- [ ]` from swallowing
# the next marker. Whitespace inside the span is collapsed by the caller.
# ponytail: "indented" is the whole rule, so an indented fenced block is
# absorbed and an unindented lazy continuation is still dropped.
_CRITERION = re.compile(
    r"^[ \t]*-\s*\[[ xX]\][ \t]*(.+(?:\n[ \t]+(?!-\s*\[[ xX]\])\S.*)*)", re.MULTILINE
)
_CRITERIA_SECTION = re.compile(
    r"^##\s*Acceptance criteria\s*$(.*?)(?=^##\s|\Z)",
    re.MULTILINE | re.DOTALL | re.IGNORECASE,
)
_NOTES_SECTION = re.compile(
    r"^##\s*Notes for the agent\s*$(.*?)(?=^##\s|\Z)",
    re.MULTILINE | re.DOTALL | re.IGNORECASE,
)

# What vulture reports, as `.saffron/gates/dead.py` keys it; that script reads this field itself.
PENDING_SYMBOL = r"^[^\s:]+::[A-Za-z_][A-Za-z0-9_]*$"

# Versioned per module (DESIGN.md §3.2). Only 1 exists today.
SCHEMA_VERSIONS: tuple[int, ...] = (1,)

# A heuristic, not a rule (backlog item b-c12d39): a listed word can describe
# a precondition, and a negation can be spelled without one.
NEGATION_WORDS: tuple[str, ...] = (
    "no",
    "not",
    "never",
    "nothing",
    "none",
    "neither",
    "nor",
    "without",
    "cannot",
)
_NEGATION_PATTERN = re.compile(
    r"\b(" + "|".join(NEGATION_WORDS) + r")\b", re.IGNORECASE
)

# Backlog item b-ef8543: the lead a spec's notes hold before a bare list of
# wrong implementations, checked against each criterion's own declaration.
WRONG_VERSION_LEAD = re.compile(
    r"\bthese(?:\s+\S+){0,2}\s+fail\s+(?:it|them)\b|\beach of these failed\b",
    re.IGNORECASE,
)


class SpecError(ValueError):
    """A spec that cannot be trusted to describe what it asks for, or a scan
    directory that cannot be read as one."""


class DisclosedMutantError(SpecError):
    """A spec that reads cleanly but gives its own mutant away (item 82).

    Carries the parsed spec, which the plain `SpecError` cannot: the
    frontmatter validated and the id is trustworthy, so this refusal is about
    admitting the spec as a *candidate*, not about being unable to read it.
    `scheduler._retired_ids` needs exactly that distinction — a spec refused
    here and then retired to `done/` still credits its dependents, where a file
    that does not parse declares no id to credit.
    """

    def __init__(self, message: str, spec: Spec) -> None:
        super().__init__(message)
        self.spec = spec


class InlineMutantError(SpecError):
    """A queued spec declares `mutant:` inline (item 80). A mutant now lives
    on `refs/saffron/mutants`, never in the spec. Carries the parsed spec,
    like `DisclosedMutantError`, for the same credit `_retired_ids` needs."""

    def __init__(self, message: str, spec: Spec) -> None:
        super().__init__(message)
        self.spec = spec


def _is_canonical_path(path: str) -> bool:
    """Whether `path` is repo-relative: `/`-split segments all non-empty and
    none `.` or `..`. False for an absolute path, a trailing `/`, and a `//`."""
    segments = path.split("/")
    return not any(segment == "" or segment in (".", "..") for segment in segments)


class Mutant(BaseModel):
    """The smallest edit that would falsify the claim beside it (§5.4.1).

    Not a unified diff: a diff carries line numbers, and a mutant naming line
    51 stops meaning anything the moment the implementation shifts by a line.
    Exact text is stable under everything except a rewrite of the construct
    itself, and a rewrite of the construct is a change the claim should
    notice.

    Only "empty" is judged here. A `find` that matches more than once, or not
    at all, can only be judged against a tree, and `saffron/cell/worktree.py`
    is where that half lives — this module never reads the repo it describes.
    """

    model_config = ConfigDict(extra="forbid")

    file: str
    find: str
    replace: str = ""
    case: str | None = Field(default=None, exclude_if=lambda value: value is None)
    """One sentence naming the case `claim` leaves untested (§5.4.1).

    Excluded from a dump while `None`, so an older `Mutant` round-trips
    unchanged."""

    @field_validator("file")
    @classmethod
    def _file_is_named(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("mutant names no file")
        return value

    @field_validator("find")
    @classmethod
    def _find_is_not_empty(cls, value: str) -> str:
        # An empty `find` matches at every position in the file, so it is not
        # a weak mutant but an unrunnable one — refused here rather than
        # discovered at gate time.
        if not value:
            raise ValueError("mutant find text is empty")
        return value

    @field_validator("case")
    @classmethod
    def _case_is_not_blank(cls, value: str | None) -> str | None:
        # `None` passes through untouched, never stripped: this is the check
        # itself, not a normalizer, so a declared case keeps its own spacing.
        if value is None:
            return value
        if not value.strip():
            raise ValueError("mutant case is blank")
        return value


class CoveredMember(BaseModel):
    """One case a claim's `covers` set lists, and what drives it (b-c12d39).

    `driven_by` names its own criterion's witness or one of its
    `wrong_versions`. Load does not check this. `coverage_problems` flags any
    other name.
    """

    model_config = ConfigDict(extra="forbid")

    member: str
    driven_by: str | None = None


class CoveredSet(BaseModel):
    """One named group of `CoveredMember` entries a claim covers (b-c12d39)."""

    model_config = ConfigDict(extra="forbid")

    set: str
    members: list[CoveredMember]


class Criterion(BaseModel):
    """One acceptance criterion and the witness the host checks it by.

    `witness` is a test node id, opaque here as everywhere else: intake never
    splits it and the gate never parses it (§5.4).
    """

    model_config = ConfigDict(extra="forbid")

    claim: str
    """The prose the PR body renders. Where `acceptance:` is declared it *is*
    the acceptance criteria, and the markdown section is omitted."""
    witness: str
    preserves: bool = False
    """The criterion claims the change did *not* break this, so its witness is
    checked the opposite way — green at both sides. A new test can never
    preserve: it did not pass at base."""
    mutant: Mutant | None = None
    """The edit that would falsify `claim` (§5.4.1). A mutant lives on
    `refs/saffron/mutants`, and `saffron.mutants.attach_mutants` sets it.
    `parse_spec` keeps an inline one, and `refuse_inline_mutants` refuses it."""
    subject: str | None = None
    """The path a claim is about, when `mutant.file` is not that code
    (backlog item b-000d04). `None` by default, and every criterion
    predating this field must parse exactly as it did before it existed."""
    wrong_versions: list[str] = Field(default_factory=list)
    """Plausible wrong implementations of this criterion, in the author's own
    words (backlog item b-7e69d0). Absent by default, and an omitted field
    must parse exactly as it did before this field existed."""
    covers: list[CoveredSet] = Field(default_factory=list)
    """The sets this claim's witness, or one of its `wrong_versions`, is
    meant to drive (backlog item b-c12d39). Absent by default, and an
    omitted field must parse exactly as it did before this field existed."""
    positive_case: str | None = None
    """One sentence naming the case where the claimed effect does happen,
    through the same instrument as a negative clause (backlog item
    b-c12d39). `None` by default."""

    @field_validator("wrong_versions")
    @classmethod
    def _wrong_versions_are_declared_meaningfully(cls, value: list[str]) -> list[str]:
        """Runs only when the spec sets this key. Pydantic skips a field
        validator on a default, so an omitted list needs no rule here. An
        explicit empty or duplicate one is refused where it costs nothing.

        Returned as declared, never sorted. The author's own order is the
        order shown to the implementer and to the wrong-version session."""
        if not value:
            raise ValueError("wrong_versions is declared but empty")
        seen: set[str] = set()
        for version in value:
            if not version.strip():
                raise ValueError(f"wrong_versions entry {version!r} is blank")
            if version in seen:
                raise ValueError(f"wrong_versions entry {version!r} is declared twice")
            seen.add(version)
        return value

    @field_validator("covers")
    @classmethod
    def _covers_sets_and_members_are_well_formed(
        cls, value: list[CoveredSet]
    ) -> list[CoveredSet]:
        """Runs only when the spec sets this key, as `wrong_versions` does.

        A set name is refused blank, and refused where this criterion
        declares it twice, checked across the whole list rather than only
        between neighbours. A member text is refused blank the same way.
        It is also refused where its own set declares it twice. The same
        text in two different sets is left alone. Sets and members are
        returned in declared order, never sorted.
        """
        if not value:
            raise ValueError("covers is declared but empty")
        seen_sets: set[str] = set()
        for covered_set in value:
            if not covered_set.set.strip():
                raise ValueError("covers set name is blank")
            if covered_set.set in seen_sets:
                raise ValueError(f"covers set {covered_set.set!r} is declared twice")
            seen_sets.add(covered_set.set)
            if not covered_set.members:
                raise ValueError(f"covers set {covered_set.set!r} has no members")
            seen_members: set[str] = set()
            for member in covered_set.members:
                if not member.member.strip():
                    raise ValueError(
                        f"covers set {covered_set.set!r} has a blank member"
                    )
                if member.member in seen_members:
                    raise ValueError(
                        f"covers set {covered_set.set!r} member "
                        f"{member.member!r} is declared twice"
                    )
                seen_members.add(member.member)
        return value

    @field_validator("positive_case")
    @classmethod
    def _positive_case_is_not_blank(cls, value: str | None) -> str | None:
        """Runs only when the spec sets this key. `None` passes through
        untouched, as `Mutant._case_is_not_blank` does for `case`."""
        if value is None:
            return value
        if not value.strip():
            raise ValueError("positive_case is blank")
        return value

    @model_validator(mode="after")
    def _subject_is_a_canonical_path(self) -> Criterion:
        """Only a canonical path reaches `revert_gate`'s comparison cleanly.
        A `subject` needs a mutant too, checked once the ref fills it in."""
        if self.subject is None:
            return self
        if not _is_canonical_path(self.subject):
            raise ValueError(
                f"subject {self.subject!r} has a path that is not canonical"
            )
        return self


class History(BaseModel):
    """A spec's declared `history` command, which a History run executes
    (`DESIGN.md` §3.2, backlog item b-a8270f). `SA-0272` runs it in a gate-only
    cell over a read-only snapshot. This module only parses the
    declaration.
    """

    # Strict, since a lax `bool` reads `1` and "yes" as true (the witness pins both).
    model_config = ConfigDict(extra="forbid", strict=True)

    command: str
    batches: bool = False

    @field_validator("command")
    @classmethod
    def _command_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("history command is blank")
        return value


class Spec(BaseModel):
    """The unit of work a cell runs, validated from a spec file's frontmatter."""

    model_config = ConfigDict(extra="forbid")

    # Absent or 1 reads as the integer 1. Any other value is refused below.
    schema_version: int = 1
    # Reaches a filesystem path (out_dir / spec.id) and an href in the index,
    # so it is constrained to the shape CONTEXT.md §10 states.
    id: str = Field(pattern=r"^[A-Za-z0-9]+-[0-9]+$")
    title: str
    type: SpecType
    priority: int = 3
    depends_on: list[str] = Field(default_factory=list)
    # A path or `path:name` a parent already built. `run_task` checks this
    # against the tree base before any cell starts.
    consumes: list[str] = Field(default_factory=list)
    # A path or `path:name` this spec deletes (backlog item b-e773d9). Needs
    # no `depends_on`, since a spec can remove a name nothing here built.
    removes: list[str] = Field(default_factory=list)
    # An old collected test name mapped to its new one, both opaque strings
    # (`DESIGN.md` §5.4, `SA-0387`).
    renames: dict[str, str] = Field(default_factory=dict)
    # Spec ids that must sit in `done/` at this spec's base before its cell
    # runs (backlog item b-e7898b). `scheduler.retired_first_refusal` reads it.
    retired_first: list[str] = Field(default_factory=list)
    envelope: list[str] = Field(default_factory=list)
    touches: list[str] = Field(default_factory=list)
    forbidden: list[str] = Field(default_factory=list)
    # Dead symbols this spec will bring into use; the `dead` gate defers them while it is open.
    pending_symbols: list[Annotated[str, StringConstraints(pattern=PENDING_SYMBOL)]] = (
        Field(default_factory=list)
    )
    # The three ceilings, and this is now where their defaults live: `cli`
    # discards nothing and `CellSpec`'s copies are only reached by tests.
    # 12.0, not the 10.0 that stood here — nothing read this field until now,
    # while `--budget`'s argparse default of 12.0 governed every run, and
    # §3.2's worked example says 12. A silent 17% cut is not a refactor.
    # `gt=0` because these are read now: `max_attempts: 0` reaches
    # `repair_loop`, skips `range(1, 1)` entirely and raises the unreachable
    # assertion — a spec typo surfacing as an infrastructure abort.
    budget_usd: float = Field(default=12.0, gt=0)
    max_attempts: int = Field(default=4, gt=0)
    # The one that has actually stopped a task: SA-0005 died at turn 61 with
    # 56% of its budget unspent, against a hardcoded 60 no spec could raise.
    max_turns: int = Field(default=60, gt=0)
    # Changed lines, as the author estimates them. Strict, since a lax `int`
    # read `true` as 1 (measured 2026-09-22).
    estimated_lines: int | None = Field(default=None, gt=0, strict=True)
    # True when a prototype's diff was measured, so no hand overrun applies (b-b0a187).
    estimate_measured: bool = Field(default=False, strict=True)
    # `declared_risk` below is where "no tier was declared" is readable.
    # This field and its default stay as every existing reader expects them.
    risk: RiskTier = "standard"
    # The command a History run executes (`DESIGN.md` §3.2).
    # `None` where the spec declares none.
    history: History | None = None

    body: str = ""
    acceptance_criteria: list[str] = Field(default_factory=list)
    acceptance: list[Criterion] = Field(default_factory=list)

    @property
    def spec_type(self) -> SpecType:
        """`type` under the name `CellSpec` and the gate suite read it by."""
        return self.type

    @property
    def spec_id(self) -> str:
        """`id` under the name `CellSpec` and the gate suite read it by."""
        return self.id

    @property
    def declared_risk(self) -> RiskTier | None:
        """The tier the frontmatter set, as opposed to `risk`'s defaulted
        value. `None` where the spec declared no tier at all. A fact filed
        from this can tell a declared `standard` from no declaration
        (item 170)."""
        return self.risk if "risk" in self.model_fields_set else None

    @field_validator("consumes", "removes")
    @classmethod
    def _consumes_and_removes_entries_are_well_formed(
        cls, value: list[str], info: ValidationInfo
    ) -> list[str]:
        """Refuse a shape the reader would either choke on or false-pass, one
        rule for both fields: `info.field_name` names the one that differs.

        Split at the first colon. An empty entry, an empty path or an empty
        name is refused, and so is a path that is not canonical: repo-relative,
        with `/`-split segments all non-empty and none `.` or `..`, no
        trailing `/`, and no `//`. A segment that only starts or ends with a
        dot, like `.github` or `pkg/v1./mod.py`, stays untouched.
        """
        field = info.field_name
        for entry in value:
            if not entry:
                raise ValueError(f"{field} entry {entry!r} is empty")
            path, sep, name = entry.partition(":")
            if not path:
                raise ValueError(f"{field} entry {entry!r} has an empty path")
            if sep and not name:
                raise ValueError(f"{field} entry {entry!r} has an empty name")
            if not _is_canonical_path(path):
                raise ValueError(
                    f"{field} entry {entry!r} has a path that is not canonical"
                )
        return value

    @field_validator("renames")
    @classmethod
    def _renames_names_are_not_blank_and_new_names_are_unique(
        cls, value: dict[str, str]
    ) -> dict[str, str]:
        """Refuse a blank name on either side of a pair, and a new name two
        old names share. Declared order survives, since the mapping itself
        is never sorted."""
        seen: set[str] = set()
        for old, new in value.items():
            if not old.strip():
                raise ValueError(f"renames entry {old!r} has a blank old name")
            if not new.strip():
                raise ValueError(f"renames entry {old!r} has a blank new name")
            if new in seen:
                raise ValueError(f"renames new name {new!r} is shared by two pairs")
            seen.add(new)
        return value

    @model_validator(mode="before")
    @classmethod
    def _schema_version_is_supported(cls, data: object) -> object:
        """Refuse an unsupported version, and a bool or float before pydantic coerces it."""
        if isinstance(data, dict) and "schema_version" in data:
            value = data["schema_version"]
            if type(value) is not int or value not in SCHEMA_VERSIONS:
                raise ValueError(
                    f"schema_version {value!r} is not supported; this engine "
                    f"reads: {sorted(SCHEMA_VERSIONS)}"
                )
        return data

    @model_validator(mode="after")
    def _consumes_needs_a_parent(self) -> Spec:
        """A `consumes` entry names something a parent built. A spec with no
        `depends_on` has no parent to consume from."""
        if self.consumes and not self.depends_on:
            raise ValueError(
                "spec declares `consumes` but no `depends_on` to consume from"
            )
        return self


def parse_spec(text: str) -> Spec:
    match = _FRONTMATTER.match(text)
    if match is None:
        raise SpecError("spec has no YAML frontmatter block")

    raw, body = match.group(1), match.group(2)
    try:
        fields = yaml.safe_load(raw) or {}
    except yaml.YAMLError as exc:
        raise SpecError(f"spec frontmatter is not valid YAML: {exc}") from exc
    if not isinstance(fields, dict):
        raise SpecError("spec frontmatter is not a mapping")

    # A null value for an omitted-but-present key (`touches:`) means "not
    # declared", which is the documented shape for a bug awaiting DIAGNOSE.
    fields = {k: v for k, v in fields.items() if v is not None}

    reserved = {"body": body, "acceptance_criteria": _acceptance_criteria(body)}
    for key in reserved:
        if key in fields:
            raise SpecError(f"spec frontmatter may not set reserved key {key!r}")

    # One list or the other. Both is two sets of criteria with nothing keeping
    # them in sync, and no way for `pr_body` to say which one it ticks.
    if fields.get("acceptance") and reserved["acceptance_criteria"]:
        raise SpecError(
            "spec declares both `acceptance:` and a `## Acceptance criteria` "
            "section; where `acceptance:` is declared it is the criteria"
        )

    # model_validate, not Spec(**fields): a non-string frontmatter key (`1:`,
    # or an unquoted `on:`) makes ** raise TypeError past this guard.
    try:
        spec = Spec.model_validate({**fields, **reserved})
    except ValidationError as exc:
        raise SpecError(f"spec frontmatter is invalid: {exc}") from exc

    refuse_disclosed_mutants(spec)
    return spec


def refuse_disclosed_mutants(spec: Spec) -> None:
    """Raise `DisclosedMutantError` where a criterion's mutant names text
    `spec` also puts in its own body, a claim, a wrong version, or a
    declared case."""
    # Item 82: a mutant the spec itself spells out is a mutant handed to the
    # implementer. The body *is* prompt text — `build_system_prompt` passes it
    # as the substituted `{spec}` value — and so is a claim, which
    # `context.witnesses_block` gives the implementer and `criteria_section`
    # gives the critic. A test written to kill a known edit is the theater
    # `witness` exists to refuse, and its verdict then measures the disclosure
    # rather than the tests. `SA-0063` did exactly this and no reviewer caught
    # it: both lenses that read the diff missed it.
    #
    # Refused at parse, where it costs nothing, and against *every* claim
    # rather than the criterion's own: `witnesses_block` hands the implementer
    # the whole list, so a sibling claim spelling out this mutant's text
    # discloses it just as completely.
    #
    # No length threshold. Whether one is needed has not been measured — this
    # corpus declares two mutants in 54 specs, so the check has fired on the
    # only two chances it has had, which is not evidence about how often it
    # would fire on an honest one. The reasoning for going without is that a
    # `find` has to match exactly once in its file, so a very short one is
    # already unusable; that argument thins as the text gets longer, and
    # backlog item 82 carries what to do if it starts biting.
    claims = [(c.witness, c.claim) for c in spec.acceptance]
    cases = [
        (c.witness, c.mutant.case)
        for c in spec.acceptance
        if c.mutant is not None and c.mutant.case is not None
    ]
    for criterion in spec.acceptance:
        if criterion.mutant is None:
            continue
        find = criterion.mutant.find
        where = "body" if find in spec.body else None
        if where is None:
            for witness, claim in claims:
                if find in claim:
                    where = (
                        "its own claim"
                        if witness == criterion.witness
                        else f"the claim for {witness}"
                    )
                    break
        # `witnesses_block` hands the implementer every wrong version too.
        if where is None:
            for holder in spec.acceptance:
                if any(find in version for version in holder.wrong_versions):
                    where = f"the wrong versions of {holder.witness}"
                    break
        # A survived-mutant message hands REPAIR a declared case too.
        if where is None:
            for witness, case in cases:
                if find in case:
                    where = (
                        "its own case"
                        if witness == criterion.witness
                        else f"the case for {witness}"
                    )
                    break
        if where is not None:
            raise DisclosedMutantError(
                f"{criterion.witness}'s mutant names text this spec also "
                f"puts in {where} ({find!r}); the "
                "implementer reads that, so the witness would be written "
                "to kill a known edit. Pin text the existing code already "
                "determines, or declare a witness and no mutant",
                spec,
            )


def refuse_inline_mutants(spec: Spec) -> None:
    """Raise `InlineMutantError` where any criterion of `spec` declares
    `mutant:` inline. A queued spec now reads its mutant from the ref."""
    for criterion in spec.acceptance:
        if criterion.mutant is not None:
            raise InlineMutantError(
                f"{criterion.witness} declares a mutant inline; a mutant "
                "now lives on refs/saffron/mutants, never in the spec",
                spec,
            )


def load_spec(path: Path) -> tuple[Spec, str]:
    """Parse a spec and return it with its `spec_sha`.

    The sha is over the file's bytes: edit a spec mid-batch and the task is
    invalidated rather than silently building the old thing (DESIGN.md §4.1).
    """
    try:
        raw = path.read_bytes()
        text = raw.decode()
    except (OSError, UnicodeDecodeError) as exc:
        raise SpecError(f"spec at {path} could not be read: {exc}") from exc
    return parse_spec(text), hashlib.sha256(raw).hexdigest()


def _acceptance_criteria(body: str) -> list[str]:
    section = _CRITERIA_SECTION.search(body)
    if section is None:
        return []
    # A wrapped criterion's continuation lines carry indentation and the
    # newline itself; neither belongs in the claim the PR body renders.
    return [" ".join(item.split()) for item in _CRITERION.findall(section.group(1))]


@dataclass(frozen=True)
class DiscoveredSpec:
    """One spec `discover_specs` could parse, with the sha it was found at."""

    path: Path
    spec: Spec
    spec_sha: str


@dataclass(frozen=True)
class DiscoveryFailure:
    """One path `discover_specs` could not parse, and why.

    A malformed spec is a refusal candidate downstream (`SA-0016`), never a
    reason for the scan itself to raise.
    """

    path: Path
    reason: str
    spec: Spec | None = None
    """Set when the file parsed and was refused on policy rather than shape —
    `DisclosedMutantError`, or an inline `mutant:` on a non-retired scan
    (`InlineMutantError`). The id is readable, which is the whole difference
    for `scheduler._retired_ids`."""


def discover_specs(
    directory: Path,
    *,
    # Skips `refuse_inline_mutants`, so a `done/` scan keeps a spec as it shipped (item 80).
    retired: bool = False,
) -> tuple[list[DiscoveredSpec], list[DiscoveryFailure]]:
    """Parse every spec in `directory`, letting no single file take down the scan.

    Takes a directory, never a repo: resolving `base_sha` and exporting
    `.saffron/specs/` from it is the caller's job, not this one's.

    Ordered by filename — never by `priority`, which the caller may also
    order by, and never by mtime, which is not stable across a checkout — so
    that a tie resolves the same way on every machine.

    `Path.glob` is silent for a missing path and for a path that exists but
    is not a directory, exactly as it is for a genuinely empty one — so
    without a check here, an export that produced nothing (a wrong base
    commit, a repo that never had the directory, a path assembled with the
    wrong join) reaches the scheduler indistinguishable from a repo with no
    specs. Only the third case is an ordinary night with no work in it; the
    first two are faults and are refused rather than answered.
    """
    if not directory.exists():
        raise SpecError(f"spec directory {directory} does not exist")
    if not directory.is_dir():
        raise SpecError(f"spec directory {directory} is not a directory")

    specs: list[DiscoveredSpec] = []
    failures: list[DiscoveryFailure] = []
    # Sort on the name, not the `Path`: `PurePath.__lt__` compares
    # `_parts_normcase` (3.14), which case-folds on the Windows flavour, not POSIX.
    for path in sorted(directory.glob("*.md"), key=lambda p: p.name):
        try:
            spec, spec_sha = load_spec(path)
            if not retired:
                refuse_inline_mutants(spec)
        except (DisclosedMutantError, InlineMutantError) as exc:
            failures.append(DiscoveryFailure(path=path, reason=str(exc), spec=exc.spec))
            continue
        except SpecError as exc:
            failures.append(DiscoveryFailure(path=path, reason=str(exc)))
            continue
        specs.append(DiscoveredSpec(path=path, spec=spec, spec_sha=spec_sha))
    return specs, failures


def coverage_problems(spec: Spec) -> list[str]:
    """Report each declared `covers` member with no trustworthy driver, and
    each negative claim with no declared `positive_case` (backlog item
    b-c12d39).

    This judges only the members a spec declares, and cannot know whether a
    declared set is complete. `NEGATION_WORDS` is a heuristic: a listed word
    can describe a precondition, and a negation can be spelled without one.
    No shape here is a load error, so this refuses nothing.
    """
    lines: list[str] = []
    for number, criterion in enumerate(spec.acceptance, start=1):
        drivers = {criterion.witness, *criterion.wrong_versions}
        for covered_set in criterion.covers:
            for member in covered_set.members:
                if member.driven_by is None:
                    lines.append(
                        f"criterion {number}: {covered_set.set!r} member "
                        f"{member.member!r} names no driver"
                    )
                elif member.driven_by not in drivers:
                    lines.append(
                        f"criterion {number}: {covered_set.set!r} member "
                        f"{member.member!r} names {member.driven_by!r}, which "
                        "is neither its witness nor one of its wrong versions"
                    )
        if criterion.positive_case is None:
            match = _NEGATION_PATTERN.search(criterion.claim)
            if match is not None:
                word = match.group(0).lower()
                lines.append(
                    f"criterion {number}: its claim says {word!r} and it "
                    "declares no positive_case"
                )
    return lines


def prose_wrong_version_lines(spec: Spec) -> list[str]:
    """Report one line per criterion of `spec.acceptance` with no declared
    `wrong_versions`, where the notes hold a lead (backlog item b-ef8543).

    Searches the `## Notes for the agent` section alone for the first match
    of `WRONG_VERSION_LEAD`. Its text is quoted with whitespace collapsed to
    one space, in the case the section writes it. No shape here is a load
    error, so this refuses nothing.
    """
    section = _NOTES_SECTION.search(spec.body)
    if section is None:
        return []
    match = WRONG_VERSION_LEAD.search(section.group(1))
    if match is None:
        return []
    lead = " ".join(match.group(0).split())
    lines: list[str] = []
    for number, criterion in enumerate(spec.acceptance, start=1):
        if criterion.wrong_versions:
            continue
        lines.append(
            f"{spec.id} criterion {number}: its notes say {lead!r} and it "
            "declares no wrong_versions"
        )
    return lines
