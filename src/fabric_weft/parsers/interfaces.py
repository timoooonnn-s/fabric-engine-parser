"""Port tables of `show interfaces gigabitEthernet ...`.

The bare `show interfaces gigabitEthernet` prints several tables on some
releases (Port Interface, Port Name, Port Config) and is rejected on others,
where `... interface` has to be used. Each parser below looks for its own
table, so the bare command's output can be given to any of them.

`... fdb-entry` is here too, although what it prints is a forwarding database
and not a port table: it is the old VOSS spelling of `show vlan
mac-address-entry`, filtered to front ports. Its record is `PortFdbEntry` rather
than `vlan.MacEntry`, because this command has no TUNNEL column to report.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime

from fabric_weft.output import Output, fullmatch
from fabric_weft.registry import parser
from fabric_weft.tables import TEXT, TOKEN, Columns, header_line_with
from fabric_weft.values import (
    PORT,
    PORT_LIST,
    flag,
    free_text,
    int_list,
    mac,
    optional,
    optional_int,
    port,
    port_of,
    timestamp,
)


@dataclass(frozen=True, slots=True)
class PortInterface:
    port: str
    ifindex: int
    description: str  # the media type the switch reports, e.g. '10GbSR'
    link_trap: bool
    port_lock: bool
    mtu: int
    mac: str
    admin_up: bool
    oper_up: bool


@dataclass(frozen=True, slots=True)
class PortName:
    port: str
    name: str | None
    description: str
    link_trap: bool | None  # None: not printed (9.x)
    oper_up: bool
    duplex: str | None  # 'full' / 'half'; None while the port is down
    speed_mbps: int
    vlan_mode: str | None = None  # 9.x VLAN column: 'Tagged' / 'Access', as printed


@dataclass(frozen=True, slots=True)
class PortVlans:
    """How a port handles VLANs: tagging, default VLAN, memberships."""

    port: str
    tagging: bool  # TAGGING enable: the port sends and accepts 802.1Q tags
    discard_tagged_frames: bool
    discard_untagged_frames: bool
    default_vlan_id: int | None  # None when printed 0 (no default VLAN)
    vlan_ids: tuple[int, ...]  # () when printed 0 (member of no VLAN)
    port_type: str  # 'normal', ... kept as printed
    untag_default_vlan: bool
    dynamic_vlans: str | None  # as printed: 'P' (protocol enabled, see the legend)
    untagged_vlan_ids: tuple[int, ...]
    flex_uni: bool | None = None  # 9.x 'FA/Flex UNI' column; None: not printed


@dataclass(frozen=True, slots=True)
class PortIsid:
    """One I-SID endpoint on a port."""

    port: str
    ifindex: int
    isid: int
    vlan_id: int | None  # the platform VLAN of a CVLAN I-SID; None: 'N/A'
    customer_vid: int | None  # None: 'N/A' (CVLAN I-SID) or untagged traffic
    untagged_traffic: bool  # C-VID printed 'untag': the port's untagged frames join the I-SID
    isid_type: str  # 'CVLAN', 'ELAN', ... kept as printed
    origin: str  # flag slots as printed, see `Isid.origin`
    isid_name: str | None
    bpdu: str | None  # as printed ('disabled'); None when empty
    mac_suni: bool


@dataclass(frozen=True, slots=True)
class PortL1Config:
    """Layer 1 settings of a port (`show interfaces gigabitEthernet l1-config`)."""

    port: str
    auto_negotiation: bool
    oper_auto_negotiation: bool
    custom_advertisements: tuple[str, ...]  # ('10F', '10H', ...); () for 'Not Configured'
    cana_origin: str  # 'CONFIG', ... kept as printed
    admin_duplex: str  # 'full' / 'half'
    admin_speed_mbps: int
    oper_duplex: str | None  # None while the port is down
    oper_speed_mbps: int  # 0 while the port is down
    admin_tx_flow_control: bool
    oper_tx_flow_control: bool


@dataclass(frozen=True, slots=True)
class PortState:
    port: str
    admin_up: bool
    oper_up: bool
    reason: str | None  # who or what changed the state last, e.g. 'SSH'
    changed_at: datetime | None
    flex_uni: bool | None = None  # 9.x 'FA/Flex UNI' column; None: not printed


_INTERFACE_ROW = re.compile(
    rf"(?P<port>{PORT})\s+(?P<ifindex>\d+)\s+(?:(?P<description>\S.*?)\s+)?"
    r"(?P<link_trap>\S+)\s+(?P<port_lock>\S+)\s+(?P<mtu>\d+)\s+(?P<mac>\S+)\s+"
    r"(?P<admin>\S+)\s+(?P<oper>\S+)"
)
# `show interfaces gigabitEthernet state`: PORT NUM, ADMINSTATUS, PORTSTATE,
# then REASON (free text - 'who or what changed the state last'), then DATE,
# then on 9.x FA/Flex UNI.
#
# The DATE is anchored on the RIGHT, in a pattern of its own that is tried
# first. It used to be an optional group after `(?P<reason>.*?)`, which meant a
# date in any shape this pattern did not know became part of REASON instead:
# `reason='--            11/22/2026 11:51:53'`, `changed_at=None`, no error and
# `complete` still True - a record that says the port's last state change was
# never recorded. 0005 says an unknown value never turns silently into a wrong
# one, so a row with something date-shaped where the date belongs that this
# parser cannot read is reported instead.
_STATE_BASE = rf"(?P<port>{PORT})\s+(?P<admin>\S+)\s+(?P<oper>\S+)"
_STATE_REASON = r"(?:\s+(?P<reason>\S.*?))?"
_STATE_DATE = r"\d{1,2}/\d{1,2}/(?:\d{4}|\d{2})\s+\d{1,2}:\d{2}:\d{2}"
# two digits or four: a release that prints the year in full is read, not refused
_STATE_LAYOUTS = ("%m/%d/%y %H:%M:%S", "%m/%d/%Y %H:%M:%S")
# anything left in REASON that looks like somebody's idea of a date. A clock is
# the surest sign: every value this column prints carries a time, and no REASON
# ever does - they are words like 'SSH', 'CLI' and '--'.
_DATE_SHAPED = re.compile(
    r"\d{1,2}:\d{2}:\d{2}|\d{1,2}\s*/\s*\d{1,2}\s*/\s*\d{2,4}|\d{4}-\d{1,2}-\d{1,2}"
)
_STATE_ROW = re.compile(rf"{_STATE_BASE}{_STATE_REASON}\s+(?P<changed>{_STATE_DATE})")
_STATE_NO_DATE = re.compile(_STATE_BASE + _STATE_REASON)
_PORT_VLANS_COLUMNS = (
    rf"(?P<port>{PORT})\s+(?P<tagging>\S+)\s+(?P<discard_tagged>\S+)\s+(?P<discard_untagged>\S+)\s+"
    r"(?P<default_vlan>\d+)\s+(?P<vlans>[\d,]+)\s+(?P<port_type>\S+)\s+(?P<untag_default>\S+)\s+"
    r"(?P<dynamic>\S+)(?:\s+(?P<untagged>[\d,]+))?"
)
_PORT_VLANS_ROW = re.compile(_PORT_VLANS_COLUMNS)
_PORT_VLANS_ROW_9X = re.compile(_PORT_VLANS_COLUMNS + r"\s+(?P<flex_uni>\S+)")
_FLEX_UNI = r"\s+(?P<flex_uni>\S+)"  # 9.x adds FA/Flex UNI
_STATE_ROW_9X = re.compile(rf"{_STATE_BASE}{_STATE_REASON}\s+(?P<changed>{_STATE_DATE}){_FLEX_UNI}")
_STATE_NO_DATE_9X = re.compile(_STATE_BASE + _STATE_REASON + _FLEX_UNI)


@parser(
    "show interfaces gigabitethernet",
    "show interfaces gigabitethernet interface",
    arguments=PORT_LIST,
)
def parse_port_interfaces(output: Output) -> Iterator[PortInterface]:
    """`show interfaces gigabitEthernet [interface]` -> one PortInterface per port."""
    table = output.table("INDEX", "DESCRIPTION", "MTU")
    if table is None:
        return

    def build(row: str) -> PortInterface:
        cells = fullmatch(_INTERFACE_ROW, row)
        return PortInterface(
            port=cells["port"],
            ifindex=int(cells["ifindex"]),
            description=cells["description"] or "",
            link_trap=flag(cells["link_trap"]),
            port_lock=flag(cells["port_lock"]),
            mtu=int(cells["mtu"]),
            mac=mac(cells["mac"]),
            admin_up=flag(cells["admin"]),
            oper_up=flag(cells["oper"]),
        )

    yield from output.build_each(table.rows, build)


@parser("show interfaces gigabitethernet name", arguments=PORT_LIST)
def parse_port_names(output: Output) -> Iterator[PortName]:
    """`show interfaces gigabitEthernet name` -> one PortName per port.

    Names may be empty or contain spaces, so the columns are cut by position.
    9.x drops LINKTRAP and adds VLAN (Tagged / Access).
    """
    table = output.table("NAME", "DESCRIPTION", "DUPLEX", "SPEED")
    if table is None:
        return
    has_link_trap = table.has_columns("LINKTRAP")
    has_vlan_mode = table.has_columns("VLAN")
    labels = ["NUM", "NAME", "DESCRIPTION"]
    labels += ["LINKTRAP"] if has_link_trap else []
    labels += ["STATUS", "DUPLEX", "SPEED"]
    labels += ["VLAN"] if has_vlan_mode else []
    # NAME is whatever a human typed into the port's config, so it is the cell
    # most likely to outgrow its column; DESCRIPTION is the media string.
    # Everything after them is a single word. Spill-tolerant per decision 0018.
    shapes: list[re.Pattern[str] | None] = [TOKEN, TEXT, TEXT]
    shapes += [TOKEN] if has_link_trap else []
    shapes += [TOKEN, TOKEN, TOKEN]
    shapes += [TOKEN] if has_vlan_mode else []
    columns = Columns.locate(header_line_with(table, "DUPLEX"), *labels, shapes=shapes)

    def build(cells: list[str]) -> PortName:
        number, name, description = cells[:3]
        link_trap = cells[3] if has_link_trap else None
        status, duplex, speed, *vlan_mode = cells[4:] if has_link_trap else cells[3:]
        oper_up = flag(status)
        return PortName(
            port=port(number),
            name=name or None,
            description=description,
            link_trap=flag(link_trap) if link_trap is not None else None,
            oper_up=oper_up,
            duplex=optional(duplex) if oper_up else None,
            speed_mbps=int(speed),
            vlan_mode=optional(vlan_mode[0]) if vlan_mode else None,
        )

    yield from output.build_each(columns.cut_rows(table.rows), build)


@parser("show interfaces gigabitethernet state", arguments=PORT_LIST)
def parse_port_states(output: Output) -> Iterator[PortState]:
    """`show interfaces gigabitEthernet state` -> one PortState per port."""
    table = output.table("ADMINSTATUS", "PORTSTATE")
    if table is None:
        return
    has_flex_uni = table.has_columns("FA/FLEX")
    dated = _STATE_ROW_9X if has_flex_uni else _STATE_ROW
    undated = _STATE_NO_DATE_9X if has_flex_uni else _STATE_NO_DATE

    def build(row: str) -> PortState:
        line = row.rstrip()
        cells = dated.fullmatch(line) or fullmatch(undated, line)
        reason = " ".join((cells["reason"] or "").split())
        if reason and set(reason) <= {"-", " "}:
            reason = ""  # REASON and an empty DATE, both printed '--'
        changed = cells.groupdict().get("changed")
        if changed is None and _DATE_SHAPED.search(reason):
            raise ValueError(
                f"the DATE column of this row is not a date this parser reads: "
                f"{reason!r} - the port's last state change would be lost"
            )
        return PortState(
            port=cells["port"],
            admin_up=flag(cells["admin"]),
            oper_up=flag(cells["oper"]),
            reason=optional(reason),
            changed_at=_state_time(changed),
            flex_uni=flag(cells["flex_uni"]) if has_flex_uni else None,
        )

    yield from output.build_each(table.rows, build)


def _state_time(cell: str | None) -> datetime | None:
    """The DATE column, in either of the two year spellings a release may use."""
    if not cell:
        return None
    for layout in _STATE_LAYOUTS[:-1]:
        try:
            return timestamp(cell, layout)
        except ValueError:
            continue
    return timestamp(cell, _STATE_LAYOUTS[-1])


def _vlan_ids(cell: str) -> tuple[int, ...]:
    """'4051,4052' or '4051 4052' -> (4051, 4052). '0' or empty -> () (VLAN 0 is not a VLAN)."""
    vlan_ids = int_list(cell.replace(",", " "))
    return () if vlan_ids == (0,) else vlan_ids


@parser("show interfaces gigabitethernet vlan", arguments=PORT_LIST)
def parse_port_vlans(output: Output) -> Iterator[PortVlans]:
    """`show interfaces gigabitEthernet vlan` -> one PortVlans per port.

    Read with a row pattern, not by column: 9.4 does not wrap a long VLAN IDS list, it
    lets it run into the next columns and shifts the rest of the row (lab2 fe-01, 1/12).
    Every cell is one word, and only UNTAG VLANS can be empty.
    """
    table = output.table("TAGGING", "DEFVLAN")
    if table is None:
        return
    has_flex_uni = table.has_columns("FLEX")
    pattern = _PORT_VLANS_ROW_9X if has_flex_uni else _PORT_VLANS_ROW

    def build(row: str) -> PortVlans:
        cells = fullmatch(pattern, row)
        return PortVlans(
            port=cells["port"],
            tagging=flag(cells["tagging"]),
            discard_tagged_frames=flag(cells["discard_tagged"]),
            discard_untagged_frames=flag(cells["discard_untagged"]),
            default_vlan_id=int(cells["default_vlan"]) or None,
            vlan_ids=_vlan_ids(cells["vlans"]),
            port_type=cells["port_type"],
            untag_default_vlan=flag(cells["untag_default"]),
            dynamic_vlans=optional(cells["dynamic"]),
            untagged_vlan_ids=_vlan_ids(cells["untagged"] or ""),
            flex_uni=flag(cells["flex_uni"]) if has_flex_uni else None,
        )

    yield from output.build_each(table.rows, build)


@parser("show interfaces gigabitethernet i-sid", arguments=PORT_LIST)
def parse_port_isids(output: Output) -> Iterator[PortIsid]:
    """`show interfaces gigabitEthernet i-sid` -> one PortIsid per port and I-SID.

    Cut by column across both header lines: ORIGIN and NAME contain spaces, BPDU can
    be empty.
    """
    table = output.table("PORTNUM", "IFINDEX", "SUNI")
    if table is None:
        return
    columns = Columns.locate(
        table.header,
        "PORTNUM",
        "IFINDEX",
        "ID",
        "VLANID",
        "C-VID",
        "TYPE",
        "ORIGIN",
        "NAME",
        "BPDU",
        "SUNI",
        # spill-tolerant per decision 0018: ORIGIN and NAME contain spaces, and
        # the I-SID name is a cell a human chose the length of
        shapes=(TOKEN, TOKEN, TOKEN, TOKEN, TOKEN, TOKEN, TEXT, TEXT, TOKEN, TEXT),
    )

    def build(cells: list[str]) -> PortIsid:
        number, ifindex, isid, vlan_id, customer_vid, isid_type, origin = cells[:7]
        name, bpdu, mac_suni = cells[7:]
        if not isid_type or not origin:
            raise ValueError("line does not have the expected format")
        return PortIsid(
            port=port(number),
            ifindex=int(ifindex),
            isid=int(isid),
            vlan_id=optional_int(vlan_id),
            customer_vid=None if customer_vid == "untag" else optional_int(customer_vid),
            untagged_traffic=customer_vid == "untag",
            isid_type=isid_type,
            origin=origin,
            isid_name=free_text(name),
            bpdu=optional(bpdu),
            mac_suni=flag(mac_suni),
        )

    yield from output.build_each(map(columns.cut, table.rows), build)


@parser("show interfaces gigabitethernet l1-config", arguments=PORT_LIST)
def parse_port_l1_config(output: Output) -> Iterator[PortL1Config]:
    """`show interfaces gigabitEthernet l1-config` -> one PortL1Config per port.

    Cut by column: the advertisements contain spaces, the oper duplex is empty while
    the port is down.
    """
    table = output.table("ADVERTISEMENTS", "DPLX", "TX-FLW-CTRL")
    if table is None:
        return
    columns = Columns.locate(
        header_line_with(table, "ADVERTISEMENTS"),
        "NUM",
        "NEG.",
        "AUTO-NEG",
        "ADVERTISEMENTS",
        "ORIGIN",
        "DPLX",
        "SPD",
        "DPLX",
        "SPD",
        "TX-FLW-CTRL",
        "TX-FLW-CTRL",
    )

    def build(cells: list[str]) -> PortL1Config:
        number, auto_neg, oper_auto_neg, advertisements, origin = cells[:5]
        admin_duplex, admin_speed, oper_duplex, oper_speed, admin_flow, oper_flow = cells[5:]
        if not origin or not admin_duplex:
            raise ValueError("line does not have the expected format")
        return PortL1Config(
            port=port(number),
            auto_negotiation=flag(auto_neg),
            oper_auto_negotiation=flag(oper_auto_neg),
            custom_advertisements=()
            if advertisements == "Not Configured"
            else tuple(advertisements.split()),
            cana_origin=origin,
            admin_duplex=admin_duplex,
            admin_speed_mbps=int(admin_speed),
            oper_duplex=optional(oper_duplex),
            oper_speed_mbps=int(oper_speed),
            admin_tx_flow_control=flag(admin_flow),
            oper_tx_flow_control=flag(oper_flow),
        )

    yield from output.build_each(map(columns.cut, table.rows), build)


@dataclass(frozen=True, slots=True)
class PortAutoSense:
    """One port's auto-sense settings and what auto-sense has made of it."""

    port: str
    enabled: bool  # AUTO-SENSE STATUS
    # AUTO-SENSE STATE, as the switch spells it: 'DOWN' on a factory-default
    # port with nothing on it, 'OFF' once auto-sense is disabled, and the
    # fabric/voice/data states it moves to once it recognises a neighbour.
    # An open vocabulary, so it is kept as printed (decision 0004) - a state
    # nobody recognises must not read as 'nothing happened'.
    state: str
    data_isid: int | None  # the I-SID an auto-sensed data port is put into
    wait_interval_seconds: int | None
    no_nni: bool | None  # auto-sense may not turn this port into an NNI


@parser("show interfaces gigabitethernet auto-sense", arguments=PORT_LIST)
def parse_port_auto_sense(output: Output) -> Iterator[PortAutoSense]:
    """`show interfaces gigabitEthernet auto-sense` (9.x) -> one record per port.

    Every port, not only the ones where auto-sense is on: which ports it is OFF
    on is the answer a check before pasting a config needs. A port left in
    auto-sense refuses to become an MLT member, and a port auto-sense has
    turned into a fabric link says so in STATE.

    `gaps=True`, and this is not optional: the real 9.4 output puts a BLANK
    LINE after every twelfth row (a page break, at ports 1/12 and 1/24 of a
    26-port node). Without it the table body ended at the first gap and ports
    1/13-1/26 were dropped with `complete=True` - exactly the silent loss this
    library is supposed not to have. Found by comparing against
    `switch-migrator`'s whitespace parser on the same capture while retiring
    it: 26 ports against 12.

    Auto-sense is 9.x only. What an 8.x box answers to this command is NOT
    captured anywhere - `switch-migrator` reads it with `absent_ok`, so it has
    never had to know. If 8.x refuses it with a '%' line, `Output` raises a
    `DeviceError` before this parser runs; if it answers something else, this
    reports no table rather than guessing.
    """
    table = output.table("STATUS", "STATE", "NO-NNI", gaps=True)
    if table is None:
        return
    labels = ["NUM", "STATUS", "STATE", "PORT-DATA-ISID", "PORT-WAIT-INTERVAL", "NO-NNI"]
    columns = Columns.locate(table.header, *labels, shapes=tuple(TOKEN for _ in labels))

    def build(cells: list[str]) -> PortAutoSense:
        number, status, state, data_isid, wait, no_nni = cells
        if not state:
            raise ValueError("line does not have the expected format")
        return PortAutoSense(
            port=port(number),
            enabled=flag(status),
            state=state,
            data_isid=optional_int(data_isid),
            wait_interval_seconds=optional_int(wait),
            no_nni=flag(no_nni) if optional(no_nni) else None,
        )

    yield from output.build_each(columns.cut_rows(table.rows), build)


@dataclass(frozen=True, slots=True)
class PortFdbEntry:
    """One forwarding database entry as the per-port command prints it.

    The same rows as `vlan.MacEntry` minus its TUNNEL column, which this command
    does not print. A record of its own rather than a `MacEntry` with
    `tunnel=None`, because None there means "the switch printed '-'" - one value
    for "no tunnel" and "never asked" is the silent wrong answer 0005 forbids.
    A caller that needs the tunnel reads `show vlan mac-address-entry`.
    """

    vlan_id: int
    status: str  # 'self', 'learned', ... kept as printed
    mac: str
    interface: str  # as printed: 'Port-1/1', 'MLT035.s.1/2/23/24'
    port: str | None  # '1/1' when the interface is a front port, else None
    smlt_remote: bool


_PORT_FDB_ROW = re.compile(
    r"(?P<vlan_id>\d+)\s+(?P<status>\S+)\s+(?P<mac>\S+)\s+(?P<interface>\S+)\s+"
    r"(?P<smlt_remote>\S+)"
)


@parser("show interfaces gigabitethernet fdb-entry", arguments=PORT_LIST)
def parse_port_fdb(output: Output) -> Iterator[PortFdbEntry]:
    """`show interfaces gigabitEthernet fdb-entry` -> one record per FDB entry.

    The old VOSS spelling of the VLAN forwarding database, and still the only
    one some releases have. It prints the same table as `show vlan
    mac-address-entry` with two differences, both seen in the same session on
    the same switch at the same second (decision 0026):

    * no TUNNEL column, so there is no `tunnel` field here;
    * **front ports only.** `Port-cpp`, the switch's own CPU, is left out:
      `fdb-entry` answered '12 out of 16 entries' where `vlan mac-address-entry`
      printed all 18 rows, the six extra being cpp ones. On a leaf whose only
      entries are cpp ones, this command prints a header and no rows at all
      ('0 out of 2 entries') while the VLAN FDB has four. An empty table here is
      therefore an answer, not a failure, and the caller must not re-ask per
      port because of it.

    Matched on the title `Port Fdb`: the two commands' headers are otherwise
    the same but for TUNNEL, and a `Vlan Fdb` read by this parser would drop
    that column's value without saying so.

    The INTERFACE column is kept as printed because an MLT appears there under
    its NAME - `MLT035.s.1/2/23/24` on a real 8.10 box - which only the caller
    can resolve against the MLTs it knows. `port` is filled in when the
    interface is a front port, and is None for everything else.

    The per-port form `... fdb-entry 1/7` is declared (`arguments=PORT_LIST`)
    because `switch-migrator` sends it when a release refuses the bare command,
    but no capture of it exists: the one attempt in the lab was mistyped and
    rejected. Its output is read as the same table, which is what the rows and
    not the argument decide.
    """
    table = output.table("VLAN", "MAC", "INTERFACE", "REMOTE", title="Port Fdb", gaps=True)
    if table is None:
        return

    def build(row: str) -> PortFdbEntry:
        cells = fullmatch(_PORT_FDB_ROW, row)
        return PortFdbEntry(
            vlan_id=int(cells["vlan_id"]),
            status=cells["status"],
            mac=mac(cells["mac"]),
            interface=cells["interface"],
            port=port_of(cells["interface"]),
            smlt_remote=flag(cells["smlt_remote"]),
        )

    yield from output.build_each(table.rows, build)


#: The ten counters of `show interfaces gigabitEthernet error`, in printed order,
#: as (field name, whether it is a physical fault). See `PortErrors.errors`.
_ERROR_COUNTERS: tuple[tuple[str, bool], ...] = (
    ("align", True),
    ("fcs", True),
    ("frames_too_long", True),
    ("frames_too_short", True),
    ("link_failures", True),
    ("carrier_sense", True),
    ("carrier_errors", True),
    ("sqe_test_errors", True),
    # Not faults - see the docstring on `errors`.
    ("in_discards", False),
    ("rate_limit_drops", False),
)

#: `1/1      0       0  ...` - a port and exactly ten decimal counters. Matched as
#: a row rather than sliced by column, so a release that widens a column does not
#: silently shift every value one field to the left.
_ERROR_ROW = re.compile(
    rf"(?P<port>{PORT})\s+" + r"\s+".join(rf"(?P<{name}>\d+)" for name, _ in _ERROR_COUNTERS)
)


@dataclass(frozen=True, slots=True)
class PortErrors:
    """One port's error counters.

    These are counters since the last clear, not a rate: a non-zero FCS count on
    a link that has been up for two years says far less than the same count on
    one brought up this morning. The caller that cares about a rate reads twice
    and subtracts; this library reports what the switch printed.
    """

    port: str

    align: int
    """Alignment errors: a frame whose length was not a whole number of octets."""
    fcs: int
    """**CRC errors.** VOSS prints the frame check sequence count under `ERROR
    FCS`, with no column anywhere called CRC - which is worth knowing when
    somebody asks for the CRC count on a port and this is the answer."""
    frames_too_long: int
    frames_too_short: int
    link_failures: int
    carrier_sense: int
    carrier_errors: int
    sqe_test_errors: int

    in_discards: int
    """Frames discarded on ingress. Not necessarily a fault - see `errors`."""
    rate_limit_drops: int
    """Frames dropped by a configured rate limit. Policy working, not a fault."""

    @property
    def errors(self) -> int:
        """The physical error counters, summed.

        `in_discards` and `rate_limit_drops` are deliberately **not** in this
        total, and that is the only opinion in this record. A rate-limit drop is
        a configured policy doing its job, and a discard can be a full buffer on
        a healthy port; rolling either into an error count would make a working
        switch look faulty and teach somebody to ignore the number. Both are
        still on the record, because a caller that wants them has them.
        """
        return sum(getattr(self, name) for name, physical in _ERROR_COUNTERS if physical)

    @property
    def clean(self) -> bool:
        """Whether every physical error counter is zero."""
        return self.errors == 0


@parser("show interfaces gigabitethernet error", arguments=PORT_LIST)
def parse_port_errors(output: Output) -> Iterator[PortErrors]:
    """`show interfaces gigabitEthernet error` -> one PortErrors per port.

    The header is two lines (`PORT`/`NUM`, `ERROR`/`ALIGN`, ...), which the table
    splitter already joins, so the labels below are matched as tokens across
    both. Only the 9.4 shape has been captured; a release printing a different
    set of counters would not match the row and would be skipped by name rather
    than mis-read.
    """
    table = output.table("ALIGN", "FCS", "SQETEST", "RATE-LIMIT", title="Port Ethernet Error")
    if table is None:
        return

    def build(row: str) -> PortErrors:
        cells = fullmatch(_ERROR_ROW, row.rstrip())
        return PortErrors(
            port=port(cells["port"]),
            **{name: int(cells[name]) for name, _ in _ERROR_COUNTERS},
        )

    yield from output.build_each(table.rows, build)
