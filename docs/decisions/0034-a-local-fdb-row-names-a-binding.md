# 0034 · A LOCAL I-SID FDB row names a binding, not an interface

- **Status:** accepted
- **Date:** 2026-12-14 · **Proposed by:** Claude, from the first production 9.4.2 capture · **Objection:** —

## Context

`parse_isid_mac_entries` has been reading the INTERFACE column whole since
decision 0018, on the strength of one GNS3 capture (round 5) whose rows were
all NON-LOCAL, plus a doc-derived fixture written for the LOCAL case. That
fixture guessed `Port-1/2` and `MLT-403`.

The first production capture of a flex-UNI leaf - a VSP-7520 on Fabric Engine
9.4.2.0, `tests/fixtures/prod-vsp7520-fe9.4.2`, 3278 rows - shows the guess was
wrong about the one thing it existed to pin. A row the switch learned on its
**own** UNI does not name an interface. It names the binding, the same way
`show i-sid` does:

    2510735   learned   48:df:…  u:1/9           LOCAL
    2500695   learned   48:df:…  u:MLT-408       LOCAL
    2500695   learned   48:df:…  c695:MLT-401    IST_PEER
    2500695   learned   48:df:…  Port-1/49       NON-LOCAL
    2500695   self      00:00:…  Port-mgmt       LOCAL

Three of 3278 rows are `learned` + `LOCAL`, and they are the only rows that are
this switch's own - which is exactly the set every consumer filters down to.
`port_of('u:1/9')` returned None, so a front port came out with no port at all,
and switch-migrator keyed it `name:u:1/9`, an MLT name nothing could match. The
capture also carries a **fourth** TYPE value, `IST_PEER`, which the record's
docstring did not mention.

## Decision

`IsidMacEntry` gains two fields:

* **`endpoint`** — `interface` with a `c<vid>:` / `u:` prefix taken off
  (`'u:1/9'` → `'1/9'`, `'c695:MLT-401'` → `'MLT-401'`), equal to `interface`
  when there is none. `port` resolves through it.
* **`customer_vid`** — the c-vid of a `c<vid>:` binding; None for `u:`
  (untagged traffic) and for a row naming its interface plainly.

`interface` keeps its meaning: as printed. The prefix says what the MAC arrived
tagged as, not where it is, so the two answers are separate fields rather than
one field that quietly changes meaning per row. `entry_type`'s comment now names
`IST_PEER`.

## Why not strip it in `interface`

Because a caller that prints the row to a person should print what the switch
said. The repository's rule is that a parser does not quietly improve output; it
returns both the output and what was read out of it.

## Why not leave it to the caller

Splitting `c695:MLT-401` is parsing, and the one regex that does it
(`_BINDING`) was already in this module for `show i-sid`. Every consumer would
have had to repeat it, and the first two consumers both got it wrong by not
knowing it was needed.
