# 0027 · A column label is matched in every spelling the switch prints

- **Status:** accepted (Claude, 2026-12-03) · **Objection:** none yet
- **Date:** 2026-12-03 · **Proposed by:** Claude, after the first real DvR Controller capture

One golden file is added (`prod-vsp7400-dvr-controller-9.1/`). None moves.

## Decision

`Columns.locate` takes, per column, either one label or a tuple of spellings.
The column is found by whichever of them this firmware printed; spellings are
tried longest first, so a short spelling that is a prefix of a longer one
cannot claim the column. A column that none of them finds names all of them:

```
column 'GW-IPV4' / 'GW' not found in header [...]
```

`show dvr interfaces` gives its gateway column `("GW-IPV4", "GW")`.

This is decision 0024 applied one level down: the same reason that makes a
table *title* a string in the firmware makes a column *label* one too.

## Why

A 9.1 DvR Controller prints the gateway column as two words:

```
                                                                                        Admin        SPBMC      IGMP
Interface       Mask           L3ISID     VRFID    L2ISID     VLAN     GW IPv4          State        State      Version
```

`Columns.locate` matches a label on word boundaries - deliberately, so that
`VLAN` does not match `VLANID` - which makes the hyphen inside `GW-IPV4` part
of the word. So the hyphenated label did not find the two-word header, `locate`
raised, `output.table` skipped, and the parser returned **no records at all**
for a Controller holding 61 DvR interfaces.

That is the fabric's own statement of which L2 I-SID carries which VLAN, and
it is the input switch-migrator compares every VLAN against. Losing it does
not fail loudly: the consumer still had `show isis spbm i-sid all`, so I-SIDs
still read as existing while every VLAN attachment was gone.

The parser had been written against a single reconstruction
(`shapes-unverified/show_dvr_interfaces.txt`, origin not recorded) that spells
the column `GW-IPV4`, and every real lab capture of this command is the one
line `There is no DVR instance.` - so 20 captures agreed with the parser
and none of them had a row in it. Decision 0006 says a fixture must say where
it came from; this is what it costs when the only fixture with rows is the
unverified one.

## Why `GW` and not `IPV4`

Pointing the column at the second word parses, and is wrong:

```
label 'IPV4' -> gateway '20.7.1'      no exception, nothing skipped
label 'GW'   -> gateway '10.20.7.1'
```

The values are padded to the column under `GW`, three characters left of
`IPv4`. `optional()` does not validate an address - only `address` and `mask`
go through `_ipv4()` - so the short value would be stored and reported as the
DvR gateway. A confidently wrong record with nothing skipped is the one
failure mode decision 0005 promises cannot happen, which is why the anchor
stays on the first word and `tests/test_tables.py` pins the truncation that
the other choice produces.

## Scope

Fifteen other labels in this library contain a hyphen (`B-VID`, `NICK-NAME`,
`PEER-IP`, `SYSTEM-ID`, `MAC-ADDRESS`, `ADM-SPBM`, `OPER-SPBM`, `AREA-NAME`,
`DEST-MAC`, `I-SID`, `NO-NNI`, `SMLT-SPLIT-BEB`, `SMLT-VIRTUAL-BMAC`,
`TX-FLW-CTRL`, `VIRTUAL-BMAC`). Each is the same exposure: a firmware that
spaces it instead loses that table whole. None is changed here, because
changing a label on a guess is how the DvR column got its wrong spelling in
the first place - a second spelling is added when a capture shows one. The
list is written down so the next such failure is recognised in a minute
rather than diagnosed from scratch.
