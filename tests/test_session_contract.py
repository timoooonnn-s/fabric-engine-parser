"""The behavioural contract of the session layer.

Ported from switch-migrator's `tests/test_connection.py`, which was the
executable specification of this layer before it moved here. Every test below
pins a behaviour that exists because of a real failure in this estate; the
comments say which. Changing one of these is changing a promise, not a detail.

`SshRunner` is driven with `object.__new__(SshRunner)` plus a fake connection,
so the runner is never constructed and `__init__`'s connect is never reached. No
device, no network, no SSH stack needed for most of the file.
"""

from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any

import pytest

from fabric_weft.session import errors, login
from fabric_weft.session.commands import check_overrides
from fabric_weft.session.errors import (
    CommandError,
    DeviceRejected,
    NotReadOnly,
    TransportFailed,
    looks_like_error,
)
from fabric_weft.session.platforms import Platform, profile_for
from fabric_weft.session.replay import DryRunRunner
from fabric_weft.session.settings import ConsoleServerSettings, Credentials, SshSettings

netmiko = pytest.importorskip("netmiko", reason="the session extra is not installed")

from fabric_weft.session.ssh import SshRunner  # noqa: E402

BANNER = (
    "*" * 84 + "\n"
    "                Command Execution Time: Thu Jul 16 13:42:31 2026 CEST\n" + "*" * 84 + "\n"
)

PAGING_SPELLINGS = profile_for(Platform.VOSS).paging_disable
PROMPT_MISSES = 2  # tries that miss the prompt before one finds it
FAILURES_TO_TRIP = 2  # transport failures before the session is abandoned

# The ERS login handler subclasses a netmiko class, so it only exists when
# netmiko does. A skip here means a broken environment, not a broken library.
_ERS_CLASS = login.patient_ers_class()
needs_ers_class = pytest.mark.skipif(
    _ERS_CLASS is None, reason="netmiko layout changed - the patient ERS class could not be built"
)


# --------------------------------------------------------------------------- #
# Error detection
# --------------------------------------------------------------------------- #


def test_looks_like_error_plain() -> None:
    assert looks_like_error("                     ^\n% Invalid input detected at '^' marker.")


def test_looks_like_error_behind_banner() -> None:
    # the banner is longer than the cheap 200-char head scan - the error line
    # after it must still be detected
    assert looks_like_error(BANNER + "% Invalid input detected at '^' marker.")


def test_looks_like_error_negative() -> None:
    assert not looks_like_error(BANNER + "PORT NUM   ADMINSTATUS\n1/1   up   up")
    # a '%' inside ordinary table data must not trip the detector
    assert not looks_like_error("utilization: 42 %\nsome other line")


# --------------------------------------------------------------------------- #
# A runner with no device behind it
# --------------------------------------------------------------------------- #


class _FakeConn:
    def __init__(
        self,
        exc: Exception | None,
        response: str = "ok output",
        responses: list[str] | None = None,
        prompt: str = "sw:1#",
        enable_exc: Exception | None = None,
    ) -> None:
        self.exc = exc
        self.response = response
        self.responses = responses
        self.prompt = prompt
        self.enable_exc = enable_exc
        self.calls = 0
        self.enable_calls = 0
        self.channel_writes: list[str] = []

    def send_command(self, command: str, read_timeout: float | None = None) -> str:
        self.calls += 1
        if self.exc:
            raise self.exc
        if self.responses is not None:
            return self.responses[min(self.calls - 1, len(self.responses) - 1)]
        return self.response

    def find_prompt(self) -> str:
        return self.prompt

    def enable(self, cmd: str = "enable") -> None:
        self.enable_calls += 1
        if self.enable_exc:
            raise self.enable_exc
        self.prompt = self.prompt.rstrip(">#") + "#"

    def write_channel(self, data: str) -> None:
        self.channel_writes.append(data)

    def clear_buffer(self) -> None:
        pass


def _make_runner(conn: _FakeConn) -> SshRunner:
    runner = object.__new__(SshRunner)
    runner.name = "test"
    runner.host = "test"
    runner.platform = Platform.VOSS
    runner.profile = profile_for(Platform.VOSS)
    runner.ssh = SshSettings()
    runner.raw_dir = None
    runner.setup_warnings = []
    runner.command_log = []
    runner.on_command = None
    runner._transport_failures = 0
    runner._dead = False
    runner._conn = conn
    return runner


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    # the retry and recovery backoffs are real seconds on a device and pure
    # waiting in a test
    monkeypatch.setattr("fabric_weft.session.ssh.time.sleep", lambda *_: None)
    monkeypatch.setattr("fabric_weft.session.login.time.sleep", lambda *_: None)


# --------------------------------------------------------------------------- #
# Phase 2: privilege
# --------------------------------------------------------------------------- #


def test_already_privileged_prompt_skips_enable() -> None:
    conn = _FakeConn(None, prompt="gx-11-s72-p1:1#")
    runner = _make_runner(conn)
    runner._ensure_privileged()
    assert conn.enable_calls == 0
    assert runner.setup_warnings == []


def test_unprivileged_prompt_triggers_enable() -> None:
    # an SSH login lands in user EXEC ('>'), where show interfaces / show lldp do
    # not exist; the runner must send 'enable' exactly like an operator's 'ena'
    conn = _FakeConn(None, prompt="gx-11-s72-p1:1>")
    runner = _make_runner(conn)
    runner._ensure_privileged()
    assert conn.enable_calls == 1
    assert conn.prompt.endswith("#")
    assert runner.setup_warnings == []


def test_enable_failure_is_a_visible_warning() -> None:
    conn = _FakeConn(
        None, prompt="gx-11-s72-p1:1>", enable_exc=ValueError("Failed to enter enable mode.")
    )
    runner = _make_runner(conn)
    runner._ensure_privileged()
    assert len(runner.setup_warnings) == 1
    assert "privileged EXEC" in runner.setup_warnings[0]
    assert "access level" in runner.setup_warnings[0]


def test_a_platform_without_a_privileged_mode_sends_nothing() -> None:
    """Junos operational mode already reads everything. Sending 'enable' there
    would land at the prompt as an error, and 'VOSS or everything else' is the
    shape that silently gave a third platform another platform's behaviour."""
    conn = _FakeConn(None, prompt="admin@srx>")
    runner = _make_runner(conn)
    runner.platform = Platform.JUNOS
    runner.profile = profile_for(Platform.JUNOS)
    runner._ensure_privileged()
    assert conn.enable_calls == 0
    assert runner.setup_warnings == []


# --------------------------------------------------------------------------- #
# Phase 3: paging
# --------------------------------------------------------------------------- #


def test_paging_disable_verified_ok() -> None:
    conn = _FakeConn(None, response="")
    runner = _make_runner(conn)
    runner._ensure_paging_disabled()
    assert runner.setup_warnings == []
    assert conn.calls == 1


def test_paging_disable_falls_back_to_abbreviated_form() -> None:
    # the full 'terminal more disable' rejected, the field-verified
    # 'term more dis' accepted
    conn = _FakeConn(None, responses=["% Invalid input detected at '^' marker.", ""])
    runner = _make_runner(conn)
    runner._ensure_paging_disabled()
    assert runner.setup_warnings == []
    assert conn.calls == len(PAGING_SPELLINGS)


def test_paging_disable_rejection_is_surfaced() -> None:
    conn = _FakeConn(None, response="% Invalid input detected at '^' marker.")
    runner = _make_runner(conn)
    runner._ensure_paging_disabled()
    assert len(runner.setup_warnings) == 1
    assert "terminal more disable" in runner.setup_warnings[0]
    assert "may stall" in runner.setup_warnings[0]


def test_paging_disable_exception_still_tries_the_fallback_spelling() -> None:
    # a ReadTimeout on 'terminal more disable' must not skip 'term more dis', or
    # one slow read leaves the pager alive for the whole session
    class _FlakyConn(_FakeConn):
        def send_command(self, command: str, read_timeout: float | None = None) -> str:
            self.calls += 1
            if self.calls == 1:
                raise TimeoutError("Pattern not detected")
            return ""

    conn = _FlakyConn(None)
    runner = _make_runner(conn)
    runner._ensure_paging_disabled()
    assert conn.calls == len(PAGING_SPELLINGS)  # the fallback WAS sent
    assert runner.setup_warnings == []  # and it was accepted


def test_paging_disable_all_spellings_failing_is_one_warning() -> None:
    conn = _FakeConn(TimeoutError("Pattern not detected"))
    runner = _make_runner(conn)
    runner._ensure_paging_disabled()
    assert conn.calls == len(PAGING_SPELLINGS)
    assert len(runner.setup_warnings) == 1
    assert "may stall" in runner.setup_warnings[0]


# --------------------------------------------------------------------------- #
# Phase 4: resilience
# --------------------------------------------------------------------------- #


def test_stuck_pager_is_quit_after_transport_failure() -> None:
    conn = _FakeConn(TimeoutError("Pattern not detected"))
    runner = _make_runner(conn)
    runner.ssh = SshSettings(command_retries=0)
    with pytest.raises(CommandError):
        runner.run("show interfaces gigabitEthernet state")
    # recovery: 'q' sent to kill a possible --More-- pager
    assert conn.channel_writes == ["q\n"]


def test_a_timeout_sends_q_only_while_a_pager_can_be_stuck() -> None:
    """With paging verified off, a timeout is a slow command: a `q` would land at
    the prompt as a command of its own - an error on 9.4, and not harmless on
    every release. Only when paging could not be turned off is it sent."""
    conn = _FakeConn(None, response="")
    runner = _make_runner(conn)
    runner._ensure_paging_disabled()
    runner._recover_channel()
    assert "q\n" not in conn.channel_writes

    stuck = _FakeConn(None, response="% Invalid input detected at '^' marker.")
    runner = _make_runner(stuck)
    runner._ensure_paging_disabled()
    runner._recover_channel()
    assert "q\n" in stuck.channel_writes


def test_circuit_breaker_abandons_dead_session() -> None:
    conn = _FakeConn(OSError("socket closed"))
    runner = _make_runner(conn)
    runner.ssh = SshSettings(command_retries=0)
    for _ in range(FAILURES_TO_TRIP):
        with pytest.raises(CommandError):
            runner.run("show mlt")
    assert runner._dead
    # further commands are skipped instantly, without touching the transport
    with pytest.raises(CommandError) as excinfo:
        runner.run("show vlan")
    assert "abandoned" in excinfo.value.output
    assert conn.calls == FAILURES_TO_TRIP


def test_circuit_breaker_resets_on_success() -> None:
    conn = _FakeConn(OSError("hiccup"))
    runner = _make_runner(conn)
    runner.ssh = SshSettings(command_retries=0)
    with pytest.raises(CommandError):
        runner.run("show mlt")
    conn.exc = None
    assert runner.run("show vlan") == "ok output"
    assert runner._transport_failures == 0
    assert not runner._dead


def test_a_rejection_and_a_lost_read_are_different_exceptions() -> None:
    """migration-check records REJECTED separately from FAILED, because a box
    that refused a command and a box that stopped answering are different facts
    about a network. Both stay catchable as CommandError."""
    rejected = _make_runner(_FakeConn(None, response="% Invalid input detected at '^' marker."))
    with pytest.raises(DeviceRejected):
        rejected.run("show virtual-ist")

    lost = _make_runner(_FakeConn(OSError("socket closed")))
    lost.ssh = SshSettings(command_retries=0)
    with pytest.raises(TransportFailed):
        lost.run("show mlt")

    assert issubclass(DeviceRejected, CommandError)
    assert issubclass(TransportFailed, CommandError)


def test_command_pause_paces_a_sweep(monkeypatch: pytest.MonkeyPatch) -> None:
    """A discovery run under a named human account is a burst of commands with
    that person's name on it in TACACS and the SIEM. A tool must be able to
    spread it out without writing its own sleep around the runner."""
    waits: list[float] = []
    monkeypatch.setattr("fabric_weft.session.ssh.time.sleep", waits.append)
    runner = _make_runner(_FakeConn(None))
    runner.ssh = SshSettings(command_pause=1.5)
    runner.run("show mlt")
    runner.run("show vlan")
    assert waits == [1.5, 1.5]  # the first command is paced too, not just later ones


# --------------------------------------------------------------------------- #
# Failure messages
# --------------------------------------------------------------------------- #


def test_fail_keeps_banner_out_of_report_but_logs_it(caplog: pytest.LogCaptureFixture) -> None:
    # the noisy login banner must NOT appear in the error a report shows; it goes
    # to the log instead, with a short prompt/Ctrl-Y hint on the error
    runner = _make_runner(_FakeConn(None))
    runner._session_log = io.BytesIO(b"\n=== MOTD ===\nWelcome\nEnter Ctrl-Y to begin\n")
    with caplog.at_level("WARNING"):
        err = runner._fail(
            TimeoutError(
                "Pattern not detected: (?:\\#|>)\n\nThings you might try...\n1. ...\n2. ..."
            )
        )
    msg = str(err)
    assert "MOTD" not in msg
    assert "Welcome" not in msg
    assert "Things you might try" not in msg  # the netmiko blob is trimmed
    assert "Ctrl-Y" in msg  # a concise, actionable hint
    assert "MOTD" in caplog.text  # the banner IS in the log


def test_fail_no_hint_and_no_banner_when_device_silent() -> None:
    # a true kex/cipher rejection produces no channel bytes, so no prompt hint
    runner = _make_runner(_FakeConn(None))
    runner._session_log = io.BytesIO(b"")
    err = runner._fail(Exception("Incompatible ssh peer (no acceptable kex)"))
    assert "Ctrl-Y" not in str(err)
    assert "Incompatible ssh peer" in str(err)


def test_clean_reason_takes_only_the_first_line() -> None:
    assert SshRunner._clean_reason(ValueError("boom\nsecond line\nthird")) == "ValueError: boom"


# --------------------------------------------------------------------------- #
# Legacy SSH algorithms
# --------------------------------------------------------------------------- #


@pytest.fixture
def legacy_reset(monkeypatch: pytest.MonkeyPatch) -> Any:
    from fabric_weft.session import legacy

    monkeypatch.setattr(legacy._LEGACY, "enabled", False)
    return legacy


def test_enable_legacy_ssh_algorithms(legacy_reset: Any) -> None:
    from paramiko.transport import Transport

    legacy_reset.enable_legacy_ssh_algorithms()
    # everything this paramiko build implements must now be negotiable
    for algo in legacy_reset.LEGACY_KEX:
        if algo in Transport._kex_info:
            assert algo in Transport._preferred_kex
    for algo in legacy_reset.LEGACY_CIPHERS:
        if algo in Transport._cipher_info:
            assert algo in Transport._preferred_ciphers
    for algo in legacy_reset.LEGACY_KEYS:
        if algo in Transport._key_info:
            assert algo in Transport._preferred_keys


def test_legacy_algorithms_appended_not_prepended(legacy_reset: Any) -> None:
    """Prepending would downgrade every healthy VOSS and DvR session in the
    estate to SHA-1 and CBC. Modern algorithms must keep priority."""
    from paramiko.transport import Transport

    legacy_reset.enable_legacy_ssh_algorithms()
    assert Transport._preferred_kex[0] not in legacy_reset.LEGACY_KEX
    assert Transport._preferred_ciphers[0] not in legacy_reset.LEGACY_CIPHERS
    assert Transport._preferred_keys[0] not in legacy_reset.LEGACY_KEYS


def test_enable_legacy_is_idempotent(legacy_reset: Any) -> None:
    # it mutates a process-wide paramiko class while runners are built from a
    # thread pool, so it must only ever happen once
    from paramiko.transport import Transport

    legacy_reset.enable_legacy_ssh_algorithms()
    kex_after_first = Transport._preferred_kex
    assert legacy_reset.enable_legacy_ssh_algorithms() == []
    assert Transport._preferred_kex == kex_after_first
    assert len(Transport._preferred_kex) == len(set(Transport._preferred_kex))


def test_paramiko_pin_still_excludes_the_release_that_dropped_ssh_dss() -> None:
    """paramiko 4.x removed ssh-dss, which old ERS/BOSS boxes still present as
    their only host key.

    Asserted against the declared requirement rather than whatever happens to be
    importable, so the guard against an accidental bump holds in every
    environment - including one where the suite runs outside the venv.
    """
    text = (Path(__file__).parent.parent / "pyproject.toml").read_text()
    specs = re.findall(r"paramiko\s*([><=!~][^\"\n]*)", text)
    assert specs, "paramiko requirement missing from pyproject.toml"
    assert all("<4" in spec for spec in specs), f"no longer excludes paramiko 4.x: {specs}"


def test_quick_auth_check_enables_the_legacy_algorithms(
    monkeypatch: pytest.MonkeyPatch, legacy_reset: Any
) -> None:
    """The pre-flight must negotiate like the real run. Without this it fails on
    exactly the old ERS/BOSS gear the legacy settings exist for, and every run
    against that estate opens with a needless 'continue anyway?'."""
    import paramiko

    calls: dict[str, Any] = {"legacy": 0, "params": None}
    monkeypatch.setattr(
        legacy_reset,
        "enable_legacy_ssh_algorithms",
        lambda: calls.__setitem__("legacy", calls["legacy"] + 1),
    )

    class _Client:
        def set_missing_host_key_policy(self, _policy: Any) -> None:
            pass

        def connect(self, _host: str, **kw: Any) -> None:
            calls["params"] = kw

        def close(self) -> None:
            pass

    monkeypatch.setattr(paramiko, "SSHClient", _Client)
    settings = SshSettings(
        legacy_algorithms=True, disabled_algorithms={"pubkeys": ["rsa-sha2-256"]}
    )
    assert legacy_reset.quick_auth_check("host", Credentials("u", "p"), settings) is None
    assert calls["legacy"] == 1
    assert calls["params"]["disabled_algorithms"] == {"pubkeys": ["rsa-sha2-256"]}


def test_quick_auth_check_leaves_the_algorithms_alone_when_disabled(
    monkeypatch: pytest.MonkeyPatch, legacy_reset: Any
) -> None:
    import paramiko

    calls = {"legacy": 0}
    monkeypatch.setattr(
        legacy_reset,
        "enable_legacy_ssh_algorithms",
        lambda: calls.__setitem__("legacy", calls["legacy"] + 1),
    )

    class _Client:
        def set_missing_host_key_policy(self, _policy: Any) -> None:
            pass

        def connect(self, _host: str, **kw: Any) -> None:
            assert "disabled_algorithms" not in kw

        def close(self) -> None:
            pass

    monkeypatch.setattr(paramiko, "SSHClient", _Client)
    legacy_reset.quick_auth_check(
        "host", Credentials("u", "p"), SshSettings(legacy_algorithms=False)
    )
    assert calls["legacy"] == 0


# --------------------------------------------------------------------------- #
# The ERS / BOSS login ritual
# --------------------------------------------------------------------------- #


@needs_ers_class
def test_patient_ers_special_login_presses_ctrl_y() -> None:
    cls = login.patient_ers_class()
    assert cls is not None
    inst: Any = object.__new__(cls)
    inst.prompt_pattern = r"(?m:[>#]\s*$)"
    inst.RETURN = "\n"
    inst.username, inst.password = "admin", "secret"
    writes: list[str] = []
    inst.write_channel = writes.append
    # the device: silent, then the Ctrl-Y banner, then finally a prompt
    reads = iter([TimeoutError("silent"), "\nEnter Ctrl-Y to begin\n", "switch-01#"])

    def fake_read(pattern: str = "", read_timeout: float = 0.0) -> str:
        nxt = next(reads)
        if isinstance(nxt, Exception):
            raise nxt
        return str(nxt)

    inst.read_until_pattern = fake_read
    inst.special_login_handler()  # must return, not hang and not raise
    assert login.CTRL_Y in writes


@needs_ers_class
def test_patient_ers_class_retries_then_succeeds() -> None:
    cls = login.patient_ers_class()
    assert cls is not None
    inst: Any = object.__new__(cls)
    calls = {"n": 0}

    def flaky_set_base_prompt() -> None:
        calls["n"] += 1
        if calls["n"] <= PROMPT_MISSES:
            raise TimeoutError("Pattern not detected: (?:\\#|>)")

    inst.set_base_prompt = flaky_set_base_prompt
    inst.set_terminal_width = lambda: None
    inst.disable_paging = lambda: None
    inst.clear_buffer = lambda: ""
    inst.write_channel = lambda _d: None
    inst.RETURN = "\n"
    inst.session_preparation()  # must not raise
    assert calls["n"] == PROMPT_MISSES + 1


@needs_ers_class
def test_patient_ers_class_gives_up_and_reraises() -> None:
    cls = login.patient_ers_class()
    assert cls is not None
    inst: Any = object.__new__(cls)

    def always_fail() -> None:
        raise TimeoutError("Pattern not detected: (?:\\#|>)")

    inst.set_base_prompt = always_fail
    inst.clear_buffer = lambda: ""
    inst.write_channel = lambda _d: None
    inst.RETURN = "\n"
    with pytest.raises(TimeoutError):
        inst.session_preparation()


# --------------------------------------------------------------------------- #
# Command overrides, at the choke point
# --------------------------------------------------------------------------- #


def test_command_overrides_apply_at_the_runner_choke_point() -> None:
    runner = _make_runner(_FakeConn(None))
    runner.command_overrides = {"show mlt": "show mlt all"}
    runner.run("show mlt")
    assert runner.command_log[-1].command == "show mlt all"
    # an unmapped command passes through untouched
    runner.run("show vlan")
    assert runner.command_log[-1].command == "show vlan"


def test_dry_run_runner_publishes_the_overridden_spelling() -> None:
    runner = DryRunRunner("sw", Platform.VOSS, command_overrides={"show mlt": "show mlt all"})
    runner.run("show mlt")
    assert "show mlt all" in runner.commands
    assert "show mlt" not in runner.commands


def test_an_override_is_checked_when_it_is_loaded() -> None:
    assert check_overrides({"show mlt": "show mlt all"}) == {"show mlt": "show mlt all"}
    with pytest.raises(NotReadOnly):
        check_overrides({"show mlt": "configure terminal"})


def test_session_setup_cannot_be_remapped() -> None:
    """An override of 'enable' whose replacement happened to be a valid read
    would have left the session unprivileged for the whole run, quietly."""
    with pytest.raises(NotReadOnly, match="session-setup"):
        check_overrides({"enable": "show sys-info"})
    with pytest.raises(NotReadOnly, match="session-setup"):
        check_overrides({"terminal more disable": "show sys-info"})


# --------------------------------------------------------------------------- #
# Raw capture
# --------------------------------------------------------------------------- #


def _raw_runner(tmp_path: Path, raw_skip: tuple[str, ...] = ()) -> SshRunner:
    runner = _make_runner(_FakeConn(None, response="ok"))
    runner.raw_dir = tmp_path / "raw"
    runner.raw_skip = raw_skip
    return runner


def test_raw_capture_writes_command_output(tmp_path: Path) -> None:
    _raw_runner(tmp_path).run("show mlt")
    assert (tmp_path / "raw" / "show_mlt.txt").is_file()


def test_raw_capture_skips_what_the_run_is_going_to_discard(tmp_path: Path) -> None:
    """A run that reads the running-config for one field and then drops the text
    would otherwise keep on disk exactly the RADIUS keys and SNMP users that
    discarding it was meant to avoid."""
    runner = _raw_runner(tmp_path, raw_skip=("show running-config",))
    runner.run("show running-config")
    runner.run("show mlt")
    assert sorted(p.name for p in (tmp_path / "raw").glob("*")) == ["show_mlt.txt"]


def test_raw_skip_survives_a_command_override(tmp_path: Path) -> None:
    """An override renames the command before it is sent. Matching only the
    mapped spelling let an override for 'show running-config' walk the config -
    RADIUS keys and all - straight into the capture."""
    runner = _raw_runner(tmp_path, raw_skip=("show running-config",))
    runner.command_overrides = {"show running-config": "show running-config verbose"}
    runner.run("show running-config")
    runner.run("show mlt")
    assert sorted(p.name for p in (tmp_path / "raw").glob("*")) == ["show_mlt.txt"]


# --------------------------------------------------------------------------- #
# Console server
# --------------------------------------------------------------------------- #


def test_console_server_resolution_is_template_driven() -> None:
    cs = ConsoleServerSettings(host="tsserver", username_template="{username}:70{port}")
    assert cs.resolve("admin", "15") == ("admin:7015", 22)
    cs = ConsoleServerSettings(host="tsserver", tcp_port_template="30{port}")
    assert cs.resolve("admin", "15") == ("admin", 3015)


def test_a_mistyped_console_template_is_a_configuration_error() -> None:
    """`resolve()` formats with no guard, so a mistyped field raised an uncaught
    KeyError per device - and a tool that isolates per-device errors then
    reported every switch unreachable, naming neither the template nor the
    typo."""
    with pytest.raises(ValueError, match="templates do not render"):
        ConsoleServerSettings(host="ts", username_template="{user}:70{port}").check_templates()


class _FakeConsoleChannel:
    """A switch console seen through a terminal server: silent first, then a
    login gate, then a password prompt, then the CLI prompt."""

    def __init__(self, reads: list[Any]) -> None:
        self.reads = iter(reads)
        self.writes: list[str] = []

    def write_channel(self, data: str) -> None:
        self.writes.append(data)

    def read_until_pattern(self, pattern: str = "", read_timeout: float = 0.0) -> str:
        nxt = next(self.reads)
        if isinstance(nxt, Exception):
            raise nxt
        return str(nxt)


def test_drive_console_login_answers_the_switch_login() -> None:
    runner = _make_runner(_FakeConn(None))
    runner.console = "03"
    runner.console_server = ConsoleServerSettings(host="tsserver")
    chan = _FakeConsoleChannel(
        [TimeoutError("silent line"), "\nsw-old login:", "Password:", "sw-old:1#"]
    )
    runner._drive_console_login(chan, Credentials("admin", "secret"))
    assert "admin\n" in chan.writes
    assert "secret\n" in chan.writes


def test_drive_console_login_gives_up_with_a_named_error() -> None:
    runner = _make_runner(_FakeConn(None))
    runner.console = "03"
    runner.console_server = ConsoleServerSettings(host="tsserver")
    chan = _FakeConsoleChannel([TimeoutError("dead line")] * 20)
    with pytest.raises(errors.ConnectionFailed) as excinfo:
        runner._drive_console_login(chan, Credentials("admin", "secret"))
    assert "tsserver" in str(excinfo.value)
    assert "line 03" in str(excinfo.value)
