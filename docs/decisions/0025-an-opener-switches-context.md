# 0025 · A context opener switches context; `show running-config verbose` is read

- **Status:** accepted (Claude, 2026-12-01) · **Objection:** none yet
- **Date:** 2026-12-01 · **Proposed by:** Claude, audit finding A14 · **Corrects:** 0016

No golden file moves.

## Decision

Three corrections to 0016's context rule, all from one capture:

1. **A context opener while a context is open switches context.** It closes the
   one it is in and opens its own, exactly as typing it at the CLI does. It is no
   longer reported as "not closed by `exit`".
2. **A context restated in another case is the same context.** The line is still a
   record, and the commands after it keep the context's **first** spelling, so one
   context stays one key for whoever groups by it.
3. **`config terminal` inside the body re-enters config mode** and is not a command
   of its own. An `exit` with no context open is still reported - unless a
   `configure terminal` follows within four commands, which is the switch stepping
   out of config mode to print one operational command.

`router bfd`, `router vrrp` and `application` are added to `_OPENER`.

## Why

`show running-config verbose` prints every default, and with them four shapes no
plain `show running-config` has:

```
interface Vlan 1                    interface gigabitEthernet 1/1
no ip bfd                           ip dhcp-snooping untrusted
interface vlan 1   <- restated      interface gigabitEthernet 1/2
no ip igmp proxy                    ip dhcp-snooping untrusted
exit               <- once          ... 26 ports, then one `exit`

no energy-saver enable              router bfd
exit               <- leaves        no traps
energy-saver deactivate             exit
configure terminal <- and back      (and `router vrrp`, and `application`)
```

0016 read a context as opened by a known command and closed by `exit`, and treated
an opener arriving while a context was open as an anomaly. That is not what the
CLI does: the opener switches context there, which is why the switch prints 26 port
contexts in a row with one `exit` at the end of the run. The rule was written from
captures where every context happened to be closed.

The cost: 5257 lines of real configuration came back `complete=False` with 33
reported lines, and under `strict=True` - the mode decision 0005 exists for, the
one an exact pre/post-migration check uses - the parse raised and the caller got
nothing. After the correction: 3945 records, nothing skipped, `complete=True`.

**The guard that found the rest of this stays.** `_OPENER` is a list, so an opener
missing from it shows up as "`exit` without a context to close" rather than as a
silent misread (0016). That report is exactly what named `router bfd`, `router
vrrp`, `application` and the config-mode step-out: eight reported lines, four
shapes, on a capture nobody had run through this parser. So the step-out is
recognised by what follows it - a `configure terminal` - and not by dropping the
check, which would have turned every unknown opener into a quiet misattribution of
every command after it.

## What it changes in practice

Nothing in the corpus: all 18 `show running-config` captures here, and all 7 in
switch-migrator's tree, parse to the same records with nothing skipped, and no
golden file moves. Every VOSS running-config in both trees is now `complete`; the
three ERS ones still refuse with "no 'config terminal' line", which is right.

The shapes are covered by tests in `tests/test_config.py` that quote the lines
from the capture named below rather than invent them. The capture itself is **not**
copied in: it is a full verbose configuration and this repository is public, so
whether it belongs here is the owner's call, not a test's.

Evidence:
`switch-migrator/tests/fixtures/voss_94_lab3/r4_node-b_show_running_config_verbose.txt`
- `show running-config verbose` on a 9.4 GNS3 node, round 4, 2026-11-29.

## Objection

*Anticipated:* "an opener that switches context hides a missing `exit`." It does -
a configuration that genuinely lost an `exit` now reads as a context switch. That
loss is accepted, because the shape is indistinguishable from the one the switch
prints on purpose, 26 times in a row, and because a configuration this parser reads
came from a switch rather than from a person typing it. The end-of-body check still
reports a context left open when the output stops inside one.
