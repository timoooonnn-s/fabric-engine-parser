# 0019 · `show dvr interfaces` and `show interfaces gigabitEthernet auto-sense`

- **Status:** accepted (Claude, 2026-11-30; the user approved moving the parsers here) · **Objection:** none yet
- **Date:** 2026-11-30 · **Proposed by:** Claude

These were the last two commands `switch-migrator` parsed itself and this
library did not. With them, nothing in `switch_migrator/parsers/voss_parsers.py`
reads a Fabric Engine table that `fabric-weft` cannot.

## Decision

Two new parsers, each returning every column rather than the two fields the
one known caller needs — the library is meant to be ready for any Fabric
Engine project, and the consumer takes what it wants:

- **`parsers/dvr.py` · `parse_dvr_interfaces` → `DvrInterface`**
  `address`, `mask`, `l3_isid`, `vrf_id`, `l2_isid`, `vlan_id`, `gateway`,
  `admin_enabled`, `spbmc_enabled`, `igmp_version`.
  A DvR Controller's interface table is the fabric's own statement of **which
  L2 I-SID carries which VLAN**, which is what a migration needs in order to
  say whether a service already exists before creating one.
- **`parsers/interfaces.py` · `parse_port_auto_sense` → `PortAutoSense`**
  `port`, `enabled`, `state`, `data_isid`, `wait_interval_seconds`, `no_nni`.
  **Every port**, not only the ones where auto-sense is on: which ports it is
  OFF on is what a check before pasting a config needs. A port left in
  auto-sense refuses to become an MLT member. `state` is kept as printed —
  an open vocabulary (decision 0004), so a state nobody recognises must not
  read as "nothing happened".

`There is no DVR instance.` is **not** an error and not a skipped line: it is
the normal answer on a Leaf, and most of a fabric is Leaves. Reporting it as a
missing table would make `complete=False` the healthy state of a healthy
switch, and a `complete=False` that mattered would then read as noise.

## Evidence

| what | evidence |
|---|---|
| the empty DvR answer | **19 real captures**, every GNS3 lab node, all `There is no DVR instance.` |
| the DvR row layout | **one shape-only fixture** (`shapes-unverified/show_dvr_interfaces.txt`). No lab ever had a DvR instance, so there is no real capture of the rows anywhere. Its three rows include a VRF interface (`l3_isid=55501`, `vrf_id=5`, `l2_isid=1501050`, `vlan=1050`), which is the case most likely to be transposed when counting whitespace. |
| auto-sense ON | **real**, `fe-9.4-gns3-factory/`: Enable / `DOWN` on every port, a factory-default node. |
| auto-sense OFF | **real**, `fe-9.4-gns3-r2-node-a/`: Disable / `OFF` on every port, after it was switched off by hand — which is how the data centre runs it (auto-sense is for ZTP only). |
| 8.x auto-sense | **none.** Auto-sense is 9.x only and what an 8.x box answers is not captured: `switch-migrator` reads the command with `absent_ok`, so it never had to know. The parser does not claim to know either. |

Both are cut by column with `shapes` (decision 0018) rather than by a row
pattern. The DvR header spreads ADMIN STATE / SPBMC STATE / IGMP VERSION over
two header lines and puts a seven-digit L2ISID beside a four-digit VLAN; the
auto-sense header repeats the word AUTO-SENSE five times across two lines.

## Consequences

- `tests/test_fixtures.py` grew `EMPTY_IN_EVERY_LAB`, scoped to the lab folders
  so `shapes-unverified/show_dvr_interfaces.txt` is still held to the rule that
  a fixture must produce records — that rule is what proves the row layout is
  read at all.
- `fe-9.4-gns3-factory` joined `BUNDLED_CAPTURES`: it is the only capture with
  auto-sense ON, and the bundle must carry a fixture for every command.
- `tests/test_make_bundle.py` now measures that coverage against **what is in
  git**, not against the working tree. The bundle is built from `git ls-files`,
  so a capture added but not yet committed cannot be shipped and is not that
  test's business; once committed, its command has to be covered like any other.
- A real Controller capture of `show dvr interfaces` is still worth having. It
  is the one thing in this decision resting on a shape-only fixture.
