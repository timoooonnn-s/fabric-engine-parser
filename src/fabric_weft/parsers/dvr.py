"""DvR (Distributed Virtual Routing): `show dvr interfaces`, `show dvr host-entries`.

A DvR Controller holds the routing interface for a subnet and advertises it to
the Leaves, which keep no routing config of their own. The interface table is
therefore the fabric's own statement of **which L2 I-SID carries which VLAN**,
read from a Controller rather than inferred from any one leaf - which is what a
migration needs in order to say whether a service already exists before it
creates one.

A switch with no DvR instance prints one line, `There is no DVR instance.`,
and that is not an error: it is the normal answer on every leaf. It is kept as
no records with nothing skipped, so `complete` stays True.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Iterator
from dataclasses import dataclass

from fabric_weft.output import Output
from fabric_weft.registry import parser
from fabric_weft.tables import TOKEN, Columns
from fabric_weft.values import flag, free_text, mac, optional, optional_int

# The whole answer on a switch that has no DvR instance. Matched on its own, not
# as an error: '%' and 'Error:' are what the device uses for those.
_NO_INSTANCE = re.compile(r"^\s*There is no DVR instance\.?\s*$", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class DvrInterface:
    """One DvR routing interface, as a Controller lists it."""

    address: str  # the interface's own IPv4 address
    mask: str
    l3_isid: int | None  # 0 on the GRT, an L3 VSN I-SID in a VRF
    vrf_id: int | None
    l2_isid: int  # the Layer 2 VSN that carries this subnet's VLAN
    vlan_id: int
    gateway: str | None  # the DvR gateway the hosts use
    admin_enabled: bool | None
    spbmc_enabled: bool | None
    igmp_version: int | None


def _ipv4(cell: str) -> str:
    ipaddress.IPv4Address(cell)  # raises ValueError on anything else
    return cell


@parser("show dvr interfaces")
def parse_dvr_interfaces(output: Output) -> Iterator[DvrInterface]:
    """`show dvr interfaces` -> one DvrInterface per routing interface.

    Cut by column rather than by a row pattern: the real 9.x header spreads
    ADMIN STATE / SPBMC STATE / IGMP VERSION over two header lines, the gateway
    column can be empty, and an L2ISID is seven digits beside a four-digit VLAN
    - a shape that is easy to transpose when counting whitespace. Spill
    tolerant (decision 0018): every cell is one word, and the I-SID and address
    columns are the ones that outgrow their headers.

    The gateway column has TWO spellings (decision 0027). A 9.1 Controller
    prints `GW IPv4`; the shape-only fixture this parser was written against had
    `GW-IPV4`, and nothing else did until a real Controller was read. Both are
    accepted, and the column stays anchored on `GW` rather than being re-pointed
    at `IPV4`: the VALUES start under `GW`, so locating the column on `IPV4`
    parses without raising and returns a gateway three characters short
    ('20.7.1' for '10.20.7.1'). `optional()` does not validate an address, so
    that would be a confidently wrong record - the one failure mode decision
    0005 promises cannot happen.
    """
    if any(_NO_INSTANCE.match(line) for line in output.lines):
        return  # no DvR here: the normal answer on a Leaf, and not an error
    table = output.table("INTERFACE", "L2ISID", "VLAN")
    if table is None:
        return
    labels: list[str | tuple[str, ...]] = [
        "INTERFACE",
        "MASK",
        "L3ISID",
        "VRFID",
        "L2ISID",
        "VLAN",
        ("GW-IPV4", "GW"),
        "STATE",
        "STATE",
        "VERSION",
    ]
    columns = Columns.locate(table.header, *labels, shapes=tuple(TOKEN for _ in labels))

    def build(cells: list[str]) -> DvrInterface:
        (address, mask, l3_isid, vrf_id, l2_isid, vlan_id, gateway, admin, spbmc, igmp) = cells
        return DvrInterface(
            address=_ipv4(address),
            mask=_ipv4(mask),
            l3_isid=optional_int(l3_isid),
            vrf_id=optional_int(vrf_id),
            l2_isid=int(l2_isid),
            vlan_id=int(vlan_id),
            gateway=optional(gateway),
            admin_enabled=flag(admin) if optional(admin) else None,
            spbmc_enabled=flag(spbmc) if optional(spbmc) else None,
            igmp_version=optional_int(igmp),
        )

    yield from output.build_each(columns.cut_rows(table.rows), build)


@dataclass(frozen=True, slots=True)
class DvrHostEntry:
    """One host a DvR node knows: its address, its MAC and which node owns it.

    In a DvR estate this table, not ARP, is where "where is this IP?" is
    answered - the Controllers hold the routing interfaces, so an edge switch
    has no ARP table to ask.
    """

    address: str
    mac_address: str
    l3_isid: int | None  # 0 on the GRT, an L3 VSN I-SID in a VRF
    l2_isid: int | None
    vrf_id: int | None
    #: The port the host is reached by, or `cpp` for the switch's own address.
    #: On an entry this node did not learn itself, this is the local path
    #: towards `next_hop`, NOT the far access port - see `owned_here`.
    port: str | None
    domain_id: int | None
    #: `LOCAL` for one of the switch's own addresses, `DYNAMIC` for a host it
    #: learned from ARP on its own UNI port.
    entry_type: str | None
    #: The node that owns the host: where to go and ask next.
    next_hop: str | None
    area: str | None
    area_name: str | None

    @property
    def is_switch_itself(self) -> bool:
        """A `LOCAL` entry: the switch's own interface address, not a host."""
        return (self.entry_type or "").upper() == "LOCAL"

    @property
    def owned_here(self) -> bool:
        """This node learned the host on its own UNI port, so `port` is real.

        A node only advertises hosts it learned itself (the 9.4 guide: a
        Controller "only distributes ARP entries that are locally learned on
        its own UNI ports"), so a DYNAMIC entry whose `next_hop` is this node
        is the one place `port` names the access port rather than a direction.
        """
        return (self.entry_type or "").upper() == "DYNAMIC"


@parser("show dvr host-entries")
def parse_dvr_host_entries(output: Output) -> Iterator[DvrHostEntry]:
    """`show dvr host-entries` -> one DvrHostEntry per row.

    **An empty table is not evidence that a host does not exist.** Read on a
    two-Controller domain on 9.4.0.0, each Controller returned only the hosts
    on its own UNI ports: `show dvr host-entries ipv4 <the other one's host>`
    answered `0 out of 2` rather than naming the node that had it. A caller
    that asks one node and reports "not found" is reporting that it asked the
    wrong node. Ask every DvR node and merge.

    Like `show dvr interfaces`, a switch with no instance prints `There is no
    DVR instance.` and that is no error - it is the answer on every node that
    is not in the domain.
    """
    if any(_NO_INSTANCE.match(line) for line in output.lines):
        return
    table = output.table("IP-ADDRESS", "MAC-ADDRESS", "TYPE")
    if table is None:
        return
    # The header is two lines: HOST / L3VSN / L2VSN / DOMAIN sit above
    # MAC-ADDRESS / ISID / ISID / ID. Each label is taken from whichever line
    # carries it next, which is what `locate` does with a multi-line header.
    # NEXT HOP is two words, so the column is anchored on NEXT.
    labels: list[str | tuple[str, ...]] = [
        "IP-ADDRESS",
        "MAC-ADDRESS",
        "ISID",
        "ISID",
        "VRFID",
        "PORT",
        "ID",
        "TYPE",
        "NEXT",
        "AREA",
        "AREA-NAME",
    ]
    columns = Columns.locate(table.header, *labels, shapes=tuple(TOKEN for _ in labels))

    def build(cells: list[str]) -> DvrHostEntry:
        (
            address,
            mac_address,
            l3_isid,
            l2_isid,
            vrf_id,
            where,
            domain_id,
            entry_type,
            next_hop,
            area,
            area_name,
        ) = cells
        return DvrHostEntry(
            address=_ipv4(address),
            mac_address=mac(mac_address),
            l3_isid=optional_int(l3_isid),
            l2_isid=optional_int(l2_isid),
            vrf_id=optional_int(vrf_id),
            port=optional(where),
            domain_id=optional_int(domain_id),
            entry_type=optional(entry_type),
            next_hop=optional(next_hop),
            area=optional(area),
            area_name=optional(area_name),
        )

    yield from output.build_each(columns.cut_rows(table.rows), build)


_MEMBER_TOTAL = re.compile(r"^(?P<shown>\d+) out of (?P<total>\d+) Total Num of DVR Members")


@dataclass(frozen=True, slots=True)
class DvrMember:
    """One node of a DvR domain, as one node of that domain sees it."""

    system_name: str
    nick_name: str | None
    nodal_mac: str | None
    #: `Controller` or `Leaf`.
    role: str | None
    spb_cost: int | None

    #: The domain's OWN count of its members, taken from the footer, repeated on
    #: every row of the same answer.
    #:
    #: It is here because a node lists only the members it has resolved - a
    #: Controller with a peer it has not paired with prints `1 out of 2` and
    #: names only itself. Anything deciding "have I asked the whole domain?"
    #: has to compare against this and not against the number of rows, or it
    #: will mistake a partial view for the membership.
    declared_total: int | None

    @property
    def is_controller(self) -> bool:
        return (self.role or "").strip().lower() == "controller"

    @property
    def is_leaf(self) -> bool:
        return (self.role or "").strip().lower() == "leaf"


@parser("show dvr members")
def parse_dvr_members(output: Output) -> Iterator[DvrMember]:
    """Read `show dvr members`.

    Needed by anything that searches a DvR estate: `show dvr host-entries`
    answers only for the hosts on the asked node's own ports, so a search has to
    ask every member, and this is the only command that says how many there are.
    """
    if any(_NO_INSTANCE.match(line) for line in output.lines):
        return

    total: int | None = None
    for line in output.lines:
        if found := _MEMBER_TOTAL.match(line.strip()):
            total = int(found["total"])
            break

    # Single-word labels: `has_columns` matches tokens, so "System Name" never
    # matches, and the values start under "System" anyway.
    table = output.table("System", "Nick-Name", "Role")
    if table is None:
        return

    labels: list[str | tuple[str, ...]] = [
        "System",
        "Nick-Name",
        "Nodal",
        "Role",
        ("SPB", "SPB-Cost"),
    ]
    columns = Columns.locate(table.header, *labels, shapes=tuple(TOKEN for _ in labels))
    if columns is None:
        return

    def build(cells: list[str]) -> DvrMember:
        return DvrMember(
            system_name=free_text(cells[0]) or "",
            nick_name=optional(cells[1]),
            nodal_mac=mac(cells[2]),
            role=optional(cells[3]),
            spb_cost=optional_int(cells[4]),
            declared_total=total,
        )

    yield from output.build_each(columns.cut_rows(table.rows), build)
