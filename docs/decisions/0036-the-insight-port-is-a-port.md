# 0036 · `1/sN`, the insight port, is a port

- **Status:** accepted
- **Date:** 2026-12-14 · **Proposed by:** Claude, from the first production 9.4.2 capture · **Objection:** —

## Context

`PORT` was `slot/port`, optionally `slot/port/sub-port`:

    PORT = r"\d+/\d+(?:/\d+)?"

A VSP-7520 on Fabric Engine 9.4.2.0 has an **insight port**, `1/s1` - an
internal port to the on-box Insight VM, used for packet capture. The switch
treats it as a port everywhere: it accepts it in port lists
(`vlan members remove 1 1/1-1/54,1/s1`) and prints it as a row of its own in
**all five tables** of `show lacp interface`, with real LACP state in each:

    1/s1     32768 30:f8:56:a7:f1:7a 1344  0x140   32768 act long indi
    1/s1     1344  0        0        false act long indi
    1/s1     0     00:00:00:4f:0a:fb 0     0x0     0     pas long indi
    1/s1     0     00:00:00:4f:0a:fb 0     0x0     0     pas long indi
    1/s1     false   false   1000   30000  2000     3       1000   30000  2000     3

None of those matched. Strict, the ParseError lost the **whole command** on
every box that has an insight port; lenient, it came back `complete=False` with
54 of 55 ports and five skipped lines nobody reads. The same gap would have hit
a 5520, which has one too.

## Decision

`PORT` accepts a port element of the form `sN` in the port position:

    PORT = r"\d+/(?:s\d+|\d+(?:/\d+)?)"

`1/s1` ✓, `1/1` ✓, `1/1/4` ✓. Nothing else gains a letter: `1/x1`, `s1/1` and
`1/s` are still not ports, because the row patterns would otherwise start eating
words out of the column beside them. `1/s1/4` is not accepted either - no switch
prints a channelized insight port.

**This library reports what the switch printed.** Whether an insight port is a
port worth planning around is the consumer's call, and switch-migrator makes the
opposite one: `expand_port_list` drops it from a port list on purpose, because
nothing collects it and a member port that is missing from the switch is a
finding about a port nobody patches. The two answers are consistent - a faithful
parser underneath, a decision about relevance above it.

## Consequences

Checked old against new over **974 captures in both trees**, every field
(the compare-first rule, switch-migrator D27). Exactly two changed, and they are
the same capture held in both repositories:
`show lacp interface` from the production 7520 goes from 54 records,
`complete=False` and five skipped lines to **55 records, complete, nothing
skipped**. No other field moved anywhere, and no other golden changed.

`show_lacp_interface.txt` from that switch is now a fixture with a golden, so
the strict golden run is what holds this. `test_parsing.py` pins the merge
through all five tables on the shared `_lacp()` scaffolding rather than by
reading the capture by name - the 7520 set is 1.7 MB, almost all of it one
I-SID FDB capture and its golden, and a by-name read would put the whole set in
`BUNDLED_CAPTURES` (decision 0033) and in every bundle.

`show lacp` (no `interface`) on the same switch still has **no parser at all**,
which is a separate gap.
