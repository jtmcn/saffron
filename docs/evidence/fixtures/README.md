# The fixtures' commits are kept alive by `refs/fixtures/*` and `heads.bundle.b64`. Do not delete either.

Each fixture freezes one merged pull request's diff, spec body, gate summary and
context, and declares the defects a critic lens should raise against it. The
frozen files in each directory are the inputs a scoring pass actually reads.

What makes them trustworthy is a test: every fixture's `diff.patch`,
`spec_body.md`, `context.md` and `claude.md` must reproduce from git at the
`base_sha` and `head_sha` its own `fixture.toml` declares. A fixture that
cannot reproduce its range fails loudly rather than grading a lens against a
tree nobody reviewed.

**That test needs commits which are not reachable from `main`.** Five of the
eight pull requests were squash-merged, so their branch commits are referenced by
nothing: not by `main`, and not by the `refs/pull/N/head` refs GitHub retains —
those point at a later push than the one the batch tree recorded. The objects
survived only in one working clone until they were pushed here.

So sixteen refs exist, two per fixture:

    refs/fixtures/<SPEC>-base
    refs/fixtures/<SPEC>-head

They are the only thing keeping those commits from being garbage collected on
GitHub. `.github/workflows/ci.yml` fetches them there.

**The tests themselves read a different copy of the same commits.** A cell's
seeded worktree never carries `refs/fixtures/*` — its seed fetches only
`+refs/heads/*` from the mirror and then drops the remote — so a shallow
checkout plus CI's fetch is not what the four fixture-range tests in
`tests/test_corpus.py` actually need. `heads.bundle.b64` is a git bundle,
base64-encoded, naming the same off-`main` commits the refs above do, each
under `refs/fixtures/<sha>`. The tests build a throwaway repo holding this
repo's own `HEAD` plus whatever that bundle lists, and read every fixture's
range from that repo alone — never from `refs/fixtures/*`, and never from
whatever branches happen to exist on the machine running them. A ninth
fixture whose range reaches outside `HEAD`'s own history needs the bundle
rebuilt, the same way its two `refs/fixtures/*` refs need pushing: find the
commits the new fixture adds that `HEAD` does not already reach, add a
`refs/fixtures/<sha>` ref for each inside a scratch repo built with
`HEAD`'s object store as an alternate, and bundle that scratch repo's refs
against `HEAD` (`git bundle create ... --all ^HEAD`).

Adding a fixture means pushing its two refs at the same time, and rebuilding
`heads.bundle.b64` if its range reaches outside `HEAD`'s own history. The
recovery script (`docs/evidence/scripts/2026-09-08-recover-fixture.py`)
rebuilds a directory from the ledger and the batch tree; it does neither, and
nothing yet checks that a fixture's refs or bundle entry exist. That gap is
worth closing the first time someone adds a ninth fixture and a test goes red
for a reason the error message does not name.

Each `fixture.toml` also declares `recorded_lenses`, the lens set its recorded
scoring run held. `calibrate` refuses a `recorded-findings.json` that holds any
other set. Without it, a recorded run that lost a lens reads like one made
before that lens existed.
