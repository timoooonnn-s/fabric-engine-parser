"""`dir` - what is on the switch's flash, and how much room is left.

The reason this parser exists is the last line. An upgrade needs somewhere to
put the image, and "is there room" is a question asked at 22:00 with the change
window already open; answering it by eye from a 60-line listing is how a
half-copied image gets discovered at 22:40.

Two things about this command are unlike every other one in this library, and
both are easy to get wrong:

* **There is no execution-time banner.** Nearly every Fabric Engine show command
  begins with a three-line `Command Execution Time:` block, and anything that
  strips it by position - skip line 2, skip lines 1-4 - eats the first entries
  of this listing instead. The output starts with the first file.
* **There is no table.** No header, no dashed rule, no columns. The body is one
  path per line and the totals are a single trailing line with tab-separated
  `key: value` pairs, so none of `output.table` or `Columns.locate` applies.

Only one shape has ever been captured: the 5520 Digital Twin on 9.4.0.0, where
every body line is a bare `./name` with no size and no date. A columnar listing
with sizes has not been seen, so the name is taken as the LAST field of the
line, which reads the same on a bare listing and on a `<size> <date> <name>`
one. If a real switch turns out to print the name first, that is a capture this
library wants - see `docs/` in the toolz repository.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from fabric_weft.output import Output
from fabric_weft.registry import parser

#: `total: 6260543488 \tused: 200208384 \tfree: 6060335104 \tbytes`
#: Separators are tabs on the one capture set there is, but the firmware is not
#: consistent about tabs against spaces anywhere else, so any run of whitespace
#: is accepted rather than making the parser depend on it.
_TOTALS = re.compile(
    r"^total:\s*(?P<total>\d+)\s+used:\s*(?P<used>\d+)\s+free:\s*(?P<free>\d+)\s+bytes\s*$",
    re.IGNORECASE,
)

TOKEN = re.compile(r"\S+")


@dataclass(frozen=True, slots=True)
class FlashUsage:
    """One filesystem's totals, and what was listed on it."""

    total_bytes: int
    used_bytes: int
    free_bytes: int

    entries: tuple[str, ...]
    """Every name the listing held, `./` stripped, in the order printed.

    Order is kept rather than sorted: the switch prints them in its own order and
    a diff of two listings is more useful when it has not been reshuffled.
    """

    @property
    def free_ratio(self) -> float | None:
        """Free space as a fraction of the total, or None if the total is zero.

        None and not 0.0: a switch reporting a zero-byte filesystem has told you
        something is wrong with it, and a 0.0 here would read as "completely
        full", which is a different fault with a different response.
        """
        if self.total_bytes <= 0:
            return None
        return self.free_bytes / self.total_bytes

    @property
    def free_mib(self) -> float:
        return self.free_bytes / (1024 * 1024)

    @property
    def total_mib(self) -> float:
        return self.total_bytes / (1024 * 1024)

    @property
    def accounts_for_itself(self) -> bool:
        """Whether used + free is the reported total.

        Not an assertion, because a filesystem legitimately reserves blocks that
        belong to neither figure. It is here so a caller can notice a listing
        whose arithmetic is far enough out to be worth distrusting, rather than
        quietly computing a free-space percentage from numbers that disagree.
        """
        return self.used_bytes + self.free_bytes == self.total_bytes


@parser("dir")
def parse_dir(output: Output) -> Iterator[FlashUsage]:
    """`dir` -> one FlashUsage.

    A listing with no totals line yields nothing and skips that fact, so a
    caller reports "free space not checked" rather than inventing a number. That
    is the whole point: a wrong free-space figure is worse than none, because
    only one of them stops an upgrade.
    """
    names: list[str] = []
    totals: re.Match[str] | None = None
    for line in output.lines:
        stripped = line.strip()
        if not stripped:
            continue
        if found := _TOTALS.match(stripped):
            totals = found
            continue
        tokens = TOKEN.findall(stripped)
        if not tokens:
            continue
        names.append(tokens[-1].removeprefix("./"))

    if totals is None:
        output.skip("", "no 'total: ... used: ... free: ... bytes' line")
        return

    yield FlashUsage(
        total_bytes=int(totals["total"]),
        used_bytes=int(totals["used"]),
        free_bytes=int(totals["free"]),
        entries=tuple(names),
    )
