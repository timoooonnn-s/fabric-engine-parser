"""Fabric Connect service instances: `show i-sid`, `show isis spbm i-sid all` and the
I-SID forwarding database, `show i-sid mac-address-entry`."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from fabric_weft.output import Output, fullmatch
from fabric_weft.registry import parser
from fabric_weft.tables import TEXT, TOKEN, Columns
from fabric_weft.values import (
    ID_ARGUMENT,
    free_text,
    id_list,
    mac,
    nickname,
    optional,
    optional_int,
    port_of,
    ports,
    system_id,
)


@dataclass(frozen=True, slots=True)
class PortBinding:
    port: str
    customer_vid: int | None  # None: untagged traffic ('u:' in the output)


@dataclass(frozen=True, slots=True)
class MltBinding:
    mlt_id: int
    customer_vid: int | None  # None: untagged traffic


@dataclass(frozen=True, slots=True)
class Isid:
    isid: int
    isid_type: str  # 'ELAN', 'CVLAN', ... kept as printed
    port_bindings: tuple[PortBinding, ...]
    mlt_bindings: tuple[MltBinding, ...]
    # As printed: 'CONFIG' (8.x), a row of flag slots such as 'C  ---  -  ---  -  -  --' (9.x)
    origin: str
    name: str | None
    vlan_id: int | None = None  # 9.x: the platform VLAN of a CVLAN I-SID; None: 'N/A' or 8.x
    # 9.x, CVLAN I-SID: the ports and MLTs of its VLAN, printed without 'c:'/'u:'. They
    # carry the VLAN, not a customer VID, so they are not bindings.
    vlan_member_ports: tuple[str, ...] = ()
    vlan_member_mlts: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class SpbmIsid:
    """One I-SID advertised in the SPB fabric, by this switch or a remote one."""

    isid: int
    nickname: str | None  # None: the advertising node has no SPBM nickname
    bvlan: int
    system_id: str
    origin: str  # 'config' (this switch) or 'discover' (learned from the fabric)
    host_name: str | None
    # Printed by 9.x only.
    isid_name: str | None = None
    area: str | None = None  # 'HOME' / 'REMOTE' (multi-area SPB)
    area_name: str | None = None


_ISID_ROW = re.compile(
    r"(?P<isid>\d+)\s+(?P<isid_type>\S+)\s+(?P<ports>\S+)\s+(?P<mlts>\S+)\s+(?P<origin>\S+)"
    r"(?:\s+(?P<name>.+))?"
)
_BINDING = re.compile(r"(?:c(?P<vid>\d+)|u):(?P<member>.+)")


def _split_members(
    cell: str, *, vlan_id: int | None
) -> tuple[list[tuple[int | None, str]], list[str]]:
    """Split a PORT or MLT INTERFACES cell into bindings and plain VLAN members.

    'c100:1/10,u:1/11' -> bindings [(100, '1/10'), (None, '1/11')]
    'c100:1/8 u:1/7'   -> the same: 9.4 prints each further binding on its own line,
                          and the wrapped lines are joined with a space (lab3 fe-01)
    'c100:1/8,1/9'     -> bindings [(100, '1/8'), (100, '1/9')]: one binding over
                          several ports prints the prefix once and the rest of the
                          port list after it, and a wrap inside that list rejoins
                          as one comma-separated cell
    '1/4,1/6-1/8'      -> members ['1/4', '1/6-1/8'], only for a CVLAN I-SID (vlan_id set)
    '-', '- -'         -> nothing

    Within one whitespace-separated group the prefix carries across the commas; a
    new group starts a new prefix. Reading each comma-separated chunk as its own
    binding instead raised on the second port and lost the ENTIRE I-SID - service,
    name and every other endpoint - over ports it could have placed.
    """
    bindings: list[tuple[int | None, str]] = []
    members: list[str] = []
    for group in cell.split():
        prefix: tuple[int | None, ...] = ()
        for chunk in group.split(","):
            if optional(chunk) is None:
                continue
            found = _BINDING.fullmatch(chunk)
            if found:
                prefix = ((int(found["vid"]) if found["vid"] else None),)
                bindings.append((prefix[0], found["member"]))
            elif prefix:
                bindings.append((prefix[0], chunk))
            elif vlan_id is not None:
                members.append(chunk)
            else:
                raise ValueError(f"not an I-SID binding: {chunk!r}")
    return bindings, members


# `show i-sid ?` takes an I-SID number OR a sub-command (elan,
# elan-transparent, mac-address-entry, name). The number is a real argument, so
# this accepts one and nothing else - a sub-command name is not an id.
@parser("show i-sid", arguments=ID_ARGUMENT)
def parse_isids(output: Output) -> Iterator[Isid]:
    """`show i-sid` -> one Isid per service, with its port and MLT bindings."""
    table = output.table("ISID", "TYPE", "ORIGIN")
    if table is None:
        return
    if table.has_columns("VLANID"):
        yield from _parse_isids_9x(output, table.header, table.rows)
        return

    def build(row: str) -> Isid:
        cells = fullmatch(_ISID_ROW, row)
        return _isid(
            cells["isid"],
            cells["isid_type"],
            cells["ports"],
            cells["mlts"],
            cells["origin"],
            name=cells["name"],
        )

    yield from output.build_each(table.rows, build)


def _parse_isids_9x(
    output: Output, header: tuple[str, ...], rows: tuple[str, ...]
) -> Iterator[Isid]:
    """9.x adds VLANID and prints ORIGIN as flag slots with spaces, so cut by column.

    Spill-tolerant (decision 0018): the two INTERFACES columns hold port and
    MLT lists, which are the cells that grow. A list wider than its column
    pushed the next cell right, the cut split it, and `_split_members` then
    raised on the fragment - losing the WHOLE I-SID, its name and every other
    endpoint, over ports it could have placed. ORIGIN is flag slots with
    spaces inside, so it is TEXT: a value that straddles the NAME column is
    extended to the end of that slot rather than cut inside it.
    """
    columns = Columns.locate(
        header,
        "ISID",
        "TYPE",
        "VLANID",
        "INTERFACES",
        "INTERFACES",
        "ORIGIN",
        "NAME",
        shapes=(TOKEN, TOKEN, TOKEN, TOKEN, TOKEN, TEXT, TEXT),
    )

    def build(cells: list[str]) -> Isid:
        isid, isid_type, vlan_id, port_cell, mlt_cell, origin, name = cells
        if not isid.isdigit() or not origin:
            raise ValueError("line does not have the expected format")
        return _isid(
            isid,
            isid_type,
            port_cell,
            mlt_cell,
            origin,
            name=free_text(name),
            vlan_id=optional_int(vlan_id),
        )

    yield from output.build_each(columns.cut_rows(rows), build)


def _isid(
    isid: str,
    isid_type: str,
    port_cell: str,
    mlt_cell: str,
    origin: str,
    *,
    name: str | None,
    vlan_id: int | None = None,
) -> Isid:
    port_bindings, member_ports = _split_members(port_cell, vlan_id=vlan_id)
    mlt_bindings, member_mlts = _split_members(mlt_cell, vlan_id=vlan_id)
    return Isid(
        isid=int(isid),
        isid_type=isid_type,
        port_bindings=tuple(
            PortBinding(single, vid)
            for vid, member in port_bindings
            # membership, as in `show vlan members` (decision 0020)
            for single in ports(member, guess_channels=True)
        ),
        # an MLT binding may name a RANGE: 'c2200:401-402' is `c-vid 2200` on
        # both MLT 401 and MLT 402 (9.4 lab3, after the paste). `int()` on the
        # whole cell lost the entire I-SID - its name, its c-vid and every port
        # endpoint - over two MLTs it could have placed.
        mlt_bindings=tuple(
            MltBinding(single, vid) for vid, mlt in mlt_bindings for single in id_list(mlt)
        ),
        origin=origin,
        name=name,
        vlan_id=vlan_id,
        vlan_member_ports=ports(",".join(member_ports), guess_channels=True),
        vlan_member_mlts=id_list(",".join(member_mlts)),
    )


@parser(
    "show isis spbm i-sid all",
    "show isis spbm i-sid config",
    "show isis spbm i-sid discover",
)
def parse_spbm_isids(output: Output) -> Iterator[SpbmIsid]:
    """`show isis spbm i-sid all|config|discover` -> one SpbmIsid per I-SID and node.

    Cut by column: SOURCE NAME (the nickname) can be empty, and the 9.x columns
    ISID NAME and AREA NAME can be empty or contain spaces.
    """
    table = output.table("ISID", "SYSID", "TYPE")
    if table is None:
        return
    labels = ["ISID", "SOURCE", "VLAN", "SYSID", "TYPE", "HOST_NAME"]
    # HOST_NAME is a switch name and switch names are long: on 9.x, where
    # ISID NAME follows it, a plain cut at the next column's start lost the end
    # of one - 'gx-11-s72-p1-core-distribution-01' came back without its '01'.
    # It is who ADVERTISES the service, so a truncated one matches no switch in
    # the fabric comparison. TOKEN takes the whole run however far it spills
    # (decision 0018); the two NAME columns are TEXT because a name there may
    # contain spaces.
    shapes: list[re.Pattern[str] | None] = [TOKEN] * 6
    if table.has_columns("AREA"):  # 9.x
        labels += ["ISID", "AREA", "AREA"]
        shapes += [TEXT, TOKEN, TEXT]
    columns = Columns.locate(table.header, *labels, shapes=shapes)

    def build(cells: list[str]) -> SpbmIsid:
        isid, source, bvlan, system, origin, host, *names = cells
        isid_name, area, area_name = names or ("", "", "")  # 8.x: columns not printed
        if not isid.isdigit() or not origin:
            raise ValueError("line does not have the expected format")
        return SpbmIsid(
            isid=int(isid),
            nickname=nickname(source),
            bvlan=int(bvlan),
            system_id=system_id(system),
            origin=origin,
            host_name=free_text(host),
            isid_name=free_text(isid_name),
            area=optional(area),
            area_name=free_text(area_name),
        )

    yield from output.build_each(map(columns.cut, table.rows), build)


@dataclass(frozen=True, slots=True)
class IsidMacEntry:
    """One entry of the I-SID forwarding database.

    On a flex-UNI port (an ELAN I-SID with `c-vid` or `untagged-traffic`) the switch
    learns end-device MACs here, not in `show vlan mac-address-entry`.
    """

    isid: int
    status: str  # 'learned', 'self', ... kept as printed
    mac: str
    # as printed. A row behind the fabric or on the CPU names the interface plainly
    # ('Port-1/49', 'Port-cpp', 'Port-mgmt'); a row learned on this switch's own
    # flex-UNI names the BINDING it came in on, the way `show i-sid` does:
    # 'u:1/9' (untagged-traffic), 'u:MLT-408', 'c695:MLT-401' (customer VID 695).
    interface: str
    # `interface` with that prefix taken off - '1/9', 'MLT-408' - and equal to
    # `interface` when there is none. Read this, not `interface`, to find the
    # endpoint: the prefix is what the MAC arrived tagged as, not where it is.
    endpoint: str
    port: str | None  # '1/1' when the endpoint is a front port, else None
    # the customer VID of a 'c<vid>:' binding; None for 'u:' (untagged traffic)
    # and for a row that names its interface plainly
    customer_vid: int | None
    # 'LOCAL': learned on this switch's own UNI; 'NON-LOCAL': behind the fabric
    # (the row names the BEB it sits behind); 'IST_PEER': on the vIST peer's leg,
    # which this switch forwards for but does not own. Kept as printed.
    entry_type: str
    dest_mac: str | None  # the remote BEB's B-MAC; None when printed all zero (a LOCAL entry)
    bvlan: int | None  # None when printed 0 (a LOCAL entry)
    dest_sysname: str | None
    area_role: str | None  # 'HOME' / 'REMOTE' (multi-area SPB)
    area_name: str | None


_ZERO_MAC = "00:00:00:00:00:00"


def _fdb_endpoint(interface: str) -> tuple[str, int | None]:
    """An I-SID FDB INTERFACE cell -> (the endpoint, the customer VID).

    'u:1/9'       -> ('1/9', None)        untagged traffic on a front port
    'u:MLT-408'   -> ('MLT-408', None)    untagged traffic on an MLT
    'c695:MLT-401'-> ('MLT-401', 695)     customer VID 695 on an MLT
    'Port-1/49'   -> ('Port-1/49', None)  no binding: kept whole

    The same 'c<vid>:'/'u:' spelling `show i-sid` uses for a binding. Reading the
    cell whole left every LOCAL row - the only rows that are this switch's own -
    with no port, so a flex-UNI leaf's own MACs could not be put on a port at all.
    """
    found = _BINDING.fullmatch(interface)
    if not found:
        return interface, None
    return found["member"], int(found["vid"]) if found["vid"] else None


@parser("show i-sid mac-address-entry")
def parse_isid_mac_entries(output: Output) -> Iterator[IsidMacEntry]:
    """`show i-sid mac-address-entry` -> one IsidMacEntry per FDB entry.

    Cut by column: a LOCAL entry leaves DEST-SYSNAME, AREA-ROLE and AREA-NAME empty.
    The header and a NON-LOCAL row are from a real 9.4 capture (GNS3 round 5); a
    LOCAL row has only been seen in the doc-derived fixture so far.
    """
    table = output.table("I-SID", "MAC-ADDRESS", "DEST-MAC", "BVLAN")
    if table is None:
        return
    columns = Columns.locate(
        table.header,
        "I-SID",
        "STATUS",
        "MAC-ADDRESS",
        "INTERFACE",
        "TYPE",
        "DEST-MAC",
        "BVLAN",
        "DEST-SYSNAME",
        "AREA-ROLE",
        "AREA-NAME",
        # spill-tolerant (decision 0018): INTERFACE holds a port or an MLT and
        # DEST-SYSNAME a host name, either of which can be longer than its
        # column. This table is read on the migration night, against a MAC
        # baseline, to decide whether a re-patched link came back.
        shapes=(TOKEN, TOKEN, TOKEN, TOKEN, TOKEN, TOKEN, TOKEN, TEXT, TEXT, TEXT),
    )

    def build(cells: list[str]) -> IsidMacEntry:
        isid, status, address, interface, kind, dest, bvlan, sysname, role, area = cells
        if not isid.isdigit() or not interface or not kind:
            raise ValueError("line does not have the expected format")
        dest_mac = mac(dest)
        endpoint, customer_vid = _fdb_endpoint(interface)
        return IsidMacEntry(
            isid=int(isid),
            status=status,
            mac=mac(address),
            interface=interface,
            endpoint=endpoint,
            port=port_of(endpoint),
            customer_vid=customer_vid,
            entry_type=kind,
            dest_mac=None if dest_mac == _ZERO_MAC else dest_mac,
            bvlan=int(bvlan) or None,
            dest_sysname=free_text(sysname),
            area_role=optional(role),
            area_name=free_text(area),
        )

    yield from output.build_each(map(columns.cut, table.rows), build)
