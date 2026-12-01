# 0018 · A value may overflow its column, and must not be cut in two

- **Status:** accepted (Claude, 2026-11-30; user approved the port) · **Objection:** none yet
- **Date:** 2026-11-30 · **Proposed by:** Claude, from the deep audit of switch-migrator

Extends decisions 0003 and 0012. Does not change any existing parser: the
tolerance is opt-in per table.

## Decision

`Columns` takes an optional `shapes` tuple, one entry per column:

- `TOKEN` — one word, never spaces: a port, an id, a nick-name, a host name.
- `TEXT` — free text that may contain spaces: a service or interface name.
- any `re.Pattern` the parser supplies, for a column that is neither
  (a VLAN list is digits, commas and dashes).

With `shapes`, `cut` starts each value at its header offset **or just after the
previous value, whichever is later**. A `TOKEN`/pattern column ends where its
match ends; a `TEXT` column ends at the next header offset, unless its value
runs straight across it, in which case it ends at the next space.

Without `shapes`, `cut` is exactly what it was. `locate` raises when the number
of shapes does not match the number of labels: a missing shape is a programming
error, and guessing which column it belonged to would mis-cut every row.

## Why

Fabric Engine pads a value to its column but never cuts it. A value longer than
its column pushes the NEXT value right, and the columns after that snap back to
their header offset as soon as there is room. Decision 0012 handles a one-character
straddle; this is the general case, and it is not rare — it appeared in a real 8.x
`show i-sid`, which is why `switch-migrator`'s own parser grew this tolerance
first (`parsers/common.py`, `spilled_cells`).

Reproduced here, same row, both cuts (`tests/test_tables.py`):

```
ISID     ISID          PORT                MLT  ORIGIN
ID       TYPE   VLANID INTERFACES          ID
2500695  ELAN   695    1/14,1/15,1/16,1/17,1/18 35   CONFIG

header offsets  ['2500695','ELAN','695','1/14,1/15,1/16,1/17,','1/18','35   CONFIG']
with shapes     ['2500695','ELAN','695','1/14,1/15,1/16,1/17,1/18','35','CONFIG']
```

The plain cut does not merely lose the end of the port list: the leftover
becomes the MLT id — a **port number read as an MLT** — and ORIGIN swallows the
real MLT id.

### Correction (same day, before this was acted on)

The first draft of this decision said that produced "a confidently wrong record
… `complete` stays True", citing decision 0005. **That was an overclaim and is
withdrawn.** What is true of `Columns.cut` in isolation (above, and in
`tests/test_tables.py`) is not automatically true of the parser around it, and
the i-sid parser was measured rather than assumed:

| release | path | what an overflow did |
|---|---|---|
| 8.x | `_ISID_ROW`, a whitespace regex | **nothing** — whitespace splitting is immune to column overflow. This is the release the real capture comes from (`shapes-unverified/show_i-sid.txt`, the 19-character port list), and its golden file was always right. |
| 9.x | `Columns.cut` | the mangled cell reached `_split_members`, which raised, so the row was **skipped**: 6 records became 5, `complete=False`, reason `invalid literal for int(): '1/8'`. |

So decision 0005 held: an unknown value did not turn into a wrong one. The cost
was different and still unacceptable — the **whole I-SID disappeared**, its
name, its origin and every other endpoint, over ports the parser could have
placed, and the stated reason named a type error rather than the cause. That is
what `_split_members`' own docstring warns about.

Whether an overflow is a loss or a lie is therefore **per table**, and depends
on how much validation sits behind the cut. Measured on the tables opted in
here: `show vlan i-sid`, `show lldp neighbor summary`,
`show interfaces gigabitEthernet name` and `show i-sid mac-address-entry` have
no such validation, so there the mis-cut **is** a silently wrong record — a
truncated host name with the rest read as AREA-ROLE, a switch model read as
`20-24T-FabricEngine`, a VLAN name cut in half with the remainder glued to the
I-SID name. `tests/test_column_overflow.py` has one case per table and each one
fails without its shapes.

## Consequences

- The library can now be the one parser for every Fabric Engine project without
  being the weaker parser for a real 8.x estate. Until this landed, moving
  `switch-migrator`'s VOSS parsers onto `fabric-weft` would have been a
  **regression in correctness**, not a consolidation.
- Each table that can overflow has to be opted in, parser by parser, against its
  golden files. Opted in so far — the whole migration-night path, the set
  `switch-migrator`'s `migration_check` imports:

  | table | the cells that grow |
  |---|---|
  | `show i-sid` (9.x only) | PORT / MLT INTERFACES, both lists |
  | `show vlan members` | PORT / ACTIVE / STATIC / NOT_ALLOW MEMBER, all lists |
  | `show vlan i-sid` | VLAN NAME, I-SID NAME |
  | `show i-sid mac-address-entry` | INTERFACE, DEST-SYSNAME |
  | `show lldp neighbor summary` | remote PORT, SYSNAME, SYSDESCR |
  | `show interfaces gigabitEthernet name` | NAME, DESCRIPTION |
  | `show interfaces gigabitEthernet i-sid` | ORIGIN, NAME |
  | `show isis spbm i-sid all` | HOST_NAME, ISID NAME, AREA NAME — **added 2026-11-30, see the correction below** |

  `show mlt` is **not** in the list and needs nothing: `mlt.py` parses it with
  whitespace regexes, which overflow cannot affect. Every remaining
  `Columns` table (ARP, IP interfaces, IS-IS, SPBM nicknames, port state) is
  still the plain cut.

### Correction (2026-11-30): one table of the night path was missed

`show isis spbm i-sid all` belongs to the migration-night path - it is where
the fabric comparison learns which node advertises which I-SID - and it was not
in the list above. Its HOST_NAME column is a switch name, and switch names are
long: cut at the next column's start,
`gx-11-s72-p1-core-distribution-01` came back as
`gx-11-s72-p1-core-distribution-`. A truncated name matches no switch, so the
service reads as advertised by nobody.

**Nothing in this repository could have found it.** 561 golden rows carry a
`host_name` and the longest is 21 characters; the column is 31 wide. The only
capture in either repository where it overflows is switch-migrator's
`tests/fixtures/voss_94_lab3/fe-02_show_isis_spbm_i_sid_all.txt`, a real 9.4
capture of a lab whose core switch happens to have a 33-character name - and it
was found by the comparison switch-migrator runs before retiring one of its own
parsers (its D27). That rule has now found four defects, two of them of exactly
this shape.

Opted in with `shapes = [TOKEN] * 6` and, on 9.x, `[TEXT, TOKEN, TEXT]` for
ISID NAME / AREA / AREA NAME. No golden file moved; pinned by
`tests/test_column_overflow.py::test_a_host_name_longer_than_its_column_keeps_its_end`.

**The lesson for the next opt-in:** "the whole migration-night path" was a list
written by reading the parsers, and a list read off by hand is how this one was
missed. The set that matters is the commands the consumer actually sends on the
night, which is enumerable from `switch_migrator`'s collectors rather than from
here.
- All 665 parsed captures came out **byte-identical** after the opt-ins. A probe
  over the corpus (patching `Columns.cut` to report a cut landing between two
  non-space characters) found **zero** mis-cuts in any real capture, so this is
  insurance against shapes the corpus does not contain — a fully patched 48-port
  switch, a long human-typed port name, a 24-character host name — not a fix for
  a known-bad golden file.
- **Decisions 0012 and 0018 share a boundary, and the first draft got it wrong.**
  `_cut_text` measured the next column from its *header* offset while 9.4 prints
  SYSDESCR one position left of it, so every row of all 18 lab captures came back
  as `system_name='fe-02                     5'`. The boundary has to be
  `_start_in(line, nxt)` — the column start **as this line prints it**. The same
  defect exists in the function this was ported from
  (`switch-migrator/parsers/common.py`, `spilled_cells`) and was fixed there too;
  it had never shown up because no consumer there used `TEXT` before a shifted
  column. `tests/test_column_overflow.py` guards the interaction.
- The two tolerances compose: `cut_rows` still folds a wrapped continuation line
  into the row above, and a port list that is both wrapped and overflowing comes
  back whole.
