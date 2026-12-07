"""Juniper Junos: three operational commands, read from the vendor's own samples.

**The evidence here is documentation, not hardware.** No Junos box in this
estate has been read through this library; the fixtures in
`tests/fixtures/junos-doc-derived*/` are the sample output printed on Juniper's
CLI reference pages, copied character for character, and the folder's README
names the page each block came from. That is the same standing as
`Platform.JUNOS` itself (decision 0031) and as `doc-derived-9.x`: shipped,
labelled, and replaced by the first real capture.

So the scope is deliberately narrow. Three commands, chosen because each one
answers a question a network map asks and because each one has a documented
sample behind it:

* `show version` - who this box is and what it runs;
* `show interfaces terse` - every interface, its state, its addresses, and
  which aggregate a member port belongs to;
* `show lldp neighbors` - what it is actually cabled to.

What is NOT here: `show route`, `show chassis hardware`, `show lacp
interfaces`, anything in configuration mode. `show route` in particular was
left out on purpose - the documented samples for it are almost all MPLS, MVPN
and `extensive` variants rather than a plain multi-table listing, and a parser
for a routing table is the wrong thing to write against documentation when the
same box prints tens of thousands of prefixes.

Like `ers.py`, **none of these parsers is in the command registry** (decision
0032): `show version` and `show interfaces terse` would both have to share
`parse()` with a Fabric Engine spelling, and a caller that knows it is talking
to a Junos box imports the parser it wants.

Two Junos shapes to know when reading the code below. Operational output is
printed as `Key: value` lines or as a space-aligned table, never with Fabric
Engine's `=====` title blocks or its long dashed rule - so nothing here goes
through `tables.split_tables`. And a `show interfaces terse` row may be
followed by CONTINUATION lines carrying further addresses of the same
interface, which is why that parser gathers an interface and its continuations
before building a record.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from fabric_weft.output import Output
from fabric_weft.registry import parser
from fabric_weft.tables import Columns
from fabric_weft.values import flag, free_text, optional

# `user@host> show version` - the echo of the command, when the session kept it.
PROMPT_ECHO = re.compile(r"^\s*\S+@\S+\s*[>#]\s*\S.*$")

# ------------------------------------------------------------------ show version


@dataclass(frozen=True, slots=True)
class JunosVersion:
    """`show version`: the three facts an inventory wants, from its header fields.

    The package list under the header - 'JUNOS OS Kernel 64-bit [2024...]', one
    line per installed package - is not read. It is a software bill of materials,
    nothing on a network map asks about it, and on some platforms it runs to
    sixty lines.
    """

    host_name: str
    model: str
    release: str | None  # the 'Junos:' field: '24.2I-20240219_dev_common.0.0827'
    family: str | None  # the 'Family:' field: 'junos', 'junos-es'. Junos 24.4R1 and up


@parser("show version", register=False)
def parse_junos_version(output: Output) -> Iterator[JunosVersion]:
    """`show version` on Junos -> one JunosVersion.

    The fields come from `split_sections`'s unnamed section, which keeps every
    `Key: value` line and ignores the rest - so the package lines, which carry
    no colon, cost nothing here.
    """
    fields = output.section("", required=False) or {}
    if "Hostname" not in fields and "Junos" not in fields:
        output.skip("", "no Hostname or Junos field")
        return

    def build(found: dict[str, str]) -> JunosVersion:
        return JunosVersion(
            host_name=found.get("Hostname", "").strip(),
            model=found.get("Model", "").strip(),
            release=optional(found.get("Junos", "")),
            family=optional(found.get("Family", "")),
        )

    yield from output.build_each([fields], build)


# --------------------------------------------------------- show interfaces terse


@dataclass(frozen=True, slots=True)
class JunosInterface:
    """One interface of `show interfaces terse`, with its continuation lines folded in.

    Junos prints a physical interface and each of its logical units as separate
    rows (`ge-0/0/1` and `ge-0/0/1.0`), and this keeps them separate too: the
    physical row carries the state, the logical row carries the addresses. The
    name is kept exactly as printed, because `.0` is part of what a neighbour's
    LLDP will call it.
    """

    interface: str
    admin_up: bool
    link_up: bool
    protocols: tuple[str, ...]  # as printed: ('inet',), ('inet', 'iso', 'inet6'), ('aenet',)
    addresses: tuple[str, ...]  # local addresses as printed, prefix length kept
    remote: str | None
    """What stands after `-->` on the interface's own row.

    Two different things wear this spelling, and the protocol says which:
    with `aenet` it is the AGGREGATE this port is a member of (`reth0.0`,
    `ae31.0`), and with `inet` it is the remote end of a point-to-point link
    (`0/0` on an unnumbered one). Reported as printed either way - deciding
    which it is belongs to a caller that knows what it asked for.
    """


_TERSE_LABELS = ("Interface", "Admin", "Link", "Proto", "Local", "Remote")
_ARROW = "-->"


@parser("show interfaces terse", register=False)
def parse_junos_interfaces_terse(output: Output) -> Iterator[JunosInterface]:
    """`show interfaces terse` on Junos -> one JunosInterface per printed interface.

    Split on whitespace rather than cut by column offset: no cell in this table
    can contain a space, every column after LINK is empty on an interface with
    no family configured, and a long interface name pushes the rest of its row
    right - which is exactly the case offsets get wrong.
    """
    rows = _terse_rows(output)
    if rows is None:
        return

    def build(row: tuple[str, list[list[str]]]) -> JunosInterface:
        line, continuations = row
        tokens = line.split()
        if len(tokens) < 3:
            raise ValueError("an interface row needs a name, Admin and Link")
        protocols: list[str] = []
        addresses: list[str] = []
        remote: str | None = None
        for index, group in enumerate([tokens[3:], *continuations]):
            found, rest = _family_of(group)
            if found is not None:
                protocols.append(found)
            values, arrow = _addresses_of(rest)
            addresses.extend(values)
            if index == 0:
                remote = arrow
        return JunosInterface(
            interface=tokens[0],
            admin_up=flag(tokens[1]),
            link_up=flag(tokens[2]),
            protocols=tuple(protocols),
            addresses=tuple(addresses),
            remote=remote,
        )

    yield from output.build_each(rows, build)


# A family name is a word of lower-case letters and digits ('inet', 'inet6',
# 'iso', 'tnp', 'aenet', 'mpls', 'multiservice', 'eth-switch'), and it is the
# only thing that can stand in the PROTO column.
_FAMILY = re.compile(r"[a-z][a-z0-9-]*")


def _family_of(tokens: list[str]) -> tuple[str | None, list[str]]:
    """The family this group of tokens begins with, if it begins with one."""
    if tokens and _FAMILY.fullmatch(tokens[0]):
        return tokens[0], tokens[1:]
    return None, tokens


def _addresses_of(tokens: list[str]) -> tuple[list[str], str | None]:
    """The local addresses in a group, and whatever stood after its `-->`."""
    if _ARROW in tokens:
        at = tokens.index(_ARROW)
        remote = tokens[at + 1] if at + 1 < len(tokens) else None
        return tokens[:at], remote
    return list(tokens), None


def _terse_rows(output: Output) -> list[tuple[str, list[list[str]]]] | None:
    """Each interface row with the continuation lines that belong to it.

    A continuation line is indented: `show interfaces terse` prints an
    interface's second and later addresses with the name column left blank. An
    indented line before any interface row is reported rather than attached to
    something arbitrary.
    """
    rows: list[tuple[str, list[list[str]]]] = []
    header: str | None = None
    for line in output.lines:
        if not line.strip() or PROMPT_ECHO.match(line):
            continue
        if header is None:
            if all(label in line for label in ("Interface", "Admin", "Link")):
                header = line
            else:
                output.skip(line, "above the interface table's header")
            continue
        if line[0].isspace():
            if not rows:
                output.skip(line, "a continuation line before any interface")
                continue
            rows[-1][1].append(line.split())
            continue
        rows.append((line, []))
    if header is None:
        output.skip("", "no table with the columns Interface Admin Link")
        return None
    return rows


# --------------------------------------------------------- show lldp neighbors


@dataclass(frozen=True, slots=True)
class JunosLldpNeighbor:
    """One row of `show lldp neighbors`: a neighbour as Junos summarises it."""

    local_interface: str
    parent_interface: str | None  # the aggregate the local interface belongs to
    chassis_id: str  # as printed - usually a MAC, and normalising it is the caller's call
    port_info: str | None
    """What the neighbour calls the far end.

    Juniper documents this as "the port identifier or the port description",
    so it is one or the other and nothing here can tell which: `xe-0/0/0.0` on
    one box, `512` on the next, and a description somebody typed on the third.
    Kept as printed, spaces and all - which is why this table is cut by column
    offset and not split on whitespace.
    """
    system_name: str | None  # 'host name and domain name', per Juniper's field list


_LLDP_LABELS = ("Local Interface", "Parent Interface", "Chassis Id", "Port info", "System Name")


@parser("show lldp neighbors", register=False)
def parse_junos_lldp_neighbors(output: Output) -> Iterator[JunosLldpNeighbor]:
    """`show lldp neighbors` on Junos -> one record per neighbour row."""
    header: str | None = None
    rows: list[str] = []
    for line in output.lines:
        if not line.strip() or PROMPT_ECHO.match(line):
            continue
        if header is None:
            if all(label in line for label in ("Local Interface", "Chassis Id")):
                header = line
            else:
                output.skip(line, "above the neighbour table's header")
            continue
        rows.append(line)
    if header is None:
        output.skip("", "no table with the columns Local Interface Chassis Id")
        return
    columns = Columns.locate(header, *_LLDP_LABELS)

    def build(line: str) -> JunosLldpNeighbor:
        cells = columns.cut(line)
        if not cells[0]:
            raise ValueError("no local interface")
        return JunosLldpNeighbor(
            local_interface=cells[0],
            parent_interface=free_text(cells[1]),
            chassis_id=cells[2],
            port_info=free_text(cells[3]),
            system_name=free_text(cells[4]),
        )

    yield from output.build_each(rows, build)
