"""`show dvr database`: everything a DvR node holds - subnets, host routes, both areas.

Two things this table has that the others do not, and both are in here:

* a MISALIGNED 9.4 header. `SPB` and `PREFIX` on the upper line sit over the two
  cost values, while the lower line's `COST COST   AGE` is ten characters right
  of all three, so the age begins under the second `COST`. Read at the header
  offsets, every row of both captures was skipped with "invalid literal for
  int(): 'day(s),'".
* `cpp` in OUTGOING INTERFACE: the route ends on the switch itself, not on a
  port. Reporting it as the access port names a port no switch has.
"""

from __future__ import annotations

from pathlib import Path

from fabric_weft import parse
from fabric_weft.parsers.dvr import DvrDatabaseEntry

FIXTURES = Path(__file__).parent / "fixtures"
CONTROLLER = FIXTURES / "fe-9.4-gns3-dojo-dvr4-fe-01-controller"

# A real 9.4 header over rows no capture has: the lab's three rows print the
# same number for SPB COST and PREFIX COST and the same 0 for VRFID and L3VSN
# ISID, so the goldens alone cannot tell either pair apart - swapping them
# changes nothing. Also a REMOTE area with a name, which the dvr4 domain, whose
# two Controllers have paired with nobody, has never shown.
TWO_AREAS = """\
================================================================================================================================================================
                                                                          DVR DATABASE
================================================================================================================================================================
                                NEXT                                  L3VSN     L2VSN     OUTGOING   SPB  PREFIX
DEST            MASK            HOP                            VRFID  ISID      ISID      INTERFACE            COST COST   AGE        AREA       AREA-NAME
----------------------------------------------------------------------------------------------------------------------------------------------------------------
10.20.30.40     255.255.255.255 dc1-leaf-07                    3      10203     20203     1/12       4    9      2 day(s), 03:14:15   HOME
10.99.0.0       255.255.0.0     dc2-ctrl-01                    0      0         20099     cpp        25   1      0 day(s), 00:00:08   2          dc2-south

Home:   1 out of 1 Total Num of DVR Database entries displayed
Remote: 1 out of 4 Total Num of DVR Database entries displayed
----------------------------------------------------------------------------------------------------------------------------------------------------------------
"""


def _real() -> tuple[DvrDatabaseEntry, ...]:
    text = (CONTROLLER / "show_dvr_database.txt").read_text(encoding="utf-8")
    result = parse("show dvr database", text)
    assert result.complete, result.skipped
    records = result.records
    assert all(isinstance(r, DvrDatabaseEntry) for r in records)
    return records


def _made() -> tuple[DvrDatabaseEntry, ...]:
    result = parse("show dvr database", TWO_AREAS)
    assert result.complete, result.skipped
    records = result.records
    assert all(isinstance(r, DvrDatabaseEntry) for r in records)
    return records


def test_the_real_capture_reads_every_row() -> None:
    records = _real()
    assert len(records) == 3
    assert [r.destination for r in records] == ["10.10.40.0", "10.10.40.1", "10.10.40.252"]
    assert {r.next_hop for r in records} == {"fe-01"}
    assert {r.l2_isid for r in records} == {20040}


def test_the_age_is_read_whole_and_not_cut_at_its_header() -> None:
    """The misaligned header, which is the only reason this parser needed a
    shaped column with no anchor. Anchored on the word `AGE`, the cut began
    inside `day(s),` and the two costs swallowed the first half of the age."""
    assert [r.age for r in _real()] == [
        "0 day(s), 00:02:24",
        "0 day(s), 00:01:43",
        "0 day(s), 00:02:24",
    ]
    assert [r.age for r in _made()] == ["2 day(s), 03:14:15", "0 day(s), 00:00:08"]


def test_the_two_costs_are_not_the_same_column() -> None:
    """Both captures print 1 for each, so no golden can tell them apart."""
    made = _made()
    assert [r.spb_cost for r in made] == [4, 25]
    assert [r.prefix_cost for r in made] == [9, 1]


def test_the_vrf_and_its_l3_isid_are_not_the_same_column() -> None:
    """Both captures print 0 for each - the GRT - so no golden can tell them
    apart either. A route in a VRF has a VRF id and an L3 VSN I-SID, and they
    are different numbers."""
    first = _made()[0]
    assert first.vrf_id == 3
    assert first.l3_isid == 10203
    assert first.l2_isid == 20203


def test_a_route_that_ends_on_the_switch_is_not_on_a_port() -> None:
    """`cpp` is the control-plane port. Each Controller prints its subnet and
    its own address there and exactly one host on a real port, so a tool
    reading the column as a port would name three ports for every one real."""
    records = _real()
    assert [r.outgoing_interface for r in records] == ["cpp", "1/4", "cpp"]
    assert [r.on_a_port for r in records] == [False, True, False]


def test_a_host_route_is_told_from_a_subnet_by_its_mask() -> None:
    records = _real()
    assert [r.prefix_length for r in records] == [24, 32, 32]
    assert [r.is_host_route for r in records] == [False, True, True]
    assert [r.prefix_length for r in _made()] == [32, 16]


def test_the_remote_area_is_kept_apart_from_home() -> None:
    home, remote = _made()
    assert home.is_home
    assert home.area_name is None
    assert not remote.is_home
    assert remote.area == "2"
    assert remote.area_name == "dc2-south"


def test_both_footer_totals_are_on_every_row() -> None:
    """`Remote: 0 out of 0` is why they are read: a node that has paired with
    nobody holds only what it learned itself, and an address missing from its
    database says nothing about the domain. Both dvr4 Controllers say exactly
    that."""
    for record in _real():
        assert record.home_total == 3
        assert record.remote_total == 0
    for record in _made():
        assert record.home_total == 1
        assert record.remote_total == 4


def test_a_switch_with_no_instance_is_an_answer_and_not_a_skip() -> None:
    result = parse("show dvr database", "There is no DVR instance.\n")
    assert result.records == ()
    assert result.skipped == ()
    assert result.complete


def test_output_with_no_table_is_a_skip() -> None:
    """Neither an answer nor an error: nothing was established, and saying so is
    not the same as saying the node holds no routes."""
    result = parse("show dvr database", "                DVR DATABASE\nnothing of the sort\n")
    assert result.records == ()
    assert not result.complete
    assert result.skipped
