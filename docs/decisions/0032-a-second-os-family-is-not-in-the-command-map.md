# 0032 · A second OS family gets parsers by name, not a place in the command map

- **Status:** accepted, user may veto
- **Date:** 2026-12-07 · **Proposed by:** Claude, from netmapper's BOSS/Junos work · **Objection:** Margrit

Extends 0007 (commands matched like the CLI matches them) and 0017 (an unregistered
parser called directly). Does not change 0002: still standard library only.

## Context

netmapper's decision 0011 lists three platforms. Two of them are not Fabric
Engine, and until now this library had parsers for neither - so netmapper's
0024 ("netmapper writes no parsing of its own") and its 0011 could not both
hold. The session layer arrived here in 0028 with `Platform.ERS` and
`Platform.JUNOS` profiles already; the parsers are the other half.

Writing them turned up a problem that has nothing to do with either family.
**`find_parser` is keyed on command text alone.** These commands exist on more
than one family with completely different output under them:

| Command | Fabric Engine | ERS / BOSS |
|---|---|---|
| `show sys-info` | `General Info :` sections, `SysDescr`, `SysUpTime` | flat `sysDescr:` / `sysUpTime:` lines, no sections |
| `show mlt` | four `=====`-titled tables, `MLTID IFINDEX NAME` | one table, `Id Name Members Bpdu Mode Status Type` |
| `show lldp neighbor` | a table | one indented block per neighbour |
| `show interfaces` | needs `gigabitEthernet` and a sub-command | the port table itself |
| `show version` | not a command | — (Junos: the identity header) |

`parse("show mlt", text)` cannot be right for both. The registry has no
platform dimension, and it must not get one from the session layer: `Platform`
lives in `fabric_weft.session`, and `tests/test_session_layering.py` asserts
that no parser module imports that subpackage, because the parsers stay a
zero-dependency install (0028). A second platform enum in the parser half, to
be kept in step with the first by hand, is worse than no enum at all.

## Decision

1. **One module per family:** `parsers/ers.py`, `parsers/junos.py`. A family's
   shapes stay together, because they are shapes of one OS and not of one
   command - ERS prints no `=====` title block and no long dashed rule
   anywhere, so `split_tables` finds no table in any BOSS output at all, and
   `values.ports` cannot read a flat `49-50`.
2. **Their parsers are declared `register=False` and exported by name**:
   `parse_ers_mlts`, `parse_junos_version`, and so on. `parse(command, text)`
   and `find_parser` remain the **Fabric Engine** dispatcher and keep answering
   exactly as they did.
3. The rule is the family's, not the command's. Even where a spelling does not
   collide today (`show ist`, `show lldp neighbors` with the plural), the
   family's parsers are all unregistered - so "which parse function do I call"
   has one answer per family rather than a list of exceptions, and no later
   command can turn a working `parse()` call into an ambiguous one.
4. **A fixture folder's name says which family it is**, and
   `tests/test_fixtures.py` resolves a capture through `BY_FAMILY` before
   `find_parser`. The golden-file discipline of 0006 applies unchanged: strict
   parse, reviewed `.json`, and a capture whose command has no parser yet skips
   as a backlog entry.
5. **`verified` from 0031 extends to parsers.** The ERS parsers are backed by
   real work captures (`tests/fixtures/ers-7.9-work/`, five commands, from
   switch-migrator where they have been the BOSS evidence since September). The
   Junos parsers are backed by **vendor sample output only**
   (`tests/fixtures/junos-doc-derived*/`), copied character for character from
   Juniper's CLI reference with the page recorded per file. Both are shipped;
   which is which is written down in the fixtures README and in each module's
   own docstring.

## What is NOT parsed, and why that is the point

- **ERS:** no `show vlan`, no `show mac-address-table`, no `show smlt` / `show
  slt` / `show lacp`. Captures of the first two exist in switch-migrator and
  the rest are requested there (its `docs/CAPTURE-REQUESTS.md` B1); none of
  them is needed by the consumer that asked for this work, and a parser with no
  reader is a parser nobody will notice is wrong.
- **ERS `show running-config` is deliberately refused.** switch-migrator reads
  it, and its capture is real. It is not copied here and no parser reads it,
  because a BOSS configuration prints RADIUS keys and SNMP community strings in
  the clear, and the tool asking for these parsers writes artifacts that get
  mailed. Port names would be the only thing gained.
- **Junos `show route`** is left out. The documented samples for it are almost
  all MPLS, MVPN, `extensive` and single-prefix variants rather than a plain
  multi-table listing, and a routing-table parser written against
  documentation, for a box that prints tens of thousands of prefixes, is the
  worst ratio of guesswork to value on offer. The three commands that are here
  - `show version`, `show interfaces terse`, `show lldp neighbors` - answer
  identity, interfaces with their addresses, and what the box is cabled to.
- **Junos bundle membership comes from the two commands that print it**
  (`aenet --> reth0.0` in `show interfaces terse`, the Parent Interface column
  in `show lldp neighbors`) rather than from a `show lacp interfaces` parser
  nobody can check.

## Objection

*Margrit:* "An unregistered parser is a parser `supported_commands()` does not
list, so this library now has a surface the README is the only index of." Accepted
as stated, and the README's command table gains a section for each family for
exactly that reason. The alternative - registering `show mlt` twice and picking
by a platform argument - moves the same ambiguity into `parse()`, where it would
be resolved by a default, and a default here means "silently collected as ERS",
which is the trap `session/platforms.py` already refuses to lay.

*Margrit, second:* "Junos ships with no capture, again." True, and 0031 already
said so about the profile. What is new is that the gap is now in *parsers*,
where a wrong column offset returns a confident wrong record rather than a
failed login. Hence the narrowness: three commands, each read from a documented
sample whose spacing is kept byte for byte in the fixture, and nothing inferred
about a command whose sample output could not be read. The first real Junos
capture replaces the fixture folder and keeps the tests.

## Consequences

Four tools share one parser library across three OS families, and the thing that
decides which parser you get is the thing the caller already knows - the platform
it opened the session with.

The honest cost: `parse(command, text)` is now less than the whole library, and a
reader who learns it from the README's first example will not find
`parse_ers_mlts` unless they read on. A later record may give `parse()` an
explicit, non-defaulting platform argument once something in the parser half can
name a platform without reaching into the session layer.
