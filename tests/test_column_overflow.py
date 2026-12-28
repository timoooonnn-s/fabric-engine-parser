"""A value wider than its column, table by table (decision 0018).

Every row here is a **reconstruction**, not a capture: decision 0006 keeps those
apart, which is why they live in a unit test and not under `tests/fixtures/`.
They are built the way the switch prints an overflow - the long value pushes the
next value right, and the columns after it snap back to their header offset as
soon as there is room. The one real capture of this shape is 8.x `show i-sid`
(`tests/fixtures/shapes-unverified/show_i-sid.txt`, the 19-character port list),
and that release is parsed by a whitespace regex that was never affected.

Each test states what the old column cut did, because that is the point: these
are not hypotheticals about syntax, they are what a 48-port switch with long
port lists and human-typed port names prints.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fabric_weft import SkippedLine, parse

FIXTURES = Path(__file__).parent / "fixtures"


def _records(command: str, text: str) -> tuple[list[Any], tuple[SkippedLine, ...]]:
    result = parse(command, text)
    return list(result), result.skipped


# --------------------------------------------------------------------------- #
# show i-sid (9.x)
# --------------------------------------------------------------------------- #

ISID_9X = """\
==========================================================================================
                                        Isid Info
==========================================================================================
ISID      ISID              PORT               MLT                ORIGIN                      ISID
ID        TYPE     VLANID   INTERFACES         INTERFACES                                     NAME
------------------------------------------------------------------------------------------
20040     CVLAN    40       c40:1/4,1/5,1/6,1/7,1/8,1/9 -         C  ---  -  ---  -  -  --    ISID-20040
20060     CVLAN    60       -                  20                 C  ---  -  ---  -  -  --    ISID-20060
"""


def test_a_port_list_wider_than_its_column_keeps_every_port() -> None:
    """The old cut split the list, `_split_members` raised on the fragment, and
    the WHOLE I-SID was lost - its name, its origin and every other endpoint -
    over ports it could have placed. An honest loss rather than a wrong record
    (the skipped line said `invalid literal for int(): '1/8'`), but a loss of
    the one service the row was about."""
    records, skipped = _records("show i-sid", ISID_9X)
    assert not skipped
    assert [r.isid for r in records] == [20040, 20060]
    first = records[0]
    assert [(b.port, b.customer_vid) for b in first.port_bindings] == [
        ("1/4", 40),
        ("1/5", 40),
        ("1/6", 40),
        ("1/7", 40),
        ("1/8", 40),
        ("1/9", 40),
    ]
    # and the cells after the overflow are still themselves
    assert first.mlt_bindings == ()
    assert first.origin == "C  ---  -  ---  -  -  --"
    assert first.name == "ISID-20040"


# --------------------------------------------------------------------------- #
# show vlan members
# --------------------------------------------------------------------------- #

# header taken verbatim from tests/fixtures/fe-9.4-gns3-lab6-fe-01; only the
# row is a reconstruction
VLAN_MEMBERS = """\
====================================================================================================
                                   Vlan Port
====================================================================================================
VLAN PORT               ACTIVE             STATIC             NOT_ALLOW
ID   MEMBER             MEMBER             MEMBER             MEMBER
-----------------------------------------------------------------------------------------------------------
100  1/1-1/12,1/14,1/16,1/18 1/1-1/12           -                  -
"""


def test_a_vlan_port_list_wider_than_its_column_is_not_split() -> None:
    """What a fully patched access switch prints. The old cut ended the member
    list mid-range and handed the remainder to ACTIVE MEMBER, so a VLAN came
    back with ports it does not have and members it does."""
    records, skipped = _records("show vlan members", VLAN_MEMBERS)
    assert not skipped
    assert len(records) == 1
    row = records[0]
    assert row.vlan_id == 100
    assert row.ports == (*(f"1/{n}" for n in range(1, 13)), "1/14", "1/16", "1/18")
    assert row.active_ports == tuple(f"1/{n}" for n in range(1, 13))
    assert row.static_ports == ()


# --------------------------------------------------------------------------- #
# show vlan i-sid
# --------------------------------------------------------------------------- #

VLAN_ISID = """\
=================================================================
                          Vlan I-SID
=================================================================
VLAN_ID   I-SID     VLAN NAME            I-SID NAME
-----------------------------------------------------------------
695       2500695   E010035016000_21_production Server-VLAN-695
735       2510735   short                 Server-VLAN-735
"""


def test_a_vlan_name_wider_than_its_column_does_not_eat_the_isid_name() -> None:
    """VLAN NAME is 21 characters wide here. The old cut gave
    `vlan_name='E010035016000_21_prod'` and `isid_name='uction
    Server-VLAN-695'`: both names wrong, nothing skipped, and a record that
    looks perfectly ordinary. Estate VLAN names of this length are normal -
    the production capture has `E010035016000_21`."""
    records, skipped = _records("show vlan i-sid", VLAN_ISID)
    assert not skipped
    assert [(r.vlan_id, r.vlan_name, r.isid_name) for r in records] == [
        (695, "E010035016000_21_production", "Server-VLAN-695"),
        (735, "short", "Server-VLAN-735"),
    ]


# --------------------------------------------------------------------------- #
# show lldp neighbor summary - and decision 0012's one-left shift
# --------------------------------------------------------------------------- #

LLDP_SUMMARY = """\
==============================================================================================
                                     LLDP Neighbor Summary
==============================================================================================
LOCAL          IP/IPv6                                  CHASSIS            REMOTE
PORT    PROT   ADDR                                     ID                 PORT    SYSNAME                    SYSDESCR
----------------------------------------------------------------------------------------------
1/1     LLDP   10.99.0.12                               0c:e7:42:7f:00:00  1/1     dc1-row04-rack11-leaf-02-mgmt 5520-24T-FabricEngine (9.4.0.0)
"""


def test_a_long_neighbour_name_does_not_take_the_sysdescr_with_it() -> None:
    """SYSNAME is 27 characters wide; a 29-character host name pushes the
    SysDescr right. The old cut truncated the name and started the SysDescr
    two characters in, so the switch model came back as '20-24T-FabricEngine'
    - and this is the table that says which neighbour is on which port."""
    records, skipped = _records("show lldp neighbor summary", LLDP_SUMMARY)
    assert not skipped
    neighbour = records[0]
    assert neighbour.system_name == "dc1-row04-rack11-leaf-02-mgmt"
    assert neighbour.system_description == "5520-24T-FabricEngine (9.4.0.0)"


def test_a_free_text_cell_still_honours_the_one_character_left_shift() -> None:
    """Decision 0012 and 0018 have to agree about the boundary, and at first
    they did not: the overflow rule measured the next column from its HEADER
    offset, while 9.4 prints SYSDESCR one position left of it. Every row of
    every 9.4 capture came back as `system_name='fe-02                     5'`
    with the SysDescr a character short - 18 golden files said so.
    """
    text = (FIXTURES / "fe-9.4-gns3-lab6-fe-01" / "show_lldp_neighbor_summary.txt").read_text()
    records, skipped = _records("show lldp neighbor summary", text)
    assert not skipped
    assert {r.system_name for r in records} == {"fe-02", "fe-03", "fe-04"}
    assert {r.system_description for r in records} == {"5520-24T-FabricEngine (9.4.0.0)"}


# --------------------------------------------------------------------------- #
# show interfaces gigabitEthernet name
# --------------------------------------------------------------------------- #

# header taken verbatim from tests/fixtures/fe-9.4-gns3-fe-01; only the rows
# are a reconstruction
PORT_NAMES = """\
==============================================================================================================
                                                  Port Name
==============================================================================================================
PORT                                                        OPERATE  OPERATE  OPERATE
NUM      NAME                           DESCRIPTION         STATUS   DUPLEX   SPEED    VLAN
--------------------------------------------------------------------------------------------------------------
1/1      srv-esx-01-nic1-vmotion-trunk-ab 1000BaseTX        up       full     1000     Access
1/2      short                          1000BaseTX          up       full     1000     Access
"""


def test_a_port_name_someone_typed_too_long_keeps_the_columns_after_it() -> None:
    """`NAME` is free text a human writes, so it is the cell most likely to
    outgrow its column - and every cell after it carries a decision: whether
    the port is up, how fast, tagged or access."""
    records, skipped = _records("show interfaces gigabitethernet name", PORT_NAMES)
    assert not skipped
    first, second = records
    assert first.name == "srv-esx-01-nic1-vmotion-trunk-ab"
    assert first.description == "1000BaseTX"
    assert first.oper_up is True
    assert first.speed_mbps == 1000
    assert first.vlan_mode == "Access"
    assert second.name == "short"
    assert second.speed_mbps == 1000


# --------------------------------------------------------------------------- #
# show i-sid mac-address-entry - the table the migration night is verified on
# --------------------------------------------------------------------------- #

# header taken verbatim from tests/fixtures/fe-9.4-gns3-r5-node-a; only the row
# is a reconstruction. DEST-SYSNAME is 19 characters wide here.
ISID_FDB = """\
============================================================================================================================================
                                                              I-SID Fdb Table
============================================================================================================================================
I-SID     STATUS     MAC-ADDRESS        INTERFACE        TYPE       DEST-MAC           BVLAN DEST-SYSNAME       AREA-ROLE  AREA-NAME
--------------------------------------------------------------------------------------------------------------------------------------------
15999999  learned    0c:22:ce:9d:01:00  Port-1/1         NON-LOCAL  0c:22:ce:9d:00:84  4051  dc1-row04-rack11-leaf-02 HOME   area-one
"""


def test_a_long_dest_sysname_does_not_swallow_the_area_role() -> None:
    """This is the table `--verify-migration --mac-baseline` reads at 03:00 to
    decide whether a re-patched link came back. A host name longer than its
    column pushed AREA-ROLE right; the old cut truncated the name and read the
    remainder as the role, so a decision was made on a wrong record with
    nothing skipped."""
    records, skipped = _records("show i-sid mac-address-entry", ISID_FDB)
    assert not skipped
    entry = records[0]
    assert entry.isid == 15999999
    assert entry.interface == "Port-1/1"
    assert entry.port == "1/1"
    assert entry.dest_sysname == "dc1-row04-rack11-leaf-02"
    assert entry.area_role == "HOME"
    assert entry.area_name == "area-one"
    assert entry.bvlan == 4051


# --------------------------------------------------------------------------- #
# show dvr interfaces: the answer on a switch that has no DvR instance
# --------------------------------------------------------------------------- #

NO_DVR = """\
************************************************************************************
\t\tCommand Execution Time: Sun Nov 22 11:56:22 2026 UTC
************************************************************************************
There is no DVR instance.
"""


def test_no_dvr_instance_is_not_an_error_and_not_a_skipped_line() -> None:
    """Every DvR command on a Leaf answers this, and a Leaf is most of the
    fabric. Letting `output.table` report it as a missing table would make
    `complete=False` the normal state of a healthy switch, and then a
    `complete=False` that matters would be read as background noise.

    The 19 lab captures pin the same thing through their golden files; this
    states the reason.
    """
    result = parse("show dvr interfaces", NO_DVR)
    assert list(result) == []
    assert result.complete
    assert result.skipped == ()


def test_a_real_controller_prints_gw_ipv4_as_two_words() -> None:
    """The failure this parser shipped with, for as long as its only fixture
    with rows was a reconstruction that spelled the column `GW-IPV4`.

    A 9.1 Controller prints `GW IPv4`. `Columns.locate` matches on word
    boundaries, so the hyphenated label did not find it, the table was skipped,
    and the parser returned NO records for a Controller holding 61 interfaces -
    the fabric's own VLAN <-> I-SID statement, gone, behind one skipped line.
    """
    text = (FIXTURES / "prod-vsp7400-dvr-controller-9.1" / "show_dvr_interfaces.txt").read_text()
    assert "GW IPv4" in text, "the fixture's point is the two-word spelling"
    result = parse("show dvr interfaces", text)
    rows = list(result)
    assert result.complete
    assert result.skipped == ()
    assert [(row.l2_isid, row.vlan_id) for row in rows] == [
        (2700040, 300),
        (2700041, 200),
        (2512240, 2240),
    ]
    # the gateway is whole: anchoring the column on `IPV4` instead of `GW`
    # would return '20.7.1' here and raise nothing (see test_tables.py)
    assert [row.gateway for row in rows] == ["10.20.7.1", "10.20.8.1", "10.21.112.1"]


# --------------------------------------------------------------------------- #
# show interfaces gigabitEthernet auto-sense: the page break
# --------------------------------------------------------------------------- #


def test_auto_sense_rows_survive_the_page_break_after_every_twelfth() -> None:
    """The real 9.4 output puts a blank line after every twelfth row. A blank
    line normally ends a table body, so without `gaps=True` the parser stopped
    at port 1/12 and dropped 1/13-1/26 with `complete=True` - and the golden
    file written at that moment pinned the loss as correct.

    Caught by comparing the new parser against the whitespace parser it
    replaces, on the same capture: 26 ports against 12. Which is why a
    consumer is never migrated on the new parser's word alone.
    """
    text = (
        FIXTURES / "fe-9.4-gns3-factory" / "show_interfaces_gigabitethernet_auto-sense.txt"
    ).read_text()
    result = parse("show interfaces gigabitethernet auto-sense", text)
    records = list(result)
    assert result.complete
    assert [r.port for r in records] == [f"1/{n}" for n in range(1, 27)]
    # the rows after both page breaks are real rows, not header leftovers
    assert {r.state for r in records} == {"DOWN"}
    assert all(r.enabled for r in records)
    assert {r.wait_interval_seconds for r in records} == {35}


# --------------------------------------------------------------------------- #
# show isis spbm i-sid all (9.x)
# --------------------------------------------------------------------------- #
# Header and rows copied from switch-migrator's
# tests/fixtures/voss_94_lab3/fe-02_show_isis_spbm_i_sid_all.txt, which is a
# real 9.4 capture - of a lab whose core switch has a 33-character name, and
# therefore the only capture in either repository where HOST_NAME overflows its
# column. Nothing in THIS repository's corpus can show it: 561 golden rows
# carry a host name and the longest is 21 characters.
SPBM_ISID_9X = """\
                                                                              SPBM ISID INFO
==============================================================================================================
ISID      SOURCE NAME    VLAN   SYSID                TYPE         HOST_NAME                      ISID NAME                        AREA       AREA NAME
--------------------------------------------------------------------------------------------------------------
15999999  0.00.12        4051   0c8b.dbdf.0084       config       fe-02                          Onboarding I-SID                 HOME
15999999  0.00.11        4051   0cf1.32f1.0084       discover     gx-11-s72-p1-core-distribution-01 Onboarding I-SID                 HOME
"""


def test_a_host_name_longer_than_its_column_keeps_its_end() -> None:
    """HOST_NAME is which node ADVERTISES the I-SID, and switch names are long.

    Cut at the next column's start it lost its end -
    'gx-11-s72-p1-core-distribution-01' came back as
    'gx-11-s72-p1-core-distribution-' - and a truncated name matches no switch
    in a fabric comparison, so the service looks like it is advertised by
    nobody. This table was not in decision 0018's opted-in list; it is now.
    """
    records, skipped = _records("show isis spbm i-sid all", SPBM_ISID_9X)

    assert skipped == ()
    assert [r.host_name for r in records] == [
        "fe-02",
        "gx-11-s72-p1-core-distribution-01",
    ]
    # and the columns after it are still their own
    assert [r.isid_name for r in records] == ["Onboarding I-SID"] * 2
    assert [r.area for r in records] == ["HOME"] * 2
    assert [r.origin for r in records] == ["config", "discover"]
