"""Turning a stack batch's qualified end-review findings into follow-up spec
candidates (ADR 7, backlog item b-792ab2, step 7).

`write_follow_ups` is the first caller of `qualify.qualify`. It walks one
stack's layers, asks the injected `qualify` for `FollowUpGroup`s, and turns
each affordable, validated group into a `Candidate` a caller can `mint`. A
draft that fails to parse goes back to the writer once, through
`send_back`. So does one the injected `cite` finds an unresolved citation
in, or one the injected `judge` fails against the finishing suite. Every
other group that cannot become a follow-up joins the caller-owned
`pooled` list instead: a reset time, a spent sub-cap, a stale probe, an
untrusted spec, or a `cite` or `judge` that raised. A finding an
unretired spec owns pools alone as well, under that owner's reason.
This module opens no cell and calls no model of its own. `write`,
`cite`, `judge` and `mint` are the caller's own adapters.

A draft that declares a `depends_on` entry has those lines cut from
its frontmatter before `_validate` reads it. Any paired `consumes`
lines are cut too. The cut holds only where the result still parses to
the draft's own spec with both keys emptied.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from saffron import end_review, intake, spec_review
from saffron.agents.artifacts import hash_artifact
from saffron.cell.worktree import DIFF_FLAGS, git_argv
from saffron.gates.core.scope import matches
from saffron.intake import RETIRED_DIRNAME
from saffron.ledger import Ledger
from saffron.phases import review
from saffron.qualify import FollowUpGroup, Qualification, Qualified, graded_fields
from saffron.repos.mirror import changed_files, file_at
from saffron.scheduler import Candidate

# The share of `--budget` a stack batch holds back for the spec writer session (ADR 7).
# `SA-0165` passes `--budget * WRITER_SHARE` in as `cap_usd`.
WRITER_SHARE = 0.25

_SPEC_ID = re.compile(r"^([A-Za-z0-9]+)-([0-9]+)$")
_SLUG_WORD = re.compile(r"[a-z0-9]+")
_DEPENDS_OR_CONSUMES = re.compile(r"^(?:depends_on|consumes):")


def _cut_depends_on_and_consumes(text: str) -> str:
    """`text` with each top-level `depends_on:` and `consumes:` key cut
    from its frontmatter.

    A key's lines are its own line, plus every following line that
    starts with whitespace or `- `. The cut for that key stops at the
    next top-level line, or the closing fence. Every other frontmatter
    line, and the whole body, stay exactly as `text` carries them.
    Returns `text` unchanged where it carries no frontmatter block, the
    same fence `intake.parse_spec` itself reads.
    """
    match = intake._FRONTMATTER.match(text)
    if match is None:
        return text
    kept: list[str] = []
    skipping = False
    for line in match.group(1).split("\n"):
        if _DEPENDS_OR_CONSUMES.match(line):
            skipping = True
            continue
        if skipping and (line.startswith((" ", "\t", "- "))):
            continue
        skipping = False
        kept.append(line)
    cut_raw = "\n".join(kept)
    return text[: match.start(1)] + cut_raw + text[match.end(1) :]


@dataclass(frozen=True)
class Pooled:
    """One qualified group, or the slice of one, that became no follow-up.

    `group` holds only the findings the reason names. The probe check and
    the ownership check each narrow a group before it pools one.
    """

    group: FollowUpGroup
    reason: str


def next_spec_id(
    origin_id: str,
    specs_dir: Path,
    ledger: Ledger | None,
    repo_id: int | None,
    *,
    tree: tuple[Path, str] | None = None,
) -> str:
    """One more than the highest number sharing `origin_id`'s prefix.

    Reads the live spec files, their `done/` retirees and this repo's own
    tasks. `tree`, a mirror and a commit such as the default branch's head,
    adds that commit's spec paths (b-cbb6e7). The result is zero-padded to
    `origin_id`'s own digit width, and a wider width stays. A `None`
    ledger or repo id skips the tasks.
    """
    match = _SPEC_ID.match(origin_id)
    if match is None:
        raise ValueError(f"{origin_id!r} is not a spec id")
    prefix, digits = match.group(1), match.group(2)
    file_id = re.compile(rf"^{re.escape(prefix)}-([0-9]+)")

    highest = 0
    for directory in (specs_dir, specs_dir / RETIRED_DIRNAME):
        if not directory.is_dir():
            continue
        for path in directory.glob("*.md"):
            found = file_id.match(path.name)
            if found is not None:
                highest = max(highest, int(found.group(1)))
    if tree is not None:
        listed = subprocess.run(
            git_argv("ls-tree", "-r", "--name-only", tree[1], "--", ".saffron/specs"),
            cwd=tree[0],
            capture_output=True,
            text=True,
            check=True,
        )
        for name in listed.stdout.splitlines():
            found = file_id.match(Path(name).name)
            if found is not None:
                highest = max(highest, int(found.group(1)))
    if ledger is not None and repo_id is not None:
        for row in ledger.tasks_by_repo(repo_id):
            found = file_id.match(row["spec_id"])
            if found is not None:
                highest = max(highest, int(found.group(1)))

    return f"{prefix}-{str(highest + 1).zfill(len(digits))}"


def _unretired_specs(
    specs_dir: Path, stack_spec_ids: set[str]
) -> list[tuple[str, list[str]]]:
    """Every id and `touches` list `intake.discover_specs` finds directly in
    `specs_dir`, with its default refusals, except an id `stack_spec_ids`
    names. Read once for the whole stack, never once a group."""
    discovered, _failures = intake.discover_specs(specs_dir)
    return [
        (entry.spec.id, entry.spec.touches)
        for entry in discovered
        if entry.spec.id not in stack_spec_ids
    ]


def _names_as_whole_word(claim: str, spec_id: str) -> bool:
    """Whether `claim` names `spec_id` with no id character on either side,
    so a longer id sharing `spec_id`'s own digits does not count."""
    pattern = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(spec_id)}(?![A-Za-z0-9_])")
    return pattern.search(claim) is not None


def _owning_spec(
    claim: str, file: str, unretired: Sequence[tuple[str, list[str]]]
) -> str | None:
    """The id of the first unretired spec `claim` names as a whole word whose
    own `touches` holds `file`, by `scope.matches`. `None` when none does.

    A glob entry counts, since it reads `touches` the same way the `scope`
    gate does. The order is `unretired`'s own, so a file two specs both claim
    resolves to whichever one `intake.discover_specs` found first.
    """
    for spec_id, touches in unretired:
        if _names_as_whole_word(claim, spec_id) and any(
            matches(file, touch) for touch in touches
        ):
            return spec_id
    return None


def _slug(title: str) -> str:
    words = _SLUG_WORD.findall(title.lower())
    return "-".join(words) if words else "follow-up"


def _diff(mirror: Path, base: str, head: str) -> str:
    """One range's patch, read from `mirror` under the same pins a cell's
    own diff carries, `DIFF_FLAGS` and `worktree.git_argv`.
    """
    completed = subprocess.run(
        git_argv("diff", *DIFF_FLAGS, f"{base}..{head}"),
        cwd=mirror,
        capture_output=True,
        text=True,
        check=True,
    )
    return completed.stdout


def _origin_task_id(ledger: Ledger, repo_id: int, task_key: str) -> int:
    for row in ledger.tasks_by_repo(repo_id):
        if ledger.record_key(row["task_id"]) == task_key:
            return int(row["task_id"])
    raise KeyError(task_key)


def _origin_file_text(specs_dir: Path, spec_id: str) -> str:
    """The spec file in `specs_dir` whose parsed id is `spec_id`.

    Never one matched by its name. A file can carry a different name
    than its frontmatter id.
    """
    discovered, _failures = intake.discover_specs(specs_dir, retired=True)
    for entry in discovered:
        if entry.spec.id == spec_id:
            return entry.path.read_text()
    raise ValueError(f"no spec file in {specs_dir} parses as {spec_id!r}")


def _probe_survives(mirror: Path, head: str, qualified: Qualified) -> bool:
    probe = qualified.finding.probe
    if probe is None:
        return True
    text = file_at(mirror, head, probe.file)
    return text is not None and text.count(probe.find) == 1


def _prompt(
    *,
    candidate_id: str,
    allowed: Sequence[str],
    budget: float,
    findings: Sequence[Qualified],
    origin_spec_id: str,
    origin_text: str,
    origin_diff: str,
    origin_base: str,
    origin_head: str,
    top_head: str,
    packaged_head: str | None,
) -> str:
    """`origin_base..origin_head` is the range the end review graded the
    origin layer at, and `origin_diff` is read over it.

    An in-cell REVIEW concern's line was recorded against the layer's
    *packaged* head instead. Each such line names `packaged_head`,
    computed by the caller only when a concern is present. An end-review
    finding's line names no head at all.
    """
    lines = [
        f"context: this session drafts a follow-up spec growing out of "
        f"{origin_spec_id}, the origin spec quoted in full below.",
        "Reply with the whole spec text; this session files no record of its own.",
        f"The findings below cite lines at the origin head {origin_head}. "
        f"The tree in front of you is the top of the stack, head "
        f"{top_head}.",
        f"id: {candidate_id}",
        f"budget_usd must not exceed {budget}.",
        "the declared type must be bug or feature, not any other spec type.",
        "allowed paths:",
        *(f"- {path}" for path in allowed),
        "findings:",
    ]
    for qualified in findings:
        finding = qualified.finding
        line = f"- {finding.file}:{finding.line}: {finding.claim}"
        if finding.lens in review.LENSES:
            line += f" (cites head {packaged_head})"
        if finding.probe is not None:
            line += (
                f" (probe {finding.probe.file} find={finding.probe.find!r} "
                f"replace={finding.probe.replace!r} "
                f"verdict={qualified.finding.probe_verdict})"
            )
        lines.append(line)
    lines.append(f"origin spec text ({origin_spec_id}):")
    lines.append(origin_text)
    lines.append(f"origin layer diff ({origin_base}..{origin_head}):")
    lines.append(origin_diff)
    return "\n".join(lines)


def _validate(
    candidate: intake.Spec,
    *,
    candidate_id: str,
    origin: intake.Spec,
    allowed: set[str],
) -> str | None:
    """`None` when `candidate` can become a follow-up. Otherwise the
    reason it cannot.
    """
    if candidate.id != candidate_id:
        return f"declared id {candidate.id!r}, not the assigned {candidate_id!r}"
    if candidate.type not in ("bug", "feature"):
        return f"declared type {candidate.type!r}, neither bug nor feature"
    if candidate.depends_on:
        return "declares a depends_on entry"
    if candidate.budget_usd > origin.budget_usd:
        return (
            f"budget_usd {candidate.budget_usd} exceeds the origin's "
            f"{origin.budget_usd}"
        )
    if not candidate.touches:
        return "declares no touches"
    for path in candidate.touches:
        if path not in allowed:
            return f"touches {path!r}, outside the allowed paths"
    # Item 80: a follow-up candidate is minted straight into `run_task`, which
    # refuses any inline mutant whatever edit it names.
    for criterion in candidate.acceptance:
        if criterion.mutant is not None:
            return f"{criterion.witness} declares a mutant inline"
    return None


def write_follow_ups(
    ledger: Ledger,
    stack: end_review.StackReview,
    *,
    batch_key: str,
    qualify: Callable[
        [Sequence[end_review.LayerReview], review.LensReview | None], Qualification
    ],
    write: Callable[[FollowUpGroup, str], spec_review.SpecWriterSession],
    judge: Callable[[str, str], Sequence[str]],
    mint: Callable[[Candidate], int],
    mirror: Path,
    specs_dir: Path,
    repo_id: int,
    test_paths: Sequence[str],
    cap_usd: float,
    emit: Callable[[str], None],
    pooled: list[Pooled],
    main_head: str | None = None,
    cite: Callable[[str], Sequence[str]] | None = None,
) -> list[Candidate]:
    """One stack's qualified findings, turned into follow-up candidates.

    Walks `stack.layers` top down through `qualify`'s own grouping. Each
    surviving group gets one `write` call, then one `cite` call and one
    `judge` call once it parses and validates. A parse failure, an
    unresolved citation or a red judgement goes back to the writer once,
    through `send_back`. A second failure, or a `cite` or `judge` that
    raises, pools the group instead. A green draft is minted. `write`,
    `cite`, `judge` and `mint` are the caller's own adapters. A head or
    range with none in `stack.fields` falls back to `end_review.layer_fields`."""
    qualification = qualify(stack.layers, stack.join)
    emit(f"{len(qualification.pool)} qualified findings joined no group")
    if not stack.layers:
        return []

    top = graded_fields(ledger, stack.fields, stack.layers[0].task_key)
    bottom = graded_fields(ledger, stack.fields, stack.layers[-1].task_key)
    stack_paths = [
        path
        for path in changed_files(mirror, bottom.diff_base, top.head)
        if any(matches(path, glob) for glob in test_paths)
    ]
    stack_spec_ids = {
        graded_fields(ledger, stack.fields, layer.task_key).spec_id
        for layer in stack.layers
    }
    unretired = _unretired_specs(specs_dir, stack_spec_ids)

    def _pool(group: FollowUpGroup, reason: str) -> None:
        pooled.append(Pooled(group=group, reason=reason))
        emit(f"pooled {group.task_key} {group.file}: {reason}")

    def _charge(task_id: int, session: spec_review.SpecWriterSession) -> None:
        attempt_id = ledger.open_attempt(task_id, phase=spec_review.WRITING_PHASE)
        ledger.close_attempt(
            attempt_id,
            session_id=session.session_id,
            model=session.model,
            subtype="error" if session.error is not None else "success",
            terminal_reason=None,
            num_turns=session.num_turns,
            cost_usd_est=session.cost_usd,
        )

    already_sent_back = False

    def send_back(reason: str) -> spec_review.SpecWriterSession | None:
        """Charge the refused `session`. Pool `group` with `reason`
        when `already_sent_back`, or the sub-cap cannot cover one
        more session. Otherwise resend `prompt` once, with `reason`
        and the refused draft appended, and return its session.
        """
        # Reads the loop's current names at call time, so B023 has no loop to flag.
        nonlocal already_sent_back
        _charge(origin_task_id, session)
        remainder = cap_usd - spent
        below_cap = remainder < spec_review.SPEC_WRITER_SESSION_USD
        if already_sent_back or below_cap:
            _pool(group, reason)
            return None
        already_sent_back = True
        emit(f"sending back {group.task_key} {group.file}: {reason}")
        resend_prompt = (
            f"{prompt}\n"
            "The reply above was refused. Fix it and resend "
            "the whole spec text.\n"
            f"{reason}\n"
            f"{draft_text}"
        )
        try:
            return write(group, resend_prompt)
        except Exception as exc:
            _pool(group, f"write raised {type(exc).__name__}: {exc}")
            return None

    spent = 0.0
    halt_reason: str | None = None
    candidates: list[Candidate] = []

    for group in qualification.groups:
        unowned: list[Qualified] = []
        for q in group.findings:
            owner = _owning_spec(q.finding.claim, q.finding.file, unretired)
            if owner is None:
                unowned.append(q)
                continue
            _pool(
                FollowUpGroup(task_key=group.task_key, file=group.file, findings=(q,)),
                f"{owner} owns this finding: its touches hold {q.finding.file}",
            )
        if not unowned:
            continue
        if len(unowned) != len(group.findings):
            group = FollowUpGroup(
                task_key=group.task_key, file=group.file, findings=tuple(unowned)
            )

        if halt_reason is not None:
            _pool(group, halt_reason)
            continue

        remainder = cap_usd - spent
        if remainder < spec_review.SPEC_WRITER_SESSION_USD:
            _pool(
                group, "the spec writer session's sub-cap cannot cover another session"
            )
            continue

        kept: list[Qualified] = []
        dropped: list[Qualified] = []
        for q in group.findings:
            (kept if _probe_survives(mirror, top.head, q) else dropped).append(q)
        if dropped:
            _pool(
                FollowUpGroup(
                    task_key=group.task_key, file=group.file, findings=tuple(dropped)
                ),
                "a named probe no longer matches exactly once at the top head",
            )
        if not kept:
            continue
        group = FollowUpGroup(
            task_key=group.task_key, file=group.file, findings=tuple(kept)
        )

        if not stack_paths:
            _pool(group, "no test path in test_paths changed across the stack")
            continue
        allowed = {group.file, *stack_paths}

        origin_task_id = _origin_task_id(ledger, repo_id, group.task_key)
        origin_fields = graded_fields(ledger, stack.fields, group.task_key)
        origin_row = ledger.spec_text(origin_task_id)
        origin_text = (
            origin_row["text"]
            if origin_row is not None
            else _origin_file_text(specs_dir, origin_fields.spec_id)
        )
        origin = intake.parse_spec(origin_text)

        packaged_head = (
            end_review.layer_fields(ledger, group.task_key).head
            if any(q.finding.lens in review.LENSES for q in group.findings)
            else None
        )

        candidate_id = next_spec_id(
            origin_fields.spec_id,
            specs_dir,
            ledger,
            repo_id,
            tree=(mirror, main_head) if main_head is not None else None,
        )
        prompt = _prompt(
            candidate_id=candidate_id,
            allowed=sorted(allowed),
            budget=origin.budget_usd,
            findings=group.findings,
            origin_spec_id=origin_fields.spec_id,
            origin_text=origin_text,
            origin_diff=_diff(mirror, origin_fields.diff_base, origin_fields.head),
            origin_base=origin_fields.diff_base,
            origin_head=origin_fields.head,
            top_head=top.head,
            packaged_head=packaged_head,
        )

        try:
            session = write(group, prompt)
        except Exception as exc:
            _pool(group, f"write raised {type(exc).__name__}: {exc}")
            continue

        already_sent_back = False

        while True:
            spent += session.cost_usd

            if session.resets_at is not None:
                halt_reason = "a spec writer session met the account's rate limit"
                _charge(origin_task_id, session)
                _pool(group, halt_reason)
                break
            if session.error is not None:
                _charge(origin_task_id, session)
                _pool(
                    group,
                    f"the spec writer session carried an error: {session.error}",
                )
                break

            draft_text = session.text
            try:
                candidate_spec = intake.parse_spec(draft_text)
            except intake.SpecError as exc:
                resent = send_back(f"follow-up text did not parse: {exc}")
                if resent is None:
                    break
                session = resent
                continue

            if candidate_spec.depends_on:
                cut_text = _cut_depends_on_and_consumes(draft_text)
                try:
                    cut_spec: intake.Spec | None = intake.parse_spec(cut_text)
                except intake.SpecError:
                    cut_spec = None
                if cut_spec is not None and cut_spec == candidate_spec.model_copy(
                    update={"depends_on": [], "consumes": []}
                ):
                    draft_text = cut_text
                    candidate_spec = cut_spec

            reason = _validate(
                candidate_spec,
                candidate_id=candidate_id,
                origin=origin,
                allowed=allowed,
            )
            if reason is not None:
                _charge(origin_task_id, session)
                _pool(group, reason)
                break

            path = f".saffron/specs/{candidate_id}-{_slug(candidate_spec.title)}.md"
            spec_sha = hash_artifact(draft_text)

            cite_lines: Sequence[str] = ()
            if cite is not None:
                try:
                    cite_lines = cite(draft_text)
                except Exception as exc:
                    _charge(origin_task_id, session)
                    halt_reason = f"cite raised {type(exc).__name__}: {exc}"
                    _pool(group, halt_reason)
                    break

            try:
                judged = judge(path, draft_text)
            except Exception as exc:
                _charge(origin_task_id, session)
                halt_reason = f"judge raised {type(exc).__name__}: {exc}"
                _pool(group, halt_reason)
                break
            if cite_lines or judged:
                reasons = []
                if cite_lines:
                    reasons.append(
                        f"{len(cite_lines)} citation(s) do not resolve: "
                        f"{'; '.join(cite_lines)}"
                    )
                if judged:
                    reasons.append(
                        f"the finishing suite failed it: {'; '.join(judged)}"
                    )
                resent = send_back("; ".join(reasons))
                if resent is None:
                    break
                session = resent
                continue

            candidate = Candidate(
                path=Path(path),
                spec=candidate_spec,
                spec_sha=spec_sha,
                task_id=None,
            )
            task_id = mint(candidate)
            _charge(task_id, session)
            ledger.attach_run_to_batch(ledger.task_run(task_id), int(batch_key))
            ledger.record_spec_text(
                task_id,
                origin="follow_up",
                spec_id=candidate_spec.id,
                path=path,
                text=draft_text,
            )
            candidates.append(
                Candidate(
                    path=Path(path),
                    spec=candidate_spec,
                    spec_sha=spec_sha,
                    task_id=task_id,
                )
            )
            break

    return candidates
