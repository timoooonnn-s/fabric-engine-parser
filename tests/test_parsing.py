"""Behaviour shared by all parsers: command matching, cleanup, errors, lenient vs strict."""

from __future__ import annotations

from pathlib import Path

import pytest

from fabric_weft import (
    DeviceError,
    ParseError,
    ParseResult,
    PortState,
    UnknownCommandError,
    find_parser,
    parse,
    parse_lacp_aggregators,
    parse_lacp_ports,
    parse_mlt_isids,
    parse_mlts,
    parse_port_fdb,
    parse_port_interfaces,
    parse_port_isids,
    parse_port_names,
    parse_port_vlans,
    parse_vlans,
    supported_commands,
    values,
)

FIXTURES = Path(__file__).parent / "fixtures"


VLAN_BASIC = """\
VLAN                                MSTP
ID    NAME             TYPE         INST_ID PROTOCOLID   SUBNETADDR      SUBNETMASK      VRFID ORIGIN
------------------------------------------------------------------------------------------------------------
1     Default          byPort       0       none         N/A             N/A             0     CONFIG
2     Two words name   byPort       0       none         N/A             N/A             0     CONFIG
this line is broken
"""


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("show mlt", parse_mlts),
        ("sh mlt", parse_mlts),
        ("SHOW VLAN BASIC", parse_vlans),
        ("sh int gig name 1/1-1/4", parse_port_names),
        ("show interfaces gigabitethernet 1/1,1/3-1/4", parse_port_interfaces),
        ("show interfaces gigabitethernet vlan 1/1-1/4", parse_port_vlans),
        ("sh int gig i-sid 1/3", parse_port_isids),
    ],
)
def test_find_parser_accepts_abbreviations_and_arguments(typed: str, expected: object) -> None:
    assert find_parser(typed) is expected


@pytest.mark.parametrize(
    "typed",
    [
        "show interfaces gigabitethernet statistics 1/1",
    ],
)
def test_subcommand_is_not_taken_for_a_port_argument(typed: str) -> None:
    # the bare command accepts port lists only, so 'statistics' is a command still to write
    with pytest.raises(UnknownCommandError):
        find_parser(typed)


#: Sub-commands that exist on the switch and have no parser here. Every one of
#: them used to resolve to its parent and be read as the parent's table - a
#: result that parses, validates and lies. Taken from `show <family> ?` on
#: FEGNS3.9.4.0.0, 2026-12-26. See decision 0039.
UNPARSED_SUBCOMMANDS = [
    # `show isis spbm ?` - ten sub-commands, no value token
    "show isis spbm ip-unicast-fib",
    "show isis spbm multicast-fib",
    "show isis spbm ipv6-unicast-fib",
    "show isis spbm ip-multicast-route",
    "show isis spbm multicast",
    "show isis spbm unicast-tree",
    "show isis spbm static-isid-ipmc-route",
    # `show isis ?`
    "show isis statistics",
    "show isis int-timers",
    "show isis area",
    # `show i-sid ?` - these are sub-commands, not I-SID numbers
    "show i-sid elan",
    "show i-sid elan-transparent",
    "show i-sid name",
    # `show mlt ?` - these are sub-commands, not MLT ids
    "show mlt error",
    "show mlt stats",
    "show mlt name",
    # `show lldp neighbor ?`
    "show lldp neighbor detail",
    "show lldp neighbor med",
    "show lldp neighbor dot3",
    "show lldp neighbor vendor-specific",
]


@pytest.mark.parametrize("typed", UNPARSED_SUBCOMMANDS)
def test_an_unparsed_subcommand_raises_rather_than_reading_its_parents_table(typed: str) -> None:
    """The defect 0011 was written for, found again in five more families.

    `show isis spbm ip-unicast-fib` resolved to `parse_spbm_instances` and read
    the FIB as the SPBM instance table. A caller got records, not an error, so
    nothing anywhere would have revealed it. These must raise until somebody
    writes the parser.
    """
    with pytest.raises(UnknownCommandError):
        find_parser(typed)


@pytest.mark.parametrize(
    ("typed", "expected_command"),
    [
        # The bare commands still resolve ...
        ("show isis", "show isis"),
        ("show isis spbm", "show isis spbm"),
        ("show i-sid", "show i-sid"),
        ("show mlt", "show mlt"),
        ("show lldp neighbor", "show lldp neighbor"),
        # ... their real arguments still resolve ...
        ("show i-sid 20010", "show i-sid"),
        ("show mlt 1", "show mlt"),
        # ... abbreviation still works ...
        ("sh isis spbm", "show isis spbm"),
        # ... and the sub-commands that DO have parsers are unaffected.
        ("show isis spbm unicast-fib", "show isis spbm unicast-fib"),
        ("show isis spbm nick-name", "show isis spbm nick-name"),
        ("show i-sid mac-address-entry", "show i-sid mac-address-entry"),
        ("show mlt i-sid", "show mlt i-sid"),
        ("show lldp neighbor summary", "show lldp neighbor summary"),
    ],
)
def test_narrowing_the_arguments_did_not_break_what_already_resolved(
    typed: str, expected_command: str
) -> None:
    """The fix must not cost a legitimate spelling.

    `show i-sid <id>` and `show mlt <id>` take a real numeric argument, so those
    two keep accepting one - only a sub-command NAME is refused. The other three
    families offer sub-commands and nothing else, so they accept no argument.
    """
    assert find_parser(typed) is find_parser(expected_command)


def test_find_parser_prefers_the_longest_command() -> None:
    assert find_parser("show interfaces gigabitethernet name") is parse_port_names


@pytest.mark.parametrize("typed", ["show nothing", "show vlan", ""])
def test_find_parser_rejects_unknown_commands(typed: str) -> None:
    with pytest.raises(UnknownCommandError):
        find_parser(typed)


def test_supported_commands_lists_every_spelling() -> None:
    assert "show mlt" in supported_commands()
    assert "show interfaces gigabitethernet interface" in supported_commands()


def test_lenient_parse_keeps_good_rows_and_reports_the_bad_one() -> None:
    result = parse("show vlan basic", VLAN_BASIC)
    assert [vlan.name for vlan in result] == ["Default", "Two words name"]
    assert not result.complete
    assert [skipped.line for skipped in result.skipped] == ["this line is broken"]


def test_strict_parse_raises_on_the_bad_row() -> None:
    with pytest.raises(ParseError, match="this line is broken"):
        parse("show vlan basic", VLAN_BASIC, strict=True)


def test_missing_table_is_reported() -> None:
    result = parse("show mlt", "nothing useful here")
    assert result.records == ()
    assert "no table" in result.skipped[0].reason


@pytest.mark.parametrize(
    "text",
    [
        "                     ^\n% Invalid input detected at '^' marker.\n",
        "\r\n% Permission denied\r\n",
    ],
)
def test_device_errors_raise(text: str) -> None:
    with pytest.raises(DeviceError) as error:
        parse("show lldp neighbor summary", text)
    assert error.value.command == "show lldp neighbor summary"


def test_netmiko_noise_is_ignored() -> None:
    """CRLF line ends, ANSI colour codes and tabs do not change the result."""
    clean = (FIXTURES / "prod-vsp7254-voss8.10" / "show_vlan_basic.txt").read_text()
    noisy = "\x1b[0m" + clean.replace("\n", "\r\n").replace("1     Default", "1\tDefault")
    assert parse("show vlan basic", noisy, strict=True) == parse("show vlan basic", clean)


def test_result_iterates_and_converts_to_dicts() -> None:
    result = parse("show vlan basic", VLAN_BASIC)
    assert len(result) == 2
    assert result.as_dicts()[0]["vlan_id"] == 1


LLDP_9X = """\
Port: 1/1       Index    : 1
                SysName  : fe-02
           IPv6 Address  : 0:0:0:0:0:0:0:0
Port: 1/2       Index    : 2
                SysName  : fe-03
------------------------------------------------------------------------------------------
Total Neighbors : 3
"""


def test_lldp_neighbor_count_is_checked_against_the_total() -> None:
    result = parse("show lldp neighbor", LLDP_9X)
    assert [neighbor.system_name for neighbor in result] == ["fe-02", "fe-03"]
    assert result.records[0].age is None  # 9.x prints no Time
    assert result.skipped[0].reason == "2 neighbour blocks read, the switch counts 3"


MAC_TABLE = """\
VLAN            MAC                                   SMLT
ID   STATUS     ADDRESS            INTERFACE          REMOTE   TUNNEL
-------------------------------------------------------------------------------------------------------
4051 self       0c:91:dc:31:00:84  Port-1/1           false    -
4051 self       09:00:2b:00:00:05  Port-cpp           false    -
4051 self       09:00:2b:00:00:05  Port-cpp           maybe    -
"""


def test_mac_table_maps_front_ports_and_reports_unknown_words() -> None:
    result = parse("sh vlan mac", MAC_TABLE)
    first, cpu = result.records
    assert (first.port, first.mac, first.tunnel) == ("1/1", "0c:91:dc:31:00:84", None)
    assert (cpu.interface, cpu.port) == ("Port-cpp", None)
    assert result.skipped[0].reason == "not a true/false value: 'maybe'"


def test_missing_column_label_is_reported_not_raised() -> None:
    text = (
        "NUM      NAME     DESCRIPTION  DUPLEX   SPEED\n"
        + "-" * 50
        + "\n1/1               1000BaseTX   full     1000\n"
    )
    result = parse("show interfaces gigabitethernet name", text)
    assert not result.records
    assert result.skipped[0].reason.startswith("column 'STATUS' not found")
    with pytest.raises(ParseError):
        parse_port_names(text, strict=True)


PORT_VLANS = """\
PORT             DISCARD DISCARD   DEFAULT VLAN         PORT     UNTAG    DYNAMIC UNTAG  FA/
NUM      TAGGING TAGFRAM UNTAGFRAM VLANID  IDS          TYPE     DEFVLAN  VLANS   VLANS  Flex UNI
-----------------------------------------------------------------------------------------------------------
1/1      enable  false   true      1       1,10,20,30,40,50,60,70 normal   enable   P       1      disable
1/2      disable false   false     0       0            normal   disable  P              enable
"""


def test_port_vlans_read_an_overflowing_list_and_vlan_0_as_none() -> None:
    # 9.4 lets a long VLAN IDS list run into the next columns instead of wrapping it
    trunk, unused = parse_port_vlans(PORT_VLANS, strict=True)
    assert trunk.vlan_ids == (1, 10, 20, 30, 40, 50, 60, 70)
    assert (trunk.port_type, trunk.untag_default_vlan) == ("normal", True)
    assert (trunk.default_vlan_id, trunk.untagged_vlan_ids) == (1, (1,))
    assert (unused.default_vlan_id, unused.vlan_ids, unused.flex_uni) == (None, (), True)


VRFS = """\
VRF                  VRF  VLAN   ARP                                NBRv6                       UNICAST  SD-WAN LOCAL  VRF
NAME                 ID   COUNT  COUNT  RIP    OSPF   BGP    PIM    COUNT  RIPng  OSPFv3 PIM6   ACTIVE   BREAKOUT      ORIGIN    SEGMENTED
--------------------------------------------------------------------------------------------------------------------------------------------
GlobalRouter         0    5      0      TRUE   TRUE   TRUE   TRUE   0      TRUE   TRUE   TRUE   TRUE     FALSE         DYNAMIC   FALSE
CUSTOMER-VERY-LONG-NAME 3 12     4      FALSE  TRUE   FALSE  FALSE  0      FALSE  FALSE  FALSE  TRUE     FALSE         CONFIG    TRUE
"""


def test_vrf_name_wider_than_its_column_does_not_shift_values() -> None:
    _, customer = parse("sh ip vrf", VRFS, strict=True)
    assert (customer.name, customer.vrf_id, customer.vlan_count) == (
        "CUSTOMER-VERY-LONG-NAME",
        3,
        12,
    )
    assert (customer.ospf, customer.origin, customer.segmented) == (True, "CONFIG", True)


def _lacp(partner_oper_rows: str, port: str = "1/1") -> str:
    participant_header = (
        "INDEX    SYS   SYS               KEY   PORT    PORT  STATE\n         PRIO  ID                              PRIO\n"
        + "-" * 60
        + "\n"
    )

    def titled(title: str, header: str, rows: str) -> str:
        return f"{'=' * 60}\n   {title}\n{'=' * 60}\n{header}{rows}\n"

    return (
        titled(
            "Actor Admin",
            participant_header,
            f"{port:<8} 32768 0c:04:d2:70:00:00 1216  0xc0    32768 act long indi\n",
        )
        + titled(
            "Actor Oper",
            "INDEX KEY   SELECTED ATTACHED AGGR  STATE\n" + "-" * 60 + "\n",
            f"{port:<8} 1216  0        0        false act long indi\n",
        )
        + titled(
            "Partner Admin",
            participant_header,
            f"{port:<8} 0     00:00:00:00:00:00 0     0x0     0     pas long indi\n",
        )
        + titled("Partner Operational", participant_header, partner_oper_rows)
        + titled(
            "LACP Extension",
            "INDEX    ADMIN   OPER    FAST   SLOW   AGGRWAIT TIMEOUT\n" + "-" * 60 + "\n",
            f"{port:<8} true    true    1000   30000  2000     3       1000   30000  2000     3\n",
        )
    )


def test_lacp_tables_with_the_same_header_are_told_apart_by_title() -> None:
    partner = "1/1      32768 0c:91:dc:31:00:00 7     0xc1    32768 act long aggr sync\n"
    (port,) = parse("show lacp interface", _lacp(partner), strict=True)
    assert port.partner_admin.system_id == "00:00:00:00:00:00"
    assert port.partner_oper.system_id == "0c:91:dc:31:00:00"
    assert port.partner_oper.state == ("act", "long", "aggr", "sync")
    assert (port.actor_admin.port_number, port.lacp_enabled_oper) == (192, True)


def test_lacp_port_missing_from_one_table_is_reported() -> None:
    result = parse("show lacp interface", _lacp(""))
    assert not result.records
    assert result.skipped[0].reason == "port 1/1 is missing from one of the LACP tables"


UNKNOWN_VRF = """\
************************************************************************************
\t\tCommand Execution Time: Sun Nov 22 12:53:48 2026 UTC
************************************************************************************
Error: The VRF Name entered does not correspond to any VRF
"""


def test_error_line_after_the_banner_is_a_device_error() -> None:
    # lab2 fe-01, `show ip route vrf blue` on a switch without VRF blue
    with pytest.raises(DeviceError, match="does not correspond to any VRF"):
        parse("show ip route vrf blue", UNKNOWN_VRF)


ISIDS_9X = """\
ISID      ISID              PORT               MLT                ORIGIN                      ISID
ID        TYPE     VLANID   INTERFACES         INTERFACES                                     NAME
----------------------------------------------------------------------------------------------------------------------------------
30100     ELAN     N/A      c100:1/8           -                  C  ---  -  ---  -  -  --    ISID-30100
                            u:1/7              -
16777001  ELAN     N/A      -                  -                  C  ---  -  ---  -  -  --    FAN-ISID
"""


def test_isid_binding_on_its_own_line_joins_the_row_above() -> None:
    # lab3 fe-01: 9.4 prints each further binding of an I-SID on a line of its own
    elan, fan = parse("show i-sid", ISIDS_9X, strict=True)
    assert [(b.port, b.customer_vid) for b in elan.port_bindings] == [("1/8", 100), ("1/7", None)]
    assert (elan.mlt_bindings, fan.port_bindings) == ((), ())


def test_unregistered_second_parser_does_not_take_over_the_command() -> None:
    assert find_parser("show lacp interface") is parse_lacp_ports
    assert parse_lacp_aggregators.commands == ("show lacp interface",)


def test_smlt_mlt_rows() -> None:
    text = "MLT   ADMIN    CURRENT\nID    TYPE     TYPE\n" + "-" * 60 + "\n20    smlt     norm\n"
    (smlt,) = parse("show smlt mlt", text, strict=True)
    assert (smlt.mlt_id, smlt.admin_type, smlt.current_type) == (20, "smlt", "norm")


REFUSED_HALFWAY = """\
====================================================================================================
                                   Vlan I-SID
====================================================================================================
VLAN_ID    I-SID                I-SID NAME
-----------------------------------------------------------------------------------------------------------
1
31         1531100              ISID-1531100

% Invalid input detected at '^' marker.
"""


def test_an_error_after_the_output_is_still_a_device_error() -> None:
    """A command with arguments is answered in parts: the switch prints what it
    has and THEN refuses the rest. Looking for '%' only before the first line of
    real output meant that refusal was neither raised nor skipped - the caller
    got complete=True over a table missing everything after the error, which is
    the one thing this library promises never to do.
    """
    with pytest.raises(DeviceError, match="Invalid input detected"):
        parse("show vlan i-sid", REFUSED_HALFWAY)


def test_error_prefixed_text_inside_output_is_not_an_error() -> None:
    """'Error:' is ordinary English and could open a line of someone's interface
    description, so unlike '%' it stays a leading-line rule."""
    text = (
        'config terminal\ninterface GigabitEthernet 1/1\nname "Error: see ticket 4711"\nexit\nend\n'
    )
    result = parse("show running-config", text, strict=True)
    assert [command.command for command in result] == [
        "interface GigabitEthernet 1/1",
        'name "Error: see ticket 4711"',
    ]


ISID_PORT_LIST = """\
ISID      ISID              PORT               MLT                ORIGIN                      ISID
ID        TYPE     VLANID   INTERFACES         INTERFACES                                     NAME
----------------------------------------------------------------------------------------------------------------------------------
30100     ELAN     N/A      c100:1/8,1/9,      c100:20,21         C  ---  -  ---  -  -  --    ISID-30100
                            1/10
"""


def test_one_binding_over_several_ports_keeps_its_customer_vid() -> None:
    """`c-vid 100 port 1/8,1/9,1/10` prints the 'c100:' once and the rest of the
    port list behind it, and a wrap inside that list rejoins as one cell. Reading
    every comma-separated chunk as its own binding raised on '1/9' - and because
    that raise is per ROW, it lost the whole I-SID: the service, its name and
    every other endpoint, over ports it could have placed.
    """
    (elan,) = parse("show i-sid", ISID_PORT_LIST, strict=True)
    assert [(b.port, b.customer_vid) for b in elan.port_bindings] == [
        ("1/8", 100),
        ("1/9", 100),
        ("1/10", 100),
    ]
    assert [(b.mlt_id, b.customer_vid) for b in elan.mlt_bindings] == [(20, 100), (21, 100)]
    assert elan.vlan_member_ports == ()


# The header and the good row are copied verbatim from
# tests/fixtures/fe-9.4-gns3-lab6-fe-02/show_mlt.txt. The second row is that
# same row with its MEMBERS cell replaced, in place and at the same width, by a
# channelized range that crosses parent ports. No capture of an MLT on breakout
# ports exists anywhere - this is a reconstruction, and decision 0006 asks that
# it say so rather than sit in tests/fixtures/ looking like evidence. One more
# change while copying: the switch pads its header lines with trailing spaces
# and this file may not carry them, so they are gone. The table is found by
# where its labels START, so nothing here depends on them.
MLT_ON_BREAKOUT_PORTS = """\
                                     PORT    MLT   MLT       PORT                                                  VLAN
MLTID IFINDEX NAME                   TYPE   ADMIN CURRENT   MEMBERS                                   ORIGIN        IDS
--------------------------------------------------------------------------------------------------------------------------------------------------------------------------
10    6153    lacp-to-peer          trunk   norm   norm     1/6-1/7                                   CONFIG        50
20    6163    smlt-breakout          trunk   norm   norm     1/17/1-1/18/4                             CONFIG        50
"""


def test_an_mlt_on_breakout_ports_loses_the_row_rather_than_gaining_members() -> None:
    """'1/17/1-1/18/4' does not say how many channels port 17 has. Guessed, it
    is eight members; four of them may not exist, and a member that does not
    exist is a leg the next comparison looks for and does not find - which
    reads as a degraded MLT on the one check that says whether a re-patched
    link came back. So the row is reported instead (decision 0020).
    """
    result = parse("show mlt", MLT_ON_BREAKOUT_PORTS)

    assert [(mlt.mlt_id, mlt.members) for mlt in result] == [(10, ("1/6", "1/7"))]
    assert not result.complete
    (skipped,) = result.skipped
    assert "1/17/1-1/18/4" in skipped.reason
    assert "does not guess" in skipped.reason
    assert "6163" in skipped.line  # the row it could not read
    # and nothing anywhere claims a channel that was never printed
    assert not [port for mlt in result for port in mlt.members if port.count("/") > 1]


# `show interfaces gigabitEthernet state`, header and first row copied from
# tests/fixtures/shapes-unverified/show_interfaces_gigabitethernet_state.txt
# (8.x) and tests/fixtures/fe-9.4-gns3-lab3-fe-01/... (9.4). The DATE cells
# below are reconstructions: no capture shows a release printing the year in
# full, or printing anything else there (decision 0006).
_STATE_8X = (
    "PORT NUM   ADMINSTATUS  PORTSTATE   REASON        DATE\n"
    "----------------------------------------------------------------------\n"
)
_STATE_9X = (
    "PORT NUM   ADMINSTATUS  PORTSTATE   REASON        DATE               FA/Flex UNI\n"
    "----------------------------------------------------------------------------------\n"
)


def _states(header: str, *rows: str) -> ParseResult[PortState]:
    return parse("show interfaces gigabitethernet state", header + "".join(r + "\n" for r in rows))


def test_the_date_column_is_read_however_the_release_spells_the_year() -> None:
    """It used to be an optional group behind `(?P<reason>.*?)`, so a year in
    full fell through it and into REASON: the record then said the port's last
    state change was never recorded, with no error and `complete` still True.
    """
    result = _states(
        _STATE_8X,
        "1/1        up           up          --            03/08/26 08:13:38",
        "1/2        up           up          --            03/08/2026 08:13:38",
    )
    assert result.complete
    assert [str(port.changed_at) for port in result] == [
        "2026-03-08 08:13:38",
        "2026-03-08 08:13:38",
    ]
    assert [port.reason for port in result] == [None, None]


def test_a_date_this_parser_cannot_read_loses_the_row_and_says_so() -> None:
    """Anything with a clock in it belongs to DATE: no REASON this column ever
    prints carries a time - they are words like 'SSH', 'CLI' and '--'. So a
    shape this parser does not know is reported rather than filed as text.
    """
    result = _states(
        _STATE_8X,
        "1/1        up           up          --            2026-03-08 08:13:38",
        "1/2        up           up          SSH           03/08/26 08:13:38",
    )
    assert [port.port for port in result] == ["1/2"]  # the good row survives
    assert not result.complete
    (skipped,) = result.skipped
    assert "not a date this parser reads" in skipped.reason
    assert "2026-03-08 08:13:38" in skipped.reason
    # the thing that must never happen: a record that quietly says 'never changed'
    assert not [port for port in result if port.changed_at is None]


def test_a_reason_a_release_prints_as_a_word_still_reads_as_one() -> None:
    result = _states(
        _STATE_9X,
        "1/48       down         down        SSH           05/13/26 15:54:53  disable",
    )
    (port,) = list(result)
    assert (port.reason, str(port.changed_at), port.flex_uni) == (
        "SSH",
        "2026-05-13 15:54:53",
        False,
    )


def test_an_empty_reason_and_an_empty_date_are_both_nothing() -> None:
    """Two columns of '--' used to arrive as one REASON of '--            --'."""
    result = _states(
        _STATE_9X,
        "1/9        up           down        --            --                 disable",
    )
    (port,) = list(result)
    assert (port.reason, port.changed_at) == (None, None)
    assert result.complete


def test_an_isid_binding_may_name_a_range_of_mlts() -> None:
    """`c2200:401-402` is `c-vid 2200` on MLT 401 AND 402. `int('401-402')`
    raised and the whole I-SID went with it - its name, its c-vid and every
    port endpoint - over two MLTs it could have placed. An MLT id is a flat
    number, so the range needs no guess (0020).

    The capture is the only output anywhere with that shape, which is why it
    was copied in; `tests/test_fixtures.py` pins the rest of its rows.
    """
    capture = (
        Path(__file__).parent / "fixtures" / "fe-9.4-gns3-r1-after-paste" / "show_i-sid.txt"
    ).read_text()
    isids = {row.isid: row for row in parse("show i-sid", capture)}
    binding = isids[2502200]
    assert [(b.mlt_id, b.customer_vid) for b in binding.mlt_bindings] == [(401, 2200), (402, 2200)]
    assert binding.name == "ISID-2502200"


def test_a_name_column_keeps_the_word_none() -> None:
    """A name is read as printed; only a blank column means "no name" (0023).

    Built by editing one NAME cell of a real `show i-sid` capture, because no
    capture has an I-SID somebody called NONE - a name no operator would
    choose on purpose, and exactly the one a typo or an import can produce.
    `optional` turned it into `name=None`, which says the I-SID has no name at
    all, with nothing skipped and `complete` still True.
    """
    capture = (FIXTURES / "fe-9.4-gns3-lab2-fe-04" / "show_i-sid.txt").read_text()
    assert "FAN-ISID" in capture  # the cell this edits, in the real output
    named = {row.isid: row.name for row in parse("show i-sid", capture.replace("FAN-ISID", "NONE"))}
    assert named[16777001] == "NONE"
    assert named[15999999] == "Onboarding I-SID"  # the other rows are untouched


def test_a_blank_name_column_is_still_no_name() -> None:
    """The other direction: the dashes a real capture prints stay an absence."""
    capture = (FIXTURES / "fe-9.4-gns3-lab2-fe-04" / "show_i-sid.txt").read_text()
    named = {row.isid: row.name for row in parse("show i-sid", capture.replace("FAN-ISID", "--  "))}
    assert named[16777001] is None


def test_the_lacp_extension_table_is_found_under_either_spelling() -> None:
    """Some 9.4 builds print `LACP Extention`, with the typo (0024).

    The evidence is a real capture in the consumer's tree,
    `switch-migrator/tests/fixtures/voss_94_lab3/r4_node-a_show_lacp_interface_up.txt`
    (GNS3 lab3 round 4, 2026-11-29), which is not copied in because the saved
    output stops after that table - the four aggregator tables are missing.
    So the spelling is reconstructed on a full capture instead: one word changed,
    and the records must not move. `parse_lacp_ports` needs all five tables or it
    yields nothing at all, so the typo cost every port's LACP state and timers -
    including `timeout-time`, which is what the open question about the company
    standard is about.
    """
    capture = (FIXTURES / "fe-9.4-gns3-lab4-fe-01" / "show_lacp_interface.txt").read_text()
    assert "LACP Extension" in capture
    spelled_wrong = capture.replace("LACP Extension", "LACP Extention")
    as_printed = parse("show lacp interface", capture, strict=True)
    assert len(as_printed) == 26  # every port of the node
    assert parse("show lacp interface", spelled_wrong, strict=True) == as_printed


def test_a_table_title_the_switch_never_prints_is_still_missing() -> None:
    """Accepting two spellings does not accept any spelling."""
    capture = (FIXTURES / "fe-9.4-gns3-lab4-fe-01" / "show_lacp_interface.txt").read_text()
    result = parse("show lacp interface", capture.replace("LACP Extension", "LACP Exterior"))
    assert len(result) == 0
    assert not result.complete
    assert "'LACP Extension' or 'LACP Extention'" in result.skipped[0].reason


def test_the_insight_port_is_a_port_in_show_lacp_interface() -> None:
    """A VSP-7520 on 9.4.2.0 prints `1/s1` - the internal port to the on-box
    Insight VM - as a row of its own in ALL FIVE tables of this command, with
    real LACP state in each.

    `PORT` was `slot/port[/sub-port]` and nothing else, so none of those five
    rows matched. In strict mode that lost the WHOLE command on every box that
    has an insight port; lenient, it came back `complete=False` with 54 of 55
    ports and five skipped lines nobody reads. This library reports what the
    switch printed - whether an insight port is worth planning around is the
    consumer's call, and switch-migrator drops it from a port list on purpose.

    The real capture is pinned by its golden, which runs strict and allows no
    skipped line: `prod-vsp7520-fe9.4.2/show_lacp_interface.json`, 55 records
    ending in `1/s1`. What this test adds is that the port MERGES through all
    five tables rather than appearing in the first one only.
    """
    partner = "1/s1     32768 0c:91:dc:31:00:00 7     0xc1    32768 act long aggr sync\n"
    (port,) = parse("show lacp interface", _lacp(partner, port="1/s1"), strict=True)

    assert port.port == "1/s1"
    assert port.actor_admin.key == 1216  # Actor Admin
    assert port.actor_oper_key == 1216  # Actor Oper
    assert port.partner_admin.system_id == "00:00:00:00:00:00"  # Partner Admin
    assert port.partner_oper.system_id == "0c:91:dc:31:00:00"  # Partner Operational
    assert port.aggregation_wait_ms_admin == 2000  # LACP Extension


def test_widening_port_did_not_widen_it_to_anything_with_a_letter() -> None:
    """`sN` is the only non-numeric port element any capture shows. A slot or a
    port that is not a number is still not a port, or the row patterns would
    start eating words out of the column beside them."""
    assert values.port_of("1/s1") == "1/s1"
    assert values.port_of("1/1") == "1/1"
    assert values.port_of("1/1/4") == "1/1/4"
    assert values.port_of("1/x1") is None
    assert values.port_of("s1/1") is None
    assert values.port_of("1/s") is None


def test_show_mlt_i_sid_is_its_own_command_and_not_an_argument_to_show_mlt() -> None:
    """`find_parser` matches the LONGEST command and ignores the rest as
    arguments, so before `show mlt i-sid` was registered it resolved to
    `show mlt`, went looking for that command's MLTID/IFINDEX/NAME/MEMBERS
    table, found none, and reported 'no table with the columns' - a parse error
    for a capture that is perfectly well formed."""
    assert find_parser("show mlt i-sid") is parse_mlt_isids
    assert find_parser("sh mlt i-sid") is parse_mlt_isids
    assert find_parser("show mlt") is parse_mlts
    assert "show mlt i-sid" in supported_commands()


def test_an_mlt_isid_endpoint_reads_untag_and_na_the_same_way_a_port_does() -> None:
    """The MLT form of `show interfaces gigabitEthernet i-sid`, and the same
    two cells carry a word rather than a number: C-VID prints `untag` when the
    MLT's untagged frames join the I-SID, and VLANID prints `N/A` when the
    I-SID has no platform VLAN."""
    capture = (FIXTURES / "prod-vsp7520-fe9.4.2" / "show_mlt_i-sid.txt").read_text()
    result = parse("show mlt i-sid", capture, strict=True)

    assert len(result) == 7
    assert result.complete
    by_mlt = {r.mlt_id: r for r in result}

    tagged = by_mlt[401]
    assert (tagged.isid, tagged.vlan_id, tagged.customer_vid) == (2500695, 6, 695)
    assert not tagged.untagged_traffic
    assert tagged.bpdu is None  # the column is empty here

    untagged = by_mlt[407]
    assert untagged.customer_vid is None  # 'untag' is not a VID
    assert untagged.untagged_traffic
    assert untagged.bpdu == "disabled"

    no_platform_vlan = by_mlt[405]
    assert no_platform_vlan.vlan_id is None  # 'N/A'
    assert no_platform_vlan.customer_vid == 2920

    # ORIGIN is flag slots with spaces in them, kept exactly as printed
    assert tagged.origin == "C  ---  -  ---  -  -  --"
    assert tagged.isid_name == "ISID-2500695"


def test_mlt_isid_agrees_with_show_i_sid_from_the_same_switch() -> None:
    """The two commands were captured from the same VSP-7520 seconds apart, so
    every MLT endpoint one reports the other has to report as an MLT binding.

    This is the check that is worth having: a column cut that is off by one
    still parses and still looks plausible on its own, and only a second view of
    the same switch says so. It is how a page break in `fdb-entry` turned up
    (decision 0026).
    """
    folder = FIXTURES / "prod-vsp7520-fe9.4.2"
    endpoints = parse("show mlt i-sid", (folder / "show_mlt_i-sid.txt").read_text(), strict=True)
    isids = parse("show i-sid", (folder / "show_i-sid.txt").read_text(), strict=True)

    from_mlt_command = {(r.mlt_id, r.isid, r.customer_vid) for r in endpoints}
    from_isid_command = {
        (binding.mlt_id, isid.isid, binding.customer_vid)
        for isid in isids
        for binding in isid.mlt_bindings
    }
    assert from_mlt_command == from_isid_command
    assert len(from_mlt_command) == 7

    # ...and the fields both commands print agree row for row
    named = {isid.isid: isid for isid in isids}
    for endpoint in endpoints:
        same = named[endpoint.isid]
        assert (same.vlan_id, same.name, same.origin) == (
            endpoint.vlan_id,
            endpoint.isid_name,
            endpoint.origin,
        )


def test_the_port_fdb_leaves_out_the_switchs_own_cpu_port() -> None:
    """`fdb-entry` is the VLAN FDB filtered to front ports (decision 0026).

    Both captures in `fe-9.4-gns3-r1-fe-03/` are the same switch at the same
    second: `show interfaces gigabitEthernet fdb-entry` answered '12 out of 16'
    and `show vlan mac-address-entry` printed all 18 rows. The six it left out
    are the `Port-cpp` ones, so the per-port command is not a smaller FDB - it
    is the same FDB without the CPU.

    That is why an empty Port Fdb is an ANSWER: a leaf whose only entries are
    cpp ones prints a header and no rows, and a caller that re-asks per port
    because of it spends up to 48 commands learning the same nothing
    (`fe-9.4-gns3-r2-node-a/`, '0 out of 2 entries').
    """
    source = FIXTURES / "fe-9.4-gns3-r1-fe-03"
    ports = parse_port_fdb(
        (source / "show_interfaces_gigabitethernet_fdb-entry.txt").read_text(), strict=True
    )
    vlans = parse(
        "show vlan mac-address-entry",
        (source / "show_vlan_mac-address-entry.txt").read_text(),
        strict=True,
    )
    assert len(ports) == 12
    assert len(vlans) == 18
    assert {(r.vlan_id, r.mac) for r in ports} == {
        (r.vlan_id, r.mac) for r in vlans if r.interface != "Port-cpp"
    }
    assert all(record.port for record in ports)  # every row is a front port
    assert {r.interface for r in vlans if not r.port} == {"Port-cpp"}


def test_a_vlan_fdb_is_not_read_as_a_port_fdb() -> None:
    """The two tables differ by one column, so the title has to decide (0026).

    Read as a Port Fdb, `show vlan mac-address-entry` would come back with the
    same rows and no TUNNEL anywhere - a column dropped without a word, which is
    what 0005 forbids. `PortFdbEntry` has no `tunnel` field at all, so the only
    way to be wrong here is to read the wrong table, and the title stops that.
    """
    text = (FIXTURES / "fe-9.4-gns3-r1-fe-03" / "show_vlan_mac-address-entry.txt").read_text()
    lenient = parse_port_fdb(text)
    assert not lenient.records
    assert not lenient.complete
    assert "titled 'Port Fdb'" in lenient.skipped[0].reason
    with pytest.raises(ParseError):
        parse_port_fdb(text, strict=True)
