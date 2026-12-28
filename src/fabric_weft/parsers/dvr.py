"""DvR (Distributed Virtual Routing).

`show dvr`, `show dvr interfaces`, `show dvr members`, `show dvr backbone-members`,
and the three route tables: `show dvr database`, `show dvr routes`,
`show dvr backbone-entries`.

A DvR Controller holds the routing interface for a subnet and advertises it to
the Leaves, which keep no routing config of their own. The interface table is
therefore the fabric's own statement of **which L2 I-SID carries which VLAN**,
read from a Controller rather than inferred from any one leaf - which is what a
migration needs in order to say whether a service already exists before it
creates one.

The three route tables answer different questions and are easy to confuse:

* `show dvr routes` - the SUBNET routes this node advertises to its domain.
  Missing here means the Leaves will not learn it, however healthy the
  interface looks.
* `show dvr database` - everything the node holds, subnets and host routes,
  home area and remote. What it is actually working from.
* `show dvr backbone-entries` - the host entries that arrived over the SPB
  backbone, each with the Controller that advertised it. On a DvR estate this
  is what answers "which switch has that host" without asking every node.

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
from fabric_weft.values import (
    NO_ARGUMENTS,
    flag,
    free_text,
    mac,
    optional,
    optional_as,
    optional_int,
)

# The whole answer on a switch that has no DvR instance. Matched on its own, not
# as an error: '%' and 'Error:' are what the device uses for those.
_NO_INSTANCE = re.compile(r"^\s*There is no DVR instance\.?\s*$", re.IGNORECASE)
# The whole answer when a Controller-only command reaches a Leaf. 9.4 prints
# `can not` as two words; `cannot` is accepted in case another release closes
# the gap. Read exactly like `There is no DVR instance.`: an ANSWER, with no
# records and nothing skipped.
#
# Without this the table lookup fails and the output becomes a SKIPPED line,
# which a caller cannot tell from output it failed to read. On a DvR estate
# that is one skip per Leaf per sweep, saying "could not be read" about a
# question the node answered perfectly clearly - and a skip must never be
# mistaken for a fact, in either direction.
_NOT_ON_A_LEAF = re.compile(
    r"^\s*This command can ?not be executed on DVR Leaf\.?\s*$", re.IGNORECASE
)


def _not_this_node(output: Output) -> bool:
    """True when the switch answered that the question is not for it.

    Two spellings of the same thing: no DvR at all, or DvR in the Leaf role
    being asked something only a Controller can answer.
    """
    return any(_NO_INSTANCE.match(line) or _NOT_ON_A_LEAF.match(line) for line in output.lines)


_BACKBONE_TOTAL = re.compile(
    r"^(?P<scope>Home|Remote):\s+(?P<shown>\d+) out of (?P<total>\d+) "
    r"Total Num of DVR Backbone Members"
)
_HOST_TOTAL = re.compile(
    r"^(?P<scope>Home|Remote):\s+(?P<shown>\d+) out of (?P<total>\d+) "
    r"Total Num of DVR Host Entries"
)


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
    if _not_this_node(output):
        return  # no DvR here: the normal answer on a Leaf, and not an error
    table = output.table("INTERFACE", "L2ISID", "VLAN")
    if table is None:
        return
    # A LEAF PRINTS THIS TABLE WITHOUT THE ADMIN STATE COLUMN. A Leaf holds no
    # routing interfaces - `dvr-leaf-mode` removes every platform VLAN - so
    # there is nothing to administer and the switch leaves the column out.
    # A Controller's header carries two `State` words (Admin State, SPBMC
    # State) and a Leaf's carries one, so locating a second `STATE` raised
    # `column 'STATE' not found in header` and the whole table became a skipped
    # line. In strict mode that is a ParseError; outside it, a caller asking a
    # Leaf for its DvR interfaces got "could not read" rather than the plain
    # truth, which is that a Leaf has none. On every Leaf in every domain.
    has_admin = any("ADMIN" in line.upper() for line in table.header)
    labels: list[str | tuple[str, ...]] = [
        "INTERFACE",
        "MASK",
        "L3ISID",
        "VRFID",
        "L2ISID",
        "VLAN",
        ("GW-IPV4", "GW"),
        *(["STATE"] if has_admin else []),
        "STATE",
        "VERSION",
    ]
    columns = Columns.locate(table.header, *labels, shapes=tuple(TOKEN for _ in labels))

    def build(cells: list[str]) -> DvrInterface:
        address, mask, l3_isid, vrf_id, l2_isid, vlan_id, gateway, *rest = cells
        # no Admin State column -> the switch said nothing about it, which is
        # None, not False: False would claim the interface is administratively
        # disabled on a switch that never offered an opinion.
        admin = rest.pop(0) if has_admin else ""
        spbmc, igmp = rest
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

    #: The two footer counts, repeated on every row of the same answer.
    #:
    #: `remote_total` is the one that matters and the reason they are here. A
    #: node that has paired with its domain holds entries DISTRIBUTED from the
    #: other nodes, and reports them under `Remote:`. One reporting
    #: `Remote: 0 out of 0` has paired with nobody, so its silence about a host
    #: means only that the host is not on ITS ports - which reads exactly like
    #: the host not existing. Without this, the two cases cannot be told apart.
    home_total: int | None = None
    remote_total: int | None = None

    @property
    def is_switch_itself(self) -> bool:
        """A `LOCAL` entry: the switch's own interface address, not a host."""
        return (self.entry_type or "").upper() == "LOCAL"

    #: This node's own DvR name, taken from the `LOCAL` rows of the same answer.
    #:
    #: The table never labels which node is answering, so it has to be inferred:
    #: a `LOCAL` row is one of the switch's own interface addresses, and its
    #: `NEXT HOP` is therefore the switch itself. Without it `owned_here` cannot
    #: be decided at all - see that property.
    self_name: str | None = None

    @property
    def owned_here(self) -> bool:
        """This node learned the host on its own UNI port, so `port` is real.

        A node only advertises hosts it learned itself (the 9.4 guide: a
        Controller "only distributes ARP entries that are locally learned on its
        own UNI ports"), so a DYNAMIC entry whose `next_hop` is THIS node is the
        one place `port` names the access port rather than a direction.

        `DYNAMIC` alone is not that test, and reading it as one is how a tool
        reports the wrong switch with confidence. In a paired domain a node
        holds the entries its peers distributed, and they are DYNAMIC too: on
        fe-01, fe-02's host appears as `DYNAMIC … PORT 1/1 … NEXT HOP fe-02`,
        where `1/1` is fe-01's fabric uplink. Treating that as the access port
        names a real switch and a real port, neither of which has the host on
        it. A domain whose nodes have not paired never shows this, because every
        entry a node holds is its own - which is why it has to be tested for and
        not noticed.
        """
        if (self.entry_type or "").upper() != "DYNAMIC":
            return False
        if self.self_name is None or self.next_hop is None:
            return False
        return self.self_name.strip().lower() == self.next_hop.strip().lower()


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
    if _not_this_node(output):
        return
    table = output.table("IP-ADDRESS", "MAC-ADDRESS", "TYPE")
    if table is None:
        return
    # The header is two lines: HOST / L3VSN / L2VSN / DOMAIN sit above
    # MAC-ADDRESS / ISID / ISID / ID. Each label is taken from whichever line
    # carries it next, which is what `locate` does with a multi-line header.
    # NEXT HOP is two words, so the column is anchored on NEXT.
    # The two footer counts, read before the rows so every record carries them.
    scopes: dict[str, int] = {}
    for line in output.lines:
        if found := _HOST_TOTAL.match(line.strip()):
            scopes[found["scope"].lower()] = int(found["total"])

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

    # Which node is answering, from its own LOCAL rows. Done before the records
    # are built, because every one of them needs it.
    answering: str | None = None
    for row in columns.cut_rows(table.rows):
        if (row[7] or "").strip().upper() == "LOCAL" and (row[8] or "").strip():
            answering = row[8].strip()
            break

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
            self_name=answering,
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
            home_total=scopes.get("home"),
            remote_total=scopes.get("remote"),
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

    #: How many members THIS node has resolved, from the same footer.
    #:
    #: `resolved_here == declared_total` is the test for "this node can see the
    #: whole domain", and therefore for whether its host table can be trusted as
    #: the domain's answer rather than just its own. A node reporting
    #: `1 out of 4` has paired with nobody, and anything it says about hosts
    #: covers only its own ports.
    resolved_here: int | None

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
    if _not_this_node(output):
        return

    total: int | None = None
    shown: int | None = None
    for line in output.lines:
        if found := _MEMBER_TOTAL.match(line.strip()):
            total = int(found["total"])
            shown = int(found["shown"])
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
            resolved_here=shown,
            declared_total=total,
        )

    yield from output.build_each(columns.cut_rows(table.rows), build)


@dataclass(frozen=True, slots=True)
class DvrSummary:
    """This node's own DvR instance (`show dvr`).

    Every other DvR command answers about the domain; this one answers about the
    switch in front of you, and it is the only one that says what that switch
    *is*. A Leaf and a Controller print the same tables with different meanings:
    a Controller owns the routing interfaces and advertises them, a Leaf holds
    none of its own and follows. Reading a Leaf's `show dvr interfaces` as the
    domain's statement of which I-SID carries which VLAN is wrong, and this is
    the command that tells you not to.
    """

    domain_id: int | None
    #: The DvR domain's own I-SID, and the backbone one that carries the
    #: domain's control traffic. Both are advertised, so a mismatch between two
    #: nodes that believe they are in one domain is visible here.
    domain_isid: int | None
    backbone_isid: int | None
    #: `Controller` or `Leaf`, as printed.
    role: str | None
    #: `My SYS ID`: this node's nodal MAC, which is what `show dvr members` and
    #: `show dvr backbone-members` list it under. It is printed in MAC form
    #: (`0c:29:e9:2f:00:84`), not in the dotted SPB system-id form, so it is
    #: read as a MAC and compares directly against `DvrMember.nodal_mac`.
    system_id: str | None
    #: `Up` or `Down`, as printed. See `up`.
    operational_state: str | None
    #: The virtual MAC the hosts in this domain use as their default gateway.
    #: Every Controller of a domain answers on it, which is what lets a host
    #: keep its ARP entry while the node it was talking to reboots.
    gateway_mac: str | None
    inject_default_route_disabled: bool | None
    vrrp_on_dvr_isids: bool | None
    vrrp_priority: int | None

    @property
    def is_controller(self) -> bool:
        return (self.role or "").strip().lower() == "controller"

    @property
    def is_leaf(self) -> bool:
        return (self.role or "").strip().lower() == "leaf"

    @property
    def up(self) -> bool | None:
        """True, False, or None when the switch did not print a state.

        None is not False. A DvR instance that exists and did not report its
        state is not a DvR instance that is down, and a caller that treats the
        two alike reports an outage that nobody can find.
        """
        if self.operational_state is None:
            return None
        return flag(self.operational_state)


@parser("show dvr", arguments=NO_ARGUMENTS)
def parse_dvr_summary(output: Output) -> Iterator[DvrSummary]:
    """`show dvr` -> one DvrSummary, or nothing at all.

    A switch with no DvR instance prints `There is no DVR instance.` and that is
    no error - it is the answer on every node of a fabric that does not use DvR,
    which is most of them. It is kept as no records with nothing skipped, so a
    caller reading `complete` sees a switch that answered, and one asking for
    the record sees that there is none. Those are different questions and a skip
    would have conflated them.

    The body is a `key : value` block with no section header, so it lands in the
    unnamed section. A key whose value is blank - `VRRP Election` on a node
    that has held no election - is absent from that mapping rather than present
    and empty, so every field here tolerates a missing key.
    """
    if _not_this_node(output):
        return

    settings = output.section("", required=False)
    if not settings or "Role" not in settings:
        output.skip("", "no 'Role' setting: not a DVR summary block")
        return

    def value(key: str) -> str:
        return settings.get(key, "")

    try:
        yield DvrSummary(
            domain_id=optional_int(value("Domain ID")),
            domain_isid=optional_int(value("Domain ISID")),
            backbone_isid=optional_int(value("Backbone ISID")),
            role=optional(value("Role")),
            system_id=optional_as(mac, value("My SYS ID")),
            operational_state=optional(value("Operational State")),
            gateway_mac=optional_as(mac, value("GW MAC")),
            inject_default_route_disabled=optional_as(
                flag, value("InjectDefaultRouteDisable(GRT)")
            ),
            vrrp_on_dvr_isids=optional_as(flag, value("VRRP on DVR I-SIDs")),
            vrrp_priority=optional_int(value("VRRP Priority")),
        )
    except ValueError as error:
        output.skip("", f"the DVR summary could not be read: {error}")


@dataclass(frozen=True, slots=True)
class DvrBackboneMember:
    """One DvR node as the backbone sees it (`show dvr backbone-members`).

    `show dvr members` lists this node's own domain. This lists what the SPB
    backbone carries, which is every DvR domain reachable across the fabric,
    split by area: `Home` for this node's own area and `Remote` for the rest.
    It is the DvR equivalent of looking at IS-IS adjacencies rather than at one
    switch's config - the fabric's statement of who is there, read from a node
    that is in it.
    """

    system_name: str
    nick_name: str | None
    nodal_mac: str | None
    #: `Controller` or `Leaf`, as printed.
    role: str | None
    #: The domain this member belongs to. Two nodes printing the same
    #: `domain_id` from different areas are two domains, not one.
    domain_id: int | None
    #: `HOME` for this node's own area, otherwise the remote area, as printed.
    area: str | None
    area_name: str | None
    #: The two footers, repeated on every row of the same answer. `show dvr
    #: backbone-members` counts Home and Remote separately, so a node that has
    #: resolved its own area fully and no remote one at all says so in two
    #: numbers and not one.
    home_resolved: int | None
    home_total: int | None
    remote_resolved: int | None
    remote_total: int | None

    @property
    def is_home(self) -> bool:
        return (self.area or "").strip().upper() == "HOME"

    @property
    def is_controller(self) -> bool:
        return (self.role or "").strip().lower() == "controller"

    @property
    def is_leaf(self) -> bool:
        return (self.role or "").strip().lower() == "leaf"


@parser("show dvr backbone-members")
def parse_dvr_backbone_members(output: Output) -> Iterator[DvrBackboneMember]:
    """`show dvr backbone-members` -> one DvrBackboneMember per node.

    The footers are read before the table because they belong to the whole
    answer rather than to a row, and because a node that has resolved nobody
    prints them over an empty table - which is a different thing from a node
    that printed no table at all.
    """
    if _not_this_node(output):
        return

    counts: dict[str, tuple[int, int]] = {}
    for line in output.lines:
        if found := _BACKBONE_TOTAL.match(line.strip()):
            counts[found["scope"].lower()] = (int(found["shown"]), int(found["total"]))

    home = counts.get("home", (None, None))
    remote = counts.get("remote", (None, None))

    # Single-word labels: 'System Name' and 'Nodal MAC' spread over one header
    # line, and the values begin under the first word of each.
    table = output.table("System", "Nick-Name", "Role")
    if table is None:
        return

    labels: list[str | tuple[str, ...]] = [
        "System",
        "Nick-Name",
        "Nodal",
        "Role",
        "Domain",
        "Area",
        "Area-Name",
    ]
    columns = Columns.locate(table.header, *labels, shapes=tuple(TOKEN for _ in labels))
    if columns is None:
        return

    def build(cells: list[str]) -> DvrBackboneMember:
        return DvrBackboneMember(
            system_name=free_text(cells[0]) or "",
            nick_name=optional(cells[1]),
            nodal_mac=mac(cells[2]) if optional(cells[2]) else None,
            role=optional(cells[3]),
            domain_id=optional_int(cells[4]),
            area=optional(cells[5]),
            area_name=optional(cells[6]),
            home_resolved=home[0],
            home_total=home[1],
            remote_resolved=remote[0],
            remote_total=remote[1],
        )

    yield from output.build_each(columns.cut_rows(table.rows), build)


# '0 day(s), 00:02:09' - four words with a comma, in one column, which no TOKEN
# can hold. The day part is optional so a clock-only age still reads.
_AGE = re.compile(r"(?:\d+\s+day\(s\),\s+)?[\d:]+")
_DATABASE_TOTAL = re.compile(
    r"^(?P<scope>Home|Remote):\s+(?P<shown>\d+) out of (?P<total>\d+) "
    r"Total Num of DVR Database"
)
_BACKBONE_ROUTE_TOTAL = re.compile(
    r"^(?P<scope>Home|Remote):\s+(?P<shown>\d+) out of (?P<total>\d+) "
    r"Total Num of DVR Backbone Routes"
)
_ROUTE_TOTAL = re.compile(r"^(?P<shown>\d+) out of (?P<total>\d+) Total Num of DVR Routes")
#: The outgoing interface of a route that ends on the switch itself rather than
#: on one of its ports. `cpp` is the control-plane port - see `on_a_port`.
_CONTROL_PLANE = frozenset({"cpp", "cpu"})


def _prefix_length(mask: str) -> int | None:
    """The mask as a prefix length, or None when it is not a contiguous mask.

    None rather than a raised ValueError: a row whose other cells are sound is
    worth keeping, and a caller comparing prefix lengths can see that this one
    has none. The mask itself is kept as printed either way.
    """
    try:
        return ipaddress.IPv4Network(f"0.0.0.0/{mask.strip()}").prefixlen
    except ValueError:
        return None


@dataclass(frozen=True, slots=True)
class DvrDatabaseEntry:
    """One route in a DvR node's database: everything it holds, home and remote.

    This is the widest of the three route tables. `show dvr routes` lists the
    subnet routes DvR distributes; `show dvr backbone-entries` lists the host
    entries that came in over the backbone; this lists what the node is actually
    working from, both together, and is therefore the one to read when the
    question is "does this node know how to reach that address".
    """

    destination: str
    mask: str
    next_hop: str | None  # a DvR node's name, not an address
    vrf_id: int | None
    l3_isid: int | None  # 0 on the GRT, an L3 VSN I-SID in a VRF
    l2_isid: int | None  # the Layer 2 VSN that carries the subnet
    #: The port the route leaves by, or `cpp` - see `on_a_port`.
    outgoing_interface: str | None
    spb_cost: int | None
    prefix_cost: int | None
    age: str | None  # as printed: '0 day(s), 00:02:09'
    #: `HOME` for this node's own area, otherwise the remote area, as printed.
    area: str | None
    area_name: str | None

    #: The two footer counts, repeated on every row of the same answer.
    #:
    #: Read for the same reason as on `DvrHostEntry`: a node that has paired
    #: with nobody reports `Remote: 0 out of 0`, and its database then covers
    #: only what it learned itself. A caller that reads an empty answer as "no
    #: such route in the domain" is reporting that it asked a node which cannot
    #: see the domain.
    home_total: int | None = None
    remote_total: int | None = None

    @property
    def prefix_length(self) -> int | None:
        """The mask as a prefix length, or None when the mask is not contiguous."""
        return _prefix_length(self.mask)

    @property
    def is_host_route(self) -> bool:
        """A /32: one address, not a subnet. DvR distributes these per host."""
        return self.prefix_length == 32

    @property
    def is_home(self) -> bool:
        return (self.area or "").strip().upper() == "HOME"

    @property
    def on_a_port(self) -> bool | None:
        """True when `outgoing_interface` names a port, False when the route
        ends on the switch itself, None when the column was blank.

        `cpp` is the control-plane port: the route terminates on this switch -
        it is the gateway for that subnet, or the address is its own. Reporting
        `cpp` as the access port names a port that does not exist on any switch,
        which is worse than reporting nothing: it is a plausible answer, and the
        engineer goes and looks at it. In the dvr4 captures each Controller
        prints its subnet and its own two addresses on `cpp` and exactly one
        host on a real port (`1/4`), so a tool that did not separate them would
        name three ports for every one that is real.
        """
        if self.outgoing_interface is None:
            return None
        return self.outgoing_interface.strip().lower() not in _CONTROL_PLANE


@parser("show dvr database")
def parse_dvr_database(output: Output) -> Iterator[DvrDatabaseEntry]:
    """`show dvr database` -> one DvrDatabaseEntry per row."""
    if _not_this_node(output):
        return

    scopes: dict[str, int] = {}
    for line in output.lines:
        if found := _DATABASE_TOTAL.match(line.strip()):
            scopes[found["scope"].lower()] = int(found["total"])

    table = output.table("DEST", "MASK", "AGE")
    if table is None:
        return

    # A two-line header, and on 9.4 a MISALIGNED one. `SPB` and `PREFIX` on the
    # upper line sit over the two cost values; the lower line's `COST COST   AGE`
    # is ten characters right of all three, so the age begins under the second
    # `COST`. The two costs are therefore anchored on the upper line's words,
    # and the age column drops its anchor and is found by its shape - see
    # `Columns.after_previous`. Anchored on `AGE` instead, every row of both
    # captures was skipped with "invalid literal for int(): 'day(s),'": loudly
    # wrong rather than quietly, which is the only reason this was cheap to find.
    labels: list[str | tuple[str, ...]] = [
        "DEST",
        "MASK",
        "NEXT",
        "VRFID",
        "ISID",
        "ISID",
        "INTERFACE",
        "SPB",
        "PREFIX",
        "AGE",
        "AREA",
        "AREA-NAME",
    ]
    age = labels.index("AGE")
    shapes = tuple(_AGE if index == age else TOKEN for index in range(len(labels)))
    columns = Columns.locate(table.header, *labels, shapes=shapes).after_previous(age)

    def build(cells: list[str]) -> DvrDatabaseEntry:
        return DvrDatabaseEntry(
            destination=_ipv4(cells[0]),
            mask=cells[1].strip(),
            next_hop=free_text(cells[2]),
            vrf_id=optional_int(cells[3]),
            l3_isid=optional_int(cells[4]),
            l2_isid=optional_int(cells[5]),
            outgoing_interface=optional(cells[6]),
            spb_cost=optional_int(cells[7]),
            prefix_cost=optional_int(cells[8]),
            age=optional(cells[9]),
            area=optional(cells[10]),
            area_name=optional(cells[11]),
            home_total=scopes.get("home"),
            remote_total=scopes.get("remote"),
        )

    yield from output.build_each(columns.cut_rows(table.rows), build)


@dataclass(frozen=True, slots=True)
class DvrRoute:
    """One route DvR distributes to its domain: a subnet, not a host.

    `show dvr routes` is the node's statement of what it ADVERTISES, where
    `show dvr database` is what it holds. A subnet that is missing here is a
    subnet the Leaves will not learn, however healthy the interface looks.
    """

    destination: str
    mask: str
    next_hop: str | None  # a DvR node's name
    vrf_id: int | None
    l3_isid: int | None
    l2_isid: int | None
    #: `E` (ECMP) or `R` (redistributed), by the legend under the table; None
    #: for the plain '-' that an ordinary DvR route prints.
    route_type: str | None
    cost: int | None

    #: The one footer, repeated on every row: how many of the node's routes
    #: this answer showed, and how many it has.
    shown: int | None = None
    declared_total: int | None = None

    @property
    def prefix_length(self) -> int | None:
        return _prefix_length(self.mask)

    @property
    def is_ecmp(self) -> bool:
        return (self.route_type or "").strip().upper() == "E"

    @property
    def is_redistributed(self) -> bool:
        """Learned from outside DvR (a static route, OSPF, BGP) and injected.

        Worth separating: a redistributed route disappears when the thing that
        fed it does, which is a different fault from a DvR one.
        """
        return (self.route_type or "").strip().upper() == "R"


@parser("show dvr routes")
def parse_dvr_routes(output: Output) -> Iterator[DvrRoute]:
    """`show dvr routes` -> one DvrRoute per row."""
    if _not_this_node(output):
        return

    shown = total = None
    for line in output.lines:
        if found := _ROUTE_TOTAL.match(line.strip()):
            shown, total = int(found["shown"]), int(found["total"])

    table = output.table("DEST", "MASK", "TYPE")
    if table is None:
        return

    labels: list[str | tuple[str, ...]] = [
        "DEST",
        "MASK",
        "NEXT",
        "VRFID",
        "ISID",
        "ISID",
        "TYPE",
        "COST",
    ]
    columns = Columns.locate(table.header, *labels, shapes=tuple(TOKEN for _ in labels))

    def build(cells: list[str]) -> DvrRoute:
        return DvrRoute(
            destination=_ipv4(cells[0]),
            mask=cells[1].strip(),
            next_hop=free_text(cells[2]),
            vrf_id=optional_int(cells[3]),
            l3_isid=optional_int(cells[4]),
            l2_isid=optional_int(cells[5]),
            route_type=optional(cells[6]),
            cost=optional_int(cells[7]),
            shown=shown,
            declared_total=total,
        )

    yield from output.build_each(columns.cut_rows(table.rows), build)


@dataclass(frozen=True, slots=True)
class DvrBackboneEntry:
    """One host entry carried over the SPB backbone, with the node that sent it.

    This is the table that answers "which switch has that host" on a DvR estate
    without asking every node: `ADV-CONTROLLER` is the Controller that learned
    the host on its own UNI port and advertised it. `show dvr host-entries` on
    one node answers only for that node's ports (see `DvrHostEntry.owned_here`);
    this one names the owner.
    """

    address: str
    mac_address: str | None
    l3_isid: int | None
    l2_isid: int | None  # the Layer 2 VSN the host sits in
    domain_id: int | None
    #: The Controller that advertised the host. The answer to "where is it".
    adv_controller: str | None
    next_hop: str | None
    #: `HOME` for this node's own area, otherwise the remote area, as printed.
    area: str | None
    area_name: str | None

    #: The two footer counts, repeated on every row of the same answer.
    #:
    #: `Remote: 0 out of 0` on a node that should have peers means the backbone
    #: has told it nothing, so an address missing from this table says nothing
    #: about whether the address exists. Both dvr4 Controllers print exactly
    #: that, and each holds only its own host.
    home_total: int | None = None
    remote_total: int | None = None

    @property
    def is_home(self) -> bool:
        return (self.area or "").strip().upper() == "HOME"

    @property
    def advertised_by_itself(self) -> bool:
        """The advertising Controller is also the next hop: the entry came
        straight from the node that owns the host, not relayed through another.
        """
        if self.adv_controller is None or self.next_hop is None:
            return False
        return self.adv_controller.strip().lower() == self.next_hop.strip().lower()


@parser("show dvr backbone-entries")
def parse_dvr_backbone_entries(output: Output) -> Iterator[DvrBackboneEntry]:
    """`show dvr backbone-entries` -> one DvrBackboneEntry per row."""
    if _not_this_node(output):
        return

    scopes: dict[str, int] = {}
    for line in output.lines:
        if found := _BACKBONE_ROUTE_TOTAL.match(line.strip()):
            scopes[found["scope"].lower()] = int(found["total"])

    table = output.table("IP-ADDRESS", "MAC-ADDRESS", "ADV-CONTROLLER")
    if table is None:
        return

    # HOST / L3VSN / L2VSN / DOMAIN sit above MAC-ADDRESS / ISID / ISID / ID,
    # and NEXT HOP is two words, so the column is anchored on NEXT.
    labels: list[str | tuple[str, ...]] = [
        "IP-ADDRESS",
        "MAC-ADDRESS",
        "ISID",
        "ISID",
        "ID",
        "ADV-CONTROLLER",
        "NEXT",
        "AREA",
        "AREA-NAME",
    ]
    columns = Columns.locate(table.header, *labels, shapes=tuple(TOKEN for _ in labels))

    def build(cells: list[str]) -> DvrBackboneEntry:
        return DvrBackboneEntry(
            address=_ipv4(cells[0]),
            mac_address=mac(cells[1]) if optional(cells[1]) else None,
            l3_isid=optional_int(cells[2]),
            l2_isid=optional_int(cells[3]),
            domain_id=optional_int(cells[4]),
            adv_controller=free_text(cells[5]),
            next_hop=free_text(cells[6]),
            area=optional(cells[7]),
            area_name=optional(cells[8]),
            home_total=scopes.get("home"),
            remote_total=scopes.get("remote"),
        )

    yield from output.build_each(columns.cut_rows(table.rows), build)
