# 0031 · An unverified platform ships, labelled `verified=False`

- **Status:** accepted *(user, 2026-12-07)*
- **Date:** 2026-12-07 · **Proposed by:** Margrit · **Objection:** Margrit

## Context

[0028](0028-session-layer.md) brought the session layer here with three platform
profiles. Two have hardware behind them: VOSS and ERS were extracted from
switch-migrator, which has read this estate's switches with them for months.

The third does not. netmapper's decision 0011 lists Juniper Junos as a
first-version platform, so a profile for it is needed - but no Junos box in this
estate has ever been read through this code. Its three facts (`juniper_junos` as
the netmiko driver, `set cli screen-length 0` to turn paging off, no privileged
mode to enter) come from the vendor's documentation and from how netmiko's own
driver is written. They are very probably right. Nobody has watched them work.

That is uncomfortable in this library in particular, because this is where the
read-only guarantee four tools rest on now lives. Margrit's seat exists to ask
"which real capture proves this?", and for Junos the answer is "none".

Asked directly whether to keep the profile or drop it until a capture exists,
the user said **keep it**.

## Decision

`Platform.JUNOS` ships, and says what it is.

1. `PlatformProfile.verified` is a field, not a comment. `False` means
   doc-derived: the commands come from the manual and nobody has watched them
   work.
2. **`SshRunner` announces it at run time.** Constructing a runner against an
   unverified profile appends a `setup_warnings` entry naming the platform and
   saying its driver, paging command and privilege handling are doc-derived and
   that the output should be checked before it is trusted. Consuming tools
   already merge `setup_warnings` into their reports, so the caveat travels with
   the data instead of living only here.
3. Its `read_verbs` are `{"show"}`, the same as everyone's. An unverified
   platform gets **no** extra latitude in the guard - if anything it deserves
   less, and `set` being Junos's write verb is the reason
   [0029](0029-read-only-guard.md) separates setup literals from read verbs at
   all.
4. A profile also carries **`error_markers`**, this platform's own rejection
   wording, because writing this record turned up a real defect in the version
   that was going to ship (see below).
5. The first real Junos read checks these facts, and flips `verified=True` in a
   new decision record. Until then `docs/session-consumers.md` says so for
   netmapper, and the README's platform table has a **no** in the Verified
   column.

## The defect `verified=False` did not cover

Drafting point 2 raised the question of whether `looks_like_error()` can even
see a Junos rejection. Checked, 2026-12-07: it cannot. Every one of these came
back as *not an error*:

```
error: syntax error, expecting <command>
unknown command.
syntax error.
```

VOSS and ERS prefix a rejection with `%`, which is what both of the shared
detector's passes look for. Junos does not. So a rejected command would have
been returned to the caller as **successful output**, and a parser handed an
error message as data - a tool reporting a device as read when it was not. That
is worse than an unverified driver name, and `verified=False` does not describe
it, because a warning in `setup_warnings` does not stop a wrong answer from
being returned.

Fixed here rather than left for the first lab session: `PlatformProfile` gains
`error_markers`, and `looks_like_error(output, line_markers)` matches them **at
the start of a line only**.

The anchor is the entire design, and the reason this is not three more entries
in the shared `_ERROR_MARKERS` list. `show interfaces extensive` on a *healthy*
Junos interface prints:

```
  Input errors:
    Errors: 0, Drops: 0, Framing errors: 0, Runts: 0
  Output errors:
```

An unanchored `error:` marker would read that as a failed command - a false
positive that hides a working interface behind an invented error, which is the
more dangerous direction of the two. Anchored at line start, the counter block
is clean and the rejection is caught. Both cases have tests, as does the fact
that VOSS and ERS need no markers at all.

`OfflineRunner` takes an optional `platform` for the same reason: without it a
captured Junos error replays as output, and a test built on that capture would
assert the wrong thing forever. switch-migrator's platform-free replays are
unaffected.

## Why keep it rather than wait

- Dropping it does not make anybody safer. The guard refuses every Junos write
  whether the profile is present or absent; what absence removes is netmapper's
  ability to open the session at all.
- The alternative to a labelled profile here is an unlabelled one somewhere
  else. netmapper would need the driver name and the paging command from
  somewhere, and its 0017 was written specifically so it would not grow a
  private runner.
- `verified` is honest in a way a missing profile is not. "We have not tested
  this" is information; silence is not.

## Objection

*Margrit:* "A profile nobody has run is a guess with a dataclass around it, and
`verified=False` will be read once and then forgotten." Half accepted - which is
why the flag is not only documentation. Point 2 makes it speak up on every
session, so forgetting it requires ignoring a warning rather than failing to
read a record. The other half stands: nothing here replaces a lab capture, and
this record exists so the gap stays visible until one closes it.

## Consequences

The pattern generalises. A fourth platform can be added from documentation and
shipped labelled, which is a much cheaper and more honest path than either
guessing silently or blocking on hardware access.

It also says something about what `verified=False` is worth. The label is
honest, but it does not make an unverified profile safe on its own: the bug
above would have returned wrong answers regardless of any warning. Writing the
record is what found it. A future platform added from documentation should get
the same treatment - its rejection wording checked against the detector before
it ships, not after.

What the first real Junos session still has to confirm: that `juniper_junos` is
the right driver for an SRX in this estate, that `set cli screen-length 0` is
accepted in operational mode, and that `error_markers` matches how that release
actually words a rejection - the three forms above are from documentation and
netmiko's own driver, not from a capture.
