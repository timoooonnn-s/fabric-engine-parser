"""fabric_weft.session: read-only CLI sessions to Extreme VOSS / BOSS switches.

Everything between "we have a host and a credential" and "we have the raw text
of a `show` command". What happens to the text afterwards is what the rest of
`fabric_weft` does - and the two halves stay strictly separate: nothing in the
parsers imports this subpackage. See `docs/decisions/0028`.

A consumer makes three or four calls:

    from fabric_weft.session import Credentials, Device, Platform, RunnerSettings
    from fabric_weft.session import SshRunner

    runner = SshRunner(
        Device("access-07", "10.1.1.17", Platform.VOSS),   # 1. what and where
        Credentials("readonly", password),                  # 2. who
        RunnerSettings(),                                   # 3. how (defaults are fine)
    )
    try:
        text = runner.run("show mlt")                       # 4. read
    finally:
        runner.close()

`OfflineRunner(name, capture_dir)` and `DryRunRunner(name, platform)` answer the
same `run()`, from a saved capture and from nothing at all, so the rest of a
tool never knows which it was given.

**Dependencies.** Everything here except `SshRunner`, `quick_auth_check` and
`enable_legacy_ssh_algorithms` is standard library only, so `import
fabric_weft.session` works with nothing installed and an offline test suite
needs no SSH stack. Those three need the `[session]` extra (netmiko and
paramiko); reaching for one without it raises a message naming the extra, not a
bare `ImportError` on netmiko.

**Read-only.** Every command sent through any runner goes through the guard in
`commands.py`. That is the whole reason this lives in one place: four tools in
this estate promise their users they only ever read, and this is the single
implementation of that promise.
"""

from typing import TYPE_CHECKING

from fabric_weft.session.commands import (
    check_overrides,
    command_slug,
    is_setup_command,
    read_only_command,
)
from fabric_weft.session.errors import (
    AuthenticationFailed,
    CommandError,
    ConnectionFailed,
    DeviceRejected,
    NotReadOnly,
    SessionError,
    TransportFailed,
    looks_like_error,
)
from fabric_weft.session.platforms import (
    PROFILES,
    Platform,
    PlatformProfile,
    profile_for,
    setup_commands,
)
from fabric_weft.session.replay import DryRunRunner, OfflineRunner
from fabric_weft.session.runner import (
    BaseRunner,
    CommandEntry,
    CommandRecord,
    CommandSource,
)
from fabric_weft.session.settings import (
    CONSERVATIVE_WORKERS,
    ConsoleServerSettings,
    Credentials,
    Device,
    RunnerSettings,
    SshSettings,
)

if TYPE_CHECKING:
    # resolved lazily at run time by __getattr__ below, so that importing this
    # subpackage works without an SSH stack; imported here so a type checker and
    # an editor still see them
    from fabric_weft.session.legacy import (
        enable_legacy_ssh_algorithms,
        quick_auth_check,
    )
    from fabric_weft.session.ssh import SshRunner

__all__ = [
    "CONSERVATIVE_WORKERS",
    "PROFILES",
    "AuthenticationFailed",
    "BaseRunner",
    "CommandEntry",
    "CommandError",
    "CommandRecord",
    "CommandSource",
    "ConnectionFailed",
    "ConsoleServerSettings",
    "Credentials",
    "Device",
    "DeviceRejected",
    "DryRunRunner",
    "NotReadOnly",
    "OfflineRunner",
    "Platform",
    "PlatformProfile",
    "RunnerSettings",
    "SessionError",
    "SshRunner",
    "SshSettings",
    "TransportFailed",
    "check_overrides",
    "command_slug",
    "enable_legacy_ssh_algorithms",
    "is_setup_command",
    "looks_like_error",
    "profile_for",
    "quick_auth_check",
    "read_only_command",
    "setup_commands",
]

_LIVE = {
    "SshRunner": ("fabric_weft.session.ssh", "SshRunner"),
    "quick_auth_check": ("fabric_weft.session.legacy", "quick_auth_check"),
    "enable_legacy_ssh_algorithms": (
        "fabric_weft.session.legacy",
        "enable_legacy_ssh_algorithms",
    ),
}


def __getattr__(name: str) -> object:
    """The three names that need an SSH stack, imported on demand.

    Keeping them out of the module body is what lets `import
    fabric_weft.session` - and so a consumer's whole offline test suite - work
    with nothing but the standard library. Asking for one without the extra
    installed says which extra to install.
    """
    if name not in _LIVE:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attribute = _LIVE[name]
    import importlib

    try:
        module = importlib.import_module(module_name)
    except ImportError as exc:
        raise ImportError(
            f"fabric_weft.session.{name} needs an SSH stack, which fabric-weft does "
            f"not install by default. Install it with: "
            f"pip install 'fabric-weft[session]'  ({exc})"
        ) from exc
    return getattr(module, attribute)
