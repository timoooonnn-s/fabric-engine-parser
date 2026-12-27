"""`show dvr members`, from the two real Controllers of the fabric-dojo lab.

The reason this parser exists is `declared_total`. A node lists only the members
it has resolved, so each of these two Controllers names ONLY ITSELF - and both
print `1 out of 2`. Anything that searches a DvR estate has to ask every member,
and the row count of a single node's answer is not the membership. If that
distinction is ever lost, a search of half an estate reports "not found" and
sounds certain.
"""

from __future__ import annotations

import pathlib

from fabric_weft import parse
from fabric_weft.parsers.dvr import DvrBackboneMember, DvrMember

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
CONTROLLERS = ("fe-01", "fe-02")


def members(who: str) -> list[DvrMember]:
    text = (
        FIXTURES / f"fe-9.4-gns3-dojo-dvr4-{who}-controller" / "show_dvr_members.txt"
    ).read_text()
    result = parse("show dvr members", text)
    assert not result.skipped, [(s.line, s.reason) for s in result.skipped]
    return list(result.records)


def test_each_controller_names_only_itself_but_declares_the_whole_domain() -> None:
    for who in CONTROLLERS:
        rows = members(who)
        assert [m.system_name for m in rows] == [who], f"{who} named someone else"
        assert rows[0].declared_total == 2, (
            f"{who} must report the domain's own count of 2, not its own row count"
        )


def test_the_row_count_is_not_the_membership() -> None:
    # The whole point: one node's answer looks like a one-member domain.
    for who in CONTROLLERS:
        rows = members(who)
        assert len(rows) < (rows[0].declared_total or 0)


def test_the_role_is_read_and_classified() -> None:
    for who in CONTROLLERS:
        row = members(who)[0]
        assert row.role == "Controller"
        assert row.is_controller
        assert not row.is_leaf


def test_the_nickname_and_nodal_mac_come_through() -> None:
    first, second = members("fe-01")[0], members("fe-02")[0]
    assert (first.nick_name, second.nick_name) == ("0.00.11", "0.00.12")
    assert first.nodal_mac == "0c:29:e9:2f:00:84"
    assert second.nodal_mac == "0c:52:cd:10:00:84"
    assert first.nodal_mac != second.nodal_mac


def test_a_dash_cost_is_not_read_as_a_number() -> None:
    # The lab prints `-` for SPB Cost; a 0 there would read as "no cost".
    assert members("fe-01")[0].spb_cost is None


def test_no_dvr_instance_is_an_answer_and_not_an_error() -> None:
    result = parse("show dvr members", "\nThere is no DVR instance.\n")
    assert list(result.records) == []
    assert not result.skipped


# --- show dvr backbone-members ----------------------------------------------

# The backbone's own view, split by area. Both captures print one Home member,
# no Remote ones, and `Domain Id 1` - so `domain_id`, `home_resolved` and
# `home_total` all read 1 in every golden row, and `remote_resolved` and
# `remote_total` both read 0. Four pairs of fields the captures cannot tell
# apart. This block has a different number in each, plus the two things the lab
# has never had: a Leaf, and a member in a remote area.
TWO_AREAS = """\
============================================================================================================================================
                                                               DVR BB Members
============================================================================================================================================
System Name                              Nick-Name        Nodal MAC                 Role            Domain Id       Area       Area-Name
--------------------------------------------------------------------------------------------------------------------------------------------
fe-01                                    0.00.11          0c:29:e9:2f:00:84         Controller      1               HOME
fe-07                                    0.00.17          0c:29:e9:2f:00:07         Leaf            1               HOME
dc2-ctrl-1                               0.00.21          0c:52:cd:10:00:84         Controller      4               REMOTE     dc2-south

Home:   2 out of 3 Total Num of DVR Backbone Members displayed
Remote: 1 out of 5 Total Num of DVR Backbone Members displayed
--------------------------------------------------------------------------------------------------------------------------------------------
"""


def backbone(text: str) -> dict[str, DvrBackboneMember]:
    result = parse("show dvr backbone-members", text)
    assert not result.skipped, result.skipped
    return {r.system_name: r for r in result.records}


def test_the_real_captures_read_one_home_controller_each() -> None:
    for name in CONTROLLERS:
        capture = FIXTURES / f"fe-9.4-gns3-dojo-dvr4-{name}-controller"
        members = backbone((capture / "show_dvr_backbone-members.txt").read_text(encoding="utf-8"))
        assert list(members) == [name]
        record = members[name]
        assert record.is_controller
        assert record.is_home
        assert record.domain_id == 1
        assert (record.home_resolved, record.home_total) == (1, 1)
        assert (record.remote_resolved, record.remote_total) == (0, 0)


def test_the_four_counts_are_four_different_numbers() -> None:
    """Home and Remote are counted separately, and neither is the row count.

    A node that has resolved 2 of its own area's 3 members and 1 of 5 elsewhere
    has printed three rows. Anything deciding "have I asked the whole backbone?"
    has to read the footers and not `len(records)`, exactly as with
    `declared_total` above.
    """
    members = backbone(TWO_AREAS)
    assert len(members) == 3
    for record in members.values():
        assert (record.home_resolved, record.home_total) == (2, 3)
        assert (record.remote_resolved, record.remote_total) == (1, 5)


def test_home_and_remote_rows_are_told_apart() -> None:
    members = backbone(TWO_AREAS)
    assert members["fe-01"].is_home
    assert members["fe-07"].is_home
    assert not members["dc2-ctrl-1"].is_home
    assert members["dc2-ctrl-1"].area == "REMOTE"
    assert members["dc2-ctrl-1"].area_name == "dc2-south"
    # HOME rows print nothing in the Area-Name column.
    assert members["fe-01"].area_name is None


def test_a_remote_domain_keeps_its_own_domain_id() -> None:
    """Two nodes printing the same `domain_id` from different areas are two
    domains, not one, so the id is read per row and never from the footer."""
    members = backbone(TWO_AREAS)
    assert members["fe-01"].domain_id == 1
    assert members["fe-07"].domain_id == 1
    assert members["dc2-ctrl-1"].domain_id == 4


def test_the_role_column_separates_a_leaf_from_a_controller() -> None:
    """No capture of this command has ever held a Leaf row."""
    members = backbone(TWO_AREAS)
    assert members["fe-07"].is_leaf
    assert not members["fe-07"].is_controller
    assert members["fe-01"].is_controller
    assert not members["fe-01"].is_leaf


def test_each_row_keeps_its_own_nickname_and_nodal_mac() -> None:
    members = backbone(TWO_AREAS)
    assert members["fe-01"].nick_name == "0.00.11"
    assert members["fe-01"].nodal_mac == "0c:29:e9:2f:00:84"
    assert members["dc2-ctrl-1"].nick_name == "0.00.21"
    assert members["dc2-ctrl-1"].nodal_mac == "0c:52:cd:10:00:84"


def test_a_switch_with_no_instance_answers_with_nothing() -> None:
    result = parse("show dvr backbone-members", "There is no DVR instance.\n")
    assert result.records == ()
    assert result.skipped == ()
    assert result.complete
