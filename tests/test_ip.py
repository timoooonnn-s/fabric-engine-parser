from __future__ import annotations

from fabric_weft import parse, parse_arp_entries, parse_ip_routes
from fabric_weft.parsers.ip import IpInterface

ROUTES = """\
                                                IP Route - VRF blue
========================================================================================================================
                                                     NH                      INTER
DST             MASK            NEXT                 VRF/ISID         COST   FACE     PROT   AGE TYPE   PRF ACCESS
------------------------------------------------------------------------------------------------------------------------
10.100.4.0      255.255.255.0   fe-04                blue             20     4051     ISIS   0   IBSV   7   Trusted
10.100.5.0      255.255.0.0     10.100.3.1           -                1      103      LOC    0   DB     0   Trusted
"""


def test_route_prefix_is_checked_and_vrf_comes_from_the_title() -> None:
    result = parse_ip_routes(ROUTES)
    (route,) = result.records
    assert (route.vrf, route.prefix, route.next_hop) == ("blue", "10.100.4.0/24", "fe-04")
    # 10.100.5.0/16 has host bits set: reported, not silently turned into 10.100.0.0/16
    assert result.skipped[0].reason.endswith("has host bits set")


ARP = """\
========================================================================================================================
                                                 IP Arp - GlobalRouter
========================================================================================================================
IP_ADDRESS      MAC_ADDRESS        VLAN  PORT                 TYPE    TTL(10 Sec) TUNNEL             L3 ACCESS
------------------------------------------------------------------------------------------------------------------------
10.10.10.14     00:50:79:66:68:01  10    1/2                  DYNAMIC 2149        fe-04              GlobalRouter
10.255.0.3      00:00:00:00:00:01  -     -                    LOCAL   2160                           GlobalRouter
"""


def test_arp_ttl_is_in_seconds_and_placeholders_are_none() -> None:
    remote, clip = parse_arp_entries(ARP, strict=True)
    assert (remote.ttl_seconds, remote.tunnel, remote.port) == (21490, "fe-04", "1/2")
    assert (clip.vlan_id, clip.port, clip.tunnel) == (None, None, None)


# --- show ip interface, which had no test of its own ------------------------

# No test asserted a single field of this record - the goldens were holding all
# of it - and the goldens cannot tell some of its columns apart. Every IP
# interface in all 10 rows of `show ip interface` reads `enable up`, so
# `admin_enabled` and `oper_up` agree in every one; `vrf` and `l3_access` both
# read `GlobalRouter` from two different places in every row of every variant,
# and `brouter_port` and `ipsec_enabled` are `false`/`disable` in all of them.
#
# One capture does distinguish admin from oper: a single interface in
# `show ip interface vrf blue` on lab6-fe-03. That golden alone stands between
# a swap of those two columns and a green suite. This table says it on purpose
# instead: the header is the real 9.4 one, and no two cells in a row agree.
INTERFACES = """\
========================================================================================================================
                                              IP Interface - GlobalRouter
========================================================================================================================
INTERFACE    IP               NET              ADMIN      OPER     VLAN  BROUTER    IPSEC   ACCESS             IP
             ADDRESS          MASK             STATUS     STATE    ID    PORT       STATE                      NAME
------------------------------------------------------------------------------------------------------------------------
Vlan10       10.10.10.1       255.255.255.0    enable     down     10    false      disable GlobalRouter
Vlan20       10.10.20.1       255.255.255.0    disable    down     20    false      disable GlobalRouter
Port1/5      10.10.30.1       255.255.255.252  enable     up       --    true       enable  blue               uplink-to-core
"""


def by_interface(text: str) -> dict[str, IpInterface]:
    result = parse("show ip interface", text)
    assert not result.skipped, result.skipped
    return {r.interface: r for r in result.records}


def test_admin_status_and_oper_state_are_not_the_same_column() -> None:
    """The distinction a caller branches on, and no capture contains.

    An interface that is administratively enabled and operationally down is the
    one worth reporting: somebody configured it, and it is not passing traffic.
    An interface that is simply disabled is not a finding. If the two columns
    were read into each other, every capture would still parse to the same
    goldens, and a check asking `admin_enabled and not oper_up` would silently
    never fire - or fire on every disabled interface.
    """
    interfaces = by_interface(INTERFACES)
    assert (interfaces["Vlan10"].admin_enabled, interfaces["Vlan10"].oper_up) == (True, False)
    assert (interfaces["Vlan20"].admin_enabled, interfaces["Vlan20"].oper_up) == (False, False)
    assert (interfaces["Port1/5"].admin_enabled, interfaces["Port1/5"].oper_up) == (True, True)


def test_brouter_and_ipsec_are_not_the_same_column() -> None:
    """Both are `false`/`disable` on every captured interface."""
    interfaces = by_interface(INTERFACES)
    assert (interfaces["Vlan10"].brouter_port, interfaces["Vlan10"].ipsec_enabled) == (False, False)
    assert (interfaces["Port1/5"].brouter_port, interfaces["Port1/5"].ipsec_enabled) == (True, True)


def test_the_vrf_comes_from_the_title_and_the_access_from_its_column() -> None:
    """Both read `GlobalRouter` in every capture, from two different places."""
    port = by_interface(INTERFACES)["Port1/5"]
    assert port.vrf == "GlobalRouter"
    assert port.l3_access == "blue"


def test_the_rest_of_the_row_lands_in_its_own_field() -> None:
    port = by_interface(INTERFACES)["Port1/5"]
    assert port.ip_address == "10.10.30.1"
    assert port.prefix_length == 30
    assert port.vlan_id is None  # printed '--': a brouter port has no VLAN
    assert port.ip_name == "uplink-to-core"
    # ... and the usual case, where IP NAME is empty rather than absent.
    assert by_interface(INTERFACES)["Vlan10"].ip_name is None
    assert by_interface(INTERFACES)["Vlan10"].vlan_id == 10
