"""`show dvr routes`: the SUBNET routes a node advertises to its domain.

Not the same question as `show dvr database`, which is what the node holds. A
subnet missing here is a subnet the Leaves will not learn, however healthy the
interface looks - which is the check this table exists for.
"""

from __future__ import annotations

from pathlib import Path

from fabric_weft import parse
from fabric_weft.parsers.dvr import DvrRoute

FIXTURES = Path(__file__).parent / "fixtures"
CONTROLLER = FIXTURES / "fe-9.4-gns3-dojo-dvr4-fe-01-controller"

# The real 9.4 header over two rows the lab has never printed: both captures
# hold one ordinary route each, so TYPE is '-' in every golden there is and the
# legend's two letters have no fixture at all. Also a VRF, where VRFID and
# L3VSN ISID are different numbers rather than both 0, and a default route,
# whose mask reads as a prefix length of 0 and not as a missing mask.
TYPED = """\
==================================================================================================================================
                                                            DVR Routes
==================================================================================================================================
                                     NEXT                                     L3VSN         L2VSN
DEST            MASK                 HOP                              VRFID    ISID          ISID        TYPE      COST
----------------------------------------------------------------------------------------------------------------------------------
10.20.30.0      255.255.255.0        dc1-ctrl-01                      3        10203         20203       E         7
0.0.0.0         0.0.0.0              dc1-ctrl-02                      0        0             20001       R         40

2 out of 9 Total Num of DVR Routes displayed
----------------------------------------------------------------------------------------------------------------------------------
TYPE Legend:  E=Ecmp Route, R=Redistributed Route
"""


def _records(text: str) -> tuple[DvrRoute, ...]:
    result = parse("show dvr routes", text)
    assert result.complete, result.skipped
    records = result.records
    assert all(isinstance(r, DvrRoute) for r in records)
    return records


def _real() -> tuple[DvrRoute, ...]:
    return _records((CONTROLLER / "show_dvr_routes.txt").read_text(encoding="utf-8"))


def test_the_real_capture_reads_its_one_route() -> None:
    (route,) = _real()
    assert route.destination == "10.10.40.0"
    assert route.mask == "255.255.255.0"
    assert route.prefix_length == 24
    assert route.next_hop == "fe-01"
    assert route.l2_isid == 20040
    assert route.cost == 1


def test_an_ordinary_route_has_no_type_and_is_neither_kind() -> None:
    """The switch prints '-', which is an absence and not a type named '-'."""
    (route,) = _real()
    assert route.route_type is None
    assert not route.is_ecmp
    assert not route.is_redistributed


def test_the_legends_two_letters_are_read_as_what_they_mean() -> None:
    ecmp, redistributed = _records(TYPED)
    assert ecmp.route_type == "E"
    assert ecmp.is_ecmp
    assert not ecmp.is_redistributed
    assert redistributed.route_type == "R"
    assert redistributed.is_redistributed
    assert not redistributed.is_ecmp


def test_the_legend_under_the_table_is_not_read_as_a_row() -> None:
    """`TYPE Legend:  E=Ecmp Route, ...` sits below the closing rule and is not
    a route. A row built from it would carry a destination of 'TYPE'."""
    assert [r.destination for r in _records(TYPED)] == ["10.20.30.0", "0.0.0.0"]


def test_the_vrf_and_its_l3_isid_are_not_the_same_column() -> None:
    """Both captures print 0 for each, so no golden can tell them apart."""
    ecmp, _ = _records(TYPED)
    assert ecmp.vrf_id == 3
    assert ecmp.l3_isid == 10203
    assert ecmp.l2_isid == 20203


def test_a_default_route_has_a_prefix_length_of_zero() -> None:
    """0, not None: the mask is there and it is contiguous. A caller sorting by
    prefix length has to be able to see a default route as the shortest match
    rather than as a route with no mask."""
    _, default = _records(TYPED)
    assert default.mask == "0.0.0.0"
    assert default.prefix_length == 0


def test_the_footer_says_how_many_the_node_has_and_how_many_it_showed() -> None:
    (route,) = _real()
    assert route.shown == 1
    assert route.declared_total == 1
    assert [(r.shown, r.declared_total) for r in _records(TYPED)] == [(2, 9), (2, 9)]


def test_a_switch_with_no_instance_is_an_answer_and_not_a_skip() -> None:
    result = parse("show dvr routes", "There is no DVR instance.\n")
    assert result.records == ()
    assert result.skipped == ()
    assert result.complete
