# 0037 · `show mlt i-sid` is its own command, not an argument to `show mlt`

- **Status:** accepted
- **Date:** 2026-12-14 · **Proposed by:** Claude, from the first production 9.4.2 capture · **Objection:** —

## Context

`find_parser` matches the **longest** registered command and treats what follows
as arguments it ignores. `show mlt i-sid` therefore resolved to `show mlt`,
which went looking for its own MLTID/IFINDEX/NAME/MEMBERS table, found none, and
reported:

    'show mlt': no table with the columns MLTID IFINDEX NAME MEMBERS

A parse error for a capture that is perfectly well formed. `tools/weft-sweep.py`
in switch-migrator had been listing it for days, under a heading that invites
exactly this misreading: a command on that list is either one nobody needs, or
one being read wrongly. This was the second.

The command prints one row per MLT **endpoint**, the MLT counterpart of
`show interfaces gigabitEthernet i-sid`:

    MLTID IFINDEX ID       VLANID C-VID  TYPE     ORIGIN                      NAME
    401   6544    2500695  6      695    ELAN     C  ---  -  ---  -  -  --    ISID-2500695
    407   6550    2500695  6      untag  ELAN     C  ---  -  ---  -  -  --    ISID-2500695

## Decision

A `show mlt i-sid` parser and an `MltIsid` record, in `parsers/mlt.py` beside
the other MLT commands, mirroring `PortIsid` field for field except `mac_suni`,
which this command does not print. Registering the three-word command is what
fixes the dispatch: the longest match wins, so `show mlt` keeps its own parser
and `sh mlt i-sid` reaches the new one.

Cut by column across both header lines, like `parse_port_isids` - ORIGIN is flag
slots separated by spaces and BPDU can be empty, so a row cannot be split on
whitespace. `N/A` in VLANID reads as None, `untag` in C-VID sets
`untagged_traffic` rather than a VID, and ORIGIN is kept exactly as printed.

## Consequences

**The output was cross-checked against another view of the same switch.** The
production VSP-7520's `show mlt i-sid` and `show i-sid` were captured seconds
apart, and every MLT endpoint one reports the other reports as an MLT binding:
7 endpoints, the same MLT ids and customer VIDs, and the same VLAN, name and
origin row for row. A column cut that is off by one still parses and still looks
plausible on its own; only a second view says otherwise, which is how the
`fdb-entry` page break turned up (decision 0026). That check is a test.

The footer counts endpoints of **both** kinds - `7 out of 9 Total Num of i-sid
endpoints displayed`, the other 2 being front ports that only
`show interfaces gigabitEthernet i-sid` lists - so the count on this command
does not match its own row count. `tables` already treats the line as a footer;
nothing reads it.

`test_parsing.py`'s two tests that need the real captures **skip** when the
production set is absent rather than reading it unconditionally. That set is
1.7 MB, 1.5 MB of it `show i-sid mac-address-entry` and its golden, and a
by-name read would put the whole folder in `BUNDLED_CAPTURES` (decision 0033)
and take the bundle from 367 KB to about 2 MB - five times the size, to ship two
files of 12 KB. Splitting that one capture into a set of its own would let the
rest be bundled cheaply; the fixture layout is the engineer's call.
