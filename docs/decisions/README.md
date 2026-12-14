# Decisions

One file per decision, numbered, never rewritten. A changed decision gets a new
record that says which one it supersedes, and the old record gets a "superseded by" line.

| # | Decision | Status |
|---|---|---|
| [0001](0001-name.md) | Name: `fabric-weft` / `fabric_weft` | accepted, user may veto |
| [0002](0002-scope-and-dependencies.md) | Text in, records out; standard library only; Python ≥ 3.10 | accepted |
| [0003](0003-parsing-approach.md) | Own table splitter plus row patterns, not TextFSM/TTP | accepted |
| [0004](0004-data-model.md) | Frozen dataclasses with normalised values | accepted |
| [0005](0005-error-policy.md) | Lenient by default, strict on request, switch errors raise | accepted |
| [0006](0006-fixtures.md) | Real captures are the evidence; golden files | accepted |
| [0007](0007-command-matching.md) | Commands matched like the CLI matches them | accepted |
| [0008](0008-port-lists.md) | How port lists are expanded | accepted |
| [0009](0009-key-value-output.md) | `Key : value` output read into sections; durations as `timedelta` | accepted, user may veto |
| [0010](0010-empty-fixtures.md) | Empty captures are fixtures only when listed | accepted, user may veto |
| [0011](0011-command-arguments.md) | A parser may say which arguments it accepts | accepted |
| [0012](0012-column-one-left.md) | A value one character left of its header belongs to that column | accepted |
| [0013](0013-vlan-zero.md) | VLAN 0 in a VLAN cell means "no VLAN" | accepted, user may veto |
| [0014](0014-running-config.md) | `show running-config`: one record per command, kept as printed | accepted, user may veto; context rule superseded by 0016 |
| [0015](0015-mypy-strict.md) | mypy in strict mode is a development check | accepted |
| [0016](0016-config-contexts.md) | A config context is opened by a known command, not found by layout | accepted, user may veto |
| [0017](0017-second-record-type.md) | A second record type from the same output gets its own, unregistered parser | accepted, user may veto |
| [0018](0018-columns-that-overflow.md) | A value may overflow its column and must not be cut in two (opt-in `shapes`); the whole migration-night path is opted in | accepted, user may veto |
| [0019](0019-dvr-and-auto-sense.md) | `show dvr interfaces` and `show interfaces gigabitEthernet auto-sense`: the last two commands only switch-migrator could read | accepted, user may veto |
| [0020](0020-channel-guessing-is-the-callers-choice.md) | Whether to guess a channel count is the caller's choice: membership guesses wide, members never invent (supersedes 0008 rule 2) | accepted |
| [0021](0021-the-date-column-is-anchored-right.md) | A column at the end of a row is read from the right, so free text in front of it cannot absorb it (`show interfaces gigabitEthernet state` DATE) | accepted |
| [0022](0022-a-header-block-survives-one-blank-line.md) | A header block survives one blank line (9.4 `show mlt` data-path table) and never swallows a footer | accepted |
| [0023](0023-a-name-is-read-as-printed.md) | A name is read as printed; only a blank column means "no name" (`free_text` for a column somebody types into, `optional` for the switch's own vocabulary) | accepted |
| [0024](0024-a-table-title-may-have-several-spellings.md) | A table title is matched in every spelling the switch prints (`LACP Extension` / `LACP Extention`) | accepted |
| [0025](0025-an-opener-switches-context.md) | A context opener switches context, a restated context is the same one, and `config terminal` re-enters config mode: `show running-config verbose` is read (corrects 0016) | accepted |
| [0026](0026-the-switch-counts-its-own-rows.md) | `show interfaces gigabitEthernet fdb-entry` is read (`PortFdbEntry`, front ports only); a blank line inside a body is a page break, a legend ends it, and every capture's record count is checked against the tally the switch printed | accepted |
| [0027](0027-a-column-label-may-have-several-spellings.md) | A column label is matched in every spelling the switch prints (`GW-IPV4` / `GW IPv4`), anchored on the first word so a two-word header cannot truncate the value | accepted |
| [0028](0028-session-layer.md) | The session layer lives here, behind the optional `[session]` extra: what it owns, and how that keeps 0002's promise (amends 0002) | accepted |
| [0029](0029-read-only-guard.md) | The read-only guard: whole-word read verbs per platform, session setup as closed exact literals, guarded at the runner choke point | accepted |
| [0030](0030-modest-defaults.md) | Defaults are modest, because a sweep runs under a person's own account: `CONSERVATIVE_WORKERS`, `command_pause` | accepted |
| [0031](0031-an-unverified-platform-ships-labelled.md) | An unverified platform ships labelled `verified=False`, and carries its own line-anchored `error_markers` - Junos does not prefix a rejection with `%` | accepted |
| [0032](0032-a-second-os-family-is-not-in-the-command-map.md) | A second OS family (ERS/BOSS, Junos) gets one module and parsers exported by name, not a place in the command map: `parse()` stays the Fabric Engine dispatcher (extends 0007, 0017) | accepted, user may veto |
| [0033](0033-the-bundle-is-proved-by-running-its-suite.md) | The bundle is proved by unpacking it and running the suite inside it; four capture sets its tests read BY NAME join `BUNDLED_CAPTURES` (command coverage could not see them) | accepted |
| [0034](0034-a-local-fdb-row-names-a-binding.md) | A `learned` + `LOCAL` I-SID FDB row names the BINDING (`u:1/9`, `c695:MLT-401`), not an interface: `IsidMacEntry` gains `endpoint` and `customer_vid`, and `port` resolves through them (corrects the doc-derived guess behind 0018) | accepted |
| [0035](0035-an-empty-marker-is-not-a-dangling-range.md) | A wrapped cell holding only `-` is replaced by its continuation, not concatenated with it: `-` + `u:1/4,1/9` lost a whole I-SID | accepted |
| [0036](0036-the-insight-port-is-a-port.md) | `1/sN`, the insight port, is a port: without it all five `show lacp interface` tables rejected its row and strict mode lost the whole command | accepted |
| [0037](0037-show-mlt-i-sid-is-its-own-command.md) | `show mlt i-sid` is registered in its own right: as an argument to `show mlt` it looked for the wrong table and failed a well-formed capture | accepted |

Template: **Status**, **Date**, **Proposed by**, **Objection**, then *Decision*, *Why*,
and the objection with its answer.
