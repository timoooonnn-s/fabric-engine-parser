"""The Junos parsers, against the vendor's documented sample output.

**Every snippet in this file is vendor text.** It is either read from
`tests/fixtures/junos-doc-derived*/` or cut out of those same files - because
nobody here has read a Junos box, and output written to make a test pass would
be the one thing decision 0006 forbids. Where a behaviour has no documented
sample behind it, this file says so instead of pinning a guess.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from fabric_weft import (
    JunosInterface,
    ParseError,
    parse_junos_interfaces_terse,
    parse_junos_lldp_neighbors,
    parse_junos_version,
)

FIXTURES = Path(__file__).parent / "fixtures"
DOC = FIXTURES / "junos-doc-derived"
AE = FIXTURES / "junos-doc-derived-ae-parents"


def capture(folder: Path, name: str) -> str:
    return (folder / f"{name}.txt").read_text()


# ----------------------------------------------------------------- show version


def test_version_reads_the_header_and_ignores_the_package_list() -> None:
    """The SRX1600 sample is four header fields followed by sixty package
    lines. The packages are a software inventory nothing on a map asks about,
    and in strict mode an unread line raises - so ignoring them has to be
    deliberate, not accidental."""
    (version,) = parse_junos_version(capture(DOC, "show_version"), strict=True).records
    assert version.host_name == "YYY"
    assert version.model == "srx1600"
    assert version.release == "24.2I-20240219_dev_common.0.0827"


def test_version_reads_the_family_field_where_a_release_prints_one() -> None:
    """`Family:` arrived in Junos 24.4R1. The MX sample on the same page has it
    and the SRX one does not, so both shapes are real."""
    text = "user@mx480-a> show version\nHostname: mx480-a\nModel: mx480\nFamily: junos\nJunos: 24.4R1.9\n"
    (version,) = parse_junos_version(text, strict=True).records
    assert (version.family, version.release) == ("junos", "24.4R1.9")
    assert parse_junos_version(capture(DOC, "show_version"), strict=True).records[0].family is None


def test_version_of_something_that_is_not_junos_is_skipped_not_guessed() -> None:
    result = parse_junos_version("          sysName: acc-9\n")
    assert not result.records
    assert [skipped.reason for skipped in result.skipped] == ["no Hostname or Junos field"]


# -------------------------------------------------------- show interfaces terse


def test_terse_reads_every_interface_of_the_srx_cluster_sample() -> None:
    result = parse_junos_interfaces_terse(capture(DOC, "show_interfaces_terse"), strict=True)
    names = [interface.interface for interface in result.records]
    assert names[:3] == ["ge-0/0/0", "gr-0/0/0", "ip-0/0/0"]
    assert "reth0.0" in names
    assert "fab0.0" in names
    assert result.complete


def test_terse_reads_an_interface_with_no_family_configured() -> None:
    """Most rows of the sample are three words long. Everything after LINK is
    simply absent, and absent is not the same as unreadable."""
    records = _by_name(capture(DOC, "show_interfaces_terse"))
    bare = records["ge-0/0/0"]
    assert (bare.admin_up, bare.link_up) == (True, False)
    assert (bare.protocols, bare.addresses, bare.remote) == ((), (), None)


def test_terse_names_the_aggregate_a_member_port_belongs_to() -> None:
    """'ge-0/0/1.0  up  up  aenet  --> reth0.0' is how Junos says a port is in
    a bundle. It is the only bundle membership this command gives, and the
    reason the arrow's value is kept."""
    records = _by_name(capture(DOC, "show_interfaces_terse"))
    assert records["ge-0/0/1.0"].protocols == ("aenet",)
    assert records["ge-0/0/1.0"].remote == "reth0.0"
    assert records["ge-0/0/5.0"].remote == "fab0.0"


def test_terse_folds_a_second_address_into_the_interface_above_it() -> None:
    """A continuation line has the name column blank. Read as a row of its own
    it would be an interface called '143.16.0.1/2'."""
    records = _by_name(capture(DOC, "show_interfaces_terse"))
    assert records["em0.0"].addresses == ("129.16.0.1/2", "143.16.0.1/2", "0x1100001")
    assert records["em0.0"].protocols == ("inet", "tnp")


def test_terse_keeps_several_families_on_one_interface() -> None:
    records = _by_name(capture(DOC, "show_interfaces_terse"))
    assert records["lo0.0"].protocols == ("inet", "iso", "inet6")
    assert records["lo0.0"].addresses[0] == "10.255.75.73"
    assert "47.0005.80ff.f800.0000.0108.0001.0102.5507.5073" in records["lo0.0"].addresses


def test_terse_reads_a_point_to_point_remote_as_what_it_is() -> None:
    """`inet 10.255.75.73 --> 0/0` wears the same `-->` as the aenet rows. The
    protocol is what tells them apart, which is the caller's job, so the
    parser reports the value and does not label it."""
    records = _by_name(capture(DOC, "show_interfaces_terse"))
    assert records["lo0.0"].remote == "0/0"
    assert records["lo0.0"].protocols[0] == "inet"


def test_terse_keeps_a_family_with_no_address_at_all() -> None:
    """'fab0.0 ... inet 30.17.0.200/24' then a bare 'multiservice' line."""
    records = _by_name(capture(DOC, "show_interfaces_terse"))
    assert records["fab0.0"].protocols == ("inet", "multiservice")
    assert records["fab0.0"].addresses == ("30.17.0.200/24",)


def test_terse_reports_a_continuation_line_with_nothing_above_it() -> None:
    text = (
        "Interface               Admin Link Proto    Local                 Remote\n"
        "    inet     10.0.0.1/8\n"
    )
    with pytest.raises(ParseError, match="continuation line before any interface"):
        parse_junos_interfaces_terse(text, strict=True)


def test_terse_without_its_header_is_reported() -> None:
    result = parse_junos_interfaces_terse("error: syntax error, expecting <command>\n")
    assert not result.records
    assert "no table with the columns" in result.skipped[-1].reason


# --------------------------------------------------------- show lldp neighbors


def test_lldp_reads_the_summary_table() -> None:
    records = parse_junos_lldp_neighbors(capture(DOC, "show_lldp_neighbors"), strict=True).records
    assert [(n.local_interface, n.chassis_id, n.port_info, n.system_name) for n in records] == [
        ("fxp0", "78:fe:3d:ee:4e:00", "151", "x2-sw35"),
        ("xe-0/0/0", "a8:d0:e5:50:26:c0", "512", "sitara"),
        ("xe-0/0/1", "a8:d0:e5:50:26:c0", "513", "sitara"),
    ]


def test_lldp_reads_a_dash_in_the_parent_column_as_no_parent() -> None:
    records = parse_junos_lldp_neighbors(capture(DOC, "show_lldp_neighbors"), strict=True).records
    assert {n.parent_interface for n in records} == {None}


def test_lldp_reads_the_parent_interface_where_there_is_one() -> None:
    """The one documented sample with a value in that column: every neighbour
    is reached through `ae31.0`, which is bundle membership a map can draw."""
    records = parse_junos_lldp_neighbors(capture(AE, "show_lldp_neighbors"), strict=True).records
    assert len(records) == 8
    assert {n.parent_interface for n in records} == {"ae31.0"}
    assert records[0].port_info == "xe-0/0/0.0"


def test_lldp_keeps_the_chassis_id_as_printed() -> None:
    """Juniper prints a MAC here, but the column is a chassis ID and its
    subtype is not in this view - so normalising it would be a guess about
    what it is. The caller that wants a MAC can ask for one."""
    records = parse_junos_lldp_neighbors(capture(DOC, "show_lldp_neighbors"), strict=True).records
    assert records[0].chassis_id == "78:fe:3d:ee:4e:00"


def test_lldp_without_its_header_is_reported() -> None:
    result = parse_junos_lldp_neighbors("unknown command.\n")
    assert not result.records
    assert "no table with the columns" in result.skipped[-1].reason


def _by_name(text: str) -> dict[str, JunosInterface]:
    records: tuple[JunosInterface, ...] = parse_junos_interfaces_terse(text, strict=True).records
    return {interface.interface: interface for interface in records}
