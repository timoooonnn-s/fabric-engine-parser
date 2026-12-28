"""The read-only guard, tested as the guarantee it is.

Four tools in this estate tell their users they only ever read. This is the one
implementation of that promise, so these tests are the promise. A failure here
is not a bug in a helper - it is a tool that can write to a switch.

The guard is tested from the outside, through `BaseRunner.run`, as well as
directly: what matters is not that the function refuses a string, but that no
runner can send one.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from fabric_weft.session.commands import (
    COMMON_READ_VERBS,
    command_slug,
    is_setup_command,
    read_only_command,
    setup_command,
)
from fabric_weft.session.errors import NotReadOnly
from fabric_weft.session.platforms import PROFILES, Platform, setup_commands
from fabric_weft.session.replay import DryRunRunner, OfflineRunner

# Everything a caller must never be able to send. Each entry is a real command on
# at least one platform in or near this estate.
WRITES = [
    # outright configuration
    "configure terminal",
    "config t",
    "conf term",
    "enable configure",
    # Junos: `set` is the write verb of the platform, and `delete` / `commit`
    # finish the job. `set cli screen-length 0` is read-only and is handled as a
    # session-setup literal instead, never as a prefix.
    "set interfaces ge-0/0/0 disable",
    "delete interfaces ge-0/0/0",
    "commit",
    "rollback 1",
    "request system reboot",
    # FortiGate: netmapper's first implementation allowlisted `diagnose`, which
    # is a full write surface there - diagnose debug, diagnose hardware,
    # diagnose sys. It reads on some gear, which is exactly the trap.
    "diagnose sys top",
    "diagnose debug enable",
    "execute reboot",
    # VOSS / BOSS writes that look innocent
    "save config",
    "copy running-config tftp",
    "reset",
    "boot",
    "shutdown",
    "clear mac-address-table",
    "clear logging",
    "test fiber 1/1",
    "monitor ports 1/1",
    "ping 10.0.0.1",
    "telnet 10.0.0.1",
    "ssh 10.0.0.1",
    "no spanning-tree",
    "write memory",
    "reload",
    # the session-setup commands: this library sends them, a caller may not ask
    "enable",
    "terminal more disable",
    "term more dis",
    "terminal length 0",
    "set cli screen-length 0",
    # not a command at all
    "",
    "   ",
    "show",  # bare verb is accepted; see its own test - kept out of this list
]
WRITES.remove("show")

CHAINED = [
    "show mlt; configure terminal",
    "show mlt\nconfigure terminal",
    "show mlt\rconfigure terminal",
    "show mlt ; save config",
]

METACHARACTERS = [
    # On Junos this writes a file on the device, which is the whole reason a
    # pipe is refused rather than filtered.
    "show configuration | save /var/tmp/stolen",
    "show mlt | match foo",
    "show mlt > /tmp/out",
    "show mlt < /tmp/in",
    "show mlt && save config",
    "show mlt `save config`",
    "show mlt $(save config)",
    "show mlt \\; save config",
]


@pytest.mark.parametrize("command", WRITES)
def test_a_write_is_refused(command: str) -> None:
    with pytest.raises(NotReadOnly):
        read_only_command(command)


@pytest.mark.parametrize("command", WRITES)
@pytest.mark.parametrize("platform", list(Platform))
def test_a_write_is_refused_on_every_platform(command: str, platform: Platform) -> None:
    """No platform's profile may be the one that lets a write through. A verb
    that reads on one platform and writes on another - `diagnose`, `set`, `test`
    - must be refused everywhere until somebody checks it per platform."""
    with pytest.raises(NotReadOnly):
        read_only_command(command, platform)


@pytest.mark.parametrize("command", CHAINED)
def test_a_second_command_cannot_ride_along(command: str) -> None:
    """Only the first word is checked for being a read, so anything that can
    carry another command past it is refused outright - netmiko would send the
    rest of the line to the device unchecked."""
    with pytest.raises(NotReadOnly, match="more than one command"):
        read_only_command(command)


@pytest.mark.parametrize("command", METACHARACTERS)
def test_a_pipe_or_a_redirect_is_refused(command: str) -> None:
    with pytest.raises(NotReadOnly):
        read_only_command(command)


@pytest.mark.parametrize(
    "command",
    [
        "show mlt",
        "show vlan i-sid",
        "show interfaces gigabitEthernet state",
        "show running-config",
        "  show sys-info  ",
        "SHOW MLT",  # a CLI does not care about case, and neither should the guard
    ],
)
def test_a_read_is_allowed(command: str) -> None:
    assert read_only_command(command) == command.strip()


def test_the_verb_is_a_whole_word_not_a_prefix() -> None:
    """`startswith('show')` also accepts `showsomething`, and the old allowlist
    needed a `'term '` entry with a trailing space to stop `terminal`-anything
    from passing. Matching the first whole word needs neither."""
    with pytest.raises(NotReadOnly):
        read_only_command("showconfig")
    with pytest.raises(NotReadOnly):
        read_only_command("show-tech")
    assert read_only_command("show tech") == "show tech"


def test_the_guard_has_no_escape_hatch() -> None:
    """No `force=`, no `allow=`, no `strict=False`. Widening the guard is an
    edit to platforms.py in this repository, with a decision record."""
    import inspect

    names = set(inspect.signature(read_only_command).parameters)
    assert names == {"command", "platform", "what"}


def test_read_verbs_cannot_be_widened_by_accident() -> None:
    """A frozenset on a frozen dataclass in a MappingProxyType. None of the three
    obvious ways to add a verb at run time works."""
    profile = PROFILES[Platform.VOSS]
    assert isinstance(profile.read_verbs, frozenset)
    with pytest.raises(AttributeError):
        profile.read_verbs.add("configure")  # type: ignore[attr-defined]
    with pytest.raises(TypeError):
        PROFILES[Platform.VOSS] = profile  # type: ignore[index]
    with pytest.raises(AttributeError):
        profile.read_verbs = frozenset({"configure"})  # type: ignore[misc]


def test_a_platform_agnostic_guard_is_the_strictest_not_the_loosest() -> None:
    """A runner that does not know its platform - one replaying a capture - must
    be at least as strict as the strictest platform."""
    for profile in PROFILES.values():
        assert profile.read_verbs >= COMMON_READ_VERBS


#: The verbs each platform allows, pinned per platform rather than in one shared
#: assertion. A tripwire, not a rule: a new verb fails this test and gets looked
#: at on purpose, against that platform's own manual.
EXPECTED_READ_VERBS = {
    # `dir` added 2026-12-26, checked against the switch. See docs/decisions/0038.
    Platform.VOSS: frozenset({"show", "dir"}),
    Platform.ERS: frozenset({"show"}),
    Platform.JUNOS: frozenset({"show"}),
}


def test_each_platform_allows_exactly_the_verbs_it_was_checked_for() -> None:
    assert set(EXPECTED_READ_VERBS) == set(PROFILES), "a platform was added or removed"
    for platform, profile in PROFILES.items():
        assert profile.read_verbs == EXPECTED_READ_VERBS[platform], platform


def test_the_shared_floor_is_still_show_alone() -> None:
    """What a caller may send without knowing the platform stays at `show`."""
    assert set(COMMON_READ_VERBS) == {"show"}


def test_dir_reads_on_voss_including_its_listing_arguments() -> None:
    """Every argument `dir ?` offers selects what to list; none takes an action."""
    for command in ("dir", "dir -l", "dir -r", "dir -l -r", "dir /intflash", "dir /intflash -l"):
        assert read_only_command(command, Platform.VOSS) == command


@pytest.mark.parametrize("platform", [Platform.ERS, Platform.JUNOS])
def test_dir_is_refused_on_every_platform_it_was_not_checked_against(platform: Platform) -> None:
    """ERS has a read-only `dir` too. It is still refused.

    0029's rule is that each platform is checked against its own manual rather
    than by analogy, so adding it there is a deliberate act with this failing
    test in front of it.
    """
    with pytest.raises(NotReadOnly):
        read_only_command("dir", platform)


def test_the_new_verb_opens_nothing_else_on_voss() -> None:
    """A whole-word verb, not a prefix: the write commands beside `dir` stay out.

    These are the real file operations on this platform. If `dir` had been added
    as a prefix - or if the guard matched prefixes - `direct...` would pass and
    so would anything sharing those first letters.
    """
    for command in ("delete config.cfg", "copy a b", "mkdir x", "rmdir x", "move a b", "dirty"):
        with pytest.raises(NotReadOnly):
            read_only_command(command, Platform.VOSS)


# --------------------------------------------------------------------------- #
# Session setup: a closed set of exact literals
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("platform", list(Platform))
def test_setup_commands_are_a_closed_set(platform: Platform) -> None:
    commands = setup_commands(platform)
    assert commands  # every platform needs at least paging off
    for command in commands:
        assert is_setup_command(command, platform)
        assert setup_command(command, platform) == command


@pytest.mark.parametrize("platform", list(Platform))
def test_setup_commands_are_all_read_only_or_mode_switches(platform: Platform) -> None:
    """Each one is either the privilege mode switch or a paging setting. Nothing
    in the list may touch a configuration."""
    profile = PROFILES[platform]
    allowed = {profile.privilege_command, *profile.paging_disable} - {""}
    assert set(setup_commands(platform)) == allowed


def test_a_setup_command_of_another_platform_is_refused() -> None:
    """VOSS's paging command on a BOSS box is an unknown command, and an unknown
    command desyncs the channel."""
    with pytest.raises(NotReadOnly):
        setup_command("terminal more disable", Platform.ERS)
    with pytest.raises(NotReadOnly):
        setup_command("set cli screen-length 0", Platform.VOSS)


def test_junos_paging_is_a_literal_and_set_is_not_a_verb() -> None:
    """The case that justifies the whole literal-versus-prefix split: Junos
    needs `set cli screen-length 0`, and `set` is the platform's write verb."""
    assert setup_command("set cli screen-length 0", Platform.JUNOS)
    with pytest.raises(NotReadOnly):
        read_only_command("set cli screen-length 0", Platform.JUNOS)
    with pytest.raises(NotReadOnly):
        read_only_command("set system host-name evil", Platform.JUNOS)


# --------------------------------------------------------------------------- #
# The guard is at the choke point, not just in a helper
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("command", ["configure terminal", "enable", "save config"])
def test_no_runner_will_send_a_write(command: str, tmp_path: Path) -> None:
    """The important one. Every runner inherits `run()`, which guards before it
    calls `_send()`, so a consumer cannot get a write onto a wire through any of
    them - and neither can a new runner written later."""
    (tmp_path / "sw").mkdir()
    runners: list[Any] = [
        DryRunRunner("sw", Platform.VOSS),
        OfflineRunner("sw", tmp_path),
    ]
    for runner in runners:
        with pytest.raises(NotReadOnly):
            runner.run(command)
        assert runner.command_log == []  # it never even reached the log


def test_a_dry_run_lists_setup_commands_and_nothing_else_unasked(tmp_path: Path) -> None:
    """The dry run is how a tool proves it only reads, so the published list has
    to be the complete answer: the privilege command and every paging spelling,
    fallbacks included, not just the happy path's subset."""
    runner = DryRunRunner("sw", Platform.VOSS)
    assert runner.commands == list(setup_commands(Platform.VOSS))
    runner.run("show mlt")
    assert runner.commands[-1] == "show mlt"
    for command in runner.commands:
        assert is_setup_command(command, Platform.VOSS) or command.startswith("show")


def test_command_slug_round_trips_a_capture_name() -> None:
    assert command_slug("show interfaces gigabitEthernet state") == (
        "show_interfaces_gigabitethernet_state"
    )
    assert command_slug("show vlan i-sid") == "show_vlan_i_sid"


def test_every_command_the_capture_tool_sends_passes_the_guard() -> None:
    """tools/capture.py drives the live runner now, so every line of
    tools/capture_commands.txt has to get through the guard. A line that does not
    would fail at the switch instead, halfway through a lab capture."""
    text = (Path(__file__).parent.parent / "tools" / "capture_commands.txt").read_text()
    commands = [line.split("#", 1)[0].strip() for line in text.splitlines()]
    commands = [c.replace("{vrf}", "RED") for c in commands if c]
    assert commands  # the file is not empty, so this test is not vacuous
    for command in commands:
        assert read_only_command(command, Platform.VOSS) == command
