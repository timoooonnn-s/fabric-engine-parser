"""The runner contract: one `run(command) -> str`, and the choke point behind it.

Every piece of device traffic in a consuming tool goes through one of these.
That is what makes a progress display, a raw capture, a run manifest and the
read-only guarantee possible at all: each hangs off this one place instead of
being threaded through every collector. A code path that talks to a device
without a runner has silently broken all four.

`run()` is deliberately not the method a runner implements. It is the template:
it maps the spelling, puts the result through the read-only guard, and only then
calls `_send()`. A runner subclass implements `_send()`, so no runner - not even
a new one written later, not even a test double built from this base - can skip
the guard.
"""

from __future__ import annotations

import contextlib
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Protocol

from fabric_weft.session.commands import read_only_command
from fabric_weft.session.platforms import Platform

CommandEntry = dict[str, object]
"""One sent command as a manifest stores it: `vars()` of a `CommandRecord`."""


@dataclass
class CommandRecord:
    """One command as it was actually sent - the raw material for a run manifest
    and for a progress display."""

    command: str
    ok: bool
    attempts: int = 1
    duration_ms: int = 0
    error: str = ""


class CommandSource(Protocol):
    """What a collector needs from a device: an answer per command.

    Runners are one. Anything that sits in front of a runner - a memo that
    answers from commands already sent, a cache - is another, which is why
    collectors take this and not `BaseRunner`.
    """

    def run(self, command: str) -> str: ...


class BaseRunner:
    """The contract, and the guard that every runner inherits.

    Subclasses set `name`, `setup_warnings` and `command_log` in their own
    `__init__` and implement `_send`.
    """

    name: str = ""

    platform: Platform | None = None
    """Narrows the read-only guard to one platform's verbs. `None` - a runner
    that replays captures and does not know or care - uses the verbs every
    platform allows, which is never wider."""

    setup_warnings: list[str]
    """Session-setup problems, for a tool to merge into its own report. A
    warning, not a failure: the commands that still work produce useful data."""

    command_log: list[CommandRecord]
    """Every command this runner sent, in order."""

    on_command: Callable[[str, str, int], None] | None = None
    """Progress hook, called as `on_command(device, command, index)` BEFORE the
    command is sent."""

    command_overrides: Mapping[str, str] = MappingProxyType({})
    """Per-command spelling overrides, applied here at the choke point so the
    live runner, the capture filename, the replay and the preview all see the
    same remapped spelling. Values must already be validated - `run()` checks
    the result again regardless."""

    def run(self, command: str) -> str:
        """The answer to `command`, or raise.

        Raises `NotReadOnly` before anything is sent if the command - after any
        override - is not a single read-only command for this runner's platform;
        `DeviceRejected` if the device answered with a CLI error;
        `TransportFailed` if no answer came back.
        """
        requested = command.strip()
        to_send = read_only_command(
            self._map(requested), self.platform, what=f"[{self.name or 'runner'}]"
        )
        return self._send(requested, to_send)

    def close(self) -> None:
        """Release whatever the session holds. Best-effort by contract: teardown
        must never mask the real result."""

    def _send(self, requested: str, command: str) -> str:
        """Send the guarded command. `requested` is the caller's spelling before
        any override, which `raw_skip` still has to match against."""
        raise NotImplementedError

    def _map(self, command: str) -> str:
        return self.command_overrides.get(command, command)

    def _log_start(self, command: str) -> float:
        if self.on_command is not None:
            with contextlib.suppress(Exception):  # a progress display must never fail a read
                self.on_command(self.name, command, len(self.command_log) + 1)
        return time.monotonic()

    def _log_end(
        self, command: str, started: float, ok: bool, attempts: int = 1, error: str = ""
    ) -> None:
        self.command_log.append(
            CommandRecord(
                command=command,
                ok=ok,
                attempts=attempts,
                duration_ms=int((time.monotonic() - started) * 1000),
                error=error[:200],
            )
        )
