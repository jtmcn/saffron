---
id: b-9fef65
title: "Two scheduler tests write the spec ids `TE-A` and `TE-GONE`, which intake refuses, so one assertion passes vacuously"
status: done
closed: 2026-11-28
tier: 3
filed: 2026-11-28
specs: []
prs: [1358]
commits: []
cites: []
related: [b-910cef]
---

## Problem

Found in the spec loop's run 87, reviewing `SA-0438`.

A spec id must match `^[A-Za-z0-9]+-[0-9]+$` (`saffron/intake.py:352`).
`_write_spec` in `tests/test_scheduler.py` checks no id. One test writes
`TE-A` as the ancestor on `TE-0`'s chain (`tests/test_scheduler.py:1237-1238`).
`parse_spec` refuses that file, measured. So the walk never sees `TE-A`,
and `assert "TE-A" not in mine.reason` holds whatever the walk does
(`:1261`). Another test writes `TE-GONE` into `done/` (`:1330-1334`). The
scan reads no `done/` file, so that id goes unparsed by design.

## Done looks like

`_write_spec` refuses an id intake refuses. The ancestor takes a valid id,
and the test fails when the walk stops before it.

## Record

- 2026-11-28: filed from the spec loop's run 87.
- 2026-11-28: done in #1358, by hand. A fixture takes a valid ancestor id, and a walk that stops early fails the test.
