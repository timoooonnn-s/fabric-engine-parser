"""The dependency between the parsers and the session layer points one way.

Decision 0028 keeps this repository's two halves separate: the parsers must stay
a zero-dependency, review-free install, and a session layer that needs netmiko
must not be able to reach into them from the inside. Both halves of that are
easy to break with one convenient import, so both are asserted here rather than
left to a code review.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).parent.parent / "src" / "fabric_weft"
SESSION = SRC / "session"

PARSER_FILES = sorted(
    p for p in SRC.rglob("*.py") if SESSION not in p.parents and p.parent != SESSION
)
SESSION_FILES = sorted(SESSION.rglob("*.py"))

# The only packages the session layer may import beyond the standard library and
# itself, and only inside a function (see test_the_ssh_stack_is_never_imported_at_module_level).
SSH_STACK = {"netmiko", "paramiko"}


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names.add(node.module)
    return names


def test_there_are_files_on_both_sides() -> None:
    """A guard on the guards: these tests pass trivially if a glob goes wrong."""
    assert len(PARSER_FILES) > 5
    assert len(SESSION_FILES) > 5


@pytest.mark.parametrize("path", PARSER_FILES, ids=lambda p: str(p.name))
def test_no_parser_imports_the_session_layer(path: Path) -> None:
    """The parsers stay installable with nothing, so they may not reach into a
    subpackage whose live half needs netmiko."""
    offenders = {name for name in _imported_modules(path) if name.startswith("fabric_weft.session")}
    assert not offenders, f"{path.name} imports {offenders}"


def test_the_parser_package_does_not_re_export_the_session_layer() -> None:
    """`from fabric_weft import *` must not hand somebody a runner. The two
    public surfaces are separate on purpose."""
    import fabric_weft

    assert "session" not in (fabric_weft.__all__ or ())
    for name in fabric_weft.__all__:
        assert "Runner" not in name, name


@pytest.mark.parametrize("path", SESSION_FILES, ids=lambda p: str(p.name))
def test_the_ssh_stack_is_never_imported_at_module_level(path: Path) -> None:
    """netmiko and paramiko are imported inside the functions that need them, so
    that importing the subpackage - and so a consumer's whole offline test suite
    - costs nothing. A module-level import would silently undo that."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:  # module level only, not nested
        if isinstance(node, ast.Import):
            names = {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = {node.module.split(".")[0]}
        else:
            continue
        assert not (names & SSH_STACK), f"{path.name} imports {names & SSH_STACK} at module level"


@pytest.mark.parametrize("path", SESSION_FILES, ids=lambda p: str(p.name))
def test_the_session_layer_imports_no_third_party_package(path: Path) -> None:
    """Beyond the SSH stack, and that only lazily. A new dependency here is a
    new dependency for four tools."""
    allowed = {"fabric_weft", *SSH_STACK}
    for name in _imported_modules(path):
        root = name.split(".")[0]
        if root in allowed or root in {"__future__"}:
            continue
        # anything left must be standard library: it has to import on a clean
        # interpreter with only the standard library available
        assert root in _STDLIB, f"{path.name} imports {name}, which is not standard library"


_STDLIB = {
    "abc",
    "ast",
    "collections",
    "contextlib",
    "dataclasses",
    "enum",
    "importlib",
    "io",
    "logging",
    "os",
    "pathlib",
    "re",
    "threading",
    "time",
    "types",
    "typing",
}
