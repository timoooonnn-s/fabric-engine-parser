# 0024 · A table title is matched in every spelling the switch prints

- **Status:** accepted (Claude, 2026-12-01) · **Objection:** none yet
- **Date:** 2026-12-01 · **Proposed by:** Claude, audit finding A14

No golden file moves.

## Decision

`Output.table(..., title=...)` takes either one title or several. A table matching
any of the given spellings is taken, and a missing table names all of them:

```
no table titled 'LACP Extension' or 'LACP Extention' with the columns INDEX AGGRWAIT TIMEOUT
```

`show lacp interface`'s last per-port table is given both spellings.

## Why

Some 9.4 builds print the title with a typo:

```
====================================================================================================
                                 LACP Extention
====================================================================================================
INDEX ADMIN   OPER    FAST   SLOW   AGGRWAIT TIMEOUT FAST   SLOW   AGGRWAIT TIMEOUT
```

19 captures in this repository print `LACP Extension`; the capture in
`switch-migrator/tests/fixtures/voss_94_lab3/r4_node-a_show_lacp_interface_up.txt`
prints `LACP Extention`. Same command, same release family, different string in
the firmware.

The cost was the whole command. `parse_lacp_ports` merges five tables that share
one header and are told apart by their titles, and it needs **all five** or it
yields nothing - so on a switch with the typo, `show lacp interface` returned no
LacpPort at all: no actor or partner state, no selected aggregator, and no timers.
`timeout-time` is in that last table, and what the company standard sets it to is
an open question with a capture request against it. A caller would have had the
answer in hand and read an empty list.

A title is not a column label. A label is matched by `first_with`, which asks
whether the header *contains* it, so a longer or re-spelled header still matches.
A title was matched by equality on the whole line, which makes it the one piece
of a table this library required the firmware to spell its way.

## What it changes in practice

Nothing in the corpus: every capture here spells it `Extension`, and no golden
file moves. The other spelling is covered by a reconstruction in
`tests/test_parsing.py` which takes a real full capture, changes that one word,
and requires the records not to move - plus a test that a title the switch never
prints is still a missing table, because accepting two spellings must not mean
accepting any.

## Where else this applies

Only `show lacp interface` passes `title` today. If a second table turns out to
be titled differently across builds, it gets its spellings listed the same way.
Matching titles loosely instead - by a prefix, or by one distinctive word - was
not chosen: a title tells two tables with identical headers apart, and a loose
match there picks the wrong table rather than none, which is the failure 0005
exists to avoid.

## Objection

*Anticipated:* "then add every typo you can think of." No: a spelling goes in the
list when a capture shows the switch printing it. `Extention` is here because
there is output with it in, named above.
