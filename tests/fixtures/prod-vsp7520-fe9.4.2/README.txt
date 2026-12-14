CAPTURED FROM A DEVICE - production, 2026-12-14
===============================================

A VSP-7520 DC leaf on Fabric Engine 9.4.2.0, flex-UNI throughout, one leg of a
vIST pair. Anonymised with switch-migrator's `anonymize`.

The first production capture of `show i-sid mac-address-entry` with rows a
switch learned on its OWN flex-UNI, and they do not name an interface: they
name the binding, 'u:1/9' / 'u:MLT-408' / 'c695:MLT-401'. `IsidMacEntry` gained
`endpoint` and `customer_vid` for that; `port` now resolves through the prefix.
`doc-derived-9.x/` had guessed 'Port-1/2' and 'MLT-403' and was wrong.

3278 rows, so the golden file is large on purpose: this table is read on the
migration night and the row-count oracle (decision 0026) wants the whole of it.

`show i-sid` here is why `_join_wrapped` no longer glues a continuation onto a
lone '-': an ELAN prints its MLT bindings on the first line and its port
bindings on the next, and '-' + 'u:1/4,1/9' made a cell that was neither a
binding nor a port, which took the entire I-SID down with it.

show_lacp_interface.txt (added 2026-12-14)
------------------------------------------
Five tables, 55 ports - 1/1 to 1/54 and 1/s1, the INSIGHT port, which is an
internal port to the on-box Insight VM. That row appears in all five tables and
matched none of them until `PORT` learned the `sN` form (decision 0036): strict,
the whole command was lost; lenient, 54 ports and five skipped lines.

The golden runs strict and allows no skipped line, so it is what holds that fix.
No test reads this set by name, deliberately - the set is 1.7 MB, almost all of
it show_i-sid_mac-address-entry and its golden, and a by-name read would put all
of that in BUNDLED_CAPTURES (decision 0033) and so into every bundle.

show_mlt_i-sid.txt (added 2026-12-14)
-------------------------------------
7 MLT endpoints. Until this arrived `show mlt i-sid` had no parser of its own,
so it dispatched to `show mlt`, looked for that command's table and failed a
well-formed capture (decision 0037).

Its footer counts endpoints of BOTH kinds - '7 out of 9' - the other 2 being
front ports that only `show interfaces gigabitEthernet i-sid` lists, so the
count does not match the row count here.

Worth keeping beside show_i-sid.txt: the two were captured seconds apart, and a
test asserts every MLT endpoint in one is an MLT binding in the other. That
cross-check is what catches a column cut that is off by one, which parses and
looks plausible on its own.

show_i-sid_mac-address-entry.txt MOVED (2026-12-14)
---------------------------------------------------
To tests/fixtures/prod-vsp7520-fe9.4.2-isid-fdb/, with its golden. Same switch,
same session; split out for its size alone - 1.6 MB of the set's 1.7 MB - so
that what is left here (~168 KB) can be bundled. See that folder's README.
