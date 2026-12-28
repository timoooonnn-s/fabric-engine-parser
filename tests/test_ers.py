"""The ERS / BOSS parsers, against the real work captures and their edges.

The captures themselves are checked against golden JSON by
`test_fixtures.py`; what is here is the behaviour those five files happen to
pin and the behaviour they do not. Every snippet below is taken from
`tests/fixtures/ers-7.9-work/` or built out of its own lines - nothing invents
a shape no capture has shown (decision 0006).
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest

from fabric_weft import (
    ParseError,
    parse_ers_interfaces,
    parse_ers_ist,
    parse_ers_lldp_neighbors,
    parse_ers_mlts,
    parse_ers_sys_info,
)
from fabric_weft.parsers.ers import ers_port, ers_ports

CAPTURES = Path(__file__).parent / "fixtures" / "ers-7.9-work"
# a production two-unit stack on BOSS 7.9.4, where several tables are spelled
# differently from the 7.6.9 box above
STACK = Path(__file__).parent / "fixtures" / "ers-7.9.4-5952-stack-prod"


def capture(name: str) -> str:
    return (CAPTURES / f"{name}.txt").read_text()


def stack(name: str) -> str:
    return (STACK / f"{name}.txt").read_text()


# ---------------------------------------------------------------- port lists


@pytest.mark.parametrize(
    ("printed", "expected"),
    [
        ("49-50", ("49", "50")),
        ("1-3,7", ("1", "2", "3", "7")),
        ("7", ("7",)),
        ("1/1-1/3", ("1/1", "1/2", "1/3")),
        ("1/1-3", ("1/1", "1/2", "1/3")),
        ("2/7", ("2/7",)),
        ("NONE", ()),
        ("", ()),
        ("-", ()),
    ],
)
def test_a_boss_port_list_expands(printed: str, expected: tuple[str, ...]) -> None:
    assert ers_ports(printed) == expected


def test_a_range_across_stack_units_is_refused_rather_than_guessed() -> None:
    """How many ports unit 1 has is nowhere in the output, so expanding
    '1/24-2/4' would invent members - the same rule as `values.ports`."""
    with pytest.raises(ValueError, match="crosses stack units"):
        ers_ports("1/24-2/4")


def test_a_descending_range_is_refused() -> None:
    with pytest.raises(ValueError, match="not a BOSS port range"):
        ers_ports("50-49")


def test_a_slot_port_form_is_not_a_boss_port() -> None:
    assert ers_port("49") == "49"
    with pytest.raises(ValueError, match="not a BOSS port"):
        ers_port("Port49")


# ------------------------------------------------------------- show sys-info


def test_sys_info_splits_the_sysdescr_into_model_and_versions() -> None:
    (info,) = parse_ers_sys_info(capture("show_sys-info"), strict=True).records
    assert info.sys_name == "old-acc-01"
    assert info.model == "Ethernet Routing Switch 5952GTS"
    assert (info.hardware_version, info.firmware_version) == ("02", "6.6.5.6")
    assert info.release == "v7.6.9.012"
    assert info.uptime == timedelta(days=48, hours=3, minutes=17, seconds=41)
    assert info.resets == 7


def test_sys_info_reads_an_empty_contact_as_no_contact() -> None:
    """BOSS prints `sysContact:` with nothing after it, which is not a value."""
    (info,) = parse_ers_sys_info(capture("show_sys-info"), strict=True).records
    assert info.contact is None
    assert info.location is None


def test_sys_info_of_something_that_is_not_an_ers_is_skipped_not_guessed() -> None:
    result = parse_ers_sys_info("Hostname: srx-01\nModel: srx1600\n")
    assert not result.records
    assert [skipped.reason for skipped in result.skipped] == [
        "no sysDescr, sysName or sysUpTime field"
    ]


def test_a_field_whose_capital_differs_is_still_found() -> None:
    """Releases disagree on the capital (`SysName` / `sysName`), and a parser
    that missed one would return a device with no name at all."""
    text = "          SysDescr: Ethernet Routing Switch 5952GTS HW:02 SW:v7.6.9.012\n         SysName: acc-9\n"
    (info,) = parse_ers_sys_info(text, strict=True).records
    assert (info.sys_name, info.release) == ("acc-9", "v7.6.9.012")


# ----------------------------------------------------------- show interfaces


def test_interfaces_keeps_the_columns_apart_on_a_port_that_is_down() -> None:
    """'2  Enable  Down  Down  Enabled  Enabled' has two values under eight
    headers. Splitting on whitespace would read LinkTrap's 'Enabled' as the
    negotiation and put the speed where the duplex is."""
    records = parse_ers_interfaces(capture("show_interfaces"), strict=True).records
    down = next(port for port in records if port.port == "2")
    assert (down.admin_up, down.oper_up, down.link_up) == (True, False, False)
    assert down.link_trap is True
    assert down.negotiation == "Enabled"
    assert (down.speed_mbps, down.duplex, down.flow_control) == (None, None, None)


def test_interfaces_reads_the_trunk_column_as_the_mlt_a_port_is_in() -> None:
    records = parse_ers_interfaces(capture("show_interfaces"), strict=True).records
    assert {port.port: port.trunk_id for port in records} == {
        "1": None,
        "2": None,
        "3": None,
        "49": 1,
        "50": 1,
    }


def test_interfaces_reads_speed_in_megabits() -> None:
    records = parse_ers_interfaces(capture("show_interfaces"), strict=True).records
    assert {port.speed_mbps for port in records if port.speed_mbps} == {1000, 10000}


def test_an_interfaces_table_that_is_not_there_is_reported() -> None:
    """A truncated read is a reported gap, never an empty port list: a switch
    whose ports all vanished would otherwise look like a switch with no ports."""
    result = parse_ers_interfaces("Fetching the port table, please wait...\n")
    assert not result.records
    assert "no table with the columns" in result.skipped[0].reason


# ------------------------------------------------------------------ show mlt


def test_mlt_reads_a_name_with_a_space_in_it() -> None:
    """'UPLINK MLT' is one name in two words. The members column is three
    columns to its right and the row has to be cut, not split."""
    records = parse_ers_mlts(capture("show_mlt"), strict=True).records
    first = next(mlt for mlt in records if mlt.mlt_id == 1)
    assert first.name == "UPLINK MLT"
    assert first.members == ("49", "50")


def test_mlt_returns_every_mlt_the_switch_has_members_or_not() -> None:
    """A disabled MLT and one with no members are configuration a map draws.
    Dropping them here would make that decision for every caller."""
    records = parse_ers_mlts(capture("show_mlt"), strict=True).records
    assert [(mlt.mlt_id, mlt.members, mlt.enabled) for mlt in records] == [
        (1, ("49", "50"), True),
        (2, (), True),
        (3, (), False),
        (6, ("47", "48"), True),
    ]


def test_mlt_keeps_the_type_word_as_printed() -> None:
    records = parse_ers_mlts(capture("show_mlt"), strict=True).records
    assert {mlt.trunk_type for mlt in records} == {"Trunk", "Normal"}


# -------------------------------------------------------- show lldp neighbor


def test_lldp_reads_one_record_per_block() -> None:
    records = parse_ers_lldp_neighbors(capture("show_lldp_neighbor"), strict=True).records
    assert [(n.local_port, n.system_name) for n in records] == [
        ("49", "dvr-01"),
        ("50", "dvr-02"),
    ]


def test_lldp_drops_the_subtype_and_normalises_a_mac() -> None:
    """'ChassisId: MAC address    b0:ad:aa:41:b4:df' is a subtype and a value."""
    first, _ = parse_ers_lldp_neighbors(capture("show_lldp_neighbor"), strict=True).records
    assert first.chassis_id == "b0:ad:aa:41:b4:df"
    assert first.port_id == "b0:ad:aa:41:b4:2e"


def test_lldp_keeps_a_port_id_that_is_not_a_mac_as_printed() -> None:
    text = (
        "-------------------------------------------------------------------------------\n"
        "Port: 7        Index: 1        Time: 1 days, 00:00:01\n"
        "        ChassisId: MAC address    b0:ad:aa:41:b4:df\n"
        "        PortId:    Locally assigned    ge-0/0/8\n"
        "        SysName:   srx-01\n"
    )
    (neighbour,) = parse_ers_lldp_neighbors(text, strict=True).records
    assert neighbour.port_id == "ge-0/0/8"


def test_lldp_ignores_the_capability_legend_under_the_last_block() -> None:
    """The legend is three lines of prose with semicolons in it. In strict mode
    an unrecognised line raises, so this is what keeps the real capture green."""
    assert parse_ers_lldp_neighbors(capture("show_lldp_neighbor"), strict=True).complete


def test_lldp_reports_a_field_it_does_not_know() -> None:
    text = (
        "Port: 7        Index: 1\n"
        "        ChassisId: MAC address    b0:ad:aa:41:b4:df\n"
        "        SomethingNew: 42\n"
    )
    with pytest.raises(ParseError, match="not a neighbour field"):
        parse_ers_lldp_neighbors(text, strict=True)


def test_lldp_skips_the_banner_above_the_first_block() -> None:
    """7.9.4 centres a title inside the command's banner:

        -------------------------------------------
                       LLDP neighbor
        -------------------------------------------
        Port: 1/48  Index: 3  ...

    which was reported as content outside a block, and in strict mode that lost
    every neighbour of the switch. `block` is never set back to None once one
    opens, so anything reaching that branch can only be banner.
    """
    result = parse_ers_lldp_neighbors(stack("show_lldp_neighbor"), strict=True)
    assert result.complete
    assert [n.local_port for n in result.records] == ["1/48", "1/47", "1/52", "2/52"]


def test_lldp_reads_a_port_description_and_rejoins_a_wrapped_sysdescr() -> None:
    """Two more things 7.9.4 does that the 7.6.9 capture does not.

    `PortDesc` is a field this parser did not know, so it raised on it - which
    is the parser working as designed, and the reason it is a field now.
    switch-migrator's anonymiser masks the value whole (its D49), because on a
    managed CPE it is a service record naming a third party; the mask keeps the
    length, so what is pinned here is the shape, not the words.

    `SysDescr:` prints EMPTY and its value follows on the lines below, hard
    wrapped at 132 characters - mid-token: `Copyright (c) 199` / `6-2017`. The
    rejoin takes no separator, so that reads 1996-2017 again.
    """
    by_port = {
        n.local_port: n
        for n in parse_ers_lldp_neighbors(stack("show_lldp_neighbor"), strict=True).records
    }

    cpe = by_port["1/48"]
    assert cpe.port_description is not None
    assert set(cpe.port_description) == {"x", " "}  # masked, spacing kept
    assert cpe.system_description is not None
    assert "Copyright (c) 1996-2017" in cpe.system_description
    assert "199 6-2017" not in cpe.system_description

    # the VOSS neighbour on the uplink writes its own model there
    assert by_port["1/52"].system_description is not None


# ------------------------------------------------------------------ show ist


def test_ist_reads_the_peer_and_the_vlan() -> None:
    (ist,) = parse_ers_ist(capture("show_ist"), strict=True).records
    assert (ist.enabled, ist.vlan_id, ist.peer_ip, ist.session_up) == (
        True,
        4000,
        "192.168.255.1",
        True,
    )


def test_a_switch_with_no_ist_gives_no_record_and_no_problem() -> None:
    """Most ERS switches in an estate are not in an SMLT pair. That is an
    answer, not a gap - so it must not look like one."""
    result = parse_ers_ist("", strict=True)
    assert not result.records
    assert result.complete
