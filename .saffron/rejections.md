# Rejections

`DESIGN.md` §8's flywheel input, for this repo as a target of itself. One line of
*why* per rejection, triaged into exactly one bucket, and what became of it.

**Reread this monthly, not weekly.** At 6–12 pull requests a week you get 2–6
rejections; week-over-week accept rate on n≈8 swings ±20 points from two tasks
and means nothing. The reading is a habit, not a report — each reread appends
its own dated section at the bottom.

**Buckets, cheapest first** (`CONTEXT.md` §9). **1** a gate, if it is mechanically
checkable. **2** a line in `CLAUDE.md`, if it is judgement the agent could apply
given context. **3** a critic lens amendment, if it is a defect class gates cannot
catch. A rule's whole life is a migration toward bucket 1.

**Every entry dated before 2026-09-09 is backfilled**, reconstructed from
`git log --grep='^review-fix(SA-'`, the eight-pull-request table in
`docs/superpowers/plans/2026-09-07-trusting-the-queue.md`, and the backlog items
each round filed. They were not written at rejection time. A record that does not
say which of its lines came after the fact has the same defect as an estimate
stored in a column named for a measurement.

**Landings are one of three words**, so a reread is a grep (§8): **Landed** — a
gate's name, or a backlog item marked done; **Open** — with the item that tracks
it, if one does; **Inert** — landed somewhere nothing reads. **No bucket** marks a
rejection that names a mechanism which does not exist: it becomes a spec, not a
rule, and *exactly one of three* is not available for it.

**Adding one:** append under today's date — one line of why, the bucket, and its
landing. An entry dated on or after 2026-09-09 was written when the rejection was.

---

## 2026-09-04 — `SA-0045`, `SA-0048` (fixes landed via #123)

- Two tests named a behaviour they did not guard, and the adequacy lens showed
  neither would have noticed the code being wrong.
  **Bucket 1** — **Landed:** `witness`, which mechanises exactly this question;
  declared by `SA-0058`, which found it built and reachable by nothing. Item 80 is
  why a spec author still cannot declare a mutant safely.
- A preflight failure that takes the whole batch down was skippable by its caller.
  **Bucket 2** — `error` ≠ `fail` is already a `CLAUDE.md` invariant, and this is
  the judgement it exists to supply. **Landed:** the line every phase reads, from
  `fix(session): the implementer never saw the repo's CLAUDE.md, so bucket 2 had
  no reader` (IMPLEMENT) and `fix(review): no lens was shown the invariants it
  judged a diff against` (the lenses).

## 2026-09-05 — `SA-0055` (#131)

- An assertion guarding the regression could not see it.
  **Bucket 1** — **Landed:** `witness`.

## 2026-09-05 — `SA-0056` (#135)

- The guard against a moved tree was dead for the default mutant.
  **Bucket 1** — **Landed:** `witness`.

## 2026-09-05 — `SA-0057` (#136)

- A `return` inside a `finally` swallowed the operator's Ctrl-C, in a core gate.
  **Bucket 1, and the gate does not exist.** ruff selects `B`, and B012 does not
  see a `return` nested inside a `try` inside a `finally`. CPython 3.14 does: this
  was the only file under `saffron/` emitting
  `SyntaxWarning: 'return' in a 'finally' block`. **Open:** item 96 — which found
  the obvious gate would pass in the cell, whose interpreter is 3.12 and has no
  such warning.
- The fix for the swallowed interrupt was itself unwitnessed — three branches
  mutated to `pass` with the file green.
  **Bucket 1** — **Landed:** `witness`.

## 2026-09-05 — `SA-0058` (#139)

- A pre-flight probe's docstring claimed it proved subset filtering when it proved
  only tolerance, so `witness` reported `pass` for a claim nothing checked.
  **Bucket 3** — a claim the code does not support is the contract lens's subject.
  **Open.**

## 2026-09-05 — `SA-0060` (#148)

- "could not restore" was said about a mutant that was never applied — the loudest
  thing that gate says, said falsely.
  **Bucket 3** — correctness. **Open.**

## 2026-09-06 — `SA-0058` (#139), after its review-fix

- `witness` is built, wired, and cannot run — the `tree` it needs does not exist
  in a cell.
  **No bucket** — a missing mechanism, not a rule. **Landed:** item 71. The plan's
  footnote credits items 71–73 to `SA-0059`; item 71 itself says it was found
  reviewing #139, and the item is the primary record.

## 2026-09-06 — `SA-0060`, second round (#148)

- The commit that corrected four comments left three wrong, one of them twenty
  lines above its own correction.
  **Bucket 1, partly built** — a citation guard exists, and shipped shadowing 347
  of the citations it claimed to check (corrected 2026-09-09). Prose that no guard
  reaches is item 87's class. **Open:** item 87.

## 2026-09-06 — `SA-0061` (#150)

- Half of §5.6's elevation rule went unguarded — the by-path half, which is the
  one an operator is most likely to hit.
  **Bucket 1** — **Landed:** `witness`.
- Four comments the `witness` wiring falsified, and no queued spec can reach them.
  **Bucket 1** — item 87's class. **Open:** item 75.
- An agent has no channel to record a fact it is forbidden to fix.
  **No bucket** — a missing mechanism, not a rule. Became `SA-0063` and
  `SA-0064`. **Landed:** item 74.

## 2026-09-06 — `SA-0062` (#154)

- A failed write left the worktree truncated, and a mutant unrestored: two
  critical fixes on one diff, against **0 blockers** from REVIEW.
  **Bucket 3** — and the rejection that turned the lens itself into something
  measured: item 79 built the fixture corpus and a baseline of `3/12`, which
  measures the lens without amending it. **Open:** item 79.
- `witness` mutates before `committed` runs, and the spec that built it says the
  opposite.
  **Bucket 1** — done in code; the `DESIGN.md` sentence is still owed.
  **Open:** item 78.

## 2026-09-07 — `SA-0063` (#158)

- The mutant a witness is judged by is withheld from the prompt and left in the
  worktree.
  **Bucket 1** — **Open:** item 80. #166 landed the detection (item 85); stripping
  the worktree copy waits on a decision about which copy is authoritative.
- The guard against a spec refused on its own criteria never sees 31 of 53 specs.
  **Bucket 1** — **Landed:** item 81, 2026-09-08. The diagnosis was wrong and the
  fix landed anyway.
- A mutant can pin the text a spec dictates or the text an agent writes, never
  both.
  **Bucket 1** — **Landed:** item 82, 2026-09-08 — `intake.py` refuses such a
  mutant at parse.
- A mutant that matches at the base commit kills the task before it starts.
  **Bucket 1** — **Landed:** item 83, #166. The eight-pull-request table does not
  attribute this one to a round; it is placed with its cluster.
- `revert` judges a witness whose subject the spec forbids.
  **Bucket 1** — **Landed:** item 84, #166. Arrived through the notes channel item
  74 built, in `SA-0064`'s own `notes.json` — the first rejection this repo
  collected by mechanism rather than by hand.

## 2026-09-07 — `SA-0064` (#160)

- A test's name promised one claim and it makes two, so a maintainer deleting the
  second half is pointed at the wrong phase.
  **Bucket 3** — naming a test for what it proves. **Open.**
- The host runs one copy of a spec and the cell reads another.
  **Bucket 1** — **Landed:** item 85, #166.
- The notes channel's two rendering-side safety properties are unwitnessed.
  **Bucket 1** — `witness`. **Open:** item 86.

## Round not recorded — prose cluster

- Two prose claims about the core gate set went stale where no guard reaches.
  **Bucket 1** — **Open:** item 87. No round in the record attributes it; a
  rejection whose pull request cannot be cited is itself worth noticing.

## 2026-09-14 — `SA-0078` (#243)

- The fix's comment named IMPLEMENT for the REPAIR turn its message reaches, and
  called itself the one place the edit could leak when the `unproven` note is
  another; a later test argument and a backlog citation were stale the same way.
  **Bucket 3** — a comment's claim checked against the code it describes. **Open.**
- A nine-line cross-reference comment above one call. The operator's terse-comment
  rule lives in a `CLAUDE.md` no cell reads; three of this stack's four diffs broke it.
  **Bucket 2** — the rule, in the repo's own `CLAUDE.md`. **Open.**
- A mutant that does not apply still carries its `find` text into the critic's prompt
  through the `unproven` note.
  **Bucket 1** — **Open:** item 114.

## 2026-09-14 — `SA-0082` (#244)

- The submodule witness passed with the flag swapped for `-c diff.ignoreSubmodules=none`,
  which the spec's own table called equivalent and a committed `.gitmodules` defeats.
  **Bucket 1** — `witness`, had the spec declared that mutant. **Open.**
- A docstring quoted a count measured on the probe script's fixture for a test that
  builds a different one, and named the host's git where the read runs on the cell's.
  **Bucket 3** — a measured number checked against what it was measured on. **Open.**
- `tests/test_package.py` restates `DIFF_FLAGS` — five flags of eleven — under a
  fixture that says it is shaped exactly like `export_patch`'s output.
  **Bucket 1** — a structure rule refusing a second definition. **Open:** item 89.
- The same `.gitmodules` hides a gitlink from PACKAGE's scope listing and the
  mirror's `changed_files`, neither of which carries the flag.
  **Bucket 1** — **Open:** item 115.

## 2026-09-14 — `SA-0083` (#246)

- The `advice.graftFileDeprecated` override had no witness: deleting it left every
  test green.
  **Bucket 1** — `witness`, one mutant per pinned line. **Open.**
- An eleven-line comment beside neighbours of two or three. The same rule as
  `SA-0078`'s second line.
  **Bucket 2** — **Open.**

## 2026-09-14 — `SA-0079` (#245)

- The memo witness's stub only ever answered present, so a memo that forgets an
  absent answer — the case `probe()`'s docstring gives as its reason — passed.
  **Bucket 1** — `witness`, a second declared mutant. **Open.**
- The hang witness left a `sleep 300` running for five minutes on every run.
  **Bucket 1** — a suite-level check for processes a test leaves behind. **Open.**
- REBUT fixed the adequacy blocker and kept the lens's counterexample in the
  comment as "`probe()`'s own 60s bound", which `probe()` does not have.
  **Bucket 3** — the rebuttal verdict reads the comment as well as the code. **Open.**
- `_call`'s timeout kills only the runtime's own process, so one that forks leaves its
  children running.
  **No bucket** — **Open:** item 116.

## 2026-09-14 — `SA-0080` (#247)

- The witness for "nothing already read is read or parsed again" failed at base only
  because base's count-based slice dropped an event: a follower re-parsing the whole
  log each poll and keeping its tail passed it and the full suite.
  **Bucket 1** — `witness`, had the spec declared a mutant for its headline claim. **Open.**
- The offset reader's comment claimed `read_log`'s per-line tolerance for an
  undecodable line; `read_log` decoded the whole file and raised on one bad byte.
  **Bucket 3** — a comment's claim checked against the code it describes. **Open.**
- The implementer proved its witness failed at base by checking base's source out
  into `/work`, ran out of turns before restoring it, and its first attempt's gates
  failed on its own dirty tree.
  **Bucket 2** — a `CLAUDE.md` line: prove a witness against base somewhere other than
  the worktree being packaged. **Open.**

## 2026-09-14 — `SA-0081` (#248)

- The two-task fixture left the newest task live, so a cut after the last `Terminal`
  instead of at the last `Ceilings` passed every test while rendering nothing once
  that task finishes.
  **Bucket 1** — `witness`, a declared mutant on the boundary's own line. **Open.**
- `follow`'s docstring called the first poll's events "that first batch"; a batch is
  a night.
  **Bucket 3** — a closed-vocabulary word used in another sense. **Open.**
- The pass-through witness's fake gave the new keyword a default, so a caller that
  omitted it passed; the flag's help text carried the spec's design note to operators.
  **Bucket 3** — a fake that cannot fail the way its docstring says. **Open.**

## 2026-09-14 — `SA-0084` (#249)

- Both control-byte witnesses ran every code point through the helper directly and
  handed the renderer only ESC and BEL, so a render stripping just those two passed
  the criteria that say "every control character".
  **Bucket 1** — `witness`, a mutant that narrows the strip. **Open.**
- One `Terminal` branch still printed the runtime's own `subtype` and
  `terminal_reason` raw — the two fields the agent-event renderer already cleans.
  **Bucket 1** — a structure rule: every `describe` branch interpolating an event
  field goes through the cleaner. **Open.**
- The new bound's comment called its reasoning measured and stated the measurement
  backwards — 160 "already clips" a 91-character line from a render the bound never
  touches — citing the backlog for an instruction that was the spec's.
  **Bucket 3** — a measured number checked against what it was measured on. **Open.**
- The clip's docstring contradicted itself on which fields pass through it, and the
  diff called cell-written text "model-authored", where "model" names an identifier.
  **Bucket 3** — **Open.**

## 2026-09-14 — `SA-0085` (#250)

- The new baseline line was prefixed `criteria:`, reading as a `criteria` gate result
  on the event whose line above reports `criteria=skip`.
  **Bucket 3** — a line family named after a gate that did not run. **Open.**
- The shared rule's docstring said `_judge` asks it after a witness has failed, when
  it asks after the witness passed at head; two docstrings promised a failure on the
  first attempt that `witness-failed` pre-empts whenever head fails the witness.
  **Bucket 3** — a comment's claim checked against the code it describes. **Open.**
- The first witness's "before the first turn" was anchored on a line logged after the
  first turn, so the naming could be held past it; and its "unreadable baseline" case
  covered only the half any implementation passes, not failures keyed off node ids.
  **Bucket 1** — `witness`, a mutant per clause of the claim. **Open.**

## 2026-09-14 — `SA-0086` (#255)

- Re-verifying every packaged commit sent every body down `pr_body.py`'s
  `"packaged"` branch. Its reason, "because the base moved", is false on the
  unmoved-base path most tasks take. The file was forbidden, and the review fixed
  it there by operator decision.
  **Bucket 3** — a changed value's consumers, read for what they now say. **Open** — item 118.
- The unmoved-base witness stubbed `reverify` with `lambda **_k` and never read its
  arguments, so re-verifying the cell's own head passed all 136 tests.
  **Bucket 1** — `witness`, a declared mutant on `packaged_sha`; the spec declared none. **Open.**
- The stacked-child note has no witness: `tree_base` → `base_sha` in the `moved`
  test survived the whole file.
  **Bucket 1** — `witness`, the same kind of mutant. **Open** — item 121.
- Three comments called the cell's gate results a "verdict", and two test comments
  still tied re-verification to a moved base. The rewritten docstring retold
  Appendix Q instead of citing §5.7, and its parameter carried `tree_base` under
  the name `base_sha`.
  **Bucket 3** — a closed-vocabulary word used in another sense, and comments read
  against the rule the diff changed. **Open** — the spec's own text says "verdict" (item 118).

---

## First reading — 2026-09-09

*Corrected 2026-09-10.* The first version counted five entries open whose items
had landed on 2026-09-08 (81–85 — read off the backlog's tier index, which keeps
done items, rather than their Status lines), omitted item 71's entry, said nine
specs for eleven, and dated `SA-0062` a day late. The counts below are
re-derived from the file — `grep -c '^  \*\*Bucket 1'` and its siblings, and
`grep -c` on each bolded landing word. The item-96 paragraph was added the same
day.

The backfill's own output, and the first time §8's two heuristics have been read
off counts rather than impression. Twenty-four rejections across eleven specs.

| Bucket | Count | |
|---|---:|---|
| 1 — a gate | 17 | 10 landed (5 by `witness`, 5 as items 81–85), 7 open |
| 2 — `CLAUDE.md` | 1 | landed in every phase |
| 3 — a lens | 4 | all open |
| No bucket | 2 | both became work, both landed |

**"If most rejections keep landing in bucket 3, your gates are too weak" does not
fire.** Seventeen of twenty-four are mechanically checkable, and ten of those
seventeen have landed. Bucket 1 is where rejections close. The seven it leaves
open are a queue, and the backlog ranks one of them (item 80) tier 1.

**Bucket 3 is the one that has not moved.** Four entries, none landed. Item 79
made the lens measurable — a corpus and a `3/12` baseline — which is the
precondition for amending one, not an amendment.

**Bucket 2 has one entry and it is inert.** Item 7 means no rejection can be
answered by a `CLAUDE.md` line today, so the middle of the flywheel is not merely
underused — it is disconnected. One sample is not a rate, but the count cannot
grow while the bucket has no reader.

**One bucket-1 destination was named here and filed nowhere** *(added
2026-09-10)*, and filing it (item 96) found that the obvious version is a trap.
CPython 3.14 names the Ctrl-C defect at compile time. Ruff's four `finally` rules
don't, and neither do CPython 3.12 or 3.13 — and the cell runs 3.12.14. A compile
gate declared the ordinary way would pass the one defect it exists to catch.

**`witness` is the flywheel working, and it has a cost.** Five rejections about
tests that guard nothing were answered by one gate, which is §8's `revert`
precedent repeating. Wiring it produced rejections of its own: items 71, 78, 80,
82, 83 and 84 are each `witness` unable to run, mutating in the wrong order, or
judged by a mutant that cannot be declared safely. Four of the six have landed;
78's `DESIGN.md` sentence and 80's stripping are open. That is not an argument
against promotion — it is the cost of it, and it belongs in the reading rather
than in a footnote.

## 2026-09-15 — `SA-0087` (#274)

Three lenses raised two concerns between them, both adequacy, both about a
witness that cannot fail; the independent review found six more. The two the
critic did raise are not repeated here.

- `git add -A` in the critic cell re-ran the clean filters the patch's own
  `.gitattributes` installs, so the agent could end its own task as
  infrastructure — `ORPHANED`, exit 2, charged to nobody, no lens run, and
  re-queued. Measured: a `working-tree-encoding=UTF-16` attribute committed
  after the file it names leaves `git apply` at 0 and `git add` at 128.
  **Bucket 3** — an agent-controlled input that reaches an uncharged end; no
  gate reads which exception a control path raises. **Open.**
- Four more witnesses passed under mutants that break what they claim: the
  teardown one was satisfied by `critic_cell`'s own pre-clean, which removes the
  same three names before anything is created; the creation one asserted a
  container *name*, so deleting `prepare_worktree` entirely survived; the commit
  had no test at all; and the new commit-failure classification had none either.
  **Bucket 1** — `witness`, had the spec declared those mutants. **Open:** item
  80 is why a spec author still cannot declare one safely.
- The critic cell's `git apply` and `git commit` bypass `worktree._git`, so none
  of the pins items 102, 103 and 110 bought reach them.
  **Bucket 1** — a structure rule refusing a raw `runtime.exec_` git call
  outside `worktree.py`. **Open:** item 136.
- `cell_up`'s docstring still said a second caller cannot get a *nearly*
  isolated cell, with `critic_cell` — that second caller — directly below it.
  **Bucket 3** — a comment's claim checked against the code it describes, the
  same line as `SA-0078`'s first. **Open.**
- The `MAX_ARG_STRLEN` comment named "this same image" for a figure measured
  against `saffron/cell-base:python`, and the `ponytail:` marker sat mid-sentence
  where every declaring marker in `saffron/` starts its own line.
  **Bucket 3** for the measurement's subject; **Bucket 1** for the marker, whose
  placement is mechanically checkable. **Open.**
- `EXHAUSTED` gained a third way in — the exported patch did not apply — that
  neither `CONTEXT.md` §6 nor `DESIGN.md` §3.3 describes, while `GATE_ERROR`'s
  arrow was widened for the critic cell in the same revision.
  **Bucket 1** — the vocabulary test, which already reads the closed sets.
  **Open:** item 132.
- Three live sentences say the lenses still run in the implementer's cell, each
  scoped to all of `SA-0087`–`SA-0089`, so no single spec's `scope` gate catches
  them going false; and `session.py` now carries three copies of the teardown
  closure and two of the leak-report loop `cell_down` records the cost of
  paraphrasing.
  **Bucket 1** — a structure rule for the duplication; the sentences are
  **Bucket 3**. **Open:** items 133 and 134.
- The critic cell shares its network with the implementer's container, which is
  not torn down until after REVIEW, so the rootfs guarantee is established and
  the network one is not.
  **No bucket** — it names a probe that does not exist. **Open:** item 135,
  behind item 127.


## 2026-09-16 — `SA-0088`–`SA-0092` (fixes landed on #277, #278, #279, #282, #284)

Five specs in one loop, stack #285. The three in-cell lenses filed **one** blocker
across five cells; the two independent seats filed **twelve**, and eight of those
mutants passed the *entire* default suite. Every line below is a rejection the
lenses did not raise.

- Three of item 118's four slices shipped the same omission: a witness that
  records the fact its criterion turns on and never asserts it. `SA-0088` read
  which container the verdict diff came from and asserted only where the session
  ran; `SA-0089` never read `cell.execs` for the gate-only cell, so deleting the
  patch apply made the lenses' table a measurement of the bare base tree;
  `SA-0091` could take a second export from the implementer's own `.git`. Each
  left the whole suite green. `SA-0087` was amended for this exact shape and both
  later specs carry the corrective note.
  **Bucket 1** — the `criteria` gate knows a criterion's claim and its witness;
  what it cannot yet ask is whether the witness *reads* the seam the claim names.
  **Open:** items 140, 141, 148, 149, 150.
- A teardown witness satisfied by the pre-clean. `critic_cell` and
  `_gate_cell_suite` both remove their names before creating anything, so
  membership and ordering hold with the whole `finally` deleted; only a count of
  two can tell. `tests/test_session.py` explains this in a comment one screen
  above the witness that then did not do it.
  **Bucket 1** — a rule, or a shared assertion helper, for teardown witnesses on
  a lifecycle that pre-cleans. **Open:** item 140.
- Direction words and boundary cases witnessed in one direction only. `SA-0092`'s
  ceilings line read "above by 0t" at exactly the threshold its only consumer
  calls a blocker, and hardcoding both direction words passed 2075 tests.
  **Bucket 3** — a lens that asks, of any rendered comparison, whether both
  directions and the equality case are observed. **Open:** item 123.
- An env carried from policy, witnessed against a policy that declares none, so
  `env={}` and `env=dict(thread_env)` were indistinguishable; and two assertions
  that read as the credential check while being tautologies against `== {}`.
  **Bucket 2** — a `CLAUDE.md` line: a witness for "carries X and nothing else"
  needs a non-empty X. **Open.**
- Prompt prose judged as prose rather than as contract. `SA-0091`'s `withdrawn`
  rule — the sentence that licenses a withdrawal — still said "the diff" with two
  diffs below it, and reverting the "What to emit" disambiguation passed the
  entire suite. The spec named the second sentence and not the first.
  **Bucket 3** — the lenses read `saffron/agents/prompts/**` as text; nothing
  asks whether an instruction is true of every prompt the code can render.
  **Open.**
- Comments asserting the opposite of the code beside them: `_judge`'s said
  `latest` is kept because "the critic is shown the gate results" in the same
  revision that stopped showing it, and four new comments cited `CONTEXT.md` §5
  and item 118 for a claim neither source makes. Same line as `SA-0078`'s first
  and the `cell_up` docstring above it.
  **Bucket 3** — a comment's claim checked against the code it describes. **Open.**
- An operator-facing message naming the wrong cell on the exit-2 path:
  `_apply_and_commit_patch` said "in the critic cell" once the gate-only cell
  reached it first. The sibling message one screen away was fixed in the same
  diff, so the author saw the class and missed this member.
  **Bucket 1** — mechanically checkable: a message naming a cell inside a helper
  with more than one caller. **Open:** item 142, which is where the vocabulary
  for the third cell has to land first.
- The loop's own tooling rejected three times, which is new: `size` measured a
  stacked child against the default branch and reported a 176-line overrun that
  was 123 lines of headroom; `pattern` showed a salvage starting and never its
  outcome; and editing a spec with an open pull request silently refused its
  dependents and dropped its pull request from the stack.
  **Bucket 1** for all three. **Open:** items 137, 138, 139.

## 2026-09-17 — `SA-0093`, `SA-0094`, `SA-0095` (stack #308: #303, #305, #307)

- A witness for "given a name, it uses that network" checked which networks
  were created and removed, never which one the container was put on. The
  whole default suite passed with `prepare_worktree` handed another network,
  which is Appendix I's failure exactly. Three clean lenses preceded it (#303).
  **Bucket 3** — the adequacy lens asks what a witness observes, not what the
  claim says the code does to the cell. **Open.**
- Three lines the refactor moved had no test that could see them move: REBUT's
  critic cell getting the proxied env, the unreadable-proxy raise, and the
  Gate-only cell's network going last and into `created` (#303).
  **No bucket** — a guard for a property already true at base cannot be written
  in a cell, because `revert` fails any new test that passes without its
  source. The review wrote them. **Open:** item 159.
- `critic_cell` choosing Gate-only or critic names from `network is None`,
  against `CONTEXT.md`'s "it is not the critic cell" (#303). Kept.
  **Bucket 3.** **Open:** item 155.
- A pre-clean witness with one `saffron-` holder, listed first, so a filter
  narrower than the prefix or a first-holder-only loop passed (#305).
  **Bucket 3** — same class as the first line. **Open.**
- `networks_on_subnet`'s docstring still said it "only ever adds detail to an
  error" in the diff that made a pre-clean act on its answer (#305); and #307's
  new comment said a `GATE_ERROR` REVIEW keeps "the table its lenses were
  shown" above a branch where no lens runs.
  **Bucket 3** — a comment's claim checked against the code it describes, as
  on 2026-09-16. **Open.**
- A witness for "every result the suite produced" checked the list had more
  than one entry, and drove clean and aborted suites but not the drifted one
  its claim names; the indent was unpinned too (#307). The adequacy lens raised
  the subset half; the drifted case and the indent were the seats'.
  **Bucket 3.** **Open.**
- New comments of seven to thirteen lines restating the spec, and "the gate
  cell" and "a SIGKILLed run" in new lines, in all three.
  **Bucket 2** for the length — no line in this repo's `CLAUDE.md` says it.
  **Bucket 1** for the words — the retired-vocabulary hook does not list them.
  **Open:** item 156 for the words.

## 2026-09-17 — `SA-0096`, `SA-0097`, `SA-0098` (stack #320 ← #321 ← #323)

- A witness for "the reason carries no part of the find text" ended its absent
  find text on `MISSING`, not on the token the spec said to put at both ends,
  so a reason leaking the tail passed (#320). Three clean lenses preceded it.
  **Bucket 3** — the adequacy lens asks what a witness observes, and a
  token placed only at one end observes half the claim. **Open.**
- New docstrings that misstated the code beside them: #320 routed the leak
  through REPAIR, which `repair_prompt` says never sees a gate summary; #323
  left `Agent` calling `detail` host-only while `_clean`'s now said otherwise,
  and said `cell_up` carries runtime output when its one emitter writes a
  container name; #321 named one of `DIFF_FLAGS`'s two reasons where the spec
  said to name each.
  **Bucket 3** — a comment's claim checked against the code it describes, as
  on 2026-09-16. **Open.**
- #323's witnesses drove steps no emitter uses (`container` for a denial,
  `proxy_start`), where the spec names `proxy_denied` and spec drift.
  **Bucket 3.** **Open.**
- "a REBUT-round lens" in a new test docstring (#320), and new comments of four
  lines where the spec asked for a short one (#321).
  **Bucket 1** for the word — `terms` neither lists it nor reads Python.
  **Open:** item 174. **Bucket 2** for the length. **Open.**

## 2026-09-18 — `SA-0104`, `SA-0099`, `SA-0100`, `SA-0103`, `SA-0105` (stack #335 ← #338 ← #339 ← #342 ← #340)

- A witness for a claim about the value a row keeps, or the note it carries,
  that started from a state every wrong implementation also leaves: a refused
  write asserted `None` on a row that was already `None`, so a refusal that
  cleared the row passed (#338). The preserves witness for "no backfill" never
  read the column (#338). No test pinned an unpushed row's note, so an empty or
  invented note passed (#339). Each probe survived every test until the seats'
  review commit.
  **Bucket 3** — the adequacy lens asks what a witness observes. The spec
  review predicted the #338 backfill gap before the cell ran. **Open.**
- Four docstrings and comments still describing the one-argument write the
  diff replaced (#335). #342 said an import was local to keep it out of `revert`'s
  collection when the name was not new, and #339 cited a `CONTEXT.md` gap
  and section that do not exist.
  **Bucket 3** — a comment's claim checked against the code it describes, as
  on 2026-09-16 and 2026-09-17. **Open.**
- A chunk size 23% under a cap measured once, on a cell runtime the comment
  does not name, where the same runtime wedged a cell on an oversize exec
  before (#335). The operator chose 64 KiB.
  **Bucket 3** — a margin against a single measurement is a judgement the
  critic did not make. **Open:** item b-bc9951.
- New comments of 7 to 18 lines in all five pull requests, including an
  18-line docstring where #340's spec asked for "a short comment on the read".
  Every one was cut by a review commit.
  **Bucket 2** — the third loop running with this rejection, and still no line
  in this repo's `CLAUDE.md` says it. **Open:** item b-122686.
- A branch 14 lines over its `size` ceiling, most of it six hand-built test
  doubles differing in two fields (#339). The review folded them into one
  builder and landed at 293.
  **Bucket 1** — `size` measured it, and nothing reaches the cell before
  PACKAGE to say so. **Open.**
- A `warned` flag beside a before/after comparison that already warns once,
  because the flag it compares never resets (#342). Every probe of either guard
  alone survived.
  **Bucket 3.** **Open.**

## 2026-09-19 — `SA-0101`, `SA-0102`, `SA-0107`, `SA-0108`, `SA-0106` (stack #351 ← #360 ← #355 ← #366 ← #353)

Every line below was fixed in the pull request's review commit: `13f3dfa`
(#351), `1be044a` (#360), `5bce64a` (#355), `5b838d4` (#366) and `9a8e7c4`
(#353). Not listed, because the critic raised them: #351's stale "ten kinds"
counts and its `bool` and `None` reopen times, #355's kept docstring and its
same-second span, and #366's per-reason lines.

**#351 (`SA-0101`)**

- `when()`'s docstring still named a caller the diff removed and a truthiness
  guard the diff replaced, and `TaskOutcome`'s docstring cited the
  `FINDINGS[0]` entry the same diff deleted.
  **Bucket 3** — a comment's claim checked against the code it describes, the
  fourth loop running. **Open.**
- A reported reopen time of `0` now renders, where the old guard printed none.
  The pull request called it a behaviour change, and no test drove it.
  **Bucket 1, and the gate does not exist.** **Open:** item b-2750d5.
- The spend a rate-limited outcome writes to the event log was never asserted,
  only the spend it returns.
  **Bucket 1, and the gate does not exist.** **Open:** item b-2750d5.

**#353 (`SA-0106`)**

- Criterion 1's witness passed a start line printed after the runner call,
  and criterion 3's fake ignored the rescan's return, so a dropped rescan
  passed. Three lenses were clean with no findings.
  **Bucket 1, and the gate does not exist.** **Open:** item b-2750d5.
- Five over-limit docstrings grew (`run_batch` from 33 lines to 53), three new
  comment blocks were added, and three older comments lost their reasons,
  item 70's among them, so the per-file count stayed level.
  **Bucket 1** — `prose` measured it and counts per file. **Open:** item
  b-044ae7.
- "a task *this same run* left in flight", where the thing meant is the batch.
  **Bucket 1** for the word — `terms` does not read Python. **Open:** item 174.
- False claims in `_batch_runner`'s docstring, checked against the code by the
  delegate.
  **Bucket 3** — a comment's claim checked against the code. **Open.**

**#355 (`SA-0107`)**

- The spec lookup read `.saffron/specs/` and missed `done/`, so 75 of 76
  merged tasks were left out. Found only by running the module over a copy of
  the real ledger.
  **Bucket 1, and the gate does not exist.** **Open:** item b-a8270f.
- Every task got an authored `Phase` and an `Attempt` with `n=1`, which
  Appendix T forbids and the spec's notes named.
  **Bucket 3** — the contract lens reads the spec's notes against the diff.
  **Open.**
- Plan-only and diff-only tampering were not told apart, a missing plan had no
  witness, the sibling chain's kinds were never asserted, and nothing checked
  that a mismatched `Diff` stays a finding's subject.
  **Bucket 1, and the gate does not exist.** **Open:** item b-2750d5.
- A task left out still left triples in the graph.
  **Bucket 3** — the adequacy lens asks what a failed path leaves behind, as
  item 79 found. **Open.**
- `_SPEC_TYPES` restated the shapes' closed set in Python.
  **Bucket 1** — a test can compare the two. **Open:** item b-60d804.
- The projection was written in place, so a failed write could leave half a
  file.
  **Bucket 3.** **Open.**

**#360 (`SA-0102`)**

- The attempt witness passed a rebuttal set that borrowed attempt 2's gates, a
  skipped gate carrying a count, and a passing gate without its zero.
  **Bucket 1, and the gate does not exist.** **Open:** item b-2750d5.
- `describe`'s `GateResult` comment said where the kind is emitted, not what
  its rendered line leaves out. The comment on `against: "rebuttal"` having no
  owner named no item (item 160).
  **Bucket 3** — a comment's claim checked against the code. **Open.**

**#366 (`SA-0108`)**

- The walk took its pull request from the caller, not the ledger, and nothing
  witnessed the ledger read. The break line's task id had no witness either.
  **Bucket 1, and the gate does not exist.** **Open:** item b-2750d5.
- The module and `_chains` docstrings restated the spec.
  **Bucket 2** — `CLAUDE.md` says it since #346, and the cell read it. **Open:**
  item b-044ae7 for the gate half.

## 2026-09-19 — `SA-0109`, `SA-0110` (the spec loop's run 9; fixes in #375, #377)

**#375 (`SA-0109`)**

- A probe cell that failed to come up left `_probe_adequacy` as an exception,
  past every handler, so the task reached no state and a completed, paid REVIEW
  was never written. The spec's own `## Problem` says that case leaves every
  finding as filed. Three lenses were clean.
  **Bucket 3** — a spec body's stated behaviour with no criterion is exactly
  what a contract lens is for. **Open:** item b-a70ec1 is its sibling gap.
- Nothing pinned `probes.json`'s entry shape: its `findings` list, each
  finding's filed severity and all four baseline fields could be emptied with
  no test noticing.
  **Bucket 1, and the gate does not exist.** **Open:** item b-2750d5.
- The REVIEW line labelled `probes:` counted findings while `probes.json`
  counts distinct edits, so the two disagreed on the one path no witness
  covered.
  **Bucket 3** — a rendered line checked against the record it summarises.
  **Open.**
- `probe_verdict` restated the `Verdict` literal that `saffron/probe.py`
  defines and the same diff already imported, and its docstring named one
  reader where the diff adds two.
  **Bucket 2** — `CLAUDE.md`'s "One source", and a comment's claim checked
  against the code. **Open:** item b-044ae7 for the gate half.

**#377 (`SA-0110`)**

- Two witness modules bound `KINDS["adr"]` at module scope, so the reverted run
  raised at import and `revert` reported `skip`: the anti-theater gate checked
  nothing for the whole diff. The spec had a section ordering the lazy lookup.
  **Bucket 1** — a `skip` caused by a collection error is the gate's own
  success condition misread. **Open:** item 50.
- The `--status` witness passed an ADR status, which argparse refuses before
  the branch under test runs, and its assertion matched the usage line. The
  probe dropping that half of the guard survived.
  **Bucket 1, and the gate does not exist.** **Open:** item b-2750d5.
- Two criteria planted only half the cases their claims list — the
  `superseded_by` side of "either side", and no id set starting above 1 — so
  three probes survived.
  **Bucket 1, and the gate does not exist.** **Open:** item b-2750d5.
- `ADR_REQUIRED` restated four of five strings from `ADR_SECTIONS`, and
  `check_adr_supersession` rebuilt the `_ids` helper inline.
  **Bucket 2** — `CLAUDE.md`'s "One source". **Open.**

## 2026-09-19 — `SA-0111`, `SA-0112` (fixes landed via #381, #382)

Run 10 of the spec loop. The in-cell adequacy lens raised one blocker per cell
and the host's probe survived both, so each was real and each was fixed inside
the cell. Neither is a rejection. These are what the two independent seats found
after that.

- `record_merged_head` with its `self._db.commit()` deleted survived all 2465
  tests: every witness reads the column back through `ledger._db`, the same
  connection holding the uncommitted row, so durability was unpinned on a
  change whose whole subject is durability.
  **Bucket 1, and the gate does not exist.** **Open:** item b-2750d5.
- Criterion 2 claims a merge with no usable head "still moves the task to
  `MERGED`" and its witness asserted only the in-memory bucket. A mutant that
  appended the bucket and skipped `set_task_state` left the row
  `READY_FOR_REVIEW` while `reconcile` reported it merged, and died only in a
  file outside the spec's `touches`.
  **Bucket 1, and the gate does not exist.** **Open:** item b-2750d5.
- The `merged_head_sha` comment sits below its column against house style for a
  measured SQLite reason the code did not state. The implementer measured it
  and put it only in the pull request's unadjudicated notes, where no gate,
  lens or future reader of `ledger.py` looks.
  **Bucket 2** — `CLAUDE.md`'s "A measured fact beats a reasoned one, and the
  comment says which". **Open:** item b-63ac52 carries the channel half.
- The rewritten `head_moved` comment said what the code does and dropped the
  why the old one carried.
  **Bucket 2** — `CLAUDE.md`'s "A comment is one or two lines naming the
  non-obvious why". **Open.**
- `SA-0111`'s Out of scope ordered three statements into the pull request body
  and none arrived, while the implementer's notes asserted they had.
  **No bucket** — the cell has no channel that reaches the body. **Open:** item
  b-63ac52.
- `_select_rows(limit=12)` made a third spelling of `history`'s row limit, so
  editing the parser default moved `history` alone and left `check` judging 12.
  Measured: at a parser default of 3, `history` printed 3 rows, `check` still
  judged 12, and all 83 tests in the file passed. On the spec's own criterion 2,
  which exists to make the two agree.
  **Bucket 2** — `CLAUDE.md`'s "One module drives a task", in its small form.
  **Open.**
- `(item 145)` cited twice, in a docstring and a test comment, as the source of
  the row-parity rule. 145 is `done`, closed 2026-09-16, `specs: [SA-0092]`,
  and is about check 4's wording. `tests/records/check.py` asserts only that a
  cited item exists, and its `LIVE_SURFACES` does not scan `.claude/` at all.
  **Bucket 1** — a citation check that reads the claim, not just the id.
  **Open:** item b-6a9707 carries the surface half.
- `cmd_check`'s docstring called its exit status a verdict, which
  `CONTEXT.md:285` puts on an `_Avoid_` line and `CONTEXT.md:430-432` reserves
  for the critic. The `terms` gate returns nothing for a `.py` path.
  **Bucket 1** — `terms` reaching Python under `.claude/`. **Open:** item
  b-6a9707.
- The concern said a remainder "may not cover" a cost the same function
  computes exactly, and the docstring omitted the clause the spec asked for.
  **Bucket 2** — a hedge on a measured number. **Open.**

## 2026-09-21, `SA-0113`, `SA-0114`, `SA-0115` (the spec loop's run 11, fixes in #403, #404, #406)

Run 11 of the spec loop. The in-cell adequacy lens raised one blocker per cell,
the host's probe survived each, and each was fixed inside the cell. Those are not
rejections. These are what the two independent seats found after that, each
verified by the delegate before it was fixed or kept.

- `SA-0113` (#403): four witnesses passed with their behaviour broken. A witness
  id appended to the turn prompt, a refused session charged zero, the probes run
  outside the critic cell, and an error entry that drops its claim all survived.
  **Bucket 1, and the gate does not exist.** **Open:** item b-2750d5.
- `SA-0113` (#403): the probe prompt told its session it could not see which
  test guards a claim, while the diff it holds carries every witness. The
  witness docstring made the same claim.
  **Bucket 2**, a claim stronger than the code. **Open.**
- `SA-0114` (#404): no witness sent an anchored bare citation through the
  past-end report, so skipping that check for one passed all three witnesses.
  **Bucket 1, and the gate does not exist.** **Open:** item b-2750d5.
- `SA-0114` (#404): two comments cited "(item 2)" and "(item 5)" meaning the
  spec's own list, in a file where "(item N)" names a backlog item. Both
  resolved, to unrelated finished work, so `check_item_citations` passed them.
  **Bucket 2.** **Open.**
- `SA-0114` (#404): `cite`'s moved-text half was four for four false on its own
  spec, since it matches quoted text as a substring.
  **No bucket**, it needs a better matcher. **Open:** item b-61993a.
- `SA-0115` (#406): thirteen mutants survived all three witnesses. Six were cases
  the spec named and the fixture left out, among them `.iterdir()` and
  `os.scandir` on the parent, a committed file rewritten on disk, the order of
  the output, and a function-local `import os`.
  **Bucket 1, and the gate does not exist.** **Open:** item b-2750d5.
- `SA-0115` (#406): two unresolvable calls on one line printed as one line, since
  `unresolved` was keyed by path and line, against "one line per call".
  **Bucket 1, and the gate does not exist.** **Open:** item b-2750d5.
- All three pull requests carried em-dashes, semicolons or docstring sentences
  over 25 words in new Python comments, which `CLAUDE.md` forbids. The `prose`
  gate reads no word rule in a `.py` file.
  **Bucket 1**, the `prose` gate reaching Python. **Open:** item b-440f17.

## 2026-09-21, `SA-0116`, `SA-0117` (the spec loop's run 12, fixes in #416, #418)

Run 12 of the spec loop. `SA-0116`'s adequacy lens raised two blockers and the
cell fixed both in REBUT. `SA-0117`'s lens raised one note, on `spec_id`. Those
are not rejections. These are what the two independent seats found after that.
The delegate verified each one before it was fixed or kept.

- `SA-0116` (#416): no witness checked that the three headings print in order,
  or that the first prints with no line under it. Reversing them passed.
  **Bucket 1, and the gate does not exist.** **Open:** item b-2750d5.
- `SA-0116` (#416): the ordinal witness compared against today's date, so a run
  across midnight fails, against a spec note that said so.
  **Bucket 2**, a test that reads the clock. **Open.**
- `SA-0116` (#416): a spec whose file name and `id` disagree raised a bare
  `StopIteration`, against "every other invocation exits 0".
  **Bucket 1, and the gate does not exist.** **Open:** item b-2750d5.
- `SA-0116` (#416): the fixture patched `SPECS_DIR`, which nothing reads, and
  its docstring claimed every helper read it.
  **Bucket 2**, a claim stronger than the code. **Open.**
- `SA-0117` (#418): five witnesses could not fail for their rule. Gate results
  on the first attempt, a run found without `base_sha`, attempt `n` fixed at 1,
  a write that appends again, and a fold that stops at a broken task all passed.
  **Bucket 1, and the gate does not exist.** **Open:** item b-2750d5.
- `SA-0117` (#418): criterion 7's witness read `updated_at` alone, so the run
  and attempt times it also claims passed when fixed to a constant.
  **Bucket 1, and the gate does not exist.** **Open:** item b-2750d5.
- `SA-0117` (#418): `UnreadableTask` moved into `ledger.py`, and `fold.py`
  re-exported it to `cli.py` and the tests, against the spec's "`fold()` keeps"
  it. The `no-reexport` rule reads only aliases and `__all__`.
  **Bucket 1**, the rule reaching a plain re-import. **Open.**
- `SA-0117` (#418): the finding-id map had no `ponytail:` comment, though the
  spec asked for one, and the comment the diff deleted on `repos.policy_sha`
  had no replacement.
  **Bucket 2**, `CLAUDE.md`'s `ponytail:` convention. **Open.**
- `SA-0117` (#418): a test passed `verdict="w"`, outside the closed set
  `confirmed` and `withdrawn`.
  **Bucket 1**, a typed verdict at the ledger. **Open.**
- `SA-0117` (#418): the SQL was packed onto long lines to pass `size`. Kept by
  the operator.
  **Bucket 1**, the `size` gate's unit. **Open:** item b-89ec93.
- Both pull requests carried em-dashes, semicolons or long docstring sentences
  in new Python comments.
  **Bucket 1**, the `prose` gate reaching Python. **Open:** item b-440f17.

## 2026-09-22, `SA-0118` to `SA-0122` (the spec loop's run 13, fixes in #431, #433, #434, #435, #436)

Run 13 of the spec loop. The in-cell adequacy lens caught `SA-0118`'s sha1
literal, which step 1b had flagged and the delegate deferred. That is not a
rejection. These are what the two independent seats found after each cell. The
delegate verified each one before it was fixed or kept.

- `SA-0119` (#431): new Python comments carried em-dashes.
  **Bucket 1**, the `prose` gate reaching Python. **Open:** item b-440f17.
- `SA-0119` (#431): a docstring credited `revert` with an order of checks it
  does not make.
  **Bucket 2**, a claim stronger than the code. **Open.**
- `SA-0118` (#433): moving `.git/info/attributes` aside and back passed the
  witnesses of criteria 1 to 3. A review commit added an mtime sentinel.
  **Bucket 1**, the spec's arrangement. **Landed:** item b-2750d5's criterion
  probes, by #434, after this cell ran.
- `SA-0118` (#433): docstrings still named the worktree's own config, which the
  diff stopped reading.
  **Bucket 2**, a comment the diff made false. **Open.**
- `SA-0118` (#433): one docstring sentence ran to 43 words.
  **Bucket 1**, the `prose` gate reaching Python. **Open:** item b-440f17.
- `SA-0120` (#434): four wrong implementations passed criterion 1's witness.
  They were drop-rate rules keyed on verdict and on probe, a strip limited to
  `adequacy`, an unasserted lens field and a hard-coded line. Two were step 1b
  findings from round 4, deferred to the Spec seat by rule.
  **Bucket 1.** **Landed:** item b-2750d5, in this pull request.
- `SA-0120` (#434): new prose called a criterion probe a "declared mutant", and
  carried em-dashes, semicolons and sentences over 25 words.
  **Bucket 1**, the `prose` gate reaching Python. **Open:** item b-440f17.
- `SA-0121` (#435): the rewritten `pinned_diff` docstring named config keys the
  flags override, where the measurement was of flag values.
  **Bucket 2**, a comment saying the opposite of the code, whose meaning no gate
  reads. **Open.**
- `SA-0122` (#436): neither witness pinned the `probe` or `reason` values, and
  each left default-valued fields that only the other checked.
  **Bucket 1.** **Landed:** item b-2750d5, by #434.
- `SA-0122` (#436): a `_drive` docstring inverted what `baseline_raises` does.
  **Bucket 2**, a comment saying the opposite of the code. **Open.**
- `SA-0122` (#436): new comments carried em-dashes.
  **Bucket 1**, the `prose` gate reaching Python. **Open:** item b-440f17.

## 2026-09-22, `SA-0123` and `SA-0124` (the spec loop's run 14, fixes in #451, #459)

Run 14 of the spec loop. `SA-0123` ended `EXHAUSTED` before REVIEW ran, so no
in-cell lens saw it. `SA-0124`'s three lenses raised nothing. These are what
the two independent seats found after each cell. The delegate verified each
one before it was fixed or kept.

- `SA-0123` (#451): criterion 1's ledger with no record checked its times only
  after the last write. A `set_task_state` that stamped `datetime('now')` with
  no record attached survived, since later writes overwrote it.
  **Bucket 1**, the spec's arrangement. **Landed:** a review commit on #451.
- `SA-0123` (#451): the diff was 1001 changed lines against a ceiling of 1000.
  **Bucket 1.** **Landed:** `size`, which caught it. Review brought it to 999.
- `SA-0123` (#451): two lookups were written twice, and `create_task` on an
  unknown run raised `TypeError`.
  **Bucket 2**, one source and a clear error. **Landed:** a review commit on
  #451.
- `SA-0123` (#451): three comments and docstrings were false after the change.
  **Bucket 2**, a comment the diff made false. Fixed in a review commit on #451,
  with no gate that reads it. **Open.**
- `SA-0123` (#451): new Python comments carried em-dashes, semicolons and a
  hedge.
  **Bucket 1**, the `prose` gate reaching Python. **Open:** item b-440f17.
- `SA-0123` (#451): three new witnesses read rows through `ledger._db`, which
  the spec forbade.
  **Bucket 2.** **Open:** item b-49329e.
- `SA-0124` (#459): criterion 3's witness read no fact payload. A writer that
  left a key out when its value was `None` passed.
  **Bucket 1**, the spec's arrangement. **Landed:** a review commit on #459.
- `SA-0124` (#459): criterion 4 compared with `==`, so a migration that added
  `REAL` columns passed with 3.0 and 4.0.
  **Bucket 1.** **Landed:** a review commit on #459.
- `SA-0124` (#459): new Python comments carried em-dashes and docstring
  sentences of over 40 words.
  **Bucket 1**, the `prose` gate reaching Python. **Open:** item b-440f17.
- `SA-0124` (#459): a test docstring called a raw `UPDATE` "a fact".
  **Bucket 2**, vocabulary no gate reads in Python. **Open.**

## 2026-09-23, `SA-0125` to `SA-0131` (the spec loop's run 15, stack #484)

Run 15 of the spec loop. These are what the two independent seats found after
each cell and the in-cell critic did not raise, or raised below blocker. The
delegate verified each one before it was fixed or kept.

- `SA-0125` (#473): criterion 3's first run asserted only that the plan was
  not rejected, so a checkpoint that raised after its advisory line passed.
  **Bucket 1**, the spec's arrangement. **Landed:** a review commit on #473.
- `SA-0125` (#473): the advisory line never named its tier as the plan's
  forecast, which the claim asked for.
  **Bucket 1.** **Landed:** a review commit on #473.
- `SA-0125` (#473): `plan_checkpoint`'s docstring grew from 14 to 18 lines.
  **Bucket 1**, the `prose` gate reaching Python. **Open:** item b-440f17.
- `SA-0125` (#473): `judge_estimate` restates `size`'s failure message.
  **Bucket 2**, one source. **Open:** item b-a90136.
- `SA-0127` (#476): `revert` read `uncollected` names it never handed, so a
  never-handed key turned a `skip` into a blocking `fail`. The contract lens
  raised it as a concern.
  **Bucket 1.** **Landed:** a review commit on #476.
- `SA-0127` (#476): no witness drove an errored or unenumerated run that fills
  `uncollected`. The adequacy lens's probe on it was counted killed by an
  unrelated format test.
  **Bucket 1**, the probe runner. **Landed:** a review commit on #476.
  **Open:** item b-19b255.
- `SA-0127` (#476): the new attribute docstring carried a semicolon and an
  em-dash, and a new five-line comment joined an old block.
  **Bucket 1**, the `prose` gate reaching Python. **Open:** item b-440f17.
- `SA-0126` (#478): the re-queue cap's state and repo terms had no witness. A
  re-queued `RATE_LIMITED` task could settle the next cut.
  **Bucket 1**, the spec's arrangement. **Landed:** a review commit on #478.
- `SA-0126` (#478): six test docstrings said a first cut "settles"
  `ORPHANED`, and "retry cap" used a word on two _Avoid_ lines.
  **Bucket 2**, vocabulary no gate reads in Python. **Landed:** a review commit
  on #478.
- `SA-0130` (#480): the new prompt step forbade every wrong version, so it
  overrode `CLAUDE.md`'s one run of a new test against unfixed code.
  **Bucket 2**, the meaning of prompt text. **Landed:** a review commit on #480.
- `SA-0130` (#480): the step had no blank line before it, so its witness read
  step 3's "host".
  **Bucket 1.** **Landed:** a review commit on #480.
- `SA-0131` (#481): a scan reading only each spec's oldest row passed
  criterion 1, and no case reached `merge-base`'s error branch.
  **Bucket 1**, the spec's arrangement. **Landed:** a review commit on #481.
- `SA-0131` (#481): the git helper restated `git_mirror._run` without its
  missing-binary wrap.
  **Bucket 2**, one source. **Landed:** a review commit on #481.
- `SA-0128` (#483): criterion 2's cross-file case moved different tokens, so
  one stream for the whole diff passed it.
  **Bucket 1.** **Landed:** a review commit on #483.
- `SA-0128` (#483): the bound comment credited its measurement to the wrong
  side of the bound, and three new docstrings ran long past the gate's net
  count.
  **Bucket 1**, the `prose` gate reaching Python. **Landed:** a review commit
  on #483. **Open:** item b-440f17.
- `SA-0128` (#483): repair pinned three test ids to the old ceilings to keep
  `census` green.
  **Bucket 2.** **Open:** item b-f30189.

## 2026-09-25, `SA-0133` to `SA-0140` (the spec loop's run 16, stack #507 to #505)

Run 16 of the spec loop. These are what the two independent seats found after
each cell and the in-cell critic did not raise, or raised below blocker. The
delegate verified each one before it was fixed or kept. `SA-0129` (#502) was
taken by hand, so no critic ran on it and it has no lines here.

- `SA-0140` (#501): witness 1 let a prompt file sized under the threshold
  pass, so a wrong bound survived.
  **Bucket 1**, the spec's arrangement. **Landed:** a review commit on #501.
- `SA-0140` (#501): no witness drove the runner's unlink when the session
  raised.
  **Bucket 1.** **Landed:** a review commit on #501.
- `SA-0140` (#501): a test module docstring described the old behaviour.
  **Bucket 3**, a claim no gate reads. **Landed:** a review commit on #501.
- `SA-0140` (#501): the new tests restated helpers the suite already holds.
  **Bucket 2**, one source. **Landed:** a review commit on #501.
- `SA-0139` (#504): a module docstring called a base survivor "not
  inherited", against `CONTEXT.md`.
  **Bucket 2**, vocabulary no gate reads in Python. **Landed:** a review
  commit on #504.
- `SA-0139` (#504): the subtraction lost its counting rationale, which the
  cell cut to fit the docstring limit.
  **Bucket 2**, a `CLAUDE.md` invariant. **Landed:** a review commit on #504.
- `SA-0139` (#504): `_counts` named something other than what it returns.
  **Bucket 2.** **Landed:** a review commit on #504.
- `SA-0139` (#504): `is_no_progress`'s docstring was false.
  **Bucket 3**, a claim no gate reads. **Landed:** a review commit on #504.
- `SA-0137` (#505): an empty-tree `attr.tree` pin passed the witness and
  dropped the repo's committed attributes.
  **Bucket 1**, the spec's arrangement. **Landed:** a review commit on #505.
- `SA-0137` (#505): the pin's comment limited the hazard to global config.
  **Bucket 3**, a claim no gate reads. **Landed:** a review commit on #505.
- `SA-0137` (#505): `harness/recovery.py`'s `pinned_diff` lacks the same pin.
  **Bucket 2**, one source. **Open:** item b-9ead75.
- `SA-0134` (#507): a `file_at` `GitError` caught as unresolved passed every
  witness.
  **Bucket 1.** **Landed:** a review commit on #507.
- `SA-0134` (#507): a bare `"040000"` literal named no mode.
  **Bucket 2.** **Landed:** a review commit on #507.
- `SA-0135` (#510): no witness pinned that an empty `consumes` calls nothing.
  **Bucket 1.** **Landed:** a review commit on #510.
- `SA-0135` (#510): a docstring bullet was false.
  **Bucket 3**, a claim no gate reads. **Landed:** a review commit on #510.
- `SA-0133` (#512): a `Preflight` event was called a fact.
  **Bucket 2**, vocabulary no gate reads in Python. **Landed:** a review
  commit on #512.
- `SA-0133` (#512): a `hashlib` call restated `artifacts.hash_artifact`.
  **Bucket 2**, one source. **Landed:** a review commit on #512.
- `SA-0133` (#512): the new tests restated helpers the suite already holds.
  **Bucket 2**, one source. **Landed:** a review commit on #512.
- `SA-0133` (#512): a `FAMILIES` row named no shape the log renders.
  **Bucket 1.** **Landed:** a review commit on #512.
- `SA-0133` (#512): `_drive`'s docstring grew from 15 to 19 lines and the
  `prose` gate counted no new hit.
  **Bucket 1**, the `prose` gate. **Open:** item b-e88930. A review commit
  on #512 cut the docstring back.
- `SA-0133` (#512): criterion 4's witness never read the `CLAUDE.md` digest.
  The critic raised it, and a probe killed through another test demoted it.
  **Bucket 1**, the probe runner. **Landed:** a review commit on #512, and
  item b-19b255 by #515.
- `SA-0136` (#514): no witness pinned `run_task`'s `has_commit` guard.
  **Bucket 1.** **Landed:** a review commit on #514.
- `SA-0136` (#514): the `Refused` and `run_task` docstrings misdescribed
  them.
  **Bucket 3**, a claim no gate reads. **Landed:** a review commit on #514.
- `SA-0136` (#514): `saffron/cli.py` checks inline whether a commit exists,
  which `has_commit` now does.
  **Bucket 2**, one source. **Open:** item b-79d951.
- `SA-0138` (#515): criterion 2 could not see `uncounted` truncated on the
  unproven path.
  **Bucket 1**, the spec's arrangement. **Landed:** a review commit on #515.
- `SA-0138` (#515): the unproven reason merged ADR 0003's two cases.
  **Bucket 3.** **Landed:** a review commit on #515.
- `SA-0138` (#515): the module and `added_tests` docstrings were false.
  **Bucket 3**, a claim no gate reads. **Landed:** a review commit on #515.
- `SA-0138` (#515): criterion 4's witness passed with `base_results` set to
  `latest.results`. The critic raised it, and a probe killed through another
  test demoted it.
  **Bucket 1**, the probe runner. **Landed:** a review commit on #515, and
  item b-19b255 by #515.

## 2026-09-25, `SA-0141` (the spec loop's run 17, #519)

- `SA-0141` (#519): repair pinned the old prompt text into test ids so
  `census` saw the same names.
  **Bucket 1**, `census`. **Open:** item b-f30189. A review commit made the
  ids the prompt names.
- `SA-0141` (#519): a slot test kept two cases the spec said to drop and
  inverted their assertion, for the same gate.
  **Bucket 1**, `census`. **Open:** item b-f30189. **Landed:** a review
  commit on #519 dropped them.
- `SA-0141` (#519): nothing witnessed the drive double copying
  `structured_output` onto its result line, as the spec's notes asked.
  **Bucket 1**, the spec's arrangement. **Landed:** a review commit on #519.

## 2026-09-26, `SA-0142` to `SA-0159` (the spec loop's run 18, stack #531)

- `SA-0142` (#522): no witness put an unmet `depends_on` entry first and a met
  one after it, so readiness read from the last entry alone passed every test.
  **Bucket 1**, `witness`. **Landed:** a review commit on #522.
- `SA-0142` (#522): `build_queue`'s docstring grew five lines past the
  ten-line rule, and `_stack_order` cited §4.2 for the rule §4.2 contradicts.
  **Bucket 1**, `prose`. **Open:** item b-044ae7. **Landed:** a review commit.
- `SA-0143` (#523): the refusal witness keyed lines by their first token, so
  a duplicated line or a dropped padding passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #523.
- `SA-0143` (#523): `run_task`'s new docstring broke three prose rules, and
  the repair turn rewrote an older comment so the file's count went flat.
  **Bucket 1**, `prose`. **Open:** item b-044ae7. **Landed:** a review commit.
- `SA-0143` (#523): one fact was held three ways, with tags that read as task
  states.
  **Bucket 3**, contract. **Landed:** a review commit on #523.
- `SA-0144` (#524): nothing witnessed that a plain `saffron batch` still asks
  for the ordinary queue order.
  **Bucket 1**, `witness`. **Landed:** a review commit on #524.
- `SA-0144` (#524): `revert` skipped both new witnesses, since the `tests`
  gate reads a flag error in captured output as its own.
  **Bucket 1**, `tests`. **Open:** item b-76f08d.
- `SA-0144` (#524): an unrequested and false four-line docstring paragraph
  grew past the ten-line rule, and a test restated a helper.
  **Bucket 1**, `prose`. **Open:** item b-044ae7. **Landed:** a review commit.
- `SA-0145` (#525): `record_stack_layer` wrote an unknown predecessor as a
  stack's first layer.
  **Bucket 3**, correctness. **Landed:** a review commit on #525.
- `SA-0145` (#525): a five-line SQL comment sat in the `SCHEMA` string, and
  `run_batch`'s docstring grew five lines.
  **Bucket 1**, `prose`. **Open:** items b-43061c and b-044ae7. **Landed:** a
  review commit on #525.
- `SA-0146` (#526): the Standards prompt judged a repo's words against
  Saffron's own glossary, the wrong version the spec named.
  **Bucket 3**, contract. **Landed:** a review commit on #526.
- `SA-0146` (#526): four wrong versions passed criterion 2's witness, one of
  them because it checked a constant's name and not its value.
  **Bucket 1**, `witness`. **Landed:** a review commit on #526.
- `SA-0153` (#527): both raises the witness drove were `RuntimeError`, so a
  catch narrowed to it passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #527.
- `SA-0153` (#527): `_diff` recorded a bare `CalledProcessError`, which drops
  git's stderr.
  **Bucket 2**, the record contract's stated reason. **Landed:** a review
  commit on #527.
- `SA-0153` (#527): the end review finds its batch by the latest id.
  **Bucket 3**, correctness. **Open:** item b-615466.
- `SA-0154` (#528): nothing asserted `StackReview` is frozen, and a cell
  removed by its volume's name passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #528.
- `SA-0154` (#528): a second query restated `_BATCH_LAYERS` and needed an
  unguarded lookup, and a helper was a byte copy of another.
  **Bucket 2**, one source. **Open:** item b-50a704. **Landed:** a review
  commit on #528.
- `SA-0157` (#529): the error fallback read the join row as the top layer's
  own lens row.
  **Bucket 3**, correctness. **Landed:** a review commit on #529.
- `SA-0157` (#529): `cli.py` restated a query and a root path, and a
  docstring miscounted the cells the review opens.
  **Bucket 2**, one source. **Open:** item b-50a704. **Landed:** a review
  commit on #529.
- `SA-0159` (#530): the `baseline_names` comment claimed a row per gate
  result and a false cause for a `None` read.
  **Bucket 1**, `prose`. **Open:** item b-43061c. **Landed:** a review commit
  on #530.

## 2026-09-27, `SA-0178` to `SA-0156` (the spec loop's run 19, #539 to #553)

- `SA-0178` (#539): a test restated `_tests_result` from `test_session.py`.
  **Bucket 2**, one source. **Landed:** a review commit on #539.
- `SA-0178` (#539): `probe_findings`'s docstring kept REVIEW's order for a
  function any caller now uses.
  **Bucket 3**, contract. **Landed:** a review commit on #539.
- `SA-0179` (#540): `filed` was typed `str` beside the `Severity` type the
  module already imports.
  **Bucket 2**, one source. **Landed:** a review commit on #540.
- `SA-0179` (#540): a schema comment gave a reason that did not follow.
  **Bucket 3**, contract. **Landed:** a review commit on #540.
- `SA-0180` (#541): the pool assertion left out `task_key`, so a blank-layer
  probe survived.
  **Bucket 1**, `witness`. **Landed:** a review commit on #541.
- `SA-0180` (#541): `_qualify_range` took a prebuilt diff and anchored
  findings, not the base and head the spec's seam named. No witness sees a
  helper's shape.
  **Bucket 3**, contract. **Landed:** a review commit on #541.
- `SA-0180` (#541): `probe_key` was restated twice, and a docstring gave the
  spec's scope as its reason.
  **Bucket 2**, one source. **Landed:** a review commit on #541.
- `SA-0147` (#542): the fixture recorded in-cell rows after the copies,
  against the spec's arrangement, so a read after the last copy survived.
  Nothing drove an unanchored in-cell adequacy finding either.
  **Bucket 1**, `witness`. **Landed:** a review commit on #542.
- `SA-0147` (#542): two docstrings misstated what `qualify` reads and groups.
  **Bucket 3**, contract. **Landed:** a review commit on #542.
- `SA-0148` (#543): the `started` comment still said a spec starts once a
  night, and a witness docstring called an abort a miss.
  **Bucket 2**, `CONTEXT.md`'s vocabulary. **Landed:** a review commit on
  #543.
- `SA-0149` (#544): a spec review that raised left its spec out of `missed`,
  so the dependents of a raised spec still ran.
  **Bucket 3**, correctness. **Landed:** a review commit on #544.
- `SA-0149` (#544): four witness gaps. Cost was asserted on two rows, one row
  errored on its first element, a string was iterated per character, and
  padding went unasserted.
  **Bucket 1**, `witness`. **Landed:** a review commit on #544.
- `SA-0149` (#544): the read restated `Severity`'s members as a tuple literal.
  **Bucket 2**, one source. **Landed:** a review commit on #544.
- `SA-0149` (#544): an em dash in a docstring passed `prose`, hidden by a code
  span wrapped across a line break.
  **Bucket 1**, `prose`. **Open:** item b-ec607a. **Landed:** a review commit.
- `SA-0155` (#545): four witness gaps. The breaker tripped before a raising
  mint, a turn count survived, two blocks went unpinned, and the fold
  compared rows through the same `_apply`. The spec's stripped block was also
  kept padded.
  **Bucket 1**, `witness`. **Landed:** a review commit on #545.
- `SA-0155` (#545): `block` and `block_sha256` were repeated at eleven `_error`
  calls.
  **Bucket 2**, one source. **Landed:** a review commit on #545.
- `SA-0168` (#546): `tasks_by_spec`'s docstring called a minting call
  "unstacked", against the **Stacked branch** entry.
  **Bucket 2**, `CONTEXT.md`'s vocabulary. **Landed:** a review commit on
  #546.
- `SA-0168` (#546): the pushed-sha set was restated by a lookup and a
  conditional add.
  **Bucket 2**, one source. **Landed:** a review commit on #546.
- `SA-0181` (#549): three witness blockers and four concerns. The prefix was
  compared to its own constant, a capability default survived, and seven
  mutants in all survived.
  **Bucket 1**, `witness`. **Landed:** a review commit on #549.
- `SA-0181` (#549): three comments cited §5.5 for a §5.1 rule or misnamed who
  reads the shell prefix.
  **Bucket 3**, contract. **Landed:** a review commit on #549.
- `SA-0169` (#550): the cell-marked test the spec's notes asked for was never
  written, and no gate or lens noticed.
  **Bucket 1**, a size floor. **Open:** item b-20043f. **Landed:** a review
  commit on #550.
- `SA-0169` (#550): a comment called the self-check "the root-left check".
  **Bucket 2**, `CONTEXT.md`'s vocabulary. **Landed:** a review commit on
  #550.
- `SA-0175` (#551): the criterion 4 witness never asserted the `{ceilings}`
  block, and its removal survived.
  **Bucket 1**, `witness`. **Landed:** a review commit on #551.
- `SA-0175` (#551): `_validate` restated `rebut._validate`, and test setup was
  repeated across three witnesses.
  **Bucket 2**, one source. **Landed:** a review commit on #551.
- `SA-0175` (#551): two comments gave false reasons, one of them REBUT's
  `HEAD` reason copied into a spec review.
  **Bucket 3**, contract. **Landed:** a review commit on #551.
- `SA-0156` (#553): the mint witness never asserted a run's repo, so a
  hardcoded repo id passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #553.
- `SA-0156` (#553): the spec session's account lines sit in a `cli.py`
  constant, not in core's prompts.
  **Bucket 2**, one source. **Open:** item b-146869.

## 2026-09-28, `SA-0182` to `SA-0164` (the spec loop's run 20, #559 to #566)

- `SA-0182` (#559): `spec_text` and `spec_texts` restated `Ledger.record_key`'s
  query.
  **Bucket 2**, one source. **Landed:** a review commit on #559.
- `SA-0182` (#559): the origins comment did not parse.
  **Bucket 3**, contract. **Landed:** a review commit on #559.
- `SA-0182` (#559): the next row is numbered by count, so a fold of a trimmed
  fact list collides on the key.
  **No bucket**, it names a rule the spec set. **Open:** item b-013138.
- `SA-0184` (#560): criterion 3's witness never checked that a cut names its
  bound, so a message naming neither bound survived.
  **Bucket 1**, `witness`. **Landed:** a review commit on #560.
- `SA-0184` (#560): the wall's rate lost its measured source and the floor
  lost its reason.
  **Bucket 2**, measured beats reasoned. **Landed:** a review commit on #560.
- `SA-0184` (#560): the library's hour and the `max_turns` default are each
  spelled in two places.
  **Bucket 2**, one source. **Open:** item b-30bbd7.
- `SA-0150` (#561): criterion 2's witness drove the bad bases through the
  helper, so a `run_task` that swallowed the read error survived.
  **Bucket 1**, `witness`. **Landed:** a review commit on #561.
- `SA-0150` (#561): criterion 1's witness never read two of the event's
  ceilings, so the caller's values survived.
  **Bucket 1**, `witness`. **Landed:** a review commit on #561.
- `SA-0150` (#561): an unparseable first text raised out of `run_task`
  instead of refusing.
  **Bucket 3**, correctness. **Landed:** a review commit on #561.
- `SA-0150` (#561): `_CEILING_FIELDS` restated `events.Ceiling`, and a trimmed
  docstring lost why the event is emitted in `run_task`.
  **Bucket 2**, one source. **Landed:** a review commit on #561.
- `SA-0186` (#562): the resolver let any dead newest task unstack a child over
  an older pushed row. REBUT argued it from the spec and the lens withdrew.
  **No bucket**, a rebuttal from a spec contradiction wins. **Landed:** a
  review commit on #562, on the operator's rule. **Open:** item b-ab4b33.
- `SA-0186` (#562): criterion 2's witness never read its own line's text or
  step.
  **Bucket 1**, `witness`. **Landed:** a review commit on #562.
- `SA-0186` (#562): two comments cited `DESIGN.md` §4.2.1 for rules it does not
  state, and a docstring described only one path.
  **Bucket 3**, contract. **Landed:** a review commit on #562.
- `SA-0186` (#562): the scheduler's comment and §4.2.1 no longer match the
  resolver.
  **Bucket 2**, the design documents. **Open:** item b-710086.
- `SA-0176` (#563): the writer prompt named one gate where two block, and left
  out `risk: elevated`.
  **Bucket 3**, contract. **Landed:** a review commit on #563. The review
  prompt keeps the same wording. **Open:** item b-5ec5c5.
- `SA-0176` (#563): three docstrings said more than the code does.
  **Bucket 3**, contract. **Landed:** a review commit on #563.
- `SA-0185` (#564): the witnesses read the rate as a substring, missed
  "changed tokens", took a field name for an estimate, and let a later
  sentence count in tokens.
  **Bucket 1**, `witness`. **Landed:** a review commit on #564.
- `SA-0160` (#565): the re-ask witness checked its prompt by prefix and
  suffix, so a re-ask that dropped the error survived.
  **Bucket 1**, `witness`. **Landed:** a review commit on #565. The review's
  own re-ask witness has the same hole. **Open:** item b-64e40c.
- `SA-0160` (#565): a repair split a sentence to pass `prose` and left a false
  comment on the writer's timeout.
  **Bucket 1**, `prose`. **Landed:** a review commit on #565.
  **Open:** item b-ad1285.
- `SA-0160` (#565): the tests copied their setup and did not table their
  rows, as the spec asked.
  **Bucket 2**, one source. **Landed:** a review commit on #565, on the
  operator's call.
- `SA-0160` (#565): an unannotated helper hid a type mismatch from `types`.
  **Bucket 1**, `types`. **Landed:** one helper pattern, on the operator's
  call. **Open:** item b-713e90.
- `SA-0164` (#566): four witnesses left the writer's layer, a no-writer route,
  the tagged text and `--repo` unasserted.
  **Bucket 1**, `witness`. **Landed:** a review commit on #566.
- `SA-0164` (#566): the review prompt said the queued file changed, and three
  docstrings called a `witness` concern lone.
  **Bucket 3**, contract. **Landed:** a review commit on #566.
- `SA-0164` (#566): the tests restated the rig and doubles the file already
  holds.
  **Bucket 2**, one source. **Landed:** a review commit on #566, on the
  operator's call.
- `SA-0164` (#566): the `revise` type, the budget sum and a phase name are each
  restated.
  **Bucket 2**, one source. **Open:** item b-74e564.

## 2026-09-29, `SA-0187` to `SA-0192` (the spec loop's run 21, #574 to #581)

- `SA-0187` (#574): criterion 2's witness passed a renderer keyed on
  `preserves`, since its one listing criterion was also its one `preserves`
  one.
  **Bucket 1**, `witness`. **Landed:** a review commit on #574.
- `SA-0187` (#574): `tests/test_context.py` read a new constant at import, so
  the file failed to collect at base and `revert` checked no witness.
  **Bucket 1**, `revert`. **Open:** item b-cf832a.
- `SA-0187` (#574): the implement prompt forbade running only the wrong
  versions a spec's notes list, not those under each witness.
  **Bucket 2**, the implementer's standing text. **Landed:** step 5's edit to
  `implement.md`, on the operator's call.
- `SA-0187` (#574): a docstring named a file nothing writes, and the new
  prompt listed its sections out of order.
  **Bucket 3**, contract. **Landed:** a review commit on #574.
- `SA-0190` (#576): criterion 4's witness read a container name that outlives
  teardown, so a session asked after it survived.
  **Bucket 1**, `witness`. **Landed:** a review commit on #576.
- `SA-0190` (#576): criterion 2's witness checked five fields of the blocker,
  not the whole of it.
  **Bucket 1**, `witness`. **Landed:** a review commit on #576.
- `SA-0190` (#576): a leftover alias restated a parameter, and a comment
  cited the wrong criterion's witness.
  **Bucket 2**, one source. **Landed:** a review commit on #576.
- `SA-0190` (#576): wrong-version summaries say "mutant", and wrong versions
  run under the criterion-probe helper's name.
  **Bucket 2**, `CONTEXT.md`'s vocabulary. **Open:** item b-84d4f8.
- `SA-0188` (#577): a quote check that folded case passed both witnesses.
  **Bucket 1**, `witness`. **Landed:** a review commit on #577.
- `SA-0188` (#577): two more docstrings described a two-valued verdict, and a
  comment gave the host the critic's verb.
  **Bucket 3**, contract. **Landed:** a review commit on #577.
- `SA-0188` (#577): a test copied two helpers the file defines, and a
  constant's name said the opposite of its value.
  **Bucket 2**, one source. **Landed:** a review commit on #577.
- `SA-0188` (#577): `DESIGN.md` §4.1 and §5.6 still gave the verdict two
  values.
  **Bucket 2**, the design record. **Landed:** step 5's hand edit.
- `SA-0189` (#579): the fourth-lens witness caught a default `expect` only by
  `TypeError`, never by an assertion.
  **Bucket 1**, `witness`. **Landed:** a review commit on #579.
- `SA-0189` (#579): no witness pinned `expect` as positional.
  **Bucket 1**, `witness`. **Landed:** a review commit on #579.
- `SA-0189` (#579): one check used two constants, new prose said bare "run"
  and "pass", and a docstring restated a signature.
  **Bucket 2**, one source. **Landed:** a review commit on #579.
- `SA-0189` (#579): a fixture declares no recorded lens set, so a truncated
  recorded run still calibrates.
  **No bucket**, it names a field that does not exist. **Open:** item
  b-6d43da.
- `SA-0191` (#580): criterion 3's witness read only the remit, so a worktree
  `CLAUDE.md` instruction elsewhere passed the suite.
  **Bucket 1**, `witness`. **Landed:** a review commit on #580.
- `SA-0191` (#580): no test drove a conventions finding through `run_review`,
  so one filed under another lens survived.
  **Bucket 1**, `witness`. **Landed:** a review commit on #580.
- `SA-0191` (#580): two comments still counted three lenses and seven turns,
  far from any hunk.
  **Bucket 3**, the conventions lens. **Landed:** a review commit on #580.
  The lens asks of each hunk only, which item b-78ccc7 tracks.
- `SA-0191` (#580): `DESIGN.md` §5.3, §5.5.1 and the roadmap still counted
  three lenses.
  **Bucket 2**, the design record. **Landed:** step 5's hand edit.
- `SA-0192` (#581): criterion 2's witness expected the constant it tested, so
  any wording passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #581. Item
  b-5b1f8a asks a gate to refuse the pattern.
- `SA-0192` (#581): the lens withdrew a real `preserves` probe blocker as
  outside the diff.
  **Bucket 1**, `witness`. **Landed:** a review commit on #581. Item b-cd5fd2
  keeps REBUT from arguing such a blocker away.
- `SA-0192` (#581): the block said no `CLAUDE.md` stood while serving a blank
  one.
  **Bucket 3**, contract. **Landed:** a review commit on #581, on the
  operator's call.
- `SA-0192` (#581): the three other prompts hand over "a constant or helper",
  where the conventions remit says "a type, constant or helper".
  **Bucket 3**, the conventions lens. **Open:** item b-78ccc7.

## 2026-09-29, `SA-0193` to `SA-0195` (the spec loop's run 22, #596 to #600)

- `SA-0193` (#596): a guard matching the host's text anywhere in a claim
  passed both witnesses, where the spec says the claim starts with it.
  **Bucket 1**, `witness`. **Landed:** a review commit on #596. Step 1b had
  named it as a note.
- `SA-0193` (#596): a test docstring gave the lens the implementer's
  argument.
  **Bucket 3**, the conventions lens. **Landed:** a review commit on #596.
- `SA-0194` (#598): the `preserves` witness anchored through a shared
  parameter, so it stayed green with the renamed name dropped. The host filed
  it, and the lens withdrew it after REBUT.
  **Bucket 1**, `witness`. **Landed:** a review commit on #598. Item b-cd5fd2
  closes the withdrawal once #596 merges.
- `SA-0194` (#598): a renamed path adds its file extension to the diff's
  tokens, so a line naming another `.py` file anchors.
  **Bucket 3**, the correctness lens. **Open:** item b-2dd65f.
- `SA-0195` (#600): a new test helper restated the bullet parser beside it.
  **Bucket 3**, the conventions lens. **Landed:** a review commit on #600.
  REVIEW ran main's conventions prompt, not the branch's (b-66d1c3).
- `SA-0195` (#600): a test docstring kept the wording the change removed.
  **Bucket 3**, the conventions lens. **Landed:** a review commit on #600.
- `SA-0195` (#600): two declared mutants died on a `ValueError`, not an
  assertion.
  **Bucket 1**, `witness`. **Landed:** a review commit on #600.

## 2026-09-30, `SA-0196`, `SA-0161`, `SA-0173` and `SA-0165` (the spec loop's run 23, #608 to #622)

- `SA-0196` (#608): a walk following only `depends_on[0]` at either loop
  passed, because each ancestor had a second route.
  **Bucket 1**, `witness`. **Landed:** a review commit on #608.
- `SA-0196` (#608): dropping the not-a-list check passed, since a dict
  iterates to a string key the entry check rejects.
  **Bucket 1**, `witness`. **Landed:** a review commit on #608.
- `SA-0196` (#608): a `findings.json` that is not UTF-8 raised rather than
  printing the none-recorded line.
  **Bucket 3**, adequacy. **Landed:** a review commit on #608.
- `SA-0196` (#608): a comment called `EXHAUSTED` a halt, SKILL.md named a
  report it never defines, and a test imported `json` under an alias.
  **Bucket 2**, `CONTEXT.md`'s vocabulary. **Landed:** a review commit on #608.
- `SA-0196` (#608): `record` and `jev --kind cell` anchor staleness
  differently, and a null lens name prints `None`.
  **Bucket 3**, contract. **Open:** item b-a09d30.
- `SA-0161` (#610): the reset session's charge, the prompt's budget line and
  an errored attempt's subtype were each unasserted.
  **Bucket 1**, `witness`. **Landed:** a review commit on #610.
- `SA-0161` (#610): `_read_head` turned a mirror read's `GitError` into an
  absent file, so a broken read pooled a finding as a stale probe.
  **Bucket 2**, `error` is not `fail`. **Landed:** a review commit on #610.
  **Open:** item b-00534f, for the same copy in `qualify.py`.
- `SA-0161` (#610): four messages said bare "writer", one "errored", one
  "exhausted" and one "checkout".
  **Bucket 1**, `terms`, whose table holds none of them. **Landed:** a review
  commit on #610.
- `SA-0161` (#610): a docstring said `_diff` reads no `.git/config`, a test
  bound a variable only to delete it, and a test's name said the opposite of
  its assertions.
  **Bucket 3**, contract. **Landed:** a review commit on #610.
- `SA-0161` (#610): the attempt charge is a third inline copy, and two
  modules diff one layer under different pins.
  **Bucket 2**, one source. **Open:** item b-979dbe.
- `SA-0173` (#618): a build holding `writer_usd` in the task loop only when
  `follow_ups` is given passed the writer-share witness.
  **Bucket 1**, `witness`. **Landed:** a review commit on #618.
- `SA-0173` (#618): a docstring named a spec never minted where the witness
  mints it, and a comment narrated which mutant fails which assertion.
  **Bucket 2**, `CLAUDE.md`'s comment rule. **Landed:** a review commit on
  #618.
- `SA-0165` (#622): the follow-up witness never asserted the writer's
  session, its cell's `gates_dir` or its container.
  **Bucket 1**, `witness`. **Landed:** a review commit on #622.
- `SA-0165` (#622): group `A` was pooled whole before the raise, so two
  pooling cuts passed both rounds.
  **Bucket 1**, `witness`. **Landed:** a review commit on #622.
- `SA-0165` (#622): two docstrings said a raise pools what the walk never
  reached, which holds only after `qualify` returns.
  **Bucket 3**, contract. **Landed:** a review commit on #622.

## 2026-10-01, `SA-0162` and `SA-0151` (the spec loop's run 24, #626 and #628)

Both cells ended `EXHAUSTED` in REVIEW and were adopted by hand. The in-cell
critic's own blockers are not listed here. Each line below is a seat finding
the critic did not raise.

- `SA-0162` (#626): criterion 6's order carried no `touches`, so checking
  every spec of the order passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #626.
- `SA-0162` (#626): `_stack_open_prs` copied `_print_scan_gaps`' two note
  lines instead of calling it.
  **Bucket 3**, conventions. **Landed:** a review commit on #626.
- `SA-0162` (#626): comments called a spec review's route a "verdict", the
  critic's word at REBUT.
  **Bucket 1**, `terms` has no rule for it. **Open.**
- `SA-0162` (#626): the `run_stack_batch` docstring said the end review waits
  for `DRAINED`, and three comments still named `run_batch`.
  **Bucket 3**, contract. **Landed:** a review commit on #626.
- `SA-0162` (#626): the tests rebuilt `AdvancingClock` as `_MutableClock`.
  **Bucket 3**, conventions. **Landed:** a review commit on #626.
- `SA-0162` (#626): a refused revised spec of the order gets no task state.
  **Bucket 3**, contract. **Open:** b-3590be.
- `SA-0151` (#628): criterion 3's witness never read the batch id `finish`
  received.
  **Bucket 1**, `witness`. **Landed:** a review commit on #628.
- `SA-0151` (#628): dropping the path pattern's end anchor passed criterion
  2, a build that writes outside `.saffron/specs/`.
  **Bucket 1**, `witness`. **Landed:** a review commit on #628.
- `SA-0151` (#628): two test docstrings cited `SA-0171`, which no spec is.
  **Bucket 1**, no gate reads cited spec ids. **Open.**
- `SA-0151` (#628): `finish.py` restated the ledger's path pattern, more
  loosely, and `cli.py`'s git runner, unchecked.
  **Bucket 3**, conventions. **Landed:** a review commit on #628.
- `SA-0151` (#628): `_stack_finish`'s docstring said every raise is
  swallowed. It catches two types.
  **Bucket 3**, contract. **Landed:** a review commit on #628.
- `SA-0151` (#628): `commit_finish` drops parse failures, and it writes
  through a symlink a cell committed.
  **Bucket 3**, correctness. **Open:** b-3d2aa1 and b-8d654b.
- `SA-0162` and `SA-0151`: the batch id read three ways, and the layer query
  and git runner restated.
  **Bucket 3**, conventions. **Open:** b-115f9b.
- `SA-0174` (#630): criterion 1's witness put no finding on another batch's
  follow-up, so reading every batch's follow-ups passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #630.
- `SA-0174` (#630): the comment over `FINDINGS_NAME` named the end review and
  `SA-0151` as its writer, and two docstrings left out a case they cover.
  **Bucket 3**, contract. **Landed:** a review commit on #630.

## 2026-10-02, `SA-0177` and `SA-0167` (the spec loop's run 25, #636 and #638)

- `SA-0177` (#636): the last step and the third fold read `head_sha` alone,
  though the claim is the row's whole write.
  **Bucket 1**, `witness`. **Landed:** a review commit on #636.
- `SA-0177` (#636): the witness carried nine bare `# 1.` to `# 9.` comments
  that named no why and pointed at the spec's step numbers.
  **Bucket 3**, conventions. **Landed:** a review commit on #636.
- `SA-0177` (#636): the `_apply` comment said the row "files" under the batch,
  where the diff uses "filed under" for the task key.
  **Bucket 3**, conventions. **Landed:** a review commit on #636.
- `SA-0167` (#638): a comment REBUT left said `SA-0170` reads the pushed line
  by its spelling. `SA-0170` matches `finish.PUSHED`.
  **Bucket 3**, contract. **Landed:** a review commit on #638.
- `SA-0167` (#638): the prefix comment named every line of `publish_finish`,
  though its second line starts with neither prefix.
  **Bucket 3**, contract. **Landed:** a review commit on #638.
- `SA-0167` (#638): the plural helper `_pull` read as "pull request" in a
  module about pull requests.
  **Bucket 3**, conventions. **Landed:** a review commit on #638.
- `SA-0167` (#638): the publish-stopped loop gave `KeyError` an empty label
  and asserted its line in a separate branch.
  **Bucket 3**, conventions. **Landed:** a review commit on #638.
- `SA-0167` (#638): an existing finishing branch drops the worktree removal's
  error, so a leftover worktree goes unreported.
  **Bucket 3**, correctness. **Open:** b-7430c1.

## 2026-10-03, `SA-0170`, `SA-0183` and `SA-0152` (the spec loop's run 26, #647, #648 and #650)

- `SA-0170` (#647): the repo-bound runner's witness ran with `--repo` equal
  to the process's own directory, so a runner using `Path.cwd()` passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #647.
- `SA-0170` (#647): only exit 1 was driven as a refused link, so a check of
  `returncode == 1` passed and would read gh-stack's exit 9 as linked.
  **Bucket 1**, `witness`. **Landed:** a review commit on #647.
- `SA-0170` (#647): the exit-127 case asserted its lines but not its `gh`
  call, which the spec's notes require of every case.
  **Bucket 3**, adequacy. **Landed:** a review commit on #647.
- `SA-0170` (#647): `_finish_gh`'s docstring gave a reason for `GH_REPO`
  that names no fact, where the measured exit 4 is the reason.
  **Bucket 3**, conventions. **Landed:** a review commit on #647.
- `SA-0170` (#647): no test drives a commit raise other than `GitError` or
  `ValueError`, so widening the `except` to `Exception` passes.
  **Bucket 1**, `witness`. **Open:** b-cc8099.
- `SA-0170` (#647): `GhRunner` is defined three times, word for word.
  **Bucket 3**, conventions. **Open:** b-81e109.
- `SA-0152` (#650): a layer's section left out its state and position, though
  the criterion asks for every field of the layer.
  **Bucket 3**, correctness. **Landed:** a review commit on #650.
- `SA-0152` (#650): REBUT moved `TE-4` to the position equal to its index, so
  a renderer numbering layers by index passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #650.
- `SA-0152` (#650): the order entries were asserted one by one, so a
  reversed order passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #650.
- `SA-0152` (#650): no assertion read the batch id or a layer's spec id, so
  a renderer dropping either passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #650.
- `SA-0152` (#650): the order and the outcomes were bare text inside `<ul>`,
  which a browser runs together into one line.
  **Bucket 3**, correctness. **Landed:** a review commit on #650.
- `SA-0152` (#650): the view restated the end-review lens names, the header
  count and a wrong item number, where `end_review.py` and `index.py` hold
  them.
  **Bucket 3**, conventions. **Landed:** a review commit on #650.
- `SA-0152` (#650): the page prints a per-lens term, `not_reached`, for a
  layer whose Spec lens reviewed.
  **Bucket 3**, conventions. **Open:** b-466005.

## 2026-10-03, `SA-0197`, `SA-0198` and `SA-0199` (the spec loop's run 27, #659, #662 and #670)

- `SA-0197` (#659): the refusal witness never read the exit code, so a
  stderr refusal exiting 1 passed for argparse's usage exit.
  **Bucket 1**, `witness`. **Landed:** a review commit on #659.
- `SA-0197` (#659): only a missing batch tree was driven, so `exists()` in
  place of `is_dir()` passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #659.
- `SA-0197` (#659): the directory present at the start held no log, so a
  filter skipped for a log holding lines at the start passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #659.
- `SA-0197` (#659): two docstrings claimed a shared fixture and an offset for
  late joiners that the code does not have.
  **Bucket 3**, conventions. **Landed:** a review commit on #659.
- `SA-0197` (#659): `CLAUDE.md` and `DESIGN.md` still describe `saffron watch`
  as following one spec's log.
  **Bucket 3**, conventions. **Open:** b-348114.
- `SA-0198` (#662): no ledger held nine to nineteen settled tasks, so the
  count boundary could move anywhere in that range.
  **Bucket 1**, `witness`. **Landed:** a review commit on #662.
- `SA-0198` (#662): the tie-break's kill rested on SQLite scanning tied rows
  by ascending rowid.
  **Bucket 1**, `witness`. **Landed:** a review commit on #662.
- `SA-0198` (#662): the test spelled the seven settled names twice, against
  its own docstring.
  **Bucket 3**, conventions. **Landed:** a review commit on #662.
- `SA-0198` (#662): the header key is spelled by hand at each page writer.
  **Bucket 3**, conventions. **Open:** b-2944c9.
- `SA-0198` (#662): `SETTLED_STATES` has no vocabulary test or ontology class.
  **Bucket 1**, a vocabulary test. **Open:** b-b2fffe.
- `SA-0199` (#670): the `ORPHANED` row was checked on three fields, so a row
  that changed its attempts, note or link passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #670.
- `SA-0199` (#670): stored rows were compared on state and three fields, so
  a rewrite that lost attempts or concerns passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #670.
- `SA-0199` (#670): the notes' no-change call on repo `r` was dropped, so a
  write whenever the repo has rows passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #670.
- `SA-0199` (#670): the empty-directory check passed a directory that did not
  exist, so a lock taken in an existing one passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #670.
- `SA-0199` (#670): every failing write raised `OSError`, so either catch in
  `run_task` narrowed to `OSError` passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #670.
- `SA-0199` (#670): the raising `orphan_rows` stub raised `OSError`, so the
  scan's catch narrowed to it passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #670.
- `SA-0199` (#670): no criterion pinned the `ORPHANED` write's header or its
  printed line on failure, though the spec body asks for both.
  **Bucket 1**, `witness`. **Landed:** a review commit on #670.
- `SA-0199` (#670): a comment cited `DESIGN.md` §6 for a rule §6 does not
  state.
  **Bucket 3**, conventions. **Landed:** a review commit on #670.
- `SA-0199` (#670): a new test factory splatted a dict into `QueueLine`,
  where the typed `line()` already exists.
  **Bucket 3**, conventions. **Landed:** a review commit on #670.
- `SA-0199` (#670): a comment named a repeated repair the case does not
  drive, and an inner `_rows` shadowed the module's.
  **Bucket 3**, conventions. **Landed:** a review commit on #670.
- `SA-0199` (#670): `DESIGN.md:1277` calls the end-of-task line a verdict,
  which `CONTEXT.md` avoids.
  **Bucket 3**, conventions. **Open:** b-348114.

## 2026-10-05, `SA-0200` to `SA-0204` (the spec loop's run 28, #673 to #678)

- `SA-0201` (#673): criterion 3's witness never read the task row, so a
  mutant that split the ledger state from the outcome survived.
  **Bucket 1**, `witness`. **Landed:** a review commit on #673.
- `SA-0201` (#673): `_is_layer`'s docstring said `RATE_LIMITED` and
  `PROVIDER_UNREACHABLE` return before it runs. `record_layer` calls it for
  every outcome.
  **Bucket 3**, conventions. **Landed:** a review commit on #673.
- `SA-0201` (#673): the comment on the started set named no state.
  **Bucket 3**, conventions. **Landed:** a review commit on #673.
- `SA-0200` (#674): the witness never checked that a missing measured id is
  named, so two probes survived.
  **Bucket 1**, `witness`. **Landed:** a review commit on #674.
- `SA-0202` (#675): a re-prompt without `EXTRACTION_PROMPT` passed the
  re-prompt witness.
  **Bucket 1**, `witness`. **Landed:** a review commit on #675.
- `SA-0202` (#675): no test drove `_cell`'s escaping of the wrong-version
  line.
  **Bucket 1**, `witness`. **Landed:** a review commit on #675.
- `SA-0202` (#675): `run_wrong_versions` restates `run_lens`'s re-prompt line
  for line.
  **Bucket 3**, conventions. **Open:** b-708c8a.
- `SA-0203` (#676): a REBUT session the SDK cut at the cap never marked the
  cap refused, so the task halted at `REBUTTING`. `SA-0204`'s parent-branch
  spec review found it.
  **Bucket 3**, correctness. **Landed:** a review commit on #676.
- `SA-0203` (#676): no witness drove the cap's `remaining <= 0` boundary.
  **Bucket 1**, `witness`. **Landed:** a review commit on #676.
- `SA-0203` (#676): the `Budget` docstring's rewrite lost why its field is
  typed, and stated history that is false.
  **Bucket 3**, conventions. **Landed:** a review commit on #676.
- `SA-0203` (#676): the notes turn's budget check still prints a stopping
  line before a REBUT that runs.
  **Bucket 3**, correctness. **Open:** b-444bed.
- `SA-0204` (#678): criterion 2's witness never read the row's `pushed_sha`, so
  a package that wrote none passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #678.
- `SA-0204` (#678): five citations named `SA-0210`, which does not exist.
  **Bucket 3**, conventions. **Landed:** a review commit on #678.
- `SA-0203` and `SA-0204` (#676, #678): three sentences in forbidden files
  still say only `READY_FOR_REVIEW` is packaged.
  **Bucket 3**, conventions. **Open:** b-edcab7.

## 2026-10-05, `SA-0205` to `SA-0208` (stage 2's stack batches 13 and 14, #687, #689, #696 and #697)

The end review raised nothing on any of the four layers. Every line here is a
seat finding the in-cell critic and the end review both passed.

- `SA-0208` (#687): only two of six phases held more than one closed attempt,
  so a phase-specific first or last pick read the right peak elsewhere.
  **Bucket 1**, `witness`. **Landed:** a review commit on #687.
- `SA-0208` (#687): the phase table's docstring justified a call-time read by
  a test's monkeypatch.
  **Bucket 3**, conventions. **Landed:** a review commit on #687.
- `SA-0205` (#689): the batch witness drove single model names, so either
  `run_stack_batch` site could keep the first of a joined value.
  **Bucket 1**, `witness`. **Landed:** a review commit on #689.
- `SA-0205` (#689): the runner witness sent no name near `<synthetic>` that
  must be kept, so a wider skip passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #689.
- `SA-0205` (#689): comments and test labels used bare "run" for one turn,
  copied from the spec's own prose.
  **Bucket 3**, conventions. **Landed:** a review commit on #689. The spec
  side is filed with the stage's backlog.
- `SA-0205` (#689): a comment said every field falls back to `None` with no
  attempt, though three fall back to `"error"`, 0 and 0.0.
  **Bucket 3**, conventions. **Landed:** a review commit on #689.
- `SA-0206` (#696): the floor witness priced no `thinking` or `tool_use`
  event, the kinds that carry most counts, so dropping both passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #696.
- `SA-0206` (#696): a comment said a result's usage was priced by the caller.
  No caller prices it, and its counts are cumulative over the turn.
  **Bucket 3**, conventions. **Landed:** a review commit on #696.
- `SA-0206` (#696): a test docstring said a ledger without the new column
  keeps recording turns. Its `close_attempt` raises on the missing column.
  **Bucket 3**, conventions. **Landed:** a review commit on #696.
- `SA-0207` (#697): every undeclared baseline result had no tool, so a filter
  on `result.tool` passed for the declared-gate filter.
  **Bucket 1**, `witness`. **Landed:** a review commit on #697.

## 2026-10-07 — `SA-0220` to `SA-0224` (spec loop run 30, stack #722 to #735)

- `SA-0220` (#722): two comments cited `DESIGN.md` §5.6 and §3 for the tier
  and the head count, which §4.1 defines.
  **Bucket 3**, conventions. **Landed:** a review commit on #722.
- `SA-0220` (#722): a moved schema comment lost its null meaning and the
  measured SQLite reason it sits below the last column.
  **Bucket 3**, conventions. **Landed:** a review commit on #722.
- `SA-0221` (#724): no test pinned `CellSpec.declared_risk`'s null default,
  so a `standard` default passed every witness.
  **Bucket 1**, `witness`. **Landed:** a review commit on #724.
- `SA-0222` (#731): the fold witness left `updated_at` out of its columns, so
  a `task_state` fact timed at the run's start passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #731.
- `SA-0222` (#731): every fixture attempt held a null `model`,
  `terminal_reason` and floor, so dropping any of them passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #731.
- `SA-0222` (#731): `migrated` and `refused` were compared sorted, so a
  reversed source order passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #731. Open:
  b-20043f, since #733 repeated it.
- `SA-0222` (#731): no held fact differed in `batch_key` alone, so a compare
  of kind, time and payload passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #731.
- `SA-0222` (#731): an exhausted package's state was derived from `pr_url`,
  so its fact claimed `READY_FOR_REVIEW`.
  **Bucket 3**, correctness. **Landed:** a review commit on #731, by the
  operator's choice.
- `SA-0222` (#731): the module docstring named a `task_policy` fact no spec
  writes, and cited the record design's sections as bare numbers.
  **Bucket 3**, conventions. **Landed:** a review commit on #731.
- `SA-0223` (#733): the fold witness never read the `gate_results` or
  `failures` rows it rebuilt, so a null summary or duration passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #733.
- `SA-0223` (#733): `migrated` and `refused` were compared sorted again, one
  layer after #731's seats found the same hole.
  **Bucket 1**, `witness`. **Open:** b-20043f.
- `SA-0223` (#733): the doubled-attempt refusal was checked for its phase
  only, so a reason with no attempt number passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #733.
- `SA-0223` (#733): three docstrings claimed what the code lacks, among them
  a null message that `identity` would raise on.
  **Bucket 3**, conventions. **Landed:** a review commit on #733.
- `SA-0223` (#733): eleven comments cited the spec's "problem N" numbering,
  which means nothing once the spec retires.
  **Bucket 2**, `CLAUDE.md`. **Landed:** a review commit on #733.
- `SA-0223` (#733): the spec named five test helpers absent at its base.
  **No bucket**. **Open:** b-cd41ac.
- `SA-0224` (#735): the command witness filtered its output by prefix, so a
  stray line passed "nothing else".
  **Bucket 1**, `witness`. **Landed:** a review commit on #735.
- `SA-0224` (#735): no origin held another writer's prefix, so refusing every
  held key passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #735.
- `SA-0224` (#735): `_migrate`'s docstring sent a declined push to exit 2,
  while the code reports it per task and exits 1.
  **Bucket 3**, conventions. **Landed:** a review commit on #735.
- `SA-0223` and `SA-0224` (#733, #735): both landed near twice their measured
  estimates and over the size ceiling, and `size` only advised at `standard`.
  **Bucket 1**, `size`. **Open:** b-fbd181. The operator kept both.
- Run 30: `terms` failed on `main` for a docstring the gate began reading,
  and no check ran it over the tree.
  **Bucket 1**, `terms`. **Landed:** #720. **Open:** b-1e106d.

## 2026-10-08 — `SA-0226`, `SA-0225`, `SA-0228` (spec loop run 31, #745, #746, #747)

- `SA-0226` (#745): the witness compared `spec_findings` rows and never the
  `spec_finding` facts, so facts left raw passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #745. **Open:**
  b-20043f.
- `SA-0226` (#745): an annotation-only import loaded the cell runtime and the
  phases into every ledger reader.
  **Bucket 3**, conventions. **Landed:** a review commit on #745.
- `SA-0226` (#745): two comments used bare "round", which `CONTEXT.md` avoids.
  **Bucket 1**, `terms`, whose table lacks the word. **Landed:** a review
  commit on #745.
- `SA-0225` (#746): both line-count witnesses drove added-only and never
  removed-only, so a removed guard needing added passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #746. **Open:**
  b-20043f.
- `SA-0225` (#746): the rename re-keyed `prose`'s docstring hit, and the cell
  joined two lines to slip under it.
  **Bucket 1**, `prose`. **Landed:** a review commit on #746. **Open:**
  b-8acb05.
- `SA-0225` (#746): a comment named the wrong function, a second "Minted"
  sat outside a stack batch, and a comment contradicted its list.
  **Bucket 3**, conventions. **Landed:** a review commit on #746.
- `SA-0228` (#747): every fixture row lacked turns, cost and wall time on the
  same attempts, so a cell reading another column's count passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #747. **Open:**
  b-20043f.
- `SA-0228` (#747): a float sum read back through `repr` passed, since every
  fixture sum had an exact `repr`.
  **Bucket 1**, `witness`. **Landed:** a review commit on #747.
- `SA-0228` (#747): the fixture comment gave a reason for its costs that
  measured false as worded.
  **Bucket 3**, conventions. **Landed:** a review commit on #747.

## 2026-10-09, `SA-0227` to `SA-0255` (spec loop run 32, stack #777 to #790)

- `SA-0230` (#777): the budget-cap witness set both fields, so an `and` for
  the `or`, or either clause deleted, passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #777.
- `SA-0230` (#777): two comments kept claims the diff made false, and a third
  said "now".
  **Bucket 3**, conventions. **Landed:** a review commit on #777.
- `SA-0231` (#778): dropping the verdict-error fallback after the cut line
  passed every witness.
  **Bucket 1**, `witness`. **Landed:** a review commit on #778.
- `SA-0231` (#778): the helper docstring the spec named stayed false, and the
  cut-short predicate was spelled twice.
  **Bucket 3**, conventions. **Landed:** a review commit on #778.
- `SA-0232` (#779): the retry witness never read the retried volume, the
  print's order, the kept lost+found or the full message.
  **Bucket 1**, `witness`. **Landed:** a review commit on #779.
- `SA-0232` (#779): a seed that timed out after printing the fetch marker was
  retried.
  **Bucket 3**, the correctness lens. **Landed:** a review commit on #779.
- `SA-0232` (#779): four docstrings and comments went stale, cited a test
  double as the reason, or said "attempts" for seed runs.
  **Bucket 3**, conventions. **Landed:** a review commit on #779.
- `SA-0227` (#781): the seed-id witness never ordered two numbers of
  different widths, and its oracle slugged with the code under test.
  **Bucket 1**, `witness`. **Landed:** a review commit on #781.
- `SA-0227` (#781): `open_attempt`'s docstring omitted two callers, and two
  texts named a command absent at that head.
  **Bucket 3**, conventions. **Landed:** a review commit on #781.
- `SA-0229` (#782): the draft review's sentence was asserted through the
  constant the code sends, so a rewrite passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #782.
- `SA-0229` (#782): the help text inverted `DESIGN.md` §3.4, and the cell
  hoisted literals the spec said to leave inline.
  **Bucket 3**, conventions. **Landed:** a review commit on #782.
- `SA-0234` (#783): the `GATE_ERROR` on a `CellRuntimeError` from `review`
  had no witness.
  **Bucket 1**, `witness`. **Landed:** a review commit on #783.
- `SA-0234` (#783): four comments misstated which raises miss, and a
  docstring said "retries".
  **Bucket 3**, conventions. **Landed:** a review commit on #783.
- `SA-0234` (#783): a PACKAGE raise after `READY_FOR_REVIEW` is offered
  again, so the whole cell is paid twice. The operator kept it.
  **No bucket**. **Open:** b-883f74.
- `SA-0237` (#784): a witness docstring claimed the host-driven seed reads a
  real seed's environment, and two texts pinned a fact to the base.
  **Bucket 3**, conventions. **Landed:** a review commit on #784.
- `SA-0238` (#785): two helper docstrings miscounted the seeded paths, and a
  witness docstring said "still".
  **Bucket 3**, conventions. **Landed:** a review commit on #785.
- `SA-0239` (#786): a docstring said "the checkout", which Worktree avoids,
  and `terms` passed it.
  **Bucket 1**, `terms`, whose table lacks the phrase. **Landed:** a review
  commit on #786. **Open:** b-4b386f.
- `SA-0239` (#786): the module docstring and the refusal misstated what
  refuses the write.
  **Bucket 3**, conventions. **Landed:** a review commit on #786.
- `SA-0240` (#787): the aborted leg's head added no advisory failure over
  base, and the size leg never read its code.
  **Bucket 1**, `witness`. **Landed:** a review commit on #787.
- `SA-0240` (#787): the body called every advisory gate advisory "at this
  risk tier", the spec's own words. The operator approved new ones.
  **Bucket 3**, conventions. **Landed:** a review commit on #787.
- `SA-0246` (#788): the crash witness accepted any pending state, and no case
  put a column in both mappings.
  **Bucket 1**, `witness`. **Landed:** a review commit on #788.
- `SA-0246` (#788): a comment cited the wrong item, and another stated an
  unmeasured `gh` failure as fact.
  **Bucket 3**, conventions. **Landed:** a review commit on #788.
- `SA-0255` (#790): the hook's files pattern missed the gate's own wrapper,
  and nothing pinned it.
  **Bucket 1**, `witness`. **Landed:** two review commits on #790.
- `SA-0255` (#790): the hook's preamble ran three lines with a semicolon,
  and no gate reads a YAML comment.
  **Bucket 1**, `prose`. **Landed:** a review commit on #790. **Open:**
  b-7f105f.
- `SA-0255` (#790): the test module copied a sibling's `revert` reason that
  is false here.
  **Bucket 3**, conventions. **Landed:** a review commit on #790. **Open:**
  b-a99c76.
- `SA-0233` (#780): the never-entered mutator's raise was swallowed, so its
  witness could not fail.
  **Bucket 1**, `witness`. **Landed:** a review commit on #780.
- `SA-0233` (#780): two docstrings overclaimed what `expressed` and
  `refusal` cover.
  **Bucket 3**, conventions. **Landed:** a review commit on #780.
- `SA-0233` (#780): the new `refusal` key reused `CONTEXT.md`'s Refusal for a
  per-edit decision.
  **Bucket 1**, `terms`. **Landed:** the operator's `CONTEXT.md` sentence
  on #780.

## 2026-10-10, `SA-0235` to `SA-0252` (spec loop run 33, stack #793 to #802)

- `SA-0235` (#793): a pre-clean removed the container before the code under
  test did, so the removal witness passed with the removal deleted.
  **Bucket 1**, `witness`. **Landed:** a review commit on #793.
- `SA-0235` (#793): one witness checked only the labels of the state, resolver
  and route facts, so a wrong value passed. The timeout went unpinned.
  **Bucket 1**, `witness`. **Landed:** a review commit on #793.
- `SA-0235` (#793): the `Teardown` docstring used "facts" for events.
  **Bucket 1**, `terms`. **Landed:** a review commit on #793.
- `SA-0242` (#794): criterion 2's witness never drove a suite of one gate,
  so the inverted side survived.
  **Bucket 1**, `witness`. **Landed:** a review commit on #794.
- `SA-0242` (#794): the C4 docstring and the `describe()` comment stayed false,
  and item 160 was cited as resolved.
  **Bucket 3**, conventions. **Landed:** a review commit on #794.
- `SA-0242` (#794), `SA-0248` (#801): an argued blocker stood because the
  host judged its probe against the declared witness alone, and another test
  killed it.
  **Bucket 1**, `witness`. **Landed:** b-c9a913.
- `SA-0243` (#795): the PACKAGE double never read the row, so the spec's own
  first wrong version passed all seven cases.
  **Bucket 1**, `witness`. **Landed:** a review commit on #795.
- `SA-0243` (#795): four comments and docstrings were false on the raise path.
  **Bucket 3**, conventions. **Landed:** a review commit on #795.
- `SA-0243` (#795): two witnesses left a side untested, cut to fit the `size`
  ceiling.
  **Bucket 1**, `witness`. **Landed:** b-97357c.
- `SA-0243` (#795): the fold's spend subquery was written twice.
  **Bucket 3**, conventions. **Landed:** b-55186d.
- `SA-0244` (#796): the witness filtered events on `step == "refused"`, so an
  extra `Preflight` event after the refusal passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #796.
- `SA-0244` (#796): a hit with no socket list names no process.
  **Bucket 2**, judgement. **Landed:** b-dcf1ec.
- `SA-0250` (#797): an `events.py` comment the diff made false.
  **Bucket 3**, conventions. **Landed:** a review commit on #797.
- `SA-0251` (#798): the comment above `PR_PENDING_STATES` stayed false.
  **Bucket 3**, conventions. **Landed:** a review commit on #798.
- `SA-0251` (#798): a closed `EXHAUSTED` draft reports `head_moved` on every
  scan, and no witness drives it.
  **Bucket 1**, `witness`. **Landed:** b-b94076.
- `SA-0247` (#799): criterion 1's witness never checked an unprobed finding,
  so `filed_severity` defaulting to `severity` passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #799.
- `SA-0252` (#800): criterion 2's witness compared four option keys, so a
  wrong `permission_mode` passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #800.
- `SA-0252` (#800): criterion 1's docstring stated the inverted rule.
  **Bucket 3**, conventions. **Landed:** a review commit on #800.
- `SA-0248` (#801): the C1 AST check skipped a dotted attribute, and the C2
  stub check accepted any helper call.
  **Bucket 1**, `witness`. **Landed:** a review commit on #801.
- `SA-0249` (#802): a comment cited `CONTEXT.md`'s Attempt entry for the count
  it departs from.
  **Bucket 3**, conventions. **Landed:** a review commit on #802.

## 2026-10-11, `SA-0259` to `SA-0254` (spec loop run 34, #809 and stack #811 to #822)

- `SA-0259` (#809): the host filed two criterion-probe blockers under the
  adequacy lens, which errored, so neither reached REBUT.
  **No bucket**. **Landed:** a review commit on #809. **Open:** b-f7a591.
- `SA-0259` (#809): the route witness never asserted the section says the
  Write tool refuses, and drove no glob final component.
  **Bucket 1**, `witness`. **Landed:** a review commit on #809.
- `SA-0259` (#809): the prompt heading called the Write tool's denial a
  refusal, a word `CONTEXT.md` keeps for a task.
  **Bucket 1**, `terms`. **Landed:** a review commit on #809.
- `SA-0259` (#809): the prompt called "at any depth" measured, and a comment
  spelled the SDK version its constant holds.
  **Bucket 3**, conventions. **Landed:** a review commit on #809.
- `SA-0259` (#809): `_GLOB_CHARS` restated `saffron/scheduler.py`'s, which
  the spec forbade.
  **Bucket 3**, conventions. **Open:** b-54fee5.
- `SA-0245` (#811): the batch step compared against pytest's own `SIG_DFL`,
  so a reset to the default around `batch` passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #811.
- `SA-0245` (#811): the second-signal test never asserted its wrapper fired.
  **Bucket 1**, `witness`. **Landed:** a review commit on #811.
- `SA-0245` (#811): the test restated the container names
  `tests/test_session.py` defines, and spelled the critic network's name.
  The batch's end review found the second.
  **Bucket 3**, conventions. **Landed:** a review commit on #811.
- `SA-0245` (#811): a test type called one `main` call a run, and a
  docstring carried the spec's rationale.
  **Bucket 3**, conventions. **Landed:** a review commit on #811.
- `SA-0258` (#812): `os._exit(143)` was killed only by an `IndexError`, not
  an assertion.
  **Bucket 1**, `witness`. **Landed:** a review commit on #812.
- `SA-0258` (#812): the handler's docstring said `with proc:` only waits
  briefly, against the doc's own measurement.
  **Bucket 3**, conventions. **Landed:** a review commit on #812.
- `SA-0253` (#821): `_spec_session_emit` restated `session._default_emit`
  line for line.
  **Bucket 3**, conventions. **Landed:** a review commit on #821.
- `SA-0253` (#821): two docstrings and a test local used bare "round",
  which `CONTEXT.md` avoids.
  **Bucket 1**, `terms`. **Landed:** a review commit on #821.
- `SA-0253` (#821): a docstring said `run_task`'s default flips a task
  state, and it only prints a warning.
  **Bucket 3**, conventions. **Landed:** a review commit on #821.
- `SA-0254` (#822): every fixture amount divided exactly, so a floored or
  rounded threshold passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #822.
- `SA-0254` (#822): `_batch`'s comment was left stranded above a blank line.
  **Bucket 3**, conventions. **Landed:** a review commit on #822.

## 2026-10-12, `SA-0260` to `SA-0268` (spec loop run 35, stack #827 to #847)

- `SA-0262` (#828): the cut predicate was written out in two queries.
  **Bucket 3**, conventions. **Landed:** a review commit on #828.
- `SA-0262` (#828): a docstring called an `ORPHANED` row settled, a word
  `CONTEXT.md` keeps for a decided task.
  **Bucket 1**, `terms`. **Landed:** a review commit on #828.
- `SA-0262` (#828): the `started_at` guard was asserted before the reopen,
  so a tie passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #828.
- `SA-0262` (#828): the witness cut each row twice by the same bound, and
  the claim names three crossed pairs. The end review found it.
  **Bucket 1**, `witness`. **Landed:** a review commit on #828.
- `SA-0261` (#829): no witness drove a follow-up retried in place, so its
  preflight failure stayed hidden from the breaker.
  **Bucket 1**, `witness`. **Landed:** a review commit on #829.
- `SA-0261` (#829): two literal tuples had to agree, and nothing tied them.
  **Bucket 3**, conventions. **Landed:** a review commit on #829.
- `SA-0261` (#829): `CONTEXT.md`'s Mint entry says a re-offer waits, and
  two re-offers happen at once.
  **Bucket 3**, conventions. **Open:** b-d7959f.
- `SA-0264` (#830): the fake `gh` never checked `--repo`, so a wrong slug
  passed four adopt tests.
  **Bucket 1**, `witness`. **Landed:** a review commit on #830.
- `SA-0264` (#830): the adoptable states restated the merge-only set.
  **Bucket 3**, conventions. **Landed:** a review commit on #830.
- `SA-0265` (#844): no witness read the stack base `_batch` passes to the
  runner, review and revise.
  **Bucket 1**, `witness`. **Landed:** a review commit on #844.
- `SA-0265` (#844): criterion 4's witness drove no review or mint, so a mint
  before the refusal passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #844.
- `SA-0265` (#844): five comments cited "ADR 7, criterion N", and ADR 7
  numbers no criteria.
  **Bucket 1**, `terms`. **Landed:** a review commit on #844. **Open:** b-54ad4f.
- `SA-0265` (#844): three comments misnamed what they described.
  **Bucket 3**, conventions. **Landed:** a review commit on #844.
- `SA-0265` (#844): the `not is_follow_up` guard has no witness, and a
  missing stack-base row falls back to the default branch.
  **Bucket 1**, `witness`. **Open:** b-7ee599.
- `SA-0266` (#845): three comments cited `CONTEXT.md` notes it does not hold.
  **Bucket 1**, `terms`. **Landed:** a review commit on #845. **Open:** b-54ad4f.
- `SA-0266` (#845): `_cell_cutoff` restated `_ledger_time`.
  **Bucket 3**, conventions. **Landed:** a review commit on #845.
- `SA-0266` (#845): the test module imported `ReadyTask` at its top, so the
  whole module failed to collect at base.
  **Bucket 3**, adequacy. **Landed:** a review commit on #845.
- `SA-0266` (#845): no witness pinned which phase's `earned_risk` sets the
  risk.
  **Bucket 1**, `witness`. **Landed:** a review commit on #845.
- `SA-0267` (#846): the witness looped over the set the declared mutant
  shrinks, and `witness` reported the survivor without blocking.
  **Bucket 1**, `witness`. **Landed:** a review commit on #846. **Open:** b-02d328.
- `SA-0267` (#846): the refused parents recorded no push, so a version
  taking any pushed parent passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #846.
- `SA-0267` (#846): every remedy was asserted with `in`, and the reason
  must end with it.
  **Bucket 1**, `witness`. **Landed:** a review commit on #846.
- `SA-0267` (#846): no parent recorded an unresolved sha, so plain
  truthiness passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #846.
- `SA-0267` (#846): the tie-break by id and the refusal's two roles each
  passed a swapped version. The end review found both.
  **Bucket 1**, `witness`. **Landed:** a review commit on #846.
- `SA-0267` (#846): four docstrings miscounted or cited an id twice.
  **Bucket 3**, conventions. **Landed:** a review commit on #846.
- `SA-0268` (#847): no witness read the ledger `package()` received, or the
  "tolerating nothing" line.
  **Bucket 1**, `witness`. **Landed:** a review commit on #847.
- `SA-0268` (#847): a comment called one invocation a run.
  **Bucket 1**, `terms`. **Landed:** a review commit on #847.
- `SA-0268` (#847): the host-probe line is built twice, and `saffron
  package` never emits it.
  **Bucket 3**, conventions. **Open:** b-d3b755.

## 2026-10-12, `SA-0269` and `SA-0270` (spec loop run 36, stack #855 to #856)

- `SA-0269`: its `touches` left out `tests/test_sigterm.py`, which imports a
  name the spec removes, so the first cell ended `EXHAUSTED`.
  **Bucket 1**, a queue check. **Landed:** #853. **Open:** b-1c59c3.
- `SA-0269` (#855): the two-task witness checked its proxy recorders with
  `all()`, so a missing stop and a one-network proxy both passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #855.
- `SA-0269` (#855): `test_proxy.py` built a name at module level, so at base
  the module failed to collect and its witness never ran.
  **Bucket 1**, `witness`. **Landed:** a review commit on #855.
- `SA-0269` (#855): three evidence-script docstrings claimed no collision
  with a live batch, while every task still shared one subnet.
  **Bucket 3**, conventions. **Landed:** a review commit on #855.
- `SA-0269` (#855): one comment narrated the change, and one docstring lost
  its subject.
  **Bucket 3**, conventions. **Landed:** a review commit on #855.
- `SA-0270` (#856): the pool walk's witness listed no row for the network
  itself, so dropping `exclude=name` passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #856.
- `SA-0270` (#856): the cell deleted the other task's networks from
  `SA-0269`'s witness, so that spec's own wrong version passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #856.
  **Open:** b-9efbe2.
- `SA-0270` (#856): the comment above `SUBNETS` was not rewritten as the
  spec asked, and still claimed every subnet.
  **Bucket 3**, contract. **Landed:** a review commit on #856.

## 2026-10-13, `SA-0286` and `SA-0271` (spec loop run 37, stack #867 to #868)

- `SA-0286` (#867): the body named no measured pass for a prompt change and
  did not say it was unmeasured, though the spec deferred the pass.
  **Bucket 1**, PACKAGE. **Landed:** the body, by hand. **Open:** b-a12047.
- `SA-0286` (#867): the failure-path witness recomputed the edge sentence its
  helper already returns.
  **Bucket 3**, conventions. **Landed:** a review commit on #867.
- `SA-0286`: the batch's spec writer returned a revision with 12 `prose`
  hits, and the finish that wrote it back went red.
  **Bucket 1**, `prose`. **Landed:** nothing, the finish escalated.
  **Open:** b-703e64.
- `SA-0271` (#868): two `cell` fixtures discarded the subnet they claimed and
  read the pool's first /24, so beside a live task the probes aimed elsewhere.
  **Bucket 3**, adequacy. **Landed:** a review commit on #868.
  **Open:** b-7c8bc4.
- `SA-0271` (#868): three fakes kept the old order of a reordered function,
  so a revert to the old positional call passed.
  **Bucket 1**, a fake's signature against its target's. **Landed:** a review
  commit on #868. **Open:** b-7c8bc4.
- `SA-0271` (#868): an evidence script still warned of a collision on a
  subnet the change removed.
  **Bucket 3**, conventions. **Landed:** a review commit on #868.
- `SA-0271` (#868): new comments said a bare "pool" and lost the reason a
  network is passed by name. The probe took its gateway by position.
  **Bucket 3**, conventions. **Landed:** a review commit on #868.
  **Open:** b-e4ab6f.
- `SA-0271` (#868): `DESIGN.md` §5.1 said re-verification creates on a
  subnet the change deletes.
  **Bucket 2**, a hand edit the spec named. **Landed:** this pull request.

## 2026-10-14, `SA-0289` and `SA-0285` (spec loop run 38, stack #871 to #872)

- `SA-0289` (#871): the `images` witness asserted the runtime calls only when
  both images were present, so a pull on a miss passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #871.
- `SA-0289` (#871): the witness never drove the proxy-alone miss, or each
  store on both runtimes, so apple's binary in podman's command passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #871.
- `SA-0289` (#871): the raise case never named its tag, so a line that
  dropped it passed.
  **Bucket 1**, `witness`. **Landed:** a review commit on #871.
- `SA-0289` (#871): a test docstring had its guard backwards, a test copied a
  sibling module's helper, and a measured claim cited a bare directory.
  **Bucket 3**, conventions. **Landed:** a review commit on #871.
- `SA-0285` (#872): the history field was called a check, an _Avoid_ term,
  and cited a section that never names it.
  **Bucket 3**, conventions. **Landed:** a review commit on #872.
- `SA-0285` (#872): model-wide strict mode carried no reason, and a test
  parameter went unannotated. The snapshot docstring did not say its claim
  was documented.
  **Bucket 3**, conventions. **Landed:** review commits on #872.
- `SA-0285`: the follow-up writer's spec carried 21 `prose` hits and failed
  the queue's checks, and the finish that wrote it went red.
  **Bucket 1**, `prose` and the queue. **Landed:** nothing, the finish
  escalated. **Open:** b-703e64.

## 2026-10-14, `SA-0272` (spec loop run 39, #875)

- `SA-0272` (#875): the History run section was glued to the last acceptance
  line, because `criteria_section` ends with no newline.
  **Bucket 3**, correctness. **Landed:** a review commit on #875.
- `SA-0272` (#875): a patch the history Gate-only cell refused was reported
  as refused in the critic cell.
  **Bucket 3**, conventions. **Landed:** a review commit on #875.
- `SA-0272` (#875): the witness never pinned each exec's workdir and timeout,
  every mount's kind and `readonly`, or the repo's `thread_env`.
  **Bucket 1**, `witness`. **Landed:** a review commit on #875.
- `SA-0272` (#875): the witness never pinned one copy and one command exec,
  `history.json`'s command, a timed-out copy, or no history cell without
  `history`.
  **Bucket 1**, `witness`. **Landed:** a review commit on #875.
- `SA-0272` (#875): a test named its script a history check, and called a
  Gate-only cell a suite cell, both _Avoid_ terms. A comment used bare "run".
  **Bucket 1**, `terms`. **Landed:** a review commit on #875.
- `SA-0272` (#875): one comment called the wrong path unmeasured, and another
  restated a callee's comment.
  **Bucket 3**, conventions. **Landed:** a review commit on #875.
- `SA-0272`: REBUT fixed six blockers and the gates went green, then the
  verdict ran out of REBUT's $10 and the task ended `EXHAUSTED`.
  **No bucket**, a phase's budget. **Open:** b-4901d2.

## 2026-10-15, `SA-0273` (spec loop run 40, #881)

- `SA-0273`: the batch's spec review found 15 citations into `session.py`,
  `cli.py` and two test files that had moved since the spec was written.
  **No bucket**, a pre-batch check. **Open:** b-d31930.
- `SA-0273`: the batch could not revise the spec, because it charged the
  writer on top of the writer's share it held back.
  **No bucket**, a batch's budget. **Open:** b-b24cf7.
- `SA-0273` (#881): criterion 5's empty-patch leg asserted only a non-empty
  `why`, so a build keeping the gates-are-red text survived.
  **Bucket 1**, `witness`. **Landed:** a review commit on #881.
- `SA-0273` (#881): `revert` skipped an all-exempt diff saying it added no
  new test, and named only three exempt tests.
  **Bucket 3**, correctness. **Landed:** a review commit on #881.
- `SA-0273` (#881): a comment cited a §5.4 note that section never makes, a
  clause restated `revert`'s failure code, and test docstrings described
  stubs wrongly.
  **Bucket 3**, conventions. **Landed:** a review commit on #881.
- `SA-0273`: REBUT's rebuttal turn moved HEAD, then its extraction ran out of
  REBUT's $10, and the task ended `EXHAUSTED` with green gates.
  **No bucket**, a phase's budget. **Open:** b-4901d2.

## 2026-10-16, `SA-0274` (spec loop run 41, #887)

- `SA-0274` (#887): a witness comment called `src/a.py` a near miss to a
  test glob, though it is the plain control.
  **Bucket 3**, conventions. **Landed:** a review commit on #887.
- `SA-0274` (#887): the loop's `driver.py size` still counted tests after
  the cell's `size` gate stopped counting them, so the two readouts differed.
  **No bucket**, the loop's driver. **Landed:** this run's step 5 PR.
- `SA-0275`: the batch's spec review found a blocker, and the batch could not
  revise the spec. It held back the writer's share from the revision.
  **No bucket**, a batch's budget. **Landed:** #886, merged mid-batch.

## 2026-10-16, `SA-0275` (spec loop run 42, #893)

- `SA-0275` (#893): `Ledger.regate` read an id naming no task as a task
  with no re-gate, where its sibling readers raise `ValueError`. The end
  review and the Standards seat raised it, and no in-cell lens did.
  **Bucket 3**, conventions. **Landed:** a review commit on #893.
- `SA-0275` (#893): the ledger witness's reopen check passed only because
  the fold had renumbered the tasks, so it read an id naming nothing.
  Making `regate` raise exposed it. **Bucket 3**, adequacy. **Landed:** a
  review commit on #893.
- `SA-0275` (#893): `_print_reconcile_summary` built a re-gate's count in
  two places. **Bucket 3**, conventions. **Landed:** a review commit on #893.
- `SA-0275` (#893): `reconcile`'s `head_moved` comment still says a moved
  head is not ours to judge. The spec said to leave it. **No bucket**, a
  spec's scope. **Open:** b-60317d.
- #891: a `check` test read the host's `origin/main`, so every cell's
  baseline found `main` red. **No bucket**, the loop's driver. **Landed:**
  this run's step 5 PR.

## 2026-10-17, `SA-0294` and `SA-0284` (spec loop run 43, #898 and #899)

- `SA-0294` (#898): `run_stack_batch`'s docstring stayed at ten lines only by
  leaving two lines at 114 and 144 characters. `prose` counts lines, not
  width. **Bucket 1**, `prose`. **Landed:** a review commit on #898.
- `SA-0294` (#898): no witness held that a follow-up whose `cite` raises
  records no miss. The Spec seat's probe of that branch survived.
  **Bucket 3**, adequacy. **Landed:** a review commit on #898.
- `SA-0294` (#898): `CONTEXT.md`'s Refusal entry does not list the citation
  cause. **No bucket**, a spec's scope. **Open:** b-74a122.
- `SA-0284` (#899): `_Declined`'s docstring called a decline a rejection, a
  word on Refusal's _Avoid_ line. The `terms` gate's table lacks it.
  **Bucket 1**, `terms`. **Landed:** a review commit on #899.
- `SA-0284` (#899): the README called a declined task a refused one, though
  a Refusal happens before any cell starts. **Bucket 3**, conventions.
  **Landed:** a review commit on #899.
- `SA-0284` (#899): the module docstring carried an evidence statistic and a
  stale "today". **Bucket 3**, conventions. **Landed:** a review commit on #899.
- `SA-0284` (#899): the decline witness passed with the reason dropped from
  each printed line. **Bucket 3**, adequacy. **Landed:** a review commit on #899.
- `SA-0284` (#899): no witness unset `CLAUDE_CODE_OAUTH_TOKEN` or made the
  agent paths raise, as the spec's notes asked. A token read passed with the
  token in the shell. **Bucket 3**, adequacy. **Landed:** a review commit on #899.
- `SA-0284` (#899): the green witness could not see the probe run before
  `reverify`. **Bucket 3**, adequacy. **Landed:** a review commit on #899.
- Run 43: `driver.py stack` ordered #899 below #898, the reverse of the
  branches a stack batch built. **No bucket**, the loop's driver.
  **Open:** b-3a79a0.

## 2026-10-19, spec loop run 44 (#903 to #915)

- `SA-0276` (#903): a test docstring and a test comment still named the halt
  `REBUTTING`. The spec review's second round had raised the docstring.
  **Bucket 3**, conventions. **Landed:** a review commit on #903.
- `SA-0276` (#903): no test pins the state clause of REBUT's cut check. The
  Spec seat's probe dropping it survived 326 tests. **Bucket 3**, adequacy.
  **Open:** b-b8f0d9.
- `SA-0277` (#906): no witness put a non-string in a redacted event, so a walk
  that dropped token counts survived. **Bucket 3**, adequacy. **Landed:** a
  review commit on #906.
- `SA-0277` (#906): case 7's deep credential sat past the size bound, so its
  assertion could not fail. **Bucket 3**, adequacy. **Landed:** a review
  commit on #906.
- `SA-0277` (#906): the `describe` comment and the module docstring each
  contradicted §4.7's terminal line. **Bucket 3**, conventions. **Landed:** a
  review commit on #906.
- `SA-0277` (#906): the key header pattern and the token's description were
  each spelled more than once. **Bucket 3**, conventions. **Landed:** a
  review commit on #906.
- `SA-0277` (#906): the cell-authored files beside `events.jsonl` are written
  unredacted. **No bucket**, a spec's scope. **Open:** b-3a3081.
- `SA-0278` (#907): the record design's §8 edit the spec asked for was
  missing. **Bucket 3**, contract. **Landed:** a review commit on #907.
- `SA-0278` (#907): repaired tests made mirrors at `/tmp/pinned-mirror.git`
  and outside `tmp_path`. **Bucket 1**, no gate reads it yet. **Open:**
  b-524b1a. A review commit on #907 fixed the instance.
- `SA-0280` (#908): `witness_body` was filled with `str.format`, so a regex
  quantifier crashed `load_policy` with a raw `KeyError`. **Bucket 3**,
  correctness. **Landed:** a review commit on #908.
- `SA-0280` (#908): the changed-line half of criterion 2 had no witness.
  **Bucket 3**, adequacy. **Landed:** a review commit on #908.
- `SA-0280` (#908): `replace` was optional, so an entry without it deleted
  the value span. **Bucket 3**, correctness. **Landed:** a review commit on #908.
- `SA-0280` (#908): the template's `witness:` comment ran four lines, held a
  semicolon and misnamed a group. **Bucket 1**, `prose` reads no `.yaml`.
  **Open:** b-e9cd43. A review commit on #908 fixed the instance.
- `SA-0280` (#908): the test-path skip restated `matches_any`. **Bucket 3**,
  conventions. **Landed:** a review commit on #908.
- `SA-0280` (#908): the spec named a new core module its own `forbidden`
  list made impossible. **No bucket**, a spec's scope. **Open:** b-71e2df.
- `SA-0281` (#909): criterion 8's witness never compared the body without an
  engine to the body with one. **Bucket 3**, adequacy. **Landed:** a review
  commit on #909.
- `SA-0281` (#909): dropping both `.resolve()` calls survived, since
  `tmp_path` is already resolved. **Bucket 3**, adequacy. **Landed:** a
  review commit on #909.
- `SA-0281` (#909): `_git`'s docstring promised `None` on a non-zero exit.
  **Bucket 3**, conventions. **Landed:** a review commit on #909.
- `SA-0281` (#909): `tests/test_engine.py` copied `_isolate_git` line for
  line. **Bucket 3**, conventions. **Landed:** a review commit on #909. The
  older copies are b-8ef729.
- `SA-0281` (#909): the list of every task write left out `record_engine`.
  **Bucket 3**, adequacy. **Landed:** a review commit on #909.
- `SA-0282` (#910): a build that spelled `podman` in place of the dialect's
  binary passed the witness. **Bucket 3**, adequacy. **Landed:** a review
  commit on #910.
- `SA-0282` (#910): no test pinned `create_task`'s `None` default.
  **Bucket 3**, adequacy. **Landed:** a review commit on #910.
- `SA-0282` (#910): a ledger comment cited item 19 for a requirement b-0569f7
  owns. **Bucket 3**, conventions. **Landed:** a review commit on #910.
- `SA-0282` (#910): the `dead` gate's allowlist still named
  `envelope_default`. **No bucket**, a spec's scope. **Landed:** this run's
  step 5 PR.
- `SA-0282` (#910): `FAMILIES` has no row for the new `thread_env` preflight.
  **Bucket 1**, no test reads the call sites. **Open:** b-62e00a.
- `SA-0283` (#911): `docs/agents/issue-tracker.md` gained a semicolon and a
  sentence past 25 words. **Bucket 1**, `prose` skips `docs/agents/`.
  **Open:** b-e9cd43. A review commit on #911 fixed the instance.
- `SA-0283` (#911): no witness asserted that a refusal names the refused
  value. **Bucket 3**, adequacy. **Landed:** a review commit on #911.
- `SA-0279` (#912): no in-cell review ran. The witness had no near miss with
  `.claude` as a component's tail. **Bucket 3**, adequacy. **Landed:** a
  review commit on #912.
- `SA-0279` (#912): neither docstring said the refusal kind now covers a path
  no `policy.yaml` declares. **Bucket 3**, conventions. **Landed:** a review
  commit on #912.
- `SA-0287` (#913): a test docstring cited §5.5 for an ordering §5.5 does not
  state. **Bucket 3**, conventions. **Landed:** a review commit on #913.
- `SA-0288` (#914): a new spec-review bullet was a bare statement among
  questions. **Bucket 3**, conventions. **Landed:** a review commit on #914.
- `SA-0288` (#914): the leg table kept an expected column that held one
  value. **Bucket 3**, conventions. **Landed:** a review commit on #914.
- `SA-0288` (#914): a test docstring still said `witness` blocks at
  `elevated`. The end review raised it. **Bucket 3**, conventions.
  **Landed:** a review commit on #914.
- `SA-0288` (#914): the critic's adequacy blocker was host-filed, unanchored
  and dropped, so no REBUT ran. **No bucket**, REVIEW's routing.
  **Open:** b-e40d09.
- `SA-0279`: its new refusal refused the three specs queued below it, and its
  cell ended `EXHAUSTED`. **No bucket**, the queue's checks. **Open:** b-e7898b.
- `SA-0296` (#915): the witness read only the line above `SCHEMA_VERSIONS`,
  so a two-line comment citing §3.2 above §5.4 survived. **Bucket 3**,
  adequacy. **Landed:** a review commit on #915.
- `SA-0296` (#915): the witness rebuilt the module's path as a string, and
  its citation pattern cut a lettered section short. **Bucket 3**,
  conventions. **Landed:** a review commit on #915.
- Run 44: `driver.py stack` ordered #914 below #913 and left out #915 and
  #912. `size` read 0 tokens for `SA-0287`. **No bucket**, the loop's driver.
  **Open:** b-3a79a0.
- Run 44: `driver.py record` refused the follow-up `SA-0296`. **No bucket**,
  the loop's driver. **Open:** b-25f2b2.
- Run 44: `driver.py bookkeeping` missed the scheduler test's literal list
  of `.claude` refusals. **No bucket**, the loop's driver. **Open:** b-7d3810.
- Run 44: `adopt` kept `SA-0279` `EXHAUSTED`, so the driver refused it and
  its children. **No bucket**, adoption. **Open:** b-619b7d.
- Run 44: both finishes escalated red, wrote back spec text and named no
  failure. **No bucket**, a batch's finish. **Open:** b-fe82d9 and b-703e64.
- Run 44: the end review's writer drafted thirteen follow-ups, and twelve
  were pooled. **No bucket**, the follow-up writer. **Open:** b-27bacc.
- Run 44: `SA-0296` redid a fix held as a review commit on #911.
  **No bucket**, the end review. **Open:** b-8a0c9a.
- Run 44: the cell's seed fetch takes no fixture head, so `SA-0276`'s
  baseline failed 4 corpus witnesses. **No bucket**, the cell's seed.
  **Open:** b-055fa3.

## 2026-10-20, spec loop run 45 (#919 to #921)

- `SA-0290` (#919): `build_queue`'s docstring lacked the sentence the spec
  asked for. The contract lens raised it as a note, so REVIEW passed it.
  **Bucket 3**, contract. **Landed:** a review commit on #919.
- `SA-0290` (#919): the module docstring called the clash a ninth site,
  against §4.2.1's sixth refusal. **Bucket 3**, conventions. **Landed:** a
  review commit on #919.
- `SA-0290` (#919): the validator's rewritten docstring dropped its
  dot-segment sentence. **Bucket 3**, conventions. **Landed:** a review
  commit on #919.
- `SA-0290` (#919): `_whole_word` restated `mirror._word_pattern`. The end
  review raised it, and the in-cell critic did not. **Bucket 3**,
  conventions. **Landed:** a review commit on #919.
- `SA-0290` (#919): three modules each split an entry at its colon.
  **No bucket**, a spec's scope. **Open:** b-5288d7.
- `SA-0291` (#920): the six-criteria leg's fifth criterion had no
  `subject`, so a kept set ignoring the collected run survived the file.
  **Bucket 3**, adequacy. **Landed:** a review commit on #920.
- `SA-0291` (#920): two four-line comments were split by a blank line to
  pass the two-line limit. **Bucket 1**, no rule joins them yet. **Open:**
  b-998bb7. A review commit on #920 fixed both.
- `SA-0291` (#920): a comment narrated the spec's instruction, and a
  predicate's docstring said it refuses. **Bucket 3**, conventions.
  **Landed:** a review commit on #920.
- `SA-0295` (#921): `_stack_cite` copied `_stack_revise`'s queued-file read
  and `_stack_review`'s key. **Bucket 3**, conventions. **Landed:** a review
  commit on #921.
- Run 45: `make check` exited 0 on an unstaged docstring that grew past its
  limit. **No bucket**, the hook. **Open:** b-08a36a.
- Run 45: batch 39's end review drafted `SA-0297` from #919's packaged head,
  redoing two held review commits. **No bucket**, the end review. **Open:**
  b-8a0c9a.

## 2026-10-23, spec loop run 46 (#928 to #944)

- `SA-0299` (#928): no witness held a host-filed survivor that was not a
  blocker, so moving its clause past the severity check survived. **Bucket
  3**, adequacy. **Landed:** a review commit on #928.
- `SA-0299` (#928): a module docstring used "run" as a noun for a cell.
  **Bucket 3**, conventions. **Landed:** a review commit on #928.
- `SA-0298` (#929): `issue-tracker.md` said `make check` reads every
  changed file's working copy, which holds for one hook. **Bucket 3**,
  contract. **Landed:** a review commit on #929.
- `SA-0298` (#929): the hook restated a `read_text` helper the repo defines.
  **Bucket 3**, conventions. **Landed:** a review commit on #929.
- `SA-0298` (#929): a callable was typed `Any`. **Bucket 3**, conventions.
  **Landed:** a review commit on #929.
- `SA-0298` (#929): the witness killed a missing `stages` only by a
  `KeyError`. **Bucket 3**, adequacy. **Landed:** a review commit on #929.
- `SA-0298` (#929): `CLAUDE.md:30` still described the old hook. **Bucket
  3**, contract. **Landed:** a review commit on #929.
- `SA-0300` (#930): no witness drove a relative `--repo`, and its mutant
  survived. **Bucket 3**, adequacy. **Landed:** a review commit on #930.
- `SA-0300` (#930): a docstring said two values are never `None` together,
  which was false. The end review caught it. **Bucket 3**, contract.
  **Landed:** a review commit on #930.
- `SA-0300` (#930): an `issue-tracker.md` example kept the files-only rule.
  **Bucket 3**, contract. **Landed:** a review commit on #930.
- `SA-0301` (#932): criterion 3's witness read a usage line naming both
  flags, so a bad flag pairing survived. **Bucket 3**, adequacy. **Landed:**
  a review commit on #932.
- `SA-0301` (#932): a failure line lacked the command's prefix. **Bucket 3**,
  conventions. **Landed:** a review commit on #932.
- `SA-0301` (#932): `CONTEXT.md`'s Stack batch entry, `CLAUDE.md:77` and
  `README.md:124` each said something false after the change. **Bucket 3**,
  contract. **Landed:** a review commit on #932.
- `SA-0301` (#932): a docstring overstated its function, and a bare
  `"deferred.json"` literal restated a name. **Bucket 3**, conventions.
  **Landed:** a review commit on #932, which adds `DEFERRED_NAME`.
- `SA-0304` (#934): the resume's budget check was witnessed from one side, so
  `>` survived. **Bucket 3**, adequacy. **Landed:** a review commit on #934.
- `SA-0304` (#934): a comment said "closed by a resume" and another said
  "this night". The tests restated `_spend`. **Bucket 3**, conventions.
  **Landed:** a review commit on #934.
- `SA-0302` (#937): three criterion 2 witnesses could not fail, on a middle
  join, a join that erred on the child and an unasserted candidate list.
  **Bucket 3**, adequacy. **Landed:** a review commit on #937.
- `SA-0302` (#937): Section C passed on an `IndexError`, and the recorded
  head's base went unasserted. **Bucket 3**, adequacy. **Landed:** a review
  commit on #937.
- `SA-0302` (#937): a message named no layer, ADR 7 said something false, two
  docstrings overclaimed, a test aliased a name and one used an avoided word.
  **Bucket 3**, conventions. **Landed:** a review commit on #937.
- `SA-0303` (#939): the missing-bottom case never asserted the join's range.
  **Bucket 3**, adequacy. **Landed:** a review commit on #939.
- `SA-0303` (#939): the concern witness used one lens, so narrowing the lens
  set survived. **Bucket 3**, adequacy. **Landed:** a review commit on #939.
- `SA-0303` (#939): `_stack_follow_ups`' docstring claimed `qualify` reads
  every head from the graded fields. **Bucket 3**, contract. **Landed:** a
  review commit on #939.
- `SA-0303` (#939): two rules held no witness, a base read and a lazy read.
  **Bucket 3**, adequacy. **Open:** b-d038df.
- `SA-0306` (#941): the witness named lower layers at fake shas, so two wrong
  versions died only by a `GitError`. **Bucket 3**, adequacy. **Landed:** a
  review commit on #941.
- `SA-0306` (#941): `finish.py`'s module docstring left the head it builds on
  unclear. **Bucket 3**, contract. **Landed:** a review commit on #941.
- `SA-0305` (#944): the witness never asserted the spec review or finish
  adapter, nor that no batch row was made. **Bucket 3**, adequacy.
  **Landed:** a review commit on #944.
- `SA-0305` (#944): `INFRASTRUCTURE` printed "infrastructure failed", not its
  reason, and a refusal said "finished". **Bucket 3**, conventions.
  **Landed:** a review commit on #944.
- `SA-0305` (#944): `CLAUDE.md`'s launchd sentence came to name the wrong
  command. **Bucket 3**, contract. **Landed:** a review commit on #944.
- `SA-0305` (#944): `_finish` copied `_batch`'s stack adapters line for line.
  **Bucket 3**, conventions. **Open:** b-25634b.
- Run 46: REBUT ended `SA-0298` `EXHAUSTED` on prose hits its own fix wrote.
  **No bucket**, REBUT. **Open:** b-0bd346.
- Run 46: `saffron package` refused `SA-0302`, a layer cut from a review
  commit. **No bucket**, PACKAGE. **Open:** b-066901.
- Run 46: batch 49 stacked `SA-0305` on its lowest open parent and refused it
  for overlapping its own parent. **No bucket**, the scheduler. **Open:**
  b-1572e7.
- Run 46: batch 47's writer drafted `SA-0310`, which a queued spec owned.
  **No bucket**, the end review. **Open:** b-cc87b1.

## 2026-10-24, spec loop run 47 (#955 to #957)

- `SA-0311` (#955): the repair re-run's attempt number reached every gate
  line, and changing it survived criterion 3's witness. **Bucket 3**,
  adequacy. **Landed:** a review commit on #955.
- `SA-0311` (#955): four comments restated a spec note, named the wrong
  writer, said "today's" or said "red" for a new failure. **Bucket 3**,
  conventions. **Landed:** a review commit on #955.
- `SA-0311` (#955): the repair turn added a fifth copy of the checkpoint
  after a failed turn. **Bucket 3**, conventions. **Open:** b-22ed54.
- `SA-0311` (#955): the post-repair re-run keeps the pre-repair exempt set,
  and two of its branches have no witness. **Bucket 3**, adequacy.
  **Open:** b-fa014a.
- `SA-0312` (#957): criterion 5's declared find matched three lines, so the
  witness gate never ran its mutant. **Bucket 1**, `witness`. **Landed:** a
  review commit on #957 for the copy. **Open:** b-a68b24 for the gate.
- `SA-0312` (#957): the multi-parent path read a parent's newest row in any
  state, so a dead retry unstacked the child. **Bucket 3**, correctness.
  **Landed:** a review commit on #957.
- `SA-0312` (#957): the multi-parent path sent no `changes_requested` for
  the parent it chose. **Bucket 3**, contract. **Landed:** a review commit
  on #957.
- `SA-0312` (#957): witnesses for criteria 1, 4, 5 and 6 each lacked an
  arrangement, and seven listed wrong versions survived. **Bucket 3**,
  adequacy. **Landed:** a review commit on #957.
- `SA-0312` (#957): `_is_ancestor` called `subprocess` directly and leaked
  `FileNotFoundError` where `GitError` was promised. **Bucket 3**,
  conventions. **Landed:** a review commit on #957.
- `SA-0312` (#957): comments said bare "base" and "taken spec", and two
  docstrings carried process notes. **Bucket 3**, conventions. **Landed:** a
  review commit on #957.
- `SA-0312` (#957): the scheduler restates its graph walk, and three modules
  hold an ancestry check. **Bucket 3**, conventions. **Open:** b-7655f9.
- `SA-0312` (#957): the multi-parent path ignores the merged or rejected
  newest row. **Bucket 3**, correctness. **Open:** b-54c8b4.
- `SA-0314` (#956): names leaked forward through a sentence, and deleting
  the reset survived. **Bucket 3**, adequacy. **Landed:** a review commit on
  #956.
- `SA-0314` (#956): no fixture held a one-line construct, so its span format
  survived. **Bucket 3**, adequacy. **Landed:** a review commit on #956.
- `SA-0314` (#956): `_indent` counted spaces only, so a tab-indented body
  read as one line. **Bucket 3**, correctness. **Landed:** a review commit on
  #956. **Open:** b-c3688d for the layout rule in core.
- `SA-0314` (#956): a comment claimed the sentence split never costs a false
  pass, which a probe disproved. **Bucket 2**, the measured-fact line.
  **Landed:** a review commit on #956.
- `SA-0314` (#956): docstrings contradicted themselves, called a defect "the
  refusal" or sat on the wrong function. **Bucket 3**, conventions.
  **Landed:** a review commit on #956.
- `SA-0314` (#956): `_POLICY_PATH` made a fifth copy of the policy path.
  **Bucket 3**, conventions. **Open:** b-7fa522.
- Run 47: the finish's three follow-up drafts all failed, two on YAML.
  **No bucket**, the end review. **Open:** b-781ea4.
- Run 47: the adopted `SA-0312` kept `EXHAUSTED`, so the finish charged its
  diff to `SA-0314`. **No bucket**, adopt. **Open:** b-619b7d.

## 2026-10-25, spec loop run 48 (#961, #964, #966)

- `SA-0313` (#961): criterion 4's branch-mismatch case never asserted the
  pull request number, and dropping it survived. **Bucket 3**, adequacy.
  **Landed:** a review commit on #961.
- `SA-0313` (#961): comments carried `(step N)` suffixes and the reserved
  noun "run", a test wrapped `_FakeRegate` for nothing, and `pr_url` was
  read through `ledger._db`. **Bucket 3**, conventions. **Landed:** a
  review commit on #961.
- `SA-0313` (#961): a comment in `_adopt` had a space before its period.
  **Bucket 1**, `prose`. **Landed:** the run 48 closing PR.
- `SA-0313` (#961): `_adopted_pull_request` raises on JSON that is not an
  object, so adopt exits 2 where it should refuse. **Bucket 3**,
  correctness. **Open:** b-87001a.
- `SA-0315` (#964): two docstrings said the mirror is read only on a
  refusal and that `ready_task` never raises. **Bucket 3**, contract.
  **Landed:** a review commit on #964.
- `SA-0315` (#964): a docstring cited `ledger.py` by line, and two tests
  carried one snapshot closure. **Bucket 3**, conventions. **Landed:** a
  review commit on #964.
- `SA-0315` (#964): `ready_task`'s docstring called the mirror path a
  read, though the fallback writes it. **Bucket 3**, contract. **Landed:**
  the run 48 closing PR.
- `SA-0315` (#964): `qualify.py` cites a `task.py` line range that now
  holds a docstring. **Bucket 1**, `cite`. **Open:** b-f0e351.
- `SA-0316` (#966): criterion 3's witness never read the stack batch's log
  for `saffron package`, and dropping that line survived both test files.
  **Bucket 3**, adequacy. **Landed:** a review commit on #966.
- `SA-0316` (#966): the new log tag reused the name `finish`, a docstring
  called a function a type, test names split across comment lines, and one
  helper was written twice. **Bucket 3**, conventions. **Landed:** a
  review commit on #966.
- `SA-0316` (#966): a comment said a marked raise is not counted as an
  abort, though `_drive` counts every raise. **Bucket 3**, contract.
  **Landed:** the run 48 closing PR.
- Run 48: each finish re-raised findings at PACKAGE's head that review
  commits had fixed. **No bucket**, the end review. **Open:** b-1b05be.
- Run 48: a host-filed probe ran a `preserves` witness that never imports
  the mutated file, and filed a false blocker. **Bucket 1**, `witness`.
  **Open:** b-b9365d.

## 2026-10-27, spec loop run 49 (#976 to #982)

- `SA-0320` (#976): the witness asserted only that both shas appear in the
  reason, so a reworded reason passed. **Bucket 3**, adequacy. **Landed:** a
  review commit on #976.
- `SA-0320` (#976): the graded head was compared with the head twice, and a
  test fixture took a parameter it never used. **Bucket 3**, conventions.
  **Landed:** a review commit on #976.
- `SA-0321` (#977): the held map read file suffixes at the spec's own commit,
  so a bare citation anchored to a different file than the later check read.
  **Bucket 3**, contract. **Landed:** a review commit on #977. Its other
  direction is **Open:** b-1b8b1e.
- `SA-0321` (#977): docstrings said "parent", Predecessor's avoided word.
  **Bucket 1**, `terms`. **Landed:** a review commit on #977. The gate's gap
  is **Open:** b-8220e6.
- `SA-0321` (#977): four sites spell a queued spec's repo path by hand.
  **Bucket 3**, conventions. **Open:** b-3a0789.
- `SA-0322` (#978): a survivor with an uncounted failure was written as having
  stayed green. **Bucket 3**, correctness. **Landed:** a review commit on #978.
- `SA-0322` (#978): tests said bare "suite", and a comment named §2.1 for a
  claim it does not make. **Bucket 1**, `terms`, and **Bucket 3**,
  conventions. **Landed:** a review commit on #978.
- `SA-0317` (#979): `render_context`'s docstring counts six sets, and there
  are eleven. **Bucket 3**, contract. **Open:** b-1ff5a3.
- `SA-0318` (#980): a whitespace-only exclusion reason passed the witness.
  **Bucket 3**, adequacy. **Landed:** a review commit on #980.
- `SA-0318` (#980): two exclusion reasons carried semicolons inside string
  literals. **Bucket 1**, `prose`. **Landed:** a review commit on #980.
- `SA-0319` (#981): no witness asserted `principleClaim`'s property type, and
  a 26-character conforming claim let a raised minimum length survive.
  **Bucket 3**, adequacy. **Landed:** a review commit on #981.
- `SA-0319` (#981): three docstrings told the history, not the property.
  **Bucket 3**, conventions. **Landed:** a review commit on #981.
- `SA-0323` (#982): the mixed-kill witness checked only the claim's tail, so
  a kill that kept the witness-only clause passed the whole suite. **Bucket
  3**, adequacy. **Landed:** a review commit on #982.
- `SA-0323` (#982): `ProbeResult.uncounted`'s docstring says a kill carries
  none. **Bucket 3**, contract. **Open:** b-d2afe3.
- Run 49: the delegate's review commit on #978 dropped a kill whenever an
  uncounted failure came with it, and only the finish's end review saw it.
  **No bucket**, review commits. **Open:** b-549012.
- Run 49: the finishing layer queued a spec whose cell ran and failed on its
  drafts' prose, so nothing was pushed. **No bucket**, the finish. **Open:**
  b-e0044f.
- Run 49: `SA-0322` reached `READY_FOR_REVIEW` with a blocker the critic
  still held. **No bucket**, REBUT. **Open:** b-92c92a.

## 2026-10-29, spec loop run 50 (#989, #990)

- `SA-0325` (#989): REBUT silenced ruff ten times with `noqa` to keep a
  closure inside its loop, so `integrity` ended a green task `EXHAUSTED`.
  **No bucket**, REBUT. **Open:** b-8826cf.
- `SA-0325` (#989): criterion 2's witness read no charged session ids and
  no raised group's reason, so three wrong versions survived it.
  **Bucket 3**, adequacy. **Landed:** a review commit on #989.
- `SA-0325` (#989): `send_back` left the sent-back mark to its caller and
  told every refusal it did not parse, which `SA-0327` reuses as is.
  **Bucket 3**, contract. **Landed:** a review commit on #989.
- `SA-0326` (#990): two witnesses never read the Range line's start or the
  failed lens's error in the review file. **Bucket 3**, adequacy.
  **Landed:** a review commit on #990.
- `SA-0326` (#990): three helpers copied `session` and `regate` word for
  word instead of importing them. **Bucket 3**, conventions. **Landed:** a
  review commit on #990.
- `SA-0326` (#990): the module docstring called the COMMIT_REVIEW attempt
  label a phase, which finish 60's Standards lens found. **Bucket 3**,
  conventions. **Landed:** a review commit on #990.

## 2026-10-30, spec loop run 50 (#996)

- `SA-0327` (#996): five witnesses each let a named claim through. They
  missed the ran line's path, the judged diff, the judged path,
  `reverify`'s two shas, and a parse send-back then a red judgement.
  **Bucket 3**, adequacy. **Landed:** a review commit on #996.
- `SA-0327` (#996): a judge raise was kept in `reset_reason`, a name made
  for a rate limit. **Bucket 3**, conventions. **Landed:** a review commit
  on #996.
- `SA-0327` (#996): `judge_draft` copied `commit_finish`'s commit block line
  for line. **Bucket 3**, conventions. **Landed:** a review commit on #996.
- `SA-0327` (#996): `commit_finish`'s docstring dropped why its symlink
  refusal exists. **Bucket 3**, conventions. **Landed:** a review commit on
  #996.

## 2026-10-30, spec loop run 51 (#1000)

- `SA-0328` (#1000): no test read the prompt's per-sentence ask, so a prompt
  back at one edit passed. **Bucket 3**, adequacy. **Landed:** a review commit
  on #1000.
- `SA-0328` (#1000): no test drove an extra key on the answer or on a probe,
  so dropping `extra="forbid"` passed. **Bucket 3**, adequacy. **Landed:** a
  review commit on #1000.
- `SA-0328` (#1000): the schema's ceiling could be a literal 16, since only
  the prompt ran under the patched constant. **Bucket 3**, adequacy.
  **Landed:** a review commit on #1000.
- `SA-0328` (#1000): a docstring said "the retry" and a comment said "a
  mutant", each on an _Avoid_ line. **Bucket 3**, conventions. **Landed:** a
  review commit on #1000.
- `SA-0328` (#1000): a docstring and a comment misdescribed the probe answer
  and who enforces the bound. **Bucket 3**, conventions. **Landed:** a review
  commit on #1000.

## 2026-11-02, spec loop run 52 (#1008, #1010)

- `SA-0329` (#1008): no test replaced the reader with one raising its own
  text, so a refusal or decline line rebuilt from the file passed. **Bucket
  3**, adequacy. **Landed:** a review commit on #1008.
- `SA-0329` (#1008): the reader's witness drove no damaged file in a directory
  with no `baseline.json`, and none drove a file gone between `stat` and
  `open`. **Bucket 3**, adequacy. **Landed:** a review commit on #1008.
- `SA-0329` (#1008): `run_regate`'s witness drove no directory that held no
  file. **Bucket 3**, adequacy. **Landed:** a review commit on #1008.
- `SA-0329` (#1008): four test comments or docstrings misdescribed what they
  sit on, and two docstrings said "refusal" and "record" for a decline and a
  file. **Bucket 3**, conventions. **Landed:** a review commit on #1008.
- `SA-0331` (#1010): the guard's witness never varied the outcome's state, so
  sparing a `RATE_LIMITED` outcome passed. **Bucket 3**, adequacy. **Landed:**
  a review commit on #1010.
- `SA-0331` (#1010): a claim over two scans had a witness that scanned once.
  **Bucket 3**, adequacy. **Landed:** a review commit on #1010.
- `SA-0331` (#1010): two comments dropped a state's backticks and a true
  clause. **Bucket 3**, conventions. **Landed:** a review commit on #1010.

## 2026-11-04, spec loop run 53 (#1014, #1016)

No in-cell critic read either pull request. `SA-0333` was built by hand, and
`SA-0330`'s cell ended `EXHAUSTED` at the gates. So every finding below is one
the critic did not raise.

- `SA-0333` (#1014): every witness that declared test paths used the literal
  `tests/**`, so a checkpoint keyed on that string passed. **Bucket 3**,
  adequacy. **Landed:** a review commit on #1014.
- `SA-0333` (#1014): a message and a prompt phrase named the test lines
  loosely. **Bucket 3**, conventions. **Landed:** a review commit on #1014.
- `SA-0333` (#1014): the spec's `touches` missed two fixtures that pin the
  plan's sha. **Bucket 1, and the check does not exist.** Kept as b-8c6696.
- `SA-0330` (#1016): two witnesses lacked the case their declared mutant
  breaks. The `witness` gate caught both, and three repair turns did not find
  them. **Bucket 1**, and REPAIR could not act on it. **Landed:** a review
  commit on #1016. Kept as b-fa4a83.
- `SA-0330` (#1016): the cell cited `SA-0332` at 20 sites, a different spec.
  **Bucket 1, and the gate does not exist.** **Landed:** a review commit on
  #1016. Kept as b-249808.
- `SA-0330` (#1016): the module docstring listed a `run_task` refusal among the
  scan-time ones. **Bucket 3**, conventions. **Landed:** a review commit on #1016.
- `SA-0330` (#1016): five named claims had no case in their witness: reconcile
  order, `CHANGES_REQUESTED`, landedness with a `gh`, a reason, and a push in
  `base_sha`. **Bucket 3**, adequacy. **Landed:** a review commit on #1016.
- `SA-0330` (#1016): the column witness read raw SQL, so two of its own wrong
  versions passed it. **Bucket 3**, adequacy. **Landed:** a review commit on #1016.
- `SA-0330` (#1016): four comments or docstrings said something false or
  dropped a why, and 16 test comments named states without backticks. **Bucket
  3**, conventions. **Landed:** a review commit on #1016.
- `SA-0330` (#1016): `_parent_landed` copies `_resolve_multi_parent`'s landed
  rule. **Bucket 3**, conventions. Kept as b-9bb8b7.

## 2026-11-06, spec loop run 54 (#1024, #1025, #1026, #1027)

Every pull request had an in-cell critic. Each line below is a finding the
critic did not raise. The cache keyed on mirror alone on #1024, `migrate`
named as a `Ledger` builder on #1026, and "head-count keys" on #1027 were the
critic's own, so they have no line.

- `SA-0334` (#1024): criterion 2's witness asserted no fetch but never that no
  argv named the origin, so `git ls-remote <origin>` on every append passed.
  **Bucket 3**, adequacy. **Landed:** a review commit on #1024.
- `SA-0334` (#1024): `RefsRecord._adopt` reused `CONTEXT.md`'s term Adopt for
  fetching a missing ref. The `terms` gate reads comments, not identifiers.
  **Bucket 1**, a `terms` rule over identifiers. **Landed:** renamed
  `_recover` in a review commit on #1024.
- `SA-0334` (#1024): `routed.py`'s first docstring line still said one
  `RefsRecord` per mirror after the key changed. Finish 67 found it.
  **Bucket 3**, conventions. **Landed:** a review commit on #1024.
- `SA-0334` (#1024): `fetch` and `_push` set no `GIT_TERMINAL_PROMPT=0`, and a
  refused write drops the fetch's stderr. **Bucket 3**, correctness. Kept as
  b-0add4c.
- `SA-0335` (#1025): criterion 4's witness checked only a refusal's first
  line, so printing only that line passed and lost git's reason. **Bucket
  3**, adequacy. **Landed:** a review commit on #1025.
- `SA-0335` (#1025): the spec asked for one routed-ledger fixture, and nine
  helpers built their own. **Bucket 3**, conventions. Kept as b-25c0f5.
- `SA-0335` (#1025): a bare `§3` cited the record design but read as
  `DESIGN.md` §3. **Bucket 3**, conventions. **Landed:** a review commit on
  #1025.
- `SA-0336` (#1026): a test comment credited `CLAUDE.md` for a list taken
  from the spec. **Bucket 3**, conventions. **Landed:** a review commit on
  #1026.
- `SA-0336` (#1026): the event sink skips redaction, and `watch` names the
  wrong first line. **Bucket 3**, conventions. Kept as b-980fbd.
- `SA-0337` (#1027): criterion 1's live ref held no `task_state` and no
  `task_push`, so a top-up refusing every multi-state ref passed all four
  witnesses. **Bucket 3**, adequacy. **Landed:** a review commit on #1027.
- `SA-0337` (#1027): criterion 3 listed the sixteen written kinds rather than
  reading them off `migrate`'s output, as the spec's notes asked. **Bucket
  3**, adequacy. **Landed:** a review commit on #1027.
- `SA-0337` (#1027): docstrings cited "(problem 3)", a pointer into the spec
  that no reader of the module can resolve. **Bucket 2**, a `CLAUDE.md` line.
  **Landed:** a review commit on #1027.

## 2026-11-08, spec loop run 55 (#1055, #1068, #1084, #1089, #1090)

- `SA-0338` (#1055): REBUT's own new comment added one prose hit, and the
  task ended `EXHAUSTED` on it. **Bucket 1**, the `prose` gate, judged
  inside REBUT. **Landed:** a review commit on #1055.
- `SA-0338` (#1055): the criterion 7 witness passed with the reason split
  over five lines. **Bucket 3**, adequacy. **Landed:** a review commit on
  #1055.
- `SA-0338` (#1055): the `.claude/` edits the spec owed were absent.
  **Bucket 3**, contract. **Landed:** a review commit on #1055.
- `SA-0338` (#1055): a dead helper, a removed `ponytail:` and a rewrapped
  docstring. **Bucket 3**, conventions. **Landed:** a review commit on #1055.
- `SA-0339` (#1068): the criterion 6 witness never drove `hash-object` or
  `commit-tree` failing, and the race guard had no witness. **Bucket 3**,
  adequacy. **Landed:** review commits on #1068.

- `SA-0340` (#1084): the unread-first tiebreak the spec asked for had no
  witness, so swapping or deleting it passed. **Bucket 3**, adequacy.
  **Landed:** a review commit on #1084.
- `SA-0340` (#1084): `unread_blockers` and `unanswered_blockers` copied one
  body, which `_confirmed_with`'s docstring forbids. **Bucket 3**,
  conventions. **Landed:** a review commit on #1084.
- `SA-0340` (#1084): an unanswered blocker was called a "skip", a gate
  status. **Bucket 1**, the `terms` gate. **Landed:** a review commit on #1084.
- `SA-0340` (#1084): `rebut_state` still reads an empty error as no answer.
  **Bucket 3**, correctness. Kept as b-3df181.
- `SA-0350` (#1089): the criterion 2 witness read `done/` from the
  unreadable-file suffix and never counted the refusal rows. **Bucket 3**,
  adequacy. **Landed:** a review commit on #1089.
- `SA-0350` (#1089): tests called a retired-first entry a parent.
  **Bucket 1**, the `prose` gate. Kept as b-840763, and the names landed in a
  review commit on #1089.
- `SA-0350` (#1089): one comment read as an order, and two split their names
  across lines. **Bucket 3**, conventions. **Landed:** a review commit on
  #1089.
- `SA-0352` (#1090): `HomeLocked`'s docstring blamed an empty lock file on a
  killed holder. **Bucket 3**, conventions. **Landed:** a review commit on
  #1090.
- `SA-0352` (#1090): `package` and `finish` take no home lock either.
  **Bucket 3**, contract. Kept as b-879e72.

## 2026-11-09, spec loop run 56 (#1094, #1095, #1096, #1097, #1099, #1101)

- `SA-0341` (#1094): the criterion 5 witness never checked that `run_rebut`
  passes its `spec_id` on. **Bucket 3**, adequacy. **Landed:** a review
  commit on #1094.
- `SA-0341` (#1094): two comments still said the rebuttal is one turn
  before the extraction, and two witness docstrings named the wrong
  criterion. **Bucket 3**, conventions. **Landed:** a review commit on
  #1094.
- `SA-0341` (#1094): ADR 0004 still said the rebuttal is two turns.
  **Bucket 3**, contract, held out by `forbidden`. **Landed:** this PR.
- `SA-0342` (#1095): seven of the spec's wrong versions survived their own
  criterion's witness. **Bucket 3**, adequacy. **Landed:** a review commit
  on #1095.
- `SA-0342` (#1095): `revert_gate`'s docstring stated the opposite trigger,
  and a field docstring held semicolons. **Bucket 3**, conventions.
  **Landed:** a review commit on #1095.
- `SA-0351` (#1096): the comments the spec named for rewriting still called
  a miscounted find unproven. **Bucket 1**, the `prose` gate, which held the
  docstrings out of reach (b-ec607a). **Landed:** a review commit on #1096,
  in comments.
- `SA-0355` (#1097): the `case` field's docstring cited an item, and the
  doc line misdefined a case against §5.4.1. **Bucket 3**, conventions.
  **Landed:** a review commit on #1097.
- `SA-0353` (#1099): REBUT's new witness aliased `pytest`, and the task
  ended `EXHAUSTED` on it. **Bucket 1**, the `structure` gate, judged
  inside REBUT (b-8826cf). **Landed:** a review commit on #1099.
- `SA-0353` (#1099): criterion 2's witness drove the reverse of its claim,
  and criterion 1's skipped the re-ask, the bound and the none-parsed
  branch. **Bucket 3**, adequacy. **Landed:** a review commit on #1099.
- `SA-0353` (#1099): ten citations named `SA-0340`, and a docstring said
  the session keeps a draft with no fault. **Bucket 3**, conventions.
  **Landed:** a review commit on #1099.
- `SA-0359` (#1101): the docstring witness passed a second `gate_result`
  count beside the right one, and its word map stopped at five.
  **Bucket 3**, adequacy. **Landed:** a review commit on #1101.

## 2026-11-09, spec loop run 57 (#1106, #1107)

- `SA-0343` (#1106): criterion 1's witness never read
  `wrong-versions.json`, and criterion 2's checked three caps of thirteen.
  Five wrong versions survived. **Bucket 3**, adequacy. **Landed:** a
  review commit on #1106.
- `SA-0343` (#1106): no cell asserted its `REVIEW_INCOMPLETE` line, though
  the spec's notes asked each cell for it. **Bucket 3**, adequacy.
  **Landed:** a review commit on #1106.
- `SA-0343` (#1106): the cell dropped the sentence "An `AgentFailed` turn
  is never re-prompted." from a docstring it kept. **Bucket 3**,
  conventions. **Landed:** a review commit on #1106.

## 2026-11-10, spec loop run 58 (#1117, #1118)

- `SA-0360` (#1117): REBUT's new witness called `run_rebut` without a
  required argument inside `pytest.raises`. `types` failed and the task
  ended `EXHAUSTED`. **Bucket 1**, `types`. **Open:** b-0bd346, since no
  repair turn follows a red non-form gate after REBUT.
- `SA-0360` (#1117): three witnesses let a probe survive. None checked that
  a verdict session sees its own blocker. None drove an argued blocker
  beside a concern claimed fixed. One read a single row of the table.
  **Bucket 3**, adequacy. **Landed:** a review commit on #1117.
- `SA-0360` (#1117): the blocker filter dropped every number past the
  blockers, not only the concerns' numbers. **Bucket 3**, correctness.
  **Landed:** a review commit on #1117.
- `SA-0360` (#1117): a sentence written twice, a docstring naming its test
  callers, and a prompt paragraph with no blank line before it.
  **Bucket 3**, conventions. **Landed:** a review commit on #1117.
- `SA-0361` (#1118): `_format_budget` printed `:g`, which rounds past six
  significant digits. The witness's only sub-cent case had six.
  **Bucket 3**, correctness. **Landed:** a review commit on #1118.
- `SA-0361` (#1118): the default-budget case passed `--budget 50.0`, so a
  changed parser default survived it. **Bucket 3**, adequacy.
  **Landed:** a review commit on #1118.
- `SA-0361` (#1118): a docstring that never said it returns the total, the
  stop reasons spelled out, and a third copy of one test order.
  **Bucket 3**, conventions. **Landed:** a review commit on #1118.

## 2026-11-10, spec loop run 59 (#1127)

- `SA-0362` (#1127): a new test helper restated `_rebuttal_log` line for
  line, and two tests re-imported `Attempt` under an alias. **Bucket 3**,
  conventions. **Landed:** a review commit on #1127.

## 2026-11-10, spec loop run 60 (#1135, #1136, #1137)

- `SA-0363` (#1135): the three decline witnesses fed only a one-line parser
  error, so a reason that kept its newlines passed. **Bucket 1**, a witness
  that cannot fail. **Landed:** a review commit on #1135.
- `SA-0363` (#1135): two test files restated six git fixture helpers line for
  line. **Bucket 3**, conventions. **Landed:** a review commit on #1135.
- `SA-0364` (#1136): no witness migrated against the live record, though a
  refused live ref is the defect. **Bucket 1**, a witness that cannot fail.
  **Landed:** a review commit on #1136.
- `SA-0364` (#1136): no note sat between a blocker and a concern, so a
  position counted over asked findings passed. **Bucket 1**, a witness that
  cannot fail. **Landed:** a review commit on #1136.
- `SA-0365` (#1137): the origin read had no bound, so a wedged git could stall
  a cell's start. **Bucket 2**, a line that every host subprocess takes a
  bound. **Landed:** a review commit on #1137.
- `SA-0365` (#1137): `_origin_name` reads git through `Popen` only to dodge a
  session test's fake. **Bucket 3**. **Open:** b-16c819.

## 2026-11-11, spec loop run 61 (#1145)

- `SA-0368` (#1145): a docstring gave a reason a finish never shows, that the
  operator already saw a dropped gate result. **Bucket 3**, conventions.
  **Landed:** a review commit on #1145.
- `SA-0368` (#1145): a docstring and a comment called a batch-tree file and an
  `events.jsonl` line "the one record", which `CONTEXT.md` keeps for
  `refs/saffron/*`. **Bucket 3**, conventions. **Landed:** a review commit on
  #1145.

## 2026-11-11, spec loop run 62 (#1150)

- `SA-0369` (#1150): criterion 1's witness never drove a live cell whose
  subject read alone fails, so sending that cell to the volume passed it.
  **Bucket 1**, a witness that cannot fail. **Landed:** a review commit
  on #1150.
- `SA-0369` (#1150): criterion 2's witness asserted no failure line's cell
  error or volume error, so dropping either passed it. **Bucket 1**,
  a witness that cannot fail. **Landed:** a review commit on #1150.
- `SA-0369` (#1150): criterion 2's failed removal used a cell with no
  subjects, so dropping the cell's subjects passed it. **Bucket 1**,
  a witness that cannot fail. **Landed:** a review commit on #1150.
- `SA-0369` (#1150): criterion 2's empty volume lived in a separately named
  test, so writing an empty `patch.diff` passed the witness. **Bucket 1**,
  a witness that cannot fail. **Landed:** a review commit on #1150.
- `SA-0369` (#1150): both export paths wrote their own copy of `patch.json`,
  and the copies had already drifted. **Bucket 3**, conventions.
  **Landed:** a review commit on #1150.
- `SA-0369` (#1150): a docstring cited a measured fact to "see the spec",
  which points nowhere once the spec retires. **Bucket 3**, conventions.
  **Landed:** a review commit on #1150.

## 2026-11-11, spec loop run 63 (#1158)

- `SA-0371` (#1158): the witness checked the fresh cell's `created` set by
  equality, so a fresh empty set passed. REVIEW filed that wrong version
  `killed`, since its edit also changed the first cell. **Bucket 1**.
  **Open:** b-f06097. **Landed:** a review commit on #1158.
- `SA-0371` (#1158): comments and docstrings called the fresh cell "one
  retry", a word on the Attempt and Repair `_Avoid_` lines. **Bucket 1**.
  **Open:** b-8220e6. **Landed:** a review commit on #1158.
- `SA-0371` (#1158): a loop variable and test texts used "attempt" for one
  cell entry, though an attempt is one execution of a phase. **Bucket 3**,
  conventions. **Landed:** a review commit on #1158.
- `SA-0371` (#1158): a comment framed `_PROBE_CELL_UNENTERABLE` as the new
  fresh cell's summary alone. **Bucket 3**, conventions. **Landed:** a review
  commit on #1158.

## 2026-11-11, spec loop run 64 (#1162, #1164, #1166, #1167)

- `SA-0372` (#1162): the witness drove one entry order, so a reader list
  returned out of entry order passed. **Bucket 1**. **Landed:** a review
  commit on #1162.
- `SA-0372` (#1162): `run_task` restated the scheduler's own
  `_entry_subject` split. **Bucket 3**, conventions. **Landed:** a review
  commit on #1162.
- `SA-0372` (#1162): no assert read stdout after the `GitError` case, so a
  refusal line printed there passed. **Bucket 1**. **Landed:** a review
  commit on #1162.
- `SA-0372` (#1162): docstrings called a reader outside `touches`
  "exposed". **Bucket 3**, conventions. **Landed:** a review commit on #1162.
- `SA-0373` (#1164): the orphan guard's witness gave the orphan task no spec
  review row, so the guard's own branch never ran. **Bucket 1**.
  **Landed:** a review commit on #1164.
- `SA-0373` (#1164): three docstrings named the wrong generation, writer or
  predecessor. **Bucket 3**, conventions. **Landed:** a review commit on
  #1164.
- `SA-0374` (#1166): a copied comment named the wrong command. **Bucket 3**,
  conventions. **Landed:** a review commit on #1166.
- `SA-0379` (#1167): no witness drove an empty entries list, so dropping its
  guard passed. **Bucket 1**. **Landed:** a review commit on #1167.
- `SA-0379` (#1167): `_tracked_symlinks` restated the module's own `_git`,
  a test aliased a helper, and two comments described old behaviour.
  **Bucket 3**, conventions. **Landed:** a review commit on #1167.

## 2026-11-12, spec loop run 65 (#1169, #1170, #1171, #1172)

- `SA-0375` (#1169): a comment said `finish` rebuilds the tree, though
  nothing read the record yet. **Bucket 3**, conventions. **Landed:** a
  review commit on #1169.
- `SA-0375` (#1169): a comment justified a test value by a reversal no wrong
  version tests. **Bucket 3**, conventions. **Landed:** a review commit on
  #1169.
- `SA-0376` (#1170): the refusal witness restated the file's own
  `_RevisionWrite` double. **Bucket 3**, conventions. **Landed:** a review
  commit on #1170.
- `SA-0377` (#1171): no witness drove the one-failure `prose` suite the
  criterion named, so a hard-coded gate passed the whole file. **Bucket 1**.
  **Landed:** a review commit on #1171.
- `SA-0377` (#1171): two docstrings misnamed which head each reader reads,
  and one dropped two true facts. **Bucket 3**, conventions. **Landed:** a
  review commit on #1171.
- `SA-0377` (#1171): an assert that could never fail alone followed its
  positive form. **Bucket 3**, conventions. **Landed:** a review commit on
  #1171.
- `SA-0378` (#1172): the unstacked layer's control concern never anchored,
  so a drop on every line of its file passed. **Bucket 1**. **Landed:** a
  review commit on #1172.
- `SA-0378` (#1172): a failed `write-tree` returned an empty tree, so the
  next diff read the mirror's `HEAD` silently. **Bucket 1**. **Landed:** a
  review commit on #1172.
- `SA-0378` (#1172): the hash check and a docstring restated or misstated
  what the code does. **Bucket 3**, conventions. **Landed:** a review commit
  on #1172. **Open:** b-19f43a for the phase line spelled twice.
- `SA-0380` (#1178): the pool-cut match tests both ends of the cut text, and
  dropping either end passed, since no entry shared one end only. **Bucket
  1**. **Landed:** a review commit on #1178.
- `SA-0380` (#1178): an interrupt past a green task went undriven, so
  `Exception` widened to `BaseException` passed. **Bucket 1**. **Landed:** a
  review commit on #1178.
- `SA-0380` (#1178): a refusal still named only `READY_FOR_REVIEW`, and two
  lines said `ready_task` admits a raise. **Bucket 3**, conventions.
  **Landed:** a review commit on #1178.
- `SA-0380` (#1178): three witness docstrings said "Criteria" and labelled
  one criterion wrongly. **Bucket 3**, conventions. **Landed:** a review
  commit on #1178.
- `SA-0381` (#1183): a cut skipped for any draft holding `#` or `*` kept the
  witness green, since no minted draft carried either outside the cut keys.
  **Bucket 1**. **Landed:** a review commit on #1183.
- `SA-0381` (#1183): a test comment named the mutant it kills, which is
  rationale for the PR body. **Bucket 3**, conventions. **Landed:** a review
  commit on #1183.
- `SA-0381` (#1183): the witness imported `hash_artifact` in its body,
  beside the module's own import. **Bucket 3**, conventions. **Landed:** a
  review commit on #1183.

## 2026-11-13, spec loop run 68 (#1188, #1189, #1190)

- `SA-0384` (#1188): the witness put its one construct defect last, so a
  version returning moved defects first passed. **Bucket 1**. **Landed:** a
  review commit on #1188.
- `SA-0384` (#1188): the witness compared defects by line only, so a moved
  defect with a rewrite span or a lost offset passed. **Bucket 1**.
  **Landed:** a review commit on #1188.
- `SA-0384` (#1188): a docstring said a refused citation moved, at the
  commit where nothing moved, and another dropped the policy source.
  **Bucket 3**, conventions. **Landed:** a review commit on #1188.
- `SA-0384` (#1188): a test named a defect no construct holds
  `held_defect`. **Bucket 3**, conventions. **Landed:** a review commit on
  #1188.
- `SA-0385` (#1189): the wait renders a reset beside `events.when`, whose
  docstring calls itself the one place. **Bucket 3**, conventions.
  **Landed:** filed as b-e11fb7.
- `SA-0386` (#1190): the constant's comment named two copies and the spec
  that could not share them. **Bucket 3**, conventions. **Landed:** a review
  commit on #1190.

## 2026-11-14, spec loop run 69 (#1196, #1197)

- `SA-0387` (#1196): the witness's first call kept no old name for its
  "old name stays" pair, and each new name held its old one. So two wrong
  versions died only in a later call. **Bucket 1**. **Landed:** a review
  commit on #1196.
- `SA-0387` (#1196): a test docstring used "run" for one gate's execution.
  **Bucket 3**, conventions. **Landed:** a review commit on #1196.
- `SA-0388` (#1197): the batch witness compared each recorded `now` with
  itself. **Bucket 1**. **Landed:** a review commit on #1197.
- `SA-0388` (#1197): the rewritten `when` docstring dropped that its hostile
  stamps were measured. **Bucket 3**, conventions. **Landed:** a review
  commit on #1197.

## 2026-11-14, spec loop run 70 (#1202, #1203)

- `SA-0389` (#1202): the witness docstring cited `SA-0398`, not its own
  spec. **Bucket 3**, conventions. **Landed:** a review commit on #1202.
- `SA-0389` (#1202): a comment cited `census.py:78-82`, a line range in a
  file outside the diff. **Bucket 3**, conventions. **Landed:** a review
  commit on #1202.
- `SA-0389` (#1202): `renamed_out` wrote the exempt set's formula a second
  time to take a difference. It reduces to `accepted_renames - declared`.
  **Bucket 3**, one source. **Landed:** a review commit on #1202.
- `SA-0389` (#1202): the `fail` call asserted failure files alone, though
  the spec's notes ask for `(file, code)` pairs. **Bucket 1**. **Landed:** a
  review commit on #1202.
- `SA-0390` (#1203): the criterion 2 witness read the `EXHAUSTED` note by
  substring, so a site dropping the pushed note passed. **Bucket 1**.
  **Landed:** a review commit on #1203.
- `SA-0390` (#1203): a test comment tagged the review round that caused it.
  **Bucket 3**, conventions. **Landed:** a review commit on #1203.

## 2026-11-15, spec loop run 72 (#1214 to #1219)

- `SA-0393` (#1214): three claim members drove no witness. These were an id
  after a dot then an underscore, an id at a line's end, and a mixed-case or
  unknown prefix. Each mutant passed. **Bucket 1**. **Landed:** a review
  commit on #1214.
- `SA-0393` (#1214): two docstrings misstated what `spec_ids` reads and the
  record shape its parser takes. **Bucket 3**, conventions. **Landed:** a
  review commit on #1214.
- `SA-0393` (#1214): the test helper `_host_git` restated `_exec_in`'s byte
  handling. **Bucket 3**, one source. **Landed:** a review commit on #1214.
- `SA-0393` (#1214): `SPEC_ID_DIRS` spells `done` beside `RETIRED_DIRNAME`.
  **No bucket**, since an import cycle blocks the one source. **Open:**
  b-e447ea.
- `SA-0394` (#1215): two comments called the git index by another name.
  **Bucket 3**, conventions. **Landed:** a review commit on #1215.
- `SA-0395` (#1216): an added side that split a kept line read as inert, so
  a call placed before the find passed. **Bucket 1**. **Landed:** a review
  commit on #1216.
- `SA-0395` (#1216): the witness's patterns matched any `def` and any
  comment, wider than the shapes its note names. **Bucket 1**. **Landed:** a
  review commit on #1216.
- `SA-0396` (#1217): the inert read listed a file once per edit on it.
  **Bucket 3**, correctness. **Landed:** a review commit on #1217.
- `SA-0396` (#1217): the comment at the refusal did not say what it refuses.
  **Bucket 3**, conventions. **Landed:** a review commit on #1217.
- `SA-0397` (#1218): the note test restated the `prose` gate's limit and a
  narrower sentence split. **Bucket 3**, one source. **Landed:** a review
  commit on #1218.
- `SA-0398` (#1219): the witness matched one exact `git grep` argv, so a
  drifted argv with no stub passed. **Bucket 1**. **Landed:** a review commit
  on #1219.
- `SA-0399` (#1227): a detector that stripped each path part passed the
  sample, so exact comparison was pinned by nothing. **Bucket 1**.
  **Landed:** a review commit on #1227.
- `SA-0399` (#1227): the tripwire assertion carried no message telling a
  later author to narrow the test, as the spec asked. **Bucket 1**.
  **Landed:** a review commit on #1227.
- `SA-0399` (#1227): a comment said a retired spec ships to the directory,
  where `CONTEXT.md` says the operator moves it there. **Bucket 2**.
  **Landed:** a review commit on #1227.
- `SA-0400` (#1228): the declared witness left out the claim's second call,
  so a refusal made inside the probe cell passed it. **Bucket 1**.
  **Landed:** a review commit on #1228.
- `SA-0400` (#1228): three docstrings called the refusal a check, and one
  credited the probe with the host's refusal. **Bucket 2**. **Landed:** a
  review commit on #1228.

## 2026-11-16, spec loop run 75 (#1232, #1233)

- `SA-0401` (#1232): the witness checked a killed entry's reason only where
  the record held one, so a copied recorded reason passed it. **Bucket 1**.
  **Landed:** a review commit on #1232.
- `SA-0401` (#1232): an entry witness named without its file passed, so a
  witness on another file could be chosen. **Bucket 1**. **Landed:** a review
  commit on #1232.
- `SA-0401` (#1232): `names_file` read a non-ASCII letter as the end of a
  path, and a diff `integrity` refuses raised out of the module. **Bucket 1**.
  **Landed:** a review commit on #1232.
- `SA-0402` (#1233): the witness read `parent-versions.json` field by field,
  so dropped fields, a reversed order and a blank refusal summary passed it.
  **Bucket 1**. **Landed:** a review commit on #1233.
- `SA-0402` (#1233): a docstring named two sources of pairs where there are
  three, one said "errored", and one comment pointed at the wrong line.
  **Bucket 2**. **Landed:** a review commit on #1233.

## 2026-11-17, spec loop run 76 (#1239, #1240, #1241)

- `SA-0403` (#1239): the own-pairs witness compared one of three pairs whole,
  so a pair carrying another criterion's witness passed it. **Bucket 1**.
  **Landed:** a review commit on #1239.
- `SA-0403` (#1239): a fixture comment named a field the fixture lacks, a
  fixture field went unread, and a docstring miscounted the packaged
  commits. **Bucket 2**. **Landed:** a review commit on #1239.
- `SA-0404` (#1240): the main witness never collected the `test_m` witness, so
  REBUT's canary worked only in another test, and two declared wrong versions
  passed it. **Bucket 1**. **Landed:** a review commit on #1240.
- `SA-0404` (#1240): the checkout's policy differed from the export's in env
  alone, so test paths, inert patterns or gates read from the checkout passed.
  **Bucket 1**. **Landed:** a review commit on #1240.
- `SA-0404` (#1240): the output asserts searched the whole output, not the last
  line, and a stub went unannotated. **Bucket 1**. **Landed:** a review commit
  on #1240.
- `SA-0405` (#1241): a docstring dropped the witness from the guard text the
  code still builds, and a comment cited a file that does not exist.
  **Bucket 2**. **Landed:** a review commit on #1241.
- `SA-0405` (#1241): a fixture literal was split so `integrity` would not read
  `SA-1` as a citation. The operator kept it. **Bucket 1**. **Open:** filed
  as b-988eb9.

## 2026-11-17, spec loop run 78 (#1247, #1250, #1252)

- `SA-0406` (#1247): the `unreviewed` witness drove the guarded blocker only
  at number 1, so a guard renumbered after the drop passed it. REBUT's fix
  was a spy on a private helper. **Bucket 1**. **Landed:** a review commit on
  #1247.
- `SA-0406` (#1247): `_probe_entry` restated `probe_key`'s identity tuple by
  hand. **Bucket 2**. **Landed:** a review commit on #1247.
- `SA-0406` (#1247): three witness docstrings named the wrong criterion
  number. **Bucket 2**. **Landed:** a review commit on #1247.
- `SA-0407` (#1250): five witness cases asserted a state but not the line or
  record the claim names, so five wrong versions survived. **Bucket 1**.
  **Landed:** a review commit on #1250.
- `SA-0407` (#1250): a witness docstring said REBUT's end is always
  overridden, against criterion 2. **Bucket 2**. **Landed:** a review commit
  on #1250.
- `SA-0412` (#1252): the `prose` gate's perfect-tense rule passes "has run".
  **Bucket 1**. **Open:** filed as b-6b8896.

## 2026-11-18, spec loop run 79 (#1258, #1259, #1260, #1261, #1262)

- `SA-0408` (#1258): four witnesses left a claimed arrangement undriven. One
  used ids the chain check cannot parse, three cases ran without a `gh`, one
  seeded a single row, and one never read the moved head. **Bucket 1**.
  **Landed:** a review commit on #1258.
- `SA-0408` (#1258): a push-guard witness cited `SA-0330` for a rule
  `SA-0331` owns. **Bucket 2**. **Landed:** a review commit on #1258.
- `SA-0409` (#1259): an em-dash rewrite dropped the quotes that made a case
  name read as one phrase. **Bucket 2**. **Landed:** a review commit on #1259.
- `SA-0410` (#1260): no witness pinned `--literal-pathspecs`, which keeps a
  `touches` path that starts with `:` literal. Its docstring named a bracket
  instead. **Bucket 1**. **Landed:** a review commit on #1260.
- `SA-0411` (#1261): a comment said no row exists before the policy read,
  though `upsert_repo` writes one first. **Bucket 2**. **Landed:** a review
  commit on #1261.
- `SA-0411` (#1261): the third copy of the policy read at a commit.
  **Bucket 2**. **Open:** filed as b-8d3de1.
- `SA-0414` (#1262): criterion 2's witness never folded a bare task after a
  `run_finished`-only task and never read a bare row's `ended_at`.
  **Bucket 1**. **Landed:** a review commit on #1262.
- `SA-0414` (#1262): the diff deleted a `ponytail:` comment whose shortcut is
  still live. **Bucket 2**. **Landed:** a review commit on #1262.
- `SA-0414` (#1262): a task with no run fact folds onto the first row at its
  `base_sha`. **Bucket 1**. **Open:** filed as b-15c480.

## 2026-11-20, spec loop run 80 (#1271)

- `SA-0415` (#1271): every refused `covers` shape put its deciding entry
  first or alone. So a duplicate, blank or empty check confined to the
  first set or the first member passed. **Bucket 1**. **Landed:** a review
  commit on #1271.
- `SA-0415` (#1271): the docstring witness checked only for one literal
  phrase, so a docstring calling the list a firm rule passed. **Bucket 1**.
  **Landed:** a review commit on #1271.
- `SA-0415` (#1271): the last two criteria held different claims where the
  spec asked for twins, so a lookup keyed by claim text passed. **Bucket
  1**. **Landed:** a review commit on #1271.
- `SA-0415` (#1271): three docstrings said less than the code does. One
  said `driven_by` may name any test, one read "in both orders", and one
  never said a word before a full stop still matches. **Bucket 3**.
  **Landed:** a review commit on #1271.

## 2026-11-20, spec loop run 81 (#1278, #1279, #1281)

- `SA-0416` (#1278): `head_text`'s witness left its uncommitted edit
  unstaged, so a reader of the index passed as a reader of `HEAD`.
  **Bucket 1**. **Landed:** a review commit on #1278.
- `SA-0416` (#1278): `_new_side` still computed added-line spans that
  nothing read, and a test restated `_GitTree.head_text`. **Bucket 3**.
  **Landed:** a review commit on #1278.
- `SA-0417` (#1279): the findings witness never read the written records
  back as a `Finding`, so a record missing `severity` passed. **Bucket 1**.
  **Landed:** a review commit on #1279.
- `SA-0417` (#1279): the findings witness checked only each lens's first
  claim on the outcome, so redacting every other claim in place passed.
  **Bucket 1**. **Landed:** a review commit on #1279.
- `SA-0417` (#1279): the plan-write comment put redaction before
  extraction and dropped the never-read-from-`/work` half of the rule.
  **Bucket 3**. **Landed:** a review commit on #1279.
- `SA-0418` (#1281): three witnesses looked a task up in `kept` before
  asserting, so 15 wrong versions died by `KeyError` and not by an
  assertion. **Bucket 1**. **Landed:** a review commit on #1281.
- `SA-0418` (#1281): no witness made a repair or rebuttal turn a task's
  last cell attempt, so excluding either phase passed. **Bucket 1**.
  **Landed:** a review commit on #1281.
- `SA-0418` (#1281): a docstring said spec sessions run before or after
  any cell exists, where `CONTEXT.md` puts them in a critic cell.
  **Bucket 3**. **Landed:** a review commit on #1281.

## 2026-11-22, spec loop run 82 (#1290)

- `SA-0419` (#1290): no witness finished a refused run afterwards. So
  refusing every run with no task, dropping `ended_at`, or appending
  `run_finished` twice passed. **Bucket 1**. **Landed:** a review commit
  on #1290.
- `SA-0419` (#1290): no witness folded the unedited facts into a ledger
  with no status `CHECK`, so a fold refusing every status there passed.
  **Bucket 1**. **Landed:** a review commit on #1290.
- `SA-0419` (#1290): `finish_run`'s docstring dropped the sentence that a
  refused append raises with the status written, where the spec asked for
  a rewording. **Bucket 3**. **Landed:** a review commit on #1290.
- `SA-0421` (#1296): no witness drove the `None` half of the second
  claim, so an emit path that redacted only with a token passed.
  **Bucket 1**. **Landed:** a review commit on #1296.
- `SA-0421` (#1296): the first witness's `None` half printed one raw line,
  so a path that redacted all but one event passed. **Bucket 1**.
  **Landed:** a review commit on #1296.
- `SA-0421` (#1296): no witness asserted the `(redacted: ` suffix on a
  refused write, so a refused line that printed raw passed. **Bucket 1**.
  **Landed:** a review commit on #1296.
- `SA-0421` (#1296): `append`'s docstring said a refused write left the
  line unchanged, where it stores none. **Bucket 3**. **Landed:** a review
  commit on #1296.
- `SA-0422` (#1299): the first witness took the real host lock root and
  deleted live locks there. **Bucket 2**. **Landed:** a review commit on
  #1299.
- `SA-0422` (#1299): a spy's `KeyboardInterrupt` escaped `pytest.raises`
  and interrupted the session. **Bucket 1**. **Landed:** a review commit
  on #1299.
- `SA-0422` (#1299): no witness asserted a symlink target's text after a
  refusal, and none drove a lowercase contender. **Bucket 1**. **Landed:**
  a review commit on #1299.
- `SA-0422` (#1299): the copied holder helper printed `-1` where
  `home_lock` prints `unknown`. **Bucket 3**. **Landed:** a review commit
  on #1299.

## 2026-11-23, spec loop run 84 (#1305, #1308, #1309, #1310)

- `SA-0423` (#1305): `_raiser` was written twice in one test file.
  **Bucket 3**. **Landed:** a review commit on #1305.
- `SA-0423` (#1305): no witness asserted the base and head the push
  recorded. **Bucket 3**. **Landed:** a review commit on #1305.
- `SA-0426` (#1308): the new `detail` attribute docstring carried an
  em-dash, and the `prose` gate reads no attribute docstring. **Bucket 1**.
  **Landed:** a review commit on #1308, and b-e0e720 for the gate.
- `SA-0426` (#1308): a test docstring cited §5.4 for escaping that §5.7
  states, and another said "either" over three reasons. **Bucket 3**.
  **Landed:** a review commit on #1308.
- `SA-0426` (#1308): criterion 4's "short" FAILED line was 81 columns, so
  no line of that kind kept its reason at 80. **Bucket 3**. **Landed:** a
  review commit on #1308.
- `SA-0427` (#1309): the release probe matched `operation == LOCK_UN`, so
  an unlock spelled `LOCK_UN | LOCK_NB` survived criteria 4 and 5.
  **Bucket 3**. **Landed:** a review commit on #1309.
- `SA-0427` (#1309): an unlinked lock file was caught by an error alone,
  never an assertion. **Bucket 1**. **Landed:** a review commit on #1309.
  b-c2f264 holds the gate.
- `SA-0427` (#1309): `_relock_as_successor` was written twice across two
  test files. **Bucket 3**. **Landed:** a review commit on #1309.
- `SA-0424` (#1310): the `run_task` witness never asserted the whole set
  of warnings, so one naming another path survived. **Bucket 3**.
  **Landed:** a review commit on #1310.
- `SA-0424` (#1310): the `began_write` comment read as the reverse of the
  code. **Bucket 3**. **Landed:** a review commit on #1310.
- `SA-0424` (#1310): two docstrings told the history of removed lines.
  **Bucket 2**. **Landed:** a review commit on #1310.

## 2026-11-24, spec loop run 85 (#1315)

- `SA-0425` (#1315): the criterion 1 witness read each death row's REBUT
  line only for "ran out", so a line losing its own error survived.
  **Bucket 3**. **Landed:** a review commit on #1315.
- `SA-0425` (#1315): two comments wrote a bare "stage" and "pool", which
  `CONTEXT.md` lists to avoid. **Bucket 1**. **Landed:** a review commit on
  #1315, and a record line on item 174 for the gate.

## 2026-11-27, spec loop run 86 (#1327, #1336, #1337, #1333)

- `SA-0429` (#1327): a test helper restated `_seed_task`. **Bucket 3**.
  **Landed:** a review commit on #1327.
- `SA-0429` (#1327): the repeat adopt the witness called red was a decline,
  not a red re-gate. **Bucket 3**. **Landed:** a review commit on #1327.
- `SA-0429` (#1327): two comments went stale beside the change. **Bucket 2**.
  **Landed:** a review commit on #1327.
- `SA-0431` (#1336): the raised pair's summary line was pinned only by
  substring. **Bucket 3**. **Landed:** a review commit on #1336.
- `SA-0431` (#1336): five docstrings still said only anchored concerns are
  answered. **Bucket 2**. **Landed:** a review commit on #1336.
- `SA-0431` (#1336): REBUT left a test file unformatted, so the cell ended red
  on format alone. **Bucket 1**. **Landed:** a review commit on #1336, and a
  record line on b-0bd346 for the repair turn.
- `SA-0432` (#1337): seven probe gaps, among them a keepalive witness that drove
  one push and an interrupt witness that let a live ssh pass. **Bucket 3**.
  **Landed:** a review commit on #1337.
- `SA-0432` (#1337): the stall witness never read that a refusal reached ssh.
  **Bucket 3**. **Landed:** a review commit on #1337.
- `SA-0432` (#1337): the keepalive members never read that their own stand-in
  ran. **Bucket 3**. **Landed:** a review commit on #1337.
- `SA-0441` (#1333): the preserve witness never drove a state outside the kept
  set or an empty url. **Bucket 3**. **Landed:** a review commit on #1333.
- `SA-0441` (#1333): a docstring cited `cli.py` by line. **Bucket 2**.
  **Landed:** a review commit on #1333.

## 2026-11-28, spec loop run 87 (#1341 to #1352)

- `SA-0438` (#1348): the stack witness never drove an edited parent, and the
  cross-batch hop keyed on a task id a later push replaces. **Bucket 3**.
  **Landed:** by-hand commits on #1348.
- `SA-0438` (#1348): a fixture named a spec `TE-OTHER`, which fails the id
  pattern. **Bucket 1**. **Open:** b-9fef65.
- `SA-0440` (#1341): the owned-claim witness never read the writer's prompt.
  **Bucket 3**. **Landed:** a review commit on #1341.
- `SA-0440` (#1341): a docstring and a test comment misnamed what each check
  narrows. **Bucket 2**. **Landed:** a review commit on #1341.
- `SA-0442` (#1342): the held cases caught only `Exception`, and the tests
  restated the lock suite's helpers. **Bucket 3**. **Landed:** a review commit
  on #1342.
- `SA-0435` (#1344): the witnesses matched messages with `match=`, which reads
  the assertion rewrite too. **Bucket 3**. **Landed:** a review commit on #1344.
- `SA-0436` (#1345): the scan witness had no positive case. **Bucket 3**.
  **Landed:** a review commit on #1345.
- `SA-0443` (#1347): the forge witness had no positive pass with the guard
  unset. **Bucket 3**. **Landed:** a review commit on #1347.
- `SA-0443` (#1347): a Dockerfile comment ran past two lines. **Bucket 2**.
  **Landed:** a review commit on #1347.
- `SA-0447` (#1349): the witness never ran the forge test's own calls under a
  forced dubious ownership. **Bucket 3**. **Landed:** a review commit on #1349.
- `SA-0447` (#1349): a docstring named an assertion the test lacks. **Bucket 2**.
  **Landed:** a review commit on #1349.
- `SA-0448` (#1350): no witness put a section after the notes, so a section
  running to the body's end passed. **Bucket 3**. **Landed:** a review commit
  on #1350.
- `SA-0449` (#1351): the witness never compared the comment with the
  docstring, so the spec's own fourth wrong version passed. **Bucket 3**.
  **Landed:** a review commit on #1351.
- `SA-0449` (#1351): the comment left out `re-verify:`, which the docstring
  names. **Bucket 2**. **Landed:** a review commit on #1351.
- `SA-0450` (#1352): the witness passed a build that decides with its own regex
  beside the imported one, the spec's third wrong version. **Bucket 3**.
  **Landed:** a review commit on #1352.

## 2026-11-29, spec loop run 88 (#1360, #1361, #1363)

- `SA-0445` (#1360): the `keep_dir` docstring named one error return of the
  several that keep text. **Bucket 2**. **Landed:** a review commit on #1360.
- `SA-0444` (#1361): the helper witness never checked HEAD reached either repo,
  so a helper building an empty head-only repo passed the whole module.
  **Bucket 3**. **Landed:** a review commit on #1361.
- `SA-0444` (#1361): the README never said the tests need HEAD's history back
  to the bundle's prerequisite. **Bucket 2**. **Landed:** a review commit on
  #1361.
- `SA-0444` (#1361): new README prose carried em-dashes, a semicolon and long
  sentences, outside the scope of `prose`. **Bucket 1**, gate scope
  (b-e9cd43). **Landed:** a review commit on #1361.
- `SA-0444` (#1361): three test comments gave reasons that were false or
  misread. **Bucket 2**. **Landed:** a review commit on #1361.
- `SA-0446` (#1363): the mutants docstring counted readers it never named, and
  a test imported a base-level name in a function body. **Bucket 2**.
  **Landed:** a review commit on #1363.
- `SA-0446` (#1363): REBUT added a suppression for a lint rule the repo never
  enables. **Bucket 1** (b-8826cf). **Landed:** a review commit on #1363.

## 2026-11-30, spec loop run 89 (#1367, #1368, #1369, #1370)

- `SA-0455` (#1367): `migrate.py` copied `scheduler.STALE_PUSH_STATES`
  under its own name, and nothing tied the two. **Bucket 2**. **Landed:** a
  review commit on #1367 pinned them equal. Finish 113's follow-up
  `SA-0461` (#1372) then imported the set.
- `SA-0455` (#1367): two lines named `REVIEW_INCOMPLETE` but cited only the
  older item. **Bucket 2**. **Landed:** a review commit on #1367.
- `SA-0457` (#1368): the `attach_mutants_at` docstring said only `run_task`
  refuses an inline mutant, which the diff made false. **Bucket 2**.
  **Landed:** a review commit on #1368. Finish 113 drafted a revert of it
  (b-651e80), which the operator dropped.
- `SA-0457` (#1368): the mutants header claims a read of the ref on paths
  that read nothing. **Bucket 2**. **Landed:** kept as b-e074df, since the
  prompt file was forbidden.
- `SA-0456` (#1369): the follow-up witness never read the resend prompt, so a
  send-back with no citation reason passed it. **Bucket 3**. **Landed:** a
  review commit on #1369.
- `SA-0456` (#1369): `"/dev/null"` was written out twice in one function.
  **Bucket 2**. **Landed:** a review commit on #1369.
- `SA-0458` (#1370): the witness asserted a string's own tail as its suffix,
  and a comment denied a copy the file holds. **Bucket 3**. **Landed:** a
  review commit on #1370.

## 2026-12-01, spec loop run 90 (#1381, #1382, #1383)

- `SA-0462` (#1381): the landing witness drove `READY_FOR_REVIEW` alone, so
  a check gated on the pending states passed it. **Bucket 3**. **Landed:** a
  review commit on #1381.
- `SA-0462` (#1381): the adopt fake answered any url, so asking about the
  named pull request instead of the carried one passed. **Bucket 3**.
  **Landed:** a review commit on #1381.
- `SA-0462` (#1381): the adopt witness restated `_ADOPTABLE_STATES` as a
  literal set. **Bucket 2**. **Landed:** a review commit on #1381.
- `SA-0462` (#1381): no witness drove an `identical` compare on adopt, a
  left line beside a merged task, or a moved row's merged head. **Bucket 3**.
  **Landed:** a review commit on #1381.
- `SA-0462` (#1381): a comment said a stamped `ORPHANED` row attaches a pull
  request. **Bucket 3**. **Landed:** a review commit on #1381.
- `SA-0464` (#1382): four witnesses left a matching predecessor, an uncached
  unreadable answer, a pushed stack's reads and a matching base undriven.
  **Bucket 3**. **Landed:** a review commit on #1382.
- `SA-0464` (#1382): `branch_heads`' docstring said every other base raised,
  and dropped the never-cached rule. **Bucket 3**. **Landed:** a review
  commit on #1382.
- `SA-0464` (#1382): a docstring used "parent", which `CONTEXT.md` avoids.
  **Bucket 1**. **Landed:** a review commit on #1382.
- `SA-0463` (#1383): the one-parent witness drove the earlier-push and
  unresolved rows in one state only. **Bucket 3**. **Landed:** a review
  commit on #1383.
- `SA-0463` (#1383): no witness seeded a kept adopt over no earlier push,
  though a comment said one did. **Bucket 3**. **Landed:** a review commit on
  #1383.
- `SA-0463` (#1383): `push_unpackaged_work`'s docstring dropped two of the
  guard's refusals. **Bucket 3**. **Landed:** a review commit on #1383.
