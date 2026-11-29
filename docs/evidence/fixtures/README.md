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

They and `heads.bundle.b64` together keep those commits from being garbage
collected on GitHub. `.github/workflows/ci.yml` fetches the refs there.

**The tests read a different copy of the same commits.** A cell's seeded
worktree never carries `refs/fixtures/*`. Its seed fetches only `+refs/heads/*`
from the mirror and then drops the remote. So the four fixture tests in
`tests/test_corpus.py` cannot rely on a shallow checkout plus CI's fetch.
`heads.bundle.b64` is a base64-encoded git bundle. It names the same off-`main`
commits as the refs above, each under `refs/fixtures/<sha>`. The tests build a
throwaway repo from this repo's own `HEAD` plus that bundle. They read every
fixture from that repo alone. They never read `refs/fixtures/*`, nor any branch
on the machine running them. They need `HEAD`'s history back to the bundle's
prerequisite commit, so a shallow clone fails with "Repository lacks these
prerequisite commits".

A fixture whose range reaches outside `HEAD`'s own history needs the bundle
rebuilt, as its two refs need pushing. To rebuild it, find the commits the new
fixture adds that `HEAD` does not reach. Add a `refs/fixtures/<sha>` ref for
each in a scratch repo that uses `HEAD`'s object store as an alternate. Then
bundle that repo's refs against `HEAD` (`git bundle create ... --all ^HEAD`).

The recovery script (`docs/evidence/scripts/2026-09-08-recover-fixture.py`)
rebuilds a directory from the ledger and the batch tree. It neither pushes the
refs nor rebuilds the bundle. Nothing yet checks that a fixture's refs or
bundle entry exist. A ninth fixture is the time to close that gap, before a
test goes red for a reason its error does not name.

Each `fixture.toml` also declares `recorded_lenses`, the lens set its recorded
scoring run held. `calibrate` refuses a `recorded-findings.json` that holds any
other set. Without it, a recorded run that lost a lens reads like one made
before that lens existed.
