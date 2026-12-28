# 0029 · The read-only guard: whole-word verbs, and setup as closed literals

- **Status:** accepted; amended by [0038](0038-dir-is-a-read-verb-on-voss.md)
- **Date:** 2026-12-07 · **Proposed by:** Kurt · **Objection:** none

## Context

Every tool in this estate promises its users that it only ever sends `show`
commands. That promise is its licence to run inside a change window. With the
session layer here ([0028](0028-session-layer.md)), this repository is now the
single place that guarantees it for all four tools.

switch-migrator's gate was a prefix allowlist:

```python
_READ_ONLY_PREFIXES = ("show", "terminal", "term ", "enable")
if not text.startswith(_READ_ONLY_PREFIXES): raise ConfigError(...)
```

It held in practice, but it has three weaknesses, and the `"term "` entry - a
prefix with a trailing space, to stop `terminal`-anything from matching - is the
smell that gives them away.

1. **`startswith` is not a word match.** `showconfig` and `show-tech` pass it.
2. **It conflates two different things.** `show` is what a *caller* asks for;
   `enable` and `terminal more disable` are what the *library* sends to set the
   session up. Allowing both through one list means a caller can send `enable`,
   or any `terminal ...` string at all.
3. **It cannot describe a platform.** netmapper's first implementation
   allowlisted `diagnose`, which reads on some gear and is a full write surface
   on FortiGate (`diagnose debug`, `diagnose hardware`, `diagnose sys`). A
   single global prefix list has no way to say "this verb is a read *here* and
   not *there*".

Weakness 2 also blocks Junos, which netmapper's 0011 wants: turning paging off
there is `set cli screen-length 0`, and `set` in configuration mode is the
platform's write verb. No prefix list can allow that command and refuse
`set system host-name evil`.

## Decision

The guarantee is built from two separate rules.

**1. A caller's command must be a read.** Its first whole word must be in the
platform's `read_verbs` - a `frozenset` on a frozen, slotted `PlatformProfile`,
inside a `MappingProxyType`. Today every platform allows exactly `{"show"}`. A
runner that does not know its platform (one replaying a capture) checks against
`COMMON_READ_VERBS`, the *intersection* of every profile's verbs - never the
union, so an unknown platform is treated as strictly as the strictest known one.

**2. A session-setup command is an exact literal this library owns.** The
complete list per platform is `setup_commands(platform)`: the privilege command
where the platform has one, and every paging spelling including fallbacks.
`SshRunner` puts every setup command it sends through `setup_command()`, so even
a bug inside this library cannot put an arbitrary string on the wire during
setup. Rule 1 does not reach them, because `enable`, `terminal` and `set` are
not read verbs - so a caller cannot send them at all.

Rule 2 is what makes Junos safe. As one exact literal in a closed tuple,
`set cli screen-length 0` opens nothing. As a prefix, `set` would open the whole
configuration tree.

**The guard sits at the choke point, not beside it.** `BaseRunner.run()` is the
template method: it applies any spelling override, puts the result through the
guard, and only then calls `_send()`, which is what a runner subclass
implements. So every runner is guarded - live, replay and dry run - and so is
any runner written later. In switch-migrator the gate only checked configuration
overrides and the command catalogue; a collector could have called `run()` with
anything.

**It cannot be widened per call.** `read_only_command(command, platform, what)`
has no `force=`, no `allow=`, no `strict=False`; a test asserts the signature.
Adding a verb is an edit to `platforms.py` in this repository, with a decision
record, after somebody has checked that verb against that platform's manual.

**Two further restrictions**, neither of which any command in the estate needs:

- Anything that can carry a second command - a newline, a carriage return, `;` -
  is refused outright, because only the first word is checked and netmiko would
  send the rest of the line unchecked. (switch-migrator added this on
  2026-11-26, for the same reason.)
- Shell and CLI metacharacters - `| & \` $ > < \\` and NUL - are refused. `|` is
  the one that matters: it looks like a harmless display filter, and on Junos
  `show configuration | save /var/tmp/x` writes a file on the device. Filtering
  pipes to a safe subset was rejected as a larger surface for no present
  benefit.

**Session setup cannot be remapped.** `check_overrides()` refuses an override
whose key is a setup literal on any platform. An override of `enable` whose
replacement happened to be a valid read would otherwise have left the session
unprivileged for a whole run, quietly.

## Why not simply keep the prefix list

It works today, and "it works today" is how a guarantee rots. The failure mode
of this particular guard is a tool writing to a production switch during a
change window, so the cost of being careful here is close to zero against the
cost of being wrong once.

## Consequences

`tests/test_session_read_only.py` is the promise in executable form: every write
in a list of thirty real commands - `configure terminal`, `set interfaces ...
disable`, `commit`, `diagnose debug enable`, `execute reboot`, `save config`,
`clear mac-address-table`, `write memory` - is asserted refused on *every*
platform, and asserted unsendable through *every* runner. `diagnose` has a test
of its own naming the FortiGate trap, so nobody re-adds it from memory.

A platform whose reads genuinely need a second verb will fail
`test_every_platform_allows_only_show_today`. That test is a tripwire, not a
rule: it fails so the change is looked at on purpose.
