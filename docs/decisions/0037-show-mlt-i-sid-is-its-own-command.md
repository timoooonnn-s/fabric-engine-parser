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

`test_parsing.py` reads the production captures **by name**, which made this
command the first to have no bundled fixture once the set was committed -
`test_only_real_capture_sets_ship_and_they_cover_every_command` said so, exactly
as its docstring promised ("once it is committed, its command has to be covered
like every other"). The set was 1.7 MB and 1.6 MB of that was one capture,
`show i-sid mac-address-entry` with its golden, so bundling it whole would have
taken the bundle from 367 KB to about 2 MB to ship two files of 12 KB.

**The big capture moved into a set of its own instead**
(`prod-vsp7520-fe9.4.2-isid-fdb/`), on the engineer's decision 2026-12-14. What
is left of the 7520 set is ~168 KB and is bundled, the command is covered, and
the bundle came to **468 KB** rather than 2 MB. Same switch, same session, split
for size alone - both READMEs say so, because a set that exists for a bundling
reason will otherwise read as two different switches.

The same decision had to be taken twice, because switch-migrator **vendors** this
library and ships its suite: its `WEFT_CAPTURES` gained `prod-vsp7520-fe9.4.2`
too, and its own `test_the_vendored_library_suite_passes_from_an_unpacked_copy`
is what said so. VOSS is the platform that tool migrates to and it calls these
parsers, which is why this set travels where the ERS and Junos ones stay home
(its D48). The I-SID FDB set is in neither list.

One more thing fell out: the fixture walk derives a command from a file name, so
a set's `README.txt` came through as the command 'README' and was reported as
"captured, parser still to write" - three of them by now, padding the one number
this suite publishes as its backlog. READMEs are excluded from the walk and from
the bundle's command coverage. A backlog with prose in it gets read as noise, and
the real entries go unread with it.
