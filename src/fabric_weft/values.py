"""Converters from the raw text of one table cell to a Python value.

Every converter raises `ValueError` on input it does not understand. The parser
then reports the whole line as skipped (or raises `ParseError` in strict mode),
so an unknown value never turns silently into a wrong one.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import TypeVar

# Placeholders Fabric Engine prints for "no value".
_EMPTY_MARKERS = frozenset({"", "-", "--", "n/a", "none"})
# What a column prints when there is no value and the WORDS above would be a
# legitimate one: nothing, or a run of dashes. See `free_text`.
_BLANK_TEXT = re.compile(r"[-\s]*")

_TRUE_WORDS = frozenset({"true", "enable", "enabled", "up", "yes"})
_FALSE_WORDS = frozenset({"false", "disable", "disabled", "down", "no"})

# slot/port, slot/port/sub-port (channelized), or slot/sN - the INSIGHT port, an
# internal port to the on-box Insight VM that a VSP-7520 on 9.4.2.0 prints as a
# row of its own in all five tables of `show lacp interface`. Without it that
# row matched nothing, which in strict mode lost the WHOLE command on every box
# that has one (production VSP-7520, 9.4.2.0). This library reports what the
# switch printed; whether an insight port is a port worth planning around is the
# consumer's call - switch-migrator drops it from a port list on purpose.
# A pattern string, for use inside row patterns.
PORT = r"\d+/(?:s\d+|\d+(?:/\d+)?)"
_PORT = re.compile(PORT)
# The front port in an interface name: 'Port1/1' (IS-IS), 'Port-1/1' (FDB), '1/1' (SPBM FIB).
_INTERFACE_PORT = re.compile(rf"(?:Port-?)?(?P<port>{PORT})")
# '1/1', '1/1-1/4,2/1': a port list as typed after a command.
PORT_LIST = rf"{PORT}(?:-{PORT})?(?:,{PORT}(?:-{PORT})?)*"

# Arguments a command accepts, for `@parser(arguments=...)` - see decision 0011.
#
# NO_ARGUMENTS is for a command whose CLI offers sub-commands and nothing else,
# e.g. `show isis spbm ?` lists ten sub-commands, `|` and `<cr>`, with no value
# token. Without it the bare parser swallows every sub-command that has no
# parser yet and reads a table it was never meant to read, which is the defect
# 0011 was written for. A pattern that cannot match, so only the bare command
# resolves: `find_parser` accepts an empty remainder before consulting this.
NO_ARGUMENTS = r"(?!)"
# A single decimal id, for the commands that take one: `show mlt <1-512>`,
# `show i-sid <1-16777215>`. The range is not enforced here - this says what
# SHAPE of argument the command takes, so that a sub-command name is not
# mistaken for one. The switch rejects an out-of-range id itself.
ID_ARGUMENT = r"\d+"
_MAC_DIGITS = re.compile(r"[0-9a-f]{12}")
# IS-IS system ID 'xxxx.xxxx.xxxx' and SPBM nickname 'x.xx.xx'. Pattern strings, for row patterns.
SYSTEM_ID = r"[0-9a-f]{4}\.[0-9a-f]{4}\.[0-9a-f]{4}"
NICKNAME = r"[0-9a-f]\.[0-9a-f]{2}\.[0-9a-f]{2}"
_SYSTEM_ID = re.compile(SYSTEM_ID)
_NICKNAME = re.compile(NICKNAME)
# Three spellings of the same thing, all seen in the field: '3 day(s), 04:05:06'
# (sys-info uptime), '7d 15:39:06' (an IS-IS adjacency that has been up a week)
# and a bare '00:04:03'. The compact one was missing, so every long-lived
# adjacency in a real estate failed to parse (netmapper 0038).
_DURATION = re.compile(
    r"(?:(?P<days>\d+)\s*(?:d\b|days?(?:\(s\))?)[,\s]*)?(?P<h>\d+):(?P<m>\d\d):(?P<s>\d\d)"
)
# The same shapes, for a parser that has to find the uptime column in a row.
DURATION_CELL = r"(?:\d+\s*(?:d\b|days?(?:\(s\))?)[,\s]*)?\d+:\d\d:\d\d"


def optional(cell: str) -> str | None:
    """Return the cell, or None for a placeholder such as '-', '--', 'N/A' or 'NONE'.

    For a column whose words the SWITCH chooses. A column the operator fills in
    is `free_text`, where `NONE` is a name and not an absence.
    """
    cell = cell.strip()
    return None if cell.lower() in _EMPTY_MARKERS else cell


def free_text(cell: str) -> str | None:
    """A cell holding words somebody chose, as printed, or None when it is blank.

    Only an empty cell and a run of dashes are blank here, because that is what
    Fabric Engine prints in a name column with nothing in it. `optional` also
    reads the WORDS 'none' and 'n/a' as an absence, which is right for a column
    whose vocabulary the switch owns (`TUNNEL: none`) and wrong for one somebody
    typed: an I-SID named NONE, a host named None, or an IP interface named N/A
    would come back with no name at all, and the caller cannot tell that from a
    switch that printed nothing.

    Decision 0005 runs in both directions. An unknown value never turns silently
    into a wrong one - and a value the switch printed plainly never turns into an
    unknown, which is what a name dropped on the way to the record would be.

    A name that is genuinely one dash is still lost; nothing can be done about
    that, because an empty name column prints exactly that. A column that prints
    nothing at all for an absence needs no converter: `name or None` says it.
    """
    cell = cell.strip()
    return None if _BLANK_TEXT.fullmatch(cell) else cell


ValueT = TypeVar("ValueT")


def optional_as(convert: Callable[[str], ValueT], cell: str) -> ValueT | None:
    """Convert the cell, or None for a placeholder: optional_as(mac, '-') -> None."""
    value = optional(cell)
    return None if value is None else convert(value)


def optional_int(cell: str) -> int | None:
    return optional_as(int, cell)


def flag(cell: str) -> bool:
    """'true'/'enable'/'up' -> True, 'false'/'disable'/'down' -> False."""
    word = cell.strip().lower()
    if word in _TRUE_WORDS:
        return True
    if word in _FALSE_WORDS:
        return False
    raise ValueError(f"not a true/false value: {cell!r}")


def mac(cell: str) -> str:
    """Normalise any common MAC notation to lower-case 'aa:bb:cc:dd:ee:ff'."""
    digits = re.sub(r"[:.\-]", "", cell.strip().lower())
    if not _MAC_DIGITS.fullmatch(digits):
        raise ValueError(f"not a MAC address: {cell!r}")
    return ":".join(digits[i : i + 2] for i in range(0, 12, 2))


def int_list(cell: str) -> tuple[int, ...]:
    """'174 695 696' -> (174, 695, 696); empty -> ()."""
    return tuple(int(token) for token in cell.split())


# a range wider than this is a misread cell, not a list of ids: the widest flat
# id space Fabric Engine has is the VLAN one, 1-4094
_ID_RANGE_LIMIT = 4096


def id_list(cell: str) -> tuple[int, ...]:
    """A list of flat numeric ids, ranges expanded, in the order printed.

    '401'            -> (401,)
    '401-402,405'    -> (401, 402, 405)
    '401 402'        -> (401, 402)
    '-', 'NONE', ''  -> ()

    For MLT ids, VLAN ids and I-SIDs - the id spaces that are a single flat
    number. Nothing is guessed, which is what separates this from a PORT range
    (`ports` and decision 0020): '1/17/1-1/18/4' needs a channel count the
    output does not print, while '401-402' can only mean 401 and 402.

    Raises on a descending or absurdly wide range rather than returning
    something plausible, so a cell that was cut in the wrong place is reported
    instead of turning into ids nobody configured.
    """
    found: list[int] = []
    for group in cell.split():
        for chunk in group.split(","):
            if optional(chunk) is None:
                continue
            low, dash, high = chunk.strip().partition("-")
            if not low.isdigit() or (dash and not high.isdigit()):
                raise ValueError(f"not a numeric id or range: {chunk!r}")
            first, last = int(low), int(high) if dash else int(low)
            if last < first:
                raise ValueError(f"id range counts down: {chunk!r}")
            if last - first >= _ID_RANGE_LIMIT:
                raise ValueError(f"id range too wide to be a list of ids: {chunk!r}")
            found.extend(range(first, last + 1))
    return tuple(found)


def ports(cell: str, *, guess_channels: bool = False) -> tuple[str, ...]:
    """Expand a Fabric Engine port list into single ports.

    '1/1-1/3,1/10'   -> ('1/1', '1/2', '1/3', '1/10')
    '1/17/1-1/17/4'  -> ('1/17/1', '1/17/2', '1/17/3', '1/17/4')
    'NONE', '-', ''  -> ()

    `guess_channels` decides what happens to a channelized range that crosses
    PARENT ports, such as '1/17/1-1/18/4', where the number of channels per
    port is not printed anywhere in the output:

    * False (the default) - raise, so the line is reported as skipped and no
      port is invented. Right for a list of MLT MEMBERS: an invented member is
      a leg the next check looks for and does not find, which fakes a degraded
      MLT on the one comparison that says whether a re-patched link came back.
    * True - take the range's own last sub-port as the channel count. Right for
      a list of VLAN or I-SID MEMBERSHIP, which every consumer joins against
      the real port table: a port that does not exist is dropped on that join,
      while a port left OUT silently loses its VLAN.

    A range within one parent port needs no guess either way, and a range
    across slots is always rejected. See
    docs/decisions/0020-channel-guessing-is-the-callers-choice.md.
    """
    if optional(cell) is None:
        return ()
    expanded: list[str] = []
    for chunk in filter(None, cell.strip().split(",")):
        first, _, last = chunk.partition("-")
        expanded.extend(
            _port_range(first, last, guess_channels=guess_channels) if last else (port(first),)
        )
    return tuple(expanded)


def port_of(interface: str) -> str | None:
    """The front port an interface name refers to, None for anything else.

    'Port1/1', 'Port-1/1', '1/1' -> '1/1'; 'Port-cpp', 'cpp', 'Mlt2' -> None. Other
    interface kinds keep their name in the record until a capture shows their form.
    """
    found = _INTERFACE_PORT.fullmatch(interface.strip())
    return found["port"] if found else None


def port(cell: str) -> str:
    """Validate a single port such as '1/1' or '1/17/2'."""
    cell = cell.strip()
    if not _PORT.fullmatch(cell):
        raise ValueError(f"not a port: {cell!r}")
    return cell


def _port_range(first: str, last: str, *, guess_channels: bool = False) -> list[str]:
    start = [int(part) for part in port(first).split("/")]
    end = [int(part) for part in port(last).split("/")]
    if len(start) != len(end) or start[0] != end[0] or start > end:
        raise ValueError(f"port range cannot be expanded: {first}-{last}")
    slot = start[0]
    if len(start) == 2:
        return [f"{slot}/{port}" for port in range(start[1], end[1] + 1)]
    if start[1] == end[1]:
        # one parent port: its channels are both printed, nothing is guessed
        return [f"{slot}/{start[1]}/{sub}" for sub in range(start[2], end[2] + 1)]
    if not guess_channels:
        raise ValueError(
            f"port range {first}-{last} crosses parent ports and the number of "
            f"channels per port is not printed; this caller does not guess it"
        )
    # Several parent ports, and the channel count is nowhere in the output: the
    # range's own last sub-port is taken as the count (decision 0020).
    channels = end[2]
    if start[2] > channels:
        raise ValueError(f"port range cannot be expanded: {first}-{last}")
    return [
        f"{slot}/{parent}/{sub}"
        for parent in range(start[1], end[1] + 1)
        for sub in range(
            start[2] if parent == start[1] else 1,
            (end[2] if parent == end[1] else channels) + 1,
        )
    ]


def timestamp(cell: str, layout: str = "%m/%d/%y %H:%M:%S") -> datetime | None:
    """Parse a switch timestamp (no time zone information is printed)."""
    value = optional(cell)
    return None if value is None else datetime.strptime(value, layout)


def duration(cell: str) -> timedelta:
    """'3 day(s), 04:05:06', '7d 15:39:06' or '00:04:03' -> timedelta."""
    found = _DURATION.fullmatch(cell.strip())
    if found is None:
        raise ValueError(f"not a duration: {cell!r}")
    return timedelta(
        days=int(found["days"] or 0),
        hours=int(found["h"]),
        minutes=int(found["m"]),
        seconds=int(found["s"]),
    )


def system_id(cell: str) -> str:
    """Validate an IS-IS system ID such as '0c91.dc31.0084' (kept as printed, decision 0004)."""
    cell = cell.strip()
    if not _SYSTEM_ID.fullmatch(cell):
        raise ValueError(f"not a system ID: {cell!r}")
    return cell


def nickname(cell: str) -> str | None:
    """Validate an SPBM nickname such as '0.00.12'. Empty (no nickname) -> None."""
    value = optional(cell)
    if value is not None and not _NICKNAME.fullmatch(value):
        raise ValueError(f"not an SPBM nickname: {cell!r}")
    return value
