# 0033 · The bundle is proved by running its suite, not by counting its fixtures

- **Status:** accepted
- **Date:** 2026-12-13 · **Proposed by:** Claude, from switch-migrator's bundle audit · **Objection:** Margrit

## Context

The suite travels inside the bundle for one reason: `pytest` in an unpacked
copy is the only way to prove this library on a machine nobody can log into.
`BUNDLED_CAPTURES` decides which capture sets travel with it - a few real sets,
not the archive, because the archive is this library's evidence and dead weight
for whoever gets the parser by mail.

That arrangement was checked by
`test_only_real_capture_sets_ship_and_they_cover_every_command`, which asserts
that **every command name** in git has a fixture somewhere in the bundle, so no
parser ships untested.

It passed while the shipped suite could not run. Measured 2026-12-13, by
unpacking a bundle and running `pytest` in it for the first time:

    8 failed, 605 passed, 13 skipped

Every failure a `FileNotFoundError`. Four capture sets are read **by name** -
not through the fixture walk - and none of them was on the list:

| Capture set | Read by name in |
|---|---|
| `fe-9.4-gns3-lab2-fe-04` | `test_parsing.py`, `test_session_*.py` |
| `fe-9.4-gns3-lab4-fe-01` | `test_parsing.py` |
| `fe-9.4-gns3-r1-fe-03` | `test_counts.py`, `test_parsing.py` |
| `prod-vsp7400-dvr-controller-9.1` | `test_column_overflow.py` |

The command-coverage check could not have caught this, and that is the
interesting part rather than an oversight: those four sets' *commands* are
covered by other sets, so coverage was genuinely satisfied. A test that opens
`FIXTURES / "fe-9.4-gns3-r1-fe-03" / "show_vlan_i-sid.txt"` does not want a
command, it wants that folder.

## Decision

Two changes, in that order of importance.

1. **A test unpacks a bundle and runs the suite inside it**
   (`test_the_suite_passes_from_an_unpacked_copy`). It is the only check here
   that cannot drift away from what the tests actually read, because it reads
   the same way they do. The bundle is already built once per module by the
   `bundle` fixture, so this costs under a second.
2. **The four sets join `BUNDLED_CAPTURES`**, each with the test that names it
   written beside it. The bundle grows 359 KB -> 431 KB; the shipped suite goes
   from 8 failures to **721 passed, 22 skipped**.

Coverage by command stays. It answers a different question - *is any parser
shipped with no fixture at all* - and it is still the right question for a new
parser.

## Why this was found from outside

switch-migrator vendors this library and ships its suite the same way, pinned
by a test comparing its `WEFT_CAPTURES` against `BUNDLED_CAPTURES` here. That
test began failing when 0032 added the ERS/BOSS and Junos sets, and the audit
of *why* turned up the deeper fact: neither repository had ever run the suite
it ships. Two list comparisons agreeing with each other proves only that two
lists agree.

Its own bundle leaves the ERS/BOSS and Junos captures home (that site is an
ERS->VOSS migration and runs no Junos), and leaves `test_ers.py` and
`test_junos.py` home with them, which is its call to make about its own
bundle - see its D48. Nothing here depends on that: this library's bundle
ships every set its own tests name.

## Objection

**Margrit:** *a test that shells out to `pytest` is a test of the test runner,
and it hides which assertion failed.* True of the output - a failure arrives as
captured stdout rather than a pytest traceback. The answer is that there is no
substitute: what is being tested is the content of an artefact a person will
run on a server, and the only honest check is to run it. The failure message
carries the last 3000 characters of that run, which names the failing tests and
their reason, and the eight failures above were legible in exactly that form.

## Consequences

* A capture set a test reads by name has to ship. If one ever genuinely must
  not leave the building, the suite needs a skip mechanism of the kind
  switch-migrator's `tests/captures.py` has - not a bundle that ships a test
  which cannot pass.
* A new test that opens a fixture folder by name and forgets the list fails in
  CI here, not on a server.
* The bundle is 431 KB. The four sets are ~72 KB of it, which is the price of a
  suite that passes where it is meant to run.
