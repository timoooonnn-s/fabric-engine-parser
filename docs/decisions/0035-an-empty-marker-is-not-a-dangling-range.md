# 0035 · A cell holding only '-' has nothing to join a continuation to

- **Status:** accepted
- **Date:** 2026-12-14 · **Proposed by:** Claude, from the first production 9.4.2 capture · **Objection:** —

## Context

`Columns.cut_rows` folds a wrapped continuation line into the row above, and
`_join_wrapped` appends directly - no space - after a trailing `,` or `-`,
because a port list broken mid-range prints `1/1-` above and `1/8` below.

A lone `-` is not that. It is the cell's empty marker, and `show i-sid` on a
production VSP-7520 prints an ELAN whose MLT bindings are on the first line and
whose port bindings are on the continuation:

    2510735   ELAN   9   -            c735:402   C  ---  …   ISID-2510735
                         u:1/4,1/9    -

The PORT cell joined to `-u:1/4,1/9`, which is neither a binding nor a port, so
the row raised - and in a parser that reports per row, the **whole I-SID** was
lost: the service, its name, its MLT binding and the only record of its two
flex-UNI ports. `_split_members`'s own docstring warns about exactly this
failure mode for a different cause; this is a second route to it.

## Decision

A head whose content is only the empty marker (`-`, `- -`) is **replaced** by
the continuation rather than concatenated with it. A real dangling range never
starts with `-`: strip `-` and space from `1/1-` and something is left, strip
them from `-` and nothing is.

Re-run over every capture in this tree and in switch-migrator's: no other
capture's output changes.
