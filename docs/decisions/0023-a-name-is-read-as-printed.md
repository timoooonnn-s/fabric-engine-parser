# 0023 · A name is read as printed; only a blank column means "no name"

- **Status:** accepted (Claude, 2026-12-01) · **Objection:** none yet
- **Date:** 2026-12-01 · **Proposed by:** Claude, February item A10.4

Applies 0005 to every column somebody types into. No golden file moves.

## Decision

A column whose value a **person** chose - an I-SID name, a VLAN name, a host
name, an area name, an IP interface name, `SysContact`, `SysLocation` - is read
with `values.free_text`, which returns the cell as printed and `None` only when
the column is **blank**: empty, or a run of dashes.

A column whose vocabulary the **switch** owns keeps `values.optional`, which
also reads the words `none` and `n/a` as an absence: `TUNNEL: none`, a VLAN's
`SUBNET: N/A`, `SMLT-PEER-HOST-NAME: N/A`.

Which of the two a column is, is decided by the corpus and nothing else. When a
capture shows the switch printing one of those words for "nothing", that column
is the switch's.

## Why

`optional` maps `-`, `--`, `n/a` and `none` to `None`, case-insensitively, and
it was applied by **type**: every `str | None` field got it. So:

```
show i-sid: 16777001  ELAN  ...  NONE      ->  Isid(name=None)
```

An I-SID somebody called `NONE` came back as an I-SID with no name at all -
nothing skipped, `complete` still True, and no way for the caller to tell it
from a switch that printed nothing. Same for a host called `None` and an IP
interface called `N/A`.

0005 is usually read in one direction: an unknown value never turns silently
into a wrong one. It runs in the other direction too. A value the switch printed
plainly must not turn into an unknown, and a name dropped on the way into the
record is exactly that - the consumer then has to guess, or report the I-SID as
unnamed on a sheet somebody works from.

Nobody names an I-SID `NONE` on purpose. A typo, a template with an unfilled
field, and an import from a spreadsheet all produce it, and those are the
captures where the name matters most.

A name that is genuinely one dash is still lost. Nothing can be done about that:
an empty name column prints exactly that, so the two are the same text.

## What the corpus said

The 19 `show isis spbm` captures failed immediately on `SMLT-PEER-HOST-NAME`,
which every one of them prints as `N/A` on a switch with no SMLT peer:

```
SPBM       SMLT-SPLIT-BEB   SMLT-VIRTUAL-BMAC   SMLT-PEER-SYSTEM-ID   SMLT-PEER-NICK-NAME   SMLT-PEER-HOST-NAME
1          primary          00:00:00:00:00:00                         N/A                   N/A
```

That column is the switch's word for "no peer", not a name anybody typed, so it
keeps `optional` and the code says why. It is the whole reason this decision is
per column and not per type - and the reason the rule is "the corpus decides".

Every other golden file is unchanged: no capture prints `none` or `n/a` in a
name column. `AREA-NAME` is empty in all 701 records that have one, and
`SysLocation` prints nothing at all rather than a word.

## What it changes in practice

Nothing in the corpus. The repaired cases are shapes no capture shows, so they
are covered by reconstructions in `tests/test_parsing.py` built by editing a
real capture's own NAME cell (0006) rather than by a fixture that would look
like evidence.

## Where else this applies

Any new parser. `docs/adding-a-parser.md` now states the question to ask of a
`str | None` column: *who chose these words?* The switch's vocabulary is
`optional`; a person's is `free_text`. A column that prints nothing at all for
an absence needs neither - `name or None` says it, as `lldp.py` already does.

## Objection

*Anticipated:* "`SysContact: none` plainly means there is no contact." Often it
does - and the record now says the operator typed `none` there, which is true
and which a consumer can act on either way. The reverse is not recoverable: once
the library has dropped the word, nobody downstream can tell whether the field
was empty or filled in with something unhelpful.
