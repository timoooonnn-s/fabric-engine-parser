"""The README's command table is the library's front door, and it had fallen behind.

On 2026-12-28 it was missing eighteen registered commands - the whole DvR family,
both VLACP commands, `dir`, `show mlt i-sid`, the optics config and three port
tables - while listing a "next up" that had already shipped. Nothing noticed,
because nothing was looking: a parser is registered in code and documented in
prose, and only one of the two was tested.

So this is the test that cannot drift. It pins both directions: every command the
map answers has a row, and every parser the table names exists.
"""

from __future__ import annotations

import re
from pathlib import Path

from fabric_weft import supported_commands
from fabric_weft.registry import find_parser

README = (Path(__file__).parent.parent / "README.md").read_text(encoding="utf-8")
#: The table cells, with the markup a reader ignores taken out: backticks, and the
#: brackets around an optional argument (`show ip route [vrf X]`, `show interfaces
#: gigabitEthernet [interface]`), whose contents are part of the spelling.
_PLAIN = README.replace("`", "").replace("[", "").replace("]", "").lower()


def _parser_name(command: str) -> str:
    """The function the map calls for that command. `find_parser` is typed as the
    `Parser` protocol, which has no `__name__` - the objects behind it all do."""
    name = getattr(find_parser(command), "__name__", "")
    assert isinstance(name, str)
    return name


def test_every_registered_command_is_in_the_table() -> None:
    missing = sorted(command for command in supported_commands() if command not in _PLAIN)
    assert missing == [], f"registered and undocumented: {missing}"


def test_every_registered_command_names_its_parser_in_the_table() -> None:
    """The command text alone is not enough: several commands share a parser
    (`show isis spbm i-sid all` / `config` / `discover`), so a row can cover a
    command whose own parser is not the one named."""
    missing = sorted(
        {
            _parser_name(command)
            for command in supported_commands()
            if f"`{_parser_name(command)}`" not in README
        }
    )
    assert missing == [], f"parsers with no row: {missing}"


def test_every_parser_the_table_names_exists() -> None:
    """The other direction: a renamed or deleted parser leaves a row pointing at
    nothing, which reads exactly like a command the library still answers."""
    named = sorted(set(re.findall(r"`(parse_[a-z0-9_]+)`", README)))
    assert named, "the table names no parsers at all - has it moved?"
    source = "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted((Path(__file__).parent.parent / "src" / "fabric_weft").rglob("*.py"))
    )
    defined = set(re.findall(r"^def (parse_[a-z0-9_]+)", source, re.MULTILINE))
    unknown = [name for name in named if name not in defined]
    assert unknown == [], f"named in the README and defined nowhere: {unknown}"
