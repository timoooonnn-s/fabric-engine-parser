"""The two runners that touch no network: replay a capture, or preview a run.

Both are standard library only. That is on purpose and it is what makes a
consumer's whole test suite runnable with no SSH stack installed and no device
anywhere: netmapper's test strategy is built on `OfflineRunner` against captured
text, and every collector test in switch-migrator already works this way.
"""

from __future__ import annotations

from pathlib import Path

from fabric_weft.session.commands import command_slug
from fabric_weft.session.errors import (
    ConnectionFailed,
    DeviceRejected,
    TransportFailed,
    looks_like_error,
)
from fabric_weft.session.platforms import Platform, profile_for, setup_commands
from fabric_weft.session.runner import BaseRunner, CommandRecord


class OfflineRunner(BaseRunner):
    """Replays command output from `<root>/<device name>/<command slug>.txt`.

    The same `command_slug()` a live capture writes with, so a capture replays
    with no translation step. Platform-agnostic: a capture is text, and the
    guard falls back to the verbs every platform allows.

    A captured rejection replays as a rejection, because the same
    `looks_like_error()` reads it - so a test built on a capture sees what the
    device really did, including its errors.
    """

    def __init__(
        self,
        name: str,
        root: Path,
        command_overrides: dict[str, str] | None = None,
        platform: Platform | None = None,
    ) -> None:
        self.name = name
        # `platform` is optional because a capture is just text, and switch-migrator
        # replays without one. Pass it when the platform words a rejection in a way
        # the shared detector cannot see - Junos does - or a captured error replays
        # as successful output. It also narrows the read-only guard to that
        # platform's verbs, which is never wider.
        self.platform = platform
        self._error_markers = profile_for(platform).error_markers if platform else ()
        self.setup_warnings: list[str] = []
        self.command_log: list[CommandRecord] = []
        self.command_overrides = dict(command_overrides or {})
        self.device_dir = root / name
        if not self.device_dir.is_dir():
            raise ConnectionFailed(f"{name}: no capture directory at {self.device_dir}")

    def has_capture(self, command: str) -> bool:
        """Whether this capture holds `command` at all.

        A capture made by an older build simply lacks commands that were added
        since, which is not the device failing to answer them - a caller that
        cares about the difference asks first.
        """
        return self._path_for(self._map(command.strip())).is_file()

    def _path_for(self, command: str) -> Path:
        return self.device_dir / f"{command_slug(command)}.txt"

    def _send(self, requested: str, command: str) -> str:
        started = self._log_start(command)
        path = self._path_for(command)
        if not path.is_file():
            self._log_end(command, started, False, error="no capture file")
            raise TransportFailed(command, f"(offline) no capture file {path}")
        output = path.read_text(encoding="utf-8", errors="replace")
        if looks_like_error(output, self._error_markers):
            self._log_end(command, started, False, error="device rejected")
            raise DeviceRejected(command, output)
        self._log_end(command, started, True)
        return output


class DryRunRunner(BaseRunner):
    """Records what WOULD be sent, and connects to nothing.

    The honest answer to "prove this tool only reads". Every command comes back
    empty, which walks a collector down *all* of its fallback branches - so the
    recorded list is the full set of commands the tool could send to this
    device, not the subset one release happens to accept. Because it is produced
    by running the real collection code against this runner, it cannot drift
    away from what the tool actually does.

    `commands` is seeded with the session-setup commands a live run would send
    outside the collectors - the privilege command and every paging spelling,
    fallbacks included - because the list has to be the complete answer. They
    are seeded unmapped, because `check_overrides` refuses to remap them: the
    setup commands are this library's, not the caller's. The one write the list
    cannot carry is the `q` keystroke `SshRunner` sends to kill a stuck pager,
    which is channel recovery and not a command.
    """

    def __init__(
        self, name: str, platform: Platform, command_overrides: dict[str, str] | None = None
    ) -> None:
        self.name = name
        self.platform = platform
        self.setup_warnings: list[str] = []
        self.command_log: list[CommandRecord] = []
        self.command_overrides = dict(command_overrides or {})
        self.commands: list[str] = list(setup_commands(platform))

    def _send(self, requested: str, command: str) -> str:
        started = self._log_start(command)
        self.commands.append(command)
        self._log_end(command, started, True)
        return ""
