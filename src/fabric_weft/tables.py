"""Splits cleaned command output into tables.

Fabric Engine prints its tables like this::

    ==========================          <- title block (optional, one per command)
                Mlt Info
    ==========================
    MLTID IFINDEX NAME  ...             <- header: one or more lines
    --------------------------          <- dashed rule: header ends, rows start
    1   6144  MLT001  ...               <- rows, until a blank line, a rule or a footer
    All 8 out of 8 Total Num of mlt displayed

One command can print several tables (`show mlt` prints four), so parsers pick
the table they need by its column labels, never by position in the output.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

_RULE = re.compile(r"^\s*([=-])\1{9,}\s*$")
_FOOTER = re.compile(r"^\s*(?:All\s+)?\d+\s+out\s+of\s+\d+\b", re.IGNORECASE)
# A key to the flag characters in the rows, printed under the body of the FDB
# tables: `c: customer vid   u: untagged-traffic`, and three more under
# `show i-sid mac-address-entry`. Not a row, and like a footer it ends the body.
# Until now a blank line ended the body before the legend was reached, so no
# parser had to know - which is why a table with a PAGE BREAK in it could not be
# read with `gaps=True`: the legend became a skipped line (decision 0026).
# Checked against all 896 captures in this repository and in switch-migrator:
# this pattern matches seven distinct lines there and every one is a legend.
_LEGEND = re.compile(r"^\s*[A-Za-z]:\s")


@dataclass(frozen=True, slots=True)
class Table:
    title: str
    header: tuple[str, ...]
    rows: tuple[str, ...]

    def has_columns(self, *labels: str) -> bool:
        """True when every label appears as a word in the header (case-insensitive)."""
        words = set(" ".join(self.header).upper().split())
        return all(label.upper() in words for label in labels)


class _HeaderBlock:
    """The title and column lines gathered above a rule.

    Its own type because the rules are not obvious: ONE blank line inside the
    block does not end it (9.4 prints `show mlt`'s data-path table with a blank
    line between its stacked title lines and its column line, and losing those
    title lines lost the whole table), two in a row do, and a footer is never
    part of it - a sentence glued onto a header makes `has_columns` answer yes
    to words nobody printed as a column.
    """

    __slots__ = ("blanks", "lines")

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.blanks = 0

    def take(self, line: str) -> None:
        if not _FOOTER.match(line):
            self.lines.append(line)
        self.blanks = 0

    def blank(self) -> None:
        if self.blanks:
            self.lines = []
        self.blanks = 1

    def clear(self) -> None:
        self.lines = []
        self.blanks = 0


def split_tables(lines: Iterable[str], *, gaps: bool = False) -> list[Table]:
    """Cut the lines into tables. A blank line normally ends a table body.

    gaps=True: a single blank line between rows does not end the body, two in a
    row do. Fabric Engine 9.x prints `show vlan members` with a blank line after
    every VLAN. Only for tables known to do that: after a single blank line the
    header of a following table would otherwise be read as rows.
    """
    tables: list[Table] = []
    title = ""
    header: tuple[str, ...] = ()
    pending = _HeaderBlock()
    rows: list[str] | None = None  # None while not inside a table body
    gap = False  # the previous line was a blank line inside a body (gaps=True)

    for line in lines:
        rule = _RULE.match(line)
        if rows is not None:
            if line.strip() and not rule and not _FOOTER.match(line) and not _LEGEND.match(line):
                rows.append(line)
                gap = False
                continue
            if gaps and not line.strip() and not gap:
                gap = True
                continue
            gap = False
            tables.append(Table(title, header, tuple(rows)))
            rows = None
            if not rule:
                pending.clear()
                continue
        if rule:
            if rule.group(1) == "=":
                if pending.lines:
                    title = " ".join(text.strip() for text in pending.lines)
            elif pending.lines:
                header, rows = tuple(pending.lines), []
            pending.clear()
        elif line.strip():
            pending.take(line)
        else:
            pending.blank()

    if rows is not None:
        tables.append(Table(title, header, tuple(rows)))
    return tables


# What a column may hold, for a spill-tolerant `Columns` (see `cut`).
TOKEN = re.compile(r"\S+")
"""One word, never spaces: a port, an id, a nick-name, a host name."""
TEXT = None
"""Free text that may contain spaces: a service or interface name."""

# The shift `_start_in` recognises is exactly one character with a space
# before it, so it needs two characters of line left of the column: no column
# starting before offset 2 can have moved.
_MIN_SHIFTABLE_COLUMN = 2


@dataclass(frozen=True, slots=True)
class Columns:
    """Fixed-width columns, located by their labels in a header line.

    Used for tables whose cells may be empty or contain spaces, where splitting
    on whitespace cannot tell the columns apart (`show lldp neighbor summary`).

    With `shapes`, the columns also tolerate a value that OVERFLOWS its column
    - see `cut`. Without them nothing changes, so a parser opts in per table.
    """

    starts: tuple[int, ...]
    # what each column may hold, left to right: TOKEN, TEXT, or a pattern of
    # the parser's own. Empty = cut at the header offsets and nothing else.
    shapes: tuple[re.Pattern[str] | None, ...] = ()

    @classmethod
    def locate(
        cls,
        header: str | Sequence[str],
        *labels: str | Sequence[str],
        shapes: Sequence[re.Pattern[str] | None] | None = None,
    ) -> Columns:
        """Find each label left to right; repeated labels (two 'PORT's) are fine.

        `header` is one header line, or all of them: then each label is taken from
        whichever line has it first after the previous label (a two-line header
        such as `show i-sid` puts ORIGIN on the first line, NAME on the second).

        A label may be SEVERAL SPELLINGS instead of one (decision 0027), given as
        a tuple: the column is found by whichever of them this firmware printed.
        A label is matched on word boundaries, so a hyphen inside it is part of
        the word - `GW-IPV4` does not find the `GW IPv4` a 9.1 Controller prints,
        and the difference is one firmware's punctuation, not another column.
        Spellings are tried longest first, so a short spelling that is a prefix
        of a longer one ('GW' beside 'GW-IPV4') cannot win over it.

        `shapes` makes the result spill-tolerant and must have one entry per
        label - a mismatch is a programming error, not bad device output, so it
        raises rather than guessing which column the missing shape belongs to.
        """
        lines = [header] if isinstance(header, str) else list(header)
        uppers = [line.upper() for line in lines]
        starts: list[int] = []
        position = 0
        for label in labels:
            spellings = (label,) if isinstance(label, str) else tuple(label)
            if not spellings:
                raise ValueError("a column needs at least one spelling")
            alternatives = "|".join(
                re.escape(spelling.upper()) for spelling in sorted(spellings, key=len, reverse=True)
            )
            pattern = re.compile(rf"(?<!\S)(?:{alternatives})(?!\S)")
            matches = [m for upper in uppers if (m := pattern.search(upper, position))]
            if not matches:
                named = (
                    repr(spellings[0]) if len(spellings) == 1 else " / ".join(map(repr, spellings))
                )
                raise ValueError(f"column {named} not found in header {lines!r}")
            found = min(matches, key=lambda match: match.start())
            starts.append(found.start())
            position = found.end()
        starts[0] = 0  # the first column always starts at the left margin
        if shapes is not None and len(shapes) != len(labels):
            raise ValueError(
                f"{len(labels)} column(s) but {len(shapes)} shape(s): "
                f"a spill-tolerant Columns needs one shape per column"
            )
        return cls(tuple(starts), tuple(shapes) if shapes is not None else ())

    def after_previous(self, index: int) -> Columns:
        """A copy where column `index` starts wherever the value to its left
        ends, instead of under its own header word.

        For a header word printed RIGHT of the values beneath it by more than
        the one character `_start_in` forgives. 9.4 `show dvr database` does
        exactly that: the upper header line's `SPB` (101) and `PREFIX` (106)
        sit over the two costs, and the lower line's `COST COST   AGE` is ten
        characters further right than all three - so the age begins at 113 and
        its header word at 123.

        A shaped column starts at its header offset **or just after the previous
        value, whichever is LATER** (see `cut`), so a header word sitting right
        of its own values cannot be reached by shifting: the anchor has to go.
        The shape then finds the value by scanning forward, which is what it is
        for. The new start is one past the previous column's, which keeps the
        column to the left bounded - setting it to 0 would leave that column
        with a limit of its own start and silently empty every cell in it.

        Shaped columns only: without shapes the cells are cut at the offsets,
        and a column starting left of its values would swallow its neighbour.
        """
        if not self.shapes:
            raise ValueError("after_previous needs a Columns with shapes")
        if index <= 0:
            raise ValueError("the first column already starts at the left margin")
        starts = list(self.starts)
        starts[index] = starts[index - 1] + 1
        return Columns(tuple(starts), self.shapes)

    def cut(self, line: str) -> list[str]:
        """Cut a line into its cells.

        Without `shapes`, at the column starts. A word that begins one character
        left of its column header belongs to that column: 9.x `show lldp neighbor
        summary` prints SYSDESCR values one position left of the header, which
        would otherwise cut '5520-24T' into '5' + '520-24T'.

        With `shapes`, each value starts at its header offset **or just after
        the previous value, whichever is later**. Fabric Engine pads a value to
        its column but never cuts it: a value longer than its column pushes the
        NEXT value right, and the columns after that snap back to their header
        offset as soon as there is room. A real 8.x `show i-sid` did exactly
        this - a 19-character port list moved the MLT cell one position and
        left ORIGIN where it was. Cutting at header offsets then splits a long
        value in two: half a VLAN name glued to the I-SID name, a host name cut
        short, ORIGIN read as part of a name - a confidently wrong record with
        nothing skipped, which is the one failure mode decision 0005 promises
        cannot happen.

        A TOKEN or pattern column ends where its match ends. A TEXT column ends
        at the next header offset, unless its value runs straight across it, in
        which case it ends at the next space.
        """
        if not self.shapes:
            starts = [self._start_in(line, start) for start in self.starts]
            ends = (*starts[1:], None)
            return [line[start:end].strip() for start, end in zip(starts, ends, strict=True)]
        return self._cut_spilled(line)

    def _cut_spilled(self, line: str) -> list[str]:
        values: list[str] = []
        floor = 0
        last = len(self.starts) - 1
        for index, (start, shape) in enumerate(zip(self.starts, self.shapes, strict=True)):
            at = max(self._start_in(line, start), floor)
            if index == last:
                values.append(line[at:].strip())
                break
            nxt = self.starts[index + 1]
            if shape is TEXT:
                value, floor = self._cut_text(line, at, nxt)
            else:
                value, floor = self._cut_shaped(line, at, nxt, shape)
            values.append(value)
        return values

    def _cut_text(self, line: str, at: int, nxt: int) -> tuple[str, int]:
        """Free text: up to the next column, or to the next space when the
        value runs straight across it.

        The boundary is the next column's start AS THIS LINE PRINTS IT, not as
        the header says - decision 0012's one-left shift has to apply here too.
        Using the raw header offset pulled the first character of a shifted
        value into this cell: every `show lldp neighbor summary` row of the 9.4
        captures came back with `system_name='fe-02                     5'`.
        """
        end = max(self._start_in(line, nxt), at)
        if _MIN_SHIFTABLE_COLUMN <= end < len(line) and " " not in line[end - 2 : end + 1]:
            while end < len(line) and not line[end].isspace():
                end += 1
            return line[at:end].strip(), end + 1
        return line[at:end].strip(), 0

    def _cut_shaped(self, line: str, at: int, nxt: int, shape: re.Pattern[str]) -> tuple[str, int]:
        """A column whose value has a known shape: it ends where that match
        ends, wherever in the column it started."""
        # the value's first character lies before the next column's (which may
        # itself sit one left of its header word)
        limit = max(self._start_in(line, nxt), at + 1)
        first = next((j for j in range(at, min(limit, len(line))) if not line[j].isspace()), None)
        found = shape.match(line, first) if first is not None else None
        if found is None:
            return "", at
        return found.group().strip(), found.end() + 1

    @staticmethod
    def _start_in(line: str, start: int) -> int:
        if (
            _MIN_SHIFTABLE_COLUMN <= start < len(line)
            and line[start - 2] == " "
            and " " not in line[start - 1 : start + 1]
        ):
            return start - 1
        return start

    def cut_rows(self, rows: Iterable[str]) -> list[list[str]]:
        """Cut every row and fold wrapped continuation lines into the row above.

        A continuation line has an empty first cell. Its cells are appended to
        the cells above: directly after a trailing ',' or '-' (a port list broken
        mid-list), otherwise separated by a space.
        """
        merged: list[list[str]] = []
        for cells in map(self.cut, rows):
            if cells[0] or not merged:
                merged.append(cells)
                continue
            above = merged[-1]
            for index, cell in enumerate(cells):
                if cell:
                    above[index] = _join_wrapped(above[index], cell)
        return merged


def _join_wrapped(head: str, tail: str) -> str:
    # A cell whose only content is the empty marker ('-', '- -') has nothing to
    # join to: the continuation IS the value. Treating that '-' as a port list
    # broken mid-range gave '-u:1/4,1/9', which is not a binding and is not a
    # port either, so the row raised and the WHOLE I-SID was lost - service,
    # name, and the two flex-UNI ports it was the only record of. Seen on a
    # production VSP-7520 (9.4.2.0), where `show i-sid` prints an ELAN's MLT
    # bindings on the first line and its port bindings on the continuation.
    if not head or not head.strip("- "):
        return tail
    if head.endswith((",", "-")):
        return head + tail
    return f"{head} {tail}"


def header_line_with(table: Table, label: str) -> str:
    """The header line that contains the label (for multi-line headers)."""
    for line in reversed(table.header):
        if label.upper() in line.upper().split():
            return line
    raise ValueError(f"column {label!r} not found in header of table {table.title!r}")


def first_with(tables: Sequence[Table], *labels: str) -> Table | None:
    return next((table for table in tables if table.has_columns(*labels)), None)
