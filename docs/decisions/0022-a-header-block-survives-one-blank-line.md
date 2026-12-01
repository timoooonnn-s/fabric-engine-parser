# 0022 · A header block survives one blank line, and never swallows a footer

- **Status:** accepted (Claude, 2026-11-30) · **Objection:** none yet
- **Date:** 2026-11-30 · **Proposed by:** Claude, while migrating `show mlt`

Changes `split_tables` (0003's splitter). No golden file moves.

## Decision

The lines gathered above a rule - the stacked title lines and the column line -
are kept across **one** blank line. Two blank lines in a row end the block, and
a footer line (`All 1 out of 1 Total Num of mlt displayed`) is never part of it.

## Why

`show mlt` prints four tables, and three of them are found by words that sit on
a **title** line rather than on the column line:

| table | found by | where the words are |
|---|---|---|
| LACP | `DESIGNATED`, `LACP` | both on the title line |
| data path | `CREATED`, `PROGRAMMED` | `CREATED` on the column line, `PROGRAMMED` on the title line |
| encapsulation | `ENCAP`, `LOSSLESS` | `ENCAP` on the title line |

9.4 prints the data-path table like this - note line 3:

```
                             WHICH PORTS
             WHERE      LOCAL          PROGRAMMED
                                                     <- blank
MLTID NAME   CREATED    PORT MEMBERS   IN DATA PATH
----------------------------------------------------
403   f13    LOCAL      1/3-1/4        LOCAL
```

A blank line used to clear the block, so the header was the column line alone,
`PROGRAMMED` was not in it, and the table was **not found at all**. 8.10 prints
the same table with no blank line, which is why every production capture was
right and only the 9.4 lab ones were wrong.

What went missing with it is `Mlt.programmed_on` - the `PROGRAMMED IN DATA PATH`
column. switch-migrator calls that "the only member-liveness signal we have on
boxes that reject every `show interfaces gigabitEthernet` variant": it is how a
live MLT is told from a dead one when per-port state cannot be read at all.

**How it was found.** Not by this library's own tests - every golden file was
and is correct, because `programmed_on: null` was pinned as the right answer
for those captures. It took the comparison switch-migrator runs before it
retires one of its own parsers (its D27): over 36 `show mlt` captures the local
parser said `in_datapath=True` for MLT 403 and this library said "no such
table". That rule has now caught two defects of exactly this shape - the other
was the auto-sense page break, decision 0019 - and both were in goldens I wrote
myself.

## Why the footer rule comes with it

A footer is a non-blank line, so a block that survives a blank line would take
the previous table's footer with it, and `has_columns` would then answer yes to
`ALL`, `TOTAL` and `DISPLAYED` - words from a sentence, for a table that never
printed them as columns. Footers are already recognised (`_FOOTER`), so they are
simply not gathered.

## Alternative considered

Finding the data-path table by words that are all on its column line
(`CREATED`, `DATA`, `PATH`). It fixes this one table and leaves the other two
one release away from the same fault. The splitter was the right place.

## Objection

*Anticipated:* "a block that survives a blank line can glue unrelated text onto
a header, and `has_columns` only gets more permissive." True, and bounded: the
title of a table is set at its closing `=` rule, so a stray block ahead of it
is overwritten rather than kept; footers are filtered; and two blank lines end
the block. 834 tests and every golden file say nothing else moved.
