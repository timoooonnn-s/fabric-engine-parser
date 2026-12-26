from __future__ import annotations

from datetime import datetime

import pytest

from fabric_weft import values


@pytest.mark.parametrize(
    ("cell", "expected"),
    [
        ("1/1-1/3,1/10", ("1/1", "1/2", "1/3", "1/10")),
        ("1/17/1-1/17/3", ("1/17/1", "1/17/2", "1/17/3")),
        ("1/1,", ("1/1",)),
        ("NONE", ()),
        ("-", ()),
        ("", ()),
    ],
)
def test_ports_expands_lists(cell: str, expected: tuple[str, ...]) -> None:
    assert values.ports(cell) == expected


@pytest.mark.parametrize("cell", ["1/47-2/2", "1/5-1/1", "1/1-1/2/1", "49", "1/x"])
def test_ports_rejects_what_it_cannot_expand(cell: str) -> None:
    with pytest.raises(ValueError, match="port"):
        values.ports(cell)


def test_a_channelized_range_inside_one_parent_port_needs_no_guess() -> None:
    """Both ends name the same parent, so both channel numbers are printed.
    Nothing is being guessed, and neither caller has to ask for it."""
    for guess in (False, True):
        assert values.ports("1/17/1-1/17/4", guess_channels=guess) == (
            "1/17/1",
            "1/17/2",
            "1/17/3",
            "1/17/4",
        )


def test_a_range_across_parent_ports_is_refused_unless_the_caller_asks() -> None:
    """'1/17/1-1/18/4' does not say how many channels port 17 has. Answering it
    takes a guess, and whether a guess is allowed depends on what the list is
    for - MLT members or VLAN membership (decision 0020)."""
    with pytest.raises(ValueError, match="crosses parent ports"):
        values.ports("1/17/1-1/18/4")
    assert values.ports("1/17/1-1/18/4", guess_channels=True) == (
        "1/17/1",
        "1/17/2",
        "1/17/3",
        "1/17/4",
        "1/18/1",
        "1/18/2",
        "1/18/3",
        "1/18/4",
    )


def test_a_guessed_range_that_contradicts_itself_is_still_refused() -> None:
    """'1/17/3-1/18/2' would mean two channels per port and a start at the
    third: asking for the guess does not make this one answerable."""
    with pytest.raises(ValueError, match="port range"):
        values.ports("1/17/3-1/18/2", guess_channels=True)


@pytest.mark.parametrize("cell", ["B0:AD:AA:41:B4:01", "b0ad.aa41.b401", "b0-ad-aa-41-b4-01"])
def test_mac_normalises(cell: str) -> None:
    assert values.mac(cell) == "b0:ad:aa:41:b4:01"


def test_mac_rejects_garbage() -> None:
    with pytest.raises(ValueError, match="not a MAC"):
        values.mac("b0:ad:aa")


@pytest.mark.parametrize(("cell", "expected"), [("true", True), ("Enable", True), ("down", False)])
def test_flag(cell: str, expected: bool) -> None:
    assert values.flag(cell) is expected


def test_flag_rejects_unknown_words() -> None:
    with pytest.raises(ValueError, match="true/false"):
        values.flag("testing")


@pytest.mark.parametrize("cell", ["-", "--", "N/A", "none", "  "])
def test_optional_placeholders_become_none(cell: str) -> None:
    assert values.optional(cell) is None


@pytest.mark.parametrize("cell", ["", "   ", "-", "--", " -- "])
def test_free_text_is_none_only_when_the_column_is_blank(cell: str) -> None:
    assert values.free_text(cell) is None


@pytest.mark.parametrize("cell", ["NONE", "none", "N/A", "No name", "n/a  "])
def test_free_text_keeps_words_a_column_of_names_may_hold(cell: str) -> None:
    """The words `optional` reads as an absence are legitimate names (0023).

    An I-SID called NONE is a configured I-SID, not an I-SID without a name,
    and the caller cannot tell the one from the other once the name is gone.
    """
    assert values.free_text(cell) == cell.strip()


def test_timestamp() -> None:
    assert values.timestamp("03/08/26 08:13:38") == datetime(2026, 3, 8, 8, 13, 38)
    assert values.timestamp("--") is None


def test_system_id_and_nickname_are_validated() -> None:
    assert values.system_id(" 0c91.dc31.0084 ") == "0c91.dc31.0084"
    assert values.nickname("0.00.12") == "0.00.12"
    assert values.nickname("") is None  # a node without a nickname
    with pytest.raises(ValueError, match="system ID"):
        values.system_id("0c:91:dc:31:00:84")
    with pytest.raises(ValueError, match="nickname"):
        values.nickname("0.0.12")


@pytest.mark.parametrize(
    ("interface", "expected"),
    [
        ("Port1/1", "1/1"),
        ("Port-1/2", "1/2"),
        ("1/3", "1/3"),
        ("Port-cpp", None),
        ("cpp", None),
        ("Mlt2", None),
    ],
)
def test_port_of_reads_every_port_interface_form(interface: str, expected: str | None) -> None:
    assert values.port_of(interface) == expected


def test_optional_as_converts_unless_placeholder() -> None:
    assert values.optional_as(values.mac, "0C:91:DC:31:00:84") == "0c:91:dc:31:00:84"
    assert values.optional_as(values.mac, "N/A") is None
    assert values.optional_as(int, "") is None


# --------------------------------------------------------------------------- #
# id_list: flat numeric id spaces (MLT, VLAN, I-SID), where a range needs no
# guess - unlike a channelized port range (decision 0020).
# --------------------------------------------------------------------------- #


def test_id_list_expands_a_range_and_keeps_the_printed_order() -> None:
    assert values.id_list("401") == (401,)
    assert values.id_list("401-402,405") == (401, 402, 405)
    assert values.id_list("405,401-402") == (405, 401, 402)
    assert values.id_list("401 402") == (401, 402)


def test_id_list_reads_every_placeholder_as_nothing() -> None:
    for empty in ("", "-", "--", "NONE", "none", "N/A", "- -"):
        assert values.id_list(empty) == ()


def test_id_list_refuses_rather_than_inventing_ids() -> None:
    """A cell cut in the wrong place must be reported, not turned into ids
    nobody configured (0005)."""
    with pytest.raises(ValueError, match="counts down"):
        values.id_list("402-401")
    with pytest.raises(ValueError, match="too wide"):
        values.id_list("1-99999")
    with pytest.raises(ValueError, match="not a numeric id"):
        values.id_list("1/7")
    with pytest.raises(ValueError, match="not a numeric id"):
        values.id_list("c2200:401")
