# Saffron — System Design

An agentic software factory: spec files in, reviewed pull requests out, running unattended overnight on one Mac.

**Status:** rev 25: **a refusal reaches only as far as its reason**. The appendices moved into `docs/appendices/` as records with their letters intact. This document keeps §0 to §11 and two indexes rendered from them (Appendix U, principle 62). Prior: rev 24: **a check that runs only on fixtures verifies the check, not the subject**. N5's derivation-chain query ran only against hand-authored graphs, so no merged change was ever its subject. The emitter is reopened on `ontology/RATIONALE.md`'s own revisit clause, under a decision rule stated before the run (Appendix T, principle 61). §1.4 is untouched: no scheduling decision reads a triple. Prior: rev 23: **a threshold that names one cause is read as naming the only cause**. `CLAUDE.md`'s ~200-line budget named one remedy, promote to a gate. The overflow it kept firing on was reference the tree already states (Appendix S, principle 60). §8 orders the cut. Prior: rev 22, **a style rule limits growth, and never exempts a whole file**. Saffron's own prose now has a blocking `prose` gate and an advisory `terms` gate (Appendix R, principle 59). No file can gain hits of any rule, and existing prose stays as written. Prior: rev 21, **the verdict of record leaves the implementer's container**. The final gate suite and every critic lens ran in the container the implementer had spent the repair loop in as root. PACKAGE's re-verification, the one check outside it, was skipped on an unmoved base as "provably redundant". PACKAGE now re-verifies every packaged commit. The lenses move to a critic cell rebuilt from the exported patch (§5.4 to §5.7, Appendix Q, principle 58). `SA-0086` to `SA-0089` build it. Prior: rev 20: the vocabulary covers the design record as well as the run record. `CONTEXT.md` §11 named the genres a decision here is written in, and nothing carried them. `factory:Principle` and `factory:RevisionAppendix` now do, with shapes as their readers and `DESIGN.md`'s generated principle index as the surface that renders from them (Appendix P). What §9's v2.5 closed is **the emitter**, the ledger→RDF projection. The emitter is deferred rather than finished. `ontology/RATIONALE.md` carries its own revisit clause, and the emitter question will be asked again. "`ontology/` is a completed project" was shorthand for that verdict plus Appendix O's. The phrase read as a third and wider decision that neither verdict made (principle 57). §1.4 is untouched: no shape controls execution, and the design record projects from no §4.1 table. Prior: rev 19: the vocabulary is authoritative for the run record's closed sets and generates them: `CONTEXT.md`'s enumerations and the shapes' `sh:in` lists render from `ontology/factory.ttl`, so a set declared in one place reaches all three (§4.6). Two shape lists stay hand-maintained because the vocabulary cannot imply them: `CoreGateBlockingShape`'s blocking levels and `TaskShape`'s `endedInState` superset. A test names the file when one is forgotten. **And Appendix O's spike ran and closed §1.4**. The refusal predicate, built as shapes against the Python, answered *no* on questions 1 and 4. So §1.4's bullet stands, and no scheduling decision reads a triple. (Rev 20 narrows what that sentence originally claimed. The sentence said `ontology/` was a completed project, and neither verdict decided that.) Two corrections landed with the spike's result. The appendix's premise that the predicate is "pure set containment" is wrong, because four of its eight refusals are glob matching. The spike's own first claim, that glob matching is inexpressible in SHACL, was false and is retracted (Appendix O *The result*, `docs/evidence/2026-09-04-refusal-predicate-two-arms.md`). A fourth defect the modelling found: `MERGE_TRAIN` is a state §3.3 shows a task entering and `scheduler.py` reads twice, and it is in neither `CONTEXT.md` nor the vocabulary. Prior: rev 18 `SA-0001` built and answered: five queries, five SQL equivalents, do not build the emitter (`ontology/RATIONALE.md`). The vocabulary is gated by `shacl` and cross-checked against `CONTEXT.md`'s closed sets. The *operational* question the RATIONALE never tested is stated in Appendix O and left to a spike. §1.4's bullet stands until that spike runs. Prior: rev 17 the first night's scheduler decided against the queue that exists rather than the deep one §4.2 is written for (§4.2.1). Rev 17 also corrected §6's ranking against the real ledger after the ranking sorted a sustained blocker last (`docs/evidence/2026-08-25-morning-queue-from-real-rows.md`). Prior: rev 16 the tree a task is cut from and the executables that judge it are both host-supplied. That closed the two trust boundaries backlog items 11 and 12 left open (Appendix N). Prior: rev 15 the cell moved off the API key onto a Claude Code subscription token. Rev 15 also corrected the ceiling reasoning against a measured run (`docs/evidence/2026-08-21-subscription-turn-accounting.md`, Appendix M). Rev 14 the critic built and measured against a known-bad diff (Appendix L). Rev 13 three tasks run, one reviewed, and the review said no (Appendix K). Rev 12 v0.5 run against a live model (Appendix J). Rev 11 v0.5 built and reviewed (Appendix I). Rev 10 the cell runtime chosen by spike (Appendix G). Rev 2 post adversarial review (Appendix A). Rev 3 factory ontology (Appendix B). Rev 4 repo-agnostic (Appendix C). Rev 5 prior art (Appendix D). Rev 6 vocabulary corrections (Appendix E). Rev 7 read-through defects (Appendix F). Rev 8 cell runtime named (Appendix G). Rev 9 v0 built and replayed (Appendix H)

**Companion document:** `CONTEXT.md`, the controlled vocabulary. It is authoritative for what words mean. This document is authoritative for what the system does. Where they disagree, one of them has a bug.
**Scope:** language- and stack-agnostic. Saffron develops *any* repo that can satisfy the gate contract (§5.4). First repo is Saffron itself. `thermal-edge` is the first external one.

> **Section numbers are an API.** `.saffron/specs/` cites this document by section (`SA-0001` references §4.1, §5.1, §5.6, §7.1, §8, §11, N5). Numbering is therefore held stable across revisions. New material is added as subsections, never by renumbering.
**Author of record:** Joel · Aug 2026

---

## 0. The one-paragraph version

Saffron is a Python orchestrator that reads spec files committed to a target repository. It assigns each spec to an isolated containerized agent working in its own git worktree. It drives that agent through a hard gate loop until the change is objectively green. It subjects the resulting diff to an adversarial reviewer that tries to prove it wrong. It packages everything into a pull request plus a one-line verdict in a morning queue. Joel merges. Nothing else merges.

The important inversion: **the product of this factory is not code, it is a reviewable artifact.** Code is cheap now. Your attention is the scarce resource, and every decision below is ultimately about spending less of it per accepted change. That principle also disqualifies designs that move work back onto you. See §5.2, where the principle kills the most obvious version of scope control.

---

## 1. Requirements

### 1.1 Functional

| # | Requirement |
|---|---|
| F1 | Discover spec files in a target repo, validate them against a schema, and enqueue them as tasks |
| F2 | Execute tasks unattended in batches (nightly), respecting dependencies and file-conflict sets |
| F3 | Isolate each task: own branch, own filesystem, own database, own process |
| F4 | Enforce hard verification gates. Let the agent self-repair against gate output for a bounded number of attempts |
| F5 | Run an independent adversarial review of the final diff before anything reaches the human queue |
| F6 | Produce a PR per task carrying spec, plan, gate results, findings, and cost |
| F7 | Present a single morning index across the whole batch |
| F8 | Re-verify on merge, not only in isolation |
| F9 | Record every run durably: transcripts, tool calls, gate output, spend |
| F10 | Reclaim resources from killed, crashed, and orphaned tasks without operator intervention |
| F11 | Operate on any repository, in any language, via a declared contract: **onboarding a repo requires no change to Saffron's source** |
| F12 | Run a batch spanning multiple repos, sharing one concurrency pool and one budget |

### 1.2 Non-functional

| # | Requirement | Target |
|---|---|---|
| N1 | Unattended safety | Zero writes to real infrastructure, prod DB, or remote `main`, enforced structurally, not by prompt or by in-agent hook |
| N2 | Bounded spend | Per-attempt, per-task, and per-batch USD ceilings. Each is a hard stop, enforced host-side against reported spend (§4.1). Under a subscription those dollars are notional, so the ceiling that binds is the provider's rate limit. The runtime reports `RateLimitInfo`, and a `rejected` window is the terminal state `RATE_LIMITED`, never `EXHAUSTED`. A provider limit and a task that could not pass its gates are different outcomes (§3.3, §5.1) |
| N3 | Bounded time | Batch completes inside the sleep window (~8h) or is killed and reclaimed cleanly |
| N4 | Throughput | 3 concurrent tasks on a 32GB M-series Mac, and 6–12 accepted PRs per week. K on a Linux host VM is unmeasured (ADR 10) |
| N5 | Auditability | Any merged change reconstructible from stored artifacts alone, expressed as a derivation-chain query so it is checkable rather than asserted (§4.6) |
| N6 | Operability | Single operator, zero standing services beyond the cell runtime. `saffron` is one CLI. ADR 10 reads "single" as one per deployment |
| N7 | Recoverability | Crash mid-batch resumes without losing completed work or leaking disk |
| N8 | Onboarding cost | A new repo is productive after writing one `.saffron/` directory. Target: an afternoon, not a Saffron release |

### 1.3 Constraints

- One machine (Mac, where every container runtime is a Linux VM), one operator, part-time attention.
  ADR 10 widens this. A deployment also runs on a Linux host VM, and each deployment keeps one operator.
- **Saffron's harness is Python. The repos it works on are any language.** These are unrelated facts and the design must not let them become related.
- API auth must reach a container without leaking any target repo's credentials into it.
- **The generality is aspirational until proven.** The first two repos (Saffron, `thermal-edge`) are both Python. The language seam will be *designed* long before it is *exercised*. §7's "premature generality" row exists because of this, and §9 treats the third repo as the real test.
- **Every container runtime on macOS is a VM, and the VM is one per cell**. The runtime is `apple/container`, settled in rev 10 by the spike in Appendix G. Bind-mount I/O is slow, host firewall rules do not see container traffic, and no runtime can pin a container to a physical core. A per-cell VM means there is no single fixed memory allocation to divide by K. It also means the guest's visible core count is structural rather than declared. Several design decisions below fall out of these facts.

### 1.4 Explicit non-goals for v1

- Multi-tenant / multi-user. One operator.
  ADR 10 narrows this. Each deployment has one operator, and another operator deploys their own engine.
  A hosted service that runs other operators' repos stays refused.
- Autonomous merge. Never, at any version.
- Cloud runners. Local only until throughput binds.
  ADR 10 withdraws this. A laptop host binds before throughput does, so a Linux host VM is a supported deployment.
  A deployment inside a target repo's CI stays refused. It would hold the credential beside branches that cells write.
- Agents writing their own specs from a roadmap. That is v3, and it is the part most likely to waste money.
  ADR 7 narrows this, at the operator's request of 2026-09-23. A stack batch writes a follow-up spec only from a finding the host qualified, one generation deep.
  It also revises a queued spec, but only for a witness or buildability blocker.
  The money reason still holds, so one generation and a bound on revision rounds limit it. Qualification is the seam.
  §3.4 narrows it again, at the operator's request of 2026-10-07. `saffron draft` writes a spec from one item the operator names.
  The operator chooses the item and merges the spec, so no roadmap is read and nothing chooses work.
- A bespoke diff viewer. GitHub already built the best one you will ever have (§6).
- An ontology-*driven* orchestrator. The factory ontology (§4.6) **describes** the run record. It never controls execution. SHACL shapes validate the projection. They do not gate state transitions, and no scheduling decision reads a triple. (Stands for v1. The spike that could reopen it ran and left it standing. Appendix O's rule closed the question on 2026-09-04, `docs/evidence/2026-09-04-refusal-predicate-two-arms.md`.)
- Publishing the vocabulary at a resolvable IRI, or `owl:imports` of external ontologies at run time. Cells have no network (§5.1). External vocabularies are vendored and committed.
- **Language auto-detection, or a plugin system.** A repo declares what it is. Saffron does not sniff for a `package.json`. Declaration is one file the repo owner writes once. Detection is a heuristic that fails silently on the tenth repo.
- **A gate marketplace / shared gate library.** Gates are shell programs in the repo. Copy-paste between repos beats a dependency for the first ten repos, and probably forever at this scale.

This list is a **living refusal record**, not a one-time scoping exercise. Each entry gets what it costs: the thing refused, why, and which existing seam covers it instead. The failure mode it guards against is specific. It is the default trajectory of any personal tool: *a factory accretes one knob per bad night*. A written refusal turns the fifth time you want a feature into a link rather than an argument with yourself at 7am. Adding to this list is a normal outcome of a morning review, and so is deleting from it when a refusal stops being right.

---

## 2. High-level architecture

```
┌──────────────────────────────────────────────────────────────────────────┐
│  ANY TARGET REPO   (saffron · thermal-edge · …)                          │
│                                                                          │
│   .saffron/                                                              │
│     specs/         XX-0001-….md                   ← unit of work         │
│     policy.yaml    gate roles, budgets, protected paths, thread_env      │
│     gates/         executables emitting the gate JSON contract (§5.4)    │
│     Dockerfile     cell image; FROM a saffron base                       │
│   CLAUDE.md        standing agent instructions (the learning surface)    │
└────────────────────────────────┬─────────────────────────────────────────┘
                                 │ git (local bare mirror, no network)
                                 ▼
┌──────────────────────────────────────────────────────────────────────────┐
│  SAFFRON CONTROL PLANE   (host process, Python, one per operator)        │
│                                                                          │
│   intake ─▶ gc ─▶ scheduler ─▶ supervisor ─▶ gate runner ─▶ packager     │
│      │                 │            │            │             │         │
│   validate      conflict sets   run/kill    HOST-INVOKED    PR + index   │
│                 dep DAG        containers   deterministic                │
│      ▼                                                                   │
│   ledger (SQLite)  +  batch tree (~/.saffron/batches/…, plain files)     │
└────────────────────────────────┬─────────────────────────────────────────┘
                                 │ exec / stdio
              ┌──────────────────┼──────────────────┐
              ▼                  ▼                  ▼
     ┌─────────────────┐  ┌──────────┐  ┌──────────┐
     │  CELL #1        │  │ CELL #2  │  │ CELL #3  │  ← one container per task
     │                 │  └────┬─────┘  └────┬─────┘
     │  /work worktree │       │             │
     │  fixture svcs   │       │             │
     │  agent proc     │       ▼             ▼
     │  no credentials │  ┌───────────────────────────┐
     │  no default rte ├─▶│  egress proxy (allowlist) │──▶ api.anthropic.com
     └─────────────────┘  └───────────────────────────┘    (and nothing else)
```

Three planes, deliberately separated:

- **Control plane** (host, trusted): decides *what* runs, *when*, and *whether the result is acceptable*. Holds all state. Runs the gates. Never executes model-authored code.
- **Cells** (containers, untrusted): where agents and their code execute. Assume everything inside is adversarial.
- **Ledger + batch tree** (host, append-mostly): the audit trail.

The single most important line in this document: **a cell is untrusted, and "untrusted" means every control that matters lives outside it.** Concretely, four controls hold regardless of agent cooperation. There are no target-repo credentials in the container. The agent's own API key is the one exception, and §5.1 states that exception as part of the rule rather than beside it. There is no default route except through an allowlisting proxy. The only git remote is a local bare mirror. The gate runner is invoked by the host and reports to the host. Prompts and in-agent hooks are *inside* the cell. They shape behavior and reduce wasted turns, but they are not the boundary and must never be counted as one (§5.3).

### 2.1 The core/repo boundary

Saffron is repo-agnostic, which is a claim that only means something if you can say where the knowledge lives. The rule:

> **Saffron knows about diffs, git, containers, budgets, and the shape of a gate result. It knows nothing about languages, test runners, package managers, or databases. Everything in the second list lives in the target repo's `.saffron/` directory.**

The consequence is F11: **onboarding a repo touches zero lines of Saffron.** If adding a Rust project requires a `rust.py` in the orchestrator, the boundary has already failed.

| Concern | Owner | Why |
|---|---|---|
| Spec schema, task state machine, scheduler, budgets | **Core** | Universal: nothing language-shaped about a dependency edge |
| Worktree, bare mirror, branch/PR mechanics | **Core** | git is git |
| Cell lifecycle, network policy, resource limits | **Core** | Containers are containers. The runtime hides behind one module (Appendix G) |
| `scope`, `size`, `secrets` gates | **Core** | Operate on the diff as text and paths, with no language knowledge needed |
| `integrity` gate logic | **Core**, patterns from repo | "Was a suppression added, gate config edited, or a spec cited that does not exist?" is universal. *What a suppression comment looks like* is not |
| REVIEW's inert-edit refusal | **Core** logic, patterns from repo | "Does this edit remove nothing and add only lines that run nothing?" is universal. *What such a line looks like* is not, so it reads the repo's `probes.inert` patterns (`SA-0396`) |
| `census` gate | **Core** | Subtracts two lists of names the repo's `tests` gate already reported. It reads a gate result and invokes nothing |
| `criteria` gate | **Core** | Judges each declared witness against the same two reported lists. It reads a gate result and invokes nothing |
| `revert` gate | **Core** logic, the repo's `tests` gate as runner | The sanctioned exception below: core re-invokes a declared gate, it does not run a tool |
| `witness` gate | **Core** logic, patterns from repo, the repo's `tests` gate as runner | Runs `revert`'s exception. What a constant or a test's text looks like is not universal, so a constant mutant reads the repo's `witness:` patterns (§5.4.1) |
| `format`, `lint`, `types`, `tests`, `no-network` | **Repo** | Executables satisfying the gate contract |
| Cell image, services (DB, cache, …), fixtures | **Repo** | `.saffron/Dockerfile` and a declared service list |
| Risk-elevation paths, protected paths | **Repo** | `policy.yaml` |
| Standing agent instructions | **Repo** | `CLAUDE.md` |

Saffron ships thin base images (`saffron/cell-base:python`, `:node`, …) carrying the agent runtime, git, and nothing else. **There is no gate-runner shim**. That phrase survived four revisions describing a component that was never built and turned out not to be needed. The host `exec`s the repo's gate executables directly through the runtime, so there is nothing for a shim to do (Appendix I). A repo's `.saffron/Dockerfile` starts `FROM` one of those and installs whatever it needs. Saffron never installs a toolchain on a repo's behalf.

**The seam to watch.** Most core gates are core because they read the diff rather than run the code. That is not a coincidence and it is worth protecting: every time a proposed core gate needs to *execute* something in the repo, it belongs on the repo side of the line. And before reaching for `revert`'s exception, ask the cheaper question first: *does a gate the repo already declares produce this data*? `census` needed collected test names and got them by adding a field to a result that was already being returned. That is not an exception to the boundary at all.

`committed` (§5.4) is the nearest thing to a counter-example so far: reading `git status` inside the cell widens core's in-cell git surface past the `git diff` it already ran. The boundary holds only because the gate itself stays a pure function over a list of paths. The host runs a git command it already knows how to run. Nothing in the check knows or asks what any of those paths contain.

**The one sanctioned exception is `revert` (§5.4), and the shape of the exception is the real rule**. `revert` does run something, but what it runs is a gate the repo already declared. That gate is invoked through the same JSON contract as every other gate, with one extra argument. Core still knows nothing about the toolchain: it knows only that a `tests` gate exists and that the contract obliges it to accept a test subset. So the rule is not "core never executes". The rule is **core invokes declared gates, never tools**. Any future core gate that wants to run something must fit that shape or move to the repo side. The rule is stated positively because the absolute version was false the moment `revert` was added. A rule with an unstated exception is an abandoned rule.

The moment core code branches on language, the boundary is gone and you have a monolith with a config file.

---

## 3. The unit of work: spec files

### 3.1 Where specs live — and why

Specs live in the **target repo**, at `.saffron/specs/`, not in Saffron.

| | Specs in target repo (chosen) | Specs in Saffron |
|---|---|---|
| Spec travels with the code it changed | ✅ git history shows asked-vs-built | ❌ split-brain |
| Multi-repo factory | ✅ Saffron stays generic | ❌ Saffron accumulates repo knowledge |
| Spec references code paths | ✅ same tree, checkable | ❌ stale references |
| Merge noise in target repo | ❌ specs churn alongside code | ✅ clean |
| Saffron can improve itself | ✅ point it at `~/Code/saffron` | ✅ |

The merge-noise cost is real but small, and it buys the thing that matters at review time: opening a PR and seeing the original ask, verbatim, in the same tree.

### 3.2 Spec format

Markdown with YAML frontmatter. Machine-checkable header, human-written body. The schema is core. Everything it references (paths, gate names, risk paths) is the repo's. The example below is from one repo's `.saffron/specs/` and is illustrative. A Rust repo's spec has identical structure and different nouns.

```markdown
---
id: TE-0142
title: NWS forecast ingest has produced no rows since 2026-08-11
type: bug                       # feature | bug | refactor | test | docs | chore
priority: 2
depends_on: [TE-0139]           # satisfied at READY_FOR_REVIEW, see §4.2
envelope:                       # outer bound for DIAGNOSE; required for bugs
  - src/thermal_edge/**
  - tests/**
touches:                        # optional for bugs — agent proposes, you ratify (§5.2)
forbidden:                      # denied at the plan checkpoint and by `scope` — below
  - alembic/versions/**
budget_usd: 12                  # best-effort; the enforceable ceiling is the batch's (§4.2.1)
max_attempts: 4
max_turns: 60                   # per-turn ceiling; the flags override all three
risk: standard                  # standard | elevated (§5.6)
---

**`budget_usd` is a best-effort bound, and saying so here is backlog item 44's decision rather than an apology.** The supervisor gates each attempt on what has been spent *so far*, and an attempt's cost is not knowable until it ends — nothing caps it but `max_turns` times the per-turn cap — so a task admitted under its ceiling can finish over it by up to one whole attempt. Measured at 67% on `SA-0059`: $26.75 against a $16 ceiling, the last attempt admitted at $12.64 and costing $14.11 by itself (`docs/evidence/2026-09-06-an-attempt-is-the-overshoot-bound.md`). The 6.5% this paragraph used to cite, on `SA-0031`, was one turn's overshoot — a true measurement of the wrong unit (backlog item 73). Charging a worst-case estimate instead would mean *guessing* the bound, which is the defect item 56 argues against for size predicates and is worse here: a guess that refuses a legitimate attempt costs more than the overshoot it prevents. **The enforceable ceiling is the batch's, checked between tasks** (§4.2.1), because between tasks nothing is mid-flight — which is exactly why a bound holds there and cannot inside a turn. Strictly the batch's bound is best-effort too, since it admits a task on that task's *declared* ceiling: a night can end at most one task's overshoot above its budget. Bounded by one overshoot rather than unbounded is the whole distinction. Unattended, one task running $10.75 over is not the exposure; a night spending unboundedly is.

**`forbidden` and `protected` bind both the plan and the diff, and this paragraph has been wrong in each direction once.** It said they bound the diff until `SA-0011` leaned on it; it said they bound only the plan until `SA-0024` closed that. Three places read them now: `agents/artifacts.py` rejects a plan whose *declared* `files_to_change` matches one, `agents/context.py` prints them into the prompt, and the `scope` gate (§5.4) fails any changed file matching either — independently of `touches`, under its own `forbidden` and `protected` failure codes.

The gap this used to leave was narrow and real: a `touches` broad enough to contain a `forbidden` path (`touches: ["saffron/**"]`, `forbidden: ["saffron/cell/**"]`) passed `scope`, and nothing else looked — a plan that declared the edit was caught, a plan that did not was not. `SA-0024` closed it, for the reason `integrity`'s exemption paragraph (§5.4) reasons about the same shape: **a check that fires on a declaration is not a check that fires on a diff.**

**A spec cannot introduce the frontmatter it is written in.** `Spec` sets `extra="forbid"`, so a spec declaring a key its own task adds is refused at intake as malformed — the first spec to use a field can never be the one that builds it. The standing answer is a fixture in the same change, asserted by one acceptance criterion. Found by `SA-0011`, whose first draft declared the key it was proposing and would have been refused by the factory it was written for.

## Context
`forecast_raw` has received no rows from any of the three providers since
2026-08-11. The sync job logs success. Ops note: docs/ops/2026-08-11-gap.md.

## Problem
State the observable defect, not the suspected cause.

## Acceptance criteria
- [ ] A regression test exists that fails on the current `main`
- [ ] `forecast_raw` receives rows for all ERCOT zones over a 48h backfill
- [ ] The silent-success path is removed: ingest raises on zero-row responses
- [ ] No change to the `forecast_raw` schema

## Out of scope
Kalshi sync errors. Portfolio snapshot staleness. Separate specs.

## Notes for the agent
Fixtures in `tests/fixtures/nws/`. Do not hit the live NWS API; use the
recorded cassettes. Timescale hypertable — watch chunk boundaries on backfill.
```

Design notes:

- **`envelope` vs `touches` is the central fix in rev 2**. For features and refactors you know the blast radius, so you write `touches` directly and it is enforced from the start. For **bugs you do not know the blast radius: that is what a bug is**. Requiring you to declare it means you must diagnose before the agent does. That inverts the entire economics (you do the expensive part, and the agent types). So for bugs you declare a loose `envelope`, the DIAGNOSE phase proposes a `touches` set inside it, and you ratify that in one click (§5.2). Hard scope enforcement survives. Human pre-diagnosis does not.
- **`touches`, once fixed, is load-bearing.** It feeds the conflict-set scheduler (§4.2) and the `scope` gate (§5.4). An agent that wanders outside it fails mechanically.
- **Acceptance criteria are checkboxes** because the packager renders them into the PR body as a checklist, and the critic is handed them as its rubric.
- **"Out of scope" measurably reduces sprawl.** Agents are eager. Naming the adjacent broken things stops them from opportunistically fixing three of them in one unreviewable diff.
- **No `estimated_diff_lines`.** A self-reported number from the model being gated is not a gate. Size is enforced post-implementation where it is measurable, and at plan time via `len(files_to_change)`, which is checkable against `touches`. One exception is by design. A spec's author can declare `estimated_lines` in its frontmatter. Intake checks its type. The host-side `driver.py check` reads its value to ask for a split before a cell is paid for. `run_task` appends it to the spec body that IMPLEMENT, REVIEW and REBUT read, so the plan turn sees the author's figure in lines (`SA-0185`). No cell gate reads it, so it is not a number from the model being gated (`SA-0129`, #502). The plan's own `estimated_lines` is advisory except at `elevated`, where the plan checkpoint refuses a plan it prices over the ceiling.
- **`history` declares that a change's subject is history.** It is optional and takes a `command` and a boolean `batches`, false by default. A cell's own ledger holds only its own task. Code that reads history can pass every witness there and fail over the real ledger. `SA-0107` kept 1 of 76 merged tasks over a ledger copy, and every witness passed (b-a8270f). REVIEW runs the command for such a spec in a Gate-only cell, never on the host (§5.7, `SA-0272`). The host snapshots the ledger under `~/.saffron/history` and mounts the snapshot read-only. The host's mirrors are mounted read-only too. With `batches`, the batch tree itself is one more read-only mount, never copied. `SAFFRON_HISTORY_HOME` names a home holding a writable copy of the mount's `ledger.db`, with the batch tree linked read-only. The copy exists because `Ledger` writes on open. In it, each repo's `mirror_path` names its mirror under the mount, since the projection reads a mirror by that path. The ledger is Saffron's own record, not target-repo live data, so §5.1's rule that live data means an attended task does not reach it. A history cell sees every repo's rows, and that is accepted. A command such as `python -m saffron.cli --home "$SAFFRON_HISTORY_HOME" chains` reads it. Every lens is shown the command's exit and both streams (§5.5), and `history.json` in the task directory records them.
- **A spec can declare `schema_version`.** One that declares none reads as version 1. Intake refuses any other value, and the refusal names the versions the engine reads. ADR 10 makes `.saffron/` an interface other operators write against, so a file written for a newer engine is refused rather than half read (`SA-0283`).

### 3.3 Task state machine

```
  DRAFT ──▶ QUEUED ──┬─(bug)──▶ DIAGNOSING ──▶ SCOPE_REVIEW ──▶ (you: 1 click)
                     │                              │
                     └─(other)─────────────────────▶│
                                                    ▼
                                          IMPLEMENTING (plan checkpoint inside)
                                                    │
                                          PLAN_REJECTED ──▶ (you)
                                                    │
                                                    ▼
                                            GATING ⇄ REPAIRING ──▶ EXHAUSTED
                                                    │                  ▲
                                                REVIEWING              │  gates red after
                                                    │                  │  rebuttal, or REBUT
                                                REBUTTING ─────────────┘  cut short by a pool
                                                    ▼
                                          READY_FOR_REVIEW ──▶ (you)
                                                    │
                          ┌─────────────────────────┼──────────────────────┐
                          ▼                         ▼                      ▼
                      APPROVED             CHANGES_REQUESTED           REJECTED
                          │                         │                      │
                     MERGE_TRAIN               (re-queue)              LEARN (§8)
                          │
                   MERGED / MERGE_FAILED

  ORPHANED ◀── any state, on crash/kill; reclaimed by `saffron gc` (§4.5)
              also IMPLEMENT's first bound cut with nothing committed (§4.5)
              Leaves for `READY_FOR_REVIEW` when `saffron adopt`'s
              re-gate of a by-hand pull request's head is green (`SA-0429`)
              Leaves for `MERGED`, when `reconcile` reads a merge of a
              pull request the row carries (`SA-0462`)

  PREFLIGHT_FAILED ◀── the baseline suite errored: the toolchain is broken, not
                       the code, and no model call has happened yet (§5.4)
                       Also a preflight check that refused the start before
                       any cell existed, such as N1's host probe (§5.1)
  NOT_IMPLEMENTED  ◀── IMPLEMENT produced no commit. Measured, never reported —
                       a dead seam here would have returned an earned state.
                       Leaves for `MERGED`, when `reconcile` reads that a
                       pull request `saffron adopt` attached merged (`SA-0264`).
                       Also for `READY_FOR_REVIEW`, when `saffron adopt`'s
                       re-gate of that pull request's head is green (`SA-0313`)
  GATE_ERROR       ◀── a gate errored, the two suites drifted, the critic cell
                       met a binary stub the export cannot carry, a verdict
                       session never started, or a stack batch's spec session
                       errored: infrastructure, and never charged to the task
                       (§5.4, §5.5, §5.6, ADR 7)
  SCOPE_REVIEW     ◀── also from IMPLEMENTING: an implementer whose declared
                       `touches` cannot satisfy the criteria proposes a set
                       instead of writing a plan, and the proposal ends the
                       attempt (§5.3.1)
  EXHAUSTED        ◀── also from IMPLEMENTING: the host-side spend ceiling stops
                       a task before its next turn, and the budget stop and
                       "four attempts, still red" share the state (§4.3).
                       Also from REVIEWING: the exported patch did not apply
                       or commit in the Gate-only or critic cell, or the
                       attempt's commits net to no change (§5.5).
                       Also from REBUTTING: a REBUT pool refused a session
                       and the rebuttal was left unjudged, save beside a
                       lens with an error, which ends REVIEW_INCOMPLETE.
                       Its blockers stand (§5.6). Leaves for `MERGED`,
                       when `reconcile` reads that the draft PACKAGE opened
                       for it, or a pull request `saffron adopt` attached,
                       merged (§5.7). Also for `READY_FOR_REVIEW`, when
                       `saffron adopt`'s re-gate is green, as is a
                       `MERGE_FAILED` task's (`SA-0313`)
  RATE_LIMITED     ◀── any turn, on a `rejected` window: the provider's ceiling,
                       not the task's. Deliberately not EXHAUSTED — nothing was
                       learned about the spec, and the retry is free (N2, §5.1)
  PROVIDER_UNREACHABLE ◀── the plan turn ended `api_error` with no token served:
                       no turn completed, so nothing was learned about the spec.
                       Infrastructure, exit 2, re-queued (§5.1.1)
  SPEC_WITHHELD    ◀── in a stack batch, before any cell: its spec review
                       escalated a blocker it could not revise, or the spec was
                       still unclean after three revisions (ADR 7). Under
                       `saffron draft`, still unclean after one revision, or a
                       writer reply that declared another spec's id (§3.4)
  SPEC_DRAFTED     ◀── `saffron draft`, before any cell: its spec review came
                       back clean, and the spec waits for the operator (§3.4)
  REBUTTAL_UNJUDGED ◀── from REBUTTING: the rebuttal moved no commit and made
                       no argument, so no critic judged it. Or a lens that
                       started gave no verdict, so the rebuttal is not fully
                       judged. Its unjudged blockers stand. No pull request
                       opens. A dependent of an open parent stacks on the
                       branch only when the latest run pushed, and a resumed
                       row can carry an older push. A `--stack` night counts it a
                       miss and refuses its children (§4.2, §5.6, ADR 7).
                       Leaves for `MERGED`, when `reconcile` reads a merge of
                       a pull request the row carries. Also for
                       `READY_FOR_REVIEW`, when `saffron adopt`'s re-gate of
                       that pull request's head is green (`SA-0429`). Beside
                       a lens with an error, such a REBUT ends
                       REVIEW_INCOMPLETE instead
  REVIEW_INCOMPLETE ◀── from REVIEWING: a lens produced no findings, because its
                       session failed or its output was not the schema. No
                       pull request opens, and the branch is pushed as a
                       REBUTTAL_UNJUDGED task's is. A dependent of an open
                       parent stacks on the branch only when the latest run
                       pushed (§4.2, §5.5). Leaves for `MERGED`, when
                       `reconcile` reads a merge of a pull request the row
                       carries (`SA-0408`). Also for `READY_FOR_REVIEW`,
                       when `saffron adopt`'s re-gate of that pull request's
                       head is green (`SA-0455`). Also from
                       REBUTTING, beside a lens with an error: the host-filed
                       survivors went to REBUT, and any end but REBUT's own
                       EXHAUSTED or GATE_ERROR lands here (§5.5, `SA-0407`)
```

Terminal states that reach you: `SCOPE_REVIEW`, `PLAN_REJECTED`, `SPEC_WITHHELD`, `EXHAUSTED`, `READY_FOR_REVIEW`, `MERGE_FAILED`, `PREFLIGHT_FAILED`, `NOT_IMPLEMENTED`, `GATE_ERROR`, `RATE_LIMITED`, `PROVIDER_UNREACHABLE`, `SPEC_DRAFTED`, `REBUTTAL_UNJUDGED`, `REVIEW_INCOMPLETE`. Everything else is internal. `NOT_IMPLEMENTED`, `GATE_ERROR`, `RATE_LIMITED` and `PROVIDER_UNREACHABLE` are named rather than folded into a neighbour. Folded, an abort or an attempt that produced nothing reads as an ordinary task outcome. That is principle 34 wearing a state name.

`MERGE_TRAIN` is an end state and not a terminal one, as `APPROVED` is (item 52). A task there waits on the train, not on the operator. The rule behind every end state is that the task is no longer Saffron's to advance. The eight in-flight states from `DRAFT` to `REBUTTING` are the rest, and `CONTEXT.md` §6 names both sets.

### 3.4 Drafting a spec from an item

Until 2026-10-07 a delegate wrote every spec through the spec chain, outside the record. Its cost, its wall time and its review rounds lived only in hand-written evidence. So no step could be cut on evidence (backlog item b-98a3be).

**`saffron draft <item> --repo <repo>` runs the spec chain as a task.** `<item>` is a file of text the operator chose. Core reads it as data and never parses it (§5.3). Core knows no backlog format. A repo that keeps one renders the item to a file first, so §2.1 holds.

The command reuses the stack batch's parts (ADR 7) in this order.

1. It mints a run and a task at the default branch's head, as a stack batch does.
2. A spec writer session drafts the spec from the item, in the writer prompt's `context:` form. The id comes from `follow_up.next_spec_id`. The reply is a recorded spec text with the origin `draft`.
3. A spec review session reads the recorded text. A clean review ends the chain.
4. A review that routes `revise` starts one revision. A second review that is still unclean escalates. The bound is two review rounds, the spec chain's own stop rule.
5. The host writes the last recorded text to `.saffron/specs/` in `--repo`'s working tree. It commits nothing and opens no pull request. The operator reads, commits and merges the spec.

The task ends `SPEC_DRAFTED` on a clean review. It ends `SPEC_WITHHELD` on an escalation, or when a writer reply declares an id other than the task's. Both write the file. An escalated draft is still the cheapest start for the operator's own edit. The exit codes keep their meaning: `0` drafted, `1` withheld, `2` infrastructure.

**Every review round records its findings one by one.** Each is a `spec_finding` fact with its round, severity, tag, claim and file. A stack batch's spec review writes them too. A defect a later stage confirms can then name the round that raised it, or show that none did. A findings block stored as one text cannot.

**Cost and time come from the attempts.** Each session is a `SPEC_WRITING` or `SPEC_REVIEW` attempt with turns, cost and times (§4.1). Nothing new records them. The reader that sums them per spec is the task page of the run record view (§6.2).

What stays with the delegate: choosing the item, the pre-flight checks that are not yet commands, and verifying a finding against the base before a revision applies it. The writer prompt asks the writer to verify each finding. Each check the factory takes over later is a gate or a prompt line, never a delegate step.

---

## 4. Control plane

### 4.1 Ledger and batch tree

**SQLite**, one file, WAL mode, at `~/.saffron/ledger.db`.

Not Postgres, not Timescale, despite that being home turf. Single writer, single machine, no ops, trivially backed up. The real reason: the ledger must survive the cell runtime being down, your Postgres being mid-migration, or the factory having broken its own environment. A dependency-free state store is what lets Saffron recover from Saffron.

```sql
batches      (batch_id, started_at, ended_at, budget_usd, spent_usd_est,
              concurrency, until_ts, status)
repos        (repo_id, name, origin, mirror_path, policy_sha, image_tag,
              image_built_at, enabled)
runs         (run_id, batch_id, repo_id, base_sha, preflight, started_at,
              ended_at, status)
tasks        (task_id, run_id, spec_id, spec_sha, state, risk, branch, policy_sha,
              prompt_sha, engine_commit, budget_usd, spent_usd_est, added,
              removed, pushed_sha, pushed_in_state, pr_url, merged_head_sha,
              record_key, updated_at)
attempts     (attempt_id, task_id, phase, n, session_id, model, started_at,
              ended_at, subtype, terminal_reason, num_turns, cost_usd_est,
              cost_floor_usd_est, earned_risk)
gate_results (gate_result_id, attempt_id, run_id, gate, status, tool,
              duration_ms, summary, failures_at_head)
failures     (failure_id, gate_result_id, file, code, message, line)
findings     (finding_id, task_id, lens, severity, file, line, claim, anchored,
              verdict, adjudication, rebuttal)
decisions    (decision_id, task_id, actor, action, reason, created_at)
```

`runs.preflight` holds a preflight outcome, `PASSED` or `FAILED` (CONTEXT.md §2).
`runs.status` holds a run status, `RUNNING`, `COMPLETE` or `ABORTED`.
What a NULL there means is open (backlog item b-eac388).

`repos.origin` is the **real remote**: the URL a PR is opened against.
`repos.mirror_path` is the local bare mirror, which is the only remote a cell
ever reads (§5.1). v0 and v0.5 stored the mirror's *source* in both. So nothing
downstream knew where the real remote was. PACKAGE is the first component that
needs the distinction and the first that enforces it.

**A batch is not a run.** A **batch** is one night: one budget, one concurrency pool, one `--until`, spanning every selected repo. A **run** is one task's pin (`CONTEXT.md` **Run**). A batch mints one per task, and the per-repo slice has no row of its own (backlog item 177). Rev 4 made these different and left them sharing a table. A multi-repo night had no identity you could query. Budget lives on the batch, because that is the level it is enforced at.

`gate_results`, not `gate_runs`. "Run" was doing three jobs (the nightly event, a repo's slice, one gate execution), and this is the one that had a better name available. It also matches what the gate contract emits (§5.4).

**`failures` is a table, not a log line, and that is load-bearing**. Three separate mechanisms key on `(gate, file, code)`: baseline subtraction, no-progress detection (§5.4), and the flywheel's "which gate was the sole failure" question (§8). So the identity has to be queryable, not gzipped in the batch tree. A status-only `gate_results` would have made N7 re-derive the baseline by parsing files after a crash. It would also have made `SA-0001`'s Q3 unanswerable *in SQL for schema reasons rather than expressiveness ones*. That would silently corrupt the SQL-equivalence challenge that spec exists to run. `line` is stored because the PR body and finding anchoring display it. It is not part of the identity (§5.4).

An attempt's `failures` rows are its new failures only, and `gate_results.failures_at_head` counts its failures at head. A baseline result keeps its full list. An attempt whose suite drifted or aborted keeps every failure at head, since §5.4 refuses that subtraction. Its count then equals its rows, as it does where nothing cancelled.

**Exactly one of `attempt_id` and `run_id` is set**, and the null is the point. A gate result belongs to an attempt, *except* the baseline suite (§4.4). That suite runs against a run's `base_sha` with no agent, no session and no cost. Rev 7's schema had no column that could hold it. This is also §4.6's first criticism showing its teeth from the other side. `findings` stored `file`, `line` and `claim` in full while `gate_results` stored none of it. That is a strange asymmetry between two things the PR body already renders as one table.

`findings` carries three distinct judgements, and they must not collapse into one column. **`verdict`** is the critic's own answer at REBUT. **`adjudication`** is the operator's agree or disagree. §4.6 flagged it as belonging in a typed field rather than folded into `decisions.reason`. It is the entire basis of the critic-ROI query. **`rebuttal`** is the implementer's argument. `anchored` records whether the finding survived reconciliation against the diff (§5.5). Dropped findings are kept, not deleted, because the drop rate is the signal that a lens is badly prompted. A `verdict` takes one of three values: `confirmed`, `withdrawn` or `contradicted` (§5.6). The host reads two of the critic's answers as `confirmed`, and the column records its reading (§5.6).

**`cost_usd_est`, and the suffix is not decoration**. Every dollar figure the agent runtime reports is a *client-side estimate*, computed locally from a price table bundled into the SDK at build time. It drifts when pricing changes, when the installed SDK does not recognize a model, and when billing rules apply that the client cannot model. The runtime's own documentation says not to make financial decisions from it. Saffron makes exactly one financial decision from it: the budget gate (§4.2). That is acceptable because the consequence of drift is a night that costs somewhat more or less than $50, not a wrong answer. What is *not* acceptable is `spent_usd` silently becoming the number you reason about in §7.1. So the estimate carries its suffix everywhere it is stored. Cost-per-accepted-PR is reconciled against real billing periodically rather than trusted outright. **A column named for a measurement it cannot make is how an estimate becomes a fact.**

`terminal_reason` exists for the same reason the supervisor measures doneness from git (§4.3). The agent runtime distinguishes a clean finish from an abort, and a crashed session (`subtype = error_during_execution`) **can report every cost field as zero**. An attempt that burned $4 and then crashed records $0 unless the supervisor falls back to the last good figure it saw before the crash. Unattended overnight, this is the difference between a budget that holds and one that silently stops counting. A session that ends before its `result` event reports no cost at all. It is charged the larger of that last good figure and a floor priced from its per-step usage. `cost_floor_usd_est` records that floor.

`attempts.earned_risk` is the risk tier the attempt's gate suite ran at. It is null where no suite judged the attempt. `tasks.risk` stays the tier the spec declared. It reads `standard` where the spec declared no tier, and the `task_created` fact holds null there.

`spec_sha` matters: edit a spec while a batch is running and the task is invalidated rather than silently building the old thing. `policy_sha` does the same one level up. Change a repo's gate declarations mid-batch and its in-flight tasks are invalidated. A task judged against a policy that no longer exists is not evidence of anything. `image_built_at` versus the `.saffron/Dockerfile` mtime is what triggers a rebuild at preflight.

**Both invalidations need a moment to fire at, and it is a mirror refetch at task scheduling**. Preflight fetches once and pins `base_sha` (§4.4), so nothing else in the batch ever re-reads the repo. Left so, these two columns would record a check that structurally cannot happen. The scheduler therefore refetches the mirror before each task starts and compares both shas then. It is a local `git fetch` against a bare repo, and it costs milliseconds. It is the only point in a batch where a mid-flight edit can be noticed at all. See what this deliberately does *not* do: `base_sha` stays pinned for the whole batch. So a refetch invalidates tasks and never moves the baseline out from under them.

`prompt_sha` is a digest of `saffron/agents/prompts/**` as authored, the third input beside `spec_sha` and `policy_sha`. `attempts.model` names the models an attempt's assistant messages named, comma-joined in first-seen order. The CLI's own `<synthetic>` marker is no model and is skipped (SA-0205).

`engine_commit` names the engine that judged the task (ADR 10). It is the commit a build
wrote into `saffron/ENGINE_COMMIT`. With no such file, it is the `HEAD` of the checkout
the engine runs from, marked `-dirty` when a tracked file differs from it. A cell writes it
at start as a `task_engine` fact, and only when it differs from the one on record. NULL
means no engine was observed (SA-0281). The pull request body names it under Provenance.

Artifacts (transcripts, diffs, gate logs, coverage XML) go in a **plain directory tree**, not a content-addressed store:

```
~/.saffron/batches/<batch_id>/<repo>/<task_id>/<phase>/<n>.{log.gz,json,diff}
```

Content addressing would dedupe repeated gate output, but the volume is tens of MB a night. A plain tree is greppable with `rg`, inspectable when the ledger itself is what is broken, and navigable at 7am without a tool. Dedupe you do not need is not worth losing `ls`.

### 4.2 Scheduler

Selects the next runnable task when a cell frees:

0. **Refusal gate: decided before a cell starts, and it is the cheapest gate in the system**. A task is refused outright, with a reason, if one of these holds. An open unmerged PR from **another task** already targets this spec. The task's `touches` overlaps an open PR's changed files. The spec is malformed or its `spec_sha` moved. The repo failed preflight. Refusals cost nothing (no container, no tokens). `saffron queue` and `saffron batch` print each as one line on stdout, and no morning queue row records one. Five refusals come later and land elsewhere. `run_task` refuses a stacked child whose `consumes` entry does not resolve, or cannot be read, at its tree base (`SA-0135`, `SA-0136`). It also refuses a child whose open parents lie on no one chain, or whose chosen parent's head lacks one of them (`SA-0312`). It also refuses a child whose open `REBUTTAL_UNJUDGED` or `REVIEW_INCOMPLETE` parent's latest run pushed nothing (`SA-0330`, `SA-0408`). It also refuses a spec when a file outside its `touches` reads a name the spec removes, at its tree base (`SA-0372`). It also refuses a task whose spec id another process's task holds, so a second home never removes the task's own cell (`SA-0422`). It still starts no cell and spends no token, but it prints one line and writes no queue row (item b-32f492). The instinct is to let the agent discover these and report back. That instinct costs $8 to learn something a `gh pr list` call knew for free. **Every condition you can check without starting a cell, check without starting a cell**.
   > *Another* task, because a `CHANGES_REQUESTED` task re-queues (§3.3) while its own PR is still open. The unqualified version refuses every re-queued task in the system, and that is the one case this gate is not for. Refusal is keyed on `task_id`, not on the spec. One resume is refused all the same (`SA-0430`). A resumed `ORPHANED` task's green cell would push over a by-hand head. So a url on any `ORPHANED` row at its `spec_sha` refuses it. So does an open pull request on its branch whose head no non-`ORPHANED` task at that `spec_sha` pushed and whose url none carries. A pull request with no head, or an empty one, refuses nothing.
1. **Dependency gate**: every `depends_on` task reached **`READY_FOR_REVIEW`** (not `MERGED`). A dependent task branches off its parent's branch rather than `base_sha`: stacked branches. Built by `SA-0022` (the cell's second base), `SA-0025` (PACKAGE's parent branch) and `SA-0026` (the resolver and the widened gate). A dependent stacks on its deepest open parent, the one whose `depends_on` chain holds every other open parent. A merged or retired parent needs no place on that chain. A spec whose open parents lie on no one chain is refused (`SA-0312`). A stack batch departs from this, by ADR 7. Every task stacks on its predecessor, and a dependency waiting outside the plan refuses its dependent. The exception is the stack base, an earlier pull request with a pushed branch that the first layer is cut from (`SA-0265`, `SA-0267`).
   > Requiring `MERGED` would mean a dependency can never be satisfied inside a batch, since merging requires your morning approval. A 3-node DAG would take three nights, two cells idle each night. Stacking is the fix. The risk it introduces (parent gets rejected, child is built on sand) is exactly the risk the merge train exists to catch. That risk costs one wasted task rather than three wasted nights.
2. **Conflict gate**: the task's `touches` do not overlap any in-flight task's `touches` **in the same repo**. The exception is a stacked child of an in-flight parent, which is serialized behind it by definition. **File conflicts are prevented by scheduling, not resolved by rebasing.** Conflict sets never span repos. Two repos are trivially parallel, and that is the one place multi-repo makes life easier rather than harder.
   > **Bugs are scheduled twice, and they have to be**. A bug spec has no `touches` until DIAGNOSE proposes one and you ratify it (§5.2). So at first scheduling both this gate and gate 0's overlap test have nothing to compare. The task is admitted on its `envelope`, which is explicitly never enforced against anything. So **gates 0 and 2 re-run at ratification**, against the ratified set, before IMPLEMENT opens. A bug whose real blast radius collides with an in-flight task waits there instead of being discovered by two agents editing the same file. Checking only at intake leaves the conflict machinery blind for exactly the task type whose scope is least predictable. That unpredictability is the whole reason DIAGNOSE exists.
3. **Budget gate**: uncommitted batch budget ≥ task budget, where *uncommitted* is `budget_usd − spent_usd_est − Σ(budget of in-flight tasks)`. The task's budget is **reserved when it is scheduled and the unspent remainder released when it reaches a terminal state**. That is the difference between a hard stop and a soft one. Comparing against `spent_usd_est` alone lets K tasks each pass the gate on the same last $12 and overshoot by up to K× a task budget. It overshoots because spend is recognized as it happens and the gate is evaluated before any of it occurs.
4. **Order**: priority, then dependency depth (unblock the most work), then **round-robin across repos**, then FIFO.

Round-robin matters more than it looks. Straight priority ordering lets one repo with a deep queue monopolize a night. You wake up to twelve PRs in one codebase and none in the other two. That is worse for review than four each, because your context-switching cost is paid once per repo either way. Interleaving also spreads the risk of a bad night: a repo whose gates are misconfigured burns a third of the budget, not all of it.

**Most of this is v2, and the queue depth is why**. §7.1 sizes a night at 10–15 completed tasks. N4 wants 6–12 accepted PRs a *week*. §9 concedes that spec-writing binds before throughput does. The realistic steady state is therefore a two- or three-deep queue against three cells. At that depth priority-then-FIFO *is* the scheduler, while conflict sets, round-robin and dependency depth arbitrate contention that never arrives. So v1 builds gate 0, the budget gate, and ordering by priority. The rest is written down here because it is the right answer once the queue is deep. Each piece gets built the first night it binds. Round-robin comes when one repo demonstrably monopolizes a night, conflict sets when two tasks first collide, stacking when a DAG first stalls. This is §9's rule about second implementations applied to a scheduler rather than to a language seam. The same rule catches both, and it caught the language seam only because someone wrote it down.

**Dependencies do not cross repos**. A cross-repo `depends_on` would require coordinated merges across two review queues, and there is no version of that which is simple. If two repos must change together, that is one spec in each and a note in both. You sequence them by running one batch, merging, then the next. Stated as a limit rather than discovered as a bug.

Concurrency cap **K = 3**, and rev 10 settles what the arithmetic closes against. With a VM per cell there is no shared allocation to divide. Three cells at `--memory 4g` draw 12GB against the whole Mac rather than against a fixed VM allocation, and nothing stands between batches. CPUs divide the same way. `--cpus 1` yields 2 vCPUs per cell (the calibration in §5.1), so K=3 is 6 vCPUs against a host of 11. A repo's fixture services run *inside* the cell, so 4g is the whole budget for a database, the toolchain and the test process together. This is the first number here likely to be wrong. K is the knob, and it turns down. Do not raise K: throughput is model-latency-bound most of the time, but gate suites are not. Oversubscribing makes gate timings flaky, which poisons the repair loop's only signal. **Rev 8 removed the second ceiling this paragraph used to close against**. It was the performance-core count, and no macOS runtime can pin a cell to one (Appendix G). So K is now bounded by memory and by measured gate-time variance rather than by a core enumeration that cannot be performed.

### 4.2.1 The first night's scheduler

**Built, 2026-09-04.** Everything this section specifies now exists. That covers `batches` and `runs.batch_id` in `ledger.py` with their writers (`create_batch`, `close_batch`, `attach_run_to_batch`, `batch_spend`, `batch_runs`), and `tasks.policy_sha`. It also covers `check_readiness` in `preflight.py`, the loop in `batch.py`, the shared scan in `cli._resolve_queue`, and the command in `cli._batch`. The paragraphs below are written as design and now read as description. They are left in that voice deliberately, because each one argues for a decision the code makes and the argument is what a reader needs. Where a sentence says something "does not exist", read it as the state this section was written against. **What is still deferred is named as deferred and remains so:** `saffron gc` (§4.5), `tasks.priority`, K > 1, and every piece of gate 3's reserved-budget machinery.

Everything above is the scheduler once the queue is deep. This is what v1 builds, decided against the queue that exists: two or three specs, ~45–60 min a task, an eight-hour window (§7.1). **Every piece cut below arbitrates contention, and at this depth there is none to arbitrate**. That is §4.2's own rule about second implementations, turned on the scheduler itself rather than on one of its gates. Each cut names the night it comes back.

**Input: the specs at `base_sha`, filtered by what the ledger already knows**. A batch scans `.saffron/specs/*.md` from the export `export_saffron_dir` already takes at the run's pinned `base_sha`. `specs/` arrives free because that export was deliberately made the whole directory rather than `gates/` alone (§5.4). The scan does not read the working copy. This input is a new member of the family item 13 assembled. That family holds gates at `base_sha`, the policy declaring them at `base_sha`, PACKAGE's policy at `fetch_head`, and the cell image from the working copy (§5.1). A spec joins the first group, and the friction is the point. **A spec on a branch is a draft. The factory owing you work on an unlanded draft is the wrong default when nobody is awake**. Reading at `base_sha` also closes the loop where a task could rewrite the queue that schedules it. A stack batch takes one exception, by ADR 7. It also runs a spec review's revision, a follow-up spec, and a queued spec whose moved citations it rewrote. The host holds each in the record until it commits them, save a follow-up whose cell ran. That one goes to the batch tree for the operator to retire (ADR 7, amended 2026-10-27).

**The scan resolves to a task, and the cell then runs on a fresh one**. A spec with a task at this `spec_sha` in a re-queueing state yields a candidate that carries that task's id. A spec with no such task yields a candidate with none. Gate 0 reads that id. It refuses a task when an open unmerged PR *from another task* already targets the spec. §4.2's footnote is explicit that this survives a `CHANGES_REQUESTED` re-queue only because **refusal is keyed on `task_id`, not on the spec**. A candidate carrying the re-queued task's id is not "another task", so gate 0 admits it on the PR it was sent back to fix. Two `ORPHANED` candidates are refused all the same (§4.2, `SA-0430`). One has an `ORPHANED` row with a url at its `spec_sha`. The other sits beside a pull request no non-`ORPHANED` task at its `spec_sha` pushed or carries. The cell does not resume that row. Plain `saffron batch` and a `--stack` night each mint a fresh task for the candidate (`_batch_runner`, `_stack_mint`). The older task keeps its state. Each run, attempt and layer then lands on tonight's batch, so its spend and layers read exactly. The operator chose this for a stack batch on 2026-09-24 (`SA-0155`, `SA-0168`).

**The filter is stated negatively and keyed on `spec_sha`**. A spec is queued unless it has a task **at this `spec_sha`** in a state that is *done with it*. Those states are `READY_FOR_REVIEW`, `APPROVED`, `MERGE_TRAIN`, `MERGED`, `MERGE_FAILED`, `REJECTED`, `EXHAUSTED`, `NOT_IMPLEMENTED`, `PLAN_REJECTED`, `SCOPE_REVIEW`, `SPEC_WITHHELD`, `SPEC_DRAFTED`, `REBUTTAL_UNJUDGED`, `REVIEW_INCOMPLETE`. It re-queues on `CHANGES_REQUESTED`, `RATE_LIMITED`, `PROVIDER_UNREACHABLE`, `GATE_ERROR`, `PREFLIGHT_FAILED` and `ORPHANED`. The rule underneath is one line: **re-queue when nothing was learned about the spec**. That rule is what makes the list derivable rather than memorized. The positive form, "has a task at this `spec_sha`", is the one to reject. §3.3 sends `CHANGES_REQUESTED` back to the queue against an unchanged spec, so the positive form refuses the one case the re-queue arrow exists for. **Dropping the key instead of the form is the other wrong fix**, and it costs the edit case. Unscoped, a `REJECTED` spec you then rewrite is never queued again. `EXHAUSTED` stays out for the reason from the third side: something *was* learned, and running it again learns it twice. `MERGE_FAILED` stays out too. It reaches you (§3.3) with a branch and an open PR, and a fresh task tonight would duplicate work and trip gate 0.

> **The in-flight states are not on either list, and the scan must not treat that as "queue it"**. `DRAFT`, `QUEUED`, `DIAGNOSING`, `IMPLEMENTING`, `GATING`, `REPAIRING`, `REVIEWING` and `REBUTTING` at scan time mean a corpse. One batch runs at a time, so nothing is legitimately in flight when a scan happens. `ORPHANED` covers only the deaths the supervisor stamped and a first bound cut (§4.5). A host power cut leaves the task in `IMPLEMENTING`. **The scan stamps any in-flight task `ORPHANED` before filtering**. That is §4.3's reconcile step doing the job it is already named for, and the task then re-queues by the ordinary rule.

**`depends_on` is refused unless the parent has already shipped, and at gate 0 rather than at intake**. `Spec` parsed it, nothing scheduled it, and `SA-0007` declared it and was sequenced by hand. It is an instance of the pattern item 18 named. A field that parses and validates and changes nothing is indistinguishable from one that works. The tempting middle path is to honour it as ordering only, topologically sorting inside the batch without stacking branches. **That is not a smaller version of the feature, but a version that lies**. Without stacking, the child branches off `base_sha`, so the parent's changes are not in its tree. The child then builds against code that does not exist yet and fails its own gates. But the refusal belongs in the refusal gate, not in `parse_spec`. `SA-0006` and `SA-0007` both carry the field today, so raising at parse regresses `saffron cell` on two specs in this repo. An exception mid-scan has no defined handling, while a refusal has one: a reason, printed as one line. `SA-0020` then narrowed the refusal to what needs no stacking. A parent whose work is already in the default branch admits its dependent, because a child cut from `base_sha` does have that parent's commits. Three things admit it. One is a task recorded `MERGED`. Another is a spec the operator retired to `.saffron/specs/done/` as shipped. The third is a recorded push that is an ancestor of the scan's `base_sha` (`SA-0131`). The second exists because **only a cell writes a task**, so work done by hand leaves no row the ledger could be asked about. In a repo where humans and cells both commit, "has the parent shipped" and "did a cell run it" are different questions. `SA-0022`, `SA-0025` and `SA-0026` then built the stacking the first two admissions were standing in for, and the narrowing is gone. A parent at `READY_FOR_REVIEW`, `APPROVED`, `MERGE_TRAIN`, `REBUTTAL_UNJUDGED` or `REVIEW_INCOMPLETE` admits its dependent too, and the dependent is cut from that parent's branch rather than `base_sha`. A `REBUTTAL_UNJUDGED` parent opens no pull request. Its branch is pushed only when `push_unpackaged_work` succeeds (§5.6). A child of an open parent whose latest run pushed nothing is refused (`SA-0330`). That holds even when the row carries an earlier run's `pushed_sha`. A `REBUTTAL_UNJUDGED` row carrying a pull request has its push refused. Only a merge of that pull request moves it to `MERGED` (`SA-0331`). On a `--stack` night the state is a miss, so its children are refused. A `REVIEW_INCOMPLETE` parent is admitted, pushed and refused the same way (`SA-0408`). Only a merge of a pull request it carries moves it to `MERGED`. Two parents are still refused at the scan. One will not merge as it stands (`DEPENDENCY_DEAD_STATES`). The other has no task at its current `spec_sha` at all. The reason names the state it read, including `done/` itself. A retired spec that no longer parses declares no id, credits nothing, and gets its own refusal line. It gets that line because a child refused for a parent sitting in `done/` is the one refusal an operator cannot act on.

> Item 18 counts five instances and declines to number a sixth. This is the sixth, and #27 called it the fifth. The miscount is worth correcting because the pattern's value is in the count.

**The refusal gate refuses eight things, and the fifth is the only one with a corpse behind it**. §4.2's four stand as written, and `depends_on` is the sixth. `SA-0023`'s is the seventh: a spec whose own `touches` are protected paths, refused before the cell rather than after the plan checkpoint spends its budget. With `SA-0279` the seventh also refuses a `touches` entry with a `.claude` path component. The cell agent's file tools refuse writes there. With `SA-0290` the sixth also refuses a candidate that clashes with another spec on a name. One declares the name in `removes`, and the other's body, claims or `consumes` name it. No `depends_on` path joins them. The other is a candidate, or its task waits to land. A waiting partner holds the candidate, and of two candidates the scan holds the later id. With `SA-0312` the sixth also refuses a spec whose open parents lie on no one chain. With `SA-0350` it also refuses a spec whose `retired_first` names an id not in `done/` at its base. `SA-0027`'s is the eighth, which belongs beside the fifth rather than at the end. Both refuse *a path named that no `touches` pattern reaches*, read from two different sources. The fifth reads an acceptance criterion, and the eighth reads a `saffron:retired-by` marker in the repository. This count went wrong by one twice within a release. `tests/test_refusal_count.py` now holds it to `RefusalKind` in `saffron/scheduler.py`, which names each refusal once, and pins each name's sites (item 48). The eighth also covers a marker naming a spec id nothing declares. A retired spec in `done/` that does not parse counts under the third, as a malformed spec. The fifth is: **a spec whose acceptance criteria name a path that no `touches` pattern matches**. Item 18 measured that such a spec is unsatisfiable by construction. `SA-0005` burned $5.34 and died at turn 61 because its criteria reached `cli.py` and `package.py` while its `touches` did not. So the implementer could not satisfy them without failing `scope`, and one finding was dropped as unanchorable for the same reason. The adjudication was that **the fault was the spec's, not the implementer's**, and nothing in intake checked for it. Two refusals now exist outside the gate. `run_task` refuses an unresolved or unreadable `consumes` entry before the cell. It also refuses open parents that lie on no one chain, or a chosen parent whose head lacks one of them (`SA-0312`). The scan admitted that task, so the refusal prints one line and writes no queue row (§4.2, gate 0). Under `--stack` the stack order replaces the sixth's `depends_on` check, and the clash `SA-0290` adds still refuses. It refuses a spec whose `depends_on` entry is not earlier in the order or on the default branch (ADR 7, `SA-0142`). The stack base and the parents on its chain are the one exception (`SA-0267`, `SA-0312`).

Three things that condition has to get right, and the obvious statement of it gets all three wrong:

- **It matches globs, not strings**. `touches` is glob-matched everywhere it is enforced. `scope.matches` does it, and `integrity` and `size` both reuse that function so that "declared" means one thing in every gate. A criterion naming `saffron/gates/core/size.py` against `touches: ["saffron/gates/core/**"]` string-compares to no match. A false refusal at gate 0 costs a whole spec overnight, with no cell started and nothing to notice until morning.
- **It is skipped when `touches` is empty**. That is the documented shape for a bug awaiting DIAGNOSE (§5.2), and every criterion names a path outside an empty list. So the unguarded form refuses the entire bug class before the phase that would populate `touches` can run. §4.2 already carves bugs out of gate 0's overlap test for exactly this reason. Like gates 0 and 2, this one **re-runs at ratification** against the ratified set.
- **It skips a path the spec's own `forbidden` covers.** Such a path is a citation, not a target. `SA-0016`'s criteria name `saffron/phases/package.py` as a shape to copy while forbidding that directory, and the unguarded form refused that spec.

**Preflight is what a task already does, hoisted, plus two**. `_run_cell` today does the mirror fetch, the origin refusal and the default-branch pin per task. A batch does them once per repo. Added: `load_policy` validation, and an auth check. **The auth check is not hygiene: it guards a measured landmine**. Appendix J found that a cell whose agent cannot authenticate returns `subtype: "success"`, `is_error: true`, `total_cost_usd: 0.0`. Unattended, an expired token at 22:00 produces a night of clean-looking nothing against a budget that never counts down. Deferred: `saffron gc` (§4.5), because K=1 means a night leaves at most one cell behind, and the leak is one volume a night rather than three. **The disk-headroom check is not deferred with it, and the pairing is the whole point**. §4.5's endgame is *"two weeks and the disk is full, and preflight would detect it and abort, which is detection without reclamation"*. K divides the leak rate. With gc deferred the accumulation is still unbounded, so dropping the detection as well turns a warned failure into a silent one.

**K = 1, and the scheduler is a `for` loop over a sorted list**. §4.2's arithmetic sets K=3 against memory, and that arithmetic is not wrong. It answers a question a three-deep queue does not ask. Three tasks at 45–60 minutes is three hours of an eight-hour night, so concurrency buys idle time rather than throughput. What it costs is the whole of gate 3's reserved-budget machinery. That machinery exists **only** to stop K tasks passing the budget gate on the same last $12. At K=1 that race cannot occur, and the gate is one comparison before each task. Ordering is priority then FIFO, sorted once in memory.

> K becomes real the first night the *wall clock* ends the batch rather than the queue. That night is also the first evidence about which of §7.1's three disagreeing numbers was right. So that night is worth waiting for rather than guessing past.

**A batch ends four ways, and says which.** The queue drains, the budget is gone, `--until` hits, or the breaker fires. No task-count ceiling: it is a proxy for spend, and spend is measured directly. A stack batch then runs its end review once, whatever the stop, paid from the reserve it held back (ADR 7). A stack batch started with `--defer-end-review` skips its end review, follow-ups and finishing layer. It spends no end-review reserve, and its writer's share only on spec revisions. When it can, it records in its batch tree what a later finish needs (b-8a0c9a). `saffron finish <batch id> --repo .` later runs that end review, its follow-ups and its finishing layer on the batch's own id. It spends the reserve then, and the writer's share on any follow-ups it writes. It runs the follow-ups only when the batch row closed `DRAINED`, so a deferred night closed `INCOMPLETE` gets none. It reads each layer's branch head as fetched then. It prints the tail's stop reason and writes nothing to the batch row (`SA-0304`, `SA-0305`). **A fifth reason, `INCOMPLETE`, says the night left a task in flight**: a task came back mid-phase, having reached no end state. This was measured on `SA-0057`, where a provider error during REBUT drained the night at exit `0` (backlog item 70). It outranks `DRAINED`, `BUDGET` and `UNTIL`, because which ordinary limit came first matters less than a task nobody can account for, and `INFRASTRUCTURE` outranks it. The breaker does not count it: the next scan stamps the task `ORPHANED` and requeues it, and two provider blips must not end a night that would otherwise recover.

**The breaker counts two consecutive aborts, and what counts as an abort is enumerated rather than implied**. A task exiting `2` is infrastructure, charged to nobody (§5.4), so it is recorded and stepped over. But two in a row stops the batch, because two in a row is a broken host. The remaining tasks will each burn a preflight and a baseline suite to learn the same thing. The states that count: `GATE_ERROR`, `PREFLIGHT_FAILED`, `PROVIDER_UNREACHABLE`, and **`RATE_LIMITED`**. The last is not exit `2` and is not infrastructure, but it fails the same way. A provider ceiling hit at 22:05 lets every remaining task start a cell and run a baseline suite (minutes, §7.1). Each task then dies of the same global condition. N2 says the retry is free, so the queue re-queues intact tomorrow (§5.1). A stack batch departs five times, by ADR 7. A spec review or spec writer that errors counts too. It sets its task `GATE_ERROR` and raises, and the loop counts the raise as an abort. A `RATE_LIMITED` task waits for its window to reopen and is not counted. A `PROVIDER_UNREACHABLE` task is offered again at once on the same predecessor, and is counted, so the breaker bounds the retries. A spec review or a task's cell that raises a cell runtime error is offered again the same way, and is counted too (`SA-0234`). So is a `PREFLIGHT_FAILED` task in a stack batch (`SA-0261`). A raise that escaped from the PACKAGE of a task in `READY_FOR_REVIEW` is not offered again, and is still counted. For a spec of the order it is a miss (`SA-0316`). **The counter resets on any state a task *earned***: anything else in §3.3, up to and including `EXHAUSTED`. Saying "any terminal state" would be a bug rather than a shorthand. §3.3 lists `GATE_ERROR` and `PREFLIGHT_FAILED` among the terminal states that reach you. So the counter would reset on the aborts it counts and never reach two.

**Schema: `batches` gets built, `tasks.priority` does not.** §4.1 declares both and neither exists. They are not the same call. The batch's window and its stop reason have to survive for §6's morning queue to render the night. So `batches` lands as `(batch_id, started_at, ended_at, budget_usd, spent_usd_est, until_ts, status)` with `runs.batch_id` beside it. `status` carries `DRAINED`, `BUDGET`, `UNTIL`, `INFRASTRUCTURE` or `INCOMPLETE`, one per stop condition above. `concurrency` waits for K to have a second position. Priority is different: it is read exactly once, at scan, to sort a list already in memory. **A column written at scan and read by nobody would be item 18's pattern wearing a schema instead of a dataclass**. The repo produced six of those, and one of them cost a task. `tasks.priority` gets added the first night something reads it back.

**The command, and what is missing from it deliberately:**

```
saffron batch --repo . --budget 50 --until 06:30
```

No `--repos`, because multi-repo is v2 (§9). No `--concurrency`, because **a flag for a knob with one position is the same defect in a CLI that item 18 found in a spec**. `--repo` defaults to the working directory, matching `saffron cell`. `--until` takes `HH:MM` and resolves to the next occurrence. `--budget` defaults to 50, which is §7.1's own recommendation and is sized against the queue rather than against capacity.

**Exit codes, and why `1` is reserved rather than reused.** A batch is not a task, so `cell`'s codes do not carry over. A batch exits `0` for `DRAINED`, `BUDGET` and `UNTIL`. It exits `2` for `INFRASTRUCTURE`, for `INCOMPLETE`, and for a preflight failure that takes the whole batch. A `--stack` batch below the total `saffron queue --stack` prints is one such failure. It is refused before any batch row exists, unless `--partial` starts it (`SA-0361`). A batch in which PACKAGE raised for a task in `READY_FOR_REVIEW` closes `INFRASTRUCTURE`, whatever reason its loop stopped on. Its log names the `saffron package` command that finishes the task (`SA-0316`). So does one whose cell raised past an `ORPHANED` task `saffron package` would take (`SA-0380`). A raise from the exhausted mode's PACKAGE is not one of these. A resumed tail under `saffron finish` returns `INFRASTRUCTURE` for such a raise and exits `2`. A deferred night closed this way gets its end review and no follow-ups, as one closed `INCOMPLETE` does. A batch stopped by SIGTERM exits `143`, the shell's code for that signal, after its teardown, as `saffron cell` does. A batch row still open then closes as `INFRASTRUCTURE` (`SA-0245`, `SA-0258`). A batch stopped inside its build cache reclaim, its readiness check or its first queue scan gets a row, closed the same way (`SA-0409`). Never `1`. **A batch that drains with three failed tasks did its job**. Individual outcomes are the morning queue's business. Letting `1` mean anything here would silently merge two vocabularies that answer different questions. `INCOMPLETE` is not the exception it looks like. A task left in flight has no outcome for the morning queue to read. So the night is the only place that can say it happened.

### 4.3 Supervisor

Owns one cell's lifecycle: reconcile → create worktree and volume → start container → run phases → collect artifacts → tear down → mark reclaimed.

Every phase is bounded on five axes, all enforced host-side:

| Axis | Mechanism | Catches |
|---|---|---|
| Turns | `ClaudeAgentOptions(max_turns=…)` | thrash |
| Spend | supervisor sums reported cost against task and batch ceilings, with `max_budget_usd` per attempt as an in-cell backstop | expensive thrash |
| Idle | no output for N seconds | a stalled agent |
| Completion | a *short* silence window after the agent signals done | a finished agent whose child process (an MCP server, a spawned CLI) holds stdout open so EOF never arrives |
| Wall clock | a host-side `timeout_s` on each task turn's stream. It scales with `max_turns`, floored and capped, plus the declared gates' baseline time. The cell is then reaped. | deadlock |

**Note the order of the spend row, because it inverts the obvious one**. The agent runtime offers a per-query spend ceiling, and it is tempting to treat that as *the* budget enforcement. It is not. That ceiling is evaluated by the runtime process, which runs **inside the cell**, against the runtime's own running estimate. That places it on the untrusted side of §2's boundary, the same category as the `PreToolUse` path check (§5.3). It is valuable for cutting off a runaway attempt a few seconds earlier, and worthless as a guarantee. The ceiling that holds is the supervisor's, because the supervisor is on the host and stops the cell rather than asking it to stop itself. The in-cell ceiling is still worth setting, for the same reason the path check is: it saves turns. But it is not what N2 rests on.

**REVIEW draws on one pool, and REBUT departs from the spend row.** REVIEW's pool is the task's remainder when REVIEW starts. It is floored at $2 (`REVIEW_FLOOR_USD`) per declared lens, so the lenses share at least $2 each. The lenses run first. Each later session, a criterion probe or a wrong version, gets what the pool has left. The host takes each session's cost off the pool as it ends. A session the pool cannot cover does not start, and the task ends `REVIEW_INCOMPLETE`. Before b-d39d9a each session got the whole remainder. `SA-0335` reached `READY_FOR_REVIEW` at $76.77 against a $69 budget. REBUT runs once even past the ceiling. Its sessions are always held to a fixed cap and two reserves of their own, never the remainder, save the form-gate repair turn (§5.6).

Five, and the last two are the ones you only discover by running this overnight. Rev 2 had three. Splitting **idle** from **completion** matters because they want opposite treatment: silence *before* the agent claims to be done is a stall, and silence *after* is almost always a lingering child process. Collapsing them means a finished agent burns the full idle timeout and then gets treated as a failure.

**A timeout must never discard committed work**. Whichever bound fires, the supervisor evaluates what is in the worktree (commits exist or they do not). It does not throw the attempt away because the process did not exit cleanly. The corollary, and it is the same rule from a different angle: **never auto-clean on failure**. What a failed or aborted task keeps is its exported patch, not its volume (Appendix J, principle 42). Every exit from `run_one_cell` writes `patch.diff` to the task directory, then removes the container and both volumes. From `SA-0245` on, a SIGTERM takes that path as a Ctrl-C does. `saffron gc` (§4.5) reclaims what a SIGKILL leaves, on the 24-hour rule.

#### Doneness is measured, never reported

The agent's claim that it finished is an input, not a verdict. Every phase transition is decided by a host-side measurement against git or the filesystem:

| Phase | The measurement |
|---|---|
| IMPLEMENT | `git rev-list --count base..HEAD > 0`: an attempt that produced no commits failed, whatever the transcript says |
| REPAIR | the gate result, which the agent never sees itself produce (§5.4) |
| REBUT | HEAD moved, or an explicit recorded argument, not "I've addressed the findings" |
| PACKAGE | rebase succeeded and `git diff --diff-filter=U` is empty |

This is the same principle as host-invoked gates, applied to control flow rather than to quality. It is cheap: a handful of `git` calls. It is what keeps a confident-sounding transcript from moving a task forward on its own authority.

#### Retry taxonomy

The repair loop retries gate failures (§5.4). Nothing else in the system retries by default, and the distinction is worth stating because "add a retry" is the reflex:

- **Retry** idempotent infrastructure races: container start, mirror fetch, worktree creation. Re-running them is free.
- **Fail fast** on hangs, on genuine errors, and above all on anything that assembles the *content the agent acts on*. A retried or degraded prompt build (a missing spec fragment silently dropped, a stale template) runs the agent against a subtly wrong instruction. It burns a whole attempt producing plausible garbage. That is far more expensive to recover from unattended than a clean abort into the morning queue.

### 4.4 Batch orchestration

```
saffron batch --repos saffron,thermal-edge --budget 50 --until 06:30 --concurrency 3
saffron batch --all --budget 50 --until 06:30           # every enabled repo
```

Nightly via `launchd` (not cron: `launchd` handles wake and will not silently skip a sleeping Mac). One batch spans all selected repos: **one concurrency pool, one budget, one morning queue**. Per-repo budgets would need per-repo tuning you have no data for. Separate batches would contend for the same three cells without knowing it.

The batch:

1. **Preflight**, per repo: mirror fetch, `policy.yaml` parse and validate, cell image rebuild if `.saffron/Dockerfile` changed, cell runtime up, auth valid, disk headroom, then `saffron gc` (§4.5). **A repo that fails preflight is skipped, not fatal**. One broken `policy.yaml` must not cost the other repos their night. It appears in the morning queue as a skipped-repo line.
2. Per repo: pin `base_sha`. Per task: **run the full gate suite on the task's starting tree.** Record that run's baseline failure set. That tree is the pin, or a stacked task's parent head (`cell/session.py`). Baselines are never compared across repos.
3. **Do not skip a repo because its base is red**. Skip only on *infrastructure* failure: any gate returning `error` rather than `fail`, or >25% of tests failing. Either one means the baseline itself is untrustworthy. This is why the contract separates `error` from `fail`. It is the signal that distinguishes "your codebase has three flaky tests" from "the toolchain is broken". Without it you would have to guess from a failure count. A single flaky timing test must never cancel a repo's night. "base was red in these 3 tests" is a line in the batch header, not a stop.
4. Scheduler loop until the queue drains, the budget is gone, or `--until` hits.
5. Emit the batch index.

Steps 2 and 3 together are what make "only new failures count" (§5.4) do real work. An abort-on-red policy would make the baseline always-empty and the subtraction dead code.

### 4.5 Garbage collection

`saffron gc` runs at every batch start and on demand:

- List runtime volumes matching `saffron-wt-*` and `git worktree list` in the mirror.
- Diff against non-terminal ledger tasks.
- Anything unreferenced, or referenced by a task `ORPHANED` for more than **12h**, is reclaimed. Its artifacts are flushed to the batch tree, and its volume and worktree removed.

**Twelve, not twenty-four, and the number is set by the cycle rather than by taste**. A 24h rule evaluated by a once-nightly gc can never reclaim on the cycle that produced the corpse. A cell killed at 06:30 is ~15h old at the next batch's 22:00 preflight and survives to the night after. That is a bounded leak rather than rev 7's unbounded one. It still means carrying an extra night of volumes in steady state: the same symptom, one cause further out. **A delay rule and its evaluation interval have to be chosen together, since either one alone is a guess**. Twelve hours keeps the "never auto-clean on failure" property that the delay exists for (§4.3). A corpse from last night is still there when you sit down with coffee. Twelve hours also lands inside the next preflight rather than after it.

**`ORPHANED` is stamped when the cell dies, not when gc notices**. The supervisor sets it on kill and on crash, and gc only reclaims. `--until` stamps nothing. It is checked between tasks, so a cell running at the deadline runs to its own ceilings (backlog item 67). Deriving the state from a stale `updated_at` instead puts reclamation a full night out of phase. A cell killed at 06:30 is twelve hours old when the next batch starts, so nothing is freed. You then carry an extra night of volumes in steady state, permanently. The delay is still the feature (§4.3, never auto-clean on failure). It runs from the death rather than from gc's first glance at the corpse.

**A bound cut also ends `ORPHANED`, once per `spec_sha`.** A bound cuts an IMPLEMENT turn with nothing committed (`SA-0126`). The bound is the turn ceiling, the wall clock or the turn's own budget cap (`SA-0230`). The salvage turn then recovers nothing. Or no budget is left for it, and the host checkpoint finds nothing to commit or the repo's hook refuses it. The first such task at a `spec_sha` ends `ORPHANED`, so the next scan re-queues the spec. A second ends `NOT_IMPLEMENTED`. A checkpoint that does commit takes the task on to GATE instead. Red gates then end it `EXHAUSTED`, with its commits pushed as unpackaged work, and the spec is not re-queued. A task `ORPHANED` by a kill, a crash, `--until` or a scan does not count toward this re-queue cap. The cell is torn down as usual, so gc has nothing to reclaim. The cap finds the earlier cut as another task row at the same `spec_sha` (`previous_cut_orphan`). A cell given a task id runs on that row, as a stack batch's own task does. So the cap also reads that row's own earlier cut. That row counts when it was `ORPHANED` from a `COMPLETE` run whose latest attempt, by `attempt_id`, is `IMPLEMENTING` (`SA-0262`). A row counts by its latest attempt, so a cut after a repair, a review or a rebuttal counts too. The cap remembers only the cell that last ended the row. A cell that ends it any other way between two cuts lets the second cut re-queue too. A resumed run keeps its earlier cell's `COMPLETE` until its next cell ends. So a cell killed without a raise during IMPLEMENT, then stamped by a scan, reads as a cut. `SA-0245` and `SA-0258` narrow that to a SIGKILL or a host crash. It ends when a cell's start marks its resumed run, or when a task fact says why the row ended `ORPHANED` (b-cafacd).

Without this, a night that kills three mid-flight cells leaks three multi-GB volumes a night. Two weeks and the disk is full, and preflight would detect it and abort, which is detection without reclamation. F10 exists because of this.

### 4.6 The run record as a provenance graph — derived, one-way, provisional

The ledger is a good state store and a poor analytical surface. §8's flywheel is where that bill comes due. Triaging a rejection into gate / `CLAUDE.md` / lens means joining four things: an acceptance criterion, a critic finding, a gate result and a human decision. That join spans four tables and a directory of gzipped logs. Today it happens in your head, monthly.

`SA-0001` defines a vocabulary for the run record so those joins become expressible. Three rules keep it from becoming a liability:

**1. Derived and one-way.** SQLite remains the system of record. The graph is a projection with no write path back. If it is stale, wrong, or absent, the factory still runs. That is the property (§4.1) that lets Saffron recover from Saffron. An authoritative graph store would trade that away for query convenience. A dual-write arrangement would trade it away for nothing at all, since divergence in an audit trail is worse than either store alone. Item 170 reverses this rule's first sentence. The record on `refs/saffron/*` becomes the system of record, and the ledger an index folded from it (`docs/superpowers/specs/2026-09-20-the-record-on-git-refs-design.md`). `SA-0278` (#907) wired the first caller that constructs a `Ledger` with a record. Every state read still comes from the ledger until the batch and run folds land, so the rule holds for reads. Before `SA-0278`, each mirror fetch pruned the task refs. Since then, the fetch leaves `refs/saffron/*` alone (`saffron/repos/mirror.py:72-80`), and a ledger written earlier reaches the record through `saffron migrate`. Skipped, a later fact for a task with no ref on the mirror or its origin raises `RecordError`, since no ref starts without `task_created` (`SA-0334`).

**2. PROV-O and EARL, not a bespoke schema**. Batches, runs, tasks, attempts, phases, gate suites and a contested finding's rebuttal are `prov:Activity`. There is one activity per suite and not one per gate, because a gate's own execution is already fully described by the assertion it produces. `gate_results` carries its status and its `duration_ms`, so a separate activity node would restate them. Specs, `plan.json`, `scope.json`, diffs, gate output and PRs are `prov:Entity`. The implementer session, each critic lens, every gate, the human and the human's delegates (`CONTEXT.md` §1) are `prov:Agent`. A gate is one because an assertion needs an assertor. `wasGeneratedBy`, `used`, `wasDerivedFrom`, `wasRevisionOf` and `wasInvalidatedBy` carry the backbone. `wasInvalidatedBy` is exactly what `spec_sha` invalidation is (§4.1). Gate results and critic findings are both `earl:Assertion`s over an `earl:TestSubject`. The Saffron-specific terms are the only part that justifies a new namespace. They are the gate taxonomy with its blocking/advisory split, `envelope` versus ratified `touches`, lens disjointness, and the terminal-versus-internal state distinction of §3.3. That disjointness is an intent, and Appendix L measured an overlap.

**2b. The cheap rival the RATIONALE must also beat: a glossary**. Prior art (Appendix D) reaches the same need: a shared vocabulary its agents must read before touching code. It answers with a 200-line markdown glossary where every term carries an explicit ***Avoid:*** list of the words not to use for it. Prior art also gives an instruction to *flag* a conflict with a recorded decision rather than silently override it. That is a weekend's less work than an ontology, and it does the thing an ontology is usually reached for. So `RATIONALE.md` has a second bar to clear. The first asks "is SPARQL better than SQL here". The second asks "**is any of this better than a disambiguating glossary the agents actually read?**". If the honest answer is that the vocabulary's value is agent-facing rather than query-facing, write `GLOSSARY.md` and stop. The queries were the justification, and without them the RDF is decoration. Saffron needs the glossary either way. The ontology has to earn the *delta*.

**3. Provisional by construction.** The deliverable includes `ontology/RATIONALE.md`, which challenges each of five queries against its SQL equivalent over the §4.1 schema. **"All five have easy SQL equivalents — don't build the emitter" is a successful outcome**, and is the cheapest form that answer can take. The vocabulary is a design artifact validated against hand-authored fixtures. The emitter was a separate, conditional task (§9, v2.5). It is now built for N5 as an instrument, never a control (ADR 5).

Rule 3 is the important one, and it is §9's build-order discipline applied to a data model: prove the layer is worth having before building the machinery that feeds it. A vocabulary costs a weekend and can be deleted. An always-on materialization pipeline cannot.

#### What the modelling already surfaced

Two schema criticisms that stand whether or not a single triple is ever stored:

- **`gate_results` and `findings` are the same thing wearing different table names**. A type error and a critic blocker against an acceptance criterion are both *an assertion, by an agent, about a subject, with an outcome*. EARL says that in one shape. The SQL schema splits them because gates are deterministic and critics are not. That is a fact about how the assertion was *produced*, not about what it *is*. The PR body already renders them into one table, which is the tell. Worth reconciling in §4.1.
- **A rebuttal is not a string.** §5.6 records implementer/critic disagreement across `verdict`, `adjudication` and `rebuttal`. Modelled as a `prov:qualifiedAssociation`, the disagreement becomes a node carrying role, plan and time. That node is what makes "blockers per lens, split by whether the operator agreed" answerable at all. *(Both landed with the vocabulary: the typed `adjudication` field in rev 6, and `factory:Rebuttal` as the activity carrying the three judgements as `prov:Association`s. That activity is what `Q2-blockers-per-lens.rq` reads.)*

That is the ontology earning its keep before it ships: writing down what an *attempt* is in relation to a *gate result* produced two design corrections, not two triples.

#### The trap it must avoid

An isomorphic re-encoding of §4.1: one class per table, one datatype property per column, one object property per foreign key. That is a mechanical transform (it is what W3C Direct Mapping does). It passes Turtle parsing and shape validation, and it is worth nothing, because anything expressible over it was already expressible in SQL. A term earns its place by delivering one of three things. The first is **alignment** (external PROV tooling works on it). The second is **qualification** (a relationship becomes a node that carries role and time). The third is **an axiom the relational schema cannot state** (disjointness, set containment across rows). `rdfs:comment` prose proves none of these, because prose is the part that is cheap to fake.

`SA-0001` enforces this mechanically with a dead-term test. Every term in the `factory:` namespace must be referenced by at least one committed query or one shape, or it is deleted rather than commented. That check rides the existing blocking `tests` gate. It is not a new repo gate.

### 4.7 The event log

Each spec has one `events.jsonl`, shared by every task that spec runs. A stack batch adds two beside it, in `SA-NNNN.spec-review` and `SA-NNNN.spec-write`, for the spec's review and writer sessions (`SA-0253`). Its end review and follow-up writer log in `<batch id>.end-review` and `<batch id>.follow-ups`, one each per batch (`SA-0354`). `saffron watch` follows them all. It is a log for a person, and no control reads it.

**The kinds are the `Event` union in `saffron/events.py`.** Each kind is its own frozen dataclass, never one class with a `type` string. The union is the list. This section names no count, because a count here drifts each time a kind lands.

**Every event carries `timestamp` and `spec_id`.** The timestamp is unix epoch seconds as a float, from `time.time()`. That is the one representation every reader and writer uses.

**On the wire, a `kind` field names the dataclass.** The in-memory type needs no discriminator, and a JSON line does. `EventLog.append` writes one object per line and flushes it. It never raises, and sets `failed` instead.

**A reader tolerates damage per line, never per file.** `read_log` drops a line it cannot make into an event. A truncated line, an unknown `kind` and a field of the wrong shape each cost that line alone.

**The ceiling is one file per spec, with no rotation, compression or size cap.** One `Agent` event is cut at `BOUND_CHARS` characters. Nothing bounds the file.

**A credential in an `Agent` event is redacted before the write.** `EventLog.append` replaces each credential shape PACKAGE refuses (§5.7) in the event's `event` and `line`. It does the same in `detail`, which is host text that can quote cell output. It replaces the cell's own token too, when the log was handed it. The event's `redacted` field names each shape it replaced, and never the value. For the token it holds a marker naming the cell's own token, which is not a shape. An emitter that holds the log and prints an `Agent` event prints its line from the event `append` redacted, before the size bound. So that emitter's lines carry no credential the log redacts, under `launchd` in the batch log file too. That holds when the write is refused as well. An event over the bound prints whole, where the log stores it cut. This is not the `secrets` gate, which §5.4 still reserves.

---

## 5. The cell pipeline

```
 ┌──────────┐  ┌──────────────────────┐  ┌────────────────┐  ┌────────┐  ┌────────┐
 │ DIAGNOSE │─▶│      IMPLEMENT       │─▶│ GATE ⇄ REPAIR  │─▶│ REVIEW │─▶│PACKAGE │
 │ bugs only│  │ plan checkpoint then │  │ bounded loop   │  │read-only│  │  host  │
 │ read-only│  │ write, one session   │  │ host-invoked   │  │adversarial│ │no model│
 └──────────┘  └──────────────────────┘  └────────────────┘  └────────┘  └────────┘
```

REVIEW is a separate session because it must be adversarial. It cannot be allowed to see the implementer's rationalizations. DIAGNOSE is separate because it runs under a different scope envelope and its output needs your ratification. PLAN is *not* separate: it is a checkpoint inside the implement session. A planner and an implementer are not adversaries, and splitting them pays full context cost twice for the same file reads.

### 5.1 Cell construction

```
# one-time
container network create --subnet 10.89.0.0/24 saffron-egress

# per task: each network claims the first free /24 of the subnet pool, 10.200.0.0/16
container network create --internal --subnet 10.200.0.0/24 saffron-cells-te0142
container network create --internal --subnet 10.200.1.0/24 saffron-critic-net-te0142
container run -d --name saffron-proxy-te0142 --user squid:squid \
  --network saffron-egress \                      # first: the default route
  --network saffron-cells-te0142 --network saffron-critic-net-te0142 \
  saffron/proxy            # hostname CONNECT allowlist, addressed by IP

container run --rm \
  --network saffron-cells-te0142 \                # no default route
  -e HTTPS_PROXY=http://<proxy>:3128 \            # its address on the cells /24, read back
  -e CLAUDE_CODE_OAUTH_TOKEN \
  -e CLAUDE_CONFIG_DIR=/agent-state \
  $(policy.thread_env) \                          # repo-declared, see below
  --cpus 1 --memory 4g \                          # 1 requested, 2 delivered — see below
  --cap-drop ALL \
  --mount type=volume,source=saffron-wt-TE0142,target=/work \
  --mount type=volume,source=saffron-st-TE0142,target=/agent-state \
  --mount type=bind,source=<task-dir>/gates,target=/gates,readonly \   # gates at base_sha
  saffron/cell:thermal-edge                       # built from the checkout — see below
```

**Every name in the per-task block is the task's own, and so is every internal subnet**. A task's networks and proxy carry its spec id, lowercased. Each internal network claims one /24 of the subnet pool by creating on it. A refused create moves the walk on only while another network holds that /24. So two tasks, or a task and an end review, never share a network or a proxy (`SA-0269`, `SA-0270`). `saffron-egress` alone is shared. The Gate-only cell, PACKAGE's re-verification and `saffron package`'s host probe claim from the same pool (`SA-0271`).

**Every flag in the per-task block is a requirement, and the wiring is the control**. v0.5 shipped a cell created without `--network` and without the proxy environment. The isolated network was created, and the host-binding probe ran against it. The proxy started on it and printed its address. None of it was passed to the container holding the agent. Every mechanism ran, every mechanism reported success, and all of it applied to a different container. So `network` and `env` are **required** arguments where a cell is created. Omission is an error, not a default. The test that proves isolation must start a cell *the way production starts one*. It must probe **from inside that container**, not from an ephemeral sibling (Appendix I). **That rule is about a *container's* egress**. A preflight probe establishing a property of the *network* (N1's host-binding probe) necessarily runs in an ephemeral sibling on that same network. That probe gates whether a cell is started at all, so it cannot run inside a cell that does not exist yet.

**Two of the arguments above are read before the cell exists, and neither comes from the invoking checkout.**

- **`base_sha` is the head of the remote's default branch,** fetched into the mirror at task start (§5.7). `ensure_mirror` clones from the *local working copy*. So the remote's head is not an object the mirror holds until that fetch lands. That is why the fetch is part of cell construction rather than the PACKAGE-time step it used to be. The rule that the mirror is the only remote anything downstream reads is unchanged: the mirror is where the fetch lands.
- **`/gates` is `.saffron/` as it stood at `base_sha`,** exported out of the mirror onto the host and mounted **read-only**. The runner execs the gates from there and never from `/work`. So an in-cell edit to a gate, committed or not, cannot reach the thing that judges the task (§5.4). The whole directory is exported, not `gates/` alone, because the `policy.yaml` *declaring* those gates is read from the same export (§5.4). It is the one bind mount in the block. A History run's Gate-only cell adds up to three more, all read-only: the ledger snapshot, the mirrors and the batch tree (§3.2). The bullet below arguing against bind mounts does not reach it: a handful of small files read once per gate is not pytest collection.

**The cell image is built from the invoking checkout, and it is the one input that is**. The tree, the gates and the policy all come from `base_sha`. The image comes from where the operator is standing: `.saffron/Dockerfile` read out of the working copy, with that working copy as the build context. This is deliberate, because the image is the *toolchain* and not the judgment. What a gate measures is the base tree's code either way. It is named rather than left implicit, because the drift is real and this repo's own Dockerfile shows the shape of it. `COPY pyproject.toml uv.lock /seed/` bakes the checkout's dependency lock into an image that then runs `base_sha`'s code. **The scheduler reopens this.** Unattended (§4.2), there is no checkout for the phrase to mean anything. The honest answer there is a build context exported from `base_sha` like everything else.

**The consequence, stated because it changes who can run.** A repo with no reachable `origin` can no longer start a cell. Previously the supervisor caught that and ran anyway, reasoning that such a repo could not be *packaged*. That spent a whole attempt before saying so. Network at task start was already required (`ensure_mirror`, the proxy). So this moves *when* an unreachable remote fails, not whether, and failing before the cell starts is the better end. The same call site reads `github_slug` for its refusal, so the narrowing is wider than "unreachable". A repo whose `origin` is not a GitHub remote cannot start a cell either, attended or not. That is the same trade one step further. The slug reaches `gh` at the end of PACKAGE. Discovering there that no pull request can be opened spends the whole budget to learn something knowable at task start. The checkout's `policy.yaml` is read at neither call site, nor anywhere else on this path: the cell's policy comes from `base_sha` and PACKAGE's from the default-branch head it verifies against (§5.4, §5.7). Editing it changes the next task rather than this one, the same way editing a gate does.

**Two measured prerequisites, neither obvious and both expensive to rediscover.** `container build` does not work on macOS without Rosetta installed (`softwareupdate --install-rosetta`). And `container volume create` pre-formats a volume with a `lost+found` directory, so `git clone` refuses the destination as non-empty. A worktree is therefore seeded with `git init` + `remote add` + `fetch` + `checkout` + `remote remove`. The steps are chained under `sh -euc` so the remote removal cannot be skipped on a successful seed. A seed whose fetch from the mirror fails is retried once, after a pause of at least 60 seconds. The retry runs on the same volume, cleared of everything but `lost+found`. A timeout or a failed checkout is not retried.

**The runtime is `apple/container`,** decided in rev 10 against the four-assertion spike rather than left to taste (Appendix G). `no-new-privileges` and seccomp have no equivalent and are deliberately not replaced: the per-cell VM is the boundary offered instead, and §2's whole claim is that the structural controls are the ones that hold. Every remaining flag is load-bearing:

- **No target-repo credentials: for any repo, ever, and exactly one credential of any kind**. No host `.env`, no cloud profile, no database URL, no third-party API key. Tests run against recorded fixtures. A task that needs live data is a task you run attended. This is a rule core enforces rather than one each repo is trusted to follow: the cell never receives them.
  **The exception is `CLAUDE_CODE_OAUTH_TOKEN`, and it is stated here because an unstated exception is an abandoned rule (Appendix F, principle 29)**. The agent cannot run without a credential, so the cell holds exactly one. Its blast radius is the subscription's rate limit rather than data. That is why it is tolerable, and why §2's boundary claim is written in terms of *target-repo* credentials. Rev 15 struck the API key in its favour. The token comes from `claude setup-token`, which is minted for exactly this and is revocable on its own. So the "separate credential for the factory" mitigation is kept rather than lost: revoking it does not touch interactive work. **Two things measured on the first subscription run change what this section can claim** (`docs/evidence/2026-08-21-subscription-turn-accounting.md`). The runtime still reports `total_cost_usd`: $3.88 across 65 turns for `SA-0004`. So N2's host-side sum continues to hold against a real quantity, and the in-cell `max_budget_usd` still fires. But those dollars are **notional**: an API-rate valuation of tokens nobody is billed for. No provider-side cap stands behind them, so this section can no longer reach for one, as earlier revisions did. What does stand behind them is the rate limit, which the runtime reports as `RateLimitInfo` on the same stream. It is the first ceiling in this design the cell is *subject to* rather than only *reporting*. This section sought such a ceiling from rev 1 on. What is given up is isolation of *contention*. A runaway cell burns the same rate-limit pool the operator is working in. So the failure mode moves from an unexpected bill to a tool that stops responding. That is a worse day and a cheaper one. A host `ANTHROPIC_API_KEY` is deliberately **not** forwarded even when present, and a test asserts it. That is the regression that would restore the old design in silence. Moving custody into the proxy remains the principled fix and remains unavailable. `CONNECT` tunnels are opaque, so the proxy cannot inject a header it cannot see.
- **The proxy is dual-homed, and it drops privilege by starting without it**. An `--internal` network lacks more than DNS: it has **no route out at all**. So the proxy sits on both the internal network and an egress network, egress-first, because the runtime's default route follows the first `--network`. A third leg puts it on the critic network, which no implementer joins (§5.5). The proxy is then the one bridge between the two, and its allowlist refuses a `CONNECT` to the implementer. Squid cannot start under `--cap-drop ALL` as root, because dropping privilege needs `SETUID`/`SETGID`. Rather than granting a capability, the proxy runs as `--user squid:squid` from launch, so squid never calls `setuid()`. **No capability is granted to anything but a spec session's cell.** Both facts were measured, not reasoned (Appendix I). A stack batch's spec review and spec writer run `Bash` in a critic cell (ADR 7). That cell alone gets `CAP_SETUID` and `CAP_SETGID`, so its wrapper can leave root. The host checks that `Bash` left root before the session starts (`SA-0169`, `SA-0181`).
- **Egress via an allowlisting proxy, not iptables.** Two reasons the obvious version does not work: `--cap-drop ALL` removes `CAP_NET_ADMIN`, so a cell entrypoint cannot install firewall rules. Granting it that capability would let the untrusted cell rewrite its own firewall. And `api.anthropic.com` is behind a CDN, so an IP allowlist resolved at startup starts failing mid-batch. A sibling proxy on both the internal and external networks doing hostname-based `CONNECT` filtering solves both: hostnames not IPs, zero capabilities in the cell.
- **`CLAUDE_CONFIG_DIR` on a separate volume, never under `/work`**. Session state and any OAuth credential file must not live in the tree the agent has write access to. That tree is also the one the `scope` gate walks, the secret scanner scans, and the patch export carries. Putting them together means the agent can read its own credentials and the secret scan trips on a real token.
- **A cell must see only the CPUs it has: not a quota, plus explicit thread caps.** Docker's `--cpus` is a CFS quota, not a core mask. Polars, pyarrow, and numpy's BLAS all size their thread pools from the *visible* core count. Each will spawn ~10 threads inside a 2-CPU quota. The result is heavy throttling and wildly variable test timings. That is the exact flaky-gate failure mode §7 warns about, self-inflicted.
  **What survives, and what rev 8 struck out.** The requirement above is durable, and it is not about `cpuset`: **a cell must see only the CPUs it has.** The chosen runtime satisfies it structurally. The cell's VM is configured with that many vCPUs, so `nproc` is honest with no affinity flag at all. Write the requirement, not the flag.
  **Calibrated, because the physical world needs a knob a minimal model does not see.** `apple/container` 1.2.2 allocates **one vCPU more than `--cpus` requests**. The offset is deterministic, measured at 1→2, 2→3, 4→5, 6→7 (Appendix G). That offset is not the failure this bullet is about. The guest count is honest about the VM it is in, which is the property thread pools need. The VM gets one more vCPU than asked for. So the supervisor requests `n − 1` and asserts the result, rather than trusting either number. **An offset that is measured, deterministic and asserted is a constant. The same offset assumed is a bug that surfaces as flaky gate timings.** Re-measure it on any runtime upgrade: the spike is the thing that measures it.
  ~~**Pin performance cores only.** Enumerate the P-cores once at preflight and let K fall out of how many there are.~~ **Struck in rev 8: this is not implementable on macOS under any runtime**. `--cpuset-cpus` is interpreted by the kernel that reads it, and on macOS that kernel is always inside a VM. So the mask indexes *virtual* CPUs. Which physical core a vCPU thread lands on is macOS's decision, not one any flag exposes. A VM-per-cell runtime has no pinning flag to offer in the first place. The underlying hazard is real and unchanged. vCPU threads prefer P-cores but spill to E-cores under contention. So a cell can run its gates slower than its siblings, and the difference reads as task difficulty. It is now a thing to **detect rather than prevent**: record per-gate wall clock and treat cross-cell variance at equal K as a signal about the machine, not about the task (§7).
  The runtime caps the CPUs. The repo declares *which* env vars cap its toolchain's thread pools (`policy.thread_env`). That declaration belongs to the repo because core has no business knowing that Rayon reads `RAYON_NUM_THREADS` and the JVM does not.
- **Worktree on a named volume, not a bind mount.** macOS bind mounts are slow for the many-small-files pattern of pytest collection and mypy. Clone from a bare mirror into a named volume, work there, export a patch. This costs easy host-side inspection mid-run. It buys gate suites 3–10× faster, compounding across a 4-attempt repair loop. Dependency directories (`.venv`, `node_modules`, `target/`) live in the volume too, never on a mount, in any language.
- **Services and fixtures are baked into the repo's image layer, not orchestrated by core**. A repo that needs a database says so in its own `.saffron/Dockerfile`: install it, run the migrations, seed it, all at *image build* time. Every cell then starts from the layer, which gives three things: a near-instant start with no per-task restore, no "template database" subsystem in Saffron, and a real service so migration and schema gates mean something. A repo needing nothing gets a smaller image and starts faster. Core's only involvement is rebuilding the image when `.saffron/Dockerfile` changes.
  > Rejected alternative: a `services:` block in `policy.yaml` that core turns into a Compose file. It reads cleaner, and it drags service lifecycle, health checks, and startup ordering into the orchestrator. That is exactly the kind of knowledge §2.1 exists to keep out. A Dockerfile is already the standard way to say this, and the repo owner already knows how to write one.
- **The image runs the toolchain offline, because the proxy allows one host.** Some package managers re-resolve the project on every invocation: `uv run`, `npm exec`, `bundle exec`. Such a manager reaches the network at every turn the agent uses it, and at every gate. Each such request takes a 403 from the proxy. Measured on `SA-0002`: `uv run pytest` was refused four times, and the agent spent three implement turns arriving at `python3 -m pytest`. That is a working task paying for a toolchain defect. So a repo's `.saffron/Dockerfile` bakes the environment **and** pins the runner to it, rather than only installing it. This repo sets `UV_NO_SYNC=1` beside `UV_PROJECT_ENVIRONMENT=/opt/venv`. The failure is quiet in the wrong direction: the agent works around it and the run still goes green. So it shows up as cost rather than as an error.

- **Git remote is a local bare mirror.** The cell physically cannot reach your GitHub remote. The host pushes, after gates pass.

**A second runtime exists, and it is a second safety argument rather than a port**. `podman` runs where `apple/container` cannot, and where Appendix G's Architecture A is not on offer either. A container-hosted Linux runner has no daemon and no way to start one, and podman needs none. It keeps three of the four grounds the spike decided on: an honest CPU count, an internal network, `--cap-drop ALL`. **What it gives up is the per-cell VM, which Appendix G called the single largest point in `apple/container`'s favour**. So the paragraph above stops applying to it, in both directions. With no private kernel to offer instead, `no-new-privileges` comes back on, and seccomp's default filter is relied on rather than waived. The trade is stated here rather than absorbed, because a runtime swapped in silently swaps the boundary with it.

**Rootful podman is refused outright, and a night does not run on podman at all yet**. No image sets a `USER`, so a cell runs as root. With no user namespace, that is root on the host kernel. The three flags above are then all that stand between the untrusted cell and a host holding the `gh` credential PACKAGE pushes with. Rootless podman maps it to an unprivileged user. So the supervisor asks the binary itself (`podman info`) before its first network or container, and refuses anything else. Until a cell starts on podman end to end, `saffron batch` refuses it. The one measured host refused `10.88.0.0/24`, the fixed subnet cells took then. Attended `saffron cell` does not refuse podman.

**Which runtime runs is declared and never detected,** for the reason Appendix G's principle 32 gives about proper nouns. A supervisor that picks its boundary from what is on `PATH` makes the safety argument a property of the machine. The two runtimes do not offer the same boundary. `SAFFRON_CELL_RUNTIME` names it. An unknown name is an error, never a fallback, because a fallback reports one runtime's calibration for another. `CPU_OFFSET` wrong by one then surfaces as flaky gate timings rather than as a failure.

**The CPU requirement is met less completely there, and `policy.thread_env` is what closes the gap.** A per-cell VM *has* N CPUs, so every API agrees. A shared kernel can only narrow the affinity mask: measured, `--cpuset-cpus 0-1` leaves `nproc` reporting 2 while `os.cpu_count()` and `/proc/cpuinfo` both still report the host's 4 (`docs/evidence/2026-09-11-podman-as-a-second-cell-runtime.md`). A BLAS sizing itself from `sysconf` therefore oversubscribes exactly as this section warns. So under a VM-per-cell runtime the repo-declared `thread_env` is belt and braces. Under a shared-kernel runtime it is *the* control. A repo onboarded onto such a host that declares none has an uncapped thread pool. That is a difference in what a gate result means, not only in how fast it is.

### 5.1.1 The proxy's route out is asserted, never assumed

**The proxy starting is not the proxy working**. A first install ran a whole
attempt against a proxy that had come up, taken an address, and had no route
out: `container` 1.3.0 leaves a dual-homed container's egress leg dead if
anything joined the internal network before it. The symptom reaches the
operator as ten `api_retry` events and then an API error
(`docs/evidence/2026-08-28-attach-order-takes-the-proxys-route.md`).

Every layer reported success and none of them was the path. The network was
created, the proxy was started, and its address was printed. The image was
built, the cell came up, and its whole baseline suite passed. The first thing to
use the network for what it is for was the agent. By then the run was being paid
for: the attempt ended `NOT_IMPLEMENTED`, having established nothing about the
task.

A passing check does not prove the next request gets through. `SA-0152`'s first
cell passed it from both networks, then its plan turn met ten `api_retry` events.
The turn ended `api_error` with no token served. A plan turn's first call
that ends so now ends `PROVIDER_UNREACHABLE` and exits 2 (§3.3). A turn after
one that completed keeps the state it ends in today.

So the supervisor asserts the **path** rather than the parts. It probes from an
ephemeral sibling on the cells network, through the proxy, to the one host the
allowlist names. That probe is the agent's own first request, made before the
agent exists. Any HTTP status is a pass, **401 included**: what is being
established is reachability, and no credential is being tested. The probe runs
immediately after the proxy starts and before the repo's image is built. So the
cost of the answer is one container start rather than an image build and an
attempt. The status it got goes on the operator's line: what answered, not only
that something did.

A failure here is `error`, never `fail`: the repo's code is not what is wrong.
It refuses the start before a cell exists. The task ends `PREFLIGHT_FAILED`, its run records
preflight `FAILED`, and nothing is charged to anybody (§4.3).

**This deliberately does not check the runtime's version, or the attach order
that caused this one**. That ordering fix is a workaround for a defect in
`container` 1.3.0 and will age with it. A proxy that cannot reach the upstream
is wrong on every runtime, for every cause, including the ones this design has
not met yet. It is §7's "money spent to learn something free" one layer down.

### 5.1.2 The image is the toolchain, so where it came from is part of the record

The cell image carries the toolchain every gate executes against (§5.1), which
makes it the one input a gate result is not meaningful without. Two hosts whose images differ are two
hosts whose `tests` results are not comparable, and nothing in a gate result
says so.

**`FROM` is therefore an argument, and the default is the measurement.**
`images/cell-base.python.Dockerfile` is `FROM python:3.12-slim-trixie`, and
that is what this project is built and measured against. `BASE_IMAGE` changes
nothing for a host that can pull it. (The default path does change, on purpose:
three variables point pip, requests and uv at the system CA store, and
`update-ca-certificates` runs. A host behind a TLS-terminating proxy needs
that. The provenance file below is written. The build refuses a base whose
Python is not 3.12. `.saffron/Dockerfile` takes uv from pypi at a pinned
version rather than from a registry at `latest`.) The argument serves a host
that cannot pull it. An egress policy that refuses every container registry
still permits an apt mirror and pypi. Between them, those two supply every layer
above the base. That was measured, including the SDK wheel's bundled Claude Code
binary, which is the whole reason that image is glibc rather than musl.
`images/bootstrap-base.sh` builds such a base from `debootstrap` alone.

**A base built that way is not the same toolchain, and the image says so
itself.** Both images write a provenance file: distribution, interpreter, git,
SDK, and the agent binary's own version string. Every line of it is obtained by
*running* the tool, not by restating the argument the build was given
(principle 39). That is the same rule as a gate's `tool` field in §5.4. A
bootstrapped base records `ubuntu 24.04` where the default records `debian 12`,
so the difference is legible instead of silent. **Read it before trusting one
host's gate result against another's**: that is the whole reason it exists.

**What this deliberately does not do is make the two equal**. A base resolved
from an apt mirror at the moment it runs is reproducible only to the day it was
built. The durable answer is one image built once and carried between hosts as
an OCI archive. The host that can pull runs `save`, and the host that cannot
runs `load`. The provenance file is what verifies it arrived intact. That is
worth doing before a second host's results are compared to the first's. A
`BASE_IMAGE` argument does not achieve it on its own.

### 5.2 Phase 1 — DIAGNOSE (bug specs only; the scope proposal is not)

Read-only tools, scoped to `envelope`. Output is `scope.json`: the proposed `touches` set, the identified root cause, and the evidence for it.

This phase exists because of a specific trap. The obvious design (human declares `touches`, agent is confined to it) is sound for features and fatal for bugs. In the TE-0142 example, "no rows from any of three providers" most plausibly originates *outside* `ingest/nws/**`. It could be a shared HTTP retry helper, or a Polars schema change producing a silently empty frame. It could be a continuous-aggregate refresh policy, a chunk-interval/retention interaction, or a migration that changed a constraint. Several of those are in `forbidden` or outside a hand-written `touches`. The agent would correctly find the cause and then be auto-rejected for looking in the right place. The rejection would read as "your spec needs work," which is both wrong and unactionable.

So: the agent proposes scope, you ratify. **Everything from `SCOPE_REVIEW` onward is the phase-independent half of this contract**. §5.3.1 gives IMPLEMENT the same door on any spec type. The ratification, the writeback and the rules below are identical whichever phase proposed. `SCOPE_REVIEW` items appear at the top of the morning queue as a diff of proposed `touches` plus the one-paragraph root cause. It is a genuine 10-second decision, versus a rewrite-the-spec-and-lose-a-night loop. Ratified scope is recorded in the ledger. It is also written into the spec file **on the task's own branch, as its first commit**. So it reaches `main` through the task's normal PR. It needs no exception to N1's rule that nothing unattended writes to a remote `main`. **The task's own spec path is added to the ratified `touches` when it is recorded**. Without it, that first commit fails the `scope` gate on every ratified task: the writeback changes `.saffron/specs/…`, which is not a path DIAGNOSE would ever propose. Since `SA-0024` that is necessary and no longer sufficient. The deny lists do not consult `touches`. So a repo whose spec directory is `protected` (this one is) needs the recorded spec path exempted from them too. Nothing does that yet. A control artifact that has to be committed has to be in scope to be committed. Two further things fall out, both load-bearing. The ledger is authoritative until that PR merges, so enforcement starts at turn one of IMPLEMENT rather than next batch. And `spec_sha` on `main` deliberately does *not* move while the task is in flight. Writing the spec back to `main` directly would invalidate (§4.1) the task that ratification unblocked.

Cost: ~$0.30–1.00. Cheapest possible place to catch a misconceived task.

### 5.3 Phase 2 — IMPLEMENT (with a plan checkpoint)

Full write tools inside `/work`, with an explicit list of the tools that **exist** and an explicit list of those callable without a prompt. Its permission mode is one that **cannot prompt**.

**Those first two are different options and only one of them withholds anything.** `allowed_tools` governs auto-approval, not availability: measured live, a session that named six tools there was offered all twenty-one built-ins the runtime had. They included `Task`, `WebFetch`, `WebSearch`, `SendMessage`, `Workflow`, `Cron*`, `ScheduleWakeup`. `dontAsk` denied the ones outside the list, so the boundary held. But the model spent context seeing them and turns attempting them. That is the entire saving the list was written to produce. `tools` is the option that decides what exists, and it is a positive allowlist: a name the runtime does not recognise is dropped rather than granted, so the list can only fail closed. Restated generally, because it is the same shape as the hooks warning below: **a control that denies an action and a control that removes it are not interchangeable, and only the second one saves the turn.**

That second requirement is easy to miss and fatal to get wrong. The obvious mode auto-accepts file *edits*, which covers Edit and Write and nothing else. A shell command outside `allowed_tools` still raises a permission prompt, and at 03:00 inside a container there is nobody to answer it: the attempt burns its idle timeout (§4.3) and reads as a stall. **Unattended operation requires a mode whose behaviour on an unapproved tool is to deny, not to ask**. The runtime offers one. It also offers a mode that skips permission checks entirely, which is the wrong fix. That mode removes the wasted-turn savings along with the prompt. It buys nothing safety-wise, since the real controls are structural anyway (§2).

The general form, because it will recur with every runtime option: **in an unattended system, "ask the operator" is not a fallback, it is a hang**. Any option whose failure mode is a prompt needs its non-interactive equivalent chosen deliberately.

The file tools are not full everywhere. Measured on the macOS host at the pinned SDK, Write is refused on some paths, keyed on one path component. In a cell, `SA-0255` saw Edit and shell redirects refused on one of them. A `python3` write through Bash is not refused (`docs/evidence/2026-10-10-agent-unwritable-paths.md`). So IMPLEMENT's prompt names each `touches` entry in that set, and the route to it (`SA-0259`). That line is advice inside the cell, not a control (§2).

**Configuration is loaded from nowhere.** `setting_sources` is pinned to `[]`. Its default loads project settings from the working directory. The working directory is `/work`: the target repo's checkout, a tree the task itself can edit. Measured with a planted `.claude/`: an agent definition and a skill in `/work` both reached the agent Saffron was running *on that repo*. For self-hosting, that means Saffron's own `.claude/` configures its own factory. Every instruction the agent gets is composed host-side and injected (§5.3). Nothing is read from the tree under work. The pin also stops the repo's `CLAUDE.md` loading, so the host injects it instead: read from the mirror at `base_sha`, never from the tree the agent can rewrite, and substituted as a value like the spec body. IMPLEMENT receives it, and the sessions that resume IMPLEMENT inherit it. Every fresh session receives it too, the four review lenses and the verdict lenses among them. A critic judging a diff against invariants it was never shown is judging against nothing.

#### Control artifacts never stay in the workspace

`plan.json` and `scope.json` are written into `/work`, which is the one directory the agent has full write access to. So: **the host extracts them the moment they are produced, hashes them, and never reads them from `/work` again**. Nothing downstream trusts a file the agent could have rewritten after it was validated. A validated plan that the implementer then edits without saying so is exactly the kind of failure that leaves no trace in the diff.

The general rule, which applies to anything the harness needs to be true: *if a control artifact lives where the agent can write, it is a claim, not a record*. Session state already lives outside `/work` for the same reason (§5.1). Extraction closes the same hole for everything else.

#### Spec text is data, never a template

**Vocabulary is injected per phase, not wholesale.** `CONTEXT.md` is the controlled vocabulary, and it is a host artifact. It lives in Saffron, not in any target repo, so an agent inside a cell cannot follow a reference to it. It is injected into the system prompt, and only the sections that phase needs. The critic gets findings, severities and lenses. The implementer gets gates and statuses. **Both get the scope section**, because §5.5 asks the critic for "behavior change outside the stated scope". Bare "scope" is the one word `CONTEXT.md` insists is never safe unqualified. A critic that cannot tell `envelope` from ratified `touches` from the `scope` gate is being asked to judge against a term it was not given. Neither gets the flywheel or the merge train, because nothing inside a cell can act on those.

REPAIR and REBUT take no injection of their own: both resume a session that already has the implementer's sections, and re-injecting on a resumed session pays for the same terms twice. Injecting all of it into three prompts on every attempt of every task is real money for terms the agent has no use for. And a long glossary crowds out the instructions that change behaviour.

The document is sectioned so this is a slice, not a rewrite. Sections are declared per phase in one table in `agents/prompts/`. Adding a term to the wrong section is caught by the same review that catches everything else.

Prompts are assembled from versioned template files plus substituted values. **The spec body is a substituted value, never a template**, and the assembler does not scan it for placeholders or command syntax. A spec that happens to contain `{{`, backticks, or anything else the templating layer would otherwise act on must pass through untouched. Specs are markdown written by a human about code, so it will happen. Two failure modes avoided at once: a hard crash mid-batch on a spec that looked fine, and the quieter one where user-supplied text reaches an expansion step it must not reach.

#### Structured output: the extraction turn

The Agent SDK has no first-class structured-output guarantee. Asking an agent to both do work and emit clean JSON in one breath produces neither reliably. So structured output is its own turn: the host **resumes the same session** with a prompt that forbids further action.

> Emit a single `<output>` block as the last thing in your response. **Do not change files. Do not run commands.** Do not include text outside the block.

The host then validates the result host-side with Pydantic. This is the **extraction turn**, and it is the only way a structured artifact is ever produced. On a schema failure, feed the validation error back and re-emit. Do that twice, then reject. The retry is bounded and it is about *shape*, never about content. That keeps it distinct from the gate repair loop.

This applies uniformly to `plan.json`, `scope.json`, and critic findings. It costs one cheap turn per artifact and removes an entire class of "the agent wrote prose around the JSON" failure.

**The pinned SDK now constrains the answer to a schema.** The first sentence of this section was true when it was written. It is false for `claude-agent-sdk==0.2.142`, the version the cell image pins. `output_format` takes a JSON schema, and `ResultMessage.structured_output` returns the value. It holds on a resumed session and under the production option shape (`docs/evidence/2026-09-23-structured-output-spike.md`). REBUT's rebuttal extraction turn and its verdict sessions use it (`SA-0141`). The rebuttal turn itself is sent none. Neither asks for an `<output>` block. The host still validates the value with Pydantic, because the runner that reports it runs inside the cell. A turn that cannot satisfy its schema still ends `success`, with a null value, so the null is the failure and the subtype is not. A schema whose top level is not an object is refused, which is why the plan checkpoint's plan-or-scope union has not moved. The other extraction turns still emit the block (backlog item b-4e0868).

The session opens by writing `plan.json` before touching anything:

```json
{"understanding": "...", "approach": "...",
 "files_to_change": ["src/...", "tests/..."],
 "test_strategy": "...", "risks": ["..."], "blocking_questions": [],
 "estimated_lines": 120, "estimated_test_lines": 40}
```

Validated host-side with Pydantic. **Auto-rejected, with no model call,** if any of these holds: `files_to_change` ⊄ `touches`, it intersects `forbidden` or global protected paths, `blocking_questions` is non-empty, or no test file appears and `type` ∈ {feature, bug}. On rejection the session is killed before a single implementation token is spent. On schema-invalid output, one re-prompt with the validation error, then reject.

**On hooks.** `PreToolUse` hooks run *inside the agent's own process, inside the cell*. They sit on the untrusted side of the boundary and must not be counted as a control. Their two legitimate uses:

1. **Audit tap**: every `PreToolUse` / `PostToolUse` / `SubagentStop` event appended to the attempt transcript. This is what you read when a PR looks strange and you want to know why.
2. **A path check on `Edit`/`Write`**: deny writes outside `/work` or into protected paths. Its value is *fewer wasted turns*, not safety. The real protection is that there is nothing outside `/work` worth writing to.

Explicitly **not** doing: a regex denylist over Bash command strings. It is the same category error as a prompt, one level down. It fails open on `python -c`, `make`, `sh -c "$(…)"`, any Makefile target, any interpolation. Far more often it fails *closed*, because `curl` appears in fixtures, `rm -rf` on a tmpdir is legitimate, and `git push --dry-run` in a doc check is harmless. You would spend week two loosening it until it protects nothing, and then keep counting it as protection. The controls that hold (no credentials, no route, mirror-only remote) hold whether the agent cooperates or not.

### 5.3.1 The scope proposal — IMPLEMENT's door out of an impossible spec

A non-bug spec's `touches` is declared by hand, and a hand-written set can be wrong in a way no amount of implementation effort repairs: a criterion asks for behaviour that lives in a file the set does not cover. The plan checkpoint above rejects that plan correctly and cheaply, but rejection is *all* it does. The task ends there, at `PLAN_REJECTED`. That reaches you reading "your spec needs work" about a spec that is as good as it can be, and §4.2.1 does not re-queue it. The alternative the implementer has without this door is worse: keep the plan inside `touches`, and grind every repair attempt to a ceiling having learned nothing the spec did not already say. It is the exact case §5.2 was built for on bugs, arriving one phase later on everything else. So the implementer gets the same door: **before writing a plan, it can reply with a scope proposal instead**. The proposal names the paths the criteria need, and the root cause that makes the declared set insufficient.

Three rules keep it a door rather than an escape hatch:

- **The proposal ends the attempt.** No plan, no diff, no commit: the task goes to `SCOPE_REVIEW` and waits for you. A proposal that left the session running would be a negotiation. An agent that can negotiate its own scope mid-attempt will open one whenever the work turns hard.
- **It must name a path outside the declared `touches`.** A proposal naming only paths already declared is refused rather than recorded: that is a restatement of the spec, not a finding about it. The implementer gets one further turn (exactly one) to submit either a real plan or a proposal that reaches outside. Refusing twice ends the attempt as a rejected plan. An empty `touches` always escapes this check, since there is nothing yet to be outside of.
- **The task's own spec path is added host-side**, exactly as in §5.2. The ratified set is a **superset** of the declared `touches` rather than a replacement. The prompt asks for paths "inside or outside" the declared set, and a prompt is not the boundary. So the union is taken host-side, where it is one.

What follows the proposal is §5.2's contract unchanged: the same state, the same one-click ratification, the same writeback on the task's own branch. Only the producer differs, which is why the rules live there and only the door lives here.

**The door is at the plan checkpoint and nowhere else**, and a `ponytail:` in `cell/session.py` names that ceiling: a `touches` insufficiency the implementer discovers mid-diff, after the plan was accepted, still has no exit and still burns to a ceiling. This subsection describes an opening at the start of the phase, not a standing right to renegotiate scope during it.

### 5.4 Phase 3 — GATE ⇄ REPAIR

The gate runner is **host-invoked, deterministic, and not an agent**. It executes a declared sequence in the cell and returns structured results. The agent never runs the gates and never reports its own gate status. It only ever *receives* gate output as input. This is the single most important structural property in the pipeline.

#### The gate contract

This is what makes Saffron repo-agnostic, and it is deliberately tiny. **A gate is an executable in `.saffron/gates/` that emits one JSON object on stdout.** Saffron does not know or care what it ran.

```json
{ "gate": "types",
  "status": "pass" | "fail" | "skip" | "error",
  "tool": "mypy 1.18.2",
  "failures": [ { "file": "src/ingest.py", "line": 88,
                  "code": "arg-type", "message": "…" } ],
  "summary": "4 errors in 2 files" }
```

Everything downstream is built on this and nothing else:

- **The repair loop is language-agnostic** because it feeds `failures[]` back to the agent as structured text. It never parses compiler output. That translation is the gate's job, and it belongs in the repo where someone knows the tool.
- **Baseline subtraction works** because failures are comparable by **`(gate, file, code, normalized message)`**, deliberately *not* including `line`. A task that inserts thirty lines near the top of a file moves every pre-existing failure below it. A line-keyed baseline entry then stops matching, and an untouched failure reads as new. The repair loop would then spend attempts on pre-existing code, which is the exact thing baselines exist to prevent. That is the countermeasure defeating itself on nearly every diff that is not append-only. `line` is carried for display and for anchoring (§5.5). It is never part of the identity. **An identity that includes a coordinate the change moves is not an identity.**
- **The subtraction counts. It is not a set difference.** Normalizing the message means collapsing the digit runs that embed the coordinate. In one file, two failures of one rule often differ *only* in those digits, so they legitimately normalize to one identity. Under set semantics, a single pre-existing failure then cancels every head failure sharing that identity, and new ones vanish. Baseline subtraction is therefore a multiset operation: one baseline failure cancels one head failure. One identity is exempt. A `witness` survivor at base is not subtracted, so it cancels nothing and is still new at head (§5.4.1). The known consequence: where N of M colliding failures are new, the ones *reported* can name a pre-existing line. That is acceptable, because `line` was already display-only. Found by review after v0's replays, which happened not to contain the shape (Appendix H).
- **`skip` is a first-class status**, so a repo omits gates it has no analogue for. A repo with no type system declares no `types` gate, and nothing in core changes.
- **`error` is distinct from `fail`**: the gate itself broke (toolchain missing, DB down). It never counts as a task failure. It aborts the attempt and surfaces as an infrastructure problem. Conflating these is how you get an agent spending four attempts "fixing" a crashed linter.
- **`tool` is what distinguishes "ran and passed" from "didn't run",** and v0 shipped without it at the cost of a silently green replay (Appendix H). `{"status":"pass","failures":[]}` is bit-for-bit identical whether the linter found nothing or the linter was not on `PATH` and a shell script swallowed the error. So the contract requires an opaque tool identifier **obtained by executing the tool**: `ruff --version`, not a string literal. A gate that cannot run its tool cannot produce the field. The host stores it per gate result. It treats a `tool` that differs between a run's baseline and its head as grounds to distrust the subtraction rather than report it.

**`collected` is optional.** `census`, `criteria`, `revert` and `witness` read it. A gate that enumerates reports the identifiers, and for a test runner those are its node ids. Core treats them as opaque strings: it never splits one, never assumes a separator, never infers a path from one. The one reading is a repo's own. `witness` applies the `witness_name` pattern a repo declares to find a test's name (§5.4.1). Absence is not a failure. It means the runner does not enumerate. `census` and `criteria` then report `skip`. Unlike `tool`, this field is not a trust signal. It is data core gates compare, and it is transient: `gate_results` has no column for it, so the comparison happens in memory within a run.

**`locations` is optional, and only `revert` reads it** (item 49). It maps a collected node id to the file, first line and last line that define the test at head. Core compares the file with the diff's paths and the lines with the lines the diff changes. A hunk's context counts only beside a removed line, where it is the nearest line left. It never parses the node id. A runner that does not report it leaves `revert` with its first subset alone.

**`schema_version` is optional too.** A gate result that declares none reads as version 1. The runner records any other value as `error`, with a summary naming the versions it reads. `policy.yaml` takes the same key under the same rule, refused at load (`SA-0283`).

The same replay forced two rules about `error`. Both are stated because a gate author has to know them, and neither is derivable from the schema:

- **A non-zero exit with an empty `failures[]` is `error`, never `pass`.** It means the tool objected to something the gate's parser did not recognize. A reworded output line after a version bump is the ordinary cause. It produces the identical false green as a missing binary, from a different direction. The gate knows its own exit code. Nothing downstream does.
- **Partial results are not results.** A gate's execution mechanism can break part-way: a lost test worker, a collection crash, a timeout on one shard. Then the gate returns `error` for the whole run rather than `fail` on whatever it managed to collect. There is deliberately no per-failure `error` vocabulary: a test suite that lost a worker did not produce a trustworthy result. The rule costs one re-run charged to nobody. Without it, an agent spends attempts "fixing" a test that a scheduler killed. A handed subset has one exception (SA-0127). A run that accounts for every handed name, as collected or as `uncollected`, is not a partial result, and it reports `pass` or `fail`. `uncollected` is the one per-name field, and only `revert` reads it. The whole-suite census keeps the rule.

Requiring gates to translate their own tool output is the price of admission, and it is the right price. It is ~20 lines of shell per gate, written once by the person who understands that tool. It keeps every parser out of the orchestrator.

#### Where the gates come from, and what they measure

**One invariant, which both halves of the gate boundary serve:**

> **Anything that changes what the suite measures must appear in the patch a human reads.**

Not *the cell cannot lie*. It can, and a design that assumes otherwise is how v0.5 shipped a cell where every control reported green and none was connected (Appendix I). The achievable property is weaker and worth more: a lie has to be **visible in the diff**, where the operator and `integrity` both already look.

**Gates are executed from a host-supplied copy, never from `/work`.** `.saffron/` is exported out of the mirror at `base_sha` and mounted read-only at `/gates` (§5.1). The runner execs the gates from there. An in-cell edit to a gate, committed or not, no longer reaches the runner. `reverify` (§5.7) does the same at `new_base_sha`, because it subtracts two suites of its own and they have to come from one set of executables.

**It also closes a drift nothing had recorded, and that is the stronger of the two reasons for doing it**. The baseline suite runs in the same cell and the same worktree as head, before the agent starts. Read from `/work`, the baseline ran the base tree's gates, and head ran whatever gates were in `/work` by then. So a task that edits its repo's `tests` gate changes what the two subtracted sides *mean*. That is suite drift by construction. Pinning makes both sides provably the same executable. That is the question `tool` (above) was already asking between a run's baseline and its head, and could only answer after the fact.

**The policy is read from that same export, not from the operator's working copy.** Both halves of a declaration have to come from one commit. Reading `policy.yaml` from the checkout while its executables come from `base_sha` diverges the two on any branch that touches `.saffron/`. Touching `.saffron/` is the ordinary way a gate gets written. The ledger's `policy_sha` then names a file no gate was ever resolved against. A branch adding a gate role fails preflight, reporting a broken toolchain rather than a policy the export does not carry.

**A task whose job is to change a gate is judged by the pre-change gate.** The new gate takes effect for the next task. Its *declaration* takes effect then too, so a branch that adds a gate role runs under the roles `base_sha` declares. Written down because it reads as a bug the first time someone's new gate does not fire on its own patch. The edit still lands in the patch, and `integrity`'s `gate_config` check still routes it to a person.

#### Gate roles

`policy.yaml` declares which roles the repo implements and their blocking level. Core supplies six. The repo supplies the rest.

| Role | Owner | Blocking | Notes |
|---|---|---|---|
| `scope` | **core** | yes | changed files ⊆ `touches`, and matching neither `forbidden` nor `protected`. At head, a pass names each `touches` entry with no glob that names no path at the tree base and no changed file. It fails nothing (`SA-0410`) |
| `size` | **core** | at `elevated` | changed tokens ≤ type ceiling (bug 1300 / feature 3000 / refactor 4200). A file under the repo's declared `test_paths` is not counted, and the summary names its tokens (`SA-0274`). `error` where it blocks and a file inside `touches` is binary. The patch is diffed in a fresh git dir, so no `-diff` attribute hides a text file (`SA-0118`) |
| `secrets` | **core** | yes | credential scan over the diff |
| `integrity` | **core**, repo patterns | yes | test-tampering check (below) |
| `census` | **core** | yes | collected test names at `base_sha` vs head (below) |
| `committed` | **core** | yes | the worktree is clean at gate time (below) |
| `criteria` | **core** | yes | each declared witness ran and turned green at head, and was not already green at `base_sha` (below) |
| `revert` | core logic, repo runner | yes | new tests must fail without the source files (below) |
| `format` | repo | yes | |
| `lint` | repo | yes | |
| `types` | repo | yes, or `skip` | untyped language ⇒ omit |
| `tests` | repo | yes | must accept a test-subset argument, for `revert` |
| `no-network` | repo | yes | the repo knows how to intercept its own sockets |
| `coverage` | repo | **advisory, at every tier** | see below |
| *(repo-defined)* | repo | declared | runs on every task |

The last row is where a repo's real leverage lives, and it is why the contract is worth having. A repo declares its own gates against its own hard-to-fake surfaces:

```yaml
# .saffron/policy.yaml — excerpt from one repo
gates:
  shacl:      { blocking: true }
  migration:  { blocking: true }
  perf-smoke: { blocking: false }
```

A declaration carries `blocking` and `form`, and nothing else. `form: true` marks a form gate, whose failures alone earn REBUT's one repair turn (§5.6). A core gate is never one. `load_policy` refuses a `when` key, because nothing reads one and a conditional gate would execute on every task (backlog item 19, ADR 10).

Core sees three more entries in a list. **The best gates are always the domain-specific ones**: a migration round-trip, a schema conformance check, an invariant only this codebase can state. They are the best because an agent cannot satisfy them by writing plausible-looking code. Onboarding a repo well means asking: *what is expensive to fake here?*

Five roles carry most of the weight.

**`integrity`: the anti-gaming gate.** The dominant failure mode of a hard-gate self-repair loop is not the agent giving up. It is the agent *making the gate pass*. Deleting a failing test, adding `@pytest.mark.skip` or `xfail`, sprinkling `# type: ignore`, loosening `==` to `is not None`, lowering a threshold in config. Two of those are visible in the diff and one is not, so the work is split across two gates. `integrity` fails on any newly added suppression. It also fails on any edit to gate configuration **unless `touches` explicitly includes the file**. Where the repo declares integrity patterns, it also fails an added line citing an unknown spec id. Such an id has the task's prefix, and is neither the task's own nor a spec file's at head (`SA-0393`). `census` (below) answers deletion, which a diff cannot. Without the pair, hard gates actively *train the loop toward test destruction*, because that is the cheapest path to green.

**The exemption binds `gate_config` alone, and the reason is a rule worth carrying.** `touches` is a **file-level** authorization. `scope` already requires every changed file to be inside it. So in any diff that can reach green, a per-file exemption fires on *every* file. A file-level key cannot exempt a **line-level** check without nullifying it. "Was gate configuration edited?" is file-level and the exemption fits it. "Was a suppression added on this line?" is not. Exempting it produced a measured green run on the move this paragraph names first: `touches: ["tests/test_a.py"]`, a failing test, and `@pytest.mark.skip` added to it. `scope`, `integrity`, `census` and `tests` all passed.

**What the exempted check is left covering, measured.** Exempt, `gate_config` fires only where `scope` has already failed, with one exception. It is not the one it is tempting to name. A `touches` *broader* than the gate-config pattern does **not** leave a gap: `touches: [".saffron/**"]` against an edit to `.saffron/policy.yaml` matches, so `declared` is true and the check is exempt. The only live case is an **empty `touches`**, where `scope` skips outright and `integrity` still fires. That case is the check's whole remaining value. That is thin, and it is stated rather than fixed: narrowing the exemption is a design change, and a check that fires in one case is not a check that fires in none.

The cost of not exempting suppressions is prose: a docstring quoting a token fails, and this repository's own merge of PR #5 does. That is accepted, because the failure is a `fail` and not an `error`. It reaches the agent with the file, the line and the token named, and the repair is to reword a docstring. A gate that never fires cannot be repaired, because nothing reports it.

Deletion is exempt from nothing. `touches: tests/test_session.py` authorizes *editing* that file. It does not authorize deleting three unrelated tests inside it to reach green. Exempting deletion would silence `census` on nearly every real task, since almost every spec names a test file.

A rename is not a deletion when the spec declares it. Each `renames` entry maps an old collected name to a new one, and `census` accepts that pair alone. It holds only when head drops the old name and newly collects the new one. A declared new name head does not collect fails `census` as `rename-not-collected` (`SA-0387`). `revert` reads the same pairs, so an accepted pair's new name is not a new test there (`SA-0389`).

The *logic* is core: "was a test removed or silenced?" is a question about a diff, and it is identical in every language. The *vocabulary* is not, so the repo declares it:

```yaml
integrity:
  test_paths:   ["tests/**", "**/*_test.go"]
  suppressions: ["@pytest.mark.skip", "xfail", "# type: ignore", "# noqa"]
  gate_config:  ["pyproject.toml", ".coveragerc", ".github/workflows/**"]
```

This split is the boundary of §2.1 in miniature, and it is the pattern to reach for whenever a check feels language-specific: usually the *question* is universal and only the *tokens* are local. Pushing the tokens into `policy.yaml` keeps the check in core where it gets maintained.

**`census`: which tests existed, and which exist now.** The set of test names collected at `base_sha`, minus the set collected at head. A name that was there and is not is a removed test, one failure each, unless the spec declares it renamed.

This is the same question `integrity` used to ask of the diff, asked where the answer lives. Three diff-shaped versions of it were written and all three were wrong, in three different ways. Net line count is defeated by a comment longer than the test. Run adjacency is defeated by *any* adjacent added line. Neither sees a test renamed out of collection. There, nothing is removed, nothing is suppressed, the body survives intact, and the test never runs again. A set comparison has no false positive on a `parametrize` consolidation, because consolidation keeps the names.

**It executes nothing, and needs no exception to §2.1.** The repo's `tests` gate already runs at `base_sha` to build the baseline. It runs again at head on every attempt. The names do not have to be fetched, only *reported*: the contract gains an optional `collected` field, the `tests` gate fills it, and core subtracts two lists it is already holding. Unlike `revert`, core invokes nothing here. It reads a field of a gate result, which is §2.1's original sentence rather than the exception to it. A repo whose runner cannot enumerate omits the field and `census` reports `skip`.

The two sides are not symmetric. No names at base is `skip`: there is nothing to compare. Names at base and none at head is `error`: a test suite that enumerated before the task and stopped after it is grounds to distrust the comparison, not to report every test as deleted. A head `tests` that errored has already aborted the attempt before `census` is consulted. So a truncated collection can never be read as a mass deletion.

**A skipped test is still a collected test.** Measured: `pytest -q --collect-only` lists a `@pytest.mark.skip` or `xfail` test, and the run exits `0`. So `census` does not see marker-based silencing. It is not the gate that covers it: `integrity` is. Only `-m` deselection removes a name, and that is an edit to gate configuration rather than a marker. What `census` catches is removal and rename-out-of-collection. A test still collected but silenced belongs to `integrity`. A test still collected but gutted belongs to `revert`, built by `SA-0044`.

**`committed`: the tree the gates measure is the tree the patch contains.** It reads `git status --porcelain` inside the cell. The read comes **after** the declared suite, on the baseline call and the head call alike. An artifact a gate itself writes (`.coverage`, a build dir) then appears on both sides, where the baseline subtraction can cancel it. Reading before the suite saw a clean baseline and only head's leftovers, and burned the repair turn on paths the agent never touched. The cancellation is by identity, so it reaches only artifacts whose paths match on both sides. A repo whose `.gitignore` does not cover its build output still owes `committed` a failure it cannot repair. The gates exec against `/work` while `export_patch` diffs `base_sha..HEAD`. So **any** uncommitted change is absent from `scope`, from `integrity` and from the packaged patch, while being fully live for every gate result. An uncommitted edit to the gate itself is only the sharpest instance. An uncommitted edit to any source file changes what the suite measures, while the patch a human reads does not contain it. Non-empty status is `fail`, one failure per path, never `error`: a dirty tree is the attempt's problem, not infrastructure's, and an `error` would abort the attempt and be charged to nobody.

**It needed no new control flow, which is the argument for it being a gate rather than a check**. A `fail` gets the repair turn the loop already gives every failing gate: commit your work. A second identical look is the no-progress rule (below) ending the attempt. One turn is worth its cost because this is an honest mistake a capable agent will make at least once before the prompt is tuned. Burning an attempt on it teaches nothing. Low disruption otherwise: §4.3 already measures doneness from commits, so an uncommitted tree at gate time was already a mistake.

**What none of this buys, stated so it is not discovered**. A **committed** `conftest.py` whose `pytest_collection_modifyitems` drops a test only when `config.option.collectonly` is false still defeats `census`: enumeration reports a name the run never executes, `census` passes because the name is collected, `tests` passes because the test never ran. Core cannot catch it. Collection happens inside the repo's own Python, and "what is a collection hook" is language knowledge §2.1 keeps out. The narrowing is repo-shaped and costs one line of YAML: `**/conftest.py` in `gate_config` makes `integrity` fail any diff touching that file unless `touches` declares it. It does not stop the lie. It routes the lie to a person, which is all a diff-shaped layer was ever going to do.

Three more routes reach the same place, each measured against real git with the exact flags `worktree._git` passes. **`.git/info/exclude`**: an agent appends `conftest.py` to it. Then `git status --porcelain -z -uall` and `git diff base..HEAD` both come back empty. The file is invisible to `dirty_paths` and to the patch while fully live for pytest. `DIFF_FLAGS` pins `git config` values (as `diff.srcPrefix`). This one is not a config value, so no `-c` override closes it. **`git update-index --assume-unchanged <file>`**, then rewrite the file: `git status --porcelain -z -uall` stays empty while the modified test runs live. `git ls-files -v` reports the file with a lowercase `h`, which is the cheap detection if it is ever wanted. **The in-cell toolchain is writable**: `images/cell-base.python.Dockerfile` sets no `USER` and `worktree.py` passes no `user=`, so the cell runs as root and `/opt/venv` (pytest itself) can be patched.

**`census` buys exactness against an honest suite. The gate source and `committed` buy visibility against a dishonest one. Neither buys integrity, and no diff-shaped check will.**

**So the verdict of record is not the cell's.** Every gate above executes from the read-only `/gates` mount. Every one of them still calls its toolchain from the cell's writable rootfs, and reads the tree through the cell's own `git`: the executable is pinned, and what it runs on is not. Backlog items 2, 89, 102 and 103 each closed one route one flag at a time, and the next route is the next item. The class closes where §5.7 re-verifies: in a gate-only cell the implementer never ran in, on a commit host git built from the exported patch (Appendix Q). The suites the repair loop runs stay in the implementer's cell. Their results are feedback the agent needs, and a claim the host does not publish.

**`criteria`: every acceptance criterion is prose, and an unchecked one is indistinguishable from a met one**. A spec's criteria were rendered into the PR body as `- [ ]`: unticked, always, for every criterion. No host-side component anywhere asked whether one was met. That is §5.4's founding `tool` defect one layer up, in the layer that decides whether a pull request is merged. The artifact an operator reads to decide looks identical whether the work was verified or nobody looked.

A criterion can therefore declare a **witness**: a test node id, in an optional `acceptance:` frontmatter block alongside the `claim` the PR body renders. What a ticked box then means, exactly: *a test by this name ran at head and passed, and if it existed at base it was not green there*. It does not mean the criterion was met. The witness's body is out of reach, which is `revert`'s question and not this one.

**It reads two gate results and invokes nothing**: `census`'s route, and the cheaper question §2.1's seam asks before reaching for `revert`'s exception. Both suites already ran: *did witness W pass on this side?* is `W ∈ collected` and `W ∉ {f.code}`, two lists the host is already holding. The cost is one contract obligation parallel to `collected` itself: a `tests` gate must key its failures on node ids. Where it does not, `criteria` reports `skip`.

**How core knows the field carries node ids, without parsing one.** A name is opaque, so a gate that recognises `::` holds language knowledge. The whole test is set membership: **a side is readable iff its failures list is empty, or some `failures[].code` appears in that side's `collected`**. Failures present and disjoint from the enumeration mean the runner keys failures on something else, and that side is `skip`. This is measured, not hypothetical: until b-bba47a this repo's own `tests` gate read a regex over the whole output first. One printed `path:N: word: message` line inside a failing test matched it. Then every node id vanished from the field for that run. Its gate now reads node ids from pytest's own `FAILED` and `ERROR` lines, and another repo's gate can still key on something else. Without the membership guard the naive rule reads *W was collected and W ∉ {"error"}* and reports `pass` for a witness that failed. A ticked box over a red test is this gate's own defect, reintroduced by the gate that closes it.

**The direction is the load-bearing part**. A criterion claiming the change *did* something must name a witness that did **not** pass at `base_sha` and passes at head. One already green proves nothing about this change. `preserves: true` claims the opposite and is checked the opposite way, green at both sides. A witness absent from `collected(base)` because the diff adds it is the ordinary new-criterion shape. It produces no `error` anywhere, so the baseline suite (§4.4) is unaffected.

**`skip` is not a failure and is the common case**, and the PR body says which kind of unticked a box is. Where no gate result stands behind the checklist, it renders as *not mechanically checked*. It does so because an unticked box meaning *nobody looked* must not render identically to one meaning *the witness failed*. Reaching for a default witness would be worse than skipping. A criterion checked against an invented test is the defect this gate exists to close, wearing the fix's clothes.

**What it cannot see.** A **vacuous** witness: a new test is absent from `collected(base)`, so "did not pass at base" is free, and `def test_w(): assert True` satisfies everything expressible here. `revert` closes that case. Nothing here does. A **flaky** witness that happened to fail at base makes a no-op criterion read as met. The rule has no repetition or quarantine, unlike baseline subtraction, which tolerates flakes by cancelling them. A **refactor** spec has no behaviour change, so every criterion is `preserves` and the rule yields no signal for that spec type. And a witness that exists at base and is modified by the diff is judged on its name, not its body. `revert`'s second subset reports such a test when the runner reports `locations`.

**`revert`: the anti-theater gate, and the best cost/value ratio in the system**. Revert the source files of the diff, keep the test files, run only the new tests, and require them to **fail**. An accepted rename's new name is not a new test, unless a criterion names it (`SA-0389`). `SA-0044` shipped it file-level rather than hunk-level, which its own `ponytail:` names: a file that is half test and half source is reverted whole or not at all. One extra test run, or two when both subsets below hold a name. It reaches the repo's toolchain only through the declared `tests` gate, as `witness` does (§2.1, §5.4.1). That is why the contract requires the `tests` gate to accept a **test-subset argument**. It is the single most constraining line in the whole contract, and worth the constraint: every serious test runner supports it, and without it this gate degrades to a full-suite run per attempt. It asks whether the new tests test anything, which is not lens #3's question (§5.5.1). It catches deleted assertions, `assert result is not None`, and tests that pass identically on `main`. **A test rewritten under its old name is a second subset, and it is advisory** (item 49, decided 2026-11-07). With `locations` reported at head, `revert` takes each test collected at base and at head whose lines a changed line under `test_paths` reaches. That is an added line inside them, or a removed line beside them. It leaves out the first subset, `preserves` and the exempt, and runs the rest in the same reverted tree. A test of it that passes there is reported as advisory, and it never changes `revert`'s status. A checkout or restore that fails is still `error`. A cosmetic edit, such as a renamed variable, passes there too, so this subset blocks only once runs measure how often that happens. An edit to a helper, a fixture or a `conftest.py` moves no test's lines, so this subset never sees it. Once `SA-0273` lands, one kind of new test is exempt. A test REBUT adds to kill a surviving probe can pass without the source, because the property it guards held at base. The probe run after REBUT will decide that test instead (§5.6, ADR 3). A declared witness is set aside when its mutant's file lies outside the diff's source and the repo's test paths. Reverting that source cannot change its result (item 84). `SA-0291` adds a criterion's `subject:`, the path its claim is about, for a mutant placed elsewhere. Once it lands, such a witness is set aside only when its subject lies outside that source and those test paths as well.

No mutation tool sweeps the diff. Edits chosen to break one behaviour are run instead (ADR 3). Where a repo declares `witness:` patterns, `witness` derives one edit per constant a witness names (§5.4.1). `mutmut` does not rerun the suite per mutant, measured on 2026-08-25 (§11). It cannot scope below a function, and cannot run over a suite that gates its own tree. `cosmic-ray` scopes to a diff, but lacks the string-literal operator the one real defect needed.

**`coverage` is advisory, deliberately, and at every risk tier.** Blocking on changed-line coverage generates exactly the behavior `integrity` exists to prevent: the cheapest way to satisfy it is a test that *executes* new lines without asserting on them. It also misfires structurally here: `except` branches for provider timeouts, `if TYPE_CHECKING`, defensive gap handling, and pure refactors where every changed line is a moved line. Report it in the PR body. Block on `tests`, `revert` and a surviving probe (ADR 3).

> Through rev 6, §5.6 made `coverage` blocking at `risk: elevated`, contradicting the paragraph above. Resolved in favour of the paragraph, and the reasoning generalizes: **an argument against a gate does not weaken as risk rises, it inverts**. Elevated risk is where a gamed gate does the most damage. So it is the last place to switch on the one gate whose cheapest satisfaction is theater. This is the same defect Appendix B caught in `size`, living in the same sentence. It survived one revision longer because only half of the sentence was fixed.

**`revert` generalizes past code, which is a useful test of a spec.** `SA-0001` produces a vocabulary, not a program, and the gate still bites: reverting "the source files" means removing `factory.ttl` and the shapes, after which the shape and query tests must fail. Tests that pass against an empty graph get caught. Any artifact with an executable claim about it (a schema, a config, an ontology) is checkable this way. The corollary is a cheap smell test when writing a spec: *if you cannot say what reverting it would break, your acceptance criteria are prose.*

**The repair loop:**

```
for n in 1..max_attempts:
    results = run_gates(cell)
    new_failures = results.failures - baseline.failures     # §4.4
    if not new_failures: break
    if new_failures == prev_failures: escalate_or_abandon() # no progress
    agent.repair(new_failures)                              # resumed session
```

- **Only new failures count.** Failures on `base_sha` are pre-existing and not this task's problem. Otherwise every task inherits your flaky tests and burns its budget on them. The one exception is a `witness` survivor at base, which is not subtracted. The spec declared its mutant, so killing it is work the task was given (§5.4.1).
- **No-progress detection.** The same new-failure set two attempts running means the agent is stuck. Stop paying. The comparison uses the same identity as above, counted the same way, for the same reason. Comparing raw bytes instead would make this dead code, because every repair shifts line numbers. A permanently stuck agent would then look like it were making progress forever. Counted rather than set-compared because fixing three of four colliding failures is progress and a set cannot see it. Optionally escalate once to a fresh session rather than a resumed one. Sometimes the accumulated context *is* the problem.
- **`EXHAUSTED` is a respectable outcome.** A task that cannot pass its own gates in four tries is telling you one of two things. Either the spec was underspecified, or the codebase is hostile at that point. Both are worth knowing.
- **The budget stop shares it, deliberately.** A task the spend ceiling stops before its next turn is `EXHAUSTED` too. In the ledger and the morning queue, that is indistinguishable from four failed attempts. The distinction lives only on the watch line. Accepted for v0.5, which is attended: the operator is reading that line as it happens, and the `tasks` row carries the budget and the spend. It stops being acceptable when the queue is read the next morning instead of watched, so v1 splits it. The two have opposite remedies: raise the budget versus rewrite the spec.

#### 5.4.1 The `witness` gate — an acceptance claim that nothing guards

**Added 2026-09-05, on measurement** (backlog item 69). Nine tests
shipped in one session naming a behaviour they did not guard. Each passed every
gate, all three lenses including `adequacy`, and a human read. Each was found by
running a mutation. Two were written by review agents and one by the operator's
own session while fixing the others.

**The premise.** A vacuous test and a sound one are textually identical. Nobody
writes a test intending it not to guard, so intent, naming and structure all
read correct. Vacuity is not a property of the test's text. It is a property of
how the *pair* responds to perturbation. Reading examines one object while the
defect lives in the relation between two. That is why §5.5.1's lens cannot
answer this and says so in its own prompt.

**The spec must not disclose its own mutant.** A mutant is only evidence if the
implementer has not read it. The spec body *is* prompt text: `build_system_prompt`
substitutes it as `{spec}`. So is every claim, which `witnesses_block` hands
the implementer and `criteria_section` hands the critic. So `parse_spec` refuses a
mutant whose `find` text appears in the body or in any claim, before a cell starts
(backlog item 82). This was measured on `SA-0063`, which dictated the heading its
own mutant pinned and produced this repo's first `witness` verdict. That verdict was
sound evidence the mechanism works and none that the tests were honest. The refusal is
a policy one: the spec parsed, so it keeps its id and a retirement to `done/`
still credits its dependents. It follows that a mutant pins text the existing code
already determines. A spec creating new code declares a witness and no mutant,
accepting a `skip`. That is a real limit on the answer this gate gives, not a rule of
thumb. This is a tripwire and not a boundary: paraphrase evades it, and the cell can
read the spec file itself (item 80). The seed fetches the mirror's branches by an
explicit refspec and takes no tags (`SA-0237`). So a ref outside `refs/heads/*`, such as
the record's, stays out of the cell under either config measured to widen a bare fetch.
Anything kept on a branch still reaches the cell.

**A mutant lives on `refs/saffron/mutants`, never in the spec** (item 80, decided
2026-11-07). The ref's tree holds one `<spec id>.yaml` per spec, keyed by the id, so
an edit to the spec leaves its mutants in place. `saffron mutant` writes that file and
pushes the ref to the repo's origin. The mirror takes the ref in a second fetch of its
own, because its general refspec leaves out `refs/saffron/*` (`SA-0278`). `run_task` reads
each criterion's mutant from the mirror's copy and records the ref's commit beside `spec_sha`. A queued
spec that still declares a `mutant:` inline is refused, since a cell would read it from
`HEAD`. A spec in `done/` keeps its inline mutants as history and is never run. The cell
never holds the ref, because the seed fetches `refs/heads/*` alone.

**A mutant can name its case** (`SA-0355`). A mutant on the ref can carry a `case`: one
sentence naming the part of its claim the witness leaves untested. A survivor's failure
quotes that sentence after the claim. It adds no `find`, and no `replace` beyond what a
claim or case holds. So
REPAIR learns which case to add, and never the edit that would falsify it. The case
is prompt text, so the disclosure check reads it: a `find` that any criterion's case
holds is refused, as one a claim holds is.

**What the gate does.** A spec's `acceptance:` already pairs a claim with the
witness that guards it. Each entry can also have a **mutant** on the ref: the
smallest edit that breaks the claim while leaving the code syntactically whole.
For each such entry the gate applies the mutant to the head tree. It then invokes the
repo's declared `tests` gate over **exactly that one witness**, and requires the
result to be `fail`. A mutant the witness survives is the finding: the claim is
asserted by nothing.

**It is `revert`'s exception, not a new one** (§2.1). The gate executes no tool:
it applies a text edit the *spec's author* supplied, or one core derives from the
repo's patterns. It then invokes a gate the repo
already declared, through the same JSON contract, with the subset argument
`revert` established. Core still knows nothing about the toolchain, only that a
`tests` gate exists and that the contract obliges it to accept a subset. Any
future core gate wanting to run something must fit that shape or move to the
repo side.

**Why the spec's author declares the mutant rather than an agent generating it.** A cell
is untrusted. A mutant it authored is a mutant chosen to be killed. The
operator writes the spec, and the claim and the edit that breaks it are one
thought. §5.5.1 asks the lens to name that edit as a vacuity probe, and the
host runs it (`SA-0109`). The cost is real and lands where it belongs:
writing a claim now means saying what would falsify it.

**An edit a spec could not declare.** The reason above is about the implementer,
which wrote the code and the tests. During REVIEW the host asks one fresh session per acceptance claim for
one edit per sentence of that claim (`SA-0113`, `SA-0328`). Each edit is the smallest
that would make its sentence false, and a session names at most sixteen. The session sees
the claim and the diff, and is never told which witness guards it. That
withholding is what makes the edit evidence. Its author cannot see what would
kill it, so it is not chosen to be killed. The edit is a **criterion probe**
(`CONTEXT.md` §4). One that survives its criterion's witness is a claim nothing
guards. The host applies each one in a gate-only cell. Before any cell, the host
declines one whose file matches no `touches` glob and is not its criterion's
`subject`. It records the edit `unproven` (`SA-0400`). A survivor is a blocker for REBUT
whether or not it anchors to the diff (`SA-0120`, `SA-0299`, ADR 3). Its claim names each test that failed under the same edit and not at head (`SA-0322`). Where the suite answered and none did, it says the whole `tests` gate stayed green.

**An edit a spec lists in prose.** A criterion also lists its known **wrong
versions** (`CONTEXT.md` §4), one sentence each (`SA-0187`). The implementer
reads them. The lenses' criteria and the criterion-probe session omit the
field. An edit steered by the author's list is no evidence about what the
list missed. A list left in a spec's notes still
reaches the lenses with the body. During
REVIEW a fresh session per such criterion turns each version into an edit. It
sees the claim, the list and the diff, and never the witness. The host applies
each edit in the gate-only cell the criterion probes use, and runs that
criterion's witness. Before any cell, the host declines an edit that keeps its
whole `find` and adds only lines the repo declares inert. It does so for a
criterion probe too, and records the edit `unproven` (`SA-0396`). When the diff edits a file a
parent's witness names, the host asks that witness each version the parent's own record
killed. A survivor names its parent. The REVIEW line counts them chosen, survived, refused
and unproven (`SA-0401`, `SA-0402`). A survivor is a blocker for REBUT
whether or not it anchors, filed as a surviving criterion probe is (`SA-0190`, `SA-0299`). An answer that
is not the schema is re-prompted once in its own session, as a lens's is. A
criterion still without a usable answer is an `error`. It blocks nothing, and
the REVIEW line and the pull request name it (`SA-0202`).

**An edit the gate derives.** A witness can compare the code's output with
the constant it tests. Any value then passes it (backlog item b-5b1f8a). So
`witness` also derives a **constant mutant** from the diff (`SA-0280`). It
changes the value of a constant the diff edits. It then runs each witness whose
own text in the diff names that constant. A witness that stays green is a
survivor, filed as one under a declared mutant is. What a constant looks
like, and where a witness's text lies, is language knowledge. So the repo
declares both as Python `re` patterns under `policy.yaml`'s `witness:`
(§2.1). `integrity`'s tokens are the nearest precedent, though they are
plain substrings. Core applies the patterns to each changed file's text at
head, counting a match only when the diff adds a line inside it (`SA-0416`).
It runs nothing new. A repo that declares none derives none. A constant in a declared
test path is never mutated. Some survivors are false. A witness that feeds the
constant in, or names it only in a comment, also stays green.

**Reversion is at hunk granularity and cannot reach this.** `revert` (§5.4)
stashes whole files and asks whether the new tests test *anything*. Scaling it
down to hunks does not help: a diff that adds a function has one hunk, and
reverting it kills every test trivially while the token-level property inside it
goes unmeasured. All nine of the above live below hunk granularity. **`revert`
asks whether the tests test anything. `adequacy` asks whether they test each
thing and cannot run. This asks the same question and can.**

**A declared mutant that does not apply fails, and any other edit that does not
apply is named** (b-a68b24, `SA-0351`). A mutant the spec declared fails the gate
when its `find` text is absent or matches more than once. The diff moved that
text, so the repo's code is wrong and not the gate. The failure names the
criterion's witness and the count, and never the edit. A base run that reports
the same failure cancels it, as with any failure the diff did not cause. A
constant mutant, a criterion probe or a wrong version that does not apply is
still `skip` for its criterion. The result *names* every such criterion. A check that buys
nothing without saying so is the defect one level up, and it is the failure mode Appendix I is
about.

**A gate that mutates the tree guards itself against a dirty one.** `witness`
runs inside the declared suite, and `committed` runs after it
(`saffron/gates/suite.py`). The order is deliberate, because `committed` must see what the
gates leave behind (§5.4). So the file a mutant targets can carry uncommitted
work. `source_mutated` refuses one that is not at `HEAD`, landing on `skip`
the way `revert` does. A failed write restores from `HEAD` before it re-raises.
Any future gate that edits the tree owes the same guard, since `committed` will
not have run yet. `SA-0062` specified the opposite order and passed review
(backlog item 78).

**Blocking level.** Blocking at every tier. A claim guarded by nothing is
the same defect at `standard` as at `elevated`. Before `SA-0288` the gate
suite held `witness` advisory at `standard`, the level `size` carries.
`SA-0267` was `standard`, and its own declared mutant survived its witness on
two gate suites. The task still went `READY_FOR_REVIEW`, and REBUT never saw
the survivor (backlog item b-02d328).
A spec declaring no mutants, whose diff yields no constant mutant,
reports `skip`. So this cannot fail a task retroactively until a repo
declares `witness:` patterns, which is an operator step. Once it does, a
queued spec written before them can draw a constant-mutant survivor. Once
`SA-0280` and `SA-0288` landed, a false survivor blocks as a true one does.
A survivor at base is not subtracted
(§5.4), so it blocks until the task kills its mutant.

### 5.5 Phase 4 — REVIEW (adversarial)

Fresh session, read-only tools, different system prompt, ideally a different model or effort level. It never sees the implementer's transcript. It sees the spec, the diff, the gate results, the acceptance criteria, and the repo's
`CLAUDE.md` at `base_sha` (§5.3). A spec that declares `history` also shows it the History run (§3.2).

Its instruction is not "review this code":

> Find the reason this change should not be merged. Assume it is subtly wrong. The gates passed, so the defect is not something the gates check — look for what gates cannot see: an acceptance criterion technically satisfied but not actually met; a fix that treats a symptom; behavior change outside the stated scope; an assumption about the data that holds in fixtures but not in production. Report only findings you can point at a specific line for. **If you cannot find a real defect, say so — do not manufacture one.**

That last clause is not politeness. A critic prompted to find problems will always find problems, and you will spend your mornings adjudicating invented ones.

**Findings are reconciled against the diff before they count**. The critic emits `file` and `line` per finding. The host drops any finding it cannot anchor, and logs the drop. An unanchorable finding is either a hallucination or a complaint about pre-existing code. Neither belongs in a queue that is supposed to be about *this change*. A host-filed survivor is neither. The host ran its edit and watched the witness stay green, so it reaches REBUT anchored or not (§5.4.1, `SA-0299`). Same move as measuring doneness from git (§4.3): treat agent output as claims, reconcile against a host-computed fact set. Perhaps twenty lines of code, and it is the difference between a critic you read and a critic you learn to skim.

**Anchoring admits two targets, not one, and the second exists for lens #3**. The rule was written for blast radius, §5.5.1's retired #3, which is asked *what else calls this*. So that lens's best findings point at lines the diff never touched: an unupdated caller, a missing migration, a serializer left behind. **The rule outlived the lens rather than lapsing with it:** test adequacy also cites code the diff did not touch. The test whose job was to catch the change often predates the diff. A hunk-only rule discards most of what that lens is for. The drop-rate diagnostic below would then read as a prompting defect when the reconciler is what is wrong. So a finding anchors if its file and line fall **inside a diff hunk**. It also anchors if that line **mentions an identifier the diff added, removed or renamed**. The second test is deliberately crude. It tokenizes the changed lines on word boundaries and intersects them with the tokens on the cited line. A shared token anchors unless it is one of 54 common English words in any case, such as `the` or `The` (b-38d45f). It knows no programming language. Crude is enough, because anchoring only ever had to establish that a finding points at real code with a real connection to this change. Everything else a lens files is still dropped and still counted.

> The general lesson, because it will recur: **a reconciler tuned to one producer silently disables another**. The hunk rule was written with lenses #1 and #2 in mind. Left alone, it would zero out #3 without a single error message. The only symptom would be a lens that looked badly prompted.

Dropped findings are recorded with `anchored = false`, not deleted. A lens that keeps producing unanchorable findings is badly prompted, and the drop rate is how it tells you.

**Severity is two levels that count and one that does not**. `blocker` routes to REBUT. `concern` reaches the operator's judgement and is the number in a queue line. `note` appears in the PR body and is excluded from every count. The reason is that without a third level, every true-but-trivial observation inflates the concern count that drives queue sort order. You then learn to ignore the number. The critic is told the distinction explicitly. A lens that files everything as `concern` is as much a prompting defect as one that hallucinates.

Four lenses, **different lenses, not repeated ones**:

1. **Correctness & data semantics**: timezones, chunk boundaries, null/gap propagation, unit errors, market-hours assumptions, and what a failure leaves behind on disk or in a worktree (`SA-0286`).
2. **Contract & schema**: public API compatibility, migration reversibility, serialization and schema conformance, anything downstream consumers depend on.
3. **Test adequacy**: whether the tests in the diff would notice the code being wrong. It catches an assertion on a value the exercised path never reads. It catches a test that constructs the value it then asserts, and a structural check over source text a rename defeats. It catches a witness whose setup is the only input the change is correct for.
4. **Conventions**: each hunk read against the repo's standing instructions at `base_sha`, and against the code or text it describes. It catches a term used against its meaning, a stated rule broken, and a type, constant or helper restated rather than imported. It reads the `_Avoid_` lists, and a word on one is a finding where the standing instructions enforce them. It also catches a comment, docstring, citation, count, message, log line or prompt string that says what the code or cited text does not. Such a line can sit outside every hunk, when the change made it false (ADR 8, SA-0195).

#3 was **blast radius** until 2026-09-02 and is not any more. §5.5.1 records the amendment and the evidence behind it. Only the *content* of #3 changed. The numbering is an API, and this section is cited by it.

**Each lens is a separate host-invoked session, not a subagent**. The runtime has a subagent facility that fits a lens almost perfectly, with per-agent model, effort level, and a read-only tool list. That facility is the wrong mechanism here for one reason: *the model decides when to spawn a subagent*. A REVIEW phase that asks one session to delegate to two or three lens subagents produces a lens set that varies by task. It varies silently, with no error when a lens is skipped. Saffron needs all declared lenses to run on every reviewed diff, so the host invokes each one and collects its findings. The subagent *shape* is still the right configuration: it is where per-lens model and effort live. That shape is driven from the host rather than requested in a prompt.

This is §4.3's doneness rule again, one level out: **anything that must happen every time is measured and driven by the host. Anything the model decides is a claim**. A lens that runs only when the model thinks it is relevant is not a lens, it is a suggestion.

One property the subagent facility does confirm: a fresh session receives no parent conversation at all, only what its invoker puts in the prompt. That is exactly the isolation this phase requires. That isolation means the diff, the spec, the gate results and the acceptance criteria must all be passed explicitly. There is no context to inherit, by design.

**A fresh session is not a fresh container.** Until rev 21 every lens ran in the implementer's own cell. Each was a new conversation, but it re-executed the agent runner and the SDK from a rootfs the implementer had root over. It also read `/work`, and every file a finding anchors against, through the implementer's `.git`. Each lens now runs in a **critic cell**, a new container from the repo's cell image. Its worktree is `tree_base` with the exported patch applied and committed by that cell's own git. It sits on a critic network that the task's proxy joins and the implementer does not. What the critic reads is then the patch that ships. The network is the critic's own because the task network gave none. Measured on it, the critic cell and the still-running implementer each reached a listener in the other (item 135). A forged export can hide the agent's work from the pull request, but not from the critic. A patch that will not apply to its own base ends the task `EXHAUSTED`. The agent can cause that failure, and one charged to nobody would be a free way past the critic. The one exception is a binary change: the export carries it as a `Binary files … differ` stub that no base can apply, and that ends `GATE_ERROR`, as PACKAGE already treats it. An agent can reach the stub on purpose and go uncharged, but nothing ships from it, so it is no way past the critic. It is the ceiling `size` and `integrity` already carry for a hidden binary (backlog item 118). The gate table each lens is shown moves out too. It moves into a gate-only cell on the same rebuilt tree, never into the critic cell. A gate in the critic cell would run model-authored code as root in the container the lenses then re-exec their runner from. `SA-0087` built the critic cell for REVIEW, `SA-0088` for REBUT's verdicts, and `SA-0089` the gate-only cell the table is computed in. `SA-0091` gives the verdict session the diff its blockers were filed against (backlog item 118). A line number is then read against the tree it was filed on.

A stack batch's spec sessions depart from the read-only rule, by ADR 7. A spec review or spec writer gets `Read`, `Glob`, `Grep` and `Bash`, and neither `Write` nor `Edit`. Its `Bash` runs as an unprivileged account through `/opt/saffron/unprivileged`. That account can read `/work` and cannot write it (`SA-0169`, `SA-0181`).

**Any single blocker routes to REBUT.** No voting. A majority rule sounds rigorous and is decoration here. The lens remits are meant to be disjoint, so a vote over them would mean "never" at any count. Appendix L measured two lenses filing one finding anyway. Principle 51 reads that agreement as a fact about the prompts, never as corroboration, so the rule rests on principles 9 and 51. False positives are handled by the rebuttal plus queue ordering (§6), which is the better mechanism anyway.

**A lens that produced no findings ends the task `REVIEW_INCOMPLETE`.** Its session failed, or its output was not the schema twice. So does a REVIEW session its pool could not cover (§4.3). Its line then says the review was cut at its budget. An unrun lens must not read as a clean review. Without a REVIEW pool cut, the host's own survivors still go to REBUT. A lens with an error gets no verdict session there. REBUT's own `EXHAUSTED` or `GATE_ERROR` stands. Any other end, a REBUT pool cut included, leaves the task `REVIEW_INCOMPLETE`. Its line names each host-filed survivor a lens with an error holds. It also names what the post-rebuttal probe left of each (`SA-0407`). The state is terminal, so a batch scan neither stamps it `ORPHANED` nor re-queues it (§4.2.1). Such a task leaves the state through a pull request. `reconcile` reads a merge of one the row carries (`SA-0408`). Or `saffron adopt` names a by-hand one, and a green re-gate of its head moves the task to `READY_FOR_REVIEW` (`SA-0455`). That pull request's own review then stands in for the lens that did not run. Until `SA-0287` such a task stayed at `REVIEWING`, and a stamping scan read the halt as a crash (backlog item b-032c3e).

This section argued until 2026-09-02 that lens #3 in a naive design would be "test quality". It also argued that `revert` displaced that lens by answering it mechanically and for free, a bucket-1 solution displacing a bucket-3 one (§8's triage rule). **That argument is withdrawn, and §5.5.1 says why**. The direction is still right. The displacement was not measured, and when it was, it did not hold.

#### 5.5.1 Lens #3 is test adequacy, not blast radius

**Amended 2026-09-02, on measurement rather than reasoning** (`docs/evidence/2026-08-25-mutation-testing-vs-a-lens.md`, backlog item 6). Two claims this section made are false:

- **`revert` does not displace a test-quality remit**. It reverts the source files, keeps the test files, and requires the new tests to fail. For a spec that lands source and tests together they do fail, for the trivial reason. Nothing in that check asks whether a particular line is tested. **`revert` asks whether the new tests test *anything*. This remit asks whether they test *each thing*.** The two do not overlap, and the second is the one nothing else covers. `SA-0044` built it, file-level, which is the ceiling its own `ponytail:` names: a file that is half test and half source is reverted whole or not at all. Measured once it shipped, the reverted tests failed to *import*, so this repo's `tests` gate reported `error` and `revert` reported `skip`. The gate now names each handed test it cannot collect as `uncollected`, and `revert` reads that test as failed without its source (item 50).
- **A test can be fully covered and still prove nothing.** `saffron/gates/core/size.py` reports 100% statement coverage and 97% branch coverage. Its one partial branch is not the defect. A line whose removal left all sixteen of its tests green was executed by every one of them. An *executed line whose effect nothing observes* is the class coverage cannot report by construction. That is why a coverage gate was priced against this remit and lost.

**What the lens is**. A prompted critic (`saffron/agents/prompts/review-adequacy.md`) holding no tool that can run anything: no test runner, no interpreter, no mutation harness. The evidence above priced all three against this remit and rejected them. The lens cannot mutate a line and watch a test fail. So every finding instead names the smallest edit that would keep the suite green while the behaviour breaks. That is what makes a finding checkable in one command by someone who *can* run one. Otherwise it would be a claim about coverage the lens has no way to confirm.

**The host runs the probe the lens names** (`SA-0109`). After REVIEW, the host applies each anchored adequacy finding's vacuity probe in a gate-only cell. A probe that edits a declared test path is `unproven` and never applied. So is every probe in a repo that declares no `test_paths`, since source cannot be told from test (`SA-0119`). For the rest, the host runs the repo's `tests` gate over the probed tree. Only a failure of a test the diff adds kills a probe (`SA-0138`). Any other new failure is recorded beside the verdict and kills nothing. The verdict decides the finding. `survived` makes it a `blocker`, because no test the diff adds noticed the behaviour break. `killed` demotes it to a `note`. `unproven` leaves the severity the lens filed, and a probe the cell could not apply or answer is `unproven`, never `killed`. The lens still runs nothing.

**Blast radius is retired, not deferred**. It is the lens that would have caught the `git config diff.srcPrefix` escape (Appendix L), and that argument stands. But the lens was never built, because it was gated on a risk tier nothing wires. The gap measured on two live diffs was test adequacy instead. Reviving it is a new decision with its own evidence, not the resumption of this one. What the retirement does **not** touch is the second anchoring target above: the reconciler rule blast radius motivated is load-bearing for #3 as it now stands. One consequence is deliberate and worth stating rather than discovering. All four prompts still route callers-and-downstream findings away to "the blast-radius lens". So that class is owned by nobody, and four seats suppress it rather than one seat leaving it uncovered. It stays so on purpose. A `Not yours` list edited to release the remit would scatter it across four lenses. That is the overlap §5.5 spends its no-voting rule on. A second overlap is kept on purpose (`SA-0286`). A truncating write sits in the correctness remit as what a failure leaves behind. It sits in the contract remit too, where a written contract promises the file. The contract lens filed one that way in the 2026-09-07 pass, and `SA-0286` did not take that route from it.

**Ungated, by decision**. The lens runs at every risk tier, not at `elevated` only. Measured against this repo's own specs, 28 of 34 declare `elevated`. So gating would exclude six tasks to save one lens session ($0.76–$0.91 on the two it was priced against). Each lens adds $2 to REVIEW's floor (§4.3). So the third lens, and then the fourth, `conventions` (ADR 8), each raise what REVIEW can spend past a task's budget by $2. The six-task figure dates from 2026-09-02 and no longer holds. Re-measured 2026-09-30: 100 of 179 specs run `elevated` once `elevate_on` applies, and 73 declare it. Gating would now exclude 79 tasks. The operator settled it on 2026-11-07: no tier gates a lens (backlog item b-07f694). A lens skipped on 79 of 179 tasks would weaken what a `0 blockers` line says, and a lens costs under a dollar.

### 5.6 Phase 4b — REBUT

The implementer session resumes and gets the confirmed blockers, then each anchored concern numbered after them. **One** attempt to either fix each or argue the finding is wrong. A fix turn that ends with no result event and leaves HEAD where it was attempted nothing. So it is followed by a second fix turn (b-acecf4). Both outcomes recorded. Gates re-run. A concern's answer is recorded, and the pull request shows it whenever REBUT's result stands. No lens verdicts it.

**An unreadable rebuttal is recorded as unreadable, never as no answer** (item 42). The ledger's rebuttal fact covers each confirmed blocker and each anchored concern. It says whether the implementer answered it, left it unanswered, or answered in a turn nobody could read. The morning queue counts the last two apart from a sustained blocker. Before this, all three read as no argument, and `SA-0040`'s critic confirmed a blocker whose answer a trailing comma had destroyed.

**An extraction that is not the schema is re-prompted once** (item 42). The re-prompt quotes the validation error and draws on the extraction's reserve. The fix turn is not repeated for it, since HEAD already holds what it did. A second unreadable answer is recorded as unreadable. A fix turn is repeated once only when it ended with no result event and HEAD did not move. The second fix turn resumes the same session with the same prompt. A crash of it charges its own floor alone, since the first already charged the carry. It gets REBUT's whole cap again, since the first did nothing. The extraction's and the verdicts' reserves keep their size and open from what the second fix turn left. Both turns' costs still count toward the task's spend, so REBUT can spend past its cap by one crashed fix turn. A fix turn that moved HEAD gets no second one. Nor does one that failed with a result event, which is where a REBUT pool's budget signal arrives. On a second fix turn that records no rebuttal either, REBUT ends `REBUTTAL_UNJUDGED`, unless a REBUT pool cut it short. Its line names the first crash, then the second error. In the spec loop's run 90, `SA-0462`'s agent exited -6 with no result event at $8.04. Its line said only that the rebuttal moved no commit and made no argument.
**REBUT runs under a fixed cap of its own.** A task whose spend already meets its `budget_usd` still rebuts. REBUT's sessions are held to a cap of $10.00 and two reserves, under the budget as past it. None inherits the task's remainder, save the form-gate repair turn below (`SA-0231`, backlog item 120). The cap is the most any measured REBUT spent, rounded up. On 2026-10-07 that was $9.29 (`SA-0223`), among 67 REBUTs. `SA-0203` first set it at $7.00 from 53. The rebuttal turn gets the cap. The extraction and the verdicts each draw on a reserve of their own, so a costly fix cannot starve them. The extraction's pool is $4.00 plus what the last fix turn left of its cap. The verdicts' pool is $2.00 plus what the extraction left of its own. A turn that ran past its pool leaves nothing, and the next reserve stays whole. Each verdict gets what its pool has left. Each reserve is a measured maximum, rounded up. One extraction spent $3.08 (`SA-0272`), among 88 REBUTs on 2026-10-15. One REBUT's verdicts spent $1.16 (`SA-0266`), among 86 with a verdict on 2026-10-14. The extraction resumes the whole implement session, so its cost grows with that session and not with the fix. Until b-4901d2 every session shared the cap. On `SA-0272` the fixes left the verdict $0.51, and on `SA-0273` they left the extraction $2.47 (b-4901d2). A pool cuts a REBUT short in two ways: a session it cannot cover does not start, or a session ends on its own budget signal. A refusal is no cut where a session that failed without that signal brought its pool to the limit, since that death emptied the pool. If `run_rebut` would then end `REBUTTAL_UNJUDGED`, that pool is what left the rebuttal unjudged. The task ends `EXHAUSTED` with its blockers standing. Its line says REBUT ran out of its budget, or that the extraction or the verdict ran out of its reserve. It carries the error of the first session that pool cut. Only the pool of the last stage to start can cut. A session that fails without that signal is no cut, whatever it spent. On `SA-0368` an agent killed by its runtime read as a cut and ended `EXHAUSTED` (b-f582ee). Any other result of `run_rebut` stands, a red re-run's `EXHAUSTED` and an errored re-run's `GATE_ERROR` included. The cell enforces each session's own ceiling (§4.3), so a session can still run one turn past it. The cap bounds which sessions start, not the last cent. Afterwards a task whose REBUT started at or past its budget has a budget line saying REBUT ran past the budget and what it spent. The batch counts that spend before its next task, as it counts any turn. Until `SA-0203` such a task ended `EXHAUSTED` before the rebuttal turn, and the night paid for lenses it could not answer (b-4c5dc7). Beside a lens with an error in REVIEW, a REBUT a pool cut short ends `REVIEW_INCOMPLETE` instead, on the line §5.5 names.

**If that re-run is red, the task is `EXHAUSTED`, and REBUT does not re-enter the repair loop**. The rebuttal diff and the failing gate are both kept for you to read. Reopening repair here would let a task ping-pong between two phases on one budget. It would also pay to paper over the most informative failure in the pipeline. That failure is a fix for a confirmed blocker that breaks something else. Such a fix is the clearest possible signal that the change and the finding both want your attention rather than another attempt. Under budget, new failures in form gates alone earn one repair turn and one more re-run first (`SA-0311`). That turn alone among REBUT's draws on the task's remainder, and REBUT's measured spend includes it.

**A probe runs again before that re-run** (`SA-0273`, backlog item b-4a63b7). Some blockers carry a probe REVIEW saw survive. When the rebuttal moved HEAD, the host asks each such probe again in a gate-only cell built from the post-rebuttal patch. Each run is recorded in `rebut-probes.json`. A test the rebuttal added that kills a probe there is exempt from `revert` at the re-run, and again at PACKAGE's re-verification (§5.7). Such a test can guard a property already true at base, so it passes with the source reverted. Its kill is the evidence `revert` asks for. Before this, such a test failed `revert`, and a sound fix ended `EXHAUSTED`. A test the rebuttal added that kills no probe is still judged. The exemption is also written to `revert-exempt.json`. A post-rebuttal patch the probe cell cannot apply ends the task as the verdict cell's would: `EXHAUSTED` when refused or empty, `GATE_ERROR` when binary. Entering the probe cell can raise, and so can its baseline `tests` gate. After either, the task ends `GATE_ERROR` when every new failure at the re-run is `revert` failing a test the rebuttal added. The blocker's own verdict still comes from the lens session.

Why allow rebuttal rather than mandate a fix: sometimes the critic is wrong. A recorded disagreement between two agents is a strong signal about *which part of the diff to read carefully*. Unanimity is far less informative than a documented argument.

**The order, settled**. "Confirmed blockers" here means *anchored* (§5.5), plus every host-filed survivor (§5.4.1). The host has already established the finding points at real changed code, or watched a witness survive an edit. That is the only confirmation available before a rebuttal exists. The critic's `verdict` (§4.1) comes **after** the argument. The implementer rebuts those blockers. Then each lens that raised one answers it `confirmed`, `withdrawn` or `contradicted`. It answers in a fresh read-only session that sees the argument and never the transcript behind it. That session runs in a critic cell rebuilt from the post-rebuttal patch (§5.5). A critic verdicting first would be restating its finding rather than disagreeing with an answer, which is the one thing this phase exists to record. Four outcomes reach `READY_FOR_REVIEW`. They are every blocker withdrawn, a fix that commits and stays green, a confirmed blocker the implementer argued against, and a contradicted blocker. None of them is the machine's to settle, and adjudication is yours, in the PR. A lens answers `contradicted` when the rebuttal rests on one spec line and its finding on another line of the same spec that disagrees. It quotes both lines. The host finds each quote in the spec text the session was shown, with whitespace collapsed, and requires the two to differ. A `contradicted` answer with a quote missing or not found is read as `confirmed`, never as `withdrawn`. So is a `withdrawn` answer on the host's survivor of a `preserves` criterion, unless its first answer was `fixed` and HEAD moved. A `preserves` claim holds across the whole file, so a line outside the diff is no defence (b-cd5fd2). The host reads a `withdrawn` answer on its survivor of a parent's wrong version as `confirmed` too, whatever the first answer was (`SA-0405`). The state's line counts a contradicted blocker apart from the confirmed ones, and never as withdrawn. §6 ranks it with them, and the pull request's disagreements table shows both quotes (`SA-0188`). Backlog item b-ab4b33 proposed `SCOPE_REVIEW` for it, and the operator chose `READY_FOR_REVIEW` on 2026-09-28. A rebuttal that neither moved HEAD nor recorded an argument against a blocker earns nothing and ends `REBUTTAL_UNJUDGED`, unless a REBUT pool cut it short. So does a rebuttal that a started lens gave no verdict on. A lens that never started, beside one that did, makes the outcome `GATE_ERROR` instead. `NOT_IMPLEMENTED` would name the wrong phase. Until `SA-0276` such a task stayed at `REBUTTING`, and a stamping scan read it as a crash (backlog item 120). Beside a lens with an error in REVIEW, that lens answers no blocker (§5.5). The task then ends `REVIEW_INCOMPLETE` wherever this paragraph names `READY_FOR_REVIEW` or `REBUTTAL_UNJUDGED`.

**Risk tiering**. `risk: elevated` is set explicitly in the spec, or auto-elevated when the diff touches any path in the repo's `policy.elevate_on`. A repo with migrations and an ontology could list `migrations/**`, `**/*.ttl` and `trading/**`. Saffron's own lists `saffron/gates/**` and `saffron/cell/**`. The tier makes `size` blocking and marks the queue entry so you read it cold rather than skim. **It does not add a lens:** every lens `review.LENSES` declares runs on every reviewed diff at every tier (§5.5.1). No tier gates a lens, by the operator's decision of 2026-11-07 (backlog item b-07f694). The tier buys a gate and an ordering, not a critic. **`coverage` does not become blocking** at `elevated` or at any other tier. See §5.4.

Getting `elevate_on` right is most of what "onboarding a repo" means, and it is worth more than any amount of gate configuration. It is the repo owner answering one question: *where in here does a plausible-looking wrong change hurt most?*

### 5.7 Phase 5 — PACKAGE (no model involved)

Host-side, deterministic:

1. Rebase onto current `main` (or onto the parent branch, if stacked). Conflicts → `MERGE_FAILED`. Never ask an agent to resolve conflicts unattended. A plausible-looking wrong answer there is expensive. Prior art suggests a middle path (see §11, "what I'd revisit"). **"Rebase" is the intent: the change lands on today's default branch. `git apply --3way` of one squashed patch (below) is the mechanism.** Both are true. The document never said so, and a reader meeting them in order takes one for a contradiction.
2. Push `saffron/TE-0142-forecast-gap` to the real remote **with `--force-with-lease` pinned to the SHA the packager checked out**. If the branch moved underneath, the push fails loudly instead of silently clobbering. A re-queued task, a second run, or you pushing a fixup by hand can each move it. Turning a race into an error costs one flag.
   Branch mutation is also serialized: one writer per branch, ever, held across package and merge-train operations. A `CHANGES_REQUESTED` task that gets re-queued must not race the merge train rebasing the same branch.
3. Open the PR. Body generated from the ledger, under the three headings a person's own pull request is asked for (`.github/pull_request_template.md`). **What** covers spec, risk tier, diff size, attempt count and cost, and the spec's own statement of the problem. It also covers root cause (if diagnosed), and the acceptance-criteria checklist with the critic's assessment of each. **Verification** covers what the suite was measured on, new failures, disagreements, and the test files the diff touched. It also carries the gate table, findings with rebuttals, and the transcript path. A **Concern answers** table follows the disagreements. It gives REBUT's answer to each anchored concern, under the concern's own number (`SA-0360`). **Not covered** lists the checks that did not judge this code. Such a check is a gate the repo declares none of, a gate that errored, or a failure held advisory. It lists a checklist no `criteria` result stands behind. It lists a lens's findings that never anchored and so reached neither the implementer nor §6's concern count. It lists a rebuttal turn that recorded nothing, so every blocker of it is unread. §4.3 distinguishes that turn from a turn that argued nothing. The turn's error string is no likelier to be quoted here than in the table. It also lists the implementer's own unadjudicated notes. The body also names each criterion whose wrong versions no session answered, by its witness (`SA-0202`). **The two bodies share a spine and cannot share a file**. A person's template is guidance they edit freely. This one's section order is load-bearing: the notes render strictly last, so cell-authored prose cannot read as having moved a table above it. The test-file diff is sized last because it is the only unbounded section. A test holds the two heading lists equal. Nothing else couples them. Gates that ran at `base_sha` and were not re-run are deliberately **not** in **Not covered**. The case below makes that provably redundant, and calling it a gap would be false.
4. Append the queue line to the batch index. The line replaces the task's live row, the one written as each phase started (§6).

**A task REBUT could not pay for is packaged too, and stays `EXHAUSTED`.** REBUT has a fixed cap of $10.00 and two reserves (§5.6). Where `run_rebut` would end `REBUTTAL_UNJUDGED`, a REBUT its cap or a reserve cuts short ends the task `EXHAUSTED`. Its gates are green, and no critic finished judging its confirmed blockers. PACKAGE runs the four steps above on it, re-verification included. **Not covered** says the task ended before the critics finished judging its rebuttal, and names each blocker that stands. A rebuttal that committed after REVIEW leaves commits no lens read. Re-verification judges them, and **Not covered** says HEAD moved whenever `rebuttal.json` records it. Every state PACKAGE records for it is `EXHAUSTED`, a refusal included. After a refusal or a `PackageError` its branch is pushed as for any task with no pull request, and the commit names the refusal. That push never replaces a branch whose `EXHAUSTED` task opened a draft. Nor does it replace the branch when the task's own row carries a pull request. The same holds when another row of the spec carries one at `CHANGES_REQUESTED`, `APPROVED`, `REBUTTAL_UNJUDGED` or `REVIEW_INCOMPLETE`. Every other `EXHAUSTED` task opens no pull request, as before. It never reached REVIEW with green gates, or its gates went red after the rebuttal. Or its patch would not apply in a Gate-only or critic cell. In a stack batch the task still adds no layer (ADR 7). Its pull request targets the branch its cell was cut from, and the batch never links it into the stack. Such a task waits on its draft. `reconcile` applies only a merged answer to it, which moves the task to `MERGED` (`SA-0251`). A closed, open or ready draft leaves it `EXHAUSTED`. In a stack batch, a green re-gate under `saffron adopt` makes such a task the top layer, if it ran after every layer (`SA-0373`). None of this paragraph reaches a REBUT beside a lens with an error in REVIEW. A pool that cuts such a REBUT short ends it `REVIEW_INCOMPLETE`, and PACKAGE never runs (§5.5).

**The base a task is cut from is the head of the remote's default branch as of task start**, not the invoking checkout's `HEAD`. It is fetched into the mirror before the cell is built (§5.1), so both ends of the comparison below read one source rather than two. Two consequences, both intended. Uncommitted and unpushed local work leaves a task's base. Running from a dirty feature branch used to include it silently. This is the change most likely to surprise an operator standing at a terminal. And re-verification below measures against a base the ledger already names, not one reconstructed from wherever the operator was standing. (Until rev 21 this consequence was that re-verification's skip became reachable by construction. §5.7 no longer skips.) The rejected alternative is to keep `HEAD` and have PACKAGE compare against it too. It is symmetric and needs no network. It loses because it makes a task's base unreproducible from the ledger. And §4.2 cannot start tasks unattended if two tasks queued the same night are cut from different trees for no recorded reason.

**A stacked task has two bases, and they answer different questions**. `base_sha` stays the run's pin. Gates, policy and the `.saffron/` export are read from it whether the task is stacked or not. So two tasks queued the same night are still measured against one declaration. `tree_base` is what the worktree is built on and the patch is exported against: `base_sha` for an ordinary task, and the parent's branch head for a stacked one. `patch.json` records both, because PACKAGE has to apply the patch against the tree it is relative to while reading its policy from the pin. Collapsing them was the defect the three specs building stacking each had to avoid in turn (`SA-0022`, `SA-0025`, `SA-0026`).

**The parent's head is fetched, never remembered**. A task row's `pushed_sha` is written by PACKAGE, or by `saffron adopt` from a pull request's head (`SA-0313`). A branch moves afterwards. Every review fix an operator commits by hand puts it ahead. The ledger is asked *which branch*. The branch is asked which commit, freshly, at both ends. It is asked once when the cell is built and again at PACKAGE. At PACKAGE, a parent that merged in the meantime falls back to the default branch. A parent that is gone is `MERGE_FAILED`, rather than a pull request opened against a branch that is not there. Nothing else puts the parent's objects in the mirror. `ensure_mirror` fetches from the *local working copy* and prunes. So a parent branch that is not checked out in the operator's working copy is deleted from the mirror between one task and the next.

#### v1: one squashed commit, a draft PR, and re-verification of every packaged commit

v1 packages **one squashed commit**, not the agent's own. The cell's commits
live on the worktree volume and die with it. So `patch.diff`, a squashed
`git diff`, is the only thing that survives teardown (§5.1). The consequence
is a provenance seam and the body states both halves: **the pushed sha is not
the cell's head sha**, and the cell's head names an object no longer reachable
anywhere. The agent's own commit subjects are captured before teardown and
carried in the commit body. Without that, a transcript would be their only
record.
A commit `saffron package` makes after PACKAGE raised carries none, because nothing
persists them past teardown (`SA-0266`, `SA-0268`).

The PR opens as a **draft**. Real enough to exercise the path nightly, without
pinging reviewers while v1 settles.

**Re-verification runs on every packaged commit**. Until rev 21 it ran only
when the base moved. The argument was that an unmoved base makes the merged
tree byte-identical to the one the suite ran on. A re-run would then be
provably redundant. That argument proves the *tree* is the same and says
nothing about the *verdict*. The suite that ran on that tree ran inside the
implementer's cell, on a toolchain and a `.git` the agent had root over (§5.4).
Re-running it elsewhere is the first time the answer is computed outside the
untrusted zone at all (Appendix Q, principle 58). It is also where the diff
half of the class closes. The packaged commit is built by host git from
`patch.diff`. So every gate in the fresh cell, `scope` and `integrity`
included, measures the tree that is pushed and the diff a reviewer reads.
What the implementer's `.git` said does not change that. `SA-0086` builds it.
Until it lands the skip still stands, and backlog item 118 carries it. The
suite re-runs **inside a cell, never host-side**, because the applied tree
carries `.saffron/gates/*` exactly as the patch left them. Exec'ing those on
the host is the control plane executing model-authored code (§2). Both of its
runs read their gates from a host-supplied export at the new default-branch
head (§5.4). So the patch's own `.saffron/gates/*` are never executed anywhere,
and the two suites it subtracts come from one set of executables. **PACKAGE
reads its whole policy out of that export**, unconditionally and whether or
not the suite re-runs. The commit a package is verified against declares the
gates it is verified with, exactly as `base_sha` does for the cell. The pull
request body then describes the change under the declaration it was measured
with. The gate-only cell runs the suite twice and subtracts as always. It runs
at the default-branch head for a fresh baseline, since a moved base invalidates
the old one anyway, and at the packaged commit.
It is the whole gate suite, core gates included, assembled by the one module
the cell's attempts were judged by. So the two cannot differ in shape
(principle 54). Every diff-reading gate measures from the new head, because
that is the diff a reviewer reads. The tier is computed afresh from it (§5.6),
and the pull request reports that tier. Drift between the two suites is
infrastructure, exactly as an errored gate is. New failures are `MERGE_FAILED`.
After a moved base, that means the change did not survive contact with today's
main. On an unmoved base, it means the cell's own verdict did not reproduce
outside the cell. The two share a state for now, with a note saying which.
Whether the second needs its own state is backlog item 118's vocabulary
question. Principle 55 is why a test must not assert on the state alone.

**Two measured `git apply --3way` hazards** (git 2.50.1), both of which break
the obvious implementation:

- A **conflicting** apply exits 1 **and still writes the file**, with `<<<<<<<`
  markers and a staged `U` entry. "The apply failed" and "nothing happened" are
  not the same state.
- A **degraded** apply exits **0**. With the preimage blob absent and the hunk's
  context matching, git prints `error: repository lacks the necessary blob to
  perform 3-way merge. / Falling back to direct application...` to stderr and
  succeeds. Conflict detection silently becomes a context match.

So the exit code alone decides nothing: a non-zero exit is `MERGE_FAILED`, and a
zero exit whose stderr names the missing blob is an `error`.

**PACKAGE refuses to push a patch carrying the cell's credential**. It is the
first component that moves cell-authored bytes off the host, and the cell holds
`CLAUDE_CODE_OAUTH_TOKEN` (§5.1). A token pushed to a real remote is effectively
undeletable. This is a refusal, not the `secrets` gate. That gate is still v1's
to build. Until it exists, **the residual risk is every credential shape the
refusal does not know**, on the remote and on the host. `events.jsonl`,
`plan.json`, `notes.json` and the task's own `findings.json` redact the
refusal's shapes and the cell's own token before each is written. Each sits
in the task directory. A shape the list misses is
written in each of them. `patch.diff` is written as the cell left it, and that
is accepted risk. PACKAGE applies and pushes that text, so redacting it would
change the code the push carries. The push already carries the same text to
the remote. Every other file in the task directory is written as it came,
`pr_body.md`, `rebuttal.json` and `scope_proposal.json` among them. An
emitter that holds a log prints an `Agent` event's terminal line from the
event that log redacted. So its lines on stdout, and under `launchd` in the
batch log file, carry no credential the log redacts. That holds when the
write is refused too. A spec session's log holds no token, nor does the
end review's or the follow-up writer's. So their lines redact the shapes
alone. A print-only emitter prints its lines as they
came, `saffron draft`'s and `saffron review`'s among them. Every other
event kind's line is printed as it came.

Model-authored text is neutralized before it enters a commit body or a PR body:
GitHub acts on `Fixes #12` and `@name` in both, so a cell can close an issue or
notify a person without executing anything.

Two deviations from the list above each wait on a named sub-project. First, the
acceptance-criteria checklist ships **unchecked** only where no witness is
declared. `criteria` judges a witness's name and outcome, never the claim
itself, so no *lens* produces a per-criterion assessment. Second, there is no
root-cause section, because DIAGNOSE does not exist.

---

## 6. The morning queue

**The queue is an index, not a viewer**. §5.7 already pushed a real branch and opened a real PR with the full body. So GitHub's review UI, with line comments, syntax highlighting, blame, and phone access, is already yours for free. Building a second diff viewer duplicates the best-engineered component in the stack for no gain.

So the deliverable is one small static page, ~50 lines of Jinja: a sorted list of queue lines, each linking to its PR.

```
thermal-edge  TE-0139  READY   2 att $6.40  1 concern  +180/−22  → PR #211
thermal-edge  TE-0144  SCOPE   diagnosed: shared retry helper    → ratify?
saffron       SA-0001  READY   1 att $8.20  0 concerns +410/−0   → PR #14
thermal-edge  TE-0142  MERGE_FAILED  conflicts with #209         → PR #213
saffron       SA-0003  EXHAUSTED  3 att $9.10  types: 4 new      → log
toolbox       —        SKIPPED  policy.yaml: unknown gate role "typecheck"
```

Sort order, designed so you can dismiss in 10 seconds and accept in two minutes:

0. Skipped repos: an entire repo produced nothing, which is the most expensive thing on the page
1. `SCOPE_REVIEW`: one-click, and it unblocks the next night
2. **Every state that needs you and is not a reviewable diff**: `MERGE_FAILED`, `PLAN_REJECTED`, `PREFLIGHT_FAILED`, `GATE_ERROR`, `NOT_IMPLEMENTED`, `EXHAUSTED`, `ORPHANED`, `RATE_LIMITED`, `PROVIDER_UNREACHABLE`, `REBUTTAL_UNJUDGED`, `REVIEW_INCOMPLETE`. Rev 17 widened this from the first two, against `_STATE_RANK` in `report/index.py`, which now holds the other nine with a reason recorded at each: absent them, a task that could not pass its own gates or whose cell died sorts *below* a green PR. `_STATE_RANK` ranks `SPEC_WITHHELD` and `SPEC_DRAFTED` at this level too. It also ranks `REVIEWING` and `REBUTTING` alongside elevated risk. Those are tasks the night left mid-phase, and this list leaves them at that level deliberately rather than by omission.
3. **Sustained blockers, descending**: a blocker the critic verdicted `confirmed` **and** the implementer answered with an argument rather than a fix (§5.6's `action`). Both halves are load-bearing: `confirmed` alone also covers a blocker the implementer *fixed and committed*. Ranking on that would rank a task by work already done, the mirror of the defect this level exists to fix. See below. `sort_key` implements this as `_SUSTAINED`, ranking above `risk: elevated` but never above the states in level 2, which already need you more. Its ranks 3 and 4 moved to 4 and 5 (`SA-0008`). A blocker verdicted `contradicted` counts here as a `confirmed` one does (§5.6).
4. `risk: elevated`
5. Everything else by concern count descending, counting concerns, not findings (`CONTEXT.md` §5): `note` is excluded by construction

**Level 3 is the one a live ledger added, and it is the page's job rather than a refinement of it**. §6 used to rank on concern count alone, guarded by the claim that *"`blocker` never reaches this page unrebutted"*. That claim is true and it is not the property the page needed. A blocker that reaches REBUT and is verdicted `confirmed` **was** rebutted: the rebuttal failed. And `anchored_concerns` sums `severity == "concern"`, so it contributes nothing to the number the page was ranking on. Measured on this repo's own ledger: `SA-0005` (PR #21) is the most expensive task Saffron produced. It drew three blockers, two of them anchored and therefore routed to REBUT (§5.5), and the critic confirmed both. One was confirmed against an argument, which is the sustained disagreement `rebut.py` itself hands you as *"recorded disagreement, yours to adjudicate"*. The other was confirmed against a fix the implementer had already committed. It renders as `0 concerns` on the bottom line of ten, wearing the same caption as four scaffolding rows. A page that exists so you can dismiss in ten seconds put the one row you must not accept last. `docs/evidence/2026-08-25-morning-queue-from-real-rows.md`.

**A confirmed blocker answered with a fix nobody committed ranks *with* a sustained one and is not counted *as* one**. `rebut_state` already measures it, as `claimed and not moved`, and says so in the `why` it hands the ledger, where no page has ever read it. It is a different failure from a sustained disagreement: the implementer did not argue and lose, it promised and did not deliver. On a page read in ten seconds, those want different words rather than one number meaning both. Conflating them is the move level 3 exists to undo, one layer further in. So it enters level 3's rank and keeps its own count. The measurement is task-level and therefore a floor: `moved` is one bit for the whole rebuttal. So a task whose HEAD did move reports none of these even when only one of two claimed fixes landed. Naming that ceiling is cheaper than a per-blocker attribution the phase cannot make.

**An unread or unanswered blocker ranks with a sustained one too, and keeps its own count** (item 42, §5.6). No argument reached the critic for it, so a confirmed verdict on it says nothing about the finding. A REBUT its pool cut short still counts its unread blockers on its line.

> Three judgements, three words (`CONTEXT.md` §5): the critic **verdicts**, the implementer **rebuts**, the operator **adjudicates**. This level ranks on the first two. Nothing writes an adjudication yet, and `findings.adjudication` is `NULL` on every row in the ledger.

**The queue's rows read `queue.json`, not the ledger, and item 170 moves their source to the record**. A stack batch's view above them is the one part read from the ledger (`saffron/report/stack.py`, `SA-0152`). At a task's end, two writers append its `QueueLine` to a store in the batch tree, and the page renders from it. PACKAGE appends one for every result it returns. `run_task` appends one for a task that never reached PACKAGE, and for an `EXHAUSTED` task whose PACKAGE opened no pull request (`SA-0100`, `SA-0204`). The ledger cannot reproduce that store. `tasks.risk` holds the tier the spec declared, and a `QueueLine` holds the effective tier the diff earned. Since `SA-0124` PACKAGE's diff stat, the one this section's mock shows (`+180/−22`), also lands in `tasks.added` and `tasks.removed`. A line `run_task` writes after a push carries the stat of the branch it pushed, and only `queue.json` holds that stat (`SA-0423`). The decision makes the record on `refs/saffron/*` authoritative and the ledger an index folded from it. `queue.json` becomes a render of the record, and then goes (`docs/superpowers/specs/2026-09-20-the-record-on-git-refs-design.md`). `queue.json` is not a render yet, so today the file is still the store this page reads.

**A running task has a live row.** It is written as each phase starts. The queue line later replaces it under the same repo and spec key. A task that ends before PACKAGE replaces it too. A batch scan that stamps a task `ORPHANED` rewrites its row to `ORPHANED`. A killed cell then sorts with the states that need you. The page refreshes itself, so a page left open shows the night as it runs (backlog item b-0703c8).

**Sort by state, not by repo**. The temptation with multiple repos is to group them, and it is worth resisting. The most urgent item across all repos belongs on the top line, and grouping buries a skipped repo under another repo's routine PRs. Repo is a column you scan, not a heading you navigate.

The batch header shows counts by terminal state, total spend, wall clock, and per-repo preflight and base-suite status. It also shows the one number that says whether this is working: the **trailing accept rate**.

**Three of those six had no source when measured, and the gap is not evenly distributed**. Measured against the real ledger (same record), the three are these. Wall clock arrives with the `batches` table §4.2.1 decides. `runs.preflight` was a column that existed and was never written. `SA-0099` gave that column a writer. It holds one outcome per task, which the per-repo preflight field would aggregate, and the header does not read it yet. And nothing anywhere records whether a task was merged, which is the trailing accept rate's whole input. Terminal-state counts and base-suite status both render today. The baseline suite is recorded with `run_id` set (`cell/session.py`), 64 rows across ten runs, and joins per repo through `runs.repo_id`. Total spend renders but reads `0.0` on the five tasks that predate cost reconciliation, which is a truthful zero rather than a gap. **A header field with no source is not a smaller header. It is a field that renders a confident em-dash**, and the batch header is the part of this page an operator reads first.

*Trailing*, and the qualifier is not pedantry. This batch's accept rate is unknowable when the batch ends. Nothing is merged yet, because merging is what you do next. The header shows the rate over settled tasks, this night's among them. Its window is the last twenty settled tasks, roughly the smallest n at which the number means anything (§8). A header field that claimed to score the night it was printed would be reporting on work not yet done.

**The window holds settled tasks.** The rate is the share of them that merged. A settled task is in a `DONE_STATES` state whose outcome waits on nobody, with the exception below: `MERGED`, `REJECTED`, `MERGE_FAILED`, `EXHAUSTED`, `NOT_IMPLEMENTED`, `PLAN_REJECTED` or `SPEC_WITHHELD`. An `EXHAUSTED` task with a draft still waits on that draft, and moves to `MERGED` if it merges (`SA-0251`). A `NOT_IMPLEMENTED` task with a pull request `saffron adopt` attached moves the same way (`SA-0264`). The window counts each by its state until then, as settled and not merged. A green re-gate under `saffron adopt` also moves an `EXHAUSTED`, `NOT_IMPLEMENTED` or `MERGE_FAILED` task to `READY_FOR_REVIEW`, which leaves the window (`SA-0313`). A task the scheduler re-queues on its own `task_id` has not settled. Neither has a task whose outcome still waits on the operator. Item 52 made `reconcile` the writer of `MERGED`, so the field has a source (backlog item b-49a2f7).

Inside the PR body, the ordering that matters is: **disagreements first.** Anywhere the critic and implementer diverged goes above the gate table, because that is where your judgment is worth the most.

### 6.1 Merge train

You approve in GitHub by marking PACKAGE's draft ready, and `saffron reconcile` records that as `APPROVED` (item 52). GitHub refuses an author's own review approval, so this is the only approval you can give. Nothing merges on your click. No train is built yet, so today your merge is still `gh pr merge`. Approved tasks enter a serial train that rebases onto current `main`, re-runs the **full** gate suite on the merged result, and merges only if green.

**`reconcile` reads a merge only where the default branch holds it.** GitHub marks a stack layer merged once its head reaches the branch below. The branch below can sit unmerged for hours. So a merge into another base moves the task to `MERGED` only once the default branch holds the merge commit. Until then the row stays as it was, and `reconcile` prints the base it merged into. When the task's state is one `saffron adopt` takes, adopt can then move it onto the pull request that now carries its layer (`SA-0462`, b-72892c).

**`saffron regate <task id>` judges a pull request's head until the train exists**. Review commits pushed after PACKAGE reach no gate the cell passed (backlog item 97). The command runs the task's gate suite over the head GitHub holds, in gate-only cells. Its baseline is the merge base with the branch the pull request targets. Its gates and policy come from the task's own `base_sha`, so no later change to them judges an older task. It records the result beside the task and leaves the state alone. It also asks the task's own killed wrong versions and each parent's of every witness a review commit edits. A survivor counts as a new failure (`SA-0403`, `SA-0404`). No agent runs. It judges the branch as GitHub shows it, which is not the merged result the train would judge.

**`saffron review <task id>` reads a pull request's review commits with the end review's two lenses**. A review commit reaches no in-cell lens and no REBUT (backlog item b-549012). The range runs from the packaged head, or its rebased copy after a restack, to the branch's head at origin. Each lens turn is a COMMIT_REVIEW attempt on the task. The findings land in the task directory under `commit-reviews/`, and the state never moves. It exits `0` with no blocker and `1` on a blocker. It exits `2` when it declines the task or a lens errors (`SA-0326`).

Green-in-isolation is not green-after-merge. The conflict-set scheduler prevents *file* collisions but not *semantic* ones. Two tasks can each pass while jointly breaking an invariant, and stacked branches (§4.2) make this more likely, not less. The train catches it at machine cost rather than at yours.

### 6.2 The run record view

The queue says which task needs you, and the view says why it ended there.
`saffron serve` renders batches, tasks, phases, attempts and gate results from
a view projection of the ledger (ADR 9). A gate result opens onto the failure
lines its gate reported, read from the ledger and capped at 200. A task page
reads its spec from the repo's mirror at the run's `base_sha`. It shows the
text only when that text hashes to the task's `spec_sha`. A task page totals its attempts per phase and for the whole task: the count,
turns, cost and wall time. A value an attempt lacks shows as unknown, never as
zero. Diffs stay on GitHub, and the page writes nothing.

---

## 7. Failure modes and countermeasures

| Failure | Why it happens | Countermeasure |
|---|---|---|
| **Gate gaming**: tests deleted/skipped, `type: ignore`, thresholds lowered | Hard gates make "green" the objective. Destroying the test is cheapest | `integrity` gate. Test-file diff shown separately in the PR |
| **Coverage theater**: tests that execute but do not assert | A blocking coverage gate rewards it | `coverage` advisory only. `revert` blocks, and a surviving probe is a blocker (ADR 3) |
| **Plausible-but-wrong**: passes everything, subtly incorrect | Gates only check what you thought to check | Adversarial critic, lenses meant to be disjoint (Appendix L measured an overlap). Disagreements surfaced first |
| **Human does the diagnosis** | Hand-written `touches` on a bug spec | DIAGNOSE phase + `SCOPE_REVIEW` ratification (§5.2) |
| **Dependencies never unblock** | `MERGED` unreachable within a batch | Dependency satisfied at `READY_FOR_REVIEW`. Stacked branches |
| **Runaway spend** | Repair loops are unbounded by nature | Per-attempt / task / batch ceilings, no-progress detection, wall clock |
| **Chasing pre-existing failures** | Base was already red | Baseline gate suite. Only new failures count |
| **Batch cancelled by one flaky test** | Abort-on-red policy | Abort only on infrastructure failure. A red base is a header line |
| **Parallel PRs that conflict** | Two agents edit the same files | Conflict-set scheduling + `scope` gate. Merge train for semantic overlap |
| **Scope creep** | Agents helpfully fix adjacent things | `touches` + `forbidden` + `scope` + `size` + "Out of scope" |
| **Credential exposure** | Agent reads `.env` or its own OAuth file | No real credentials in the cell. `CLAUDE_CONFIG_DIR` off `/work` |
| **Egress to something live** | Agent curls your broker | `--internal` network, no default route, hostname-allowlisting proxy |
| **Destroying your repo** | `git push --force` | Local bare mirror is the cell's only remote. Host does real pushes |
| **Flaky gates poisoning the loop** | Thread oversubscription under concurrency | The cell sees only the CPUs it has (`cpuset` under a shared VM, vCPU count under a per-cell VM). `policy.thread_env` caps apply too. K=3, plus baseline comparison (§5.1) |
| **Disk exhaustion** | Killed cells leak volumes and worktrees | `ORPHANED` state + `saffron gc` at every batch start |
| **Saffron breaks Saffron** | Self-hosting | Dependency-free SQLite ledger. Self-tasks are `risk: elevated`, put `saffron/` in `forbidden`, and never auto-enter the train |
| **Premature generality** | Two Python repos look like proof of language independence and are not | Keep the contract (it is cheap, and it is a boundary, not an abstraction layer). Refuse new abstraction until a repo of a different kind forces it (§9) |
| **Language knowledge leaks into core** | One `if lang == …` is always easier than a contract change | Core never runs a tool. Most core gates read the diff, and `census` and `criteria` read other gates' results. `revert` and `witness` invoke the repo's declared `tests` gate through the contract. Any other core gate that wants to *run* something belongs on the repo side (§2.1) |
| **One repo starves the others** | Priority ordering across a shared pool | Round-robin across repos in the scheduler. Per-repo lines in the batch header |
| **A broken `policy.yaml` costs the whole night** | Preflight treated as fatal | Per-repo preflight. A failing repo is skipped and surfaces at the top of the queue |
| **Gate `error` mistaken for `fail`** | Crashed toolchain looks like a red test | `error` is a distinct contract status. It aborts the attempt and never counts against the task |
| **Timeout discards committed work** | Process did not exit ⇒ attempt treated as failed | Doneness measured from git after any bound fires. Never auto-clean on failure (§4.3) |
| **Agent rewrites a validated control artifact** | `plan.json` lives in the writable worktree | Host extracts and hashes it at validation. It is never re-read from `/work` (§5.3) |
| **Hallucinated critic findings** | Nothing checks the finding points at a real changed line | Findings reconciled against diff hunks. Unanchorable ones dropped and counted (§5.5) |
| **Spec text breaks or hijacks prompt assembly** | Markdown containing template syntax | Spec body is a substituted value, never scanned as a template (§5.3) |
| **Silent branch clobber** | Two writers on one branch | `--force-with-lease` pinned to the checked-out SHA. One writer per branch (§5.7) |
| **Money spent to learn something free** | Refusable conditions discovered inside the cell | Refusal gate before any container starts (§4.2) |
| **A proxy that started but reaches nothing** | Every layer reports success. The first real use of the network is the agent's, inside a paid attempt | Egress asserted through the proxy, before the cell is built (§5.1.1) |
| **Ontology is a re-encoding of the schema** | Direct mapping passes every syntactic check and delivers nothing | Dead-term test. Terms must earn alignment, qualification, or an unstatable axiom (§4.6) |
| **Derived graph drifts from the ledger** | Two stores, one truth | Projection is one-way and disposable: rebuild it from the ledger, never reconcile into it |
| **False new failures from line drift** | Baseline keyed on a coordinate the diff moves | Failure identity is `(gate, file, code)`, and `line` is display-only (§5.4) |
| **No-progress detection never fires** | Byte comparison over a line-shifting failure set | Same identity as baseline subtraction, so the comparison is stable (§5.4) |
| **Blast-radius findings all dropped** | Anchoring admits only lines inside a hunk | Second anchor: a line naming an identifier the diff changed (§5.5) |
| **REBUT reds a gate and hangs** | No edge out of REBUTTING except success | A red re-run is `EXHAUSTED`, with the rebuttal kept to read (§5.6) |
| **Volumes reclaimed a night late** | `ORPHANED` inferred from a 24h-stale timestamp | Supervisor stamps `ORPHANED` at death. The 12h gc delay runs from then and lands inside the next preflight (§4.5) |
| **Cells with unequal cores** | vCPU threads prefer P-cores but spill to E-cores under contention | **Not preventable on macOS**: no runtime pins physical cores. Record per-gate wall clock. Treat cross-cell variance at equal K as a machine signal, not task difficulty (§5.1, Appendix G) |
| **Silent batch no-op** | Cell runtime down, Mac asleep, auth expired | `launchd` + preflight that fails loudly into the queue |
| **Batch overshoots its budget by up to K×** | Budget gate compares against spend, which lags scheduling | Reserve the task budget at schedule, release the remainder at terminal state (§4.2) |
| **Every re-queued task is refused** | Gate 0 sees the task's own open PR | Refusal keyed on another task's PR, not on the spec (§4.2) |
| **Ratified tasks fail `scope` on their first commit** | The writeback edits a spec path the proposer never named | The spec's own path joins the ratified `touches` (§5.2) |
| **Two bug tasks collide inside one file** | `touches` is empty when a bug is first scheduled | Gates 0 and 2 re-run at ratification against the ratified set (§4.2) |
| **Baseline subtraction has nothing to subtract from** | `gate_results` stored status, not `failures[]` | `failures` table keyed `(gate, file, code)`. Baseline rows hang off `run_id` (§4.1) |
| **`spec_sha` invalidation never fires** | Nothing re-reads the repo after preflight pins `base_sha` | Mirror refetch and sha comparison at each task's scheduling (§4.1) |
| **Spend outside the supervisor's accounting** | The cell holds a live API key by necessity | Separate factory key, provider-side monthly cap. That cap is the one ceiling not dependent on the cell (§5.1) |
| **Unattended agent hangs on a permission prompt** | Auto-accepting edits does not cover shell commands | A permission mode that denies rather than asks. Prompts are a hang, not a fallback (§5.3) |
| **A crashed attempt records $0** | The runtime zeroes cost fields on session crash | `terminal_reason` stored. Supervisor falls back to the last good figure before the crash. A session that ends before its `result` event is charged the larger of that figure and a floor priced from usage (§4.1) |
| **Repair loop pays full input price every attempt** | 5-minute cache TTL is shorter than a gate suite | One-hour cache TTL set on the cell (§7.1) |
| **A critic lens silently does not run** | Lenses spawned as subagents are invoked at the model's discretion | Each lens is a separate host-invoked session (§5.5) |
| **An estimate hardens into a billing fact** | Runtime-reported cost is a local approximation | `_est` suffix on every stored figure. Reconcile against real billing (§4.1) |
| **Host services reachable from an isolated cell** | An `--internal` network still routes to the host gateway: **confirmed by spike**, at the gateway *and* at the LAN address | Bind host services to `127.0.0.1`, never `0.0.0.0`. A preflight probe verifies this over the host's *enumerated* non-loopback listeners, because N1 rests on it. A named process can be tolerated per invocation. The tolerated set is empty by default and matched by name, not port. Each tolerated process is reported on every run, because an exception that goes quiet is this row's hazard again (Appendix G) |
| **A cell gets more CPU than it was allocated** | The runtime allocates `--cpus + 1` vCPUs | Request `n − 1` and assert the result. Re-measure the offset on every runtime upgrade (§5.1, Appendix G) |
| **The cell cannot resolve its own proxy** | Internal networks have no DNS | Pin the network subnet and address the proxy by IP (Appendix G) |
| **A runtime flag silently means something else** | Container flags are interpreted inside a VM on macOS | State the requirement, not the flag. Verify each control on the runtime in use (Appendix G) |
| **A gate that never ran reports `pass`** | An absent tool and a clean repo emit identical JSON | `tool`, obtained by executing the tool. Non-zero exit with empty `failures[]` is `error` (§5.4, Appendix H) |
| **Every control reports green and none is connected** | The controls and the cell are wired in different modules, and no test crosses the seam | `network`/`env` required where a cell is created. The isolation test starts a cell the production way and probes from inside it (§5.1, Appendix I) |
| **An image contains a tool it cannot run** | `which` prints a path for a console script whose shebang is stale | The image build asserts by *running* the toolchain, never by locating it (Appendix I) |
| **Core demands a language of every target repo** | A core probe or check executes something only one ecosystem has | Core probes run in the base image core owns, never in a repo's cell image (§2.1, Appendix I) |
| **A tool-output parser silently stops matching** | Gates regex an unversioned CLI string that a version bump rewords | Same two guards: the exit code disagrees with the empty parse, and `tool` records the bump (§5.4) |
| **A crashed test worker reads as a code failure** | A lost worker's `code` field looks like an assertion failure's | Partial results are not results: the gate returns `error` for the whole run, charged to nobody (§5.4) |
| **New failures cancelled by a pre-existing one** | Normalization collapses the digits that tell colliding failures apart | Baseline subtraction is a multiset operation: one baseline failure cancels one head failure (§5.4). A `witness` survivor at base is not subtracted (§5.4.1) |
| **A replayed PR drags `main` into its own diff** | `M^1` is `main` at merge time, not the branch point. | Base is the merge base of the two parents. A squash's sole parent already is one (Appendix H) |

### 7.1 Cost model

| Phase | Typical |
|---|---|
| Diagnose (bugs) | $0.30–1.00 |
| Implement (incl. plan) | $2–6 |
| Repair × 2 | $1–4 |
| Review × 4 lenses | $2–4 |
| Rebut | $0.50–1.50 |
| **Total** | **$5–15** |

**Extend the prompt-cache TTL, or the repair loop pays full price every attempt.** The default cache lifetime is five minutes. The repair loop resumes the same session *across a gate suite*. A suite against real fixture services is minutes. So on most attempts the cache is expired, and the entire accumulated context is re-billed as fresh input. The repair row above is the row this lands on, and it is the row that runs up to four times. The runtime exposes a one-hour TTL through an environment variable. Set it on the cell. It trades a higher cache-write rate for reads that survive a suite. It is the single cheapest cost lever in the system: one env var against the most-repeated phase.

Worth stating as a general shape, because it is invisible until you look for it: **a cache TTL has to outlive the slowest thing between two uses of the cache**. Here that thing is not a model call, it is a test suite. That is why the default was never going to fit.

Gate wall-clock is a real budget line, not only a token one: a full suite against a repo's fixture services is minutes, and the repair loop runs it up to 4× per task. Assume ~45–60 min per task at K=3, so ~25 task-slots in an 8-hour window, realistically 10–15 completed.

**Set the nightly budget before you set the queue depth.** A hard stop is the difference between a useful factory and a surprising invoice.

But size it against the queue you have. Three numbers in this document disagree about that queue: N4 wants 6–12 accepted PRs a *week*. The paragraph above sizes a night's *capacity* at 10–15 completed tasks. And §4.2 concedes the realistic queue is two or three deep, because spec-writing binds first (§9). **Capacity is not throughput, and the budget must be set from the queue**. Three tasks at $5–14 is a $45 night with headroom. `--budget 120` buys a queue depth you will not have for months, which makes it a ceiling that never fires. A ceiling that never fires is not a ceiling, it is a comment. Start at **$50**, raise it the first night the batch stops on budget rather than on an empty queue. That night is also the first real evidence about which of the three numbers was right.

Track cost per *accepted* PR, not per task. That is the number that tells you whether the critic layer pays for itself.

---

## 8. The flywheel

A factory producing the same quality in month six as month one is an expensive script runner. The loop:

**Every rejection becomes a rule**. When you reject or request changes, write one line of *why*. Append it to `.saffron/rejections.md` in the target repo, by hand. Then triage it into exactly one of three destinations:

1. **A new gate**, if it is mechanically checkable. "Don't use naive datetimes" is a lint rule, not a prompt. Best destination: strictly increasing quality, zero token cost, applies forever.
2. **A line in the repo's `CLAUDE.md`**, if it is judgment the agent could apply given context. Second best.
3. **A critic lens amendment**, if it is a defect class gates cannot catch. Most expensive. Use last.

**An entry is four things**: the one line of *why*, the bucket, where it landed, and the date and pull request it came from. A landing is one of three words, so a reread can count them. **Landed**: a gate's name, or a backlog item marked done. **Open**: with the item that tracks it, if one does. **Inert**: landed somewhere nothing reads. The landing is not decoration: a bucket with no outcome cannot tell a rejection closed by a gate from one still waiting, which is the whole of the promote-toward-1 claim. A rejection that names a mechanism which does not exist becomes a spec rather than a rule. It carries **No bucket**. *Exactly one of three* is the rule, and the exceptions are marked rather than forced into a bucket that does not fit.

**A line written after the fact says so**. An entry reconstructed from history rather than written at rejection time is marked as such. The mark sits on the entry, or under one dated header covering every entry before that date. A record must say which of its lines were written at the time. Otherwise it has the same defect as an estimate stored in a column named for a measurement (§4.1). Each monthly reread appends its dated reading at the foot of the file, and a reading corrected later says when.

Reread the file monthly, not weekly. At 6–12 PRs a week you get 2–6 rejections. Week-over-week accept rate on n≈8 swings ±20 points from two tasks and means nothing. This is a markdown file and a monthly habit, not a module with a taxonomy and a dashboard.

**Promote toward bucket 1**. A rule's whole life is meant to be a migration from lens (3) to `CLAUDE.md` (2) to gate (1). Each step is cheaper, more reliable, and more permanent than the last. Say "promote to bucket 1", never "up" or "down": the buckets are printed 1, 2, 3 but ordered cheapest-first. Directional words therefore point opposite ways, depending on whether you mean the page or the cost.

Two heuristics that need no code:

- If most rejections keep landing in bucket 3, your gates are too weak.
- If `CLAUDE.md` exceeds ~200 lines, audit it. The number is a measurement and not a diagnosis. Claude Code's memory docs give the same figure for a different reason, context cost and adherence. This file is also pasted whole into five prompt templates a task (Appendix S, principle 60). Cut in this order: what the tree already states, then what a gate could hold, then what one phase alone needs. Each cut stays inside the `prose` gate's 25-word sentence limit. A join that saves a line can add a hit, and a split that clears one adds a line (Appendix R, item 163). What is left is the pitfalls and the rationale, which is the whole purpose of the file. (The vocabulary in `CONTEXT.md` is exempt and does not count against this. It is definitional rather than behavioural, and §5.3 filters it per phase where this file is sent whole. Rules of conduct belong in `CLAUDE.md`, rules of naming in `CONTEXT.md`.)

**On mechanizing the triage.** Three of `SA-0001`'s five queries are the same questions this section asks you to answer by hand. One is which acceptance criteria failed on rejected tasks, and whether any gate or lens asserted on them. Another is blockers per critic lens, split by whether you agreed. The last is which gates were ever the sole failure, or never fired at all. That is not a licence to build a dashboard. At 6–12 PRs a week the statistics are still noise. Rev 2 cut `learn.py` for exactly that reason, and **the cut stands**. The queries are worth having as evidence you can pull up *while* rereading the markdown file, not as a replacement for reading it. And if the RATIONALE concludes they are answerable in SQL, answer them in SQL. Either way: keep the monthly habit and the hand-written line.

---

## 9. Build order

Three rules govern this section. **"Unattended" is the last property you turn on, not the first.** And: **build for the repo in front of you, but put the seam where it will be needed.**

And a third, which rev 7 earned the hard way: **the document is not the cheapest defect-finder available**. Appendix E's principle is true: a derived artifact written with enough precision finds defects in what it derives from. That principle is why this document is as good as it is. But v0 costs one evening and $0. The two most expensive defects rev 7 fixed were line-keyed baseline subtraction (§5.4) and hunk-only finding anchoring (§5.5). A single replayed PR surfaces both in an hour, and no amount of rereading surfaces either at all. Six revisions is enough. **The next artifact written against this document must be v0.**

The second needs stating carefully, because repo-agnostic is exactly the kind of goal that produces a beautiful abstraction serving one caller. The resolution: the *contract* (§5.4) is written now, because a contract is cheap and is a boundary rather than a layer. And retrofitting one after core grows language knowledge is painful. But **no second implementation of anything gets built until a repo needs it.** Saffron ships one base image until a repo needs a second. No plugin registry, no capability negotiation, no adapter interface with a single implementer.

The honest state of the claim: repos one and two are both Python, so the language seam will be designed long before it is exercised. **Repo three is the test**, and it is chosen for being *unlike* the others rather than for being useful. A small TypeScript or Rust project, onboarded in an afternoon, tells you whether §2.1 holds. If it touches Saffron's source, the boundary failed. You found out for the price of a weekend, rather than after building a plugin system on top of the mistake.

### v0 — the harness, agent-free (one evening, $0 in tokens)

No agent at all. Take three already-merged PRs from a real repo, write specs for them retroactively, and build: spec parse → **gate contract runner** → PR body → index page. The gate runner is written against the JSON contract from the first line. It is the one piece where doing it generically costs nothing extra. Here, "shell out and parse JSON" is simpler than "shell out and parse ruff."

Why this and not "one agent fixes one bug": that version proves an agent can edit a repo and run pytest, which you already know from using Claude Code interactively. It defers everything unproven. Does the gate runner's structured-result contract survive real tool output? Does the gate set catch what you care about? Does the artifact save you review time? And it runs unattended with your `.env`, your real Postgres, your real `origin`, and open network, which is the highest-risk configuration in the whole design.

Success criterion: replay a merged PR, and the gate table plus PR body tell you something you would otherwise have to read the diff to learn.

**Shipped 2026-08-19, against `thermal-edge` PRs #172, #169 and #165. Criterion met. Four contract defects returned. Appendix H.**

### v0.5 — one cell, attended (a weekend)

Containerized cell with proxy egress, fixture-service image layer, volume worktree, no credentials. One implement session, plan checkpoint, gate loop, no critic. You watch it run.

**The cell runtime is already chosen**: the spike ran ahead of v0.5 and returned `apple/container` on all four assertions (Appendix G, `spikes/cell-runtime.sh`). It cost half an hour and settled a question eight revisions left open. That is the argument for running it early rather than at the start of the weekend it belongs to.

Success criterion: an agent fixes one real bug inside the cell, and the cell demonstrably cannot reach your DB, your keys, or your remote.

**Built 2026-08-20, second half outstanding.** The harness is complete and reviewed. It covers the cell runtime seam, base and cell images, proxy, host-binding probe and volume worktree. It also covers the `tool` field and `error` rules, the executor seam, and Saffron's own `.saffron/` onboarding. Per-phase vocabulary injection, the plan checkpoint, and the session options are in it too. The **cell half of the criterion is met and measured**: a cell reaches `api.anthropic.com` through the proxy and nothing else, including by raw TCP to a bare IP. That raw TCP result proves the containment is the network rather than an environment variable an agent could unset. The **agent half is not**: `run_one_cell` stops at a marked seam and returns `NOT_IMPLEMENTED`. It does so because the shape of that loop depends on what the message stream yields. Writing it blind produces a step that reads as complete and is fiction. Appendix I is what building it found.

### v1 — the factory (2–3 weekends)

- DIAGNOSE + `SCOPE_REVIEW`.
- Full gate set including `scope`, `integrity`, `revert`, `secrets`, `no-network`, `size`.
- Repair loop with baseline comparison and no-progress detection.
- Adversarial review, 4 lenses (§5.5.1, ADR 8), and rebuttal.
- Scheduler: refusal gate, budget gate, ordering by priority then FIFO. **Not** conflict sets, round-robin or stacking (§4.2): with one repo and a shallow queue all three are dead code, and `depends_on` waits with them.
- Real PRs + index page.
- **One repo: Saffron itself**. No `--repos` flag yet, no round-robin. But the `repos` table and the `.saffron/` layout exist from the start, so that adding the second is data rather than code.

Self-hosting from day one is not the bold choice it sounds like, provided the first tasks put `saffron/` in `forbidden`. **`SA-0001` (the factory ontology) is close to an ideal first task**: `forbidden` covers `saffron/`, `pyproject.toml` and `DESIGN.md`. So the factory structurally cannot modify its own orchestrator or its own design while building it. Validation is fixture-based and fully offline, so it runs in a no-route cell. And a wrong answer costs a weekend of Turtle rather than a broken pipeline. Run it *through* the pipeline rather than by hand.

Success criterion: a full night runs while you sleep, and you merge at least half of what it produces before the coffee's cold.

### v2 — the second repo, and sharpening

- **`thermal-edge` onboarded**, and the onboarding is the point: write `.saffron/policy.yaml`, `.saffron/gates/*`, `.saffron/Dockerfile`, and `elevate_on`. **Time it**. If it takes more than an afternoon, N8 is not being met and the contract is wrong somewhere. That measurement is worth more than the repo.
- Multi-repo batching: `--repos`, `--all`, round-robin, per-repo preflight, per-run baselines, repo column in the queue.
- Conflict sets: two repos and a deeper queue are the condition §4.2 defers them to, and by v2 that condition holds. `depends_on` and stacked branches came early instead, in v0.5: the dependency gate refused the states stacking exists for. A refusal whose text names machinery that does not exist is worse than either the feature or its absence.
- Repo-declared conditional gates against domain surfaces. This is where a repo's real leverage shows up (§5.4).
- Risk tiering (the third lens shipped ahead of it and ungated, §5.5.1).
- Merge train with re-verification.
- Rejection log habit (§8).

Success criterion: a batch spans two repos, and the diff to Saffron's source required to onboard the second one is **empty**.

### v2.5 — the emitter, conditional

Only if `ontology/RATIONALE.md` says the queries are worth reading: ledger → RDF projection, pyoxigraph store, materialization at batch end, SHACL validation of the projection.

It says otherwise (rev 18). `ontology/queries/` therefore stays where it is, as worked examples that `tests/ontology/` runs. Moving them under `docs/` would cost the only thing keeping them honest. The vocabulary stays as documentation with two readers the queries are not: the `shacl` gate and the `CONTEXT.md` cross-check. Appendix O's spike is one of two things that reopen an emitter. The other is the RATIONALE's own clause, and rev 24 is where it fires: N5's query runs over the merged history rather than over fixtures, and Appendix T carries the decision rule. **The analytical question is a completed project, not an abandoned one**: you will have bought a precise answer to "is the relational model costing me anything?" for the price of a weekend. A weekend is the cheapest that answer is ever available.

### v3 — the generality test, then only if v2 is earning its keep

- **A deliberately dissimilar third repo**: TypeScript, Rust, Go. It is small, chosen for being unlike the first two. This is the only real evidence that §2.1's boundary holds. Budget an afternoon. If it takes a weekend, spend the rest of that weekend fixing the contract rather than the repo.
- Decomposition agent: coarse goal → spec DAG (you approve specs, not code).
- Remote runners, if throughput binds. It probably will not bind before spec-writing does.
  ADR 10 moves the whole control plane onto one host VM. A remote runner here still means cells spread across several hosts.

**Do not build v3 first.** The gravitational pull of this project is toward the planner, because it is the interesting part. It also has the worst cost-to-value ratio until the verification layer beneath it is trustworthy. A factory that reliably executes good specs is worth a great deal. A factory that generates mediocre specs and executes them unreliably is worth *less than nothing*, because it consumes review attention.

---

## 10. Repository layout

```
~/Code/saffron/
  pyproject.toml
  DESIGN.md              # what the system does
  docs/appendices/       # the revision appendices, one record each (Appendix U)
  docs/adr/              # one decision per file, as it stands today (ADR 1)
  CONTEXT.md             # what the words mean — injected per phase (§5.3)
  saffron/
    cli.py                 # batch, run, queue, ratify, gc, fold, migrate
    ledger.py              # SQLite schema + DAO
    record/
      contract.py  refs.py  memory.py  routed.py  fold.py  migrate.py   # the append-only record of facts, the fold that rebuilds a ledger from it, and the migration that writes a ledger's tasks into it (item 170)
    intake.py              # spec discovery, parse, validate (Pydantic)
    scheduler.py           # dep DAG, stacking, conflict sets, budget
    supervisor.py          # per-task lifecycle
    gc.py                  # orphan reconciliation
    cell/
      runtime.py  worktree.py  database.py  proxy.py   # runtime.py names no runtime; runtimes/<product>.py each name one (Appendix G)
      runtimes/
        __init__.py  apple.py  podman.py                # the Dialect contract, and one module per runtime
    phases/
      diagnose.py  implement.py  repair.py  review.py  package.py
    agents/
      prompts/             # system prompts, versioned — treat as source
      definitions.py       # per-lens model, effort, tools — host-invoked (§5.5)
      hooks.py             # audit tap + path check (NOT a security control)
    gates/
      runner.py            # host-invoked; shells out, parses the JSON contract
      contract.py          # the gate result schema — the whole repo-agnostic surface
      core/                # scope, size, secrets, integrity — diff-only, no repo code run
    repos/
      registry.py          # repo table, mirrors, enable/disable
      policy.py            # .saffron/policy.yaml parse + validate
      image.py             # build .saffron/Dockerfile FROM a base, cache by sha
    report/
      index.py  pr_body.py  templates/
  images/                  # not docker/ — the runtime is not the format (principle 32)
    cell-base.python.Dockerfile    # agent runtime + git. Nothing else, ever.
    cell-base.node.Dockerfile      # added only when a repo needs it
    proxy.Dockerfile
  spikes/
    cell-runtime.sh        # Appendix G's four assertions; delete once cell/runtime.py lands
  ontology/                # SA-0001, read by saffron/projection.py and chain_walk.py for N5 (ADR 5)
    factory.ttl            # the vocabulary
    shapes/                # SHACL; every shape has a negative fixture it rejects
    queries/               # Q1–Q5, each with expected results + its SQL challenge
    vendor/                # prov-o.ttl, earl.ttl — committed by hand, never fetched
    RATIONALE.md           # ≤40 lines; the verdict on whether to build the emitter
  tests/
  .saffron/                # Saffron is itself a target repo — same shape as any other
    specs/  policy.yaml  gates/  Dockerfile
```

**Note what is absent: no `languages/`, no `adapters/`, no `plugins/`.** If a directory like that ever appears, §2.1 was abandoned. The only language-shaped artifacts in the whole tree are the base Dockerfiles, which install a runtime and nothing else.

And the other half of the layout (the part that lives in every target repo, and the entirety of what onboarding means):

```
<any-repo>/
  .saffron/
    policy.yaml            # gate roles + blocking levels, elevate_on, protected,
                           #   integrity patterns, thread_env
    gates/
      lint  types  tests  no-network  coverage   # executables → gate JSON (§5.4)
      shacl  migration                            # repo-defined
    Dockerfile             # FROM saffron/cell-base:<runtime>; toolchain, services,
                           #   migrations and seed data baked at build time
    specs/                 # the queue
  CLAUDE.md                # standing agent instructions — the learning surface (§8)
```

`agents/prompts/` is a directory of versioned files, not string literals in Python. Prompts are the most-edited artifact in a system like this. You will want to diff them, blame them, and correlate a quality regression with a prompt change. Treat them as source.

---

## 11. Trade-offs, stated explicitly

| Decision | Chosen | Rejected | Cost of the choice |
|---|---|---|---|
| Repo knowledge | Entirely in the repo's `.saffron/` | Adapters/plugins in Saffron | Every repo writes ~20 lines of shell per gate. Core never learns a toolchain |
| Gate interface | Executable → one JSON object | Core parses tool output | Repos do their own translation. The orchestrator has zero parsers |
| Services (DB, cache) | Baked into the repo's `.saffron/Dockerfile` | `services:` in policy, core runs Compose | Repo owner writes a Dockerfile. Core stays out of service lifecycle |
| Batch scope | One pool, one budget, all repos | Per-repo batches | Repos contend for the same 3 cells, but visibly, with round-robin, rather than by accident |
| Cross-repo deps | Not supported | Coordinated merge trains | Two specs and a manual sequence. No version of the alternative is simple |
| Runtime | Local Mac, containerized. ADR 10 adds a Linux host VM per operator | Cloud CI | K=3 ceiling. Mac must be awake. You own the container plumbing |
| Cell runtime | **`apple/container`**: VM per cell, decided by spike (Appendix G). ADR 10 adds podman on a Linux host VM, under §5.1's weaker argument | Shared VM (Docker Desktop/Colima), or deciding by taste | No `no-new-privileges` or seccomp, a young runtime, and a measured `--cpus` offset to carry. It buys a private kernel per cell and no shared memory allocation |
| Orchestration | Agent SDK + custom Python | Claude Code headless + shell | Weeks of harness code you own forever, bought back in host-side gate enforcement and structured state |
| Task queue | Spec files in target repo | GitHub issues | You write markdown instead of clicking. No notifications |
| Review UI | GitHub PRs + a thin index | Custom dossier viewer | Index is dumb. You are in a browser tab, not a local page |
| Scope control | Agent proposes, human ratifies (bugs) | Human declares upfront | One extra round trip per bug spec. It avoids inverting who does the diagnosis |
| Dependencies | Satisfied at `READY_FOR_REVIEW`, stacked | At `MERGED` | A rejected parent wastes its children. It avoids one-task-per-night |
| Test quality | `revert`, `witness` and host-run probes (ADR 3) | A mutation tool over the diff | Nothing sweeps the diff, and a probe covers only the edit someone names. A constant mutant covers only a constant a witness names |
| Coverage | Advisory | Blocking | Weaker guarantee. It avoids rewarding assertion-free tests |
| Egress | Allowlisting proxy | iptables in cell | Extra container. It works with `--cap-drop ALL` and CDN endpoints |
| Isolation | Container + volume + repo fixture services | Worktree only | Real build/teardown complexity. It is the only thing that makes "unattended" defensible |
| State | SQLite + plain batch tree | Postgres + content-addressed store | No dedupe. It recovers when everything else is broken |
| Factory analytics | Derived one-way RDF projection, provisional (§4.6) | Authoritative graph store, or nothing at all | A vocabulary to maintain and a sync step. The verdict can be that it is not worth emitting, which counts as a result |
| Conflicts | Prevent by scheduling | Resolve by rebase | Lower parallelism. No "two green PRs that break each other" |
| Merge | Human, always | Auto-merge on green | You remain the throughput ceiling, and correctly so at this scale |

**What I would revisit as it grows:**

- **K = 3 and the single machine.** The first real ceiling, and multi-repo brings it closer: three repos with healthy queues will saturate three cells long before one repo would. Revisit when a batch consistently fails to drain, not when it feels slow.
- **The gate contract's shape.** It survives contact with two Python repos trivially. The interesting questions arrive with repo three: does `failures[]` with `file`/`line`/`code` fit a compiler that reports spans rather than lines, or a test runner that reports suites rather than files? Expect one field to be wrong. Change it then, with a real second opinion in hand, rather than speculatively widening it now.
- **Refusing agent conflict resolution.** §5.7 sends every rebase conflict to `MERGE_FAILED`. Prior art (Appendix D) runs a better-shaped version: the host attempts `git merge` itself and only invokes an agent on genuine conflict. It then verifies the result deterministically (`git diff --diff-filter=U` empty, HEAD moved) before allowing a push. The agent is explicitly told *"do not invent new behaviour; reconciliation is not feature work"*. The instruction goes on: *"if a sensible resolution requires logic that was on neither side, flag uncertainty rather than be creative"*. Their version is weakly verified because they have no gates. **Saffron's would be gate-verified**, which is a materially different risk profile: a resolved conflict runs the full suite before it reaches you. Revisit once `MERGE_FAILED` volume is annoying enough to measure. The deterministic-first / LLM-as-fallback shape is the right one, and it stays off until the gates earn trust.
- **`scope` having one severity for every kind of escape.** v0 put several escapes into one `out-of-scope` bucket at identical weight (Appendix H). The escapes were a new file the spec's own acceptance criteria required, three docs files, an adjacent source file and a dbt test. Not fixed, because §5.2 removes for bugs the case that produced it: `touches` hand-written before anyone saw the diff. In the real pipeline DIAGNOSE proposes and you ratify. If ratified `touches` still produces mixed-weight escapes once bugs run for real, that is the evidence to act on.
- **Per-repo budgets.** Deliberately not built: you have no data to tune them with. Once you have three months of cost-per-accepted-PR *by repo*, a repo that reliably costs triple is an argument for its own ceiling.
- **`revert` vs. mutation testing.** **Measured 2026-08-25 (#33): wall-clock is not what binds**. `mutmut` 3 does not rerun the test suite per mutant: 74s on the file, 274s on the module, both inside §7.1's window. So a cost reason holds for `cosmic-ray` and not for `mutmut`. What binds now is that `mutmut` cannot scope below a function and cannot run over a test suite that gates its own tree. `cosmic-ray` scopes to a diff but lacks the string-literal operator the one real defect needed. Reach for `mutmut` if either constraint lifts, not `cosmic-ray`. This is not a recommendation to adopt it (#33 chose a prompted lens), only a correction to the stated reason. `docs/evidence/2026-08-25-mutation-testing-vs-a-lens.md`.
- **Conflict-set scheduling.** Limiting once you have many small tasks in one hot module. The principled upgrade is function-level conflict sets, which is a lot of work. The cheap alternative is batching hot-module specs into one task.
- **`SCOPE_REVIEW` as a human step.** Ratification can become rubber-stamping, where you approve 95% of proposed scopes without edits. If it does, auto-ratify when the proposal stays inside `envelope` and only surface the exceptions.
- **Human-in-the-loop merge.** Keep it. But the *shape* of your review is meant to shrink as gates absorb your rejection reasons. If in six months you are still reading full diffs line by line, the flywheel is not turning. That is the thing to fix, not the merge click.
- **The `gate_results` / `findings` split.** EARL models both as one assertion shape (§4.6). If the RATIONALE confirms that is not an accident of vocabulary, unify them in SQL too. The PR body already renders them as one table.
- **The critic layer's ROI.** Track how many blockers it raises that you agree with. If that trends toward zero, gates absorbed its job and you can cut a lens and its cost. That would be a success, not a regression. (This is `SA-0001`'s Q2, and it is the query most likely to justify the whole projection. It is a three-way join across findings, decisions and lens identity that is unpleasant in SQL.)

---

## Appendices — an index

The appendices are ordered by *when* a thing was learned, which is the wrong order
for finding one. This is the other index. It is generated from the appendix records,
and its questions are navigation, not authority: where one disagrees with its
appendix, the appendix is right.

| App. | Rev | The question it settles | Principles |
|---|---|---|---|
| **A** | 2 | Nine adversarial-review findings on rev 1 — DIAGNOSE proposes `touches`, `coverage` goes advisory, no vote over disjoint lenses | 1–9 |
| **B** | 3 | Is a factory ontology worth building? (`SA-0001`, §4.6) | 10–11 |
| **C** | 4 | What makes Saffron language-blind: the gate contract, and the core/repo boundary it draws (§2.1, §5.4) | 12–14 |
| **D** | 5 | What prior art does better — and the negative finding, that good process hygiene converges on near-zero verification | 15–24 |
| **E** | 6 | Three defects `CONTEXT.md` found in this document by being written against it | 25–26 |
| **F** | 7 | Nine more from an end-to-end read-through, including `coverage` blocking and advisory in the same document | 27–30 |
| **G** | 8, 10 | The cell runtime. "Docker" was never a decision — rev 8 names the candidates, rev 10 chooses by spike | 31–33 |
| **H** | 9 | What v0 found, being the first revision that ran: three merged pull requests replayed agent-free | 34–37 |
| **I** | 11 | What building v0.5 found — including a cell whose every mechanism reported success against a different container | 38–41 |
| **J** | 12 | What the first live runs found — four agent sessions in real cells, $2.47 | 42–44 |
| **K** | 13 | The factory produced plausible, verified, broken code: three tasks green, one reviewed, verdict *do not merge* | 45–49 |
| **L** | 14 | The critic built, and measured against a known-bad diff rather than argued for | 50–51 |
| **M** | 15 | What *running* the rejected gate found, beyond what reading it found — three corrections in twenty minutes | 52 |
| **N** | 16 | What tree a task is about, and who may write the thing that judges it (backlog items 11 and 12) | 53–55 |
| **O** | 18, 19 | Is there an *operational* case for the ontology, beyond the analytical one `RATIONALE.md` closed? Rev 19 ran the spike and closed it — *The result* | 56 |
| **P** | 20 | Should the appendices have been ADRs? No — and the phrase that kept the question alive was a summary of two verdicts that nobody decided | 57 |
| **Q** | 21 | Where the verdict of record is computed: outside the container the implementer had root in, on the tree the exported patch describes | 58 |
| **R** | 22 | How a style rule holds prose that already breaks it: it limits growth, and it skips no file | 59 |
| **S** | 23 | A budget that names one remedy: over ~200 lines the cut is ordered, and the file a cell reads whole is the one it binds | 60 |
| **T** | 24 | The emitter reopened on the RATIONALE's own clause: N5's query ran only against fixtures, so no merged change was ever its subject | 61 |
| **U** | 25 | Can the appendices leave `DESIGN.md`? Yes, because a refusal reaches only as far as its reason, and the reason against ADRs was a parallel tree | 62 |

**Two revisions have no appendix, and neither needs one.** Rev 1 is the document.
Rev 17 is in §4.2.1 and §6 with
`docs/evidence/2026-08-25-morning-queue-from-real-rows.md`. Two more only look
missing: rev 10 is inside Appendix G and rev 19 inside Appendix O, under *The
result*. That is why those two rows carry two revisions each. It is also why "one
appendix per revision" is the wrong reading. A revision that closes an earlier
revision's question lands in that question's appendix rather than opening its own.

The principles are one sequence across every appendix, allocated as a block when the
appendix is written. That is why an appendix is coarse and chronological rather than
one decision per file: per-decision documents written in parallel would each have to
claim numbers from the same sequence.

---

## Principles — an index

Every principle in one place, which the appendices cannot give you: each is stated
where it was found, and finding one means knowing which revision found it.

**This table is generated.** `uv run python -m ontology.render` rewrites it from the
appendix records in `docs/appendices/`. So a principle cannot be added to one and
missed by the other, and a hand edit here is discarded rather than kept.
`ontology/design_record.py` parses the records into `factory:Principle` and
`factory:RevisionAppendix`. The shapes hold what Markdown cannot say about itself.
`tests/ontology/test_design_record.py` holds contiguity, which SHACL has no form for.

The claim is the lead sentence. It is an index, not a substitute: a principle
compresses an appendix, and the appendix is where the case that found it lives.

| # | The claim | From |
|---|---|---|
| 1 | A gate that requires the human to already know the answer isn't a gate, it's a tax | A |
| 2 | A dependency edge that can only be satisfied by a human action outside the batch will never be satisfied inside it | A |
| 3 | A walking skeleton must contain the hard part | A |
| 4 | Controls inside the untrusted zone are not controls | A |
| 5 | Two safety mechanisms that make each other dead code mean you picked one without noticing | A |
| 6 | A blocking metric gate teaches the cheapest way to satisfy it | A |
| 7 | Resource limits that the runtime doesn't actually enforce produce flakiness you'll misattribute to the model | A |
| 8 | Detection without reclamation is not a countermeasure | A |
| 9 | A voting rule over disjoint voters never votes | A |
| 10 | A design artifact can succeed by concluding "don't build it." | B |
| 11 | Modelling pays before it ships | B |
| 12 | A boundary is cheap; an abstraction layer is not | C |
| 13 | When a check feels language-specific, separate the question from the vocabulary | C |
| 14 | Generality is a claim, and claims need tests | C |
| 15 | Treat agent output as claims; reconcile against a host-computed fact set | D |
| 16 | Bound liveness on more axes than you think, and never let a bound destroy work | D |
| 17 | Refuse before you spend | D |
| 18 | Structured output is a separate, tool-less turn | D |
| 19 | Retry idempotent infrastructure races; fail fast on everything that builds what the agent acts on | D |
| 20 | Control files in the workspace are agent-visible and agent-writable | D |
| 21 | `--force-with-lease` pinned to the checked-out SHA, and one writer per branch | D |
| 22 | Source determines processing | D |
| 23 | A living refusal record | D |
| 24 | A glossary with explicit *Avoid:* lists | D |
| 25 | A vocabulary is a test suite for a design, in the same way a spec is | E |
| 26 | Directional words need a fixed referent | E |
| 27 | An identity that includes a coordinate the change moves is not an identity | F |
| 28 | A reconciler tuned to one producer silently disables another | F |
| 29 | A rule with an unstated exception has been abandoned, not weakened | F |
| 30 | Fixing half a contradiction leaves a contradiction | F |
| 31 | A resource control means whatever the kernel reading it can see | G |
| 32 | A product name in a design is an unmade decision wearing a decision's clothes | G |
| 33 | A countermeasure written against an environment you have not run on is a hypothesis | G |
| 34 | A green result and an absent result are the same bytes | H |
| 35 | When identities can legitimately collide, subtraction has to count | H |
| 36 | Partial results are not results | H |
| 37 | Every harness that reports on something else needs the check it imposes | H |
| 38 | A control and its subject are wired somewhere, and the wiring is the control | I |
| 39 | Locating a tool proves a file exists; only running it proves a tool works | I |
| 40 | A reviewer scoped to one task cannot see the seam between two | I |
| 41 | A boundary leaks in both directions, and the second is harder to see | I |
| 42 | A pipeline that verifies work and then discards it has not finished; it has failed expensively | J |
| 43 | A configuration surface is an input, and every input from the workspace is a claim | J |
| 44 | The path that has never run is the one your estimate is about | J |
| 45 | A test written by the author of the code certifies agreement, not correctness | K |
| 46 | Over-built for the rare case, under-built for the common one | K |
| 47 | A proxy measure is gameable in exactly the direction the adversary wants | K |
| 48 | Gates verify what you thought to check; the critic exists for what you did not | K |
| 49 | A verification an agent can run itself is a verification it will have already passed | K |
| 50 | A critic and a reviewer fail differently, and that is the argument for having both | L |
| 51 | Two lenses reaching the same finding is a fact about the prompts, not about the finding | L |
| 52 | When a check keeps needing a better heuristic, the question is in the wrong coordinate system | M |
| 53 | A refusal that is loosened to make tests pass is a refusal that no longer exists | N |
| 54 | A control applied at one call site is not applied; it is applied at one call site | N |
| 55 | Where two outcomes deliberately share a state, that state cannot be the assertion | N |
| 56 | A negative result answers the question it tested, and no other | O |
| 57 | A summary of two decisions is a third decision, and nobody made it | P |
| 58 | A check that is redundant only if its subject was honest is not redundant | Q |
| 59 | A style rule limits growth, and never exempts a whole file | R |
| 60 | A threshold that names one cause is read as naming the only cause | S |
| 61 | A check that runs only on fixtures verifies the check, not the subject | T |
| 62 | A refusal reaches only as far as its reason | U |

---

## ADRs — an index

Every decision recorded as an ADR under `docs/adr/`, one per file. A revision
appendix records what a revision found, and an ADR records where one decision
stands today.

**This table is generated.** `uv run python -m ontology.render` rewrites it from
the ADR records, so a hand edit here is discarded.

| ADR | Title | Status | Principles |
|---|---|---|---|
| 1 | Decisions are recorded one per file as ADRs | accepted | 27, 29, 30, 40, 56, 57, 62 |
| 2 | Core invokes declared gates, never tools | accepted | 12, 13, 14, 29, 30, 34, 36, 39, 41, 52, 54, 57 |
| 3 | A test is judged by an edit chosen to break it, not by a mutation tool | accepted | 1, 4, 5, 6, 15, 17, 20, 28, 30, 34, 44, 45, 47, 48, 49, 52, 56, 57, 61 |
| 4 | The critic is host-invoked lenses, and any one blocker goes to REBUT | accepted | 4, 9, 15, 16, 17, 18, 27, 28, 29, 30, 34, 36, 42, 48, 50, 51, 55, 57, 58, 61 |
| 5 | The ontology describes the run record and never controls execution | accepted | 10, 11, 23, 24, 25, 29, 30, 34, 36, 56, 57, 61, 62 |
| 6 | Work larger than one cell is a composite spec, reviewed once at the joins | accepted | 2, 4, 12, 15, 17, 25, 26, 28, 29, 34, 38, 40, 45, 48, 49, 50 |
| 7 | A stack batch runs the spec DAG into one stack and writes its own follow-ups | accepted | 2, 4, 6, 15, 16, 17, 21, 23, 26, 27, 28, 29, 30, 34, 36, 38, 40, 41, 44, 45, 47, 49, 50, 54, 62 |
| 8 | REVIEW reads each hunk against the standing instructions, in a fourth lens | accepted | 4, 6, 9, 15, 17, 18, 28, 29, 30, 34, 41, 43, 47, 50, 51, 61 |
| 9 | A read-only view renders the run record from the graph | accepted | 25, 61 |
| 10 | Saffron ships as an engine that each operator deploys | accepted | 4, 7, 12, 14, 21, 23, 25, 30, 31, 32, 33, 62 |
| 11 | An avoided phrase is either banned or confusable | accepted | 24, 28, 29, 30, 34, 36, 59 |
