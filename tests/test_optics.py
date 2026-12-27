"""`show pluggable-optical-modules config`: four settings, and the one that lies alone."""

from __future__ import annotations

from pathlib import Path

import pytest

from fabric_weft import parse
from fabric_weft.parsers.optics import OpticsConfig

FIXTURES = Path(__file__).parent / "fixtures"
REAL = "fe-9.4-gns3-dojo-fabric4-fe-01"
COMMAND = "show pluggable-optical-modules config"

BLOCK = """\
====================================================================================================
                 Pluggable Optical Module Global Configuration
====================================================================================================
\t                   ddm-monitor : {monitor}
\t          ddm-monitor-interval : {interval}
\t                ddm-traps-send : {traps}
\t            ddm-alarm-portdown : {portdown}
"""


def one(**kwargs: str) -> OpticsConfig:
    settings = {"monitor": "disabled", "interval": "5", "traps": "enabled", "portdown": "disabled"}
    settings.update(kwargs)
    result = parse(COMMAND, BLOCK.format(**settings))
    assert not result.skipped, [s.reason for s in result.skipped]
    (record,) = result.records
    assert isinstance(record, OpticsConfig)
    return record


def test_the_real_capture_reads_as_the_factory_state() -> None:
    text = (FIXTURES / REAL / "show_pluggable-optical-modules_config.txt").read_text()
    result = parse(COMMAND, text)
    (config,) = result.records
    assert not result.skipped
    assert config.monitoring is False
    assert config.traps_send is True
    assert config.alarm_port_down is False
    assert config.monitor_interval == 5


def test_traps_enabled_with_monitoring_off_cannot_send_a_trap() -> None:
    """The reason this record has a derived property at all.

    A switch ships with traps *enabled* and monitoring *disabled*. Reading
    `ddm-traps-send` on its own therefore reports "alerting is on" about a box
    where nothing is reading the optics - which is the factory state of every
    switch in the estate, so it is the common case and not an edge one.
    """
    config = one(monitor="disabled", traps="enabled")
    assert config.traps_send is True
    assert config.traps_will_arrive is False
    assert config.watching is False


def test_both_on_is_the_only_state_that_alerts() -> None:
    assert one(monitor="enabled", traps="enabled").traps_will_arrive is True
    assert one(monitor="enabled", traps="disabled").traps_will_arrive is False
    assert one(monitor="disabled", traps="disabled").traps_will_arrive is False


@pytest.mark.parametrize(
    ("printed", "expected"),
    [("enabled", True), ("disabled", False), ("enable", True), ("disable", False)],
)
def test_the_spellings_of_on_and_off(printed: str, expected: bool) -> None:
    assert one(monitor=printed).monitoring is expected


def test_a_value_this_parser_does_not_know_is_skipped_rather_than_read_as_off() -> None:
    """A setting that could not be read must never come back as False.

    Each of these four decides whether something is being watched. A silent
    False would report "nobody is monitoring the optics" about a switch that is,
    which is worse than reporting nothing.
    """
    result = parse(
        COMMAND, BLOCK.format(monitor="partial", interval="5", traps="enabled", portdown="disabled")
    )
    assert result.records == ()
    assert len(result.skipped) == 1
    assert "partial" in result.skipped[0].reason


def test_a_non_numeric_interval_is_skipped() -> None:
    result = parse(
        COMMAND,
        BLOCK.format(monitor="enabled", interval="n/a", traps="enabled", portdown="disabled"),
    )
    assert result.records == ()
    assert len(result.skipped) == 1


def test_the_interval_is_reported_without_a_unit() -> None:
    """`ddm-monitor-interval ?` offers `<5-60>` and names no unit.

    So the field is `monitor_interval`, not `monitor_interval_minutes`, and it
    carries a TODO(verify). This test exists so that renaming it to claim a unit
    is a deliberate act that has to come with evidence.
    """
    assert one(interval="60").monitor_interval == 60
    assert not any(f.endswith(("_minutes", "_seconds")) for f in OpticsConfig.__dataclass_fields__)


def test_another_commands_output_is_not_read_as_a_config_block() -> None:
    basic = (FIXTURES / REAL / "show_pluggable-optical-modules_basic.txt").read_text()
    result = parse(COMMAND, basic)
    assert result.records == ()
    assert "ddm-monitor" in result.skipped[0].reason
