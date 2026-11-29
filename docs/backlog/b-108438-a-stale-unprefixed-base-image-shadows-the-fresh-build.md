---
id: b-108438
title: "A stale `saffron/cell-base:python` stored without its `docker.io/` prefix shadows the fresh build when a container starts by that name"
status: open
tier: 3
filed: 2026-11-28
specs: []
prs: []
commits: []
cites: [§5.1.2]
related: [b-71f95f]
---

## Problem

Found in the spec loop's run 87, before `SA-0443` (#1347) merged.

`container build -t saffron/cell-base:python` stored the new image as
`docker.io/saffron/cell-base:python`. An image from 2026-10-12 stays in the
store under the bare name `saffron/cell-base:python`. `container run
saffron/cell-base:python` starts the old one, so
`test_the_base_image_s_git_refuses_https_before_opening_a_connection` failed.
Run by the prefixed name, the new image refuses https as declared (measured).
`run_ephemeral` (`saffron/cell/runtime.py:498`) passes `image.BASE_TAG`
unchanged, so every test that starts the base this way reads the old image.

## Done looks like

A container started from `image.BASE_TAG` runs the image the last build
wrote. A test or a preflight check refuses a store that holds both names.

## Record

- 2026-11-28: filed from the spec loop's run 87.
