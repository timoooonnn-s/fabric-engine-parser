"""Which platform a device is, and everything that differs because of it.

One frozen profile per platform, looked up explicitly. The profile is the whole
list of places the vendor changes behaviour in this layer - so adding a platform
is filling in one record, not hunting for `if` statements.

Deliberately a table and not a subclass tree: every field here is data, and a
table can be printed, tested and read by somebody deciding whether their gear
fits. `patient_login` is the one behavioural flag, and it selects a handler that
lives in `login.py`.

**No `else` branches on platform anywhere in this library.** switch-migrator's
`docs/CONNECTIONS.md` 4 records two traps written as "VOSS, or everything
else"; a third platform added to that enum was silently collected as ERS. Here
an unknown platform raises `KeyError` from `profile_for`, loudly.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType


class Platform(str, Enum):
    """The device families this library can open a session to.

    The values are the strings tools already accept in their inventories
    (`platform: voss`), so an inventory does not have to be rewritten.

    `(str, Enum)` rather than `StrEnum`, which needs Python 3.11: this library
    keeps fabric-weft's 3.10 floor so one interpreter serves both.
    """

    VOSS = "voss"
    """VOSS / Fabric Engine, ex-Avaya VSP. Includes DvR controllers."""
    ERS = "ers"
    """ERS / BOSS stackables."""
    JUNOS = "junos"
    """Juniper Junos. Doc-derived, not yet verified - see `verified`."""


@dataclass(frozen=True, slots=True)
class PlatformProfile:
    """Everything this layer needs to know about one platform."""

    platform: Platform

    netmiko_device_type: str
    """netmiko driver: prompt patterns, paging, `enable` behaviour."""

    paging_disable: tuple[str, ...]
    """Exact paging-disable spellings, primary first, fallbacks after.

    Exact literals, never prefixes: see `commands.py` for why that distinction
    carries the read-only guarantee. Paging left active stalls long outputs at
    `--More--`, and the stuck pager then swallows the *next* command's
    characters - one missed paging command corrupts the rest of the session.
    """

    privilege_command: str
    """The command that enters the mode the reads need, or `""` if there is none.

    `""` is not "unknown", it is "this platform has no privileged mode to
    enter" - Junos operational mode already reads everything. An empty value
    skips the whole privilege phase instead of sending a command that would
    land at the prompt as an error.
    """

    read_verbs: frozenset[str]
    """First words a *caller's* command may have. See `commands.py`.

    Not a prefix list and not widened per call. Every platform here allows
    exactly `show`; the field exists so that a platform whose reads need a
    second verb gets it reviewed on its own, against that platform's manual.
    """

    patient_login: bool
    """Whether the CLI is gated behind a keystroke (BOSS's `Enter Ctrl-Y to begin`)."""

    error_markers: tuple[str, ...] = ()
    """This platform's own rejection wording, matched at the START of a line.

    Empty for VOSS and ERS: both say `% Invalid input ...`, which the shared
    detector in `errors.py` already reads. Junos says `error: syntax error` and
    `unknown command.` instead, and those have to be anchored - the same box's
    `show interfaces extensive` prints `Input errors: 0`, so an unanchored
    `error:` would read a healthy counter table as a failed command.

    Without an entry here a platform's rejections come back as *successful
    output*, and a parser is handed an error message as data.
    """

    verified: bool = True
    """Whether this profile has run against real hardware in this estate.

    `False` means doc-derived: the commands are from the vendor's manual and
    nobody has watched them work. `SshRunner` says so in `setup_warnings`, so
    an unverified profile cannot quietly look like a verified one.
    """


_PROFILES: dict[Platform, PlatformProfile] = {
    Platform.VOSS: PlatformProfile(
        platform=Platform.VOSS,
        netmiko_device_type="extreme_vsp",
        # the abbreviated second spelling is field-verified on 8.10 boxes that
        # reject the full one
        paging_disable=("terminal more disable", "term more dis"),
        # VOSS logs in at user EXEC ('>'), where `show interfaces
        # gigabitEthernet ...` and `show lldp ...` do not exist while
        # `show mlt` / `show vlan` do - the mix that makes an unprivileged
        # session look like release variance. A plain mode switch: no separate
        # enable password for the logged-in account.
        privilege_command="enable",
        # `dir` is the second read verb, and it is on VOSS ALONE. Checked
        # against the switch on 2026-12-26 (FEGNS3.9.4.0.0, 5520): `dir ?`
        # offers exactly `-l`, `-r` and a directory path - there is no
        # write-capable sub-option on this platform - and `show dir` does not
        # exist, so free space is not reachable through `show` at all. File
        # operations here are their own commands (`copy`, `delete`, `mkdir`,
        # `rmdir`, `move`) and none of them is `dir`. See docs/decisions/0038.
        read_verbs=frozenset({"show", "dir"}),
        patient_login=False,
        verified=True,
    ),
    Platform.ERS: PlatformProfile(
        platform=Platform.ERS,
        netmiko_device_type="extreme_ers",
        paging_disable=("terminal length 0",),  # no second spelling on BOSS
        privilege_command="enable",
        read_verbs=frozenset({"show"}),
        patient_login=True,
        verified=True,
    ),
    Platform.JUNOS: PlatformProfile(
        platform=Platform.JUNOS,
        netmiko_device_type="juniper_junos",
        # Junos has no `terminal` command. `set cli screen-length 0` is an
        # OPERATIONAL-mode setting for this session only - it does not touch the
        # configuration. It is listed here as an exact literal and `set` is NOT
        # a read verb above, because `set` in configuration mode is the write
        # verb of the platform. A prefix allowlist could not tell those apart;
        # an exact literal can. See docs/decisions/0002.
        paging_disable=("set cli screen-length 0",),
        privilege_command="",  # operational mode already reads everything
        read_verbs=frozenset({"show"}),
        patient_login=False,
        # Junos does not prefix a rejection with '%', so without these its
        # errors would be returned as data (checked 2026-12-07: every form below
        # was MISSED by the shared detector). Anchored at line start - see the
        # field's docstring for the `Input errors:` trap.
        error_markers=("error:", "unknown command", "syntax error"),
        verified=False,  # doc-derived: no Junos capture in this estate yet
    ),
}

PROFILES: Mapping[Platform, PlatformProfile] = MappingProxyType(_PROFILES)
"""Every profile, read-only. Keyed by platform."""


def profile_for(platform: Platform) -> PlatformProfile:
    """The profile for `platform`.

    Raises `KeyError` for a platform with no profile - loudly, on purpose: a
    silent fallback to another platform's profile would send another
    platform's commands.
    """
    return PROFILES[platform]


def setup_commands(platform: Platform) -> tuple[str, ...]:
    """Every command this library itself may send to set a session up.

    The complete, closed answer: the privilege command (where the platform has
    one) and every paging spelling, fallbacks included. A `--dry-run` style
    preview seeds this so its published list is the whole truth and not the
    happy path's subset.
    """
    profile = profile_for(platform)
    privilege = (profile.privilege_command,) if profile.privilege_command else ()
    return (*privilege, *profile.paging_disable)
