---
id: b-71f95f
title: "git in a cell makes CONNECTs to github.com that the proxy denies, when code under test pushes or fetches with no guard"
status: done
closed: 2026-11-28
tier: 2
filed: 2026-11-06
specs: [SA-0334, SA-0335, SA-0443]
prs: [1347, 1349]
commits: []
cites: [§2]
related: []
---

## Problem

Found in the spec loop's run 54.

`SA-0334`'s teardown logged 14 proxy-denied CONNECTs to github.com:443, and
`SA-0335`'s logged 2. Both seats checked the test suite.

- The full default suite passes under `GIT_ALLOW_PROTOCOL=file`.
- A git PATH shim over the suite logged 2061 calls, none to an https, ssh or
  `git@` URL.
- A `GIT_TRACE` run logged 100 pushes and fetches to https URLs and no
  `remote-https` helper start, so git refused each one before any transport.

So the CONNECTs came from something other than git. The proxy denied them, so
nothing left the cell. What made them is unknown.

## Done looks like

Each denied CONNECT in a teardown log names the process that made it, and the
cell's own runs make none to the forge.

## Record

- 2026-11-06: filed from the spec loop's run 54.
- 2026-11-27: replayed each cell's pytest command on the host with
  a recording proxy. git made all of them: 7 for `SA-0334` and 2 for
  `SA-0335`, each from `git-remote-https`. Neither tree held the conftest's
  `GIT_ALLOW_PROTOCOL=file` yet. `SA-0443` sets it in the cell image.
- 2026-11-27: `SA-0334`'s teardown holds 7 denials, under the cap of 10,
  not 14. The first "done" clause stays undone. The proxy sees the cell's
  address and port, and the cell chooses the `User-Agent`.
- 2026-11-28: done in #1347 (`SA-0443`), from the spec loop's run 87, and
  #1349 (`SA-0447`) hardened its witness. The cell image declares
  `GIT_ALLOW_PROTOCOL`, so git refuses a forge transport before any CONNECT.
  The first clause of Done is dropped as unreachable. The proxy sees no
  process, and the cell chooses its `User-Agent`.
