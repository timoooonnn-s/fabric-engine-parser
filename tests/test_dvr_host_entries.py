"""`show dvr host-entries`: where a DvR estate answers "which switch is this IP on?".

The dangerous property of this table is what an EMPTY one means. Read on a
real two-Controller domain, each Controller returned only the hosts on its own
UNI ports, and asking one for the other's host answered `0 out of 2` - not a
pointer to the node that had it. A caller that asks one node and says "not
found" has reported that it asked the wrong node.
"""

from __future__ import annotations

from pathlib import Path

from fabric_weft import parse
from fabric_weft.parsers.dvr import DvrHostEntry

FIXTURES = Path(__file__).parent / "fixtures"
FE01 = FIXTURES / "fe-9.4-gns3-dojo-dvr4-fe-01-controller"
FE02 = FIXTURES / "fe-9.4-gns3-dojo-dvr4-fe-02-controller"

# The real 9.4 header: HOST / L3VSN / L2VSN / DOMAIN sit on the line above
# MAC-ADDRESS / ISID / ISID / ID, and NEXT HOP is two words.
REAL = """\
================================================================================================================================================================
                                                                        DVR Host-Entries
================================================================================================================================================================
                 HOST                L3VSN      L2VSN                                       DOMAIN
IP-ADDRESS       MAC-ADDRESS         ISID       ISID       VRFID      PORT       ID         TYPE        NEXT HOP                       AREA       AREA-NAME
----------------------------------------------------------------------------------------------------------------------------------------------------------------
10.10.40.1       00:50:79:66:68:06   0          20040      0          1/4        1          DYNAMIC     fe-01                          HOME
10.10.40.252     0c:29:e9:2f:01:01   0          20040      0          cpp        1          LOCAL       fe-01                          HOME

Home:   2 out of 2 Total Num of DVR Host Entries displayed
Remote: 0 out of 0 Total Num of DVR Host Entries displayed
----------------------------------------------------------------------------------------------------------------------------------------------------------------
"""

# What a Controller answers for a host that belongs to the OTHER Controller.
ASKED_THE_WRONG_NODE = """\
================================================================================================================================================================
                                                                        DVR Host-Entries
================================================================================================================================================================
                 HOST                L3VSN      L2VSN                                       DOMAIN
IP-ADDRESS       MAC-ADDRESS         ISID       ISID       VRFID      PORT       ID         TYPE        NEXT HOP                       AREA       AREA-NAME
----------------------------------------------------------------------------------------------------------------------------------------------------------------

Home:   0 out of 2 Total Num of DVR Host Entries displayed
Remote: 0 out of 0 Total Num of DVR Host Entries displayed
----------------------------------------------------------------------------------------------------------------------------------------------------------------
"""

NO_INSTANCE = """\
There is no DVR instance.
"""


def hosts_of(rows: list[DvrHostEntry]) -> set[str]:
    """The addresses this node learned itself, i.e. the ones it can really place."""
    return {e.address for e in rows if e.owned_here}


def entries(text: str) -> list[DvrHostEntry]:
    result = parse("show dvr host-entries", text)
    assert not result.skipped, result.skipped
    return list(result.records)


def test_a_learned_host_names_its_access_port() -> None:
    host = next(e for e in entries(REAL) if e.address == "10.10.40.1")
    assert host.mac_address == "00:50:79:66:68:06"
    assert host.port == "1/4"
    assert host.entry_type == "DYNAMIC"
    assert host.next_hop == "fe-01"
    assert host.l2_isid == 20040
    assert host.owned_here is True
    assert host.is_switch_itself is False


def test_the_switchs_own_address_is_marked_and_sits_on_cpp() -> None:
    own = next(e for e in entries(REAL) if e.address == "10.10.40.252")
    assert own.is_switch_itself is True
    assert own.owned_here is False, "not a host, so its port is not an access port"
    assert own.port == "cpp"


def test_next_hop_is_read_whole_though_its_heading_is_two_words() -> None:
    assert {e.next_hop for e in entries(REAL)} == {"fe-01"}


def test_an_empty_table_is_not_evidence_the_host_does_not_exist() -> None:
    """`0 out of 2`: this node simply does not own it. No records, no skips."""
    result = parse("show dvr host-entries", ASKED_THE_WRONG_NODE)
    assert result.records == ()
    assert result.skipped == ()


def test_no_dvr_instance_is_an_answer_not_an_error() -> None:
    result = parse("show dvr host-entries", NO_INSTANCE)
    assert result.records == ()
    assert result.skipped == (), "every non-DvR node prints this; it is not a failure"


def test_each_controller_knows_only_its_own_hosts() -> None:
    """The finding this parser's docstring warns about, pinned against both
    real captures: neither Controller holds the other's host."""
    one = entries((FE01 / "show_dvr_host-entries.txt").read_text(encoding="utf-8"))
    two = entries((FE02 / "show_dvr_host-entries.txt").read_text(encoding="utf-8"))
    assert hosts_of(one) == {"10.10.40.1"}
    assert hosts_of(two) == {"10.10.40.2"}
    assert hosts_of(one) & hosts_of(two) == set()
    # ... and each names itself as the next hop for everything it reports
    assert {e.next_hop for e in one} == {"fe-01"}
    assert {e.next_hop for e in two} == {"fe-02"}
