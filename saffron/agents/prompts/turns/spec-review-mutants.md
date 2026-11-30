## header
The host read this spec's mutants on refs/saffron/mutants, a ref this cell never holds. Read the lines below for what it holds, and raise no finding only because you cannot read that ref.

## guidance
A spec whose change is new code rightly declares no mutant. A mutants file or mutants commit the host cannot read is the host's to fix, and never a reason to revise the spec.

## no-mutant
- {witness}: no mutant on the ref.

## count
- {witness}: a mutant whose find text occurs {count} time(s) in its file at this base.

## unreadable-file
- {witness}: a mutant whose file cannot be read here, which is the host's to fix, and never a reason to revise the spec.

## passes
The host's check of these mutants against the criteria passes.

## disclosed
The host refuses these mutants: one names text the spec holds.

## mismatch
The host refuses these mutants: they do not match the criteria.

## spec-unparsed
The host could not parse this spec's text.

## file-unparsed
The spec's mutants file on the ref does not parse.

## commit-unread
The host could not read the task's mutants commit.
