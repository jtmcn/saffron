# Spec chain feedback, 2026-11-18

Continues `docs/evidence/2026-11-17-spec-chain-feedback.md`. Check numbers
carry on from its 69. The chain took b-c12d39 after spec loop run 79
merged, from `f1068af4`.

## SA-0415 (b-c12d39)

One writer, two reviews, and a fixture pass after the second review. The
writer killed 37 wrong versions on its first prototype. The two reviews
added 26 more, and the prototype killed every one.

The writer measured the negation word list over the done corpus. It
matched 1233 of 1580 claims, and 19 of 25 sampled hits were real negative
clauses. The operator chose to print those lines as concerns in
`driver.py check` and to block only on an undriven member.

Round 1 found two blockers and five concerns.

- No witness pinned the negation line's text, though the driver splits on
  its ending.
- No witness saw lines from two criteria in one call. So a hard-coded
  `criterion 1`, or a walk that stopped at the first flagged criterion,
  passed.
- The concerns: a `positive_case` that skipped member lines, driven wrong
  versions at the edges of their list, members in sorted order, a blank
  check by emptiness, and a hand edit the spec described wrongly.

Round 2 found two blockers and two concerns, all one class.

- The last criterion never yielded a line, so a walk that skipped it
  passed. The first and last members of each set were driven, so a walk
  that dropped either passed.
- The twins with and without a `positive_case` sat in no fixed order, so a
  flag carried across criteria passed.

The writer applied round 2's fixes on its prototype, and the caller ran no
third review. The writer placed the quiet claim third from last rather
than second to last. It measured that a flag lagging one criterion passes
when a quiet claim sits between the twins.

Size crossed the 2400 split line after each round: 2380, then 2460, then
2608 tokens. Every added token is a test fixture. The cell's size gate
counts 461 tokens against 3000, so the spec stays whole.

## What the reviews keep finding

Both rounds found check 65's class, after a writer whose brief named it.
Round 1 found the first member at an edge. Round 2 found the last one.
Neither round's fix reached the other edge until a reviewer read for it.

## Checks to build

70. Every fixture puts a deciding member at both edges in turn, first and
    last, and a third case between them. A walk that drops either edge
    then fails.
71. A loop over criteria, sets or members carries no flag across
    iterations unless a witness puts the reader of that flag after its
    writer.

## SA-0416 (b-32b3db)

One writer, two reviews, and a fixture pass after the second review. The
chain began on 2026-11-18 and ended on 2026-11-20, after a weekly usage
limit cut the second review off mid-read. The writer measured the gap on
this repo's tree: an edit to line 200 of `SCHEMA` derived nothing. Its
first prototype killed 15 wrong versions, and the reviews brought the
count to 20.

Round 1 found one blocker and one concern.

- The refusal witness refused every call, so `ls-tree` raised first. The
  blob read's own refusal branch never ran. A blob read that returns
  `None`, as `read_at_head` does, passed.
- The notes gave the string pattern in YAML escaping for a Python dict,
  and no fixture used a single quote.

Round 2 found one blocker.

- No witness diff held two non-test files whose added lines differ. So a
  line set built once, outside the per-file loop, passed.

The writer measured every fix, and no third review ran. Budget rose from
58 to 62 after round 1, since the old ceiling cleared the worst review
plus rebut by $0.32.

## What this chain adds

Both blockers sit after the decisive step: a second call, and a second
file. Check 67's class reached both. Neither brief named a second call or
a second file.

72. A witness for a function that makes two calls in sequence refuses the
    second call alone, with the first call passing through.
73. A witness for a per-file loop holds two files in which the second
    file's line numbers would read differently under the first file's set.

## SA-0417 (b-3a3081)

One writer, two reviews, and a fixture pass after the second review. No
review found a blocker. Each found concerns that named wrong versions the
writer had not run, and each such version survived once measured.

Round 1 named four. A findings walk that redacted only each claim
survived. So did a redaction skipped when the token is `None`, a plan
parsed and dumped again, and a default log that read the environment's
token. Every placed credential sat in a claim, and every drive handed a
token.

Round 2 named two more. A plan dumped again with `indent=2` wrote the
same bytes as the block, since the block was itself that dump. A fallback
to the environment survived in `run_task` and in both PACKAGE logs,
because no `None` call set the environment.

The writer measured each fix, and no third review ran. The spec carries
no mutant: `saffron mutant` refused the writer's, because its `find` is
new at base. The writer ran 30 wrong versions, and all died.

## What this chain adds

Both rounds found the same shape. The witness held every input the
change handles in one form, so a wrong version that handles only that
form passed. Check 67 names a set's members. It does not ask which form
each member takes.

74. A witness for a function that takes an optional value drives the
    absent case as well, with every fallback source set to a value it
    can see.
75. A witness that compares bytes uses an input that no default
    serializer reproduces, so a parse and a re-dump changes them.

## SA-0418 (b-952c34)

One writer, two reviews, and a fixture pass after the second review. The
writer took about 72 minutes for the draft and 18 and 20 for the two
revisions. Each review took about 11 minutes.

Round 1 found one blocker. The function under change already picks the
last gated attempt as the diff's generator. A rule tied to that attempt
passed every witness, because each fixture task gated its last cell
attempt. Check 67 named the set's members but not the rule beside it.
Round 1 also found a mutant the writer had called impossible. The line
`math.floor(ceilings.timestamp)` survives the change, so the spec now
carries one.

Round 2 found one blocker. The spec described base's shared-floor guard
as wider than it is. The prototype had widened it silently, and the
writer read the claim from the prototype. Check 5 resolved the citation
but not the sentence. The operator kept base's rule, and the measured
table did not move. Round 2 also named a rule in which every cell
attempt claims its span. It survived once measured, and a new fixture
member kills it. The writer ran 25 wrong versions, and all died.

## What SA-0418 adds

76. A witness for a selection rule also kills each selection the same
    function or its module already makes, run as a wrong version.
77. Each sentence that says what base does is read at base, never from
    the prototype, before the prototype's measurements are quoted.

## SA-0419 (b-7431a2)

One writer, two reviews, and a fixture pass after the second review. The
writer took about 21 minutes for the draft and 16 and 13 for the two
revisions. Each review took 5 to 7 minutes. Neither review found a
blocker.

Round 1 found that the fold's refusal never met `PASSED` or `DRAINED`.
Both are members of sets the same module already declares. The fix added
those two values. Round 2 then found `FAILED`, the other member of the
preflight set, refused nowhere. So the first fix named members and not
the set. Round 2 also found the fold's twin of a refusal placed after the
commit, which criterion 1 already drove. The writer ran 30 wrong
versions, and all died.

## What SA-0419 adds

78. When a refused set borrows from a declared set in the same module,
    every member of the declared set is a refused case.
79. A refusal a criterion drives before and after a commit is driven the
    same way on each path the claim names.

## SA-0421 (b-0f5493)

One writer, two reviews, and the delegate's fixes after the second. The
writer took about 34 minutes for the draft and 5 for the revision. The
reviews took about 11 and 9 minutes.

Round 1 found two blockers. The over-bound member was a clean event, so a
version that returned the handed event whenever it bounded passed. The
other was measured by the delegate: `append`'s new return type broke `ty`
at two test call sites outside `touches`. Round 1 also found the refused
write undriven in `run_task`'s closure, and DESIGN.md text that claimed
too much. The delegate's hand edit had missed a second DESIGN.md sentence,
which the writer had not named either.

Round 2 found no blocker. The budget cleared REBUT's history by $0.32, so
it rose to $60. Two DESIGN.md sentences named too few emitters.

## What SA-0421 adds

80. A change to a function's return type runs `ty check` on the prototype.
    Every site that passes the function as a value is in `touches`.
81. A hand edit to a protected document greps the whole document for each
    claim the change falsifies, not only the sentence the item names.

## SA-0422 (b-d9ed45)

One writer, two reviews, and a final writer round. The writer took about
33 minutes for the draft. Round 1's revision ran long, since the host was
busy with a batch. Each review took 10 to 13 minutes.

Round 1 found no blocker and eight concerns. A fixed `/tmp` lock root
trusted a directory or symlink another uid could plant. The scope cut was
stated in one direction only. No witness drove PACKAGE under the lock. The
claim said "every home on the host" over a root per uid. Round 2 found
two concerns. A mode check relied on the host's umask. No member drove an
unsafe root and a held lock at once. It also cited a line range wrongly,
and the writer showed this with the file at base. The writer ran 27 wrong
versions, and 26 died. The racy one is named in the notes.

## What SA-0422 adds

82. A witness that checks a file mode sets the umask it assumes.
83. A path a change creates outside the batch tree is checked for owner,
    type and symlink before it is used.

## SA-0423 (b-bc54d1)

One writer, two reviews, and a final writer round. The writer took about
33 minutes for the draft and 6 for each revision. Each review took about
11 minutes.

Round 1 found no blocker and four concerns. The guards' witnesses drove
three exception families, and `KeyboardInterrupt` on one path only. A
ledger check was vacuous because an earlier call had already written the
state it read. A rewritten case checked a mark no reader sees. Round 2
found three blockers in the same class. Every exception the revision
added was a `RuntimeError` subclass, so a guard naming `RuntimeError`
passed. A guard that also wrapped the ledger write passed as well. The
final round added a test-local `Exception` subclass on each path. The
writer ran 41 wrong versions, and all died.

## What SA-0423 adds

84. A claim that a guard catches `Exception` is driven with a test-local
    `Exception` subclass on each path, since named kinds share bases.
85. A guard's upper edge is driven too: the statement before the guarded
    one raises, and the witness expects it to escape.

## SA-0424 (b-9eceda)

One writer, two reviews, and a final writer round. The writer took about
56 minutes for the draft and 18 for the first revision. Each review took
about 13 minutes.

Round 1 found one blocker. The spec let a cell split `append`'s one
`except` clause, so the mutant's `find` could match twice or never. A
warning printed one event late passed every emitter witness, because a
second event always followed each fault. The writer measured that it
survived. Round 1 also found that step 6 was built on the prototype's
`SA-0421` rather than the open pull request. Round 2 found one blocker.
The only two-fault log met its faults in one order, so a version that
swapped which flag triggers each warning passed. It also found that the
spec paraphrased the mutant. The writer ran 55 wrong versions, and 54
died. The survivor behaves like correct code.

## What SA-0424 adds

86. A claim over two faults drives both orders, and a fault as the log's
    last event.
87. A spec whose mutant pins a construct tells the cell to keep that
    construct, and never says that a mutant pins it.
88. A child's prototype builds on its parent's open pull request when one
    exists, not on the parent's prototype.

## SA-0425 (b-f582ee, b-b8f0d9)

One writer, two reviews, and a final writer round. The delegate first
reproduced the defect on main with a stub that raised deaths into
`_RebutCap`. The draft took about 52 minutes. Each review took 8 to 9
minutes.

Round 1 found one blocker. In the verdict stage, a death followed by a
second lens met the refusal branch, which set the cut. Every witness row
had one lens. Round 1 also found that an older test drove its cut with a
turn ceiling. It stayed green under the new rule and stopped guarding
`SA-0407`'s reset. Round 2 found no blocker. Two concerns named members
reached only through a sequence of sessions in one stage. A third named
the bare words "stage" and "pool" a cell would copy. The writer ran 22
wrong versions, and 20 died. The two survivors behave like correct code.

## What SA-0425 adds

89. A rule keyed on spend drives each sequence of sessions that can share
    one pool, not only one session per stage.
90. A change that narrows when a predicate fires reads every existing test
    that drove the old predicate, whether or not it still passes.

## SA-0426 (b-18fa39)

One writer, two reviews, and the delegate's own last edit. The delegate
first rebuilt finish 103's draft from the mirror and measured pytest's
80-column cut. The draft took about 28 minutes and the revision about 20.
Each review took 7 to 8 minutes.

Round 1 found one blocker. A test outside `touches` requires `GATES.md` to
name every failure field, and `GATES.md` is forbidden. The prototype ran
its witnesses and not the suite. Round 1 also found two readers the new
field reached: `migrate`'s top-up and the PR body's table. Round 2 found
no blocker. One concern named a witness whose detail held a pipe alone,
where the claim says the detail is escaped as the message is.

## What SA-0426 adds

91. A spec that adds a contract field runs the whole suite on its
    prototype, since a test may enumerate the fields.
92. A witness for an escape drives every character class the escape
    handles, not only the first one.

## SA-0427 (b-708b05)

One writer, two reviews, and a final writer round. The draft took about 37
minutes, the revision about 23 and the final round about 20. Each review
took 6 to 8 minutes.

Round 1 found no blocker and four concerns, all on one ordering criterion.
Its witness was red against its mutant and never measured against base,
where nothing truncates on release. It drove one of two locks and one
ending, and its seam was measured on a newer Python than the cell runs.
Round 2 found no blocker. One concern named two claims that the release
window contradicted. Another named a docstring already at its line limit.
The last three named wrong versions no command had run. The final round
killed all ten.

## What SA-0427 adds

93. A witness for an ordering runs against base as well as its mutant,
    since base may already satisfy the order by doing nothing.
94. A spec that adds a sentence to a docstring counts that docstring's
    lines at base against the gate's limit.

## SA-0429 (b-619b7d)

One writer, two reviews, and a final writer round. The draft took about 29
minutes. The delegate then sent it back before any review, because the
writer had measured a red adopt that admitted the child and left it out of
scope. That revision took about 27 minutes, and the next two about 2 and 4.
Each review took 11 to 12 minutes.

Round 1 found no blocker and three concerns. The size estimate sat 16 lines
under the prototype, and the measured figure prices past 80% of the
ceiling. No witness adopted one pull request red twice. A window between
two ledger writes stays open until adopt is retried. Round 2 found no
blocker. Its two concerns were members no witness drove: a repeat on the
same head, and a row with no push. The final round killed all three
wrong versions it added.

## What SA-0429 adds

95. A claim about a retried command drives the retry on the same input,
    not only on a fresh one.
96. A spec's size estimate is read from the prototype's numstat, never
    fitted to the 80% line.

## SA-0430 (b-f7db70)

One writer, two reviews, and a final writer round. The draft took about 28
minutes and found that the merged `SA-0429` contradicted it. Each passed
alone, and together they failed `tests/test_cli.py`. The delegate chose to
land `SA-0430` first, and the writer amended `SA-0429` in the same commit
after measuring both prototypes together. The revisions took about 8, 8 and
8 minutes. Each review took 10 to 11 minutes.

Round 1 found one blocker. Criterion 2 refused a dead revision's retry,
because a batch mints a fresh task and the dead row carries no push. Round 1
also found an unpinned row order and a smoke test that still took `SA-0429`.
Round 2 found no blocker. Its first concern was a hole the fix opened: an
adopted `ORPHANED` row records the operator's head as its own push. The
final round closed it, and all 28 declared wrong versions were killed, each
by its own criterion's witness.

## What SA-0430 adds

97. A spec whose subject overlaps a queued spec's applies both prototypes
    together and runs both specs' witnesses before its first review.
98. A rule that grants ownership from a row's recorded push names which
    writers record that push, adopt included.
99. Each wrong version is run against its own criterion's witness alone,
    so a kill is attributed to the witness that claims it.

## SA-0431 (b-c2f264)

One writer, two reviews, and a final writer round. The draft took about 51
minutes. The writer landed the `witness.assertion` policy field by hand, and
the operator approved it as drafted. The revisions took about 20 and 7
minutes. The reviews took about 14 and 11 minutes.

Round 1 found two blockers. Every witness declared a pattern that meant
"starts with assert", so a core that hard-coded those words passed all six.
No row held two raised witnesses, so a wrong join passed. Round 1 also found
that an unanchored host-filed concern never reached REBUT. Round 2 found the
first blocker's class again, in criteria 4 and 6, and a stale pair count.
The final round ran every route under a `KeyError` pattern, and all 54
declared wrong versions were killed, each by its own criterion's witness.

The size estimate rose from 132 to 150 lines as stale sentences came into
scope. `check` blocks it at `elevated`, and the delegate accepted that,
since the `size` gate counts 499 of its 1300 tokens.

## What SA-0431 adds

100. A rule that reads a declared pattern drives at least one row under a
     pattern that disagrees with the obvious default, on every route that
     reads it.
101. A claim that names each member of a list drives a row with two members.
102. A change that lets a finding past a filter reads every docstring and
     document that says only one kind passes.

## SA-0432 (b-65eb8f)

One writer, two reviews, and a final writer round. The draft took about 35
minutes, the revisions about 9 and 5, and the reviews about 9 and 6. Neither
review found a blocker.

Round 1 found that criteria 3 and 4 drove `push` alone, not `append` with a
remote. It also found that the witness timing and git's behaviour were
measured on the host only. The cell image showed two failures the host never
shows. A git config write failed from the mounted worktree, and a spy's
annotation raised on the image's Python 3.12. The image also carries git
2.47.3, where the older notes named 2.39.5. Round 2 found that the
witnesses never showed git reaped, and that an unreadable config read had
no driver. The final round killed all 20 declared wrong versions, each by
its own criterion's witness.

## What SA-0432 adds

103. A spec whose witnesses spawn processes or read the toolchain runs them
     once in the cell image before its first review.
104. A claim that a process is gone asserts that process's own state, not
     only its children's output.

## SA-0434 (b-bc8343)

One writer, two reviews, and a final writer round, run beside three other
chains in worktrees of their own. Neither review found a blocker. Round 1
found that no mutant was declared. The writer found that mutants reach
`refs/saffron/mutants` only through `saffron mutant`, after the spec
merges, and wrote a file for the delegate to push. Round 2 found a phase
row whose fixture peak sat above the commit review's, so a row that also
read it passed. The final round moved one fixture value and killed all 29
declared wrong versions, each by its own witness.

## What SA-0434 adds

105. A claim that no other row reads a new phase's attempts checks each
     row's fixture peak against the new phase's peak, row by row.
106. A spec whose mutant edits shared code says the kill does not single
     out the new behaviour.

## Spec loop run 86's chains

The chains below ran beside batch 110 and its finish. Each wrong-version count is the spec's own `wrong_versions` total
at `0fe0d509`. The round summaries come from the delegate's notes and each
spec's commit log.

## SA-0435 (b-281f0a)

One writer, two reviews, and a final writer round. Each review found one
blocker. Round 1 found a preserves witness beside a refused one with no
fixture that mixed them. Round 2 found two refused witnesses that no row
drove together. The writer found that pytest truncates a long list item in
its failure text. The spec declares 15 wrong versions.

## SA-0436 (item 43)

One writer, two reviews, and a final writer round. Neither review found a
blocker. Round 1 found a lambda exemption no witness drove. Round 2 found
shas that were uniform along their length, so a prefix check passed. The
spec declares 24 wrong versions.

## SA-0437 (b-ef8543)

One writer, two reviews, and a final writer round. Round 1 found one blocker,
which led to a redesign away from `warnings.warn`. Round 2 found that the
`dead` gate could not see the new reader outside its roots. The operator
approved a deadcode allow line, as for `SA-0415`. The spec declares 17 wrong
versions.

## SA-0438 (b-910cef)

One writer and three reviews. Round 1 found one blocker, a layer above the
stack base. Round 2 found two, a stack base that is no layer and the parent's
own pull request. A final round closed both. After `SA-0429` merged, five
citations moved and needed a refresh as #1338. The spec declares 18 wrong
versions.

## SA-0440 (b-cc87b1)

One writer, two reviews, and a final writer round. Neither review found a
blocker. The concerns were "queued" read against §4.2.1, undriven members,
and an ADR 7 amendment. The spec declares 16 wrong versions.

## SA-0442 (b-d9ed45)

One writer, two reviews, and a final writer round. Round 1 found one blocker,
a holder text that named the wrong caller. Round 2 found three witness
concerns. The writer replaced a runtime `ls` check with the lock, on measured
evidence. The spec declares 29 wrong versions.

## SA-0443 (b-71f95f)

One writer and two reviews, neither with a blocker. The commit log shows
one revision. The writer measured the CONNECT caller by replay. A
cell-marked probe of the base image's git stays with the operator. The spec
declares 9 wrong versions.

## SA-0444 (b-055fa3), written as SA-0441

One writer, two reviews, and a final writer round. Round 1 found one blocker,
the hostile witness's `diff --git` assertion. Round 2 found two, a non-alphabet
character mid-bundle and a stale CI comment. `driver.py check` blocked the
size, and the operator overrode it. Finish 110's follow-up took `SA-0441`, so
the spec moved to `SA-0444`. The spec declares 23 wrong versions.

## SA-0445 (b-298b1c) and SA-0446 (b-216235)

The first writers for both items stopped before drafting, because each needed
`saffron/cli.py` while `SA-0429` held it. Once `SA-0429` merged, two writers
ran in parallel, and `SA-0446` stacked on `SA-0445`.

- `SA-0445`: two reviews, no blocker. Round 1 found an absolute host path in a
  record fact, an undriven rate-limited position, and an unnamed third-turn
  route. Round 2 found the raised rejected window undriven. 26 wrong versions.
  The writer found the item's premise partly stale: the review text was whole
  in the event log. Merged as #1339. Its edit mutant could not be pushed from
  `main`, because `saffron mutant` counts the fixed text at HEAD.
- `SA-0446`: two reviews, no blocker. Round 1 found prompt sentences in Python
  strings that dodged the prompt-is-a-file rule, the word "clone", two undriven
  seed commits and an unasserted order. Round 2 found a `TypeError` from mixed
  keys. 28 wrong versions. Merged as #1340.

## What run 86's chains add

107. A spec that names a count of a test's failure text checks pytest's
     truncation of long list items first.
108. A witness that compares shas uses values that differ along their whole
     length.
109. A spec whose new reader sits outside the `dead` gate's roots names the
     allow line in its first draft.
110. A spec cut while another touches its cited files refreshes its
     citations before its cell, once that sibling merges.
111. A spec takes its id only once its pull request holds it, and a finish
     reads open spec pull requests before it mints.

## SA-0456 (b-296f38)

One writer, two reviews and a final writer round. Round 1 found no blocker
and four concerns. A ranged `/dev/null` kept the bare-citation anchor, so a
bare range after it passed silently against an earlier file. It also left
its clause open. A suffix match passed the near misses, and the budget margin
was thin. Round 2 found one blocker on the same axis: which names a nameless
citation takes after the token was unpinned, and two builds passed. The final
round drove both forms' clause state with four more paragraphs. 16 wrong
versions, 15 run as edits and killed.

112. A spec that makes a token stop counting names what the parser's state
     holds after it: the anchor, the clause and the previous clause.

## SA-0455 (b-4377fa)

One writer with a scope widening before review, two reviews, and a final
round by hand. The writer found `saffron migrate` folds a kept, adopted
`REVIEW_INCOMPLETE` row's push as trusted, and the operator took that fix
in. Round 1 found no blocker. It asked for a mutant, a migrate docstring
rewrite, a §5.5 hand edit and honest reader drivers, and raised the budget
margin. Round 2 found one blocker: the planned mutant sat on the line the
cell must rewrite. It also found the §5.5 and `CONTEXT.md` sentences named
one exit of two. 19 wrong versions, all run as edits and killed.

113. A mutant pins text the change leaves alone, never the line it edits.
114. A hand edit that names how a state is left names every exit §3.3 lists.
