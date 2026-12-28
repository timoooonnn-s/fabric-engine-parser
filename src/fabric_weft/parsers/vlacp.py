"""VLACP (Virtual LACP): `show vlacp` and `show vlacp interface`.

VLACP is Extreme's keepalive for links that look up at the PHY but do not
carry frames end to end - the classic case being a link through a transport
network or a media converter, where both ends see light from the box in front
of them and neither notices that the middle has gone. It is the only thing on
a Fabric Engine switch that detects that condition, which is why an operator
asks for `(v)lacp interface` in the same breath as LACP: LACP says the bundle
negotiated, VLACP says the path is really there.

**This command prints two tables, keyed by the same ports.** `VLACP
Information` carries the state, `VLACP Flap Detect Information` carries the
flap counters, and a row in each begins with the same port index. A parser
that read every row of the output would interleave the two - the second
table's `1/1` would overwrite the first's - so they are located by title and
merged by port into one record, which is also how an operator reads them:
"is VLACP up on this port, and has it been flapping?"

The flap columns are optional. A release that prints only the first table
still parses, with the flap fields left as None rather than as zeros: no
flaps recorded and nothing to record them are different statements, and a
reported 0 would be the parser's invention, not the switch's.

Captured on Fabric Engine 9.4.0.0 (`fe-9.4-gns3-dojo-fabric4-*`), where
VLACP is enabled on the core link 1/1 of fe-01/fe-02 and nowhere else - so
the fixture carries both a `true/true/UP` row and 25 disabled ones.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace

from fabric_weft.output import Output
from fabric_weft.registry import parser
from fabric_weft.tables import TOKEN, Columns
from fabric_weft.values import NO_ARGUMENTS, flag, mac, optional, optional_as, optional_int, port

#: Both tables carry an INDEX column, so they are told apart by their titles.
_STATE_TITLE = ("VLACP Information",)
_FLAP_TITLE = ("VLACP Flap Detect Information",)

#: What the switch prints in FIRST-FLAP / LAST-FLAP when there has been none.
_NEVER = "-- --"


@dataclass(frozen=True, slots=True)
class VlacpInterface:
    """VLACP on one port: its state, and its flap history where the switch keeps one."""

    port: str
    admin_enabled: bool
    oper_enabled: bool
    #: The switch's own word, `UP` or `DOWN`. `oper_enabled` is the flag to
    #: branch on; this is kept because it is what the operator sees on screen.
    port_state: str
    fast_time_ms: int | None
    slow_time_ms: int | None
    #: `long` or `short`: which of the two timers this port actually uses.
    timeout_type: str | None
    timeout_scale: int | None
    ether_type: str | None
    #: The multicast address VLACP frames are sent to, 01:80:c2:00:11:00 by
    #: default. Both ends must agree, and a mismatch is a silent failure.
    mac_address: str | None
    flap_detect: bool | None = None
    flap_frequency: int | None = None
    flap_interval_seconds: int | None = None
    total_flaps: int | None = None
    first_flap: str | None = None
    last_flap: str | None = None

    @property
    def up(self) -> bool:
        """VLACP is enabled on this port and the far end is answering."""
        return self.admin_enabled and self.oper_enabled

    @property
    def enabled_but_down(self) -> bool:
        """Configured and not up: the condition VLACP exists to report.

        A port nobody configured is not a finding; a configured one whose
        partner is silent is the link that looks up and carries nothing.
        """
        return self.admin_enabled and not self.oper_enabled


@parser("show vlacp interface")
def parse_vlacp_interfaces(output: Output) -> Iterator[VlacpInterface]:
    """`show vlacp interface` -> one VlacpInterface per port, both tables merged.

    Cut by column, like every table here: the header spreads each label over
    two lines (`ADMIN` / `ENABLED`) and the values do not sit exactly under
    their headings - on the 9.4 capture `FAST TIME` begins at column 29 and
    its value `200` at column 28 - so the columns are located by label and
    read spill-tolerantly rather than by counting spaces.

    The state table is required; a switch that has never had VLACP configured
    still prints it, with a row per port. The flap table is optional.
    """
    state = output.table("INDEX", "ADMIN", "SCALE", title=_STATE_TITLE)
    if state is None:
        return
    labels: list[str | tuple[str, ...]] = [
        "INDEX",
        "ADMIN",
        "OPER",
        "PORT",
        "FAST",
        "SLOW",
        "TIMEOUT",
        "TIMEOUT",
        "ETHER",
        "MAC",
    ]
    columns = Columns.locate(state.header, *labels, shapes=tuple(TOKEN for _ in labels))

    def build(cells: list[str]) -> VlacpInterface:
        (index, admin, oper, port_state, fast, slow, timeout, scale, ether, mac_addr) = cells
        return VlacpInterface(
            port=port(index),
            admin_enabled=flag(admin),
            oper_enabled=flag(oper),
            port_state=port_state.strip().upper(),
            fast_time_ms=optional_int(fast),
            slow_time_ms=optional_int(slow),
            timeout_type=optional(timeout),
            timeout_scale=optional_int(scale),
            ether_type=optional(ether),
            mac_address=mac(mac_addr) if optional(mac_addr) else None,
        )

    records = {r.port: r for r in output.build_each(columns.cut_rows(state.rows), build)}
    for found in _flaps(output):
        known = records.get(found.port)
        if known is not None:
            records[found.port] = replace(
                known,
                flap_detect=found.detect,
                flap_frequency=found.frequency,
                flap_interval_seconds=found.interval_seconds,
                total_flaps=found.total,
                first_flap=found.first,
                last_flap=found.last,
            )
    yield from records.values()


@dataclass(frozen=True, slots=True)
class _Flaps:
    """The flap-detect row for one port, before it is merged into the record."""

    port: str
    detect: bool | None
    frequency: int | None
    interval_seconds: int | None
    total: int | None
    first: str | None
    last: str | None


def _flaps(output: Output) -> Iterator[_Flaps]:
    """The second table, or nothing at all if this release does not print it."""
    table = output.table("INDEX", "DETECT", "INTERVAL", title=_FLAP_TITLE, required=False)
    if table is None:
        return
    labels: list[str | tuple[str, ...]] = [
        "INDEX",
        "DETECT",
        "FREQ",
        "INTERVAL",
        "FLAP",
        "FIRST-FLAP",
        "LAST-FLAP",
    ]
    # FIRST-FLAP / LAST-FLAP print as two words ('-- --', or a date and a time),
    # so those two columns are read whole rather than as a single token.
    shapes = (TOKEN, TOKEN, TOKEN, TOKEN, TOKEN, None, None)
    columns = Columns.locate(table.header, *labels, shapes=shapes)
    for cells in columns.cut_rows(table.rows):
        index, detect, freq, interval, total, first, last = cells
        try:
            where = port(index)
        except ValueError as error:
            output.skip(" ".join(cells), str(error))
            continue
        yield _Flaps(
            port=where,
            detect=flag(detect) if optional(detect) else None,
            frequency=optional_int(freq),
            interval_seconds=optional_int(interval),
            total=optional_int(total),
            first=_moment(first),
            last=_moment(last),
        )


def _moment(cell: str) -> str | None:
    """A flap timestamp, or None for the switch's `-- --` meaning never.

    Left as the switch's own text rather than parsed into a datetime: the
    layout of this one is not the `%m/%d/%y %H:%M:%S` the port tables use,
    and no capture yet holds a row where it is populated.
    """
    text = " ".join(cell.split())
    return None if not text or text == _NEVER or set(text) <= {"-", " "} else text


@dataclass(frozen=True, slots=True)
class VlacpGlobal:
    """The switch-wide VLACP settings (`show vlacp`).

    VLACP has two switches: this one, and one per port. A port configured with
    `vlacp enable` while this is off is configured and inert - it runs no
    keepalive, detects nothing, and `show vlacp interface` reports it as
    `true/false`, which looks exactly like a port whose partner has gone
    silent. The two cannot be told apart from the per-port table alone, and
    they call for opposite actions: one is a cable or a far end to go and look
    at, the other is one missing global command.
    """

    #: The base MAC VLACP sends its PDUs from. Not a port MAC: the switch's own,
    #: which is why it ends in `:00:00`.
    system_id: str | None
    #: The global `vlacp enable`. False is the factory default.
    enabled: bool
    #: `vlacp sequence-number`, on by default. None on a release that does not
    #: print it.
    sequence_numbers: bool | None


@parser("show vlacp", arguments=NO_ARGUMENTS)
def parse_vlacp_global(output: Output) -> Iterator[VlacpGlobal]:
    """`show vlacp` -> one VlacpGlobal.

    `NO_ARGUMENTS` matters here: without it this parser would also answer for
    `show vlacp interface`, whose output begins with a table and no `Vlacp:`
    setting, and the per-port records would be replaced by one global record
    that says nothing about a port (decision 0011).

    The block is `key : value` under a banner with no section header, like
    `show pluggable-optical-modules config`, so it lands in the unnamed
    section. The keys are printed without a space before the colon and
    right-aligned under the banner, which `section` handles.
    """
    settings = output.section("", required=False)
    if not settings or "Vlacp" not in settings:
        output.skip("", "no 'Vlacp' setting: not a vlacp global block")
        return
    try:
        yield VlacpGlobal(
            system_id=optional_as(mac, settings.get("SystemId", "")),
            enabled=flag(settings["Vlacp"]),
            sequence_numbers=optional_as(flag, settings.get("Vlacp Sequence Number", "")),
        )
    except ValueError as error:
        output.skip("", f"the VLACP settings could not be read: {error}")
