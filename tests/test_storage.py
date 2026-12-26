"""`dir` - the totals line, and the two shapes that break naive parsing."""

from __future__ import annotations

from pathlib import Path

import pytest

from fabric_weft import parse
from fabric_weft.parsers.storage import FlashUsage

FIXTURES = Path(__file__).parent / "fixtures"
REAL = "fe-9.4-gns3-dojo-fabric4-fe-01"


def fixture_text(folder: str, command: str) -> str:
    return (FIXTURES / folder / f"{command}.txt").read_text(encoding="utf-8")


BARE = """\
./config.cfg
./shared
./.ssh
total: 6260543488 \tused: 200208384 \tfree: 6060335104 \tbytes
"""


def one(text: str) -> FlashUsage:
    result = parse("dir", text)
    assert not result.skipped, [s.reason for s in result.skipped]
    assert len(result.records) == 1
    record = result.records[0]
    assert isinstance(record, FlashUsage)
    return record


def test_reads_the_totals_from_a_real_listing() -> None:
    usage = one(fixture_text(REAL, "dir"))
    assert usage.total_bytes == 6260543488
    assert usage.used_bytes == 200208384
    assert usage.free_bytes == 6060335104
    assert usage.accounts_for_itself


def test_the_first_entry_is_not_eaten_because_there_is_no_banner() -> None:
    """`dir` has no `Command Execution Time:` block, unlike almost every other command.

    Anything that drops the banner by position - skip line 2, skip lines 1-4 -
    silently removes real files from the front of this listing instead. The
    first line of the capture is a file, and it has to survive parsing.
    """
    text = fixture_text(REAL, "dir")
    assert "Command Execution Time" not in text
    assert text.splitlines()[0] == "./nic_port_stats.txt"
    assert one(text).entries[0] == "nic_port_stats.txt"


def test_every_listed_name_is_kept_in_the_order_printed() -> None:
    usage = one(fixture_text(REAL, "dir"))
    assert len(usage.entries) == 59
    assert usage.entries[:3] == ("nic_port_stats.txt", "bootlog", "reboot_reason.txt")
    assert usage.entries[-1] == "openapi"
    assert "config.cfg" in usage.entries
    # The totals line is a measurement, not a file.
    assert not any(e.startswith("total") for e in usage.entries)


def test_the_leading_dot_slash_is_stripped() -> None:
    assert one(BARE).entries == ("config.cfg", "shared", ".ssh")


def test_a_dotfile_keeps_its_dot() -> None:
    """`./.ssh` is a hidden entry, not an empty name: only the `./` prefix goes."""
    assert ".ssh" in one(BARE).entries


@pytest.mark.parametrize(
    "separator",
    ["\t", " ", "    ", " \t ", "\t\t"],
    ids=["tab", "space", "spaces", "mixed", "tabs"],
)
def test_the_totals_line_does_not_depend_on_how_it_is_spaced(separator: str) -> None:
    """Captured with tabs, but the firmware is inconsistent about tabs elsewhere."""
    line = separator.join(["total: 1000", "used: 400", "free: 600", "bytes"])
    assert one(f"./x\n{line}\n").free_bytes == 600


def test_a_listing_with_no_totals_yields_nothing_and_says_why() -> None:
    """The point of the parser: no number beats a wrong number.

    A caller that got an empty record set reports "free space not checked", which
    is what stops an upgrade. A caller handed a fabricated 0 or a silently
    dropped field would report something false about flash instead.
    """
    result = parse("dir", "./config.cfg\n./shared\n")
    assert result.records == ()
    assert len(result.skipped) == 1
    assert "total:" in result.skipped[0].reason


def test_free_ratio() -> None:
    assert one(BARE).free_ratio == pytest.approx(6060335104 / 6260543488)


def test_a_zero_byte_filesystem_has_no_ratio_rather_than_a_full_one() -> None:
    """None, not 0.0.

    A switch reporting a zero-byte filesystem has a different fault from a full
    one, and they need different responses. Returning 0.0 would make a caller
    report "flash is full" about a filesystem whose size could not be read.
    """
    usage = one("./x\ntotal: 0 \tused: 0 \tfree: 0 \tbytes\n")
    assert usage.free_ratio is None
    assert usage.total_bytes == 0


def test_arithmetic_that_does_not_add_up_is_reported_not_corrected() -> None:
    """Reserved blocks are legitimate, so this is a flag and not an assertion."""
    assert not one("./x\ntotal: 1000 \tused: 100 \tfree: 800 \tbytes\n").accounts_for_itself
    assert one("./x\ntotal: 1000 \tused: 200 \tfree: 800 \tbytes\n").accounts_for_itself


def test_the_name_is_taken_from_the_end_so_a_columnar_listing_would_still_read() -> None:
    """A `<size> <date> <name>` listing has not been captured from a real switch.

    No real switch has produced one, so this is not a claim that the format is
    supported - it is here so that if one does, the names come out right rather
    than the parser reporting a file called `-rw-r--r--`. A capture of that shape
    is wanted; see the storage module docstring.
    """
    text = (
        "-rw-r--r--  1  204800  Nov 22 18:29  config.cfg\ntotal: 10 \tused: 4 \tfree: 6 \tbytes\n"
    )
    assert one(text).entries == ("config.cfg",)


# A cross-switch test comparing fe-01..04 lived here. It read three more capture
# sets by name, which forces all three into BUNDLED_CAPTURES and the bundle, and
# it proved nothing the goldens do not: each of the four has its own golden
# pinning its exact byte counts, so a capture mix-up shows up there.
