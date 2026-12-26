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
from fabric_weft.parsers.dvr import DvrMember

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
