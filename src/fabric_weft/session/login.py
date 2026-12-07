"""Login rituals: the BOSS `Enter Ctrl-Y to begin` gate, and a serial console.

Neither is a protocol problem. Both are a device that will not show a CLI prompt
until something is typed at it, and both produce the same misleading symptom -
`ReadTimeout: Pattern not detected: '(?:\\#|>)'` - which reads like a cipher
mismatch and is not one.
"""

from __future__ import annotations

import importlib
import logging
import re
import time
from typing import Any

from fabric_weft.session.errors import ConnectionFailed
from fabric_weft.session.settings import Credentials

log = logging.getLogger(__name__)

CTRL_Y = "\x19"
CTRL_C = "\x03"

# Everything a gated login can show: a username or password prompt, the Ctrl-Y
# gate, a "press ENTER", a menu UI, or the prompt itself.
_GATE = r"(?:sername|ssword|[Cc]trl[-\s]?[Yy]|Press [Ee][Nn][Tt][Ee][Rr]|Menu)"
_CONSOLE_PROMPT = r"[>#]\s*$"

_LOGIN_NUDGES = 6
_PROMPT_TRIES = 3
_CONSOLE_NUDGES = 10


def _patient_login_handler(self: Any, delay_factor: float = 1.0) -> None:
    """netmiko's `special_login_handler`, replaced for ERS/BOSS.

    BOSS gates the CLI behind `Enter Ctrl-Y to begin`, and many boxes stay
    completely SILENT after SSH authentication until they receive a keystroke.
    netmiko's stock handler *reads before sending anything*, so against a silent
    box it times out and the session never really enters the OS.

    So: write a RETURN first to wake the box, then answer whatever appears. A
    read that *throws* is treated as "still silent" and answered with another
    Ctrl-Y nudge. It never hard-fails - `session_preparation` retries prompt
    detection and produces the friendlier error.
    """
    # getattr with defaults: a netmiko layout change that drops either attribute
    # must degrade (these defaults match today's values), not break every connect
    prompt = getattr(self, "prompt_pattern", r"(?m:[>#]\s*$)")
    enter = getattr(self, "RETURN", "\r")
    pattern = rf"(?:{_GATE}|{prompt})"
    self.write_channel(enter)
    for _ in range(_LOGIN_NUDGES):
        try:
            chunk = self.read_until_pattern(pattern=pattern, read_timeout=6.0)
        except Exception:  # broad on purpose: silent so far, so nudge with Ctrl-Y
            self.write_channel(CTRL_Y)
            time.sleep(0.3 * delay_factor)
            self.write_channel(enter)
            continue
        if re.search(prompt, chunk):
            return
        if re.search(r"[Cc]trl[-\s]?[Yy]", chunk):
            self.write_channel(CTRL_Y)
            time.sleep(0.3 * delay_factor)
            self.write_channel(enter)
        elif re.search(r"Press [Ee][Nn][Tt][Ee][Rr]", chunk):
            self.write_channel(enter)
        elif "Menu" in chunk:
            # a unit configured with `cmd-interface menu`: Ctrl-C leaves the menu
            # if it can. Navigating a menu UI is a deliberate non-goal - such a
            # box is reported unreachable, and fixed on the device.
            self.write_channel(CTRL_C)
        elif "sername" in chunk:
            self.write_channel((self.username or "") + enter)
        elif "ssword" in chunk:
            self.write_channel((self.password or "") + enter)
        else:
            self.write_channel(enter)


def _patient_session_preparation(self: Any) -> None:
    """netmiko's `session_preparation`, with patient prompt detection.

    A slow ERS CPU misses the first prompt read. Clear the buffer, re-nudge
    Ctrl-Y and try again before giving up; only then set terminal width and
    disable paging. The last exception is re-raised so the connect error says
    what actually happened.
    """
    last_exc: Exception | None = None
    for attempt in range(_PROMPT_TRIES):
        try:
            self.set_base_prompt()
            last_exc = None
            break
        except Exception as exc:  # broad on purpose: ReadTimeout, ValueError
            last_exc = exc
            try:
                self.clear_buffer()
                self.write_channel(CTRL_Y)
                time.sleep(0.3)
                self.write_channel(getattr(self, "RETURN", "\r"))
                time.sleep(0.5 + attempt * 0.5)
                self.clear_buffer()
            except Exception:  # broad on purpose: best-effort re-nudge
                pass
    if last_exc is not None:
        raise last_exc
    self.set_terminal_width()
    self.disable_paging()


def patient_ers_class() -> type | None:
    """netmiko's `ExtremeErsSSH` with a robust `Enter Ctrl-Y to begin` login.

    ERS-only; the VOSS path is untouched. Returns `None` if this netmiko build
    cannot be subclassed, so a netmiko release that moves this internal class
    costs the patient login and not the whole tool - `SshRunner` then uses the
    stock class.

    Built with `type()` because the base class is only known at run time, and
    looked up here rather than imported at module top for the same reason.
    """
    try:
        stock = importlib.import_module("netmiko.extreme.extreme_ers_ssh").ExtremeErsSSH
    except (ImportError, AttributeError):
        return None
    return type(
        "PatientExtremeErs",
        (stock,),
        {
            "special_login_handler": _patient_login_handler,
            "session_preparation": _patient_session_preparation,
        },
    )


def drive_console_login(conn: Any, creds: Credentials, where: str) -> None:
    """Answer a switch's own console login, seen through a terminal server.

    A serial console shows whatever the switch is at: its login prompt, the BOSS
    Ctrl-Y gate, or a stale session's CLI prompt. Answer each until a prompt is
    reached. `where` names the console server and line in the failure, so a
    wrong line number reads as exactly that.
    """
    # 'ogin' as well as the usual gates: a console shows 'sw-old login:'
    pattern = rf"(?:ogin|{_GATE}|{_CONSOLE_PROMPT})"
    conn.write_channel("\r\n")  # wake the line; consoles are silent
    for _ in range(_CONSOLE_NUDGES):
        try:
            chunk = conn.read_until_pattern(pattern=pattern, read_timeout=8.0)
        except Exception:  # broad on purpose: still silent, so nudge again
            conn.write_channel(CTRL_Y)
            time.sleep(0.3)
            conn.write_channel("\r\n")
            continue
        # a chunk ENDING in a prompt is the goal, whatever banner text ('Last
        # login: ...') came along with it - so check that first
        if re.search(_CONSOLE_PROMPT, chunk):
            return
        if re.search(r"[Cc]trl[-\s]?[Yy]", chunk):
            conn.write_channel(CTRL_Y)
            time.sleep(0.3)
            conn.write_channel("\r\n")
        elif re.search(r"sername|ogin", chunk):
            conn.write_channel(creds.username + "\n")
        elif "ssword" in chunk:
            conn.write_channel(creds.password + "\n")
        elif "Menu" in chunk:
            conn.write_channel(CTRL_C)
        else:
            conn.write_channel("\r\n")
    raise ConnectionFailed(
        f"{where} but never reached a switch CLI prompt - is the line number right "
        f"and the switch console alive?"
    )
