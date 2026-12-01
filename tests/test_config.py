from __future__ import annotations

from fabric_weft import ConfigCommand, parse_running_config

CONFIG = """\
Preparing to Display Configuration...
#
# box type             : 5520-24T-FabricEngine
#
config terminal

#
# SPBM CONFIGURATION
#

spbm
#boot config sio console baud 115200 1

#
# PORT CONFIGURATION
#

interface GigabitEthernet 1/1
encapsulation dot1q

exit
router ospf
exit
end
"""


def test_commands_keep_their_section_and_context() -> None:
    assert list(parse_running_config(CONFIG, strict=True)) == [
        ConfigCommand("SPBM CONFIGURATION", None, "spbm"),
        ConfigCommand("PORT CONFIGURATION", None, "interface GigabitEthernet 1/1"),
        ConfigCommand("PORT CONFIGURATION", "interface GigabitEthernet 1/1", "encapsulation dot1q"),
        ConfigCommand("PORT CONFIGURATION", None, "router ospf"),  # a context with nothing in it
    ]


def test_exit_without_a_context_is_reported() -> None:
    result = parse_running_config(CONFIG.replace("router ospf\n", ""))
    assert result.skipped[0].reason == "'exit' without a context to close"


def test_cut_off_output_is_reported() -> None:
    result = parse_running_config(CONFIG.removesuffix("exit\nend\n"))
    reasons = [skipped.reason for skipped in result.skipped]
    assert reasons == [
        "no 'end' line: the output looks cut off",
        "context 'router ospf' is not closed by 'exit'",
    ]
    assert result.records[-1] == ConfigCommand("PORT CONFIGURATION", None, "router ospf")


def test_output_without_config_terminal_is_reported() -> None:
    result = parse_running_config("spbm\n")
    assert not result.records
    assert result.skipped[0].reason == "no 'config terminal' line"


def test_context_opener_after_top_level_commands_without_a_blank_line() -> None:
    # lab2 fe-03: `interface Vlan 103` follows `vlan create` lines directly
    text = (
        "config terminal\n"
        'vlan create 30 name "printers" type port-mstprstp 0\n'
        "vlan members 30 1/5 portmember\n"
        "interface Vlan 103\n"
        "vrf blue\n"
        "exit\n"
        'vlan create 4051 name "bvlan-1" type spbm-bvlan\n'
        "end\n"
    )
    assert [(c.context, c.command) for c in parse_running_config(text, strict=True)] == [
        (None, 'vlan create 30 name "printers" type port-mstprstp 0'),
        (None, "vlan members 30 1/5 portmember"),
        (None, "interface Vlan 103"),
        ("interface Vlan 103", "vrf blue"),
        (None, 'vlan create 4051 name "bvlan-1" type spbm-bvlan'),
    ]


def test_exit_of_an_unknown_context_is_reported_not_guessed() -> None:
    text = "config terminal\nlogical-intf isis 1 dest-ip 10.0.0.1\nisis\nexit\nend\n"
    result = parse_running_config(text)
    assert result.skipped[0].reason == "'exit' without a context to close"


# The four shapes below are quoted from the only capture that has them:
# `switch-migrator/tests/fixtures/voss_94_lab3/r4_node-b_show_running_config_verbose.txt`
# - `show running-config verbose` on a 9.4 GNS3 node, 5257 lines, round 4, 2026-11-29.
# It is not copied into this repository: it is a full verbose configuration and this
# repository is public, so copying it is the owner's call, not a test's. Until then
# the lines are quoted, not invented (decision 0025).


def test_a_restated_context_is_the_same_context() -> None:
    """Verbose output prints the context twice, in two cases, with one `exit`."""
    text = (
        "config terminal\n"
        "interface Vlan 1\n"
        "no ip bfd\n"
        "interface vlan 1\n"
        "no ip igmp proxy\n"
        "exit\n"
        "end\n"
    )
    result = parse_running_config(text, strict=True)
    assert [(c.context, c.command) for c in result] == [
        (None, "interface Vlan 1"),
        ("interface Vlan 1", "no ip bfd"),
        (None, "interface vlan 1"),
        # the first spelling, so one context is one key for whoever groups by it
        ("interface Vlan 1", "no ip igmp proxy"),
    ]
    assert result.complete


def test_an_opener_switches_context_without_an_exit() -> None:
    """26 port contexts in a row, one `exit` at the end of the run."""
    text = (
        "config terminal\n"
        "interface gigabitEthernet 1/1\n"
        "ip dhcp-snooping untrusted\n"
        "interface gigabitEthernet 1/2\n"
        "ip dhcp-snooping untrusted\n"
        "exit\n"
        "end\n"
    )
    result = parse_running_config(text, strict=True)
    assert [(c.context, c.command) for c in result if c.context] == [
        ("interface gigabitEthernet 1/1", "ip dhcp-snooping untrusted"),
        ("interface gigabitEthernet 1/2", "ip dhcp-snooping untrusted"),
    ]
    assert result.complete


def test_stepping_out_of_config_mode_for_one_command_is_not_an_anomaly() -> None:
    """The ES block leaves config mode to run `energy-saver deactivate`."""
    text = (
        "config terminal\n"
        "no energy-saver enable\n"
        "exit\n"
        "energy-saver deactivate\n"
        "configure terminal\n"
        "no boot config flags debug-config\n"
        "end\n"
    )
    result = parse_running_config(text, strict=True)
    assert result.complete
    # `configure terminal` is the dump re-entering config mode, not a command
    assert [c.command for c in result] == [
        "no energy-saver enable",
        "energy-saver deactivate",
        "no boot config flags debug-config",
    ]


def test_an_exit_with_nothing_open_is_still_reported_when_nothing_re_enters() -> None:
    """The guard that found the four missing openers has to keep working."""
    text = "config terminal\nlogical-intf isis 1 dest-ip 10.0.0.1\nisis\nexit\nspbm\nend\n"
    result = parse_running_config(text)
    assert [s.reason for s in result.skipped] == ["'exit' without a context to close"]


def test_the_openers_a_verbose_capture_added() -> None:
    """`router bfd`, `router vrrp` and `application` open a context too."""
    text = (
        "config terminal\n"
        "router bfd\n"
        "no traps\n"
        "exit\n"
        "router vrrp\n"
        "send-trap enable\n"
        "exit\n"
        "application\n"
        "no restconf enable\n"
        "exit\n"
        "end\n"
    )
    result = parse_running_config(text, strict=True)
    assert [(c.context, c.command) for c in result if c.context] == [
        ("router bfd", "no traps"),
        ("router vrrp", "send-trap enable"),
        ("application", "no restconf enable"),
    ]
    assert result.complete
