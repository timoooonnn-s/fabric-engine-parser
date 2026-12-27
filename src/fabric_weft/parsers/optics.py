"""`show pluggable-optical-modules ...` - the optics, and whether anything watches them.

Only the **global configuration** form is parsed here. The other four
(`basic`, `detail`, `temperature`, `voltage`) print a per-module table, and
every capture of them in this repository comes from the GNS3 Digital Twin,
which has no pluggable hardware: `basic`, `temperature` and `voltage` give a
real header and no rows, and `detail` gives nothing at all. The headers are
therefore known and the ROW SHAPE IS NOT, and a row parser written against no
row is a guess that would mis-read real optics - exactly the failure that
matters most here, since the numbers it would be getting wrong are the ones
somebody uses to decide whether a link is dying. They are listed in the
toolz repository's `docs/captures-wanted.md`; a capture from a switch with
optics fitted is what unblocks them.

`config` is different: it is a global setting block, so it reads the same with or
without hardware, and the capture is real.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from fabric_weft.fields import required
from fabric_weft.output import Output
from fabric_weft.registry import parser
from fabric_weft.values import NO_ARGUMENTS


def _enabled(value: str) -> bool:
    """'enabled' / 'disabled' -> bool. Anything else is a ValueError, not a False.

    A setting this library could not read must not come back as "off": every one
    of these four decides whether something is being watched, and a silent False
    would report "nobody is monitoring the optics" on a switch that is.
    """
    word = value.strip().lower()
    if word in ("enabled", "enable", "true"):
        return True
    if word in ("disabled", "disable", "false"):
        return False
    raise ValueError(f"not an enabled/disabled value: {value!r}")


@dataclass(frozen=True, slots=True)
class OpticsConfig:
    """The switch-wide DDM settings. One record per switch."""

    monitoring: bool
    """`ddm-monitor`. **Disabled by default**, and the one the other three hang off."""
    traps_send: bool
    """`ddm-traps-send`. Enabled by default, which is misleading on its own -
    see `traps_will_arrive`."""
    alarm_port_down: bool
    """`ddm-alarm-portdown`: whether a DDM alarm takes the port down."""

    monitor_interval: int
    """`ddm-monitor-interval`, as printed.

    TODO(verify) - **the unit is unconfirmed.** `ddm-monitor-interval ?` on the
    switch offers `<5-60>` and names no unit, and this library does not guess
    one, so the field is not called `_minutes`. Confirm against the release
    documentation before anything displays a unit beside it.
    """

    @property
    def traps_will_arrive(self) -> bool:
        """Whether a DDM trap can actually be sent.

        `ddm-traps-send` on its own is not the answer, and this is the trap in
        the output: the default state of a switch is traps *enabled* and
        monitoring *disabled*, so reading only `ddm-traps-send` says "alerting is
        on" about a box where nothing is looking at the optics at all. Both have
        to be on.
        """
        return self.traps_send and self.monitoring

    @property
    def watching(self) -> bool:
        """Whether the optics are being read at all."""
        return self.monitoring


@parser("show pluggable-optical-modules config", arguments=NO_ARGUMENTS)
def parse_optics_config(output: Output) -> Iterator[OpticsConfig]:
    """`show pluggable-optical-modules config` -> one OpticsConfig.

    The four settings are a `key : value` block under the banner, with no
    `Name :` section header, so they land in the unnamed section.
    """
    section = output.section("", required=False)
    if not section or "ddm-monitor" not in section:
        output.skip("", "no 'ddm-monitor' setting: not a pluggable-optical-modules config block")
        return
    try:
        yield OpticsConfig(
            monitoring=_enabled(required(section, "ddm-monitor")),
            traps_send=_enabled(required(section, "ddm-traps-send")),
            alarm_port_down=_enabled(required(section, "ddm-alarm-portdown")),
            monitor_interval=int(required(section, "ddm-monitor-interval")),
        )
    except (ValueError, KeyError) as error:
        output.skip("", f"the DDM settings could not be read: {error}")
