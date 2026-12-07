# The session layer's consumers

**Audience:** whoever migrates one of the four tools onto `fabric_weft.session`,
and whoever has to decide whether a missing feature is a gap in the layer or the
tool's own business.

Nothing in this document has been done yet. The layer was extracted from
switch-migrator's code and its tests, and the three existing tools were read to
check the surface serves them, but **no tool has been changed**. Each migration
is its own piece of work with its own pull request, one tool at a time.

The call sites below were read at extraction time (2026-12-07); if one has moved,
the shape of the question has not.

---

## What the surface is

Four calls for a live read, and two drop-in substitutes:

| | |
|---|---|
| `SshRunner(device, creds, settings)` | connects; raises `ConnectionFailed` and nothing was read |
| `runner.run(command)` | the text, or `DeviceRejected` / `TransportFailed` |
| `runner.close()` | best-effort teardown, never masks the real result |
| `runner.setup_warnings` | session-setup problems, for the tool's own report |
| `OfflineRunner(name, root)` | the same `run()`, from a saved capture |
| `DryRunRunner(name, platform)` | the same `run()`, from nothing; `.commands` afterwards |

Plus `check_overrides()` at configuration load, `quick_auth_check()` as a
pre-flight, and `command_slug()` if the tool writes or reads captures itself.

---

## switch-migrator

The source of the extraction, and the one with nothing to lose.

| Its code today | Becomes |
|---|---|
| `switch_migrator/connection.py` (821 lines) | an import. Everything in it is here. |
| `config.py`: `SshSettings`, `Credentials` | `fabric_weft.session`'s versions. **Not** identical - see below. |
| `config.py`: `Platform` (in `models.py`) | `fabric_weft.session.Platform`. Same values (`voss`, `ers`), so inventories are unaffected. |
| `config.py`: `read_only_command()`, `_command_overrides()` | `check_overrides()`. The guard is stricter now; see 0029. |
| `config.py`: `ConsoleServerSettings` | here, plus `check_templates()` for the mistyped-template bug. |
| `workflow/collect.py`: `make_runner()` | stays. The three-way dispatch on `args.dry_run` / `args.offline` is CLI policy. |
| `workflow/collect.py`: `collect_one_switch()`, `run_collection()` | stay. Per-device isolation and the thread pool are its policy. |
| `collectors/switch.py`: platform dispatch, fallback chains, `absent_ok` | stays. Which commands to send is its subject matter. |
| `catalogue.py` + `commands.toml` | stays, and keeps working: it can validate against `read_only_command()` here. |

**Four differences to expect when migrating:**

1. **`SshSettings` has no `workers`.** Parallelism is not this layer's
   (0028), so the field moved out. switch-migrator should keep `workers` in its
   own settings; `CONSERVATIVE_WORKERS` is only a suggestion it may ignore.
2. **`CommandError` split.** `DeviceRejected` and `TransportFailed` both
   subclass it, so every existing `except CommandError` still catches both. Code
   that sniffed `"(transport "` out of `error.output` can stop.
3. **`SshSettings` is frozen**, and so are `Credentials` and `Device`. Anything
   mutating one in place needs `dataclasses.replace`. `collect_fabric()`'s
   `replace(cfg.ssh, read_timeout=max(..., 120))` already works this way.
4. **The guard refuses more than it used to.** `enable` and `terminal ...` are no
   longer askable by a caller, and a `commands:` override of a setup command is
   refused at load. Nothing in the tool does either today, which is why this is a
   note and not a blocker.

`quick_auth_check()` and the console-server routing came across as they were.

## pre-migration-checker (migration-check)

The smaller copy, and the one whose own decision 0009 already anticipated this:
its `Connect` callable makes the session pluggable, and switch-migrator already
plugs its runners in.

| Its code today | Becomes |
|---|---|
| `capture.py`: `Session` protocol | `CommandSource`, or `BaseRunner` directly. Its protocol is the same two methods. |
| `capture.py`: `netmiko_sessions()` | a `Connect` that returns an `SshRunner`. The legacy algorithms its docstring says "very old BOSS gear may need" come for free. |
| `capture.py`: `looks_rejected()` | `looks_like_error()` plus `DeviceRejected`. |
| `capture.py`: `_capture_device()`, its thread pool, `CommandStatus` | stay. |
| `platforms/*.py`: per-platform command lists | stay. |

**The one real difference.** migration-check's `Session.run` *returns* the
switch's error text and only raises when nothing came back; this layer *raises*
`DeviceRejected` and carries the text on `.output`. Its
`CommandStatus.REJECTED` / `FAILED` distinction maps exactly onto
`DeviceRejected` / `TransportFailed`, which is why the split exists - but the
adapter has to catch rather than inspect a return value.

Its rejection detector is also slightly different: it accepts any line starting
`%`, `^` or `Error:` in the first five non-empty lines, where
`looks_like_error()` requires a `%`-prefixed line to also contain a word like
`invalid` or `unrecognized`. The layer's version is the better-tested of the two,
and it is what makes a captured rejection replay as a rejection - but a
migration should check its fixtures against it rather than assume.

Its `READ_TIMEOUT_SECONDS = 180` becomes `SshSettings(read_timeout=180)`.

## netmapper

The first consumer, and it has no copy to replace: its decision 0017 chose to
wait for this layer rather than write a fourth. It needs `OfflineRunner` for its
whole test strategy (its 0010) and `SshRunner` for real discovery.

Two things it should know:

- **`Platform.JUNOS` exists but is unverified.** Its 0011 wants Junos; the
  profile here is doc-derived and `SshRunner` puts a warning in
  `setup_warnings` saying so (0031). The first real Junos read should check the
  driver, the paging command, the prompt and the `error_markers`, and then flip
  `verified=True` with a decision record.
- **Pass `platform=` to `OfflineRunner` for a Junos capture.** Junos rejections
  are not `%`-prefixed, so without the platform a captured error replays as
  successful output. VOSS and ERS captures do not need it.
- **Its concurrency should be the cautious one.** It runs under a personal
  account, which is the whole reason for `CONSERVATIVE_WORKERS` and
  `command_pause` (0030).

## TRuffle

Drives the openssh client rather than netmiko, and is standard-library-only by
design.

It can use the parts that need nothing - the runner contract, the read-only
guard, `command_slug`, `looks_like_error`, `OfflineRunner` - by implementing
`_send()` on `BaseRunner` over its own transport. It then gets the guard without
taking netmiko, which is one of the reasons the core of this subpackage has no
dependencies.

**What it would lose by moving to `SshRunner` instead:** whatever its openssh
invocation does that netmiko does not. Nobody has established what that is, so
nobody should assume the answer is "nothing". Its migration is the last one and
the most optional.

---

## What this layer deliberately does not cover

Each of these is a decision, not an omission.

| Not here | Where it belongs, and why |
|---|---|
| **Which commands to send**, fallback chains, `required` / `absent_ok` flags | The tool's. This is its subject matter, and putting it here would make this repository the place every tool's command set gets negotiated. |
| **Parallelism, ordering, per-device isolation** | The tool's. One runner per device per thread is safe; that is the whole promise. `CONSERVATIVE_WORKERS` is a published suggestion that nothing here reads. |
| **Configuration files, environment variables, credential resolution** | The tool's. Each has its own format and precedence (`SM_USERNAME`, `FE_PASSWORD`, ...). This layer takes dataclasses and reads no file and no variable. |
| **Inventories** | The tool's. The unit of work here is one `Device`. |
| **Reporting, progress display, run manifests** | The tool's. `setup_warnings` and `command_log` are the raw material; `on_command` is the hook. |
| **Parsing** | The rest of this library. Nothing in the parsers imports this subpackage, and `test_session_layering.py` keeps it that way. |
| **Retrying a rejected command** | Never, by design. The answer will not change, and a retry hides a real release or privilege finding behind latency. |
| **Retrying authentication** | Never, by design. It locks the account out on every box at once. |
| **A menu-UI device** (`cmd-interface menu`) | Out of scope. The login handler sends Ctrl-C at a `Menu` prompt, but navigating a menu is a deliberate non-goal; such a box is reported unreachable and fixed on the device. |
| **SNMP, or any transport but SSH** | Out of scope (netmapper's 0002 dropped SNMP). A new transport would implement `_send()` on `BaseRunner`. |
| **Writing to a device, ever** | Not an omission. It is the point. |

### One known regression to watch

`tools/capture.py` previously passed netmiko an explicit `expect_string` built
from the base prompt, because on a slow switch netmiko's own per-command prompt
search read leftover output as the prompt (fe-04, 2026-11-22) and every later
command then waited for that line. `SshRunner.run()` does not do this - it sends
`send_command(command, read_timeout=...)` plainly.

What stands in for it: the verified paging-off (the usual cause of leftover
output), `command_retries`, and `_recover_channel()` draining the channel after
a failed read. The capture tool also still retries and refuses to save empty
output. If that symptom comes back in the lab, the fix belongs here - probably as
a setting - and not back in the capture tool.
