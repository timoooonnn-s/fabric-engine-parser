"""Every capture's record count is checked against the count the SWITCH printed.

Fabric Engine ends many tables with its own tally - `18 out of 18 entries in all
fdb(s) displayed`, `All 0 out of 0 Total Num of i-sid FDB Entries displayed` - so
the output carries the answer to "how many rows were there?" independently of any
parser. This compares the two.

**Why this is not covered by the golden files.** A golden file records what the
parser did, so a parser that silently drops rows gets a golden with the rows
missing and the suite stays green for ever. That is exactly what happened to
`show vlan mac-address-entry`: a real capture with a PAGE BREAK in the body
(`fe-9.4-gns3-r1-fe-03/`) parsed to 13 of its 18 rows, `complete=True`, nothing
skipped, and no golden file to contradict it, because the only captures in the
repository were short enough to fit on one page (decision 0026). The switch's own
footer disagrees, and it is the only thing in the capture that can.

The check is ONE-SIDED on purpose: it fails when the parser built FEWER records
than the switch said it displayed, never when it built more. Output with several
tables repeats a footer per table, and some of those tables belong to another
parser - the bare `show interfaces gigabitEthernet` prints eight footers, and the
parser that reads its Port Interface table legitimately returns more records than
any single one of them. Rows LOST is the failure that matters here; rows gained
cannot happen without the row coming from somewhere, which the goldens pin.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from fabric_weft import DeviceError, UnknownCommandError, find_parser

FIXTURES = Path(__file__).parent / "fixtures"
# 'N out of M <things> displayed', with the optional 'All' of the I-SID FDB.
_DISPLAYED = re.compile(r"^\s*(?:All\s+)?(\d+)\s+out\s+of\s+(\d+)\b.*displayed", re.I | re.M)
WITH_A_TALLY = sorted(
    capture
    for capture in FIXTURES.glob("*/*.txt")
    if _DISPLAYED.search(capture.read_text(errors="replace"))
)


@pytest.mark.parametrize(
    "capture", WITH_A_TALLY, ids=lambda path: f"{path.parent.name}/{path.stem}"
)
def test_no_fewer_records_than_the_switch_counted(capture: Path) -> None:
    command = capture.stem.replace("_", " ")
    try:
        run = find_parser(command)
    except UnknownCommandError:
        pytest.skip(f"captured, parser still to write: {command}")
    text = capture.read_text()
    try:
        records = run(text)
    except DeviceError:
        pytest.skip("the switch refused the command when it was captured")
    # the largest tally in the output: see the one-sided rule in the module docstring
    counted = max(int(shown) for shown, _ in _DISPLAYED.findall(text))
    assert len(records) >= counted, (
        f"the switch displayed {counted} rows and the parser built {len(records)} records"
    )


def test_the_tally_catches_a_table_split_by_a_page_break() -> None:
    """The capture that made this file exist, read short and read whole.

    `fe-9.4-gns3-r1-fe-03/show_vlan_mac-address-entry.txt` is 18 FDB rows with a
    blank line after the thirteenth, which is how a 9.4 switch paginates a body
    longer than the terminal. Without `gaps=True` the body ended at that blank
    line: 13 records, nothing skipped, `complete=True`. Five MAC addresses gone
    from a table a migration check compares before and after - a device that
    simply vanishes.
    """
    capture = FIXTURES / "fe-9.4-gns3-r1-fe-03" / "show_vlan_mac-address-entry.txt"
    text = capture.read_text()
    assert "18 out of 18 entries" in text
    whole = find_parser("show vlan mac-address-entry")(text, strict=True)
    assert len(whole) == 18
    # the same rows with the page break taken out parse to the same records, so
    # the break is all that was ever wrong
    unpaginated = re.sub(r"\n\n(4052 self       09:00:2b)", r"\n\1", text)
    assert unpaginated != text
    assert find_parser("show vlan mac-address-entry")(unpaginated, strict=True) == whole
