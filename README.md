# fabric-weft

**A parser library for Extreme Networks Fabric Engine / VOSS `show` commands.** It
takes the text netmiko returns and gives you typed Python records: ports, VLANs,
I-SIDs, MLTs, LLDP neighbours, and more to come.

**It also has the read-only sessions that fetch that text** - `fabric_weft.session`,
optional and separate. Jump to [Reading a switch](#reading-a-switch-fabric_weftsession).

Standard library only · Python ≥ 3.10 · tested against real captures

```python
from netmiko import ConnectHandler
from fabric_weft import parse

with ConnectHandler(device_type="extreme_vsp", host="192.0.2.10", ...) as switch:
    command = "show mlt"
    result = parse(command, switch.send_command(command))

for mlt in result:
    print(mlt.mlt_id, mlt.name, mlt.members, mlt.lacp_oper_up)
# 35 MLT035.s.1/2/23/24 ('1/1', '1/2', '1/23', '1/24') False
```

## Install

```bash
pip install git+https://github.com/<owner>/<repo>.git   # or from the internal mirror
pip install -e '.[dev]'                                  # working on the library itself
```

### One-file bundle (no git on the target)

```bash
python3 tools/make-bundle.py     # -> dist/fabric-engine-parser-bundle-<version>.py
```

One self-extracting text file (plain ASCII, SHA-256 checked) with every file git
tracks, minus `council/`. On the target, with Python 3.8+ to unpack and 3.10+
for the library:

```bash
python3 fabric-engine-parser-bundle-0.1.0.py          # new ./fabric-engine-parser, or update the copy you are in
python3 fabric-engine-parser-bundle-0.1.0.py --list   # what is inside
```

It prints the `pip install -e .` for a new `.venv` (`'.[dev]'` to work on it,
`'.[capture]'` for `tools/capture.py`). An update rewrites only what changed,
removes what an earlier bundle installed and this one dropped
(`.fabric-engine-parser-files`, git-ignored), and never touches `.venv`, `.git`
or `dist/`; fixtures you captured yourself stay. The name carries `__version__`
(which must match `pyproject.toml`): the same contents again are a no-op,
different contents under an existing name are refused until the version is
bumped (`--force` overrides).

**network-helper-toolz installs from this folder.** Its bundle carries only
itself and states `fabric-weft>=...` as a requirement; unpack this one beside
it and `pip install -e ../fabric-engine-parser` from there. So a version bump
here is shipped once and read by every tool on the host, instead of each tool
shipping whichever copy it happened to vendor.

migration-check and switch-migrator still carry their own copy of the library
in `vendor/fabric-weft/` and do not need this bundle.

## Supported commands

Every word can be abbreviated (`sh int gig name 1/1-1/4`), and arguments after the
command are ignored (`show ip route vrf RED`). Each parser can also be imported
and called directly.

| Command | Function | Record |
|---|---|---|
| `show interfaces gigabitEthernet [interface]` | `parse_port_interfaces` | `PortInterface` |
| `show interfaces gigabitEthernet name` | `parse_port_names` | `PortName` |
| `show interfaces gigabitEthernet state` | `parse_port_states` | `PortState` |
| `show interfaces gigabitEthernet vlan` | `parse_port_vlans` | `PortVlans` |
| `show interfaces gigabitEthernet i-sid` | `parse_port_isids` | `PortIsid` |
| `show interfaces gigabitEthernet l1-config` | `parse_port_l1_config` | `PortL1Config` |
| `show interfaces gigabitEthernet auto-sense` | `parse_port_auto_sense` | `PortAutoSense` |
| `show interfaces gigabitEthernet error` | `parse_port_errors` | `PortErrors` |
| `show interfaces gigabitEthernet fdb-entry` | `parse_port_fdb` | `PortFdbEntry` |
| `show vlan basic` | `parse_vlans` | `Vlan` |
| `show vlan members` | `parse_vlan_members` | `VlanMembers` |
| `show vlan i-sid` | `parse_vlan_isids` | `VlanIsid` |
| `show vlan mac-address-entry` | `parse_mac_entries` | `MacEntry` |
| `show i-sid mac-address-entry` | `parse_isid_mac_entries` | `IsidMacEntry` |
| `show i-sid` | `parse_isids` | `Isid` (with `PortBinding`, `MltBinding`) |
| `show isis spbm i-sid all` / `show isis spbm i-sid config` / `show isis spbm i-sid discover` | `parse_spbm_isids` | `SpbmIsid` |
| `show mlt` | `parse_mlts` | `Mlt` (all four tables merged) |
| `show mlt i-sid` | `parse_mlt_isids` | `MltIsid` |
| `show virtual-ist` | `parse_virtual_ist` | `VirtualIst` |
| `show smlt mlt` | `parse_smlt_mlts` | `SmltMlt` |
| `show lacp interface` | `parse_lacp_ports` | `LacpPort` (with `LacpParticipant`) |
| `show lacp interface` (aggregator tables) | `parse_lacp_aggregators`, called directly | `LacpAggregator` |
| `show vlacp` | `parse_vlacp_global` | `VlacpGlobal` (the switch-wide setting) |
| `show vlacp interface` | `parse_vlacp_interfaces` | `VlacpInterface` |
| `show lldp neighbor summary` | `parse_lldp_summary` | `LldpNeighborSummary` |
| `show lldp neighbor` | `parse_lldp_neighbors` | `LldpNeighbor` |
| `show sys-info` | `parse_sys_info` | `SysInfo` (name, release, model, uptime, MACs) |
| `show software` | `parse_software` | `Software` (with `SoftwareRelease`) |
| `show isis adjacencies` | `parse_isis_adjacencies` | `IsisAdjacency` |
| `show isis interface` | `parse_isis_interfaces` | `IsisInterface` |
| `show isis system-id` | `parse_isis_system_ids` | `IsisSystemId` |
| `show isis` | `parse_isis_settings` | `IsisSettings` |
| `show isis lsdb` | `parse_isis_lsdb` | `IsisLsp` |
| `show isis spbm` | `parse_spbm_instances` | `SpbmInstance` |
| `show isis spbm nick-name` | `parse_spbm_nicknames` | `SpbmNickname` |
| `show isis spbm unicast-fib` | `parse_spbm_unicast_fib` | `SpbmUnicastRoute` |
| `show ip vrf` | `parse_vrfs` | `Vrf` |
| `show ip route [vrf X]` | `parse_ip_routes` | `IpRoute` |
| `show ip arp [vrf X]` | `parse_arp_entries` | `ArpEntry` |
| `show ip interface [vrf X]` | `parse_ip_interfaces` | `IpInterface` |
| `show dvr` | `parse_dvr_summary` | `DvrSummary` (role, domain, operational state) |
| `show dvr members` | `parse_dvr_members` | `DvrMember` (and how many are unresolved) |
| `show dvr backbone-members` | `parse_dvr_backbone_members` | `DvrBackboneMember` |
| `show dvr interfaces` | `parse_dvr_interfaces` | `DvrInterface` (which L2 I-SID carries which VLAN) |
| `show dvr host-entries` | `parse_dvr_host_entries` | `DvrHostEntry` |
| `show dvr database` | `parse_dvr_database` | `DvrDatabaseEntry` (what the node holds) |
| `show dvr routes` | `parse_dvr_routes` | `DvrRoute` (what it advertises) |
| `show dvr backbone-entries` | `parse_dvr_backbone_entries` | `DvrBackboneEntry` (host, and the Controller that advertised it) |
| `show pluggable-optical-modules config` | `parse_optics_config` | `OpticsConfig` |
| `dir` | `parse_dir` | `FlashUsage` (free space before an image lands) |
| `show running-config` | `parse_running_config` | `ConfigCommand` (section, context, command as printed) |

The records are frozen dataclasses. Their fields are listed in the source, one module per
command family under `src/fabric_weft/parsers/`. What is planned next is in
`council/PLAN.md`. `tests/test_readme.py` holds this table to the command map, so a
parser that is registered and not listed here fails the suite.

### Two more OS families, by name rather than through `parse()`

ERS/BOSS and Junos spell several commands exactly as Fabric Engine does
(`show sys-info`, `show mlt`, `show lldp neighbor`, `show interfaces`) and print
something else entirely under them. The command map is keyed on command text, so
these parsers are **not in it**: `parse("show mlt", text)` stays the Fabric
Engine answer, and a caller that knows which family it opened the session with
imports the parser it wants (decision
[0032](docs/decisions/0032-a-second-os-family-is-not-in-the-command-map.md)).

| Family | Command | Function | Record | Evidence |
|---|---|---|---|---|
| ERS / BOSS | `show sys-info` | `parse_ers_sys_info` | `ErsSysInfo` (name, model, HW/FW/SW, uptime) | **real** work captures |
| ERS / BOSS | `show interfaces` | `parse_ers_interfaces` | `ErsInterface` (port, trunk, admin/oper/link, speed) | **real** |
| ERS / BOSS | `show mlt` | `parse_ers_mlts` | `ErsMlt` (id, name, members, mode, enabled) | **real** |
| ERS / BOSS | `show lldp neighbor` | `parse_ers_lldp_neighbors` | `ErsLldpNeighbor` (one block per neighbour) | **real** |
| ERS / BOSS | `show ist` | `parse_ers_ist` | `ErsIst` (peer IP, IST VLAN, session) | **real** |
| Junos | `show version` | `parse_junos_version` | `JunosVersion` (host name, model, release, family) | vendor docs only |
| Junos | `show interfaces terse` | `parse_junos_interfaces_terse` | `JunosInterface` (state, families, addresses, `aenet` parent) | vendor docs only |
| Junos | `show lldp neighbors` | `parse_junos_lldp_neighbors` | `JunosLldpNeighbor` (local and parent interface, chassis id, port info) | vendor docs only |

**Verified column, read it.** The ERS parsers were written against real captures
of production switches. The Junos ones were written against sample output copied
from Juniper's CLI reference - no Junos box in this estate has been read through
this library, the same standing `Platform.JUNOS` carries
([0031](docs/decisions/0031-an-unverified-platform-ships-labelled.md)).
`tests/fixtures/README.md` names the page every Junos fixture came from.
Port lists on BOSS are flat (`49-50`, `1/1-1/3` on a stack), so that family has
its own `ers_ports`; `values.ports` reads Fabric Engine's `slot/port` form only.

## What you get back

```python
result = parse("show vlan basic", text)
result.records      # tuple of Vlan
result.complete     # False if any line could not be read
result.skipped      # (SkippedLine(line=..., reason=...), ...)
result.as_dicts()   # plain dicts, e.g. for JSON
```

What the values look like:

- `up`/`down`, `true`/`false` and `enable`/`disable` become `bool`.
- `-`, `--`, `N/A` and `NONE` become `None`.
- Port lists are expanded: `'1/1-1/3'` becomes `('1/1', '1/2', '1/3')`.
- MACs come out as `aa:bb:cc:dd:ee:ff`.
- Uptimes come out as `datetime.timedelta`.
- Numbers printed in hex (`0xc0`) become `int`. VLAN `0` means "no VLAN": `None` or `()`.
- IS-IS system IDs stay `xxxx.xxxx.xxxx`, and every IS-IS and SPBM record carries
  `system_id`, so adjacencies, nicknames, FIB entries and the LSDB join on it.
- Interfaces keep their printed name (`Port1/1`, `Port-cpp`); records that have one
  also give `port` (`'1/1'`, or `None` when it is not a front port).
- Words the switch can extend, such as VLAN type or I-SID type, stay as printed.
- `show running-config` is not interpreted: one `ConfigCommand` per line, with the
  section and context it stands in (decision 0014).

## Reading a switch (`fabric_weft.session`)

The parsers above need text. Getting that text - SSH, the login ritual old BOSS
gear needs, privileged mode, turning the pager off and proving it worked, retry,
giving up on a dead box - is `fabric_weft.session`. Four tools in this estate were
keeping their own copy of it; now they share this one. Decision
[0028](docs/decisions/0028-session-layer.md) says where the layer stops.

It is an **optional extra**, so `pip install fabric-weft` still installs nothing
but fabric-weft and the parsers still need no dependencies at all:

```bash
pip install -e '.[session]'   # netmiko, paramiko<4 - only the live SSH runner needs them
```

A consumer makes three or four calls:

```python
from fabric_weft import parse
from fabric_weft.session import Credentials, Device, Platform, RunnerSettings, SshRunner

runner = SshRunner(
    Device("access-07", "10.1.1.17", Platform.VOSS),   # 1. what, and where
    Credentials("readonly", password),                  # 2. who
    RunnerSettings(),                                   # 3. how - the defaults are fine
)
try:
    for mlt in parse("show mlt", runner.run("show mlt")):   # 4. read
        print(mlt.mlt_id, mlt.members)
finally:
    runner.close()
```

Swap the runner and nothing else changes - which is how a test suite runs with no
network and no device:

```python
from fabric_weft.session import DryRunRunner, OfflineRunner

OfflineRunner("access-07", Path("output/raw"))   # replays a saved capture
DryRunRunner("access-07", Platform.VOSS)         # records what WOULD be sent
```

`OfflineRunner` reads `<root>/<device>/<command slug>.txt`, which is the layout
`SshRunner` writes when given `RunnerSettings(raw_dir=...)` - so a capture replays
with no translation step. `DryRunRunner` answers every command with `""`, which
walks a collector down every fallback branch, so `runner.commands` afterwards is
the full list of what the tool could send. That is the honest answer to "prove this
only reads".

Neither of those two needs the extra: the runner contract, the read-only guard and
both replay runners are standard library only, and only `SshRunner`,
`quick_auth_check` and `enable_legacy_ssh_algorithms` need an SSH stack.

### The read-only guarantee lives here

Every command sent through **any** runner goes through one guard, at the choke
point in `BaseRunner.run()`. This is now the single implementation of the promise
that switch-migrator, migration-check, netmapper and TRuffle all make to their
users: *they only ever read*.

```python
runner.run("show mlt")           # fine
runner.run("configure terminal") # NotReadOnly, before any transport exists
runner.run("enable")             # NotReadOnly - session setup is the library's, not yours
```

Two rules, kept apart on purpose ([0029](docs/decisions/0029-read-only-guard.md)):

- **a caller's command** must have a read verb as its first whole word - today
  `show`, on every platform, per platform so that a verb which reads on one and
  writes on another (`diagnose` is a write surface on FortiGate; `set` is Junos's
  write verb) cannot be allowed globally;
- **session setup** - `enable`, `terminal more disable`, `set cli screen-length 0`
  - is a closed set of exact literals this library sends itself. A caller cannot
  ask for one, and cannot remap one.

Command chaining (`;`, newlines) and metacharacters (`|`, redirects,
substitutions) are refused outright - `show configuration | save /var/tmp/x`
writes a file on a Junos box. There is no `force=` and no per-call override:
widening the guard means editing `platforms.py` here, with a decision record.

### Platforms

| Platform | netmiko driver | Paging off | Privileged mode | Verified |
|---|---|---|---|---|
| `Platform.VOSS` | `extreme_vsp` | `terminal more disable`, then `term more dis` | `enable` | yes |
| `Platform.ERS` | `extreme_ers` | `terminal length 0` | `enable` | yes |
| `Platform.JUNOS` | `juniper_junos` | `set cli screen-length 0` | none needed | **no** |

`Platform.JUNOS` is doc-derived: no Junos box in this estate has been read through
it yet, so `SshRunner` says so in `setup_warnings` rather than letting an
unverified profile look like a verified one. See
[0031](docs/decisions/0031-an-unverified-platform-ships-labelled.md).

A profile also carries `error_markers`, the platform's own rejection wording,
matched at the start of a line. VOSS and ERS need none - they say
`% Invalid input ...`, which the shared detector reads. Junos says
`error: syntax error` and `unknown command.`, and without those markers its
rejections would come back as successful output. The line anchor is load-bearing:
a healthy `show interfaces extensive` prints `Input errors: 0`.

### Defaults are modest on purpose

A sweep usually runs under a named human account, so every login lands in TACACS
and the SIEM with that person's name on it. `CONSERVATIVE_WORKERS` (2) is the
suggested concurrency, and `SshSettings(command_pause=...)` paces one session
deliberately - together they turn a sweep into a trickle. Decision
[0030](docs/decisions/0030-modest-defaults.md) has the reasoning.

### What it deliberately does not do

It does not choose which commands you send, parse anything, run your thread pool,
read your configuration file or resolve your credentials. See
[`docs/session-consumers.md`](docs/session-consumers.md) for what each of the four
tools needs from it, and what it does not cover.

## Errors

| | default | `strict=True` |
|---|---|---|
| a line that can't be read | skipped, listed in `result.skipped` | `ParseError` |
| the switch answered `% Invalid input ...` or `Error: ...` | `DeviceError` | `DeviceError` |
| no parser for the command | `UnknownCommandError` | `UnknownCommandError` |

All three exceptions derive from `WeftError`. Use `strict=True` where a missed line
must stop the run, for example in pre/post migration checks. `% Invalid input` also
shows up when the account lacks the privilege for a command.

## Development

```bash
pytest                    # every fixture is parsed in strict mode and compared to its .json
pytest --update-golden    # after adding a capture or changing a parser: review the diff!
ruff check . && ruff format --check .
mypy                      # strict, on src and tests (decision 0015)
python tools/capture.py --host <lab-switch> --source fe-9.4-gns3   # needs '.[session]'
```

`tools/capture.py` drives `fabric_weft.session` rather than netmiko directly, so it
is also the worked example that the session API is usable.

- `docs/adding-a-parser.md`: how a parser is built.
- `docs/decisions/`: why the code looks the way it does.
- `tests/fixtures/README.md`: where each capture came from.
- `council/`: the team, its standing rules and the plan.
