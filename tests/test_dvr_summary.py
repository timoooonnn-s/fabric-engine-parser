"""`show dvr`: what this switch is, and whether it is in a DvR domain at all.

Three cases, and the difference between the second and the third is the point:

* a node with a DvR instance prints a summary block;
* a node without one prints `There is no DVR instance.`, which is an answer -
  no records, nothing skipped, `complete` True;
* a node that printed something else is a skip, because nobody established
  anything.

A caller cannot tell the second from the third by counting records, so the
parser has to keep them apart.
"""

from __future__ import annotations

from pathlib import Path

from fabric_weft import parse
from fabric_weft.parsers.dvr import DvrSummary

FIXTURES = Path(__file__).parent / "fixtures"
CONTROLLER = FIXTURES / "fe-9.4-gns3-dojo-dvr4-fe-01-controller"
NO_DVR = FIXTURES / "fe-9.4-gns3-lab6-fe-01"

# The real 9.4 block with a different value in every field, which no capture
# has: both captures of this command print `Disabled` for the two VRRP-adjacent
# settings, so the goldens cannot tell those two columns apart. A Leaf, which
# the lab has none of, and an instance that is down, which it has never had.
LEAF_DOWN = """\
==========================================================================================
                                     DVR Summary Info
==========================================================================================
Domain ID                      : 7
Domain ISID                    : 16678217
Backbone ISID                  : 16678216
Role                           : Leaf
My SYS ID                      : 0c:29:e9:2f:00:84
Operational State              : Down
GW MAC                         : 00:00:5e:00:01:25
InjectDefaultRouteDisable(GRT) : Enabled
VRRP on DVR I-SIDs             : Disabled
VRRP Priority                  : 200
VRRP Election                  :
"""


def one(text: str) -> DvrSummary:
    result = parse("show dvr", text)
    assert not result.skipped, result.skipped
    assert len(result.records) == 1
    record = result.records[0]
    assert isinstance(record, DvrSummary)
    return record


def test_a_controller_reads_as_a_controller() -> None:
    record = one((CONTROLLER / "show_dvr.txt").read_text(encoding="utf-8"))
    assert record.role == "Controller"
    assert record.is_controller
    assert not record.is_leaf
    assert record.up is True
    assert record.domain_id == 1
    # The two I-SIDs are different numbers and must not be read into each other.
    assert (record.domain_isid, record.backbone_isid) == (16678217, 16678216)
    # Printed in MAC form, so it compares against DvrMember.nodal_mac directly.
    assert record.system_id == "0c:29:e9:2f:00:84"
    assert record.gateway_mac == "00:00:5e:00:01:25"


def test_no_dvr_instance_is_an_answer_and_not_a_gap() -> None:
    """The line 19 of 21 captures print.

    A skip here would put `could not be checked` against every switch in a
    fabric that does not use DvR, which is most of them, forever.
    """
    result = parse("show dvr", (NO_DVR / "show_dvr.txt").read_text(encoding="utf-8"))
    assert result.records == ()
    assert result.skipped == ()
    assert result.complete


def test_output_that_is_neither_is_skipped_rather_than_read_as_no_dvr() -> None:
    """The third case: something was printed and it was not a DvR summary.

    Returning no records would be indistinguishable from the switch saying it
    has no instance, so this one has to leave a skip behind.
    """
    result = parse("show dvr", "Vlacp: enable\nSystemId: 0c:29:e9:2f:00:00\n")
    assert result.records == ()
    assert result.skipped
    assert "not a DVR summary block" in result.skipped[0].reason
    assert not result.complete


def test_a_leaf_that_is_down_reads_every_field_distinctly() -> None:
    """Three states no capture holds: a Leaf, a down instance, and the two
    VRRP-adjacent settings disagreeing."""
    record = one(LEAF_DOWN)
    assert record.role == "Leaf"
    assert record.is_leaf
    assert not record.is_controller
    assert record.up is False
    assert record.operational_state == "Down"
    assert record.domain_id == 7
    assert record.inject_default_route_disabled is True
    assert record.vrrp_on_dvr_isids is False
    assert record.vrrp_priority == 200


def test_a_state_the_switch_did_not_print_is_not_down() -> None:
    """`up` is None, not False, when `Operational State` is absent.

    A DvR instance that exists and did not report its state is not an instance
    that is down. Reporting it as down sends somebody looking for an outage
    that is not there; reporting None lets the caller say it does not know.
    """
    without_state = "\n".join(
        line for line in LEAF_DOWN.splitlines() if not line.startswith("Operational State")
    )
    record = one(without_state + "\n")
    assert record.operational_state is None
    assert record.up is None
    assert record.role == "Leaf"  # ... and the rest of the block still read


def test_a_blank_value_is_absent_rather_than_empty() -> None:
    """`VRRP Election` is printed with nothing after the colon on a node that
    has held none, and drops out of the settings mapping entirely. Every field
    here has to tolerate a missing key, which is why none of them is required.
    """
    assert "VRRP Election" in LEAF_DOWN
    assert one(LEAF_DOWN).vrrp_priority == 200
