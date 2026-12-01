from __future__ import annotations

import re

import pytest

from fabric_weft.tables import TEXT, TOKEN, Columns, split_tables

TWO_TABLES = """\
====================
       Demo Info
====================
ID   NAME
--------------------
1    one
2    two

All 2 out of 2 Total displayed

     SECOND
ID   VALUE
--------------------
1    a
--------------------
 Total: 1
"""


def test_split_tables_finds_titled_and_untitled_tables() -> None:
    first, second, *_ = split_tables(TWO_TABLES.splitlines())
    assert first.title == "Demo Info"
    assert first.header == ("ID   NAME",)
    assert first.rows == ("1    one", "2    two")
    assert second.has_columns("ID", "value")
    assert second.header == ("     SECOND", "ID   VALUE")
    assert second.rows == ("1    a",)


def test_columns_locates_repeated_labels_and_cuts_empty_cells() -> None:
    header = "PORT   NAME      PORT   DESCR"
    columns = Columns.locate(header, "PORT", "NAME", "PORT", "DESCR")
    assert columns.starts == (0, 7, 17, 24)
    assert columns.cut("1/1              1/9    some text") == ["1/1", "", "1/9", "some text"]


def test_cut_rows_joins_wrapped_port_lists() -> None:
    columns = Columns((0, 9, 31))
    rows = [
        "1        1/1-1/16,1/17/1-      1/1-1/16",
        "         1/18/4,2/1",
        "100      1/5                   1/5",
    ]
    assert columns.cut_rows(rows) == [
        ["1", "1/1-1/16,1/17/1-1/18/4,2/1", "1/1-1/16"],
        ["100", "1/5", "1/5"],
    ]


def test_gaps_keeps_rows_separated_by_one_blank_line() -> None:
    # Fabric Engine 9.x `show vlan members`: a blank line after every VLAN
    lines = ["VLAN PORT", "--------------------", "1", "", "4048", "", "", "Later text"]
    (default,) = split_tables(lines)
    (gapped,) = split_tables(lines, gaps=True)
    assert default.rows == ("1",)
    assert gapped.rows == ("1", "4048")


def test_columns_locates_labels_across_header_lines() -> None:
    # `show i-sid` on 9.x: ORIGIN on the first header line, NAME on the second
    header = (
        "ISID      ISID     PORT   ORIGIN      ISID",
        "ID        TYPE     IFS                NAME",
    )
    columns = Columns.locate(header, "ISID", "TYPE", "IFS", "ORIGIN", "NAME")
    assert columns.starts == (0, 10, 19, 26, 38)


def test_cut_takes_a_word_starting_one_left_of_its_header() -> None:
    # 9.x `show lldp neighbor summary`: SYSDESCR values start one position early
    columns = Columns.locate("SYSNAME    SYSDESCR", "SYSNAME", "SYSDESCR")
    assert columns.cut("fe-01     5520-24T (9.4.0.0)") == ["fe-01", "5520-24T (9.4.0.0)"]
    assert columns.cut("fe-01      5520-24T") == ["fe-01", "5520-24T"]


# --------------------------------------------------------------------------- #
# Spill-tolerant columns
#
# Fabric Engine pads a value to its column but never cuts it: a value longer
# than its column pushes the NEXT value right, and the columns after that snap
# back to their header offset as soon as there is room. Cutting at header
# offsets splits such a value in two and produces a confidently wrong record
# with nothing skipped - the one failure mode decision 0005 says cannot
# happen. `shapes` makes a column end where its value ends.
# --------------------------------------------------------------------------- #

# A real 8.x `show i-sid` shape: the port list is wider than its column, so it
# has pushed the MLT cell right while ORIGIN stayed at its header offset.
ISID_8X = """\
============================================================
                         Isid Info
============================================================
ISID     ISID          PORT                MLT  ORIGIN
ID       TYPE   VLANID INTERFACES          ID
------------------------------------------------------------
2500695  ELAN   695    1/14,1/15,1/16,1/17,1/18 35   CONFIG
"""

ISID_LABELS = ("ISID", "TYPE", "VLANID", "INTERFACES", "ID", "ORIGIN")
ISID_SHAPES = (TOKEN, TOKEN, TOKEN, TOKEN, TOKEN, TOKEN)


def test_a_value_that_overflows_its_column_is_not_cut_in_two() -> None:
    table = split_tables(ISID_8X.splitlines())[0]
    columns = Columns.locate(table.header, *ISID_LABELS, shapes=ISID_SHAPES)
    assert columns.cut(table.rows[0]) == [
        "2500695", "ELAN", "695", "1/14,1/15,1/16,1/17,1/18", "35", "CONFIG"]


def test_without_shapes_every_cell_after_the_overflow_is_wrong() -> None:
    """What the tolerance is for, stated as a test. Cutting at header offsets
    does not merely lose the end of the port list: the leftover becomes the
    MLT id, so a PORT NUMBER is read as an MLT, and ORIGIN swallows the real
    MLT id. Nothing is skipped and nothing looks wrong."""
    table = split_tables(ISID_8X.splitlines())[0]
    cells = Columns.locate(table.header, *ISID_LABELS).cut(table.rows[0])
    assert cells == [
        "2500695", "ELAN", "695", "1/14,1/15,1/16,1/17,", "1/18", "35   CONFIG"]


def test_free_text_keeps_its_spaces_and_stops_at_the_next_column() -> None:
    header = "ID   NAME                 STATE"
    row = "7    Server VLAN uplink   up"
    columns = Columns.locate(header, "ID", "NAME", "STATE",
                             shapes=(TOKEN, TEXT, TOKEN))
    assert columns.cut(row) == ["7", "Server VLAN uplink", "up"]


def test_free_text_that_runs_across_the_next_column_ends_at_its_own_space() -> None:
    """A name longer than its column pushes the next value right instead of
    being cut: 'Server-VLAN-uplink-very-long' must come back whole."""
    header = "ID   NAME             STATE"
    row = "7    Server-VLAN-uplink-very-long up"
    columns = Columns.locate(header, "ID", "NAME", "STATE",
                             shapes=(TOKEN, TEXT, TOKEN))
    assert columns.cut(row) == ["7", "Server-VLAN-uplink-very-long", "up"]


def test_an_empty_shaped_cell_comes_back_empty_and_does_not_eat_the_next() -> None:
    header = "ID   MLT  ORIGIN"
    row = "7         CONFIG"
    columns = Columns.locate(header, "ID", "MLT", "ORIGIN",
                             shapes=(TOKEN, TOKEN, TOKEN))
    assert columns.cut(row) == ["7", "", "CONFIG"]


def test_the_last_column_still_takes_the_rest_of_the_line() -> None:
    header = "ID   NAME   DESCR"
    row = "7    srv-a  a long free-text description, commas and all"
    columns = Columns.locate(header, "ID", "NAME", "DESCR",
                             shapes=(TOKEN, TOKEN, TEXT))
    assert columns.cut(row)[2] == "a long free-text description, commas and all"


def test_a_shape_of_the_parsers_own_is_honoured() -> None:
    """Not every column is one word: a VLAN list is 'digits, commas and
    dashes' and must not swallow the name beside it."""
    vlan_list = re.compile(r"[\d,\-]+")
    header = "MLT  VLANIDS          NAME"
    row = "35   4051,4052,100-104 MLT035.srv"
    columns = Columns.locate(header, "MLT", "VLANIDS", "NAME",
                             shapes=(TOKEN, vlan_list, TEXT))
    assert columns.cut(row) == ["35", "4051,4052,100-104", "MLT035.srv"]


def test_shapes_and_labels_must_match_in_number() -> None:
    """A missing shape is a programming error, and guessing which column it
    belongs to would silently mis-cut every row of that table."""
    with pytest.raises(ValueError, match="one shape per column"):
        Columns.locate("ID  NAME", "ID", "NAME", shapes=(TOKEN,))


def test_cut_rows_still_folds_continuation_lines_with_shapes() -> None:
    """The two tolerances are independent and have to compose: a port list
    broken across two lines AND overflowing its column."""
    header = "ISID     PORT                MLT"
    rows = ["2500695  1/14,1/15,1/16,1/17, 35",
            "                  1/18,1/19"]
    columns = Columns.locate(header, "ISID", "PORT", "MLT",
                             shapes=(TOKEN, TOKEN, TOKEN))
    assert columns.cut_rows(rows) == [
        ["2500695", "1/14,1/15,1/16,1/17,1/18,1/19", "35"]]


def test_a_header_block_survives_one_blank_line_but_not_two() -> None:
    """9.4 prints `show mlt`'s data-path table with a blank line between its
    stacked title lines and its column line. A blank line used to clear the
    block, so 'WHICH PORTS / PROGRAMMED' never reached the header - and the
    table was found by `("CREATED", "PROGRAMMED")`, so it was not found at all.
    What was lost with it is the `PROGRAMMED IN DATA PATH` column, the only
    member-liveness signal there is on a box that answers no `show interfaces`
    variant.
    """
    lines = [
        "                             WHICH PORTS",
        "             WHERE      LOCAL          PROGRAMMED",
        "",
        "MLTID NAME   CREATED    PORT MEMBERS   IN DATA PATH",
        "-------------------------------------------------------",
        "403   f13    LOCAL      1/3-1/4        LOCAL",
    ]
    (table,) = split_tables(lines)
    assert table.has_columns("CREATED", "PROGRAMMED", "WHICH", "MLTID")
    assert table.rows == ("403   f13    LOCAL      1/3-1/4        LOCAL",)

    # two blank lines mean the lines above really were something else
    (far,) = split_tables([lines[0], lines[1], "", "", *lines[3:]])
    assert far.has_columns("CREATED", "MLTID")
    assert not far.has_columns("PROGRAMMED")


def test_a_footer_is_never_part_of_the_next_header() -> None:
    """'All 1 out of 1 Total Num of mlt displayed' sits one blank line above the
    next table's title block, and a header block that survives a blank line
    would otherwise take it with it - making `has_columns` answer yes to words
    from a sentence."""
    (table,) = split_tables([
        "All 1 out of 1 Total Num of mlt displayed",
        "",
        "             WHERE      LOCAL",
        "MLTID NAME   CREATED    PORT MEMBERS",
        "-------------------------------------",
        "403   f13    LOCAL      1/3-1/4",
    ])
    assert table.has_columns("WHERE", "CREATED")
    for word in ("ALL", "TOTAL", "DISPLAYED"):
        assert not table.has_columns(word)
