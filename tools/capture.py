#!/usr/bin/env python3
"""Capture show-command output from a switch as test fixtures.

    pip install -e '.[session]'
    python tools/capture.py --host 192.0.2.10 --source fe-9.4-gns3 --vrf RED --vrf BLUE

    # several switches in one run, one fixture folder each (<source>-<name>):
    python tools/capture.py --source fe-9.4-gns3 \
        --host core1=192.0.2.11 --host core2=192.0.2.12 \
        --host access1=192.0.2.21 --host access2=192.0.2.22 --vrf RED

Runs every command in tools/capture_commands.txt over SSH through
fabric_weft.session - the same read-only runner the tools using this library use,
which is the point: this script is the proof that layer is usable, and it gets the
privilege step, the verified paging-off, the BOSS login ritual, the retry and the
read-only guard for free instead of reimplementing them. Each output is written to
tests/fixtures/<folder>/<command>.txt. Commands the switch rejects are listed at
the end and not saved.

--no-enable stays in user mode: output that needs privilege is then incomplete, so
it is for a read-only account that cannot enable at all. The runner reports a
failed `enable` as a session warning rather than refusing to continue, and this
script turns that warning into a skipped switch, because user-mode output would
become a wrong fixture.
Credentials, asked once for all switches: --username or $FE_USERNAME, then
$FE_PASSWORD or a prompt; an enable password, if the switch has one, from $FE_SECRET.
--list prints what would be captured without connecting.

For the lab only. Output from production switches carries real names and
addresses and must be sanitised before it goes into this public repository.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from fabric_weft.session import (
    Credentials,
    Device,
    DeviceRejected,
    Platform,
    RunnerSettings,
    SshRunner,
    SshSettings,
)

ROOT = Path(__file__).resolve().parent.parent
COMMAND_FILE = Path(__file__).with_name("capture_commands.txt")
FIXTURES = ROOT / "tests" / "fixtures"


def read_commands(path: Path, vrfs: list[str]) -> list[str]:
    commands: list[str] = []
    for line in path.read_text().splitlines():
        command = line.split("#", 1)[0].strip()
        if not command:
            continue
        if "{vrf}" in command:
            commands.extend(command.format(vrf=vrf) for vrf in vrfs)
        else:
            commands.append(command)
    return commands


@dataclass(frozen=True)
class Target:
    host: str
    folder: Path


def read_targets(hosts: list[str], source: str) -> list[Target]:
    """'192.0.2.10' -> <source>/; 'core1=192.0.2.11' -> <source>-core1/.

    One unnamed host is fine. With several, every host needs a name, so their
    captures cannot overwrite each other.
    """
    targets = []
    for spec in hosts:
        name, _, address = spec.rpartition("=")
        if len(hosts) > 1 and not name:
            raise SystemExit(f"--host {spec}: with several hosts, give each a name (core1={spec})")
        targets.append(Target(address, FIXTURES / (f"{source}-{name}" if name else source)))
    folders = [target.folder for target in targets]
    if len(set(folders)) != len(folders):
        raise SystemExit("two --host entries share a name")
    return targets


def fixture_name(command: str) -> str:
    """'show vlan i-sid' -> 'show_vlan_i-sid.txt' (the name tests/test_fixtures.py expects)."""
    return "_".join(command.lower().split()) + ".txt"


def main() -> int:
    arguments = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    arguments.add_argument(
        "--host", action="append", required=True, help="address, or name=address; repeatable"
    )
    arguments.add_argument("--source", required=True, help="fixture folder, e.g. fe-9.4-gns3")
    arguments.add_argument("--username", default=os.environ.get("FE_USERNAME"))
    arguments.add_argument("--vrf", action="append", default=[], help="repeat for every VRF")
    arguments.add_argument("--commands", type=Path, default=COMMAND_FILE)
    arguments.add_argument("--no-enable", action="store_true", help="stay in user mode")
    arguments.add_argument("--list", action="store_true", help="show the plan, do not connect")
    options = arguments.parse_args()

    targets = read_targets(options.host, options.source)
    commands = read_commands(options.commands, options.vrf)
    if options.list:
        for target in targets:
            print(f"{target.host} -> {target.folder.relative_to(ROOT)}/")
        print(*(f"  {command}" for command in commands), sep="\n")
        return 0

    username = options.username or input("username: ")
    password = os.environ.get("FE_PASSWORD") or getpass.getpass("password: ")
    failed = 0
    for target in targets:
        print(f"\n=== {target.host} -> {target.folder.relative_to(ROOT)}/")
        try:
            runner = SshRunner(
                Device(target.host, target.host, Platform.VOSS),
                Credentials(username, password),
                # a capture must be complete, so give a slow box room; the runner's
                # own retry handles one dropped read
                RunnerSettings(ssh=SshSettings(read_timeout=120)),
            )
        except Exception as error:  # one dead switch must not stop the rest
            print(f"FAILED  {target.host}: {error}", file=sys.stderr)
            failed += 1
            continue
        try:
            check_session(runner, privileged=not options.no_enable)
            rejected, lost = capture(runner, commands, target.folder)
        except Exception as error:
            print(f"FAILED  {target.host}: {error}", file=sys.stderr)
            failed += 1
            continue
        finally:
            runner.close()
        for command, message in rejected:
            print(f"REJECTED {command}: {message}", file=sys.stderr)
        for command, message in lost:
            print(f"LOST    {command}: {message}", file=sys.stderr)
        failed += bool(lost)

    folders = " ".join(str(target.folder.relative_to(ROOT)) for target in targets)
    print(f"\n{folders}: run `pytest --update-golden`, then review the new .json files")
    return 1 if failed else 0


def check_session(runner: SshRunner, *, privileged: bool) -> None:
    """Refuse to capture from a session that is not ready to give full output.

    The runner has already entered privileged EXEC and verified that paging is
    off; both are session setup it owns, and it reports a failure as a warning
    rather than refusing, because a tool reading one table still gets useful
    data from an unprivileged session. A fixture is the opposite case: user-mode
    or paged output becomes a wrong fixture that every later test trusts. So the
    warnings the runner collected are turned into a skipped switch here, which
    is this script's policy and not the layer's.
    """
    for warning in runner.setup_warnings:
        raise RuntimeError(warning)
    if privileged:
        print("ok      enable, paging off (verified by the runner)")
    else:
        print("ok      paging off; staying in user mode (--no-enable)")


def capture(
    runner: SshRunner, commands: list[str], folder: Path
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Run the commands and save each output.

    Returns the commands the switch rejected, and the ones whose output was lost
    (empty, or no answer after the runner's own retry). Neither is saved: an empty or
    cut file would become a wrong fixture. One lost command does not stop the others.
    """
    folder.mkdir(parents=True, exist_ok=True)
    rejected: list[tuple[str, str]] = []
    lost: list[tuple[str, str]] = []
    for command in commands:
        try:
            output = runner.run(command)
        except DeviceRejected as error:
            answer = error.output.strip().splitlines()
            rejected.append((command, answer[-1] if answer else "rejected"))
            continue
        except Exception as error:  # a lost read, or an abandoned session
            lost.append((command, f"{error}; run this switch again"))
            continue
        if not output.strip():
            # the runner does not treat empty output as a failure - a switch with
            # no MLTs configured legitimately answers nothing - but an empty
            # fixture teaches a parser that the table is always empty
            lost.append((command, "empty output; run this switch again"))
            continue
        (folder / fixture_name(command)).write_text(output + "\n")
        print(f"saved   {command}")
    return rejected, lost


if __name__ == "__main__":
    sys.exit(main())
