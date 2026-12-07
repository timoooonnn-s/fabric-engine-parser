"""The read-only guard: the one gate every command this library sends goes through.

Every tool in this estate promises its users that it only ever reads. This
module is the single place that guarantees it, for all of them. It is deliberately
the most paranoid file in the library.

The guarantee is built from two separate rules, because the old prefix allowlist
conflated them and that is where it leaked:

1. **A caller's command must be a read.** Its first word has to be in the
   platform's `read_verbs` - today exactly `show`, on every platform. Not a
   prefix test: `startswith("show")` also accepts `showsomethingelse`, and the
   old list needed a `"term "` entry with a trailing space to stop
   `terminal`-anything from passing.

2. **A session-setup command is an exact literal this library owns.** `enable`,
   `terminal more disable`, `set cli screen-length 0` - the complete list is
   `platforms.setup_commands()`. They are not reachable through rule 1, because
   `enable`, `terminal` and `set` are not read verbs. A caller therefore cannot
   send them at all, by accident or on purpose.

Rule 2 is what makes Junos safe. Junos needs `set cli screen-length 0` to turn
paging off, and `set` in configuration mode is the platform's *write* verb. As a
prefix, `set` would open the whole configuration tree. As one exact literal in a
closed tuple, it opens nothing.

## Why a caller cannot widen this

* `read_verbs` is a `frozenset` on a frozen, slotted dataclass, in a
  `MappingProxyType`.
* No function here takes an "also allow" argument. There is no escape hatch,
  no `force=`, no `strict=False`. Adding a verb means editing
  `platforms.py` in this repository, with a decision record, after someone
  has checked that verb against that platform's manual.
* `BaseRunner.run` calls `read_only_command` on the exact text it is about to
  send, for *every* runner - live, replayed and preview. A consumer that calls
  `runner.run("configure terminal")` is refused here, before any transport
  exists. That is the change from switch-migrator, where the guard only checked
  configuration overrides and a collector could have called `run()` with
  anything.

## A verb is not read-only just because it reads on one platform

netmapper's first implementation allowlisted `diagnose`, which is a read on
some gear and a full write surface on FortiGate (`diagnose debug`,
`diagnose hardware`, `diagnose sys`). `read_verbs` is per platform for exactly
this reason, and `tests/test_read_only_guard.py` pins `diagnose` as refused
everywhere. The same trap sits under `test`, `clear`, `request`, `execute`,
`monitor` and `set`.
"""

from __future__ import annotations

import re

from fabric_weft.session.errors import NotReadOnly
from fabric_weft.session.platforms import PROFILES, Platform, profile_for, setup_commands

_SLUG_RUN = re.compile(r"[^a-z0-9]+")

COMMAND_SEPARATORS = ("\n", "\r", ";")
"""What can carry a SECOND command past the first.

The verb check looks at the first word only, so anything that can append
another command has to be refused outright - netmiko would send the rest of the
line to the device unchecked.
"""

SHELL_METACHARACTERS = ("|", "&", "`", "$", ">", "<", "\\", "\x00")
"""Refused outright, even though no `show` command of ours uses them.

`|` is the one that matters. It looks like a harmless display filter, and on
Junos `show configuration | save /var/tmp/x` writes a file on the device. The
rest are refused because no read in this estate needs them and a redirect or a
substitution is the shape an escape takes.
"""

COMMON_READ_VERBS: frozenset[str] = frozenset.intersection(
    *(profile.read_verbs for profile in PROFILES.values())
)
"""The verbs every platform allows - what a platform-agnostic runner checks against.

An intersection, never a union: a guard that does not know the platform must be
at least as strict as the strictest platform, never as loose as the loosest.
"""


def command_slug(command: str) -> str:
    """A filename-safe key for a command, shared by capture and replay.

    `show interfaces gigabitEthernet state` becomes
    `show_interfaces_gigabitethernet_state`, which is why a capture replays
    without any translation step.
    """
    return _SLUG_RUN.sub("_", command.lower()).strip("_")


def read_only_command(
    command: str, platform: Platform | None = None, what: str = "a command"
) -> str:
    """`command`, stripped, once it is proved to be a single read-only command.

    `platform` narrows the allowed verbs to that platform's; `None` uses the
    verbs every platform allows, which is never wider than any one platform's.
    `what` names the source in the message - a configuration key, a catalogue
    entry, or the device whose runner was asked.

    Raises `NotReadOnly` with a message that says which rule was broken.
    Returns the command so it can be used inline: the value that comes back is
    the only one that should ever be sent.
    """
    text = command.strip()
    if not text:
        raise NotReadOnly(f"{what} is empty")

    for separator in COMMAND_SEPARATORS:
        if separator in text:
            raise NotReadOnly(
                f"{what} holds more than one command ({text!r}) - it must be a single "
                f"read-only command, so it may not contain a newline or ';'. Only the "
                f"first word is checked for being a read; the rest would be sent "
                f"unchecked."
            )
    for meta in SHELL_METACHARACTERS:
        if meta in text:
            raise NotReadOnly(
                f"{what} holds {meta!r} ({text!r}) - refused. No read in this estate "
                f"needs a pipe, a redirect or a substitution, and on Junos "
                f"'show ... | save <file>' writes a file on the device."
            )

    verbs = COMMON_READ_VERBS if platform is None else profile_for(platform).read_verbs
    verb = text.split()[0].casefold()
    if verb not in verbs:
        allowed = ", ".join(f"'{v}'" for v in sorted(verbs))
        where = "any platform" if platform is None else f"platform '{platform}'"
        raise NotReadOnly(
            f"{what} = {text!r} does not start with a read verb - {where} allows "
            f"{allowed}. Session setup ('enable', the paging command) is sent by "
            f"the session layer itself and is not something a caller may ask for; any "
            f"other verb would have to be added to that platform's profile, which "
            f"is a reviewed change to fabric-weft and not a per-call option."
        )
    return text


def is_setup_command(command: str, platform: Platform) -> bool:
    """Whether `command` is one of the exact session-setup literals for `platform`.

    The internal counterpart of `read_only_command`: `SshRunner` checks every
    setup command it sends against this, so even a bug inside this library
    cannot put an arbitrary string on the wire during session setup.
    """
    return command.strip() in setup_commands(platform)


def setup_command(command: str, platform: Platform) -> str:
    """`command`, once it is proved to be a session-setup literal for `platform`."""
    text = command.strip()
    if not is_setup_command(text, platform):
        raise NotReadOnly(
            f"{text!r} is not a session-setup command for platform '{platform}'. "
            f"The complete list is {setup_commands(platform)}."
        )
    return text


def check_overrides(overrides: dict[str, str], what: str = "commands") -> dict[str, str]:
    """Validated command-spelling overrides, ready to hand to a runner.

    A tool lets an operator remap a command (`'show mlt': 'show mlt all'`) for a
    release that spells it differently. Each replacement goes through the same
    gate as everything else, so the read-only claim survives operator
    configuration. Validated here, at load, so a bad value is a configuration
    error at start-up rather than one device's failure much later - and
    validated again at the choke point, because a caller can also build the
    mapping in code.

    The session-setup commands cannot be remapped. They are this library's, and
    an override of `enable` whose replacement happened to be a valid read would
    otherwise have quietly left the session unprivileged for the whole run.
    """
    checked: dict[str, str] = {}
    for original, replacement in overrides.items():
        key = str(original).strip()
        owner = next((p for p in PROFILES if is_setup_command(key, p)), None)
        if owner is not None:
            raise NotReadOnly(
                f"{what}['{key}'] remaps {key!r}, which is a session-setup command "
                f"the session layer sends itself on platform '{owner}'. Only the commands a "
                f"tool asks for can be remapped; session setup is not one of them."
            )
        checked[key] = read_only_command(str(replacement), what=f"{what}['{key}']")
    return checked
