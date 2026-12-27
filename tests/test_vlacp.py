"""`show vlacp interface`: two tables keyed by the same ports, merged into one record.

The golden file pins the whole result; these pin the reasoning. The merge is
the only thing in this parser that could go quietly wrong - a flap row landing
on the wrong port produces a record that parses, validates and lies.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from fabric_weft import parse
from fabric_weft.parsers.vlacp import VlacpInterface

FIXTURES = Path(__file__).parent / "fixtures"
DOJO = FIXTURES / "fe-9.4-gns3-dojo-fabric4-fe-01"

# The real 9.4 output, trimmed to three ports, with DIFFERENT flap counters per
# port so a merge that pairs them up wrongly cannot still look right.
TWO_TABLES = """\
====================================================================================================
                               VLACP Information
====================================================================================================
INDEX ADMIN   OPER    PORT   FAST    SLOW    TIMEOUT TIMEOUT ETHER      MAC
      ENABLED ENABLED STATE  TIME    TIME    TIME    SCALE   TYPE       ADDR
-----------------------------------------------------------------------------------------------------------
1/1   true    true    UP    200     30000    long     3      0x8103    01:80:c2:00:11:00
1/2   true    false   DOWN  200     30000    short    5      0x8103    01:80:c2:00:11:00
1/3   false   false   DOWN  200     30000    long     3      0x8103    01:80:c2:00:11:00

====================================================================================================
                         VLACP Flap Detect Information
====================================================================================================
INDEX FLAP    FLAP    FLAP     TOTAL      FIRST-FLAP      LAST-FLAP
      DETECT  FREQ    INTERVAL FLAP       TIME            TIME
-----------------------------------------------------------------------------------------------------------
1/1   false   3       60       0          -- --           -- --
1/2   true    7       90       4          12/26/26 09:15:01 12/26/26 16:02:44
1/3   false   3       60       0          -- --           -- --
"""

STATE_ONLY = TWO_TABLES[: TWO_TABLES.index("\n====", 200)]


def by_port(text: str) -> dict[str, VlacpInterface]:
    result = parse("show vlacp interface", text)
    assert not result.skipped, result.skipped
    return {r.port: r for r in result.records}


def test_the_flap_row_lands_on_its_own_port() -> None:
    ports = by_port(TWO_TABLES)
    assert ports["1/2"].total_flaps == 4
    assert ports["1/2"].flap_frequency == 7
    assert ports["1/2"].flap_interval_seconds == 90
    # ... and the quiet ports did not inherit it
    assert ports["1/1"].total_flaps == 0
    assert ports["1/3"].total_flaps == 0


def test_one_record_per_port_not_one_per_table_row() -> None:
    # Six rows of output, three ports: the second table must not add records.
    assert len(by_port(TWO_TABLES)) == 3


def test_a_populated_flap_time_is_kept_as_the_switch_wrote_it() -> None:
    ports = by_port(TWO_TABLES)
    assert ports["1/2"].first_flap == "12/26/26 09:15:01"
    assert ports["1/2"].last_flap == "12/26/26 16:02:44"


def test_never_flapped_is_none_not_a_pair_of_dashes() -> None:
    ports = by_port(TWO_TABLES)
    assert ports["1/1"].first_flap is None
    assert ports["1/1"].last_flap is None


def test_without_the_second_table_the_flap_fields_stay_none() -> None:
    """No flaps recorded and nothing to record them are different statements."""
    ports = by_port(STATE_ONLY)
    assert len(ports) == 3
    assert ports["1/1"].total_flaps is None
    assert ports["1/1"].flap_detect is None
    # the state half is unaffected
    assert ports["1/1"].oper_enabled is True


@pytest.mark.parametrize(
    ("port", "up", "enabled_but_down"),
    [("1/1", True, False), ("1/2", False, True), ("1/3", False, False)],
)
def test_the_verdicts_separate_unconfigured_from_broken(
    port: str, up: bool, enabled_but_down: bool
) -> None:
    """A port nobody configured is not a finding; a configured one with a silent
    partner is the link that looks up and carries nothing."""
    record = by_port(TWO_TABLES)[port]
    assert record.up is up
    assert record.enabled_but_down is enabled_but_down


def test_the_real_capture_reads_every_port_with_one_up() -> None:
    records = parse(
        "show vlacp interface",
        (DOJO / "show_vlacp_interface.txt").read_text(encoding="utf-8"),
    )
    assert not records.skipped
    assert len(records.records) == 26
    assert [r.port for r in records.records if r.up] == ["1/1"]
    # Every port carries the flap table's defaults, so the merge covered them all.
    assert all(r.total_flaps == 0 for r in records.records)


# --- the state columns, which no capture can tell apart ---------------------


def test_admin_and_oper_land_in_their_own_fields() -> None:
    """The two columns no real capture distinguishes.

    `admin_enabled` and `oper_enabled` hold the same value in all 104 rows of
    every fixture of this command: VLACP is either off on a port, or on and
    answering. So swapping the two columns would not change a single golden.

    `test_the_verdicts_separate_unconfigured_from_broken` does catch the swap,
    through `up` and `enabled_but_down`, and that is the distinction that
    matters. This pins the two fields those properties are made of, so the
    reasoning survives a change to either property.

    Their header labels share a second line - `ENABLED` under both `ADMIN` and
    `OPER` - so the first line is the only thing that tells the columns apart.
    """
    ports = by_port(TWO_TABLES)
    assert (ports["1/1"].admin_enabled, ports["1/1"].oper_enabled) == (True, True)
    assert (ports["1/2"].admin_enabled, ports["1/2"].oper_enabled) == (True, False)
    assert (ports["1/3"].admin_enabled, ports["1/3"].oper_enabled) == (False, False)


def test_the_other_state_columns_land_in_their_own_fields() -> None:
    """Seven fields that only the golden files were holding.

    Every port of every capture prints the same timers, the same ether type and
    the same multicast MAC, so a golden cannot tell these columns apart either,
    and no test asserted one of them. `1/2` of the constructed table carries a
    different value in each, including the two whose headers begin with the
    same word - `TIMEOUT TIME` and `TIMEOUT SCALE`.
    """
    port = by_port(TWO_TABLES)["1/2"]
    assert port.port_state == "DOWN"
    assert port.fast_time_ms == 200
    assert port.slow_time_ms == 30000
    assert port.timeout_type == "short"
    assert port.timeout_scale == 5
    assert port.ether_type == "0x8103"
    assert port.mac_address == "01:80:c2:00:11:00"


# --- show vlacp: the global switch ------------------------------------------

GLOBAL = """\
====================================================================================================
                            Vlacp Global Information
====================================================================================================
               SystemId: 0c:29:e9:2f:00:00
                   Vlacp: enable
                   Vlacp Sequence Number: disable
"""


def test_the_global_block_reads_its_three_settings() -> None:
    """`Vlacp` and `Vlacp Sequence Number` disagree here and never do in a
    capture: all four print `enable` for the sequence numbers."""
    result = parse("show vlacp", GLOBAL)
    assert not result.skipped, result.skipped
    record = result.records[0]
    assert record.system_id == "0c:29:e9:2f:00:00"
    assert record.enabled is True
    assert record.sequence_numbers is False


def test_the_real_capture_reads_the_global_switch_as_on() -> None:
    """fe-01 is the only set of this lab that ships in a bundle.

    VLACP is on globally there and on the core link 1/1, which is what makes it
    the capture worth carrying. Its three siblings hold the other global state -
    fe-03 and fe-04 print `Vlacp: disable` - and they stay in the evidence
    archive with the rest of the repeated lab runs, so the off state is proved
    by the constructed block above rather than by a capture a site cannot read.
    """
    result = parse("show vlacp", (DOJO / "show_vlacp.txt").read_text(encoding="utf-8"))
    assert not result.skipped, result.skipped
    assert result.records[0].enabled is True
    assert result.records[0].system_id == "0c:29:e9:2f:00:00"


def test_the_off_state_is_read_as_off_and_not_as_missing() -> None:
    """`Vlacp: disable` is the factory default and the state that makes every
    per-port `vlacp enable` inert. False, not None: the switch said so."""
    result = parse("show vlacp", GLOBAL.replace("Vlacp: enable", "Vlacp: disable"))
    assert not result.skipped, result.skipped
    assert result.records[0].enabled is False


def test_the_per_port_output_is_not_read_as_a_global_block() -> None:
    """`show vlacp interface` begins with a table and no `Vlacp:` setting.

    Without `NO_ARGUMENTS` on the bare command, this parser would answer for it
    and replace 26 port records with one global record that says nothing about
    a port.
    """
    per_port = (FIXTURES / "fe-9.4-gns3-dojo-fabric4-fe-01" / "show_vlacp_interface.txt").read_text(
        encoding="utf-8"
    )
    assert len(parse("show vlacp interface", per_port).records) == 26
    refused = parse("show vlacp", per_port)
    assert refused.records == ()
    assert "not a vlacp global block" in refused.skipped[0].reason


def test_a_global_setting_the_parser_cannot_read_is_skipped() -> None:
    result = parse("show vlacp", "Vlacp: sometimes\nSystemId: 0c:29:e9:2f:00:00\n")
    assert result.records == ()
    assert result.skipped
    assert "could not be read" in result.skipped[0].reason
