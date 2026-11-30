---
name: run-saffron-spec-loop
description: Use when asked to run the Saffron spec loop over the queued specs, or to stack spec pull requests for review instead of merging them.
---

# Run the Saffron spec loop

One `saffron batch` runs every queued spec in a cell. Each pull request then
gets an independent review and review commits, and the stack goes to the
operator. **Nothing is merged.** You are the operator's delegate
(`CONTEXT.md`), so ask them once, before the first cell, which pushes are yours:
ordinary pushes to the loop's `saffron/SA-NNNN` branches, and force-pushes to
them with a lease. They also cover marking the stack's PRs ready (step 3), and
step 5's branch and PR. Every other branch, and every
gate-policy call, is asked separately, each time.

The driver is `.claude/skills/run-saffron-spec-loop/driver.py`, run with
`uv run` from the repo root (`--help` lists its commands). It starts no cell —
`saffron cell` takes a credential scoped to its own invocation — so you start
each cell and tell the driver what happened. Exit `0` means the command did
what it says, `1` everything else.

When a step's output surprises you, [GOTCHAS.md](GOTCHAS.md) is grouped by
step.

## 1. Snapshot the loop's order

```bash
uv run .claude/skills/run-saffron-spec-loop/driver.py snapshot
```

The live queue cannot drive this loop: `saffron queue` checks every spec
against a conflict set that includes open PRs, and this loop leaves every PR
open, so the queue empties after the first cell packages. `snapshot` writes the
loop's order once, to
`.saffron-loop/order.json` — parents before children, then priority, then id,
including a spec refused only for an unmet `depends_on` on a parent in the
order — and every later command reads that file.

`snapshot` and `next` each run `saffron reconcile` first and print what moved
on stderr. `saffron cell` does not reconcile, and without this it stacked two
children on a merged parent's stale branch (b-877e93).

An existing order is kept until `snapshot --force`, which rescans and keeps
every recorded outcome still true — a reviewable PR, a drop, an undecided cell.
A spec edited while its PR is open is held out of the new order and named. A
spec that became runnable since the last snapshot, such as a child whose parent
is now reviewable, is named and left out. `snapshot --force --add SA-NNNN`
takes it in, once the operator agrees (item b-afec7c).
`status` and `next` call an order **stale** when a spec file moved or changed or
a PR merged or closed, and `next` refuses a stale one. A spec queued since the
snapshot is not in it: `snapshot --force --add SA-NNNN` adds it.
`--add` with no id takes every new spec.

A new loop starts with `snapshot --new`. A drop is one loop's call, and
`--force` carries it into the next (item 172). `--new` refuses while the last
loop has a pull request open.

**Done when** `status` lists the specs you mean to run, reports nothing stale,
and the operator has seen `snapshot`'s table in your reply: each spec's title
and budget, the spec budgets' sum, and every spec it refused.

## 1b. Check each spec's ceilings

The loop runs no spec review of its own. A spec is reviewed when it is written,
by `create-saffron-spec`'s writer and reviewer chain, and a `--stack` batch
reviews each layer again before its cell. The operator removed the loop's
review on 2026-10-07, in spec loop run 31.

What stays is arithmetic. Run the ceilings check over every spec in the order:

```bash
uv run .claude/skills/run-saffron-spec-loop/driver.py check SA-NNNN
```

It exits 1 on a blocker. Two rules compare `max_turns` and `budget_usd` with
what `history` prints for cells of the same shape. The third prices
`estimated_lines` against the `size` ceiling of the spec's type, times the
overrun landed specs measured. A spec with `estimate_measured: true` takes
the overrun of landed measured specs instead, or 1.0 until three land. At or
above 80% of the ceiling it blocks at `elevated` and prints a concern at
`standard`. A blocker goes to the operator before the cell: raise the ceiling,
run the spec as written, split it, or drop it. A spec of a shape no past cell
matches prints `no past cells of this shape to compare against`, which is a
note rather than a pass. A `concern:` names a criterion whose mutant, read from
`refs/saffron/mutants`, edits a file outside `touches` and declares no `subject:`. `revert` sets that
witness aside, so ask the spec's author for a `subject:` (b-000d04).
A `blocker:` names a spec whose body or claim quotes its own mutant's `find`.
Seeding that mutant refuses the task, so revise the spec before the batch.
A `blocker:` also names a declared set member whose driver is missing or
wrong. A
`concern:` names a negative claim that declares no `positive_case` (b-c12d39).

A spec whose code reads `.saffron/specs/` gets one more question. Does it
need `done/`, where every merged spec lives? A projection that missed it kept
1 of 76 merged tasks (b-a8270f). If its subject is history and it declares
no `history`, raise that with the operator before its cell.

`check` also runs `cite` over each queued spec, at the branch its cell would
cut from. A spec written before its neighbours landed cites lines that moved
since, and the batch's own spec review would pay to find them (b-d31930).
Refresh what `cite` names in a spec PR before the batch. A child whose parent
has no branch yet prints a note, and is checked once the parent has one.

**Done when** every spec in the order has a `check` line and every blocker is
answered by the operator.

## 2. Run each spec

**A batch is the default.** The operator set this on 2026-10-07, in spec loop run 30.
Start `saffron batch --repo . --budget <total>` over the order, with the token
and listeners as in (a). `<total>` is the last figure `saffron queue --repo .
--stack` prints, which holds back the reserve and the writer's share. A
`--stack` batch below it is refused unless it is given `--partial`. Use `--stack --defer-end-review` unless a parent is an open pull
request outside the order (b-e0e1cf). Then call `mcp__cell-watch__watch` once with
`{}`. It follows each task in turn and never expires. Run `driver.py record`
for a task when its hand-over wake-up names the next spec, since PACKAGE is
then done. When the batch exits, `driver.py record --all` records every
pending spec a task ran for. Stop the watch once the batch
exits. Without the tool, fall back to the Monitor in (a). Review each pull request while the next cell runs, hold its fixes as
local commits, and restack the layers above once the batch drains.
`driver.py rebase --execute` moves each layer onto the one below, as step 4
says. Then push each layer and run `saffron finish <batch id> --repo .`
with the token as in (a). The batch's deferral line names the id. The finish
reads each branch at origin, so it grades only pushed commits. Run
`driver.py snapshot --force` after it. The snapshot takes in each follow-up the
batch ran, with its branch, its pull request and its parent (b-719346). Then
record each follow-up with `driver.py record`, and read
`~/.saffron/batches/v0/finish/<batch id>/findings.json` for step 5. The attended path below is the fallback, and taking it is the
operator's call.

`uv run .claude/skills/run-saffron-spec-loop/driver.py next` names the next
spec, or exits 1 saying why none is left.

**One cell at a time, reviewing while the next runs.** A cell's worktree is cut
from the remote, not the checkout, so PR N can be reviewed on its branch while
cell N+1 runs. A spec with `depends_on` has its worktree cut from its parent's
branch, so it starts after `reviewed` marks the parent's review ended: until then
`next` names it as waiting and hands back the next spec that can start. Within
a priority, the order puts the parent with most descendants first, so its
children have something to run beside its review. `next` holds back a child
whose parent has no reviewable branch — rate-limited, decided otherwise, or
dropped — because `saffron cell` would cut it from main, and names the child it
held back. Pulling `main` mid-loop is safe for the same reason. `status` says
whether the pull made the order stale.

### a. Start the cell in the background

```bash
sed -n 's/^export \(CLAUDE_CODE_OAUTH_TOKEN=\)/\1/p' ~/.secrets > <scratch>/cell.env   # once per loop
chmod 600 <scratch>/cell.env
PYTHONUNBUFFERED=1 SAFFRON_ALLOW_HOST_PROCESS=<listener> uv run --env-file <scratch>/cell.env \
  saffron cell .saffron/specs/SA-NNNN-*.md --repo . > /tmp/SA-NNNN.log 2>&1
```

`<listener>` is the process `docs/HOST-HARDENING.md` lets this host tolerate.
On a host that tolerates none, leave `SAFFRON_ALLOW_HOST_PROCESS=…` out
(GOTCHAS, Starting cells). Watch it with `mcp__cell-watch__watch` and
`{ "spec": "SA-NNNN" }`. Its description lists the milestones that wake this
session. Its outcome wake-up comes before PACKAGE, so record on the exit
notice (b). Call it with `{ "stop": true }` once (b) records the cell.

If that tool is not in your list, watch with a Monitor:

```bash
tail -F /tmp/SA-NNNN.log | grep -E --line-buffered "$(uv run .claude/skills/run-saffron-spec-loop/driver.py pattern)"
```

`pattern` prints the phase lines plus every terminal state in the ontology's
closed set, anchored where the CLI prints one. It also matches the CLI's
`saffron:` error line, which names what ended a cell that raised. A cell takes 30–60 minutes, and a
Monitor expires after 30. Re-arm it with `tail -n 0 -F` so it doesn't replay the
log. A silent Monitor ends nothing; only the process exit does (b).

The `baseline:` line names each gate's status on the cell's base. A `fail` there
is red on `main`: subtraction spares the cell, and also hides that failure from
every cell after it. Take it to the operator and keep it for step 5 (item 173).
`prose=fail` is the exception. That gate fails at base by design, because
subtraction counts its hits per file (`.saffron/policy.yaml`).

### b. Record it once the process exits

The background task's completion notice says the process exited; a terminal
state in the log does not, because PACKAGE runs after it.

```bash
uv run .claude/skills/run-saffron-spec-loop/driver.py record SA-NNNN   # SA-NNNN  READY_FOR_REVIEW  #228
```

It reads the ledger, never the transcript (§4.3), prints what the cell spent
against the spec's budget, and exits 0 only for `READY_FOR_REVIEW`. Stop the
watch now, since a Monitor's `tail -F` outlives the cell. A **decided** state — one in
`scheduler.DONE_STATES` — settles the spec for this loop, and only
`READY_FOR_REVIEW` joins the stack. A
state that decided nothing keeps the spec pending, and `next` moves past it.
Once the process has exited, an in-flight state is a **halt**: the cell stopped
at a ceiling and nothing decided the task. `record` says so, and a halt goes
to the operator (GOTCHAS, Recording). `record` also prints the lenses the
REVIEW ran. Put that line in the seats' `{KNOWN}` (step 2c).
When the branch's copy of the spec differs from the text the cell ran, `record`
names a file holding that text. Give it to the seats as `{SPEC}`.

Then save the cell's own REVIEW with `driver.py save-round SA-NNNN --kind cell`,
with no `--report` or `--commit`. Its round is saved under `cell/` beside the
other kinds, for its labels. A non-zero exit is noted and the loop carries on.

`drop SA-NNNN --why "…"` takes a spec out of the loop, and `undrop SA-NNNN`
puts it back.

### c. Review it

1. **The in-cell critic's findings** are in
   `~/.saffron/batches/v0/SA-NNNN/findings.json`: a list of lenses, each with
   `findings` carrying `severity`, `file`, `line` and `claim`, and an adequacy
   finding a `probe`, which is a `{file, find, replace}` object. A blocker a lens withdrew after REBUT is in
   `rebuttal.json` beside it, with the implementer's argument.
2. **Independent review:** two background `general-purpose` subagents per PR,
   the Spec seat and the Standards seat, prompted from
   [REVIEW-PROMPT.md](REVIEW-PROMPT.md). The Spec seat's criterion walk is what
   finds the defects — in stack #233 each of four reviews found a witness that
   survived an edit breaking its line, after three clean lenses.

   Save both seats' whole reports, verbatim, as one review round. The driver
   reads each report's findings block, so a summary cuts the claims its labels
   cover (spec loop run 13). A non-zero exit is noted and the loop carries on.

   ```bash
   uv run .claude/skills/run-saffron-spec-loop/driver.py save-round SA-NNNN --kind pr-review --report <spec seat> \
     --report <standards seat> --commit <PR head> --base <the PR's base branch>
   ```

   Pass `--base` every review round. It pins the merge base `round.json` records.
3. **Verify every finding yourself** before acting: read the line and re-run
   its probe with the driver:
   `driver.py probe <file> --find … --replace … --root <worktree> -- uv run pytest …`.
   It refuses a find that matches other than once, restores
   the file, and says when only errors killed the probe. A finding's claim to have been verified is part of what you are
   reviewing.
4. **A diff that gets past a gate goes to the operator** as a question — keep
   it, spell it plainly, or exempt it — and the gate's hole is kept for step 5
   whatever they answer. The rest of the review carries on meanwhile.
5. **A real finding outside the spec's `touches`** is kept for step 5 — unless
   the fix is incomplete without it, which is a question for the operator.
6. **Fix on the branch, check, commit, push:**

   ```bash
   make fmt
   make check > /tmp/check.log 2>&1; echo "make exit: $?"; tail -3 /tmp/check.log
   git add <files>
   git commit -m "review(SA-NNNN): <the defect, as a sentence>"
   git push -q origin HEAD
   uv run .claude/skills/run-saffron-spec-loop/driver.py size SA-NNNN
   uv run .claude/skills/run-saffron-spec-loop/driver.py stack             # dry run
   ```

   Read `driver.py status` before the push. A `hold any push to` warning names
   a layer that a running cell or batch builds on. Hold that push until the
   child's process exits (b-3a79a0).

   `size` measures what was pushed, so it runs after the push. A branch over
   its ceiling is usually yours to accept: note the overrun in the PR body and
   carry on. The operator set this on 2026-10-14, in spec loop run 39. Ask only when the
   overrun is large, or comes from scope rather than tests the review owed. The
   dry `stack` finds a conflict between neighbours while the branch is fresh. It
needs two reviewable PRs, so it errors after the first.

**Done when** each criterion has a file:line and a probe result, and each
finding is fixed, answered, or kept. Every witness the review added fails at
the spec's base with its imports inside the test. `size` reports the branch
within its ceiling, or the PR body notes the overrun. `make check` echoes
`make exit: 0`, and the commit is pushed. Then `driver.py reviewed SA-NNNN`
marks the review ended at the pushed head, and `next` can name its children.

## 3. Stack the pull requests

```bash
uv run .claude/skills/run-saffron-spec-loop/driver.py stack             # dry run
uv run .claude/skills/run-saffron-spec-loop/driver.py stack --execute   # gh stack link, bases read back, then gh pr ready
```

The stack order is the loop's order rearranged so each child sits directly above
its parent. The dry run prints it, merges each layer onto every layer below it
with `git merge-tree`, and shows the `gh stack link` command. `link` retargets each PR onto the one
below; its diff stays right and only what merging it would do changes. A
`CONFLICT` with any lower layer, and a child whose parent is not in the stack,
go to the operator before linking (GOTCHAS, Stacking). PACKAGE opens each PR
as a draft (§5.7). A reviewed, linked stack is the operator's to merge, so once
every base reads back, `--execute` marks each PR ready. A base that reads back
wrong leaves every PR a draft.

**Done when** `--execute` reports every PR's base as the branch below it and
prints `marked ready`.

## 4. Chain the siblings — when the operator asks

Specs with no `depends_on` were cut from the default branch, so after linking
they are siblings rather than a chain.

```bash
uv run .claude/skills/run-saffron-spec-loop/driver.py rebase             # dry run: fork points, targets, the push
uv run .claude/skills/run-saffron-spec-loop/driver.py rebase --execute   # local rebase, then each layer's patch-id
```

It refuses a branch checked out in another worktree, records every branch's
SHA before moving any, restores all of them on a conflict, and prints the push
with each lease pinned to the recorded SHA. Run `make check` on the top branch,
then run the push: step 1's grant covers a leased force-push to the loop's
branches. It rewrites branches with open PRs, so show the operator its output.

**Done when** every layer reports `identical` or its range-diff has been read,
`make check` echoes `make exit: 0` on the top branch, and the operator has seen
the push run.

## 5. File what the reviews left

Findings kept in step 2 become a new `docs/backlog/b-xxxxxx-slug.md` record each — the
frontmatter shape of any open item, id from `uv run python -m records new-id` — placed in
`PRIORITY.md`'s tier index, with `uv run pytest tests/records -q` green before
committing. Each item a spec came from gets its `status`, `closed` and `prs` set,
and `specs` where it applies. Add a dated line to its `## Record`. The PR sits on top of the stack and assumes every PR below it
is merged. Cut its branch from the top layer's head, never from `main`. Cite each layer by its PR number, never its commits. The stack's
merge can rebase them off `main` (`docs/backlog/README.md`, Closing an item).
So it retires each spec to `.saffron/specs/done/`, updates the
scheduler smoke test with `driver.py bookkeeping SA-NNNN`, and sets each origin
item's status. An item whose origin spec is in `done/` cannot stay `open`.
Neither can any other item whose `specs:` names it. `uv run python -m records
show SA-NNNN` lists every record naming a spec, so set each one's status. It
does not read `awaiting:`. So also run `grep -ln 'awaiting:.*\bNNN\b'
docs/backlog/*.md` for each pull request, and move each hit's number to `prs`. Commit
each move to `done/` before `make check`. An uncommitted move fails
`test_queued_specs.py` with a message that names the test and not the move.

Once every status is set, run `uv run .claude/skills/run-saffron-spec-loop/driver.py
priority --write` and commit what it changes with the statuses. Inside the tier
sections it strikes each done or superseded id and unstrikes any other. It folds
each paragraph about closed items only into its tier's closed list, which takes
each newly closed id at its end. It also recounts the costs paragraph. Then it
runs `check_priority` and names each open item with no tier. It exits 1 until
both are clean, and placing an item stays by hand.

Step 3 linked the stack before this PR existed. Once it is open, link it on
top, so it reads back based on the last layer and is marked ready:

```bash
uv run .claude/skills/run-saffron-spec-loop/driver.py stack --execute --top <step 5 PR>
```

A finish that pushed its own layer puts that pull request first:
`--top <finish PR> --top <step 5 PR>`. A dropped spec is never a layer, so
close its pull request.

Every finding you verified that the in-cell critic did not raise, and that was
fixed or kept, is a change requested on the operator's behalf — a rejection:
append it to `.saffron/rejections.md` as its **Adding one** paragraph says, in
the same PR. A finding answered with no change rejected nothing. Those lines
are §8's evidence for which gate, `CLAUDE.md` line or lens comes next.

Label every saved review round. The labels are the record of which findings
were real and what became of them. Write `labels.json` beside each round's
`findings.json` under `~/.saffron/batches/spec-loop/SA-NNNN/<kind>/round-N/`.
For each finding id, record these four facts:

- `verified`: `real`, `not-a-defect` or `unverified`.
- `disposition`: `fixed-pre-cell`, `fixed-in-review`, `deferred-to-seat`,
  `operator-decided`, `filed-backlog` or `no-action`.
- `recurred_in`: any of `cell-review`, `pr-spec-seat` and `pr-standards-seat`.
- `item`: the backlog id it went to, if any.

A round with no findings still gets a `labels.json`, with `"findings": {}`. Its
`blocker_followed` says whether a later stage found what this round missed.

For the review round, record `blocker_followed` and set `"schema": 2`. Each key says
whether a later stage found a blocker, or holds `null` for a stage that never
ran. `cell_review` is the in-cell REVIEW. On a spec review round,
`next_spec_round` is the next spec review and `pr_seats` is the first PR seat
review. On a PR review round, `pr_seats` is the next PR seat review of the same
pull request, and `next_spec_round` is `null`. A label never reads the review
round it sits in. Schema 1 read `pr_seats` that way, and it measured nothing
(`docs/evidence/2026-10-02-jev-scores-graded.md`). A defect no findings block
carried, such as one you found yourself, goes in `run-NN-unscored.json`
beside the spec folders. Spec loop run 13's files show the shape.

```bash
uv run .claude/skills/run-saffron-spec-loop/driver.py labels   # every spec in the order
```

It exits 1 and names each gap: a saved round with no `labels.json`, a finding
with no label or an unknown value, or a missing `blocker_followed` field. It
names a schema-2 label that reads a later review round which never ran.

**Done when** every kept finding has an item and every spec's origin item
names its PR. Each fixed or kept finding the critic missed has a rejection line.
`driver.py labels` and `driver.py priority` exit 0. This PR reads back based on
the last layer.

## 6. Hand off to the next delegate

Every loop ends with a handoff, whether it ran its whole order or stopped
early. The operator asked for this on 2026-09-29, when spec loop run 22 stopped before
its chain. Write `HANDOFF-loop.md` in a fresh temp directory and give the
operator its path.

It says where `main` stands and what merged during the loop. It lists the
stack and the step 5 PR. It names each spec still queued, with its `check`
result. It carries these as well:

- the operator's standing decisions, such as listeners, the push grant,
  budgets and scope calls
- the decisions to raise before `snapshot --new`
- what this run learned, for the next run to apply
- process notes and the scratch worktrees left behind

Start the file once context passes about 40%, and keep it current. A
compaction then loses nothing the next delegate needs.

**Done when** the handoff names every queued spec and every open question,
and the operator has its path.
