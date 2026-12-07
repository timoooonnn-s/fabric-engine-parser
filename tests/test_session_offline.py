"""The offline runner, replaying captures.

This is the test strategy every consumer of this layer depends on: netmapper's
whole suite is built on replayed captures (its decision 0010), and
switch-migrator's collector and end-to-end tests already work this way. So the
replay itself needs tests, not just the things tested through it.

Standard library only, by design - no netmiko, no paramiko, no device. The
`importorskip` that guards `test_session_contract.py` is deliberately absent
here: if this file ever needs an SSH stack, the layering has broken.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from fabric_weft.session import DryRunRunner, OfflineRunner
from fabric_weft.session.errors import (
    ConnectionFailed,
    DeviceRejected,
    NotReadOnly,
    TransportFailed,
)
from fabric_weft.session.platforms import Platform

MLT = """\
================================================================================
                                   Mlt Info
================================================================================
MLT          IFINDEX  NAME             PORT       VLAN    MLT
ID                                     MEMBERS    IDS     IFINDEX
--------------------------------------------------------------------------------
1            4096     MLT001.s.1/1     1/1,1/2    100     4096
"""

REJECTION = """\
************************************************************************************
                Command Execution Time: Thu Jul 16 13:42:31 2026 CEST
************************************************************************************
                     ^
% Invalid input detected at '^' marker.
"""


@pytest.fixture
def capture(tmp_path: Path) -> Path:
    """A capture laid out the way `--save-raw` writes one: one folder per device,
    one file per command slug."""
    device = tmp_path / "access-07"
    device.mkdir()
    (device / "show_mlt.txt").write_text(MLT, encoding="utf-8")
    (device / "show_virtual_ist.txt").write_text(REJECTION, encoding="utf-8")
    (device / "show_vlan_i_sid.txt").write_text("", encoding="utf-8")
    return tmp_path


def test_a_capture_replays_as_the_device_answered(capture: Path) -> None:
    runner = OfflineRunner("access-07", capture)
    assert runner.run("show mlt") == MLT
    assert runner.command_log[-1].ok
    assert runner.command_log[-1].command == "show mlt"


def test_the_slug_is_the_only_translation_step(capture: Path) -> None:
    """A command with spaces and mixed case finds the file a live capture wrote,
    which is why a capture can be replayed with no mapping table anywhere."""
    runner = OfflineRunner("access-07", capture)
    assert runner.run("show vlan i-sid") == ""
    assert runner.run("SHOW MLT") == MLT


def test_a_captured_rejection_replays_as_a_rejection(capture: Path) -> None:
    """The same error detection reads the file, so a test built on a capture sees
    what the device really did - including the error behind VOSS's banner, which
    is longer than the cheap head scan."""
    runner = OfflineRunner("access-07", capture)
    with pytest.raises(DeviceRejected) as excinfo:
        runner.run("show virtual-ist")
    assert "Invalid input" in excinfo.value.output
    assert not runner.command_log[-1].ok
    assert runner.command_log[-1].error == "device rejected"


def test_a_missing_capture_is_a_lost_read_not_a_rejection(capture: Path) -> None:
    """The device never answered, because there is no device. A tool that drew
    this as 'the switch refused the command' would invent a finding."""
    runner = OfflineRunner("access-07", capture)
    with pytest.raises(TransportFailed) as excinfo:
        runner.run("show sys-info")
    assert "no capture file" in excinfo.value.output


def test_has_capture_tells_absence_from_refusal(capture: Path) -> None:
    """A capture made by an older build simply lacks commands added since, which
    is not the device failing to answer them."""
    runner = OfflineRunner("access-07", capture)
    assert runner.has_capture("show mlt")
    assert runner.has_capture("show vlan i-sid")  # present and empty is still present
    assert not runner.has_capture("show sys-info")


def test_has_capture_follows_an_override(capture: Path) -> None:
    runner = OfflineRunner("access-07", capture, command_overrides={"show mlt": "show mlt all"})
    assert not runner.has_capture("show mlt")  # it would look for show_mlt_all.txt
    (capture / "access-07" / "show_mlt_all.txt").write_text(MLT, encoding="utf-8")
    assert runner.has_capture("show mlt")
    assert runner.run("show mlt") == MLT
    assert runner.command_log[-1].command == "show mlt all"


def test_a_device_with_no_capture_directory_cannot_be_opened(tmp_path: Path) -> None:
    """Constructing a runner is where 'this device is unreadable' belongs - the
    same place a live connect failure lands, so a tool handles one case."""
    with pytest.raises(ConnectionFailed) as excinfo:
        OfflineRunner("no-such-switch", tmp_path)
    assert "no capture directory" in str(excinfo.value)


def test_the_replay_runner_is_guarded_too(capture: Path) -> None:
    runner = OfflineRunner("access-07", capture)
    with pytest.raises(NotReadOnly):
        runner.run("configure terminal")
    assert runner.command_log == []


def test_the_command_log_records_every_command_in_order(capture: Path) -> None:
    """The log is what a run manifest and a progress display are built from, so
    a failed command has to appear in it as well as a successful one."""
    runner = OfflineRunner("access-07", capture)
    runner.run("show mlt")
    with pytest.raises(DeviceRejected):
        runner.run("show virtual-ist")
    with pytest.raises(TransportFailed):
        runner.run("show sys-info")
    assert [(r.command, r.ok) for r in runner.command_log] == [
        ("show mlt", True),
        ("show virtual-ist", False),
        ("show sys-info", False),
    ]


def test_the_progress_hook_sees_every_command_before_it_is_sent(capture: Path) -> None:
    seen: list[tuple[str, str, int]] = []
    runner = OfflineRunner("access-07", capture)
    runner.on_command = lambda device, command, index: seen.append((device, command, index))
    runner.run("show mlt")
    runner.run("show vlan i-sid")
    assert seen == [("access-07", "show mlt", 1), ("access-07", "show vlan i-sid", 2)]


def test_a_broken_progress_hook_never_costs_a_read(capture: Path) -> None:
    """A display is cosmetic; a read is not."""

    def explode(device: str, command: str, index: int) -> None:
        raise RuntimeError("the terminal went away")

    runner = OfflineRunner("access-07", capture)
    runner.on_command = explode
    assert runner.run("show mlt") == MLT


def test_undecodable_bytes_replay_instead_of_crashing(tmp_path: Path) -> None:
    """A capture off a device can hold anything. A UnicodeDecodeError here would
    surface as 'collection crashed' for the whole device."""
    device = tmp_path / "sw"
    device.mkdir()
    (device / "show_mlt.txt").write_bytes(b"MLT\n\xff\xfe bad bytes\n")
    assert "bad bytes" in OfflineRunner("sw", tmp_path).run("show mlt")


def test_dry_run_answers_everything_emptily_to_walk_every_fallback() -> None:
    """Empty output is what sends a collector down all of its fallback branches,
    so the recorded list is every command the tool could send - not the subset
    one release happens to accept."""
    runner = DryRunRunner("sw", Platform.VOSS)
    assert runner.run("show lldp neighbor summary") == ""
    assert runner.run("show lldp neighbor") == ""
    assert runner.commands[-2:] == ["show lldp neighbor summary", "show lldp neighbor"]


def test_a_missing_ssh_stack_names_the_extra_to_install(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Decision 0028's other half. The parsers and this replay path cost nothing,
    so a consumer may not have netmiko at all - and then a live session has to
    fail with something a person can act on. `ModuleNotFoundError: netmiko`,
    three frames down somebody else's traceback, names nothing.
    """
    import builtins

    real_import = builtins.__import__

    def no_ssh_stack(name: str, *args: object, **kw: object) -> object:
        if name.split(".", maxsplit=1)[0] in {"netmiko", "paramiko"}:
            raise ImportError(f"No module named {name!r}")
        return real_import(name, *args, **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(builtins, "__import__", no_ssh_stack)

    from fabric_weft.session import SshRunner  # the attribute itself still resolves
    from fabric_weft.session.settings import Credentials, Device, RunnerSettings

    with pytest.raises(ImportError, match=r"fabric-weft\[session\]") as excinfo:
        SshRunner(
            Device("sw", "10.0.0.1", Platform.VOSS),
            Credentials("u", "p"),
            RunnerSettings(),
        )
    assert "pip install" in str(excinfo.value)


def test_both_replay_runners_satisfy_the_same_contract(capture: Path) -> None:
    """A tool picks one and the rest of its code never knows which."""
    for runner in (OfflineRunner("access-07", capture), DryRunRunner("access-07", Platform.VOSS)):
        assert isinstance(runner.run("show mlt"), str)
        assert runner.name == "access-07"
        assert runner.setup_warnings == []
        assert len(runner.command_log) == 1
        runner.close()  # must not raise, and must be callable on a runner with no session


# --------------------------------------------------------------------------- #
# A platform that does not word a rejection the way VOSS does (decision 0031)
# --------------------------------------------------------------------------- #

JUNOS_REJECTIONS = [
    "error: syntax error, expecting <command>",
    "unknown command.",
    "syntax error.",
    "                       ^\nunknown command.",
]

# `show interfaces extensive` on a healthy Junos box. Every line here contains
# the word "errors", and two of them contain "errors:" - which is why the
# platform's markers are anchored at the start of a line and not substrings.
JUNOS_COUNTERS = """\
Physical interface: ge-0/0/0, Enabled, Physical link is Up
  Input errors:
    Errors: 0, Drops: 0, Framing errors: 0, Runts: 0
  Output errors:
    Carrier transitions: 2, Errors: 0, Drops: 0
"""


@pytest.mark.parametrize("text", JUNOS_REJECTIONS)
def test_a_junos_rejection_is_recognised(text: str) -> None:
    """Junos does not prefix a rejection with '%', so the shared detector cannot
    see one. Without the platform's own markers these came back as *successful
    output* and a parser was handed an error message as data."""
    from fabric_weft.session.errors import looks_like_error
    from fabric_weft.session.platforms import profile_for

    markers = profile_for(Platform.JUNOS).error_markers
    assert looks_like_error(text, markers)
    assert not looks_like_error(text)  # and the shared detector alone still cannot


def test_interface_counters_are_not_a_rejection() -> None:
    """The reason the markers are anchored. An unanchored 'error:' would read a
    healthy counter table as a failed command - the worst kind of false positive,
    because it would hide a working interface behind a fake error."""
    from fabric_weft.session.errors import looks_like_error
    from fabric_weft.session.platforms import profile_for

    assert not looks_like_error(JUNOS_COUNTERS, profile_for(Platform.JUNOS).error_markers)


def test_voss_and_ers_need_no_markers_of_their_own() -> None:
    """Their rejections are '%'-prefixed, which the shared detector reads. An
    empty tuple here is a statement, not an omission."""
    from fabric_weft.session.platforms import profile_for

    assert profile_for(Platform.VOSS).error_markers == ()
    assert profile_for(Platform.ERS).error_markers == ()


def test_a_junos_capture_replays_its_rejection_as_a_rejection(tmp_path: Path) -> None:
    """The replay runner takes a platform for exactly this: without it a captured
    Junos error replays as output, and a test built on that capture would assert
    the wrong thing forever."""
    device = tmp_path / "srx-01"
    device.mkdir()
    (device / "show_route.txt").write_text(
        "error: syntax error, expecting <command>", encoding="utf-8"
    )
    with pytest.raises(DeviceRejected):
        OfflineRunner("srx-01", tmp_path, platform=Platform.JUNOS).run("show route")
    # and without the platform it is indistinguishable from output - which is the
    # behaviour switch-migrator relies on for its platform-free replays
    assert OfflineRunner("srx-01", tmp_path).run("show route").startswith("error:")
