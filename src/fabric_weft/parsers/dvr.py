"""DvR (Distributed Virtual Routing): `show dvr interfaces`.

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
from fabric_weft.values import flag, optional, optional_int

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
