# 0026 · `show interfaces gigabitEthernet fdb-entry` is read, and the switch's own tally checks every capture

- **Status:** accepted (Claude, 2026-12-01) · **Objection:** none yet
- **Date:** 2026-12-01 · **Proposed by:** Claude, from `switch-migrator/tools/weft-sweep.py`

No golden file moves. One new capture folder, two new captures in existing folders.

## Decision

1. **`show interfaces gigabitEthernet fdb-entry` has a parser**, `parse_port_fdb`,
   yielding `PortFdbEntry`. It is the old VOSS spelling of the VLAN forwarding
   database and the only one some releases have.
2. Its record is **not** `vlan.MacEntry`. This command prints no TUNNEL column, and
   a `MacEntry` with `tunnel=None` would say "the switch printed `-`" when the truth
   is "never asked". `PortFdbEntry` has no such field.
3. It is matched on the **title** `Port Fdb`, so a `Vlan Fdb` cannot be read by it
   (the headers differ only by TUNNEL, and reading one as the other would drop that
   column in silence).
4. **A blank line inside a table body is a page break, not the end of the table**,
   wherever a body can be longer than a terminal page. Both FDB parsers now pass
   `gaps=True`, and `split_tables` treats a **legend** line - `c: customer vid
   u: untagged-traffic` and the three under `show i-sid mac-address-entry` - like a
   footer: not a row, and the end of the body.
5. **`tests/test_counts.py`**: for every capture that carries a `N out of M …
   displayed` tally, the parser must build at least N records.

## Why

`tools/weft-sweep.py` in switch-migrator listed `show interfaces gigabitEthernet
fdb-entry` as a command this library cannot read, and both repositories said the
same thing about it: *nothing asks for one*. That was wrong. `switch-migrator` has
read this command since before the parser migration, with a local, shape-guessing
`parse_mac_table` that takes any line holding exactly one MAC-shaped token and
then resolves the interface through four fallbacks. It is the last VOSS parser
D27 did not move, and the sweep had been printing it every run.

Writing the parser turned up the real finding. The two captures of this command
sat beside a capture of `show vlan mac-address-entry` from the same switch **at
the same second**, so for the first time the same forwarding database could be
read twice:

```
show interfaces gigabitEthernet fdb-entry   ->  12 out of 16 entries   (12 records)
show vlan mac-address-entry                 ->  18 out of 18 entries   (13 records)
```

Thirteen. The VLAN FDB capture has a **blank line after its thirteenth row** - how
a 9.4 switch paginates a body longer than the terminal - and the body ended there.
Five MAC addresses gone, `complete=True`, nothing skipped, and the golden file
agreed, because it had been generated from the same wrong answer. Every other
capture in the corpus was short enough to fit on one page.

This is the `show interfaces gigabitEthernet auto-sense` bug exactly (ports
1/13-1/26 dropped at a page break, found while retiring switch-migrator's
whitespace parser) in the one table a migration check compares before and after.
A MAC that vanishes from the table reads as a device that vanished from the
network.

`gaps=True` alone did not work: with the body no longer ending at a blank line it
ran on to the legend, which became a skipped line and broke 22 captures. A legend
is as much a part of a table's trailer as the footer is, so `split_tables` now
knows both. Checked against all 896 captures in this repository and in
switch-migrator: `^\s*[A-Za-z]:\s` matches seven distinct lines there and every one
of them is a legend.

## The tally is an oracle the goldens cannot be

A golden file records what the parser did. A parser that silently drops rows gets
a golden with the rows missing, and the suite is green for ever - which is what
happened here. The captures contain the only independent check available: the
switch counts its own rows and prints the number.

253 captures carry a tally. The library builds at least as many records as the
switch counted for every one of them, and the check fails on the page-break
capture the moment `gaps=True` is taken away.

It is **one-sided** on purpose - fewer records than counted fails, more never
does. Output with several tables repeats a tally per table, and some of those
tables belong to another parser: the bare `show interfaces gigabitEthernet` prints
eight tallies, and `parse_port_interfaces` legitimately returns 26 records where
the largest of them says 12. Rows lost is the failure that matters; rows gained
cannot happen without the row coming from somewhere, which the goldens pin.

## What it changes in practice

Nothing in the corpus: no golden file moves, and the 22 captures `gaps=True` broke
on the way are green again. New: three Port Fdb captures (12, 5 and 0 records, each
equal to the tally the switch printed) and the page-break VLAN FDB capture, which
now reads 18.

**`fdb-entry` is the VLAN FDB without the CPU port.** The six rows the round-1 pair
differs by are all `Port-cpp`, and on a leaf whose only entries are cpp ones this
command prints a header and no rows at all (`fe-9.4-gns3-r2-node-a`, '0 out of 2
entries') while the VLAN FDB has four. So an empty Port Fdb is an **answer**, and a
caller that re-asks per port because of it spends up to 48 commands learning the
same nothing. `switch-migrator`'s collector already worked this out from the
behaviour; now the reason is written down.

The per-port form `… fdb-entry 1/7` is declared (`arguments=PORT_LIST`) because
switch-migrator sends it when a release refuses the bare command, but **no capture
of it exists**: the one attempt in the lab was mistyped (`how interfaces …`) and
rejected. Its output is read as the same table, which is what the rows and not the
argument decide.

Evidence:
`tests/fixtures/fe-9.4-gns3-r1-fe-03/` (the pair, round 1 node fe-03, 2026-11-28
14:32:36), `fe-9.4-gns3-r5-node-a/show_interfaces_gigabitethernet_fdb-entry.txt`
(round 5, 2026-11-29) and `fe-9.4-gns3-r2-node-a/show_interfaces_gigabitethernet_fdb-entry.txt`
(round 2, the empty one). The first and the last were lifted from the lab
transcripts, which `tests/fixtures/README.md` records.

## Objection

*Anticipated:* "`gaps=True` everywhere, then." No. `split_tables`' own docstring
says why: without a blank line to end a body, the header of a following table is
read as rows. It is opt-in per table, and the tally test is what says which tables
need it - including, in time, tables nobody has yet captured a long enough example
of. The honest position is that this fix is proven for the two FDB tables and that
`tests/test_counts.py` is how the next one gets found.

*Anticipated:* "a separate record for one missing column is duplication." Five
fields, against a `None` that means two different things in the one table where a
missing value is a device that disappeared. 0005 decides it.
