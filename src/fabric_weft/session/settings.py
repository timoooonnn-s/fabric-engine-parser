"""What a session needs to know: the device, the credential, and the tunables.

Plain dataclasses with working defaults. This library does not read
configuration files - a tool has its own format and its own precedence rules,
and building one here would mean every consumer either accepting ours or
working around it. A tool fills these in; `docs/decisions/0028` says why the
boundary is there.

The defaults are deliberately modest rather than fast - see
`CONSERVATIVE_WORKERS` and `SshSettings.command_pause`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from fabric_weft.session.platforms import Platform

CONSERVATIVE_WORKERS = 2
"""How many devices to read at once, suggested - not enforced.

Parallelism is the tool's policy and not this library's (decision 0028), so
nothing here reads this value. It is published because the right default is a
property of *this estate* rather than of any one tool, and every tool was
picking its own number.

Two, not four, because a sweep usually runs under a named human account rather
than a service account. Every login lands in the TACACS and SIEM logs with that
person's name on it, so a discovery run across a few hundred devices is also a
burst of authentications attributable to them - exactly the shape that trips
lockout policies and authentication-spike alerts. Reading an estate twice as
slowly costs minutes; explaining the spike costs an afternoon, and being locked
out costs the change window.

Raise it for a small, known set of devices. Lower it to 1, together with
`SshSettings.command_pause`, for a sweep that should be invisible.
"""


@dataclass(frozen=True)
class Credentials:
    """One login. Never read from a configuration file by this library.

    Resolving these - environment variables, a prompt, a vault - is the tool's
    job, because the tool knows which variables its operators already have set.
    A read-only account is sufficient for everything here.
    """

    username: str
    password: str = field(repr=False)
    """Kept out of the repr: a dataclass prints every field, and a credential
    reaches a log or a traceback through whatever happens to hold it - a
    runner, a settings object, an adapter in another tool."""


@dataclass(frozen=True)
class Device:
    """Which device a session is for.

    `console` is its line on a console server, used for a box with no reachable
    management IP. Set it only together with `ConsoleServerSettings`.
    """

    name: str
    host: str
    platform: Platform
    console: str = ""


@dataclass(frozen=True)
class SshSettings:
    """How a session behaves. The same for every device of a run.

    Defaults are what this estate runs with. The four escape hatches for
    stubborn old gear are `legacy_algorithms` (leave on), `global_delay_factor`,
    `default_enter` and `disabled_algorithms` - in that order, each costing more
    than the last.

    Modest rather than fast, on purpose: one retry and not three, a session
    abandoned after two dead reads, and `command_pause` available for a sweep
    that must not look like a burst. See `CONSERVATIVE_WORKERS`.
    """

    conn_timeout: int = 20
    """SSH establishment seconds. Also floors the banner and auth timeouts at 15,
    because slow boxes print long MOTDs."""

    read_timeout: int = 60
    """Per-command read ceiling. A full MAC table on a busy stack wants more;
    migration-check uses 180."""

    retries: int = 1
    """Reconnect attempts after a *connect* failure. Never applies to
    authentication: retrying a bad credential across an inventory locks the
    account out on every box at once."""

    command_retries: int = 1
    """Re-sends of one command that died on *transport*. Never applies to a
    command the device rejected - that answer will not change."""

    max_transport_failures: int = 2
    """Consecutive transport failures after which the session is abandoned, so a
    box that dies mid-read costs seconds instead of a full read_timeout per
    remaining command. A success resets the count."""

    command_pause: float = 0.0
    """Seconds to wait before each command, to pace one session deliberately.

    Zero by default: a single session's reads are not what anybody notices. It
    is here for the sweep that should be invisible - a discovery run under a
    named human account is a burst of logins and commands with that person's
    name on it in TACACS and the SIEM, and a tool that wants to spread that over
    an hour instead of a minute should be able to say so without writing its own
    sleep around the runner. Paired with a worker count of 1 it turns a sweep
    into a trickle.

    It paces commands within one session; how many sessions run at once stays
    the tool's call (`CONSERVATIVE_WORKERS`)."""

    legacy_algorithms: bool = True
    """Append the SHA-1 kex, CBC ciphers and ssh-rsa/ssh-dss host keys old
    ERS/BOSS gear needs. Free for modern devices: appended, never prepended."""

    global_delay_factor: float = 1.0
    """Multiply every read wait. Costs time on every device of the run, so raise
    it only after the default has actually failed on a slow ERS CPU."""

    default_enter: str | None = None
    """Line terminator, e.g. `"\\r\\n"` for ERS/BOSS boxes that ignore a bare
    `"\\n"` and therefore never answer prompt detection at all."""

    disabled_algorithms: dict[str, list[str]] | None = None
    """paramiko's pin-*out*, keys `kex`/`ciphers`/`keys`. Last resort, for a
    modern algorithm a device negotiates but implements badly - the symptom is a
    channel that connects and returns garbage."""


@dataclass(frozen=True)
class ConsoleServerSettings:
    """How to reach a switch's serial console through a terminal server.

    Only the mechanics live here; *which* line a switch hangs off is
    `Device.console`. Two common flavours, both template-driven so the exact
    scheme stays in the tool's configuration:

    * username-embedded (Avocent-style `ssh user:7003@tsserver`):
      `username_template="{username}:70{port}"`
    * TCP-port-per-line (OpenGear-style `ssh -p 3003 tsserver`):
      `tcp_port_template="30{port}"`

    `{port}` is the device's `console` value, `{username}` the login name.
    """

    host: str = ""
    username_template: str = ""
    tcp_port_template: str = ""
    device_type: str = "generic_termserver"
    """netmiko driver for the terminal server itself."""

    username: str = ""
    """Terminal server's own account, when it has one. Empty reuses the device
    credentials for both hops. A tool that reads these from the environment
    puts the result here rather than having this library read its variables."""

    password: str = field(default="", repr=False)

    @property
    def configured(self) -> bool:
        return bool(self.host)

    def resolve(self, username: str, console: str) -> tuple[str, int]:
        """(login username, TCP port) for one console line."""
        user = username
        if self.username_template:
            user = self.username_template.format(username=username, port=console)
        port = 22
        if self.tcp_port_template:
            port = int(self.tcp_port_template.format(port=console))
        return user, port

    def check_templates(self) -> None:
        """Render both templates once, where a configuration error belongs.

        `resolve()` formats them at connect time with no guard, so a mistyped
        field - `{user}` for `{username}`, `{prt}` for `{port}` - raised an
        uncaught `KeyError` per device. A tool that catches per-device errors
        then reported every switch as unreachable with a message that named
        neither the template nor the typo. Call this when the configuration is
        loaded.
        """
        try:
            self.resolve("probe", "1")
        except (KeyError, IndexError, ValueError) as exc:
            raise ValueError(
                f"console server templates do not render: {exc.__class__.__name__}: {exc}. "
                f"username_template takes {{username}} and {{port}}, "
                f"tcp_port_template takes {{port}} and must render to a number."
            ) from exc


@dataclass(frozen=True)
class RunnerSettings:
    """How a live session behaves, beyond the SSH tunables.

    `raw_skip` lists commands whose output must not reach `raw_dir`. A tool that
    reads the running-config for one field and then drops the text would
    otherwise keep on disk exactly the RADIUS keys and SNMP users that
    discarding was meant to avoid. Matched against both the requested and the
    overridden spelling.
    """

    ssh: SshSettings = field(default_factory=SshSettings)
    command_overrides: dict[str, str] = field(default_factory=dict)
    console_server: ConsoleServerSettings | None = None
    raw_dir: Path | None = None
    raw_skip: tuple[str, ...] = ()
