"""The configuration: `show running-config` (decisions 0014, 0016)."""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from fabric_weft.output import Output
from fabric_weft.registry import parser


@dataclass(frozen=True, slots=True)
class ConfigCommand:
    """One configuration command, exactly as printed, with where it stands."""

    section: str | None  # the '# ... #' block above it, e.g. 'ISIS SPBM CONFIGURATION'
    context: str | None  # the line that opened its context, e.g. 'router isis'; None at top level
    command: str


# Commands that open a context, closed again by `exit` (decision 0016). Fabric Engine
# prints no indentation, so only the command itself says that it opens a context.
# From the 9.4 captures; a context opener not in this list shows up as a reported
# "'exit' without a context to close", never as a silent misread.
_OPENER = re.compile(
    r"interface \S+ \S+"
    r"|router (?:isis|ospf|rip|bgp|bfd|vrrp|vrf \S+)"
    r"|mgmt (?:oob|clip|vlan \d+)"
    r"|i-sid \d+ elan(?:-transparent)?"
    r"|application"
)
# `config terminal` again inside the body: the dump stepped out of config mode to
# print one operational command and came back (see `_steps_out_of_config_mode`).
_RE_ENTER_CONFIG = re.compile(r"config(?:ure)? terminal")
# how far to look for it. The one capture that does this has a single command in
# between; a wider window would start mistaking an unknown context for this shape.
_LOOKAHEAD = 4


def _is_comment(text: str) -> bool:
    return text.startswith("#")


def _commands_after(lines: Sequence[str], index: int) -> Iterator[str]:
    """The command lines after `index`, blanks and comments left out."""
    for line in lines[index + 1 :]:
        text = line.strip()
        if text and not _is_comment(text):
            yield text


def _steps_out_of_config_mode(lines: Sequence[str], index: int) -> bool:
    """True when the `exit` at `index` leaves config mode and comes straight back.

    `show running-config verbose` prints one operational command that way:

        no energy-saver enable
        exit
        energy-saver deactivate      <- not a configuration command
        configure terminal           <- and back in

    Any other `exit` with no context open is a context opener this parser does not
    know. That stays reported, which is how `_OPENER` is extended (0016): the four
    missing from it until 2026-12-01 - `router bfd`, `router vrrp`, `application`
    and this - were all found by that report on one verbose capture.
    """
    for position, text in enumerate(_commands_after(lines, index)):
        if _RE_ENTER_CONFIG.fullmatch(text):
            return True
        if position >= _LOOKAHEAD or text == "exit" or _OPENER.fullmatch(text):
            return False
    return False


def _section_name(lines: Sequence[str], index: int) -> str | None:
    """'# NAME' between two lines that are only '#' -> 'NAME'."""
    text = lines[index].strip()
    if not text.startswith("# ") or index == 0 or index + 1 >= len(lines):
        return None
    if lines[index - 1].strip() == "#" and lines[index + 1].strip() == "#":
        return text[1:].strip()
    return None


@parser("show running-config")
def parse_running_config(output: Output) -> Iterator[ConfigCommand]:
    """`show running-config` -> one ConfigCommand per command, in the order printed."""
    lines = output.lines
    try:
        start = lines.index("config terminal") + 1
    except ValueError:
        output.skip("", "no 'config terminal' line")
        return
    end = next((index for index in range(start, len(lines)) if lines[index] == "end"), None)
    if end is None:
        output.skip("", "no 'end' line: the output looks cut off")
        end = len(lines)
    body = lines[start:end]

    section: str | None = None
    context: str | None = None
    for index, line in enumerate(body):
        text = line.strip()
        if not text:
            continue
        if _is_comment(text):
            if context is not None:
                output.skip(line, f"context {context!r} is not closed by 'exit'")
                context = None
            section = _section_name(body, index) or section
            continue
        if _RE_ENTER_CONFIG.fullmatch(text):
            context = None          # back in config mode; not a command of its own
            continue
        if text == "exit":
            if context is None and not _steps_out_of_config_mode(body, index):
                output.skip(line, "'exit' without a context to close")
            context = None
            continue
        if _OPENER.fullmatch(text):
            # An opener while a context is open SWITCHES context, exactly as it does
            # when you type it at the CLI. `show running-config verbose` prints both
            # shapes of that, and neither has an `exit` in it (0025):
            #
            #     interface Vlan 1                  interface gigabitEthernet 1/1
            #     no ip bfd                         ip dhcp-snooping untrusted
            #     interface vlan 1    <- restated   interface gigabitEthernet 1/2
            #     no ip igmp proxy                  ip dhcp-snooping untrusted
            #     exit                <- once       ... 26 ports, then one `exit`
            #
            # The line is still yielded, because every command the switch printed is
            # a record (0014). A context restated in another case keeps its first
            # spelling, so one context stays one key for whoever groups by it.
            if context is None or text.lower() != context.lower():
                context = text
            yield ConfigCommand(section, None, text)
            continue
        yield ConfigCommand(section, context, text)
    if context is not None:
        output.skip("", f"context {context!r} is not closed by 'exit'")
