---
id: SA-0447
title: "The forge-refusing witness names no directory safe, so git's own dubious-ownership check can abort its local push before the claim's local half ever runs"
type: bug
priority: 3
estimated_lines: 85
estimate_measured: true
touches:
  - tests/test_image.py
forbidden:
  - DESIGN.md
  - CONTEXT.md
  - CLAUDE.md
  - README.md
  - pyproject.toml
  - uv.lock
  - .saffron/**
  - .claude/**
  - ontology/**
  - tests/ontology/**
  - docs/**
  - harness/**
  - records/**
  - hooks/**
  - images/**
  - saffron/**
  - tests/conftest.py
  - tests/test_proxy.py
  - tests/test_cli.py
  - tests/test_adopt_stack_layer.py
  - tests/test_ledger_fold_task.py
  - tests/test_witness_gate.py
  - tests/test_suite.py
  - tests/test_session.py
  - tests/test_parent_versions.py
  - tests/test_regate.py
  - tests/test_report.py
  - tests/test_record_refs.py
  - tests/test_record_routed.py
  - tests/test_record_migrate.py
  - tests/test_queued_specs.py
  - tests/test_scheduler.py
budget_usd: 15
max_attempts: 3
max_turns: 60
acceptance:
  - claim: >-
      The function `test_the_base_image_declares_a_git_that_reaches_no_forge`,
      defined at `tests/test_image.py:100`, builds its git environment at
      `tests/test_image.py:123-132`. That block strips every `GIT_` and
      `_PROXY` name from `os.environ`, then pins `HOME` to `tmp_path`, sets
      `GIT_CONFIG_GLOBAL` to the null device at `tests/test_image.py:130`,
      sets `GIT_CONFIG_NOSYSTEM`, and sets `GIT_TERMINAL_PROMPT`. No line in
      that range calls `git config` or writes a `safe.directory` entry.
      `tests/test_image.py:203-251` then runs nine git calls with
      `check=True` and no enclosing `try`, over four fresh paths under
      `tmp_path` named `bare.git`, `seed`, `fetch-dst`, and `clone-dst`.
      Those nine are `git init --bare`, a second `git init`, `add`, the
      explicit-identity `commit`, whose two `-c` flags sit at
      `tests/test_image.py:215-218`, `push`, at
      `tests/test_image.py:228-232`, a third `git init`, `remote add`,
      `fetch`, and `clone`. A host whose git treats one of those four
      paths' ownership as foreign meets
      `fatal: detected dubious ownership in repository at '<path>'` and
      exit status 128 on the first call that opens that path from a fresh
      process. Because that call passes `check=True`, the fatal surfaces as
      `subprocess.CalledProcessError` out of the test, rather than a pass or
      a controlled assertion failure, so the local-path half of the claim
      this witness carries goes unconfirmed. Measured on git 2.47.3 under
      `GIT_TEST_ASSUME_DIFFERENT_OWNER=1`, git's own switch for exercising
      this exact check with no second uid needed: both `git init` calls
      land regardless, `add` and `commit` meet the fatal whenever `seed` is
      not a listed `safe.directory`, `push` meets it on whichever of
      `seed` or `bare.git` is not listed, `remote add` and `fetch` meet it
      on `fetch-dst` when that is not listed, and `clone` meets it on
      `bare.git` when that is not listed, while `clone`'s own destination
      needs no listing, since `clone` creates it itself. Giving every one
      of the four paths a `safe.directory` allowance, through a
      `GIT_CONFIG_GLOBAL` naming a file this function writes in place of
      the null device, makes every one of the nine calls exit 0 under the
      same forced variable, measured the same way. The forge-refusal loop
      at `tests/test_image.py:149-194`, which never passes `check=True` and
      reads `done.returncode` and `done.stderr` itself, keeps seeing every
      one of the five URLs refused once this change lands.
    witness: tests/test_image.py::test_the_local_transports_land_under_a_forced_dubious_ownership
    positive_case: >-
      The same nine calls, run with `GIT_TEST_ASSUME_DIFFERENT_OWNER` unset,
      land with exit 0 today on an ordinary host, where the calling process
      already owns every path it opens. The gap this witness closes stays
      latent until something in the exec environment makes git treat one of
      these paths' owner as foreign, which is exactly what the forced
      variable stands in for.
    wrong_versions:
      - "`_isolated_git_env` keeps `GIT_CONFIG_GLOBAL` at the null device, so no call below meets any `safe.directory` allowance, and `add`, `commit`, `push`, `remote add`, `fetch`, and `clone` alike still meet the fatal."
      - "`_isolated_git_env` points `GIT_CONFIG_GLOBAL` at the written file, but the file holds no `safe.directory` entry, so the same six calls still meet the fatal."
      - "`_isolated_git_env` lists `seed` and `fetch-dst` safe but not `bare.git`, so `push`, `fetch`, and `clone`, every call that opens `bare.git`, still meet the fatal."
      - "`_isolated_git_env` lists `bare.git` and `fetch-dst` safe but not `seed`, so `add`, `commit`, and `push`, every call made inside `seed`, still meet the fatal."
      - "`_isolated_git_env` lists `bare.git` and `seed` safe but not `fetch-dst`, so `remote add` and `fetch`, every call made inside `fetch-dst`, still meet the fatal."
    covers:
      - set: the fresh local directories a missing allowance can still abort
        members:
          - member: "`bare.git`, opened by `push`, `fetch`, and `clone`"
            driven_by: "`_isolated_git_env` lists `seed` and `fetch-dst` safe but not `bare.git`, so `push`, `fetch`, and `clone`, every call that opens `bare.git`, still meet the fatal."
          - member: "`seed`, opened by every call made inside `seed`"
            driven_by: "`_isolated_git_env` lists `bare.git` and `fetch-dst` safe but not `seed`, so `add`, `commit`, and `push`, every call made inside `seed`, still meet the fatal."
          - member: "`fetch-dst`, opened by every call made inside `fetch-dst`"
            driven_by: "`_isolated_git_env` lists `bare.git` and `seed` safe but not `fetch-dst`, so `remote add` and `fetch`, every call made inside `fetch-dst`, still meet the fatal."
          - member: "`clone-dst`, which `clone` creates and populates itself and, measured, needs no listing of its own"
            driven_by: tests/test_image.py::test_the_local_transports_land_under_a_forced_dubious_ownership
      - set: the ways the allowance can miss every call at once
        members:
          - member: "`GIT_CONFIG_GLOBAL` left at the null device"
            driven_by: "`_isolated_git_env` keeps `GIT_CONFIG_GLOBAL` at the null device, so no call below meets any `safe.directory` allowance, and `add`, `commit`, `push`, `remote add`, `fetch`, and `clone` alike still meet the fatal."
          - member: the named file holding no `safe.directory` entry
            driven_by: "`_isolated_git_env` points `GIT_CONFIG_GLOBAL` at the written file, but the file holds no `safe.directory` entry, so the same six calls still meet the fatal."
---

## Context

`SA-0443` merged at commit `4200adc3`. It added
`test_the_base_image_declares_a_git_that_reaches_no_forge` to
`tests/test_image.py`, at line 100. A host-filed criterion probe ran in
this layer's own cell. It reports that witness raising
`subprocess.CalledProcessError` on the push call at
`tests/test_image.py:228-232`. It reports the same error under two of
`SA-0443`'s own `wrong_versions` for the local-transport half, and under
the merged, correct code. Every case ends with exit status 128. The
forge-refusal loop ahead of it, at `tests/test_image.py:149-194`, is
reported to finish first, so the failure sits in the local-path half
alone.

Read at `4200adc3`, `tests/test_image.py:123-132` builds the function's
git environment. Lines 123 through 127 strip every `GIT_` and `_PROXY`
name from `os.environ`. Lines 129 through 132 then pin `HOME` to
`tmp_path`, set `GIT_CONFIG_GLOBAL` to the null device at
`tests/test_image.py:130`, set `GIT_CONFIG_NOSYSTEM`, and set
`GIT_TERMINAL_PROMPT`. No line in that block calls `git config`. No line
writes a `safe.directory` entry. `tests/test_image.py:203-251` does
neither either. The commit call alone supplies something explicit beyond
that baseline: its two `-c` flags, naming `user.email` and `user.name`,
sit at `tests/test_image.py:215-218`. A freshly isolated `HOME` carries
no identity of its own, so that call must supply one. Nothing in
`tests/test_image.py:203-251` plays the matching role for ownership.
Every call in that range passes `check=True`, with no enclosing `try`.
That includes the push call the probe names.

This host also runs git 2.47.3. `GIT_TEST_ASSUME_DIFFERENT_OWNER` is
git's own switch, read by the same code path the dubious-ownership check
uses. Setting it to `1` makes git treat the current process as not the
owner of a repository it opens, with no second uid required. Measured
here with that switch set and nothing in `GIT_CONFIG_GLOBAL`: `git init`
and `git init --bare` on a fresh path each exit 0. A directory those two
calls create needs no allowance of its own for that creating call.
`add`, the identity `commit`, and `push`, run moments later inside
`seed` by a fresh process each, meet
`fatal: detected dubious ownership in repository at '<path>'` and exit
128. `remote add` and `fetch`, run inside `fetch-dst`, meet the same
fatal. `push` and `fetch` and `clone` meet it again on `bare.git`. One
file, naming `[safe]` then `directory = *`, read through
`GIT_CONFIG_GLOBAL`, clears every one of those calls. That holds
under the same forced condition, measured the same way.
`clone`'s own destination needs no entry of its own either way, since
`clone` creates and populates it in one call. The forge-refusal loop's
own assertions, at `tests/test_image.py:149-194`, never read
`safe.directory` and stay unchanged by any of this.

This spec does not establish that dubious ownership is what the probe's
own cell met. The probe's report calls that reading plausible, not
confirmed. It establishes three things instead. The witness supplies no
defence against the one git-internal check that produces this exact
symptom on this host: identical fatal text, identical exit 128,
regardless of the code under test. git ships a switch for exercising
that check on this host alone, with no second uid and no dependence on
the probe's own cell. Closing the gap costs one written config file and
leaves the rest of the witness's claim exactly as written.

## Problem

Give `test_the_base_image_declares_a_git_that_reaches_no_forge`'s own git
calls an explicit `safe.directory` allowance, covering every fresh path
they open from a process other than the one that created it. Its commit
call already supplies an explicit identity the same way, rather than
relying on whatever a bare `HOME` happens to carry.

1. Factor the environment construction at `tests/test_image.py:123-132`
   into a module-level helper, `_isolated_git_env(tmp_path)`. It returns
   the same stripped and pinned dictionary the function builds today.
   One line differs: `GIT_CONFIG_GLOBAL` names a file this helper writes,
   in place of the null device. That file holds `[safe]` then
   `directory = *`, and nothing else. Keep `GIT_CONFIG_NOSYSTEM`,
   `GIT_TERMINAL_PROMPT`, and the `HOME` pin exactly as they stand today.
   A host's own `url.<base>.insteadOf` must still reach no call built
   from this dictionary, the reason the null device was chosen in the
   first place.
2. Call the helper from `test_the_base_image_declares_a_git_that_reaches_no_forge`,
   in place of its inline block. Leave everything after it unchanged: the
   forge-refusal loop, the local-transport calls, every assertion.
3. Add a new test, `test_the_local_transports_land_under_a_forced_dubious_ownership`,
   as this criterion's witness.

## Out of scope

- Confirming the probe's own cell's exact mechanism. This spec leaves
  that unestablished. See Context above. The fix here defends against
  one specific, reproducible failure class. That class matches the
  probe's own symptom on this host. It is not a root cause diagnosed
  in that one cell.
- The Dockerfile. `images/cell-base.python.Dockerfile` declares nothing
  this spec touches. `SA-0443`'s own claim about `GIT_ALLOW_PROTOCOL`
  stays unchanged.
- `test_the_base_image_s_git_refuses_https_before_opening_a_connection`
  and the base image's own `RUN` step, both out of scope too. Neither
  opens a path this spec's gap concerns. Both run inside a live
  container, where no bind-mount ownership question this spec raises
  applies the same way.
- `tests/conftest.py`'s own fixtures. They cover the suite on the host
  and set no `safe.directory` of their own. This spec's allowance stays
  local to the one function that needs it, not a suite-wide default.
- A `safe.directory` entry anywhere outside this function's own isolated
  environment. Its own `GIT_CONFIG_GLOBAL` names the written file alone.
  No other test reads it, and no process outside this function's own
  calls reads it either.

## Notes for the agent

**The shape measured, git 2.47.3.** Set nothing in `GIT_CONFIG_GLOBAL`
and set `GIT_TEST_ASSUME_DIFFERENT_OWNER=1`. `git init` and
`git init --bare` on a fresh path each exit 0. `add` and the identity
`commit` on that same path run moments later, each its own process.
Either one exits 128 with the dubious-ownership fatal, unless that path
is listed. `push`, `fetch`, and `clone` behave the same way for
whichever path each one
opens that is not its own call's working directory. A single file naming
`[safe]` then `directory = *`, read through `GIT_CONFIG_GLOBAL`, clears
every one of the nine calls. `clone`'s own destination needs no entry
either way: `clone` creates that destination itself, in the same call
that opens it.

**Why a wildcard rather than four literal paths.** A wildcard is one
line. It covers whichever of the four fresh directories a given run
opens from outside its own call. Naming each path on its own buys
nothing here: the file is written fresh per test, and nothing else reads
it.

**Formatting.** The new test's identity `commit` call likely needs the
same multi-line argument list `ruff format` already gives the original,
at `tests/test_image.py:210-226`.

**No `retired_first`.** Nothing here narrows what any other test's
environment must supply. The helper is new. Only the one function
`SA-0443` added calls it.
