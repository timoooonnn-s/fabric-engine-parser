"""The live runner: one netmiko session to one device, read-only.

A session goes through five phases, and every one of them exists because of a
real failure in this estate. `docs/session-phases.md` is the long version.

    0  legacy algorithms   process-wide paramiko preferences, appended
    1  connect             retry policy, and never for authentication
    1b login ritual        BOSS Ctrl-Y, or a serial console
    2  privilege           'enable', where the platform has a privileged mode
    3  paging off          and VERIFY the device accepted it
    4  run                 retry transport, never a rejection; circuit breaker
    5  close               best-effort, never masks the real result
"""

from __future__ import annotations

import contextlib
import io
import logging
import time
from typing import Any

from fabric_weft.session.commands import command_slug, setup_command
from fabric_weft.session.errors import (
    AuthenticationFailed,
    ConnectionFailed,
    DeviceRejected,
    TransportFailed,
    looks_like_error,
)
from fabric_weft.session.legacy import enable_legacy_ssh_algorithms
from fabric_weft.session.login import drive_console_login, patient_ers_class
from fabric_weft.session.platforms import Platform, profile_for
from fabric_weft.session.runner import BaseRunner, CommandRecord
from fabric_weft.session.settings import Credentials, Device, RunnerSettings

log = logging.getLogger(__name__)

_BANNER_TAIL = 1000  # characters of captured device output kept for a failure message
_PAGING_READ_TIMEOUT = 15


class SshRunner(BaseRunner):
    """A live, privileged, paging-disabled CLI session to one device.

    Constructing it connects. A failure to connect raises `ConnectionFailed`,
    and nothing was read. Once constructed, `run()` returns output or raises.

    One runner per device per thread. `enable_legacy_ssh_algorithms()` mutates
    process-global paramiko state and is the only global mutation in this
    library; it is locked and idempotent. Do not add more.
    """

    # class-level defaults so a runner built without __init__ - which is how the
    # tests drive it, with no device - still satisfies every branch
    platform: Platform  # always a real one here, unlike a replay runner
    raw_skip: tuple[str, ...] = ()
    console: str = ""
    console_server: Any = None

    paging_off: bool = False
    """Set once the device accepted a paging-disable command. Until then a
    timeout may be a stuck `--More--` pager, which changes how to recover."""

    def __init__(self, device: Device, creds: Credentials, settings: RunnerSettings) -> None:
        self.name = device.name
        self.host = device.host
        self.platform = device.platform
        self.profile = profile_for(device.platform)
        self.console = device.console
        self.ssh = settings.ssh
        self.raw_dir = settings.raw_dir
        self.raw_skip = tuple(settings.raw_skip)
        self.command_overrides = dict(settings.command_overrides)
        self.console_server = settings.console_server
        self.setup_warnings: list[str] = []
        self.command_log: list[CommandRecord] = []
        self._transport_failures = 0
        self._dead = False
        # captures the login/banner bytes, so a connect failure can show what the
        # device actually sent instead of an opaque 'pattern not detected'
        self._session_log = io.BytesIO()
        if not self.profile.verified:
            self.setup_warnings.append(
                f"platform '{self.platform}' has no verified capture behind it in this "
                f"estate - its driver, paging command and privilege handling are "
                f"doc-derived; check the output before trusting it"
            )
        if self.ssh.legacy_algorithms:
            enable_legacy_ssh_algorithms()
        self._conn = self._connect(creds)
        # connected: stop the in-memory session log growing with every command's
        # output, which on a fabric-wide listing can be very large
        with contextlib.suppress(Exception):  # purely a memory optimisation
            if getattr(self._conn, "session_log", None) is not None:
                self._conn.session_log.session_log = None
        self._ensure_privileged()
        self._ensure_paging_disabled()

    # -- phase 2: privilege ------------------------------------------------- #

    def _ensure_privileged(self) -> None:
        """Enter the mode the reads need, where the platform has one.

        VOSS and ERS log in at user EXEC (`>`), where whole command trees are
        simply absent: on VOSS 8.x `show interfaces gigabitEthernet ...` and
        `show lldp ...` are privileged-only while `show mlt` / `show vlan` work
        in both modes. That mix is what made the failure confusing - some
        commands worked, so it looked like release variance rather than a
        privilege problem. netmiko's VSP and ERS drivers do not send `enable` on
        their own, and an operator types `ena` interactively without thinking
        about it.

        A platform with no privileged mode (Junos) skips this entirely, rather
        than sending a command that would land at the prompt as an error.
        """
        if not self.profile.privilege_command:
            return
        command = setup_command(self.profile.privilege_command, self.platform)
        try:
            prompt = self._conn.find_prompt().strip()
        except Exception as exc:  # broad on purpose: commands may still work
            log.warning("[%s] could not read prompt to check privilege level: %s", self.name, exc)
            return
        if prompt.endswith("#"):
            return
        detail = ""
        try:
            self._conn.enable(cmd=command)
            prompt = self._conn.find_prompt().strip()
        except Exception as exc:  # broad on purpose: e.g. box wants an enable password
            first = str(exc).splitlines()[0] if str(exc) else exc
            detail = f" ({exc.__class__.__name__}: {first})"
        if prompt.endswith("#"):
            log.debug("[%s] entered privileged EXEC", self.name)
            return
        self.setup_warnings.append(
            f"could not enter privileged EXEC via '{command}' - prompt stays at "
            f"'>'{detail}; privileged-only commands (show interfaces "
            f"gigabitEthernet, show lldp) will fail on this device - check the "
            f"account's access level"
        )
        log.warning("[%s] %s", self.name, self.setup_warnings[-1])

    # -- phase 3: paging ---------------------------------------------------- #

    def _ensure_paging_disabled(self) -> None:
        """Send the paging-disable command and check the device accepted it.

        netmiko sends one too, but it only verifies the command *echo*, not
        whether the device accepted it, and it runs *before* the session is
        privileged. If the pager stays active, every long output stalls at
        `--More--` and the stuck pager swallows the next command's characters -
        one missed paging command corrupts the rest of the session, not just one
        output.

        So send it again, now privileged, and read the device's actual answer.
        A rejection *or* an exception moves on to the next spelling: a
        `ReadTimeout` on the first form must not cost the fallback, or one slow
        read leaves the pager alive for the whole session.
        """
        details: list[str] = []
        for spelling in self.profile.paging_disable:
            command = setup_command(spelling, self.platform)
            try:
                out = self._conn.send_command(command, read_timeout=_PAGING_READ_TIMEOUT)
            except Exception as exc:  # broad on purpose: never fail the device here
                details.append(f"'{command}': {exc.__class__.__name__}: {exc}")
                self._recover_channel()
                continue
            if not looks_like_error(out, self.profile.error_markers):
                self.paging_off = True
                return
            answer = " | ".join(line.strip() for line in out.splitlines() if line.strip())[:120]
            details.append(f"device rejected '{command}': {answer}")
        self.setup_warnings.append(
            "; ".join(details)[:300] + " - long command outputs may stall on this device"
        )
        log.warning("[%s] %s", self.name, self.setup_warnings[-1])

    # -- phase 1: connect --------------------------------------------------- #

    def _connect(self, creds: Credentials) -> Any:
        try:
            from netmiko import ConnectHandler
            from netmiko.exceptions import (
                NetmikoAuthenticationException,
                NetmikoTimeoutException,
            )
        except ImportError as exc:
            # The import is deferred so that the core costs nothing, which means
            # a missing SSH stack surfaces here, at the first connect. Say what
            # to install: `ModuleNotFoundError: netmiko`, three layers down a
            # consumer's traceback, names nothing a person can act on.
            raise ConnectionFailed(
                f"{self.name}: no SSH stack installed, so no session can be opened "
                f"({exc}). Install it with: pip install 'fabric-weft[session]'"
            ) from exc

        params: dict[str, Any] = {
            "device_type": self.profile.netmiko_device_type,
            "host": self.host,
            "username": creds.username,
            "password": creds.password,
            "conn_timeout": self.ssh.conn_timeout,
            # slow boxes print long MOTDs
            "banner_timeout": max(15, self.ssh.conn_timeout),
            "auth_timeout": max(15, self.ssh.conn_timeout),
            "read_timeout_override": self.ssh.read_timeout,
            "fast_cli": False,  # old ERS gear chokes on netmiko's fast path
            "session_log": self._session_log,
            "session_log_record_writes": False,  # never record what we send: the password
        }
        if self.ssh.global_delay_factor and self.ssh.global_delay_factor != 1.0:
            params["global_delay_factor"] = self.ssh.global_delay_factor
        if self.ssh.default_enter:
            # some ERS/BOSS boxes only answer a CR+LF; netmiko's default is '\n'
            # and leaves prompt detection waiting forever
            params["default_enter"] = self.ssh.default_enter
        if self.ssh.disabled_algorithms:
            params["disabled_algorithms"] = self.ssh.disabled_algorithms

        # a login ritual needs a netmiko subclass, and ConnectHandler only
        # dispatches by string name - so instantiate the class directly
        connect_cls = patient_ers_class() if self.profile.patient_login else None

        last_exc: Exception | None = None
        for attempt in range(self.ssh.retries + 1):
            try:
                log.debug(
                    "connecting to %s (%s) as %s, attempt %d",
                    self.name,
                    self.host,
                    creds.username,
                    attempt + 1,
                )
                if self._via_console:
                    return self._connect_via_console(creds)
                if connect_cls is not None:
                    direct = {k: v for k, v in params.items() if k != "device_type"}
                    return connect_cls(**direct)
                return ConnectHandler(**params)
            except NetmikoAuthenticationException as exc:
                # never retried, by design: retrying a bad credential across an
                # inventory locks the account out on every box at once
                raise self._fail(exc, "authentication failed", AuthenticationFailed) from exc
            except ConnectionFailed:
                raise  # already a finished, named failure (the console login gave up)
            except (NetmikoTimeoutException, OSError) as exc:
                last_exc = exc
                if attempt < self.ssh.retries:
                    time.sleep(2 * (attempt + 1))
            except Exception as exc:
                # paramiko's 'Incompatible ssh peer (no acceptable kex)' and
                # netmiko's ReadTimeout land here: retrying an algorithm
                # mismatch is pure waiting
                raise self._fail(exc) from exc
        # range(retries + 1) runs at least once, and every pass returns, raises,
        # or records the exception
        assert last_exc is not None
        raise self._fail(last_exc) from last_exc

    @property
    def _via_console(self) -> bool:
        """Route through the terminal server? Needs both halves: the device's
        console line AND a configured console server."""
        return bool(self.console and self.console_server and self.console_server.configured)

    def _connect_via_console(self, creds: Credentials) -> Any:
        """SSH to the terminal server, land on the device's serial console, drive
        the device's own console login, then hand the live channel to the
        platform's netmiko driver.

        After the redispatch the session is indistinguishable from a direct SSH:
        same privilege check, same paging check, same reads.
        """
        from netmiko import ConnectHandler, redispatch

        cs = self.console_server
        assert cs is not None, "only reached when _via_console said yes"
        username, port = cs.resolve(cs.username or creds.username, self.console)
        log.debug(
            "[%s] via console server %s port %s as %s (line %s)",
            self.name,
            cs.host,
            port,
            username,
            self.console,
        )
        conn = ConnectHandler(
            device_type=cs.device_type,
            host=cs.host,
            port=port,
            username=username,
            password=cs.password or creds.password,
            conn_timeout=self.ssh.conn_timeout,
            banner_timeout=max(15, self.ssh.conn_timeout),
            auth_timeout=max(15, self.ssh.conn_timeout),
            session_log=self._session_log,
            session_log_record_writes=False,
        )
        try:
            self._drive_console_login(conn, creds)
            redispatch(conn, device_type=self.profile.netmiko_device_type)
        except Exception:
            with contextlib.suppress(Exception):
                conn.disconnect()
            raise
        return conn

    def _drive_console_login(self, conn: Any, creds: Credentials) -> None:
        host = self.console_server.host if self.console_server else "?"
        drive_console_login(
            conn,
            creds,
            f"{self.name}: connected to console server {host} (line {self.console})",
        )

    # -- failure messages --------------------------------------------------- #

    def _captured_tail(self, limit: int = _BANNER_TAIL) -> str:
        """Sanitised tail of what the device sent during connect, for a failure."""
        try:
            data = self._session_log.getvalue().decode("utf-8", "replace")
        except Exception:  # broad on purpose: diagnostics, never a reason to fail
            return ""
        # collapse to one spaced-out line so it fits on a report row
        return " | ".join(ln.strip() for ln in data.splitlines() if ln.strip())[-limit:].strip()

    def _fail(
        self,
        exc: Exception,
        note: str = "",
        kind: type[ConnectionFailed] = ConnectionFailed,
    ) -> ConnectionFailed:
        """Build a concise, one-line connect failure.

        The device's login banner is verbose, and across a wall of dead switches
        it drowns the report - so it goes to the log file, never into the error.

        **The presence of captured bytes is itself a diagnosis.** If the session
        log holds anything, the SSH transport already succeeded, so this is a
        prompt or login problem and *not* ciphers; a short hint says so. If the
        device sent nothing, no hint is added, because then it really may be an
        algorithm mismatch.
        """
        tail = self._captured_tail()
        if tail:
            log.warning(
                "[%s] device output during failed connect (SSH negotiated OK; no "
                "#/> prompt seen): %s",
                self.name,
                tail,
            )
        reason = note or self._clean_reason(exc)
        hint = (
            " [reached the device but got no CLI prompt - on ERS this is the "
            "'Ctrl-Y to begin' login gate or a slow box; raw output in the log]"
            if tail
            else ""
        )
        return kind(f"{self.name}: {reason}{hint}")

    @staticmethod
    def _clean_reason(exc: Exception) -> str:
        """First non-empty line of the exception - netmiko's ReadTimeout is a
        multi-paragraph 'Things you might try...' blob we do not want spilling
        into a report."""
        for line in str(exc).splitlines():
            if line.strip():
                return f"{exc.__class__.__name__}: {line.strip()}"
        return exc.__class__.__name__

    # -- phase 4: run ------------------------------------------------------- #

    def _recover_channel(self) -> None:
        """Drain the channel after a timeout, so the NEXT command is not
        swallowed by what is left of this one.

        A stuck `--More--` pager is only possible while paging could not be
        turned off, and only then is `q` sent. With paging verified off a timeout
        is a slow command, and a `q` would land at the prompt as a command of its
        own - an error on a 9.4 box, and not harmless on every release.
        """
        try:
            if not self.paging_off:
                self._conn.write_channel("q\n")
            time.sleep(0.5)
            self._conn.clear_buffer()
        except Exception:  # broad on purpose: purely best-effort recovery
            pass

    def _send(self, requested: str, command: str) -> str:
        if self._dead:
            raise TransportFailed(
                command, "(skipped: session abandoned after repeated transport failures)"
            )
        if self.ssh.command_pause:
            # before the command and not after, so the pause covers the first one
            # too: a sweep meant to trickle must not open with a burst and only
            # then slow down
            time.sleep(self.ssh.command_pause)
        started = self._log_start(command)
        attempts = 0
        # A transport failure gets a second chance: one dropped read or one stuck
        # pager should not cost a whole column of the report. A command the
        # DEVICE rejected is a different thing entirely - that answer will not
        # change on a re-send, so it is never retried.
        for attempt in range(self.ssh.command_retries + 1):
            attempts = attempt + 1
            log.debug("[%s] %s%s", self.name, command, f" (retry {attempt})" if attempt else "")
            try:
                output = self._conn.send_command(command, read_timeout=self.ssh.read_timeout)
            except Exception as exc:  # netmiko ReadTimeout, socket errors, ...
                self._recover_channel()
                if attempt < self.ssh.command_retries and not self._dead:
                    log.info(
                        "[%s] '%s' failed (%s) - retrying",
                        self.name,
                        command,
                        exc.__class__.__name__,
                    )
                    time.sleep(1.0 * (attempt + 1))
                    continue
                self._transport_failures += 1
                if self._transport_failures >= self.ssh.max_transport_failures:
                    self._dead = True
                    log.error(
                        "[%s] abandoning session after %d consecutive transport failures",
                        self.name,
                        self._transport_failures,
                    )
                self._log_end(command, started, False, attempts, str(exc))
                raise TransportFailed(
                    command, f"(transport {exc.__class__.__name__}) {exc}"
                ) from exc
            break
        self._transport_failures = 0  # the breaker is for a session that stopped
        self._capture(requested, command, output)
        if looks_like_error(output, self.profile.error_markers):
            self._log_end(command, started, False, attempts, "device rejected")
            raise DeviceRejected(command, output)
        self._log_end(command, started, True, attempts)
        return str(output)

    def _capture(self, requested: str, command: str, output: str) -> None:
        """Write the answer under `raw_dir`, unless this run is going to discard it.

        Deliberately before error detection, so a rejection is captured too and
        replays offline exactly as the device answered it.

        `raw_skip` is matched against both spellings: an override renames the
        command, and matching only the mapped form let an override for
        `show running-config` walk the config - RADIUS keys and all - straight
        into the capture.
        """
        if self.raw_dir is None or command in self.raw_skip or requested in self.raw_skip:
            return
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        # explicit encoding: the default is locale-dependent, and a
        # UnicodeEncodeError here is not a command failure - it would escalate to
        # 'collection crashed' for the whole device
        (self.raw_dir / f"{command_slug(command)}.txt").write_text(output, encoding="utf-8")

    # -- phase 5: close ----------------------------------------------------- #

    def close(self) -> None:
        with contextlib.suppress(Exception):  # teardown never masks the real result
            self._conn.disconnect()
