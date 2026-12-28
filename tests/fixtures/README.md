# Test fixtures

Each folder holds the raw output of one source, one file per command. A file is
named after the command with spaces replaced by `_` (hyphens stay):
`show vlan i-sid` → `show_vlan_i-sid.txt`. Next to every `.txt` is the `.json`
the parser must produce for it (see `tests/test_fixtures.py`).

**Rule (decision 0006):** a fixture says where it came from. A real capture and a
reconstruction are not the same evidence. Only a real capture proves a parser.

| Folder | Source | Evidence |
|---|---|---|
| `prod-vsp7254-voss8.10/` | Real production captures, copied from `switch-migrator/tests/fixtures/voss_prod/gx-11-s72-p1-priv`. A VSP 7254XSQ. The release was not captured; its vIST peer runs 8.10.9.0, so this box most likely runs 8.10.x too. | **Real** |
| `prod-vsp7520-fe9.4.2/` | Real production captures from a **flex-UNI DC leaf** on Fabric Engine 9.4.2.0, a vIST member, read 2026-12-14 and relayed through switch-migrator (`switch-migrator/tests/fixtures/voss_942_prod`). The only capture of `show mlt i-sid` anywhere (decision 0037), the only `show lacp interface` with an **insight-port** row (0036), and the first production 9.4.2 output of any command. In `BUNDLED_CAPTURES`: `test_parsing.py` reads it by name. | **Real** |
| `prod-vsp7520-fe9.4.2-isid-fdb/` | The same switch and session, `show i-sid mac-address-entry` only - 3278 rows, 1.6 MB with its golden against 168 KB for every other command from that box. Split out **for its size alone** so the rest could be bundled; see its README. Its three `learned LOCAL` rows name a binding rather than an interface, which is decision 0034. Not bundled, and nothing reads it by name. | **Real** |
| `ers-7.9.4-5952-stack-prod/` | A real production **ERS 5952GTS two-unit stack** on BOSS 7.9.4, read 2026-12-14 and relayed through switch-migrator (`switch-migrator/tests/fixtures/ers_794_stack`). On 7.9.4 the MLT table carries a legend, SPEED carries its unit and `show lldp neighbor` centres a title in its banner - three shapes that each lost a whole command. An LLDP neighbour's `PortDesc` is masked whole (switch-migrator D49). In `BUNDLED_CAPTURES`: `test_ers.py` reads it by name. | **Real** |
| `shapes-unverified/` | Copied from `switch-migrator/tests/fixtures/voss/`. Origin not recorded. Some files have a real execution banner, some were clearly edited. Realistic shape, details unverified. | Shape only |
| `prod-vsp7400-dvr-controller-9.1/` | A real production **DvR Controller**, VSP 7400, 9.1, read by hand on 2026-12-03 and relayed through switch-migrator. The first capture anywhere of `show dvr interfaces` **with rows on a Controller**. The header is the switch's, verbatim - it is the whole point of the fixture (`GW IPv4`, two words). The ROWS are reconstructed: the capture was anonymised by masking digits with `**`, which changes each value's width and so moves every column after it, and 61 rows were cut to 2. The three rows here are plausible values padded to the real header's offsets, and the footer tallies them. See "Changes made while copying". | **Header real, rows reconstructed** |
| `doc-derived-9.x/` | Copied from `switch-migrator/tests/fixtures/voss_9x/`. Rebuilt from the Extreme command reference, **not** captured from a switch. It covers wrapped port lists and channelized ranges. `show_i-sid_mac-address-entry.txt` comes from `switch-migrator/tests/fixtures/voss_94_doc/` (KB 000121112): the only LOCAL, MLT and IST_PEER rows so far. | Shape only |
| `fe-9.4-gns3-sw1/` | Captured in the GNS3 lab with `tools/capture.py` on 2026-11-21, FEGNS3.9.4.0.0.GA. A lab switch with almost no config: no ports in any VLAN, no MLT, no vIST. `show_mlt` and `show_virtual-ist` are empty on purpose (`EMPTY_ON_PURPOSE` in `tests/test_fixtures.py`). | **Real** |
| `fe-9.4-gns3-fe-01/` … `fe-04/` | Captured in the GNS3 lab with `tools/capture.py` on 2026-11-22, FEGNS3.9.4.0.0.GA, privileged mode. Four access nodes with IS-IS adjacencies between them, CVLAN I-SIDs (fe-01/02: VLAN 40; fe-03/04: VLANs 10, 20, 30) and end devices. No MLT, no vIST (listed in `EMPTY_ON_PURPOSE`). `show_running-config.txt` checked: no credentials in it. | **Real** |
| `fe-9.4-gns3-lab2-fe-01/` … `fe-04/` | The same four nodes on 2026-11-22, after the lab2 config: MLT 10 with LACP on fe-01/fe-02 (links not connected, so no members), ELAN I-SID 30100 and VLANs 50, 60–68 on fe-01, IP shortcuts, a CLIP, VRF `blue` with an L3 VSN and IP interfaces on fe-03/fe-04, end-device traffic. Captured with `--vrf blue`; the `vrf blue` files of fe-01/fe-02 were removed (the switch answered `Error: The VRF Name entered does not correspond to any VRF`, kept as a unit test). fe-04 captured a second time after a lost prompt. | **Real** |
| `fe-9.4-gns3-lab3-fe-01/`, `…-fe-02/` | fe-01 and fe-02 again on 2026-11-22, after cabling 1/5–1/7 between them (the GNS3 nodes can only be cabled on 1/1–1/7) and adding `untagged-traffic port 1/7` to I-SID 30100. MLT 10 still has no members: LACP is configured on the ports but not enabled globally. | **Real** |
| `fe-9.4-gns3-lab4-fe-01/`, `…-fe-02/` | fe-01 and fe-02 on 2026-11-22 after global `lacp enable`: MLT 10 up with members 1/5–1/6 and the other switch as LACP partner. Enabling LACP also added `vlacp enable` and dropped `vlan mlt 50 10`, so MLT 10 is an access MLT without VLANs here. | **Real** |
| `fe-9.4-gns3-lab5-fe-01/`, `…-fe-02/` | fe-01 and fe-02 on 2026-11-22 after `vlan mlt 50 10` and an attempt at `mlt 10 encapsulation dot1q` (LACP off, change, LACP on). The encapsulation did not stick: MLT 10 is an access LACP MLT carrying VLAN 50 untagged on 1/5–1/6. | **Real** |
| `fe-9.4-gns3-lab6-fe-01/` … `fe-04/` | All four on 2026-11-22 after a clean rebuild from `tools/lab/` (build 2). MLT 10 is a trunk LACP MLT; MLT 20 is an SMLT whose links ended up between fe-01 and fe-02 (a leftover cable), so fe-03's MLT 20 and VRF blue VLAN 103 are down; the vIST lines did not take, so there is no vIST. `tools/lab/README.md` records what worked and what did not. | **Real** |
| `fe-9.4-gns3-dojo-dvr4-fe-01-controller/`, `…-fe-02-controller/` | Two real **DvR Controllers**, captured over the serial console on 2026-12-26 after DvR was configured by hand on the fabric-dojo lab (FE 9.4.0.0, 5520-24T). Both sets ship in the bundle, and neither is redundant: each names only itself in `show dvr members` while both print `1 out of 2`, so one alone would look like a complete domain. The first capture anywhere of `show dvr host-entries`, `show dvr members`, `show dvr members`, `show dvr backbone-entries`, `show dvr database`, `show dvr routes` and `show dvr l3vsn` **with rows**, and the first `show dvr interfaces` from a 9.4 Controller (the only other one is 9.1 with reconstructed rows). The two sets are the evidence for the finding in `parsers/dvr.py`: each Controller holds ONLY the hosts on its own UNI ports - fe-01 has 10.10.40.1, fe-02 has 10.10.40.2, and `show dvr host-entries ipv4 <the other one>` answers `0 out of 2` rather than naming the node that has it. `show ip arp` has rows here because a Controller is the gateway. `show_isis_spbm_ip-unicast-fib` was captured and then removed: `find_parser` routes that command to `show isis spbm`, so the fixture could not be shipped until the mis-routing is fixed. | **Real** |
| `fe-9.4-gns3-dojo-dvr4-gateways-off-fe-02-controller/` | The same fe-02, minutes later, with `no dvr enable` on every one of its four VLANs - then put back. Three commands, kept for one measured fact: the node still reports **Role Controller and Operational State Up**, still **LISTS all four interfaces** (Admin State `disable`), and advertises **nothing**. `show dvr interfaces` and `show dvr routes` do diverge, and it takes the gateways being switched off - not a port going down (the route survives that) and not IP Shortcuts going off (that empties both tables and sets the state Down). It is the evidence behind `nh health`'s `dvr interfaces advertising` check, and the only capture anywhere with **`N/A` in the SPBMC State and IGMP Version columns**, which must read as None rather than False and 0. `show_dvr_routes.txt` is empty on purpose. | **Real** |
| `fe-9.4-gns3-dojo-dvr4-complete-fe-01-controller/`, `…-fe-02-controller/`, `…-fe-03-leaf/` | **The same lab built to its full design**, captured over the serial console on 2026-12-28 (FE 9.4.0.0, 5520-24T). The two sets above were taken while only one VSN existed; `dvr4.toml` designs four, and these have all four - so `show dvr interfaces` and `show dvr routes` carry **several rows**, which is what a check comparing the two tables had never been run against. The eight VPCS hosts were pinged before the tables were read, so `show dvr host-entries` holds real **DYNAMIC rows on real UNI ports** (1/4-1/7) beside the `cpp` LOCAL rows, instead of gateways only. fe-01 also carries a fifth DvR interface in **VRF `blue` with L3 VSN 30050**, added by hand for one reason: `VRFID` and `L3VSN ISID` are `0` in every row of every other capture, so no golden could tell the two columns apart - swap them in the parser and nothing failed. Here four rows have 0 in both and the fifth has 5 and 30050. The Leaf set is the **first capture of a DvR Leaf anywhere** and it is the evidence for two parser fixes: its `show dvr interfaces` header has **no `Admin State` column** (a Controller's has two `State` words, a Leaf's one), which raised `column 'STATE' not found` and skipped the whole table; and `backbone-members` / `backbone-entries` answer `This command can not be executed on DVR Leaf.`, which was a skipped line until it was read as the answer it is. Its empty tables are listed per command in `EMPTY_ON_PURPOSE` with the reason each one is empty. Still `1 out of 4` in `show dvr members` on every node: the Digital Twin does not distribute DvR state, so nothing here is ever learned from another node. | **Real** |
| `fe-9.4-gns3-dojo-fabric4-fe-01/` … `fe-04/` | Captured live over SSH on 2026-12-26 from **fabric-dojo `fabric4`** (`docker-projects/fabric-dojo`), FEGNS3.9.4.0.0 on a **5520-24T**, privileged mode - a new platform for this library, which until now had only VSP 72xx/74xx and the GNS3 default. Four nodes: a core pair (fe-01/02) and two edges dual-homed to both, four L2 VSNs (VLAN 10/20/30/40 -> I-SID 20010-20040), eight VPCS hosts. The hosts were pinged pairwise before the MAC tables were read, so `show_i-sid_mac-address-entry` carries real **LOCAL and NON-LOCAL rows with DEST-SYSNAME naming the far BEB** (fe-03/fe-04 have six each) rather than the empty table a quiet fabric gives. The only capture of **`show vlacp interface`** anywhere, and VLACP was enabled by hand on the core link 1/1 of fe-01/fe-02 so one row reads `true/true/UP` against 25 disabled ones. First set with `dir`, `show interfaces gigabitEthernet error` and the five `show pluggable-optical-modules` forms. `dir` is the one capture here with **no execution-time banner** - the output starts with the first file, so anything stripping the banner by position eats real entries instead; its body is bare `./name` lines with no size and no date, and the totals are the single trailing `total:/used:/free:` line the parser is for. No MLT, no vIST and **no L3 at all** - no gateway anywhere, so `show_ip_arp` / `show_ip_interface` / `show_ip_route` are empty on purpose. The optics tables are **empty by platform**: the GNS3 Digital Twin has no pluggable hardware, so `basic` / `temperature` / `voltage` give a real header and no rows, and `detail` gives nothing at all. Only `config` is parsed, because it is a global setting block that reads the same with or without hardware; for the other four the header is known and **the row shape is not**, and a row parser written against no row would mis-read the very numbers somebody uses to decide whether a link is dying. A capture from a switch with optics fitted is what unblocks them. fe-01 is in `BUNDLED_CAPTURES`. | **Real** |
| `fe-9.4-gns3-factory/` | `show interfaces gigabitEthernet auto-sense` from the switch-migrator GNS3 lab on 2026-11-28, 9.4.0.0, on a **factory-default** node: auto-sense Enable on every port, STATE `DOWN`. Copied from `switch-migrator/tests/fixtures/voss_94_lab3/factory_*`. The only capture with auto-sense ON, so it is in `BUNDLED_CAPTURES`. | **Real** |
| `fe-9.4-gns3-r2-node-a/` | the same command on the same lab (round 2, 2026-11-28) **after auto-sense was switched off by hand** - Disable / `OFF` on every port. That is how the data centre runs: auto-sense is for ZTP only. Copied from `switch-migrator/tests/fixtures/voss_94_lab3/r2_node-a_*`. | **Real** |
| `fe-9.4-gns3-r1-after-paste/` | `show i-sid` from the switch-migrator GNS3 lab (round 1, 2026-11-28, 9.4.0.0) on the node the generated config had just been pasted onto. Copied from `switch-migrator/tests/fixtures/voss_94_lab3/after_paste_show_i_sid.txt`. The only capture anywhere with an MLT **range** in a binding (`c2200:401-402`, from `c-vid 2200 mlt 401` and `mlt 402`), which this library read as no I-SID at all until 2026-12-01 (see decision 0020's correction). Also the only one with a two-word I-SID name (`Onboarding I-SID`). | **Real** |
| `fe-9.4-gns3-r4-node-a/`, `fe-9.4-gns3-r5-node-a/` | `show i-sid mac-address-entry` (and on r5 `show interfaces gigabitEthernet fdb-entry`, 5 rows) from the switch-migrator GNS3 lab (rounds 4 and 5, 2026-11-29, 9.4.0.0, auto-sense off, fabric built by hand). r4: no fabric yet, empty (`EMPTY_ON_PURPOSE`). r5: one NON-LOCAL row (node-b's onboarding MAC). Copied from `switch-migrator/tests/fixtures/voss_94_lab3/r4_*`, `r5_*`. | **Real** |
| `fe-9.4-gns3-r1-fe-03/` | `show interfaces gigabitEthernet fdb-entry` and `show vlan mac-address-entry` from node fe-03 of the switch-migrator GNS3 lab (round 1, 2026-11-28 14:32:36, 9.4.0.0), **at the same second**. The pair that decided 0026: `fdb-entry` answered '12 out of 16' and the VLAN FDB printed all 18 rows, the six extra being `Port-cpp`. The VLAN FDB capture is also the only one anywhere with a PAGE BREAK inside a table body (a blank line after the thirteenth row), which this library read as a 13-row table with nothing skipped until 2026-12-01. | **Real** |
| `fe-9.4-gns3-r2-node-a/` (second command) | `show interfaces gigabitEthernet fdb-entry` on the same node at the same second as its auto-sense capture: a header and no rows ('0 out of 2 entries') while the VLAN FDB had four, all `Port-cpp`. In `EMPTY_ON_PURPOSE`: an empty Port Fdb is an answer. | **Real** |
| `ers-7.9-work/` | **ERS / BOSS**, a second OS family. Real work captures of production ERS switches, copied from `switch-migrator/tests/fixtures/ers/` where they have been the evidence for that tool's BOSS path since September 2026 (its decision 0006: "BOSS shapes come from switch-migrator's `tests/fixtures/ers/`, from work"). An ERS 5952GTS on 7.6/7.9. **Not one box at one moment:** the folder is an assembled set - the five files were captured from more than one switch over several months (`show mlt` from `old-access-07`, `show sys-info` from a box calling itself `old-acc-01`), which is why its VLAN ids and MLT names do not line up across files. Each file is a real capture; the SET is a composite. | **Real** |
| `junos-doc-derived/` | **Juniper Junos**, a third OS family. Sample output from Juniper's own CLI reference, copied character for character from the `<pre>` blocks of the pages below, **not** captured from a device - the same standing as `doc-derived-9.x` and as `Platform.JUNOS` itself (decision 0031). `show_version.txt`: the "show version (SRX1600, SRX2300, SRX4120, SRX4300 and SRX4700)" sample of `.../junos/cli-reference/topics/ref/command/show-version.html`. `show_interfaces_terse.txt`: the third sample of `.../cli-reference/topics/ref/command/show-interfaces-terse.html`, an SRX chassis cluster (`reth`, `fab`, `aenet` members). `show_lldp_neighbors.txt`: the second plain-table sample of `.../cli-reference/topics/ref/command/show-lldp-neighbors.html` (`fxp0`/`xe-`, no parent interface, numeric Port info). Each file keeps the sample's `user@host>` echo line, so the parsers have to tolerate one. | Shape only, from vendor documentation |
| `junos-doc-derived-ae-parents/` | The FIRST plain-table sample of the same `show lldp neighbors` page: every neighbour behind a parent interface `ae31.0`, with interface-name Port info. Its own folder because it is a second documented sample of one command, and a folder here holds one file per command. It is the only evidence anywhere in this repository for the Parent Interface column carrying a value. | Shape only, from vendor documentation |

## Changes made while copying

- `ers-7.9-work/show_sys-info.txt` was `show_sys_info.txt` in switch-migrator;
  renamed for the file-name rule above (`show sys-info` keeps its hyphen). The
  other four files are byte-identical copies. The two files of that folder this
  repository has no parser for - `show_vlan.txt` and `show_running_config.txt` -
  were **not** copied: `show vlan` has no BOSS parser here, and a BOSS
  `show running-config` prints RADIUS keys and SNMP communities in the clear,
  which is not something to carry into a second repository for no reader.
- The Junos folders hold vendor sample output, so "copying" is the whole of it:
  the `<pre>` block of each page was taken with its spacing untouched, because
  the column offsets ARE the fixture. Nothing was reflowed, completed or
  trimmed, and no sample output was written from memory. The pages redirect to
  `networkingdocs.hpe.com` (HPE owns Juniper as of 2025) and serve the same
  document.

- `prod-vsp7254-voss8.10/show_lldp_neighbor_summary.txt`: the neighbour host names
  were replaced with `core-sw-a`, `core-sw-b`, `dist-sw-02` and `access-sw-1`, padded
  to the same width so every column stays where it was. Nothing else was changed.
- File names now follow the rule above (`show_vlan_i_sid` → `show_vlan_i-sid`).
- `shapes-unverified/show_dvr_interfaces.txt`: copied from
  `switch-migrator/tests/fixtures/voss/`, unchanged. Until 2026-12-03 it was the
  **only** capture anywhere with DvR interface rows in it - every real lab
  capture of `show dvr interfaces` is the single line `There is no DVR
  instance.`, because no GNS3 lab ever had a DvR instance. So `parsers/dvr.py`
  read the empty answer against 19 real captures and its row layout against
  this one unverified file - which spells the gateway column `GW-IPV4`, and a
  real Controller spells it `GW IPv4`. The parser therefore returned no records
  on the first real Controller it ever met (decision 0027). The file is kept:
  that spelling is now one of two the parser accepts, and nothing says which
  firmware prints which, so dropping it would drop the only evidence for it.
- `prod-vsp7400-dvr-controller-9.1/show_dvr_interfaces.txt`: the real header,
  title, execution banner and footer shape of a 9.1 Controller. The rows are
  **not** the switch's. The capture reached us anonymised by replacing digits
  with `**` (`255.**.**.0` for `255.255.255.0`), which shortens values and
  shifts every column to their right, so the row text cannot be used as
  printed; and only 2 of its 61 rows were shown. The header line is
  unmasked and is what the parser is located against, so it is copied
  character for character; the three rows are plausible values padded to that
  header's own column offsets, and `3 out of 3` matches them so the row-count
  oracle (decision 0026) still has something true to check. If a full
  Controller capture ever arrives, replace the rows and keep the header.
- `fe-9.4-gns3-r1-fe-03/` and the Port Fdb of `fe-9.4-gns3-r2-node-a/` were lifted
  out of the lab TRANSCRIPTS (`switch-migrator/tests/fixtures/voss_94_lab3/round1_transcript.md`
  and `round2_transcript.md`) rather than copied from a saved capture file, because
  those two commands were run by hand in the session and never written out on their
  own. The text is the switch's, unedited, from its execution banner to its last
  footer line; the banner timestamps match the saved captures alongside them, which
  is how the moment is confirmed. A transcript of a live session is a real capture -
  it is where it was found that differs, so it is recorded here.

- `fe-9.4-gns3-factory/` and `fe-9.4-gns3-r2-node-a/` hold the two auto-sense
  states. They are kept apart rather than merged into one folder because they are
  two different switch states, and a folder here means "one source, one moment".
  By that rule the round-2 Port Fdb belongs in `fe-9.4-gns3-r2-node-a/` and not in
  a folder of its own: same node, same second (`Sat Nov 28 15:31:03 2026 UTC` in
  both banners).

The lab configs from build 2 on (`fe-9.4-gns3-lab6-*`) are in `tools/lab/`, so those
captures can be traced to the exact config that produced them.

## Adding a capture

1. `python tools/capture.py --host <ip> --source fe-9.4-gns3` (or save netmiko output yourself).
   Several switches in one run: `--host core1=<ip> --host core2=<ip> ...` writes one
   folder per switch, `fe-9.4-gns3-core1/` and so on. `--list` shows the plan first.
2. `pytest --update-golden`
3. Read the new `.json` files. The test only proves the parser is *consistent*;
   a person has to confirm it is *right* once.
4. Add a row to the table above.
