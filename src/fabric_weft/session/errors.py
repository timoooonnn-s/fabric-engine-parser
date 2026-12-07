"""What can go wrong in a session, and how a device rejection is recognised.

Two failures mean very different things, and confusing them is the most common
way to make a tool lie about a device:

* `ConnectionFailed` - the device was never usable. Nothing was read.
* `CommandError` - *this* command failed; the session may still be fine.

`CommandError` splits again, because its two causes call for opposite
handling. `DeviceRejected` is a fact about the release or the privilege level:
re-sending cannot produce a different answer. `TransportFailed` is a lost read:
re-sending can. Callers that only care "did this command work" catch
`CommandError`; callers that record *why* (migration-check writes REJECTED
separately from FAILED) catch the two subclasses.
"""

from __future__ import annotations

# Error markers seen across VOSS 8.x-9.4.x and ERS/BOSS.
_ERROR_MARKERS = (
    "% invalid input",
    "% incomplete command",
    "% unrecognized command",
    "% cannot modify",
    "error: invalid",
    "invalid command",
    "ambiguous command",
)

_ERROR_LINE_KEYWORDS = (
    "invalid",
    "incomplete",
    "unrecognized",
    "ambiguous",
    "not allowed",
    "cannot modify",
)

# How far into the output the cheap first pass looks.
_HEAD = 200


class SessionError(Exception):
    """Base for everything this library raises, so a caller can catch one type."""


class NotReadOnly(SessionError):
    """A command is not a single read-only command, so it was never sent.

    Raised by the guard in `commands.py`, both when a configuration file is
    loaded and at the runner choke point. See `docs/decisions/0002`.
    """


class ConnectionFailed(SessionError):
    """The session could not be opened: SSH, authentication, or no CLI prompt.

    The message is built to be readable in a report of a hundred switches: one
    line, no device banner. `SshRunner._fail` is where that happens.
    """


class AuthenticationFailed(ConnectionFailed):
    """The device answered and refused the credential.

    A subclass rather than a message, because the difference matters to a
    caller: a box that is off and a box that rejected the login are different
    facts about a network, and a tool that draws one as the other is lying
    about it. It is never retried - retrying a bad credential across an
    inventory locks the account out on every box at once.
    """


class CommandError(SessionError):
    """One command did not produce usable output."""

    def __init__(self, command: str, output: str) -> None:
        super().__init__(f"device rejected command {command!r}")
        self.command = command
        self.output = output


class DeviceRejected(CommandError):
    """The device answered, and its answer was a CLI error.

    Never retried: the release does not have this command, or the session is
    not privileged enough for it. A second send returns the same error.
    """


class TransportFailed(CommandError):
    """No answer came back - a read timed out, the socket died, or the session
    was abandoned after repeated failures.

    Retryable, and the only failure the circuit breaker counts.
    """

    def __init__(self, command: str, output: str) -> None:
        super().__init__(command, output)
        # the base class message says "rejected", which is exactly what this is not
        self.args = (f"command {command!r} got no answer: {output}",)


def looks_like_error(output: str, line_markers: tuple[str, ...] = ()) -> bool:
    """Whether a device answered with a CLI error instead of output.

    Three passes. The cheap one scans the first 200 characters for a marker
    anywhere. The second scans every line for a `%`-prefixed error, because VOSS
    prints a `Command Execution Time:` banner framed by 84-character rules -
    over 200 characters - *before* the error, so a head-only scan misses it
    entirely. The `%`-prefix requirement is what keeps ordinary table data
    holding a percent sign (`utilization: 42 %`) from reading as an error.

    The third pass takes `line_markers` - a platform's own rejection wording,
    from `PlatformProfile.error_markers` - and matches each only at the **start
    of a line**. That anchor is the whole point of the parameter rather than
    more entries in the shared list: Junos rejects a command with
    `error: syntax error` and `unknown command.`, while
    `show interfaces extensive` on the very same box prints `Input errors: 0`
    and `Output errors: 0`. An unanchored `error:` would read a healthy
    interface counter table as a failed command.
    """
    head = output.strip().lower()[:_HEAD]
    if any(marker in head for marker in _ERROR_MARKERS):
        return True
    lines = [line.strip().lower() for line in output.splitlines()]
    if any(line.startswith("%") and any(k in line for k in _ERROR_LINE_KEYWORDS) for line in lines):
        return True
    return any(line.startswith(line_markers) for line in lines) if line_markers else False
