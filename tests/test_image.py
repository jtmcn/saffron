from __future__ import annotations

import http.server
import os
import re
import shlex
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from saffron.cell import runtime
from saffron.phases import implement
from saffron.repos import image


def _dockerfile_env_pairs(text: str) -> dict[str, str]:
    """Every `ENV` instruction's declared pairs in a Dockerfile's text.

    Continuation lines are joined first. Only a line whose first token is
    `ENV` is split. Another instruction can hold an apostrophe a shell
    splitter refuses.
    """
    joined = re.sub(r"\\\n\s*", " ", text)
    pairs: dict[str, str] = {}
    for line in joined.splitlines():
        stripped = line.strip()
        # Dockerfile instructions are case-insensitive.
        if not re.match(r"(?i)ENV\s", stripped):
            continue
        for token in shlex.split(stripped[len("ENV ") :]):
            key, sep, value = token.partition("=")
            if sep:
                pairs[key] = value
    return pairs


def test_build_argv_names_the_dockerfile_and_tag(tmp_path):
    argv = image._build_argv(tmp_path / "D", "saffron/cell-base:python", tmp_path)
    assert argv[:2] == ["container", "build"]
    assert "-t" in argv and "saffron/cell-base:python" in argv
    assert "-f" in argv and str(tmp_path / "D") in argv
    assert argv[-1] == str(tmp_path)


@pytest.mark.cell
def test_base_image_has_git_and_the_agent_runtime():
    done = runtime.run_ephemeral(image.BASE_TAG, ["git", "--version"])
    assert done.returncode == 0, done.stderr
    done = runtime.run_ephemeral(
        image.BASE_TAG, ["python", "-c", "import claude_agent_sdk"]
    )
    assert done.returncode == 0, done.stderr


@pytest.mark.cell
def test_the_base_image_s_git_refuses_https_before_opening_a_connection():
    """A live container from the base image, no wrapper: `run_ephemeral` keeps no capability, and
    `/opt/saffron/unprivileged`'s `setpriv` then exits 127 (b-71f95f)."""
    done = runtime.run_ephemeral(
        image.BASE_TAG,
        ["sh", "-c", "cd /tmp && git ls-remote https://forge.invalid/r.git"],
    )
    assert done.returncode != 0
    assert "transport 'https' not allowed" in done.stderr


def _recording_proxy() -> tuple[http.server.ThreadingHTTPServer, list[str]]:
    """A listener standing in for the cell's proxy: it records every request line
    it is asked and refuses it, exactly where the real proxy's CONNECT
    denial would otherwise land (b-71f95f)."""
    requests: list[str] = []

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_CONNECT(self) -> None:
            requests.append(self.requestline)
            self.send_response(403)
            self.end_headers()

        do_GET = do_CONNECT
        do_POST = do_CONNECT

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    return server, requests


_FORGE_URLS = [
    ("https://forge.invalid/r.git", "https"),
    ("http://forge.invalid/r.git", "http"),
    ("ssh://git@forge.invalid/r.git", "ssh"),
    ("git@forge.invalid:r.git", "ssh"),
    ("git://forge.invalid/r.git", "git"),
]


def _isolated_git_env(tmp_path: Path) -> dict[str, str]:
    """A git environment scoped to `tmp_path`: `GIT_*` and `*_PROXY` names
    stripped, `HOME` pinned inside `tmp_path`, and every fresh path a call
    opens from a different process allowed as a safe directory. Otherwise a
    host whose git treats one as foreign meets `fatal: detected dubious
    ownership` on the first call that opens it (measured under
    `GIT_TEST_ASSUME_DIFFERENT_OWNER=1`, git 2.47.3)."""
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith("GIT_") and not k.upper().endswith("_PROXY")
    }
    env["HOME"] = str(tmp_path)
    safe_directory_config = tmp_path / "safe-directory.gitconfig"
    safe_directory_config.write_text("[safe]\n\tdirectory = *\n")
    env["GIT_CONFIG_GLOBAL"] = str(safe_directory_config)
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def test_the_base_image_declares_a_git_that_reaches_no_forge(tmp_path):
    """The declared `GIT_ALLOW_PROTOCOL` makes git refuse every forge
    transport before it opens a connection (b-71f95f). A fetch, a push and
    a clone over a local path still land.

    Reads the Dockerfile's own declared `ENV` pairs and applies them over a
    git environment stripped of every `GIT_*` and `*_PROXY` name. The
    conftest fixture's own `GIT_ALLOW_PROTOCOL=file` would otherwise pass
    this test with no declaration in the image at all.
    """
    # Self-check the reader before trusting it on the real file below: one
    # standalone instruction, one continued instruction with a quoted value.
    assert _dockerfile_env_pairs("ENV FOO=bar\n") == {"FOO": "bar"}
    assert _dockerfile_env_pairs("env FOO=bar\n") == {"FOO": "bar"}
    continued = 'ENV FOO=bar \\\n    BAZ="quoted value"\n'
    assert _dockerfile_env_pairs(continued) == {"FOO": "bar", "BAZ": "quoted value"}

    dockerfile = (
        Path(__file__).resolve().parents[1] / "images" / "cell-base.python.Dockerfile"
    )
    declared = _dockerfile_env_pairs(dockerfile.read_text())
    assert "GIT_ALLOW_PROTOCOL" in declared

    env = _isolated_git_env(tmp_path)
    env.update(declared)

    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", str(work)], env=env, check=True)

    proxy, proxy_requests = _recording_proxy()
    thread = threading.Thread(target=proxy.serve_forever, daemon=True)
    thread.start()
    ssh_log = tmp_path / "ssh.log"
    recorders = {}
    for tag in ("ssh", "proxy-command"):
        recorders[tag] = tmp_path / f"{tag}-recorder.sh"
        recorders[tag].write_text(
            f'#!/bin/sh\necho "{tag} $@" >> {shlex.quote(str(ssh_log))}\nexit 1\n'
        )
        recorders[tag].chmod(0o755)

    def ask_each_url_twice(env: dict[str, str]) -> list[tuple[str, str, str]]:
        asked = []
        for url, transport in _FORGE_URLS:
            for _ in range(2):
                done = subprocess.run(
                    ["git", "ls-remote", url],
                    cwd=work,
                    env=env,
                    capture_output=True,
                    text=True,
                )
                assert done.returncode != 0, (url, done.stdout, done.stderr)
                asked.append((url, transport, done.stderr))
        return asked

    try:
        proxy_url = f"http://127.0.0.1:{proxy.server_port}"
        env["HTTPS_PROXY"] = proxy_url
        env["https_proxy"] = proxy_url
        env["HTTP_PROXY"] = proxy_url
        env["http_proxy"] = proxy_url
        env["GIT_SSH"] = str(recorders["ssh"])
        env["GIT_SSH_VARIANT"] = "simple"
        env["GIT_PROXY_COMMAND"] = str(recorders["proxy-command"])

        # The positive case: with no declared pair each instrument sees each
        # ask, so the empty record below comes from live instruments.
        undeclared = {k: v for k, v in env.items() if k != "GIT_ALLOW_PROTOCOL"}
        ask_each_url_twice(undeclared)
        connects = [
            r for r in proxy_requests if r.startswith("CONNECT forge.invalid:443 ")
        ]
        gets = [r for r in proxy_requests if r.startswith("GET http://forge.invalid/")]
        assert (len(connects), len(gets), len(proxy_requests)) == (2, 2, 4), (
            proxy_requests
        )
        recorded = ssh_log.read_text().splitlines()
        assert (
            sorted(line.split(" ", 1)[0] for line in recorded)
            == ["proxy-command"] * 2 + ["ssh"] * 4
        ), recorded
        proxy_requests.clear()
        ssh_log.unlink()

        for url, transport, stderr in ask_each_url_twice(env):
            assert f"transport '{transport}' not allowed" in stderr, (url, stderr)

        assert proxy_requests == []
        assert not ssh_log.exists()
    finally:
        proxy.shutdown()
        thread.join(timeout=5)
        proxy.server_close()

    bare = tmp_path / "bare.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], env=env, check=True)

    seed = tmp_path / "seed"
    subprocess.run(["git", "init", "-q", str(seed)], env=env, check=True)
    (seed / "f").write_text("x")
    subprocess.run(["git", "-C", str(seed), "add", "f"], env=env, check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(seed),
            "-c",
            "user.email=t@t",
            "-c",
            "user.name=T",
            "commit",
            "-q",
            "-m",
            "seed",
        ],
        env=env,
        check=True,
    )
    # A push to a bare path.
    subprocess.run(
        ["git", "-C", str(seed), "push", "-q", str(bare), "HEAD:main"],
        env=env,
        check=True,
    )
    # A fetch in the worktree seed's own shape: `remote add` then `fetch`
    # from a bare path, never a URL.
    fetch_dst = tmp_path / "fetch-dst"
    subprocess.run(["git", "init", "-q", str(fetch_dst)], env=env, check=True)
    subprocess.run(
        ["git", "-C", str(fetch_dst), "remote", "add", "origin", str(bare)],
        env=env,
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(fetch_dst), "fetch", "-q", "origin"],
        env=env,
        check=True,
    )
    # A clone from a `file://` URL.
    clone_dst = tmp_path / "clone-dst"
    subprocess.run(
        ["git", "clone", "-q", f"file://{bare}", str(clone_dst)], env=env, check=True
    )


def test_the_local_transports_land_under_a_forced_dubious_ownership(tmp_path):
    """`GIT_TEST_ASSUME_DIFFERENT_OWNER` is git's own switch for exercising
    the dubious-ownership check with no second uid needed. Every fresh path
    opened below by a different process needs the allowance
    `_isolated_git_env` writes. Without it, `check=True` raises
    `CalledProcessError` on the fatal."""
    env = _isolated_git_env(tmp_path)
    env["GIT_TEST_ASSUME_DIFFERENT_OWNER"] = "1"

    bare = tmp_path / "bare.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], env=env, check=True)

    seed = tmp_path / "seed"
    subprocess.run(["git", "init", "-q", str(seed)], env=env, check=True)
    (seed / "f").write_text("x")
    subprocess.run(["git", "-C", str(seed), "add", "f"], env=env, check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(seed),
            "-c",
            "user.email=t@t",
            "-c",
            "user.name=T",
            "commit",
            "-q",
            "-m",
            "seed",
        ],
        env=env,
        check=True,
    )
    # A push to a bare path.
    subprocess.run(
        ["git", "-C", str(seed), "push", "-q", str(bare), "HEAD:main"],
        env=env,
        check=True,
    )
    # A fetch in the worktree seed's own shape: `remote add` then `fetch`
    # from a bare path, never a URL.
    fetch_dst = tmp_path / "fetch-dst"
    subprocess.run(["git", "init", "-q", str(fetch_dst)], env=env, check=True)
    subprocess.run(
        ["git", "-C", str(fetch_dst), "remote", "add", "origin", str(bare)],
        env=env,
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(fetch_dst), "fetch", "-q", "origin"],
        env=env,
        check=True,
    )
    # A clone from a `file://` URL.
    clone_dst = tmp_path / "clone-dst"
    subprocess.run(
        ["git", "clone", "-q", f"file://{bare}", str(clone_dst)], env=env, check=True
    )


def test_the_forge_refusing_witness_lands_under_a_forced_dubious_ownership(
    tmp_path, monkeypatch
):
    """The forge-refusing witness's own local calls take the allowance too,
    so a later pin of `GIT_CONFIG_GLOBAL` there fails on the fatal."""
    isolated = _isolated_git_env

    def forced(path: Path) -> dict[str, str]:
        return {**isolated(path), "GIT_TEST_ASSUME_DIFFERENT_OWNER": "1"}

    monkeypatch.setattr(sys.modules[__name__], "_isolated_git_env", forced)
    test_the_base_image_declares_a_git_that_reaches_no_forge(tmp_path)


@pytest.mark.cell
def test_the_runner_has_an_interpreter_with_the_sdk_inside_a_repos_own_image():
    """The trap the base image alone cannot show: a repo's image puts its venv
    first on PATH, and `python` there has no claude_agent_sdk."""
    tag = image.build_cell_image(Path(__file__).resolve().parents[1])
    done = runtime.run_ephemeral(
        tag, [implement.PYTHON, "-c", "import claude_agent_sdk"]
    )
    assert done.returncode == 0, done.stderr


def _visible_cpus(tag: str, cpus: int) -> int:
    """What `nproc` reports inside a cell allocated `cpus`."""
    done = runtime.run_ephemeral(tag, ["nproc"], cpus=cpus, timeout_s=120)
    if done.returncode != 0:
        raise runtime.CellRuntimeError(f"nproc failed in {tag}: {done.stderr.strip()}")
    return int(done.stdout.strip().splitlines()[-1])


@pytest.mark.cell
def test_the_cell_sees_only_the_cpus_it_has():
    """The requirement §5.1 states, with the offset Appendix G measured."""
    assert _visible_cpus(image.BASE_TAG, 1) == 1 + runtime.CPU_OFFSET


def test_the_cell_image_is_named_for_the_repo(tmp_path):
    """A cell runs `saffron/cell:<repo>` (§5.1), never the toolchain-free base."""
    assert image.cell_tag(tmp_path / "thermal-edge") == "saffron/cell:thermal-edge"
    # A worktree directory name is not a legal tag.
    assert image.cell_tag(tmp_path / "joel+v0.5") == "saffron/cell:joel-v0.5"


def test_building_a_cell_image_without_a_dockerfile_is_an_error(tmp_path):
    with pytest.raises(runtime.CellRuntimeError):
        image.build_cell_image(tmp_path)


def _record_builds(monkeypatch) -> list[list[str]]:
    calls: list[list[str]] = []

    def _call(argv, timeout_s):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(runtime, "call", _call)
    return calls


def test_a_cell_image_build_rebuilds_the_base_first(monkeypatch, tmp_path):
    """A base built by hand once went stale: SA-0090's token fields in
    `agent_runner.py` reached no cell for three weeks (backlog b-5e443c)."""
    (tmp_path / ".saffron").mkdir()
    (tmp_path / ".saffron" / "Dockerfile").write_text("FROM saffron/cell-base:python\n")
    monkeypatch.delenv("SAFFRON_BASE_IMAGE", raising=False)
    calls = _record_builds(monkeypatch)
    image.build_cell_image(tmp_path)
    tags = [argv[argv.index("-t") + 1] for argv in calls]
    assert tags == [image.BASE_TAG, image.cell_tag(tmp_path)]
    base = calls[0]
    dockerfile = Path(base[base.index("-f") + 1])
    assert dockerfile.name == "cell-base.python.Dockerfile" and dockerfile.is_file()
    assert not any(a.startswith("--build-arg") for a in base)


def test_a_declared_base_image_reaches_the_base_build(monkeypatch, tmp_path):
    """A host with no registry names its own base (§5.1.2)."""
    (tmp_path / ".saffron").mkdir()
    (tmp_path / ".saffron" / "Dockerfile").write_text("FROM saffron/cell-base:python\n")
    monkeypatch.setenv(image.BASE_IMAGE_ENV, "local/debootstrap:24.04")
    calls = _record_builds(monkeypatch)
    image.build_cell_image(tmp_path)
    assert "--build-arg=BASE_IMAGE=local/debootstrap:24.04" in calls[0]
    assert not any(a.startswith("--build-arg") for a in calls[1])


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


@pytest.fixture
def isolated_git(monkeypatch):
    """No host git config reaches these repos, as SA-0255's witnesses do."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


def _repo(path: Path, origin: str | None) -> Path:
    """A committed repo at `path` with a `.saffron/Dockerfile`, and `origin`."""
    (path / ".saffron").mkdir(parents=True)
    (path / ".saffron" / "Dockerfile").write_text("FROM saffron/cell-base:python\n")
    _git(path, "init", "-q")
    _git(path, "add", "-A")
    _git(path, "-c", "user.email=t@t", "-c", "user.name=T", "commit", "-qm", "seed")
    if origin is not None:
        _git(path, "remote", "add", "origin", origin)
    return path


def test_two_git_worktrees_of_one_repo_build_one_cell_image(
    monkeypatch, tmp_path, isolated_git
):
    """Two git worktrees and their repo build one cell image, and a second
    repo builds its own (b-2bc0d5)."""
    store: set[str] = set()

    def _call(argv, timeout_s):
        store.add(argv[argv.index("-t") + 1])
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(runtime, "call", _call)
    main = _repo(tmp_path / "saffron", "https://github.com/o/thermal-edge.git")
    for name in ("joel+one", "wt-two"):
        _git(main, "worktree", "add", "-q", str(tmp_path / name))
        image.build_cell_image(tmp_path / name)
    image.build_cell_image(main)
    assert {t for t in store if t.startswith("saffron/cell:")} == {
        "saffron/cell:thermal-edge"
    }

    other = _repo(tmp_path / "other", "https://github.com/o/lattice.git")
    image.build_cell_image(other)
    assert {t for t in store if t.startswith("saffron/cell:")} == {
        "saffron/cell:thermal-edge",
        "saffron/cell:lattice",
    }


def test_the_cell_tag_reads_the_repo_name_from_every_origin_form(
    tmp_path, isolated_git
):
    """Each URL shape git writes names the same image. A name a tag cannot
    carry is made legal, and a repo with no origin keeps its own name."""
    forms = [
        "https://github.com/o/thermal-edge.git",
        "https://github.com/o/thermal-edge",
        "https://github.com/o/thermal-edge/",
        "git@github.com:o/thermal-edge.git",
        "git@host:thermal-edge.git",
        "ssh://git@github.com/o/thermal-edge.git",
        "/srv/git/thermal-edge.git",
        "/srv/git/thermal-edge.git/",
        "file:///srv/git/thermal-edge",
    ]
    for n, origin in enumerate(forms):
        repo = _repo(tmp_path / f"checkout-{n}", origin)
        assert image.cell_tag(repo) == "saffron/cell:thermal-edge", origin
    audit = _repo(tmp_path / "plain-audit", "https://github.com/o/audit.git")
    assert image.cell_tag(audit) == "saffron/cell:audit"
    pages = _repo(tmp_path / "plain-pages", "https://github.com/o/o.github.io.git")
    assert image.cell_tag(pages) == "saffron/cell:o.github.io"
    for n, origin in enumerate(["/srv/git/repo/.git", "https://host/o/.git"]):
        empty = _repo(tmp_path / f"empty-{n}" / "checkout", origin)
        assert image.cell_tag(empty) == "saffron/cell:checkout", origin
    odd = _repo(tmp_path / "plain", "/srv/git/joel+v0.5.git")
    assert image.cell_tag(odd) == "saffron/cell:joel-v0.5"
    lone = _repo(tmp_path / "lone", None)
    assert image.cell_tag(lone) == "saffron/cell:lone"


def test_an_origin_read_that_hangs_keeps_the_directory_name(monkeypatch, tmp_path):
    """A git that never answers times out at its bound, and the tag falls
    back to the directory name rather than stalling the cell's start."""
    bounds: list[float | None] = []

    def _hung(argv, **kw):
        bounds.append(kw.get("timeout"))
        raise subprocess.TimeoutExpired(argv, kw.get("timeout") or 0)

    monkeypatch.setattr(image.subprocess, "run", _hung)
    assert image.cell_tag(tmp_path / "stalled") == "saffron/cell:stalled"
    assert bounds == [image.ORIGIN_TIMEOUT_S]
