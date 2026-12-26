# 0038 · `dir` is a read verb, on VOSS alone

- **Status:** accepted; amends [0029](0029-read-only-guard.md)
- **Date:** 2026-12-26 · **Proposed by:** Claude · **Objection:** none

## Decision

`Platform.VOSS`'s `read_verbs` becomes `{"show", "dir"}`. ERS and Junos keep
`{"show"}`, and `COMMON_READ_VERBS` - the intersection - stays `{"show"}`.

## Why

`nh preflight` answers "can this switch be rebooted right now", and half of that
question is whether the image fits. Flash usage is only available from `dir`:
checked against the switch, **`show dir` does not exist**, so there was no
spelling of this that the existing verb allowed. The check had been shipping as
a permanent SKIP, which is honest but is not an answer.

## Why this is not a hole

[0029](0029-read-only-guard.md) warns that a verb is not read-only because it
reads on *one* platform - `diagnose` reads on some gear and is a write surface
on FortiGate. So this was checked against the platform rather than assumed, on
FEGNS3.9.4.0.0 on a 5520, on 2026-12-26:

```
fe-01:1#dir ?
  -l          Details, dir -l [-r]
  -r          Recursive, dir -r
  WORD<1-99>  Directory path name, dir <path> [-l] [-r]
  <cr>
```

Three arguments, all of them selecting *what to list*. There is no
`dir /delete`, no `dir --format`, nothing that takes an action. The file
operations on this platform are separate commands with their own verbs -
`copy`, `delete`, `mkdir`, `rmdir`, `move` - and none of them is reachable from
`dir`. The widest thing a caller gains is the ability to list a directory
recursively.

`show dir` was also tried on the same box and is `% Invalid input`, which is why
this needed a verb at all.

## What was considered instead

**An exact literal, like the paging commands.** Rule 2 of 0029 allows
`set cli screen-length 0` as one closed literal precisely because `set` as a
prefix would open the configuration tree. That is the tighter mechanism, and it
was rejected here for two reasons: those literals are ones *this library owns
and sends itself*, deliberately not reachable by a caller, so `dir` does not
belong in that tuple; and the argument for tightness does not apply, because
unlike `set` the `dir` verb has no write surface to fence off.

**Leaving the check as a SKIP.** This is what shipped until now. It is the right
answer while the alternative is a guess, and the wrong one once the command has
been checked.

## Consequences

- ERS also has a read-only `dir`, and it is deliberately **not** added here.
  Nothing needs it yet, and 0029's rule is that each platform is checked
  against its own manual rather than by analogy.
- `tests/test_read_only_guard.py` pins `dir` as allowed on VOSS and refused on
  ERS and Junos, so adding it elsewhere is a deliberate act with a failing test
  in front of it.
- The guard's two rules are unchanged. This widens one platform's verb set by
  one checked verb; it does not add an escape hatch, an override, or a
  per-call option.
