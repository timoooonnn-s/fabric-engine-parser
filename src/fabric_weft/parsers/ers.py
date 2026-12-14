"""ERS / BOSS stackables: a second OS family, read by its own parsers.

BOSS is not Fabric Engine with different words. It prints no `=====` title
blocks and no long dashed rule, so `tables.split_tables` finds no table in any
of its output at all; its separator is one short run of dashes per column
(`----  -----  ------`), which is why these parsers locate their columns with
`Columns.locate` against the header line and cut by offset. Ports are flat
(`49`) or unit-qualified (`2/7`), never `slot/port`, so `values.ports` does not
apply either - `ers_ports` below is this family's own expander.

**These parsers are NOT in the command registry** (decision 0032). Three of the
five commands here are spelled exactly like a Fabric Engine command with
different output under it - `show sys-info`, `show mlt`, `show lldp neighbor` -
and the registry is keyed on command text alone, so `parse("show mlt", text)`
cannot be right for both families. A caller that knows which family it is
talking to imports the parser it wants, which is what every consumer of this
library already does.

Evidence: real work captures of production ERS switches, in
`tests/fixtures/ers-7.9-work/`. What has no capture is not parsed: there is no
VLAN, MAC-table, SMLT, SLT or LACP reader here, and no reading of
`show running-config` (a BOSS config prints RADIUS keys and SNMP communities in
the clear, which is not output to route through a tool that writes artifacts
people mail around).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta

from fabric_weft.output import Output
from fabric_weft.registry import parser
from fabric_weft.tables import TEXT, TOKEN, Columns
from fabric_weft.values import duration, flag, free_text, mac, optional, optional_int

# A BOSS port: '49' on a standalone box, '2/7' on a stack.
PORT = r"\d+(?:/\d+)?"
_PORT = re.compile(PORT)
_NO_PORTS = frozenset({"", "-", "none"})


def ers_port(cell: str) -> str:
    """Validate one BOSS port: '49', '2/7'. Anything else raises."""
    text = cell.strip()
    if not _PORT.fullmatch(text):
        raise ValueError(f"not a BOSS port: {cell!r}")
    return text


def ers_ports(cell: str) -> tuple[str, ...]:
    """Expand a BOSS port list, in the order printed.

    '49-50'        -> ('49', '50')
    '1-3,7'        -> ('1', '2', '3', '7')
    '1/1-1/3'      -> ('1/1', '1/2', '1/3')
    '1/1-3'        -> ('1/1', '1/2', '1/3')   the unit is carried over
    'NONE', '', '-'-> ()

    A range that crosses stack units ('1/24-2/4') raises: how many ports unit 1
    has is nowhere in the output, so expanding it would invent members. Same
    reasoning as `values.ports` and decision 0020 - the caller gets a skipped
    line, never a port nobody configured.
    """
    if cell.strip().lower() in _NO_PORTS:
        return ()
    expanded: list[str] = []
    for chunk in filter(None, (part.strip() for part in cell.split(","))):
        first, dash, last = chunk.partition("-")
        if not dash:
            expanded.append(ers_port(first))
            continue
        unit, _, low = ers_port(first).rpartition("/")
        last_unit, _, high = last.strip().rpartition("/")
        if last_unit and last_unit != unit:
            raise ValueError(f"port range crosses stack units: {chunk!r}")
        if not high.isdigit() or int(high) < int(low):
            raise ValueError(f"not a BOSS port range: {chunk!r}")
        prefix = f"{unit}/" if unit else ""
        expanded.extend(f"{prefix}{number}" for number in range(int(low), int(high) + 1))
    return tuple(expanded)


# ------------------------------------------------------------------ show sys-info


@dataclass(frozen=True, slots=True)
class ErsSysInfo:
    """Who a BOSS switch is, from the SNMP fields `show sys-info` prints."""

    sys_name: str
    description: str  # sysDescr as printed, first line only
    model: str  # 'Ethernet Routing Switch 5952GTS', the words before 'HW:'
    hardware_version: str | None  # HW:
    firmware_version: str | None  # FW:
    release: str | None  # SW: - the software version, which is what operators mean
    uptime: timedelta
    contact: str | None
    location: str | None
    object_id: str | None  # sysObjectID: identifies the model over SNMP
    resets: int | None  # sysNumberOfResets


# 'Ethernet Routing Switch 5952GTS HW:02 FW:6.6.5.6 SW:v7.6.9.012'. The labelled
# parts are optional and in no guaranteed order; whatever stands before the first
# of them is the model.
_SYS_DESCR_PART = re.compile(r"\b(?P<label>HW|FW|SW):\s*(?P<value>\S+)")


@parser("show sys-info", register=False)
def parse_ers_sys_info(output: Output) -> Iterator[ErsSysInfo]:
    """`show sys-info` on ERS/BOSS -> one ErsSysInfo.

    BOSS prints a flat list of `sysX : value` lines with no section header, so
    the fields come from `split_sections`'s unnamed section. The key spellings
    are the switch's (`sysDescr`, `sysUpTime`), kept as printed like everywhere
    else in this library.
    """
    fields = output.section("", required=False) or {}
    if not any(_field(fields, key) is not None for key in ("sysDescr", "sysName", "sysUpTime")):
        output.skip("", "no sysDescr, sysName or sysUpTime field")
        return

    def build(found: dict[str, str]) -> ErsSysInfo:
        descr = (_field(found, "sysDescr") or "").strip()
        uptime = _field(found, "sysUpTime")
        labelled = {part["label"]: part["value"] for part in _SYS_DESCR_PART.finditer(descr)}
        first = _SYS_DESCR_PART.search(descr)
        return ErsSysInfo(
            sys_name=(_field(found, "sysName") or "").strip(),
            description=descr,
            model=(descr[: first.start()] if first else descr).strip(),
            hardware_version=labelled.get("HW"),
            firmware_version=labelled.get("FW"),
            release=labelled.get("SW"),
            uptime=duration(uptime) if uptime else timedelta(),
            contact=free_text(_field(found, "sysContact") or ""),
            location=free_text(_field(found, "sysLocation") or ""),
            object_id=optional(_field(found, "sysObjectID") or ""),
            resets=optional_int(_field(found, "sysNumberOfResets") or ""),
        )

    yield from output.build_each([fields], build)


def _field(fields: dict[str, str], key: str) -> str | None:
    """A `sysX` field, found case-insensitively: releases differ on the capital."""
    wanted = key.lower()
    return next((value for name, value in fields.items() if name.lower() == wanted), None)


# ---------------------------------------------------------------- show interfaces


@dataclass(frozen=True, slots=True)
class ErsInterface:
    """One row of `show interfaces`: a front port and what it is doing."""

    port: str
    trunk_id: int | None  # the MLT it is a member of, when it is in one
    admin_up: bool
    oper_up: bool | None  # 'Oper': None when the column is blank
    link_up: bool | None  # 'Link'
    link_trap: bool | None
    negotiation: str | None  # as printed: 'Custom', 'Enabled'
    speed_mbps: int | None  # blank on a down port
    duplex: str | None
    flow_control: str | None


_INTERFACE_LABELS = (
    "Port",
    "Trunk",
    "Admin",
    "Oper",
    "Link",
    "LinkTrap",
    "Negotiation",
    "Speed",
    "Duplex",
    "Control",
)
_INTERFACE_SHAPES = (TOKEN, TOKEN, TOKEN, TOKEN, TOKEN, TOKEN, TOKEN, TOKEN, TOKEN, TEXT)


@parser("show interfaces", register=False)
def parse_ers_interfaces(output: Output) -> Iterator[ErsInterface]:
    """`show interfaces` on ERS/BOSS -> one ErsInterface per front port.

    Cut by column offset rather than split on whitespace: every column after
    ADMIN is blank on a port that is down ('2  Enable  Down  Down  Enabled
    Enabled' has eight columns' worth of header and five values), so position is
    the only thing that says which value is which.
    """
    header, rows = _header_and_rows(output, "Port", "Admin", "Oper")
    if header is None:
        return
    columns = Columns.locate(header, *_INTERFACE_LABELS, shapes=_INTERFACE_SHAPES)

    def build(line: str) -> ErsInterface:
        cells = columns.cut(line)
        return ErsInterface(
            port=ers_port(cells[0]),
            trunk_id=optional_int(cells[1]),
            admin_up=flag(cells[2]),
            oper_up=_optional_flag(cells[3]),
            link_up=_optional_flag(cells[4]),
            link_trap=_optional_flag(cells[5]),
            negotiation=optional(cells[6]),
            speed_mbps=_speed_mbps(cells[7]),
            duplex=optional(cells[8]),
            flow_control=optional(cells[9]),
        )

    yield from output.build_each(rows, build)


def _optional_flag(cell: str) -> bool | None:
    """A true/false column that is simply blank on a port that is down."""
    return None if optional(cell) is None else flag(cell)


# The unit, when one is printed, is Mbps or Gbps - no release prints kbps on a
# switch port, so a 'k' is refused rather than rounded to nothing.
_SPEED = re.compile(r"(?i)^(\d+)\s*(m|g)?(?:bps|b/s)?$")
_SPEED_SCALE = {None: 1, "m": 1, "g": 1000}


def _speed_mbps(cell: str) -> int | None:
    """The SPEED column in Mbit/s. 6.x prints the number alone ('1000'), 7.9.4
    prints it with its unit ('1000Mbps'), and int() on the second form raised
    and - in strict mode - lost every port of the box."""
    if optional(cell) is None:
        return None
    found = _SPEED.fullmatch(cell.strip())
    if not found:
        raise ValueError(f"not a port speed: {cell.strip()!r}")
    unit = found[2].lower() if found[2] else None
    return int(found[1]) * _SPEED_SCALE[unit]


# ------------------------------------------------------------------------ show mlt


@dataclass(frozen=True, slots=True)
class ErsMlt:
    """One row of `show mlt`: a link aggregation group as BOSS configures it."""

    mlt_id: int
    name: str | None  # the operator's, and it may contain spaces ('UPLINK MLT')
    members: tuple[str, ...]  # () when the row says NONE
    bpdu: str | None  # as printed: 'All', 'Single'
    mode: str | None  # as printed: 'Basic', 'Advance'
    enabled: bool
    trunk_type: str | None  # as printed: 'Trunk', 'Normal'


_MLT_LABELS = ("Id", "Name", "Members", "Bpdu", "Mode", "Status", "Type")
_MLT_SHAPES = (TOKEN, TEXT, TOKEN, TOKEN, TOKEN, TOKEN, TOKEN)


@parser("show mlt", register=False)
def parse_ers_mlts(output: Output) -> Iterator[ErsMlt]:
    """`show mlt` on ERS/BOSS -> one ErsMlt per configured MLT.

    Every MLT the switch has is returned, enabled or not, with members as
    printed. Whether a disabled MLT or one with no members matters is the
    caller's question, not a parser's: switch-migrator reads `show mlt` to find
    where traffic actually flows and drops both, netmapper draws a bundle that
    exists and says it is down.
    """
    header, rows = _header_and_rows(output, "Id", "Members", "Status")
    if header is None:
        return
    columns = Columns.locate(header, *_MLT_LABELS, shapes=_MLT_SHAPES)

    def build(line: str) -> ErsMlt:
        cells = columns.cut(line)
        return ErsMlt(
            mlt_id=int(cells[0]),
            name=free_text(cells[1]),
            members=ers_ports(cells[2]),
            bpdu=optional(cells[3]),
            mode=optional(cells[4]),
            enabled=flag(cells[5]),
            trunk_type=optional(cells[6]),
        )

    yield from output.build_each(rows, build)


# -------------------------------------------------------------- show lldp neighbor


@dataclass(frozen=True, slots=True)
class ErsLldpNeighbor:
    """One neighbour block of `show lldp neighbor` on ERS/BOSS."""

    local_port: str
    index: int | None
    chassis_id: str  # normalised when it is a MAC, as printed otherwise
    port_id: str
    system_name: str | None
    system_description: str | None
    system_capabilities: str | None  # as printed: 'rB / rB' (supported / enabled)
    address: str | None  # the management address, when the neighbour sent one
    # Free text the FAR END wrote. switch-migrator's anonymiser masks it whole
    # (its D49): on a managed CPE it is a service record naming a third party.
    port_description: str | None = None


# '-----' rules separate the blocks; a block opens with its Port line.
_LLDP_BLOCK = re.compile(rf"^\s*Port:\s*(?P<port>{PORT}),?\s*(?:Index:\s*(?P<index>\d+))?")
_LLDP_FIELD = re.compile(
    r"^\s*(?P<key>ChassisId|PortId|SysName|SysDescr|SysCap|Address|PortDesc)"
    r"\s*:\s*(?P<value>.*?)\s*$"
)
# Whether a line inside a block is a FIELD at all: its first word carries the
# colon. 7.9.4 prints `SysDescr:` with nothing after it and the description on
# the lines below - a Juniper sysDescr runs to 200-odd characters and wraps - so
# those lines belong to the field above. Deciding that by "no key matched" would
# have folded a genuinely NEW field into the description instead of reporting
# it, which is the one thing this parser promises not to do.
_LLDP_CONTINUATION = re.compile(r"^\s*\S*[^\s:]\s")
# 'MAC address    b0:ad:aa:41:b4:df': a subtype, a run of spaces, then the value.
_SUBTYPED = re.compile(r"\s{2,}")
# the legend BOSS prints under the last block, not a field
_LLDP_LEGEND = re.compile(r"^\s*(?:Sys capability:|[A-Za-z]-[A-Za-z]+;)")


@parser("show lldp neighbor", register=False)
def parse_ers_lldp_neighbors(output: Output) -> Iterator[ErsLldpNeighbor]:
    """`show lldp neighbor` on ERS/BOSS -> one record per neighbour.

    BOSS prints a block per neighbour, not a table: a `Port:` line opens one and
    the fields under it are `Key: subtype   value`. An unknown field name inside
    a block is reported, because a field this parser does not know is a field
    somebody will want. Anything BEFORE the first block is the command's banner
    and is skipped: 7.9.4 centres an `LLDP neighbor` title in it.
    """
    block: dict[str, str] | None = None
    blocks: list[dict[str, str]] = []
    last = ""                       # the field a continuation line belongs to
    for line in output.lines:
        if not line.strip() or _is_rule(line) or _LLDP_LEGEND.match(line):
            continue
        opened = _LLDP_BLOCK.match(line)
        if opened:
            block = {"port": opened["port"], "index": opened["index"] or ""}
            blocks.append(block)
            last = ""
            continue
        if block is None:
            # Before the first `Port:` line there is only the command's own
            # banner, and 7.9.4 centres a title inside it:
            #     ------------------------------
            #                 LLDP neighbor
            #     ------------------------------
            # which was reported as content outside a block and, in strict
            # mode, lost every neighbour of the switch. `block` is never set
            # back to None once a block opens, so this branch can ONLY be the
            # banner - reporting from here was never about a field.
            continue
        field = _LLDP_FIELD.match(line)
        if field is None:
            if last and _LLDP_CONTINUATION.match(line):
                # Joined with NO separator. BOSS wraps at a fixed column, not at
                # a word boundary: this capture breaks `Copyright (c) 1996-2017`
                # into `... (c) 199` (132 characters, the wrap width) and
                # `6-2017 ...`, so a space would read `199 6-2017`. The cost is
                # the reverse case, a break that lands just after a space, where
                # two words come out glued - no capture shows one, and a
                # reconstruction that is visibly wrong beats one that is not.
                block[last] = block[last] + line.strip()
            else:
                output.skip(line, "not a neighbour field")
            continue
        last = field["key"]
        block[last] = field["value"]

    def build(found: dict[str, str]) -> ErsLldpNeighbor:
        return ErsLldpNeighbor(
            local_port=ers_port(found["port"]),
            index=optional_int(found["index"]),
            chassis_id=_subtyped(found.get("ChassisId", "")),
            port_id=_subtyped(found.get("PortId", "")),
            system_name=free_text(found.get("SysName", "")),
            system_description=free_text(found.get("SysDescr", "")),
            system_capabilities=optional(found.get("SysCap", "")),
            address=optional(found.get("Address", "")),
            port_description=free_text(found.get("PortDesc", "")),
        )

    yield from output.build_each(blocks, build)


def _subtyped(printed: str) -> str:
    """'MAC address    b0:ad:aa:41:b4:df' -> 'b0:ad:aa:41:b4:df'.

    A MAC is normalised; anything else is kept exactly as printed, because a
    locally assigned port id is a string the far end chose and no two vendors
    spell it the same way.
    """
    value = _SUBTYPED.split(printed.strip())[-1].strip()
    try:
        return mac(value)
    except ValueError:
        return value


# ------------------------------------------------------------------------ show ist


@dataclass(frozen=True, slots=True)
class ErsIst:
    """`show ist`: the inter-switch trunk of an ERS SMLT pair."""

    enabled: bool | None
    vlan_id: int | None
    peer_ip: str | None
    session_up: bool | None  # 'Session Status: Up'


_IST_KEYS = {
    "ist enabled": "enabled",
    "ist vlan": "vlan",
    "ist peer-ip": "peer",
    "session status": "status",
}


@parser("show ist", register=False)
def parse_ers_ist(output: Output) -> Iterator[ErsIst]:
    """`show ist` on ERS/BOSS -> one ErsIst, or nothing when there is no IST.

    Four `Key: value` lines, so this reads them by name rather than by position.
    A switch with no IST configured prints none of them, which is an answer and
    not a problem - the caller gets no record.
    """
    found: dict[str, str] = {}
    for line in output.lines:
        key, _, value = line.partition(":")
        name = _IST_KEYS.get(key.strip().lower())
        if name is not None:
            found.setdefault(name, value.strip())
    if not found:
        return

    def build(fields: dict[str, str]) -> ErsIst:
        return ErsIst(
            enabled=_optional_flag(fields.get("enabled", "")),
            vlan_id=optional_int(fields.get("vlan", "")),
            peer_ip=optional(fields.get("peer", "")),
            session_up=_optional_flag(fields.get("status", "")),
        )

    yield from output.build_each([found], build)


# -------------------------------------------------------------------------- shared

_RULE = re.compile(r"^[\s|+]*-{2,}(?:[\s|+]+-{2,})*[\s|+]*$")
# 'Total VLANs: 5': a sentence under the body, never a row.
# What ends a BOSS table body. 'Total ...' is the count footer; a LEGEND block
# is what 7.9.4 prints under `show mlt` ('MODE Legend:' and then the letters),
# and reading its first line as a row raised on int('MODE') - which in strict
# mode loses the whole command, every MLT with it.
_FOOTER = re.compile(r"^\s*(?:Total\b|\S+\s+Legend\s*:|Legend\s*:)", re.IGNORECASE)


def _is_rule(line: str) -> bool:
    """A separator made of short dashed runs, one per column - BOSS's own shape.

    `tables._RULE` wants ten or more dashes in a row and nothing else, which no
    BOSS output has, so a BOSS rule has to be recognised here.
    """
    return bool(_RULE.fullmatch(line))


def _header_and_rows(output: Output, *labels: str) -> tuple[str | None, tuple[str, ...]]:
    """The header line carrying `labels`, and the body rows under its rule.

    BOSS prints one table per command with no title block, so the table is
    located by its labels and the body is everything after the dashed rule up to
    a blank line or a `Total ...` footer.
    """
    header: str | None = None
    rows: list[str] = []
    seen_rule = False
    for line in output.lines:
        if header is None:
            if all(label.lower() in line.lower() for label in labels):
                header = line
            continue
        if not seen_rule:
            seen_rule = _is_rule(line)
            continue
        if not line.strip() or _is_rule(line) or _FOOTER.match(line):
            break
        rows.append(line)
    if header is None:
        output.skip("", f"no table with the columns {' '.join(labels)}")
        return None, ()
    return header, tuple(rows)
