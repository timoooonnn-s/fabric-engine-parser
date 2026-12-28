"""Every captured output under tests/fixtures is parsed and compared with its golden file.

Layout: tests/fixtures/<source>/<command>.txt, where the file name is the command
with spaces replaced by '_' (hyphens stay): 'show_vlan_i-sid.txt' -> 'show vlan i-sid'.
The expected records live next to it in '<command>.json'. A new capture needs no
new test code: add the .txt, run `pytest --update-golden`, review the .json, commit.
Captures of commands without a parser yet show up as skipped tests: the backlog.

A capture of a SECOND OS FAMILY needs one line of test code, in `BY_FAMILY`
below: `show mlt` on an ERS and `show mlt` on a VOSS box are the same words over
different output, so a folder of ERS or Junos output cannot be resolved through
the command registry (decision 0032). The folder name says which family it is,
which is also why those folders are named for it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from fabric_weft import (
    UnknownCommandError,
    find_parser,
    parse_ers_interfaces,
    parse_ers_ist,
    parse_ers_lldp_neighbors,
    parse_ers_mlts,
    parse_ers_sys_info,
    parse_junos_interfaces_terse,
    parse_junos_lldp_neighbors,
    parse_junos_version,
    parse_lacp_aggregators,
)

FIXTURES = Path(__file__).parent / "fixtures"
# A set's README is prose, not a capture. The walk derives the command from the
# file name, so `README.txt` came through as the command 'README' and was
# reported as "captured, parser still to write" - three of them by 2026-12-14,
# padding the one number this suite publishes as its backlog. A backlog with
# prose in it gets read as noise, and then the real entries go unread with it.
CAPTURES = sorted(c for c in FIXTURES.glob("*/*.txt") if c.stem.lower() != "readme")
# Real captures from a switch that has none of the thing (no MLT, no vIST). They pin
# that an empty table parses to no records without a skipped line. Every other
# fixture must produce records, so a parser that silently drops everything fails.
_NO_MLT_NO_VIST = ("show_mlt", "show_smlt_mlt", "show_virtual-ist")
_NO_SMLT_NO_VIST = ("show_smlt_mlt", "show_virtual-ist")
_NO_L3 = ("show_ip_arp", "show_ip_interface", "show_ip_route")
EMPTY_ON_PURPOSE = {
    f"{lab}/{command}"
    for lab, commands in (
        # a lone switch a few minutes after boot: no neighbour either
        (
            "fe-9.4-gns3-sw1",
            (*_NO_MLT_NO_VIST, *_NO_L3, "show_isis_adjacencies", "show_isis_interface"),
        ),
        ("fe-9.4-gns3-fe-01", (*_NO_MLT_NO_VIST, *_NO_L3)),
        ("fe-9.4-gns3-fe-02", (*_NO_MLT_NO_VIST, *_NO_L3)),
        ("fe-9.4-gns3-fe-03", (*_NO_MLT_NO_VIST, *_NO_L3)),
        ("fe-9.4-gns3-fe-04", (*_NO_MLT_NO_VIST, *_NO_L3)),
        # lab2-lab5: MLT 10 only between fe-01 and fe-02, L3 only on fe-03 and fe-04
        ("fe-9.4-gns3-lab2-fe-01", (*_NO_SMLT_NO_VIST, *_NO_L3)),
        ("fe-9.4-gns3-lab2-fe-02", (*_NO_SMLT_NO_VIST, *_NO_L3)),
        ("fe-9.4-gns3-lab2-fe-03", _NO_MLT_NO_VIST),
        ("fe-9.4-gns3-lab2-fe-04", _NO_MLT_NO_VIST),
        ("fe-9.4-gns3-lab3-fe-01", (*_NO_SMLT_NO_VIST, *_NO_L3)),
        ("fe-9.4-gns3-lab3-fe-02", (*_NO_SMLT_NO_VIST, *_NO_L3)),
        ("fe-9.4-gns3-lab4-fe-01", (*_NO_SMLT_NO_VIST, *_NO_L3)),
        ("fe-9.4-gns3-lab4-fe-02", (*_NO_SMLT_NO_VIST, *_NO_L3)),
        ("fe-9.4-gns3-lab5-fe-01", (*_NO_SMLT_NO_VIST, *_NO_L3)),
        ("fe-9.4-gns3-lab5-fe-02", (*_NO_SMLT_NO_VIST, *_NO_L3)),
        # fabric-dojo fabric4: four nodes, pure L2 VSNs. No MLT, no vIST and no
        # L3 at all - the hosts have no gateway, which is the topology's point
        # (it is what makes `nh where` fall back from ARP, decision pending).
        ("fe-9.4-gns3-dojo-fabric4-fe-01", (*_NO_MLT_NO_VIST, *_NO_L3)),
        ("fe-9.4-gns3-dojo-fabric4-fe-02", (*_NO_MLT_NO_VIST, *_NO_L3)),
        ("fe-9.4-gns3-dojo-fabric4-fe-03", (*_NO_MLT_NO_VIST, *_NO_L3)),
        ("fe-9.4-gns3-dojo-fabric4-fe-04", (*_NO_MLT_NO_VIST, *_NO_L3)),
        # lab6 (tools/lab/): the vIST lines did not take, fe-03's SMLT links were not cabled,
        # so its VLAN 103 (VRF blue) is down; fe-04 has no MLT
        ("fe-9.4-gns3-lab6-fe-01", ("show_virtual-ist",)),
        ("fe-9.4-gns3-lab6-fe-02", ("show_virtual-ist",)),
        ("fe-9.4-gns3-lab6-fe-03", (*_NO_SMLT_NO_VIST, "show_ip_arp_vrf_blue")),
        ("fe-9.4-gns3-lab6-fe-04", _NO_MLT_NO_VIST),
        # round 4 (switch-migrator lab): no fabric yet, so no I-SID FDB entry
        ("fe-9.4-gns3-r4-node-a", ("show_i-sid_mac-address-entry",)),
        # round 2 (switch-migrator lab): every entry this leaf had was on Port-cpp,
        # and `fdb-entry` prints front ports only - a header and no rows, while
        # `show vlan mac-address-entry` printed all four at the same second (0026)
        ("fe-9.4-gns3-r2-node-a", ("show_interfaces_gigabitethernet_fdb-entry",)),
        # A DvR LEAF in a working domain. Every DvR table but `show dvr` and
        # `show dvr members` is legitimately empty on one, and for three
        # different reasons, which is why this is listed per command rather
        # than waved through as "a Leaf has nothing":
        #   * interfaces / routes / database / host-entries: a Leaf holds no
        #     routing config at all. `dvr-leaf-mode` removes every platform
        #     VLAN, so there is nothing to route and nothing to hold. The
        #     header still prints - and `interfaces` prints it WITHOUT the
        #     Admin State column, which is what `has_admin` in the parser is
        #     for.
        #   * backbone-members / backbone-entries: the switch REFUSES them,
        #     `This command can not be executed on DVR Leaf.` No table, so no
        #     records and nothing skipped - the same answer the library gives
        #     for `There is no DVR instance.`
        # `show dvr` and `show dvr members` DO have rows here, which is the
        # point of keeping a Leaf set: a Leaf is in the domain and says so.
        # A Controller with `no dvr enable` on every VLAN: the interfaces are
        # still LISTED (four of them, Admin State disable) and it advertises
        # NOTHING. `show dvr routes` is empty for a reason worth a check of its
        # own, not because the node has no DvR - `show dvr` here reports Role
        # Controller and Operational State Up.
        ("fe-9.4-gns3-dojo-dvr4-gateways-off-fe-02-controller", ("show_dvr_routes",)),
        (
            "fe-9.4-gns3-dojo-dvr4-complete-fe-03-leaf",
            (
                "show_dvr_interfaces",
                "show_dvr_routes",
                "show_dvr_database",
                "show_dvr_host-entries",
                "show_dvr_backbone-members",
                "show_dvr_backbone-entries",
            ),
        ),
    )
    for command in commands
}


# Commands that are empty in EVERY GNS3 lab, so listing them per folder would
# just repeat the same line 19 times. No lab ever had a DvR instance: each of
# those captures is the single line 'There is no DVR instance.', which
# `parsers/dvr.py` reads as no records with nothing skipped - that is the
# normal answer on a Leaf, not an error. Scoped to the lab folders on purpose:
# `shapes-unverified/show_dvr_interfaces.txt` DOES have rows, and the rule that
# a fixture must produce records is what proves the parser reads them.
EMPTY_IN_EVERY_LAB = {
    "show_dvr_interfaces",
    "show_dvr_members",
    "show_dvr_host-entries",
    # `show dvr` and `show dvr backbone-members` answer `There is no DVR
    # instance.` on a switch that has none, which is an answer and not a gap -
    # no records, nothing skipped. 19 of the 21 captures of `show dvr` say it.
    "show_dvr",
    "show_dvr_backbone-members",
}
_LAB_PREFIX = "fe-9.4-gns3"
# ...except the lab that finally HAS a DvR domain. `show dvr interfaces` was
# empty in every lab folder because no lab had ever run DvR, which made "empty"
# look like a property of labs rather than of that one fact. These folders are
# two real Controllers, so the same rule that proves the parser elsewhere -
# a fixture must produce records - has to apply to them.
_LABS_WITH_DVR = ("fe-9.4-gns3-dojo-dvr4-",)


def empty_on_purpose(capture: Path) -> bool:
    if f"{capture.parent.name}/{capture.stem}" in EMPTY_ON_PURPOSE:
        return True
    if capture.parent.name.startswith(_LABS_WITH_DVR):
        return False
    return capture.stem in EMPTY_IN_EVERY_LAB and capture.parent.name.startswith(_LAB_PREFIX)


# Which parser reads a command in a folder of another OS family's output. Keyed
# by the prefix of the folder name, so a new ERS or Junos capture set is covered
# by naming its folder after the family (decision 0032).
BY_FAMILY: dict[str, dict[str, Any]] = {
    "ers-": {
        "show sys-info": parse_ers_sys_info,
        "show interfaces": parse_ers_interfaces,
        "show mlt": parse_ers_mlts,
        "show lldp neighbor": parse_ers_lldp_neighbors,
        "show ist": parse_ers_ist,
    },
    "junos-": {
        "show version": parse_junos_version,
        "show interfaces terse": parse_junos_interfaces_terse,
        "show lldp neighbors": parse_junos_lldp_neighbors,
    },
}


def command_of(capture: Path) -> str:
    return capture.stem.replace("_", " ")


def parser_for(capture: Path, command: str) -> Any:
    """The parser for one capture: its family's, where the folder names one.

    An unknown command in a family folder is the same backlog entry it is for
    Fabric Engine - a capture waiting for a parser - so it raises the same
    error, and the test skips rather than failing.
    """
    for prefix, parsers in BY_FAMILY.items():
        if capture.parent.name.startswith(prefix):
            try:
                return parsers[command]
            except KeyError:
                raise UnknownCommandError(
                    f"{command!r} has no parser for the {prefix.rstrip('-')} family"
                ) from None
    return find_parser(command)


def as_json(records: list[dict[str, Any]]) -> str:
    return json.dumps(records, indent=2, default=str) + "\n"


@pytest.mark.parametrize("capture", CAPTURES, ids=lambda path: f"{path.parent.name}/{path.stem}")
def test_capture_matches_golden(capture: Path, request: pytest.FixtureRequest) -> None:
    command = command_of(capture)
    try:
        run = parser_for(capture, command)
    except UnknownCommandError:
        pytest.skip(f"captured, parser still to write: {command}")
    # strict: a capture in the repository must parse without a single skipped line
    result = run(capture.read_text(), strict=True, command=command)
    actual = as_json(result.as_dicts())
    golden = capture.with_suffix(".json")
    if request.config.getoption("--update-golden"):
        golden.write_text(actual)
    assert golden.exists(), f"no golden file, run: pytest --update-golden ({golden.name})"
    assert actual == golden.read_text()
    if empty_on_purpose(capture):
        assert not result.records, "listed as empty on purpose but has records"
    else:
        assert result.records, "a fixture should contain at least one record"


# Second record types read from the same output, called directly (decision 0017). Their
# golden file is '<command>.<name>.json' next to the capture.
ALSO_PARSED = {"show lacp interface": ("aggregators", parse_lacp_aggregators)}
ALSO_CAPTURES = [capture for capture in CAPTURES if command_of(capture) in ALSO_PARSED]


@pytest.mark.parametrize(
    "capture", ALSO_CAPTURES, ids=lambda path: f"{path.parent.name}/{path.stem}"
)
def test_second_record_type_matches_golden(capture: Path, request: pytest.FixtureRequest) -> None:
    command = command_of(capture)
    name, run = ALSO_PARSED[command]
    result = run(capture.read_text(), strict=True, command=command)
    actual = as_json(result.as_dicts())
    golden = capture.with_suffix(f".{name}.json")
    if request.config.getoption("--update-golden"):
        golden.write_text(actual)
    assert golden.exists(), f"no golden file, run: pytest --update-golden ({golden.name})"
    assert actual == golden.read_text()
    # every MLT with LACP has an aggregator: a dropped one fails here, not silently
    mlts = capture.parent / "show_mlt.json"
    if mlts.exists():
        with_lacp = [mlt["mlt_id"] for mlt in json.loads(mlts.read_text()) if mlt["lacp_enabled"]]
        assert [record["mlt_id"] for record in json.loads(actual)] == with_lacp
