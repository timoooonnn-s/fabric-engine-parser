"""`show dvr backbone-entries`: host entries learned over the SPB backbone.

This is the table that answers "which switch has that host" on a DvR estate
without asking every node, because each row names the Controller that
advertised it. `show dvr host-entries` on one node answers only for that node's
own ports (see `DvrHostEntry.owned_here`); this one names the owner.

Which is also why the footers are read. Both dvr4 Controllers print
`Remote: 0 out of 0`: the backbone has told them nothing, so an address missing
from their tables says nothing at all about whether the address exists.
"""

from __future__ import annotations

from pathlib import Path

from fabric_weft import parse
from fabric_weft.parsers.dvr import DvrBackboneEntry

FIXTURES = Path(__file__).parent / "fixtures"
CONTROLLER = FIXTURES / "fe-9.4-gns3-dojo-dvr4-fe-01-controller"

# The real 9.4 header over a row the lab cannot produce: in both captures
# ADV-CONTROLLER and NEXT HOP hold the same name in every row, L3VSN ISID is 0
# and AREA is HOME with no name - four columns no golden can tell apart. Here
# the advertising Controller is in another area and the entry arrives via a
# BCB, so each of them holds something different.
RELAYED = """\
======================================================================================================================================================
                                                                 DVR Backbone-Entries
======================================================================================================================================================
                HOST                L3VSN      L2VSN      DOMAIN
IP-ADDRESS      MAC-ADDRESS         ISID       ISID       ID      ADV-CONTROLLER                NEXT HOP                       AREA       AREA-NAME
------------------------------------------------------------------------------------------------------------------------------------------------------
10.20.30.41     00:50:79:66:68:aa   10203      20203      4       dc2-ctrl-01                   dc1-bcb-01                     2          dc2-south

Home:   0 out of 0 Total Num of DVR Backbone Routes displayed
Remote: 1 out of 6 Total Num of DVR Backbone Routes displayed
------------------------------------------------------------------------------------------------------------------------------------------------------
"""


def _records(text: str) -> tuple[DvrBackboneEntry, ...]:
    result = parse("show dvr backbone-entries", text)
    assert result.complete, result.skipped
    records = result.records
    assert all(isinstance(r, DvrBackboneEntry) for r in records)
    return records


def _real() -> tuple[DvrBackboneEntry, ...]:
    return _records((CONTROLLER / "show_dvr_backbone-entries.txt").read_text(encoding="utf-8"))


def test_the_real_capture_reads_both_rows() -> None:
    records = _real()
    assert [r.address for r in records] == ["10.10.40.1", "10.10.40.252"]
    assert [r.mac_address for r in records] == ["00:50:79:66:68:06", "0c:29:e9:2f:01:01"]
    assert {r.l2_isid for r in records} == {20040}
    assert {r.domain_id for r in records} == {1}


def test_the_advertising_controller_is_the_answer_to_where_the_host_is() -> None:
    records = _real()
    assert [r.adv_controller for r in records] == ["fe-01", "fe-01"]
    assert all(r.advertised_by_itself for r in records)


def test_a_relayed_entry_names_the_controller_and_not_the_next_hop() -> None:
    """The one that matters, and the one no capture has: the host belongs to
    dc2-ctrl-01 and the entry arrives via dc1-bcb-01. A tool reading NEXT HOP as
    the owner would send someone to a backbone node that has no host on it."""
    (entry,) = _records(RELAYED)
    assert entry.adv_controller == "dc2-ctrl-01"
    assert entry.next_hop == "dc1-bcb-01"
    assert not entry.advertised_by_itself


def test_the_two_isids_and_the_domain_are_their_own_columns() -> None:
    """In both captures L3VSN ISID is 0 and DOMAIN ID is 1, so swapping L3VSN
    with anything 0 changes no golden."""
    (entry,) = _records(RELAYED)
    assert entry.l3_isid == 10203
    assert entry.l2_isid == 20203
    assert entry.domain_id == 4


def test_a_remote_area_is_kept_apart_from_home() -> None:
    assert all(r.is_home for r in _real())
    assert all(r.area_name is None for r in _real())
    (entry,) = _records(RELAYED)
    assert not entry.is_home
    assert entry.area == "2"
    assert entry.area_name == "dc2-south"


def test_both_footer_totals_are_on_every_row() -> None:
    for record in _real():
        assert record.home_total == 2
        assert record.remote_total == 0
    (entry,) = _records(RELAYED)
    assert entry.home_total == 0
    assert entry.remote_total == 6


def test_a_switch_with_no_instance_is_an_answer_and_not_a_skip() -> None:
    result = parse("show dvr backbone-entries", "There is no DVR instance.\n")
    assert result.records == ()
    assert result.skipped == ()
    assert result.complete
