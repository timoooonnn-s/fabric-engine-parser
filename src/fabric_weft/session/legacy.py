"""paramiko-level concerns: the legacy algorithms old gear needs, and a fast
authentication pre-flight.

Both import paramiko, which is why they are not in the standard-library core.
Import this module only when a live session is actually wanted.
"""

from __future__ import annotations

import contextlib
import logging
import threading
from typing import Any

from fabric_weft.session.settings import Credentials, SshSettings

log = logging.getLogger(__name__)

LEGACY_KEX = (
    "diffie-hellman-group14-sha1",
    "diffie-hellman-group-exchange-sha1",
    "diffie-hellman-group1-sha1",
)
LEGACY_CIPHERS = ("aes256-cbc", "aes192-cbc", "aes128-cbc", "3des-cbc")
LEGACY_KEYS = ("ssh-rsa", "ssh-dss")


class _LegacyAlgorithms:
    """paramiko's algorithm tables are process-wide, so is the record that the
    legacy ones were appended to them."""

    def __init__(self) -> None:
        self.enabled = False
        self.lock = threading.Lock()


_LEGACY = _LegacyAlgorithms()


def enable_legacy_ssh_algorithms() -> list[str]:
    """Append the legacy SSH algorithms old ERS/BOSS gear needs - SHA-1 kex, CBC
    ciphers, ssh-rsa/ssh-dss host keys - to paramiko's client preference lists,
    where this paramiko build implements them.

    Returns the algorithms newly enabled; empty when it has already run.

    Three properties are load-bearing, and each has a test:

    * **Appended, never prepended.** Modern algorithms keep priority, so a
      current VOSS switch negotiates exactly what it would have anyway; only a
      server offering nothing better falls back to this set. Prepending would
      downgrade every healthy session in the estate to SHA-1 and CBC.
    * **Idempotent and thread-safe.** It mutates a process-wide paramiko class
      while runners are built from a thread pool, so it happens once, under a
      lock.
    * **Only what this build implements** is added; anything missing is logged
      as a warning naming the paramiko pin.

    Nothing here touches the device, the OS, `/etc/ssh` or any system-wide
    crypto policy. It is entirely inside this process's paramiko.
    """
    try:
        from paramiko.transport import Transport
    except ImportError as exc:  # the extra is not installed
        raise ImportError(
            f"enabling the legacy SSH algorithms needs paramiko ({exc}). "
            f"Install it with: pip install 'fabric-weft[session]'"
        ) from exc

    added: list[str] = []
    with _LEGACY.lock:
        if _LEGACY.enabled:
            return added

        def extend(attr: str, wanted: tuple[str, ...], implemented: dict[str, Any]) -> None:
            current = list(getattr(Transport, attr))
            for algo in wanted:
                if algo not in current and algo in implemented:
                    current.append(algo)
                    added.append(algo)
            setattr(Transport, attr, tuple(current))

        extend("_preferred_kex", LEGACY_KEX, Transport._kex_info)
        extend("_preferred_ciphers", LEGACY_CIPHERS, Transport._cipher_info)
        extend("_preferred_keys", LEGACY_KEYS, Transport._key_info)
        _LEGACY.enabled = True
    if added:
        log.info("legacy SSH algorithms enabled: %s", ", ".join(added))
    known = {**Transport._kex_info, **Transport._cipher_info, **Transport._key_info}
    missing = [a for a in LEGACY_KEYS + LEGACY_KEX + LEGACY_CIPHERS if a not in known]
    if missing:
        log.warning(
            "this paramiko build does not implement %s - very old ERS gear may still "
            "refuse to connect (install 'paramiko>=3.4,<4')",
            ", ".join(missing),
        )
    return added


def quick_auth_check(host: str, creds: Credentials, ssh: SshSettings) -> str | None:
    """One fast SSH authentication against one device, before a real run.

    Wrong credentials against a whole inventory cost `workers x read_timeout` of
    waiting and, worse, risk a lockout on every box at once. This opens a single
    SSH session, authenticates and closes - no channel, no command.

    Returns `None` when the login worked, `"auth"` when the device refused the
    credentials, or a short reason for any other failure (unreachable,
    algorithm mismatch), which is *not* proof the credentials are wrong.

    It negotiates exactly as the real run does - legacy algorithms appended, any
    pinned-out ones excluded. Without that it fails on precisely the old
    ERS/BOSS gear those settings exist for, and every run against that estate
    would open with a needless "continue anyway?".
    """
    try:
        import paramiko
    except ImportError as exc:  # the extra is not installed
        raise ImportError(
            f"a pre-flight authentication check needs paramiko ({exc}). "
            f"Install it with: pip install 'fabric-weft[session]'"
        ) from exc

    if ssh.legacy_algorithms:
        enable_legacy_ssh_algorithms()
    params: dict[str, Any] = {}
    if ssh.disabled_algorithms:
        params["disabled_algorithms"] = ssh.disabled_algorithms

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect(
            host,
            username=creds.username,
            password=creds.password,
            timeout=ssh.conn_timeout,
            banner_timeout=max(15, ssh.conn_timeout),
            auth_timeout=max(15, ssh.conn_timeout),
            allow_agent=False,
            look_for_keys=False,
            **params,
        )
    except paramiko.AuthenticationException:
        return "auth"
    except Exception as exc:  # broad on purpose: reachability, algorithms, ...
        first = str(exc).splitlines()[0] if str(exc) else ""
        return f"{exc.__class__.__name__}: {first}"
    else:
        return None
    finally:
        with contextlib.suppress(Exception):
            client.close()
