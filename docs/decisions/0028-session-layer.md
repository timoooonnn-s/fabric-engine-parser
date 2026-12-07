# 0028 · The session layer lives here, behind an optional extra

- **Status:** accepted
- **Date:** 2026-12-07 · **Proposed by:** Bruno · **Objection:** Ines
- **Amends:** [0002](0002-scope-and-dependencies.md) point 1 and point 4. Points 2
  and 3 - no runtime dependencies, Python ≥ 3.10 - stand unchanged.

## Context

Four tools in this estate open SSH sessions to Extreme switches and send `show`
commands. Three of them have their own copy of the code that does it:

- `switch-migrator`: `switch_migrator/connection.py`, 821 lines, plus
  `SshSettings` / `Credentials` / `Platform` in `config.py`, `make_runner()` in
  `workflow/collect.py`, and the read-only gate `read_only_command()`. By far
  the most complete, and the only copy with the BOSS login ritual, the circuit
  breaker and console-server support. Its `docs/CONNECTIONS.md` documents the
  layer in full and was the source for this extraction.
- `pre-migration-checker`: a smaller copy in `migration_check/capture.py` - a
  `Session` protocol, plain netmiko, its own rejection detector. Its decision
  0009 already made the session pluggable, for exactly this day.
- `TRuffle`: its own again, driving the openssh client rather than netmiko.

`netmapper` is being rebuilt and needs the same thing; its decision 0017 chose
extraction over writing a fourth copy. This repository was chosen over a new one
because both migration tools already vendor `fabric-weft`, so a tool that reads
a switch and parses the answer would otherwise have to carry two bundles.

## The tension with 0002, head-on

0002 point 1 says this library "never opens a connection", and point 2 says no
runtime dependencies. A session layer needs netmiko and paramiko. Taken
carelessly, putting it here breaks both.

Point 2 is the one that matters, and it is kept exactly. **The promise 0002
makes is not "this repository contains no SSH code". It is "installing
`fabric-weft` installs nothing but `fabric-weft`."** That promise is to the
consumer: a parser must stay a review-free install on a work server where every
pip package is a review and a thing that can break on patch day, and
`pip install fabric-weft` still pulls in nothing at all.

So this repository already had the pattern that resolves it: the `[capture]`
extra, described in its own `pyproject.toml` as "only for `tools/capture.py`,
never imported by the library". The session layer follows it, with teeth:

1. netmiko and paramiko are a new optional extra, **`[session]`**. `[capture]`
   becomes an alias for it, because `tools/capture.py` now drives the runner
   rather than netmiko directly.
2. **`import fabric_weft` and every parser keep working with nothing
   installed.** Pinned by the existing suite, which runs that way.
3. **Nothing in the parsers imports `fabric_weft.session`.** The dependency
   points one way only. `tests/test_session_layering.py` asserts it, so it
   cannot be broken by a convenient import.
4. The two public surfaces stay separate: `from fabric_weft import parse` for
   text, `from fabric_weft.session import SshRunner` for sessions. Neither
   package's `__init__` re-exports the other's names.

Point 1 of 0002 is amended rather than kept: the library *does* now open
connections, in one clearly separated subpackage, and the reason point 1 gave
("a connection helper would be one line wrapped in a dependency every caller
already has") turned out to be wrong about the size of the thing. It is 821
lines in the most complete copy, and the hardest-won code in the estate.

### Deliberate deviation: importing the subpackage does not require the extra

The brief for this work said `import fabric_weft.session` without the extra
should fail with a message naming the extra. It does not, and that is on
purpose: only `SshRunner`, `quick_auth_check` and
`enable_legacy_ssh_algorithms` need an SSH stack, so the subpackage imports with
the standard library alone and the runner contract, the read-only guard, the
replay runner and the dry run all work without netmiko.

That is worth more than the symmetry. netmapper's whole test strategy is
replayed captures (its 0010), switch-migrator's collector tests already work
that way, and TRuffle is standard-library-only by design and would never take
netmiko - all three can now use this layer's guard and its replay runner with no
new dependency at all.

The requirement behind the brief is kept: there is no bare
`ModuleNotFoundError: netmiko` anywhere. Opening a live session without the
extra raises a message naming `pip install 'fabric-weft[session]'`, pinned by
`test_a_missing_ssh_stack_names_the_extra_to_install`.

## Decision: where the layer stops

It owns **everything between "we have a host and a credential" and "we have the
raw text of a `show` command"**, and nothing on either side.

**It owns:** the runner contract (`run(command) -> str`, `close()`); the live
`SshRunner` with its five phases; `OfflineRunner` and `DryRunRunner`; **the
read-only guard** (see [0029](0029-read-only-guard.md)); `Credentials`,
`SshSettings`, `ConsoleServerSettings`, `Device`; the `Platform` enum and its
profiles; the BOSS `Ctrl-Y` login ritual and console-server routing;
legacy-algorithm enablement; error detection, retry policy and the circuit
breaker; `quick_auth_check`; command-spelling overrides.

**It does not own:**

- **Which commands a tool sends.** switch-migrator dispatches per platform with
  fallback chains, netmapper's discovery asks something different,
  migration-check has per-platform adapter lists. That is each tool's subject
  matter. This layer guarantees that whatever they ask is a read; it does not
  decide what to ask.
- **Parsing.** The rest of this library, and the split stays strict (point 3
  above).
- **Parallelism and ordering.** How many devices a tool reads at once, in what
  order, and what it does when one dies is the tool's policy;
  `run_collection()` and `collect_one_switch()` stay in switch-migrator. This
  layer promises only that one runner per device per thread is safe, and names
  the one piece of global state it touches (paramiko's algorithm tables, locked
  and idempotent). It publishes a suggested `CONSERVATIVE_WORKERS` - see
  [0030](0030-modest-defaults.md) - without reading it anywhere.
- **Configuration files, environment variables and credential resolution.**
  Each tool has its own format and its own precedence. This layer takes
  dataclasses and reads no file. `check_overrides()` is offered for the one
  piece a tool must not get wrong, but the tool calls it.
- **Reporting.** `setup_warnings` is a list of strings for a tool to merge into
  whatever shape its report has.
- **Inventories.** The unit of work is one `Device`.

## Rejected

- **A new repository** (`show-session`). The first attempt, abandoned at the
  user's direction: it would make a tool that reads and parses carry two
  bundles, and the two libraries share an audience, a Python floor and a review
  process.
- **A hard dependency**, with netmiko in `dependencies`. Rejected: it forces
  netmiko onto migration-check, which imports this library for parsing only, and
  onto TRuffle, which would refuse it. It would also break 0002's actual
  promise.
- **A thin runner protocol only**, each tool keeping its implementation.
  Rejected: the implementation *is* the value. The Ctrl-Y ritual, the verified
  paging-off and the circuit breaker are what three of the four copies lack.
- **Taking the collectors too**, so the layer returns typed records. Rejected:
  that is the parsers plus a command list, and it would make this repository the
  place every tool's subject matter has to be negotiated.
- **A `make_runner()`-style factory.** switch-migrator's version switches on
  `args.dry_run` / `args.offline`, which is CLI policy. The three classes are
  public and the dispatch is three lines in the consumer; leaving it out keeps
  the public surface smaller (R1).

## Objection

*Ines:* "An extra is still a dependency to somebody, and the repository is no
longer one thing." Partly accepted. The subpackage boundary, the layering test
and the separate public surfaces are the answer to the second half; the first
half is why the extra is opt-in and why the core of the subpackage needs nothing.

## Consequences

The read-only guarantee four tools rest on has one implementation.

switch-migrator's `connection.py`, its session dataclasses, and
`migration_check/capture.py`'s session half become thin adapters over this
layer. Those migrations are separate work, one tool at a time, each with its own
pull request; `docs/session-consumers.md` records what each one needs and what
this layer deliberately does not give it.

`tools/capture.py` is the first consumer, which is the point: the API is
demonstrated by a tool that already existed rather than by a new one.
