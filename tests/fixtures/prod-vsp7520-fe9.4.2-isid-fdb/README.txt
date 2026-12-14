The I-SID FDB of the production VSP-7520, split out of prod-vsp7520-fe9.4.2
===========================================================================

One capture, from the same switch and the same session as everything in
prod-vsp7520-fe9.4.2/ - read its README for the device and the release. This is
`show i-sid mac-address-entry` and its golden, and nothing else.

WHY IT IS A SET OF ITS OWN
--------------------------
Size, and only size. 3278 rows: 456 KB of capture and 1.1 MB of golden, against
168 KB for every other command from that switch put together. Both of these
files belong with the rest by every other measure.

A capture set is the unit a bundle ships (BUNDLED_CAPTURES, decision 0033), and
a shipped test that reads a set by name needs that set bundled. Two tests read
the 7520's `show mlt i-sid` and `show lacp interface`, and committing those made
`show mlt i-sid` a command with no bundled fixture. Bundling the set whole would
have taken the bundle from 367 KB to about 2 MB - five times the size - for two
files of 12 KB. With this one capture lifted out, the rest ships for ~168 KB and
the command is covered.

WHAT IS IN IT, AND WHY IT IS WORTH KEEPING
------------------------------------------
The most valuable single capture in this tree. Its row census:

    3192  learned  NON-LOCAL
      79  self     LOCAL
       4  learned  IST_PEER
       3  learned  LOCAL

The three `learned LOCAL` rows are the ones that matter: they name a BINDING
rather than an interface - 'u:1/9', 'u:MLT-408', 'c695:MLT-401' - which is how
decision 0034 was found, and with it a flex-UNI leaf's own MACs landing on no
port at all in switch-migrator.

It is NOT bundled, and nothing reads it by name. The golden-file walk picks it
up for anyone with the full tree, which is where it earns its keep.
