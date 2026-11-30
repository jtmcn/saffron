"""`saffron.mutants.review_lines` and the host's own report of
`refs/saffron/mutants` in a stack batch's spec review prompt
(backlog item b-216235).

`review_lines` and `_PROMPT` do not exist at the tree base. Every
name this file reaches on `saffron.mutants` is read by attribute
inside its own test body, never imported at module scope.
"""

from __future__ import annotations

import inspect
import subprocess
from contextlib import contextmanager
from pathlib import Path

import pytest

from saffron import cli, end_review, mutants, preflight, spec_review
from saffron.intake import Spec
from saffron.ledger import Ledger
from saffron.phases import package as package_phase
from saffron.scheduler import Candidate, StackBase
from saffron.task import PinnedBase

# The fixed sentences `spec-review-mutants.md` declares, duplicated here so
# a change to the prompt's wording breaks this test, not the other way.
_HEADER = (
    "The host read this spec's mutants on refs/saffron/mutants, a ref this "
    "cell never holds. Read the lines below for what it holds, and raise no "
    "finding only because you cannot read that ref."
)
_GUIDANCE = (
    "A spec whose change is new code rightly declares no mutant. A mutants "
    "file or mutants commit the host cannot read is the host's to fix, and "
    "never a reason to revise the spec."
)
_PASSES = "The host's check of these mutants against the criteria passes."
_DISCLOSED = "The host refuses these mutants: one names text the spec holds."
_MISMATCH = "The host refuses these mutants: they do not match the criteria."
_SPEC_UNPARSED = "The host could not parse this spec's text."
_FILE_UNPARSED = "The spec's mutants file on the ref does not parse."
_COMMIT_UNREAD = "The host could not read the task's mutants commit."


def _no_mutant(witness: str) -> str:
    return f"- {witness}: no mutant on the ref."


def _count(witness: str, count: int) -> str:
    return (
        f"- {witness}: a mutant whose find text occurs {count} time(s) in "
        "its file at this base."
    )


def _unreadable(witness: str) -> str:
    return (
        f"- {witness}: a mutant whose file cannot be read here, which is "
        "the host's to fix, and never a reason to revise the spec."
    )


def _spec_with(fields: str, body: str = "body") -> str:
    return (
        f"---\nid: TE-1\ntitle: t\ntype: feature\nacceptance:\n{fields}---\n\n{body}\n"
    )


def _no_raise(call, *, label: str):
    """`call()`'s result, or a readable assertion failure naming `label`.
    A wrong version that lets an exception escape must fail this test on
    an assertion, not on an uncaught exception around it."""
    try:
        return call()
    except Exception as exc:
        pytest.fail(f"review_lines raised for {label}: {exc!r}")


# --- a flat, parent-less bare mirror, built with mktree/commit-tree the way
# tests/test_mutants.py does, extended with an optional subtree entry. ---


def _bare(tmp_path) -> Path:
    repo = tmp_path / f"m{len(list(tmp_path.glob('m*.git')))}.git"
    subprocess.run(
        ["git", "init", "-q", "--bare", str(repo)], check=True, capture_output=True
    )
    return repo


def _blob(repo: Path, data: bytes) -> str:
    return (
        subprocess.run(
            ["git", "-C", str(repo), "hash-object", "-w", "--stdin"],
            input=data,
            capture_output=True,
            check=True,
        )
        .stdout.decode()
        .strip()
    )


def _mktree(repo: Path, lines: list[str]) -> str:
    return (
        subprocess.run(
            ["git", "-C", str(repo), "mktree"],
            input="".join(lines).encode(),
            capture_output=True,
            check=True,
        )
        .stdout.decode()
        .strip()
    )


def _commit_tree(repo: Path, tree: str, message: str) -> str:
    return (
        subprocess.run(
            [
                "git",
                "-C",
                str(repo),
                "-c",
                "user.email=t@t",
                "-c",
                "user.name=T",
                "commit-tree",
                tree,
                "-m",
                message,
            ],
            capture_output=True,
            check=True,
        )
        .stdout.decode()
        .strip()
    )


def _flat_commit(
    repo: Path,
    blobs: dict[str, bytes],
    message: str,
    *,
    dirs: dict[str, dict[str, bytes]] | None = None,
) -> str:
    """A root commit (no parent) over `blobs` at the root, plus one subtree
    per entry of `dirs`, so a criterion's file can be a directory."""
    lines = [
        f"100644 blob {_blob(repo, data)}\t{name}\n"
        for name, data in sorted(blobs.items())
    ]
    for dirname, inner in sorted((dirs or {}).items()):
        inner_lines = [
            f"100644 blob {_blob(repo, data)}\t{name}\n"
            for name, data in sorted(inner.items())
        ]
        lines.append(f"040000 tree {_mktree(repo, inner_lines)}\t{dirname}\n")
    return _commit_tree(repo, _mktree(repo, lines), message)


def test_review_lines_count_each_criterions_find_at_the_base_named(tmp_path):
    mirror = _bare(tmp_path)

    spec_text = _spec_with(
        "  - claim: c1\n    witness: w-count1\n"
        "  - claim: c2\n    witness: w-count3\n"
        "  - claim: c3\n    witness: w-zero-text\n"
        "  - claim: c4\n    witness: w-zero-absent\n"
        "  - claim: c5\n    witness: w-no-entry\n"
    )

    base_a = _flat_commit(
        mirror,
        {
            "a.py": b"ALPHA_FIND once\n",
            "b.py": b"BETA_FIND BETA_FIND BETA_FIND\n",
            "c.py": b"no gamma here\n",
            # no d.py at all: w-zero-absent's file is absent at this base.
        },
        "base a",
    )
    base_b = _flat_commit(mirror, {"a.py": b"ALPHA_FIND ALPHA_FIND\n"}, "base b")

    with_file = _flat_commit(
        mirror,
        {
            "TE-1.yaml": (
                b"w-count1:\n  file: a.py\n  find: ALPHA_FIND\n"
                b"w-count3:\n  file: b.py\n  find: BETA_FIND\n"
                b"w-zero-text:\n  file: c.py\n  find: GAMMA_FIND\n"
                b"w-zero-absent:\n  file: d.py\n  find: DELTA_FIND\n"
            )
        },
        "mutants: with file",
    )
    no_file_for_spec = _flat_commit(mirror, {"OTHER.yaml": b"{}\n"}, "mutants: no TE-1")

    lines = mutants.review_lines(mirror, with_file, spec_text, base_a)
    assert lines == [
        _HEADER,
        _GUIDANCE,
        _count("w-count1", 1),
        _count("w-count3", 3),
        _count("w-zero-text", 0),
        _count("w-zero-absent", 0),
        _no_mutant("w-no-entry"),
        _PASSES,
    ]

    # A None commit, and a commit with no file for this spec id, both read
    # every criterion as having no mutant at all.
    all_no_mutant = [
        _HEADER,
        _GUIDANCE,
        _no_mutant("w-count1"),
        _no_mutant("w-count3"),
        _no_mutant("w-zero-text"),
        _no_mutant("w-zero-absent"),
        _no_mutant("w-no-entry"),
        _PASSES,
    ]
    assert mutants.review_lines(mirror, None, spec_text, base_a) == all_no_mutant
    assert (
        mutants.review_lines(mirror, no_file_for_spec, spec_text, base_a)
        == all_no_mutant
    )

    # The same mutant, at a base whose file holds the find text twice
    # instead of once.
    other_base_lines = mutants.review_lines(mirror, with_file, spec_text, base_b)
    assert other_base_lines[2] == _count("w-count1", 2)
    assert other_base_lines[2] != lines[2]

    # The same inputs, called twice, give equal lines.
    assert mutants.review_lines(mirror, with_file, spec_text, base_a) == lines


def test_review_lines_name_each_refusal_in_fixed_words_and_no_mutants_text(tmp_path):
    mirror = _bare(tmp_path)
    base = _flat_commit(
        mirror, {"a.py": b"plain\n", "b.py": b"plain\n"}, "base for refusals"
    )

    def lines_for(mutants_yaml: bytes | None, spec_text: str, *, base_sha: str = base):
        commit = (
            None
            if mutants_yaml is None
            else _flat_commit(mirror, {"TE-1.yaml": mutants_yaml}, "mutants")
        )
        return mutants.review_lines(mirror, commit, spec_text, base_sha)

    def joined(lines: list[str]) -> str:
        return "\n".join(lines)

    # 1: passes.
    clean = lines_for(
        b"w1:\n  file: a.py\n  find: CLEAN_FIND\n",
        _spec_with("  - claim: c1\n    witness: w1\n"),
    )
    assert clean[-1] == _PASSES
    assert "CLEAN_FIND" not in joined(clean)
    assert "a.py" not in joined(clean)

    # 2: spec text that does not parse.
    unparsed = lines_for(None, "not a spec at all")
    assert unparsed == [_HEADER, _GUIDANCE, _SPEC_UNPARSED]

    # 3-5: a mutants file that does not parse.
    one_criterion = _spec_with("  - claim: c1\n    witness: w1\n")
    for bad_yaml in (
        b"w1:\n  file: a.py\n",  # an invalid entry: no `find`.
        b"key: [\n",  # invalid YAML.
        b"- a\n- b\n",  # a list, not a mapping.
    ):
        result = lines_for(bad_yaml, one_criterion)
        assert result == [_HEADER, _GUIDANCE, _FILE_UNPARSED]
        assert "a.py" not in joined(result)

    # 6-7: a mutants commit the host cannot read.
    missing_commit = _no_raise(
        lambda: mutants.review_lines(mirror, "f" * 40, one_criterion, base),
        label="a mutants commit the mirror lacks",
    )
    assert missing_commit == [_HEADER, _GUIDANCE, _COMMIT_UNREAD]

    not_utf8_commit = _flat_commit(
        mirror, {"TE-1.yaml": b"\xff\xfe\x00not utf8"}, "mutants: not utf-8"
    )
    not_utf8 = _no_raise(
        lambda: mutants.review_lines(mirror, not_utf8_commit, one_criterion, base),
        label="a mutants file that is not UTF-8",
    )
    assert not_utf8 == [_HEADER, _GUIDANCE, _COMMIT_UNREAD]

    # 8: a witness no criterion declares.
    stray = lines_for(
        b"unknown:\n  file: a.py\n  find: X\n",
        _spec_with("  - claim: c1\n    witness: known\n"),
    )
    assert stray == [_HEADER, _GUIDANCE, _no_mutant("known"), _MISMATCH]

    # 9: a witness two criteria share.
    shared = lines_for(
        None,
        _spec_with(
            "  - claim: c1\n    witness: dup\n  - claim: c2\n    witness: dup\n"
        ),
    )
    assert shared == [
        _HEADER,
        _GUIDANCE,
        _no_mutant("dup"),
        _no_mutant("dup"),
        _MISMATCH,
    ]

    # 10: a subject with no mutant.
    subject_only = lines_for(
        None,
        _spec_with("  - claim: c1\n    witness: w1\n    subject: a/b.py\n"),
    )
    assert subject_only == [_HEADER, _GUIDANCE, _no_mutant("w1"), _MISMATCH]

    # 11: a mutants file whose stray keys mix an integer and a string.
    mixed_keys = _no_raise(
        lambda: lines_for(
            b"1:\n  file: a.py\n  find: X\nw2:\n  file: b.py\n  find: Y\n",
            _spec_with("  - claim: c1\n    witness: zzz\n"),
        ),
        label="a mutants file whose stray keys mix an integer and a string",
    )
    assert mixed_keys == [_HEADER, _GUIDANCE, _no_mutant("zzz"), _MISMATCH]

    # 12-15: a find the spec holds, in its body, a claim, a wrong version,
    # or a case.
    body_disclosed = lines_for(
        b"w1:\n  file: a.py\n  find: BODY_SENTINEL\n",
        _spec_with(
            "  - claim: c1\n    witness: w1\n", body="the literal BODY_SENTINEL is here"
        ),
    )
    assert body_disclosed[-1] == _DISCLOSED
    assert "BODY_SENTINEL" not in joined(body_disclosed)

    claim_disclosed = lines_for(
        b"w1:\n  file: a.py\n  find: CLAIM_SENTINEL\n",
        _spec_with("  - claim: holds CLAIM_SENTINEL fixed\n    witness: w1\n"),
    )
    assert claim_disclosed[-1] == _DISCLOSED
    assert "CLAIM_SENTINEL" not in joined(claim_disclosed)

    wrong_version_disclosed = lines_for(
        b"w1:\n  file: a.py\n  find: WRONGVER_SENTINEL\n",
        _spec_with(
            "  - claim: c1\n    witness: w1\n"
            "    wrong_versions:\n      - a version keeping WRONGVER_SENTINEL fixed\n"
        ),
    )
    assert wrong_version_disclosed[-1] == _DISCLOSED
    assert "WRONGVER_SENTINEL" not in joined(wrong_version_disclosed)

    case_disclosed = lines_for(
        b"w1:\n  file: a.py\n  find: CASE_SENTINEL\n  case: case naming CASE_SENTINEL\n",
        _spec_with("  - claim: c1\n    witness: w1\n"),
    )
    assert case_disclosed[-1] == _DISCLOSED
    assert "CASE_SENTINEL" not in joined(case_disclosed)

    # 16: a criterion whose file is a directory at the base.
    base_with_dir = _flat_commit(
        mirror, {}, "base with a dir", dirs={"some_dir": {"inner.txt": b"x\n"}}
    )
    dir_commit = _flat_commit(
        mirror,
        {"TE-1.yaml": b"w1:\n  file: some_dir\n  find: X\n"},
        "mutants: dir file",
    )
    directory_file = _no_raise(
        lambda: mutants.review_lines(mirror, dir_commit, one_criterion, base_with_dir),
        label="a criterion whose file is a directory at the base",
    )
    assert directory_file == [_HEADER, _GUIDANCE, _unreadable("w1"), _PASSES]

    # 17: a criterion whose file is not UTF-8 at the base.
    base_with_binary = _flat_commit(
        mirror, {"bad.bin": b"\xff\xfe\x00not utf8"}, "base with a binary file"
    )
    bin_commit = _flat_commit(
        mirror, {"TE-1.yaml": b"w1:\n  file: bad.bin\n  find: X\n"}, "mutants: bin file"
    )
    non_utf8_file = _no_raise(
        lambda: mutants.review_lines(
            mirror, bin_commit, one_criterion, base_with_binary
        ),
        label="a criterion whose file is not UTF-8 at the base",
    )
    assert non_utf8_file == [_HEADER, _GUIDANCE, _unreadable("w1"), _PASSES]
    assert "bad.bin" not in joined(non_utf8_file)


def test_unreadable_file_carries_guidance_s_own_amnesty_clause(tmp_path):
    # Taken from `_GUIDANCE`, so the two lines are compared and not typed alike.
    amnesty = _GUIDANCE.split("commit the host cannot read ", 1)[1]
    assert amnesty

    mirror = _bare(tmp_path)
    base_with_dir = _flat_commit(
        mirror, {}, "base with a dir", dirs={"some_dir": {"inner.txt": b"x\n"}}
    )
    dir_commit = _flat_commit(
        mirror,
        {"TE-1.yaml": b"w1:\n  file: some_dir\n  find: X\n"},
        "mutants: dir file",
    )
    one_criterion = _spec_with("  - claim: c1\n    witness: w1\n")

    lines = mutants.review_lines(mirror, dir_commit, one_criterion, base_with_dir)
    # `guidance`'s own rendered text must still be exactly what it reads
    # today, or this witness proves nothing about the clause it shares.
    assert lines[1] == _GUIDANCE
    unreadable_line = lines[2]
    assert unreadable_line == _unreadable("w1")
    assert unreadable_line.endswith(amnesty)


def test_review_lines_ends_in_mismatch_for_a_criterion_with_its_mutant_inline(
    tmp_path,
):
    # This mirror is never git-initialized, so a version that reads the ref
    # before the inline check raises or answers commit-unread, which this catches.
    mirror = tmp_path / "unused-mirror"
    commit = "f" * 40

    inline_only = _spec_with(
        "  - claim: c1\n    witness: w1\n    mutant:\n"
        "      file: a.py\n      find: INLINE_FIND_ONE\n"
    )
    inline_lines = _no_raise(
        lambda: mutants.review_lines(mirror, commit, inline_only, "base"),
        label="a criterion with its mutant inline",
    )
    assert inline_lines == [_HEADER, _GUIDANCE, _MISMATCH]

    # Mixed criteria: one declares its mutant inline, one does not. The call
    # still ends in the three fixed lines, with no count or no-mutant line.
    mixed = _spec_with(
        "  - claim: c1\n    witness: w1\n    mutant:\n"
        "      file: a.py\n      find: INLINE_FIND_TWO\n"
        "  - claim: c2\n    witness: w2\n"
    )
    mixed_lines = _no_raise(
        lambda: mutants.review_lines(mirror, commit, mixed, "base"),
        label="one criterion inline beside one plain criterion",
    )
    assert mixed_lines == [_HEADER, _GUIDANCE, _MISMATCH]

    # No criterion is inline: the call still reaches `attach_mutants`, and a
    # disclosed mutant still ends in `disclosed`, not `mismatch` or `passes`.
    plain_mirror = _bare(tmp_path)
    plain_base = _flat_commit(plain_mirror, {"a.py": b"plain\n"}, "base")
    disclosed_commit = _flat_commit(
        plain_mirror,
        {"TE-1.yaml": b"w1:\n  file: a.py\n  find: BODY_SENTINEL\n"},
        "mutants: disclosed",
    )
    no_inline = _spec_with(
        "  - claim: c1\n    witness: w1\n", body="the literal BODY_SENTINEL is here"
    )
    disclosed_lines = _no_raise(
        lambda: mutants.review_lines(
            plain_mirror, disclosed_commit, no_inline, plain_base
        ),
        label="no inline mutant, with a disclosed find on the ref",
    )
    assert disclosed_lines == [_HEADER, _GUIDANCE, _count("w1", 0), _DISCLOSED]


def test_attach_mutants_at_docstring_names_only_run_task_as_the_inline_refuser(
    tmp_path,
):
    # Pre-SA-0457 wording, word for word, the whole docstring compared.
    doc = inspect.getdoc(mutants.attach_mutants_at)
    assert doc == (
        "`spec` with its mutants attached from `commit` in `mirror`, for\n"
        "`run_task` and each judge with no implementing cell (module docstring).\n"
        "\n"
        "A `spec` that already declares any mutant inline comes back untouched,\n"
        "with no read of the ref or the mirror: only `run_task` refuses an\n"
        "inline mutant, and every other caller still judges the spec by it.\n"
        "Otherwise raises `MutantsError` for a `commit` the mirror lacks, in\n"
        "`run_task`'s own words, then runs `read_mutants` and `attach_mutants`."
    )

    # `review_lines`'s own docstring is a separate edit, left untouched.
    review_lines_doc = inspect.getdoc(mutants.review_lines)
    assert review_lines_doc is not None
    assert review_lines_doc.startswith(
        "What a spec review session is told about `refs/saffron/mutants`,"
    )
    assert "Four failures each return one line instead of the rest." in (
        review_lines_doc
    )

    # This mirror is never git-initialized, so a read before the inline
    # check raises here, which this catches.
    mirror = tmp_path / "unused-mirror"
    commit = "f" * 40

    mixed = _spec_with(
        "  - claim: c1\n    witness: w1\n    mutant:\n"
        "      file: a.py\n      find: INLINE_FIND_THREE\n"
        "  - claim: c2\n    witness: w2\n"
    )
    spec = mutants.parse_spec(mixed)
    returned = _no_raise(
        lambda: mutants.attach_mutants_at(mirror, commit, spec),
        label="one criterion inline beside one plain criterion",
    )
    assert returned is spec


def _checkout_commit(repo: Path, files: dict[str, str], message: str) -> str:
    """One commit on `repo`'s current branch, writing `files` (repo-relative
    paths) and committing everything."""
    for rel, content in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    subprocess.run(
        ["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.email=t@t",
            "-c",
            "user.name=T",
            "commit",
            "-qm",
            message,
        ],
        check=True,
        capture_output=True,
    )
    return subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _rig(tmp_path, monkeypatch):
    """A non-bare mirror holding `.saffron/` and a queued spec at its base,
    since ADR 7's export always reads `base_sha`. A fake
    `end_review.layer_cell`, a fake `spec_review.run_spec_review` that
    spies on `prompt`, and a fake `package.fetch_parent_branch` answering
    from `fetch_heads` by branch."""
    mirror = tmp_path / "mirror"
    mirror.mkdir()
    subprocess.run(
        ["git", "-C", str(mirror), "init", "-q"], check=True, capture_output=True
    )

    queued_text = (
        "---\nid: TE-1\ntitle: t\ntype: feature\n"
        "acceptance:\n  - claim: c1\n    witness: w1\n"
        "---\n\nbody\n"
    )
    base_sha = _checkout_commit(
        mirror,
        {".saffron/README": "base\n", ".saffron/specs/TE-1-x.md": queued_text},
        "base",
    )

    @contextmanager
    def _fake_layer_cell(fields, **kwargs):
        yield "container-x"

    monkeypatch.setattr(end_review, "layer_cell", _fake_layer_cell)

    review_calls: list[dict] = []

    def _fake_run_spec_review(container, *, system_prompt, prompt, agent, **kwargs):
        review_calls.append({"prompt": prompt, "kwargs": kwargs})
        return object()

    monkeypatch.setattr(spec_review, "run_spec_review", _fake_run_spec_review)

    fetch_heads: dict[str, str] = {}
    fetch_calls: list[str] = []

    def _fake_fetch(mirror_arg, url_arg, branch):
        fetch_calls.append(branch)
        return fetch_heads[branch]

    monkeypatch.setattr(package_phase, "fetch_parent_branch", _fake_fetch)

    repo = tmp_path / "checkout"
    repo.mkdir()

    return {
        "mirror": mirror,
        "repo": repo,
        "base_sha": base_sha,
        "queued_text": queued_text,
        "review_calls": review_calls,
        "fetch_heads": fetch_heads,
        "fetch_calls": fetch_calls,
    }


def _spec_obj(spec_id: str):

    return Spec(id=spec_id, title="t", type="chore")


def test_a_batch_spec_review_prompt_carries_the_hosts_mutant_lines(
    tmp_path, monkeypatch
):
    rig = _rig(tmp_path, monkeypatch)
    mirror, repo, base_sha = rig["mirror"], rig["repo"], rig["base_sha"]
    review_calls, fetch_heads, fetch_calls = (
        rig["review_calls"],
        rig["fetch_heads"],
        rig["fetch_calls"],
    )

    pinned = PinnedBase(
        mirror=mirror, url="https://github.com/o/r.git", base_sha=base_sha
    )
    out_dir = tmp_path / "out"
    ledger = Ledger(tmp_path / "l.db")
    repo_id = ledger.upsert_repo("r", pinned.url, str(mirror), policy_sha=None)
    run_id = ledger.create_run(repo_id, base_sha)

    # Two mutants commits in `mirror`: the one this task pins, and a later
    # one the ref moves to. A mismatch versus a clean pass tells them apart.
    pinned_commit = _flat_commit(
        mirror, {"TE-1.yaml": b"w1:\n  file: a.py\n  find: PIN\n"}, "pinned mutants"
    )
    moved_commit = _flat_commit(
        mirror,
        {"TE-1.yaml": b"stray_witness:\n  file: a.py\n  find: MOVED\n"},
        "moved past the pinned commit",
    )
    subprocess.run(
        ["git", "-C", str(mirror), "update-ref", "refs/saffron/mutants", moved_commit],
        check=True,
        capture_output=True,
    )

    task_id = ledger.create_task(
        run_id, "TE-1", "s" * 64, "saffron/TE-1", mutants_commit=pinned_commit
    )

    candidate = Candidate(
        path=Path("TE-1-x.md"),
        spec=_spec_obj("TE-1"),
        spec_sha="s" * 64,
        task_id=task_id,
    )
    draft_candidate = Candidate(
        path=Path("TE-1-x.md"), spec=_spec_obj("TE-1"), spec_sha="s" * 64, task_id=None
    )
    followup_text = (
        "---\nid: FU-1\ntitle: t\ntype: feature\n"
        "acceptance:\n  - claim: c1\n    witness: w1\n"
        "---\n\nbody\n"
    )
    followup_candidate = Candidate(
        path=Path("FU-1-x.md"),
        spec=_spec_obj("FU-1"),
        spec_sha="s" * 64,
        task_id=task_id,
    )
    layer = Candidate(
        path=Path("SY-7-x.md"), spec=_spec_obj("SY-7"), spec_sha="s" * 64, task_id=None
    )
    stack_base = StackBase(spec_id="SB-1", task_id=1, branch="saffron/SB-1")

    # Real commits, each holding a different count of "PIN" in `a.py`,
    # so the count line names the commit read. `base_sha` has no `a.py`.
    layer_head = _flat_commit(mirror, {"a.py": b"PIN PIN\n"}, "layer head")
    stack_base_head = _flat_commit(
        mirror, {"a.py": b"PIN PIN PIN\n"}, "stack base head"
    )
    fetch_heads["saffron/SY-7"] = layer_head
    fetch_heads["saffron/SB-1"] = stack_base_head

    heads: dict[tuple[str, str | None], str] = {}
    review = cli._stack_review(
        pinned=pinned, repo=repo, out_dir=out_dir, heads=heads, ledger=ledger
    )
    review_with_base = cli._stack_review(
        pinned=pinned, repo=repo, out_dir=out_dir, stack_base=stack_base, ledger=ledger
    )
    review_no_ledger = cli._stack_review(pinned=pinned, repo=repo, out_dir=out_dir)

    # A queued spec, no layer: seeded at base_sha, where `a.py` is absent,
    # so `w1` counts zero. The pinned commit, not the moved ref, passes.
    review(candidate, None)
    prompt0 = review_calls[-1]["prompt"]
    assert _HEADER in prompt0
    assert _count("w1", 0) in prompt0
    assert _PASSES in prompt0
    assert _MISMATCH not in prompt0
    # The lines sit after the account lines and before a revision's sentence.
    account_end = prompt0.index(cli._SPEC_SESSION_ACCOUNT_LINES) + len(
        cli._SPEC_SESSION_ACCOUNT_LINES
    )
    assert account_end <= prompt0.index(_HEADER)

    # A layer whose fetched head differs from the pinned base: counted at
    # that head (two "PIN"s), never at `base_sha` (which has no `a.py`).
    review(candidate, layer)
    assert fetch_calls == ["saffron/SY-7"]
    prompt1 = review_calls[-1]["prompt"]
    assert _count("w1", 2) in prompt1
    assert _count("w1", 0) not in prompt1

    # A commit the shared `heads` cache already holds: no second fetch,
    # and still counted at that cached head, not at `base_sha`.
    heads[("TE-1", "SY-7")] = fetch_heads["saffron/SY-7"]
    before = len(fetch_calls)
    review(candidate, layer)
    assert len(fetch_calls) == before
    prompt2 = review_calls[-1]["prompt"]
    assert _count("w1", 2) in prompt2

    # A stack base, with no layer: counted at its own fetched head (three
    # "PIN"s), never at `base_sha`.
    review_with_base(candidate, None)
    prompt3 = review_calls[-1]["prompt"]
    assert "saffron/SB-1" in fetch_calls
    assert _count("w1", 3) in prompt3
    assert _count("w1", 0) not in prompt3

    # A revision that discloses a mutant, then the queued spec again: no
    # stale caching of one call's lines into the next.
    disclosing = (
        "---\nid: TE-1\ntitle: t\ntype: feature\n"
        "acceptance:\n  - claim: c1\n    witness: w1\n"
        "---\n\nthe literal PIN is here\n"
    )
    review(candidate, None, spec_text=disclosing)
    prompt4 = review_calls[-1]["prompt"]
    assert _DISCLOSED in prompt4
    # The mutants lines sit before a revision's own sentence and its
    # `<spec>` block, never after it.
    assert prompt4.index(_HEADER) < prompt4.index("A revision replaces")
    assert prompt4.index(_HEADER) < prompt4.index("<spec>")

    review(candidate, None)
    prompt5 = review_calls[-1]["prompt"]
    assert _DISCLOSED not in prompt5
    assert _PASSES in prompt5

    # A follow-up whose file is not queued at the base: its text is given
    # directly, so the queued-file read (which would raise) never runs.
    _no_raise(
        lambda: review(
            followup_candidate, None, spec_text=followup_text, sentence="A follow-up.\n"
        ),
        label="a follow-up whose file is not queued at the base",
    )
    prompt6 = review_calls[-1]["prompt"]
    assert _HEADER in prompt6
    assert prompt6.index(_HEADER) < prompt6.index("A follow-up.")

    # A draft candidate with no task id gets no mutants lines at all.
    review(draft_candidate, None)
    prompt7 = review_calls[-1]["prompt"]
    assert _HEADER not in prompt7

    # A `_stack_review` built with no ledger gets none either.
    review_no_ledger(candidate, None)
    prompt8 = review_calls[-1]["prompt"]
    assert _HEADER not in prompt8


def test_a_stack_batch_and_a_finish_hand_their_ledger_to_the_spec_review(
    tmp_path, monkeypatch
):
    from tests.test_cli import (
        _deferred_finish_home,
        _fake_batch_resolution,
        _readiness_passes,
    )

    real_stack_review = cli._stack_review
    real_stack_mint = cli._stack_mint
    seen: list[object] = []

    def _spy_stack_review(**kwargs):
        seen.append(kwargs.get("ledger"))
        return real_stack_review(**kwargs)

    def _spy_stack_mint(**kwargs):
        seen.append(kwargs.get("ledger"))
        return real_stack_mint(**kwargs)

    def _fake_run_stack_batch(order, ledger_arg, budget_usd, until, runner, **kwargs):
        return "DRAINED"

    monkeypatch.setattr(cli, "_stack_review", _spy_stack_review)
    monkeypatch.setattr(cli, "_stack_mint", _spy_stack_mint)
    monkeypatch.setattr(cli, "run_stack_batch", _fake_run_stack_batch)

    # `saffron batch --stack`: an empty queue, so every adapter is built but
    # nothing in it ever runs.
    _readiness_passes(monkeypatch, tmp_path)
    monkeypatch.setattr(
        cli,
        "_resolve_queue",
        lambda *a, **k: _fake_batch_resolution(tmp_path, candidates=[]),
    )

    home = tmp_path / "home-batch"
    assert (
        cli.main(["--home", str(home), "batch", "--stack", "--repo", str(tmp_path)])
        == 0
    )
    assert seen
    assert all(ledger is not None for ledger in seen)
    seen.clear()

    # `saffron finish`: a deferred night with no end review yet.
    fixture = _deferred_finish_home(tmp_path, "f1", status="DRAINED")
    monkeypatch.setattr(
        cli.preflight,
        "check_readiness",
        lambda *a, **k: preflight.Readiness(
            True,
            mirror=Path("/pinned-mirror.git"),
            url="https://github.com/o/r.git",
            base_sha="a" * 40,
        ),
    )
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "t")

    monkeypatch.chdir(fixture.repo.parent)
    assert (
        cli.main(
            [
                "--home",
                str(fixture.home),
                "finish",
                str(fixture.batch_id),
                "--repo",
                fixture.repo.name,
            ]
        )
        == 0
    )
    assert seen
    assert all(ledger is not None for ledger in seen)
