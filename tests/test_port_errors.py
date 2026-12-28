"""`show interfaces gigabitEthernet error`: ten counters, and which of them are faults.

The real captures are all zeros - a quiet virtual lab has no FCS errors - so
they prove the table is found and the ports are read, and nothing about which
value lands in which field. A transposition would be completely invisible
against them. The reconstructed row below exists for exactly that: every
counter has a different value, so a column read one place to the left fails.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from fabric_weft import parse
from fabric_weft.parsers.interfaces import PortErrors

FIXTURES = Path(__file__).parent / "fixtures"
REAL = "fe-9.4-gns3-dojo-fabric4-fe-01"
COMMAND = "show interfaces gigabitEthernet error"

#: NOT a real capture. The header is copied from the 9.4 capture and the rows are
#: written to pin column order, with a distinct value per counter. The real
#: header line ends in two spaces; they are dropped here only to keep the linter
#: quiet, and the real capture - trailing spaces and all - is parsed by the tests
#: above, so nothing about that is being assumed away.
RECONSTRUCTED = """\
====================================================================================================
                              Port Ethernet Error
====================================================================================================
PORT     ERROR   ERROR   FRAMES  TOO     LINK    CARRIER CARRIER SQETEST IN      RATE-LIMIT
NUM      ALIGN   FCS     LONG    SHORT   FAILURE SENSE   ERRORS  ERRORS  DISCARD DROP-COUNTER
-----------------------------------------------------------------------------------------------------------
1/1      1       2       3       4       5       6       7       8       9       10
1/2      0       0       0       0       0       0       0       0       0       0
"""


def records(text: str) -> list[PortErrors]:
    result = parse(COMMAND, text)
    assert not result.skipped, [s.reason for s in result.skipped]
    return list(result.records)


def test_every_port_of_the_real_capture_is_read() -> None:
    found = records((FIXTURES / REAL / "show_interfaces_gigabitethernet_error.txt").read_text())
    assert len(found) == 26
    assert [r.port for r in found[:3]] == ["1/1", "1/2", "1/3"]
    assert found[-1].port == "1/26"


def test_a_quiet_lab_has_no_errors() -> None:
    found = records((FIXTURES / REAL / "show_interfaces_gigabitethernet_error.txt").read_text())
    # Both assertions below are true of an empty list, and a parser that found
    # no table at all returns one. Say how many rows there are first.
    assert len(found) == 26
    assert all(r.clean for r in found)
    assert all(r.errors == 0 for r in found)


def test_each_counter_lands_in_its_own_field() -> None:
    """The one test the real captures cannot do.

    Values 1..10 across the printed columns, so any off-by-one in the row
    pattern - or a counter inserted into `_ERROR_COUNTERS` in the wrong place -
    puts the wrong number in the wrong field and fails here.
    """
    first, _ = records(RECONSTRUCTED)
    assert first.port == "1/1"
    assert first.align == 1
    assert first.fcs == 2
    assert first.frames_too_long == 3
    assert first.frames_too_short == 4
    assert first.link_failures == 5
    assert first.carrier_sense == 6
    assert first.carrier_errors == 7
    assert first.sqe_test_errors == 8
    assert first.in_discards == 9
    assert first.rate_limit_drops == 10


def test_a_discard_and_a_rate_limit_drop_are_not_counted_as_errors() -> None:
    """The record's only opinion, and it is deliberate.

    A rate-limit drop is a configured policy doing its job and a discard can be
    a full buffer on a healthy port. Counting either as an error would make a
    working switch look faulty, which teaches people to ignore the number.
    """
    first, _ = records(RECONSTRUCTED)
    # 1+2+3+4+5+6+7+8 = 36; the 9 and the 10 are excluded.
    assert first.errors == 36
    assert not first.clean
    # Still reported, for a caller that wants them.
    assert first.in_discards == 9
    assert first.rate_limit_drops == 10


def test_a_port_with_only_discards_reads_as_clean_but_keeps_the_count() -> None:
    text = RECONSTRUCTED.replace(
        "1/2      0       0       0       0       0       0       0       0       0       0",
        "1/2      0       0       0       0       0       0       0       0       7       3",
    )
    _, second = records(text)
    assert second.clean, "discards and rate-limit drops are not physical faults"
    assert second.errors == 0
    assert second.in_discards == 7
    assert second.rate_limit_drops == 3


def test_fcs_is_where_crc_is_reported() -> None:
    """There is no column called CRC anywhere in this output.

    Somebody asking "what is the CRC count on 1/1" is asking for this field, and
    the mapping is worth a test so it is not quietly renamed.
    """
    assert "CRC" not in (FIXTURES / REAL / "show_interfaces_gigabitethernet_error.txt").read_text()
    first, _ = records(RECONSTRUCTED)
    assert first.fcs == 2


def test_a_row_that_is_not_ten_counters_is_skipped_by_name() -> None:
    """A release printing a different set of counters must not be mis-read."""
    text = RECONSTRUCTED.replace(
        "1/1      1       2       3       4       5       6       7       8       9       10",
        "1/1      1       2       3",
    )
    result = parse(COMMAND, text)
    assert [r.port for r in result.records] == ["1/2"]
    assert len(result.skipped) == 1
    assert "1/1" in result.skipped[0].line


@pytest.mark.parametrize("label", ["ALIGN", "FCS", "SQETEST", "RATE-LIMIT"])
def test_the_table_is_found_by_labels_spanning_both_header_lines(label: str) -> None:
    """`PORT`/`NUM` and `ERROR`/`ALIGN` are one header split over two lines."""
    text = (FIXTURES / REAL / "show_interfaces_gigabitethernet_error.txt").read_text()
    assert label in text
    assert len(records(text)) == 26
