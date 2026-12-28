"""`show dvr interfaces`, and the two shapes a DvR Leaf prints.

A Controller and a Leaf answer the DvR commands with DIFFERENT output, and both
differences were found by capturing a Leaf rather than by reading the manual:

  * `show dvr interfaces` on a Leaf has NO `Admin State` column. A Leaf holds no
    routing interfaces - `dvr-leaf-mode` removes every platform VLAN - so there
    is nothing to administer. The Controller header carries two `State` words
    (Admin State, SPBMC State) and the Leaf's carries one, so locating a second
    `STATE` raised `column 'STATE' not found in header` and the whole table
    became a skipped line. On every Leaf in every domain.

  * `show dvr backbone-members` and `show dvr backbone-entries` are REFUSED on a
    Leaf: `This command can not be executed on DVR Leaf.` That is an answer, and
    the library reads it as one - no records, nothing skipped - exactly like
    `There is no DVR instance.` Left as a skipped line it would be one skip per
    Leaf per sweep, reported as output that could not be read.

Both matter more than they look. A caller cannot tell a skip from a fact, so a
Leaf that answers clearly must not be recorded as a node that failed to answer.
"""

from __future__ import annotations

import pathlib

import pytest

from fabric_weft import parse
from fabric_weft.parsers.dvr import DvrInterface

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
LEAF = FIXTURES / "fe-9.4-gns3-dojo-dvr4-complete-fe-03-leaf"
CONTROLLER = FIXTURES / "fe-9.4-gns3-dojo-dvr4-complete-fe-01-controller"
GATEWAYS_OFF = FIXTURES / "fe-9.4-gns3-dojo-dvr4-gateways-off-fe-02-controller"

# A Leaf's header, verbatim: nine columns where a Controller prints ten.
LEAF_HEADER = """
========================================================================================================================
                                                     DVR Interfaces
========================================================================================================================
                                                                                        SPBMC      IGMP
Interface       Mask           L3ISID     VRFID    L2ISID     VLAN     GW IPv4          State      Version
------------------------------------------------------------------------------------------------------------------------

0 out of 0 Total Num of DVR Interfaces displayed
------------------------------------------------------------------------------------------------------------------------
"""

# The same header with a row under it. No real Leaf can produce this - a Leaf
# cannot hold a routing interface - but the parser must not silently shift its
# columns by one if a release ever prints the narrow header with rows.
LEAF_HEADER_WITH_A_ROW = LEAF_HEADER.replace(
    "\n0 out of 0 Total Num of DVR Interfaces displayed",
    "10.10.60.252    255.255.255.0  0          0        20060      60       "
    "10.10.60.254     disable    2\n"
    "\n1 out of 1 Total Num of DVR Interfaces displayed",
)


def interfaces(text: str) -> list[DvrInterface]:
    result = parse("show dvr interfaces", text)
    assert not result.skipped, [(s.line, s.reason) for s in result.skipped]
    return list(result.records)


def test_a_leaf_table_reads_as_empty_rather_than_unreadable() -> None:
    rows = interfaces((LEAF / "show_dvr_interfaces.txt").read_text())
    assert rows == []


def test_the_narrow_header_does_not_raise() -> None:
    """The bug itself: `column 'STATE' not found in header`, on the real Leaf."""
    assert interfaces(LEAF_HEADER) == []


def test_a_row_under_the_narrow_header_keeps_every_other_column() -> None:
    (row,) = interfaces(LEAF_HEADER_WITH_A_ROW)
    assert (row.address, row.l2_isid, row.vlan_id) == ("10.10.60.252", 20060, 60)
    assert row.gateway == "10.10.60.254"
    assert row.igmp_version == 2
    # The one column that is NOT there. None, not False: False would report an
    # interface as administratively disabled on a switch that never said so,
    # and `nh health` reads exactly this field to decide what to expect.
    assert row.admin_enabled is None
    assert row.spbmc_enabled is False


def test_a_controller_still_reads_both_state_columns() -> None:
    rows = interfaces((CONTROLLER / "show_dvr_interfaces.txt").read_text())
    assert len(rows) == 5
    assert all(row.admin_enabled is True for row in rows)
    assert all(row.spbmc_enabled is False for row in rows)


def test_the_vrf_columns_are_not_interchangeable() -> None:
    """VRFID and L3VSN ISID are both 0 in every GRT row, in every other capture.

    Four of these five rows have 0 in both, and the fifth is a DvR interface in
    VRF `blue` with an L3 VSN. Swap the two columns in the parser and this is
    the only row in the repository that notices.
    """
    rows = interfaces((CONTROLLER / "show_dvr_interfaces.txt").read_text())
    (in_a_vrf,) = [row for row in rows if row.vrf_id]
    assert (in_a_vrf.vrf_id, in_a_vrf.l3_isid) == (5, 30050)
    assert in_a_vrf.l2_isid == 20050, "the L2 VSN is a third, separate I-SID"


@pytest.mark.parametrize(
    "command",
    ["show dvr backbone-members", "show dvr backbone-entries"],
)
def test_a_command_a_leaf_refuses_is_an_answer_not_a_skip(command: str) -> None:
    text = (LEAF / f"{command.replace(' ', '_')}.txt").read_text()
    assert "can not be executed on DVR Leaf" in text, "the fixture lost the refusal line"
    result = parse(command, text)
    assert result.records == ()
    assert result.skipped == (), [(s.line, s.reason) for s in result.skipped]
    assert result.complete is True


def test_the_refusal_is_recognised_whichever_way_it_is_spelled() -> None:
    """9.4 prints `can not`. `cannot` is accepted in case a release closes it up."""
    for spelling in ("can not", "cannot"):
        result = parse(
            "show dvr backbone-members",
            f"This command {spelling} be executed on DVR Leaf.\n",
        )
        assert result.records == ()
        assert result.skipped == ()


def test_a_disabled_interface_prints_na_for_the_states_it_has_none_of() -> None:
    """`no dvr enable` on every VLAN: Admin State disable, the rest `N/A`.

    The only capture with `N/A` in those two columns. `N/A` is not a state and
    must not read as one - False would say SPBM multicast is switched off and 0
    would be an IGMP version that does not exist.
    """
    rows = interfaces((GATEWAYS_OFF / "show_dvr_interfaces.txt").read_text())
    assert len(rows) == 4
    for row in rows:
        assert row.admin_enabled is False
        assert row.spbmc_enabled is None
        assert row.igmp_version is None


def test_the_interfaces_are_still_listed_while_nothing_is_advertised() -> None:
    """The state behind `nh health`'s `dvr interfaces advertising`.

    Measured on 2026-12-28: with DvR disabled on every VLAN the node still
    reports Role Controller and Operational State Up, still LISTS all four
    interfaces, and advertises nothing. The two tables do diverge - it just
    takes the gateways being switched off, not a port going down.
    """
    listed = interfaces((GATEWAYS_OFF / "show_dvr_interfaces.txt").read_text())
    routes = parse("show dvr routes", (GATEWAYS_OFF / "show_dvr_routes.txt").read_text())
    summary = parse("show dvr", (GATEWAYS_OFF / "show_dvr.txt").read_text())
    assert len(listed) == 4
    assert routes.records == ()
    assert not routes.skipped, "an empty table is an answer, not a skip"
    (node,) = summary.records
    assert node.is_controller
    assert node.up is True
