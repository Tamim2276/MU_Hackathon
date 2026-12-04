"""Y1 S3 — `requirements.lock` installs on every team machine (Linux CI, macOS, Windows)."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

LOCK = Path(__file__).resolve().parents[2] / "requirements.lock"


def _pins() -> list[Requirement]:
    lines = LOCK.read_text(encoding="utf-8").splitlines()
    return [Requirement(line) for line in lines if line.strip() and not line.lstrip().startswith("#")]


def test_every_line_is_an_exact_pin() -> None:
    pins = _pins()
    assert pins, "lock file is empty"
    for req in pins:
        specs = list(req.specifier)
        assert len(specs) == 1 and specs[0].operator == "==", f"{req} is not pinned with =="


def test_no_package_is_pinned_twice() -> None:
    names = [canonicalize_name(r.name) for r in _pins()]
    assert len(names) == len(set(names))


def test_posix_only_packages_are_marked() -> None:
    """uvloop has no Windows build; without the marker `pip install -r` fails on Windows."""
    uvloop = [r for r in _pins() if canonicalize_name(r.name) == "uvloop"]
    assert uvloop and uvloop[0].marker is not None
    assert uvloop[0].marker.evaluate({"sys_platform": "win32"}) is False
    assert uvloop[0].marker.evaluate({"sys_platform": "linux"}) is True


def test_installed_environment_matches_the_lock() -> None:
    wrong = []
    for req in _pins():
        if req.marker is not None and not req.marker.evaluate():
            continue
        try:
            got = version(req.name)
        except PackageNotFoundError:
            wrong.append(f"{req.name}: not installed")
            continue
        if not req.specifier.contains(got, prereleases=True):
            wrong.append(f"{req.name}: installed {got}, lock says {req.specifier}")
    assert not wrong, "run `pip install -r requirements.lock`:\n" + "\n".join(wrong)
