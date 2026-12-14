CAPTURED FROM A DEVICE - production, 2026-12-14
===============================================

A two-unit ERS 5952GTS stack on BOSS v7.9.4.013. Anonymised with
switch-migrator's `anonymize`. Same box as switch-migrator's
`tests/fixtures/ers_794_stack/`, which carries the tables this package has no
parser for.

`ers-7.9-work/` is the same MODEL on v7.6.9 and this release spells two of these
tables differently, each of which was a bug here:

* `show mlt` appends a 'MODE Legend:' block under the table, and its first line
  was read as a row - int('MODE') - which in strict mode loses every MLT;
* `show interfaces` prints SPEED with its unit ('1000Mbps'), and int() on that
  lost every port of the box.

`show lldp neighbor` cost three more fixes, and its PortDesc is masked whole:
on a managed CPE that field is a service record naming a third party, and
switch-migrator's anonymiser masks it since its D49. Reading it here needed the
banner's centred title skipped, `PortDesc` added as a field - it used to raise,
which is this parser working as designed - and `SysDescr:`, which prints empty
with its value hard wrapped at 132 characters below, rejoined with no separator
so `Copyright (c) 199` + `6-2017` reads 1996-2017 again.

`test_ers.py` reads this set BY NAME, so it is in `BUNDLED_CAPTURES` too
(decision 0033).
