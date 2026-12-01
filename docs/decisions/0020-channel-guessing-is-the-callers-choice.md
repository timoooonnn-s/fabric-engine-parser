# 0020 · Whether to guess a channel count is the caller's choice, not the parser's

- **Status:** accepted (Claude, 2026-11-30) · **Objection:** none yet
- **Date:** 2026-11-30 · **Proposed by:** Claude, February item F6

Supersedes rule 2 of [0008](0008-port-lists.md), which made the guess
unconditional. Rules 1 and 3 of 0008 stand unchanged.

## Decision

`values.ports(cell, *, guess_channels: bool = False)`.

A channelized range that crosses **parent** ports - `1/17/1-1/18/4` - does not
say how many channels each port has; the number is printed nowhere in the
output. What happens then is now the caller's:

| | |
|---|---|
| `guess_channels=False` (**the default**) | raise `ValueError`, so `build_each` reports the line as skipped and no port is invented |
| `guess_channels=True` | take the range's own last sub-port as the channel count, as 0008 always did |

A range **within one parent port** (`1/17/1-1/17/4`) prints both channel
numbers, so nothing is guessed and neither setting changes it. A range across
**slots** is still always rejected (0008 rule 3). A guessed range that
contradicts itself (`1/17/3-1/18/2`) is still rejected even when asked for.

Who asks for the guess:

| Caller | Setting | Why |
|---|---|---|
| `show vlan members` — `ports`, `active_ports`, `static_ports`, `not_allowed_ports` | **True** | membership |
| `show i-sid` — `port_bindings`, `vlan_member_ports` | **True** | membership |
| `show mlt` — `Mlt.members` | **False** | members |
| `show lacp interface` — `LacpAggregator.members` | **False** | members |
| `show mlt` (9.x REMOTE column) — `remote_members` | **False** | members |

## Why

The two kinds of list look identical in the output and are not the same thing.

**Membership** answers "which ports are in this VLAN or I-SID". Every consumer
joins that against the real port table, so a port that does not exist is
dropped on the join and costs nothing - while a port left **out** silently
loses its VLAN, and nothing downstream can tell. Guessing wide is the safe
direction, and it is the direction 0008 took.

**Members** answer "which ports make up this aggregation". Nothing joins them
away: an invented member is a leg the next comparison looks for and does not
find, which reads as a degraded MLT. That comparison is the one that says
whether a re-patched link came back on a migration night, and this parser must
not be the reason it says no.

So one default cannot serve both, and the parser cannot tell which it is
looking at - only the caller can. The library's default is the one that
invents nothing, and 0005 holds either way: the guess that is not taken is
reported, not swallowed.

This is also what switch-migrator already decided for itself
(`parsers/common.py:_span_channelized`, `expand_port_list(span_subports=...)`,
with the same split and the same reasoning). Its VOSS parsers can only move
into this library once the library can express it; before this decision
`expand_port_list('1/17/1-1/18/4')` gave 2 ports there and 8 here.

## What it changes in practice

Nothing in the corpus. One capture carries a cross-parent channelized range -
`doc-derived-9.x/show_vlan_members.txt`, which is membership and opts in - so
no golden file moves. The MLT side has no such capture at all, and
`tests/test_parsing.py::test_an_mlt_on_breakout_ports_loses_the_row_rather_than_gaining_members`
covers it with a reconstruction that says it is one.

## Correction, 2026-12-01: a flat id range is not a guess at all

An MLT binding of `show i-sid` may name a **range** of MLT ids:

```
2502200  ELAN  N/A  -  c2200:401-402  C  ---  -  ---  -  -  --  ISID-2502200
```

`c-vid 2200` on MLT 401 **and** MLT 402. `MltBinding(int(mlt), vid)` raised on
`'401-402'`, and with it the whole I-SID row went - its name, its c-vid and
every port endpoint - over two MLTs it could have placed. Found by
switch-migrator's old-vs-new comparison (its `council/PARSER-MIGRATION.md`) on
`voss_94_lab3/after_paste_show_i_sid.txt`: the local parser read both MLTs, and
this library read neither.

The rule above is about a count that **is not printed**. An MLT id, a VLAN id
and an I-SID are single flat numbers, so `401-402` can only mean 401 and 402:
there is nothing to guess and no caller choice to make. That is now
`values.id_list`, used for `Isid.mlt_bindings` and `Isid.vlan_member_mlts`. It
still refuses rather than invents where a cell is not a list of ids at all - a
descending range, or one wider than the widest flat id space Fabric Engine has
(VLANs, 1-4094), which is how a cell cut in the wrong place shows up.

## Objection

*Kurt's objection to 0008 rule 3 applies here too, now on the MLT side:* "a
whole MLT row thrown away for one odd range." Answered the same way and more
strongly: a reported row costs the reader one named line, and a row with four
invented members costs them a fault investigation on a migration night. The row
is not thrown away silently - `complete` is False and the reason names the
range.
