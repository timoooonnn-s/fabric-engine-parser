# 0039 · A sub-command is not an argument, in five more families

- **Status:** accepted; extends [0011](0011-command-arguments.md)
- **Date:** 2026-12-26 · **Proposed by:** Claude · **Objection:** none

## Decision

Five commands now declare what may follow them:

| Command | `arguments` | Because `show <it> ?` offers |
|---|---|---|
| `show isis` | `NO_ARGUMENTS` | sub-commands only, no value token |
| `show isis spbm` | `NO_ARGUMENTS` | ten sub-commands, `\|`, `<cr>` |
| `show lldp neighbor` | `NO_ARGUMENTS` | six sub-commands; a port list goes through `port` |
| `show i-sid` | `ID_ARGUMENT` | `<1-16777215>` **or** a sub-command |
| `show mlt` | `ID_ARGUMENT` | `<1-512>` **or** a sub-command |

`values.NO_ARGUMENTS` is a pattern that cannot match, so only the bare command
resolves (`find_parser` accepts an empty remainder before consulting it).
`values.ID_ARGUMENT` is `\d+`: it says what *shape* of argument the command
takes, so a sub-command name cannot be mistaken for one. The range is not
enforced - the switch rejects an out-of-range id itself.

## Why

0011 fixed this for `show interfaces gigabitEthernet`, where `vlan` and
`i-sid` were being read as port arguments. The same defect was still live in
five other families, and the one that surfaced it was the worst kind:

```
>>> find_parser("show isis spbm ip-unicast-fib")
<parse_spbm_instances>
```

The IP unicast FIB was being read as the SPBM instance table. Not an error, not
a skip - **records**, from a parser that had no idea it was looking at the wrong
output. `show isis spbm multicast-fib` did the same. Nothing in the library, the
fixtures or a consumer's checks would have revealed it, because a caller asking
for a FIB got a plausible answer.

Twenty-one such spellings are now pinned as raising, taken from `show <family> ?`
on the switch rather than from memory.

## Why the arguments were checked on the box

`show i-sid` and `show mlt` *do* take a real argument, and a blanket
`NO_ARGUMENTS` across all five would have broken `show i-sid 20010` and
`show mlt 1` - legitimate spellings a consumer may well type. The only way to
tell which family takes what is to ask the platform:

```
fe-01:1#show mlt ?
   <1-512>  MLT ID
  error     Show mlt statistic error
  i-sid     Show i-sid info configured on mlt
  name      Show Mlt Name
  stats     Show mlt statistics
```

An id *and* sub-commands, so `ID_ARGUMENT` rather than `NO_ARGUMENTS`. The same
probe on `show isis spbm` lists sub-commands and no value token at all.

## Consequences

- `show isis spbm ip-unicast-fib` and `multicast-fib` now raise
  `UnknownCommandError`. Two captures of the former were deleted earlier rather
  than bending a test around the mis-resolution; they can be re-taken when
  somebody writes that parser.
- The backlog is visible again: these commands show up as unsupported, which is
  what makes them get written.
- Any new parser whose command has sub-commands should declare `arguments`.
  `test_an_unparsed_subcommand_raises_rather_than_reading_its_parents_table` is
  where the known ones are listed.
