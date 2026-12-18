"""PATH ordering for the fleet ``gh`` guard (``~/.hermes/frota/bin``)."""

import os
from pathlib import Path

import pytest

from hermes_constants import get_default_hermes_root
from hermes_platform.resolver import known_dirs
from tools.environments import fleet_guard_path
from tools.environments import local as local_mod

pytestmark = pytest.mark.platforms("posix")


def _entries(path: str) -> list[str]:
    return [entry for entry in path.split(os.pathsep) if entry]


def test_guard_first_idempotent_no_duplicate_keeps_relative_order(monkeypatch, tmp_path):
    guard = tmp_path / "frota" / "bin"
    guard.mkdir(parents=True)
    monkeypatch.setattr(known_dirs, "fleet_guard_dirs", lambda: (str(guard),))

    path = os.pathsep.join(["/usr/bin", str(guard), "/opt/x", str(guard), "/usr/local/bin"])
    once = fleet_guard_path.guard_first(path)
    twice = fleet_guard_path.guard_first(once)

    assert once == twice
    assert _entries(once) == [str(guard), "/usr/bin", "/opt/x", "/usr/local/bin"]
    assert "/usr/bin" in _entries(once)
    assert "/usr/local/bin" in _entries(once)


def test_guard_first_empty_and_missing_guard_are_safe(monkeypatch, tmp_path):
    guard = tmp_path / "frota" / "bin"
    guard.mkdir(parents=True)
    monkeypatch.setattr(known_dirs, "fleet_guard_dirs", lambda: (str(guard),))
    assert fleet_guard_path.guard_first("") == str(guard)
    assert fleet_guard_path.guard_first(None) == str(guard)

    monkeypatch.setattr(known_dirs, "fleet_guard_dirs", lambda: ())
    assert fleet_guard_path.guard_first("") == ""
    assert fleet_guard_path.guard_first("/usr/bin:/bin") == "/usr/bin:/bin"


@pytest.fixture
def fleet_home(monkeypatch, tmp_path):
    local_bin = tmp_path / ".local" / "bin"
    guard = get_default_hermes_root() / "frota" / "bin"
    local_bin.mkdir(parents=True)
    guard.mkdir(parents=True)
    monkeypatch.setenv("HERMES_PROFILE", "fleet-test")
    monkeypatch.setenv("PATH", os.pathsep.join([str(local_bin), "/usr/local/bin", "/usr/bin", "/bin", str(guard)]))
    monkeypatch.setattr(local_mod, "_git_bash_bin_dirs", list)
    monkeypatch.setattr(local_mod, "_managed_runtime_path_entries", list)
    monkeypatch.setattr(local_mod, "_resolve_hermes_bin_dir", lambda: None)
    return guard, local_bin


@pytest.mark.parametrize(
    "build",
    [
        pytest.param(lambda: local_mod._make_run_env({}), id="make_run_env"),
        pytest.param(lambda: local_mod._sanitize_subprocess_env({"PATH": os.environ["PATH"]}), id="sanitize_subprocess_env"),
        pytest.param(lambda: local_mod.hermes_subprocess_env(), id="hermes_subprocess_env"),
    ],
)
def test_constructors_put_guard_before_any_user_local_bin(build, fleet_home):
    guard, _local_bin = fleet_home
    entries = _entries(build().get("PATH", ""))
    guard_index = entries.index(str(guard))
    local_indexes = [i for i, entry in enumerate(entries) if Path(entry).parts[-2:] == (".local", "bin")]
    assert local_indexes, "fixture PATH must carry ~/.local/bin"
    assert all(guard_index < i for i in local_indexes)
    assert "/usr/bin" in entries


def test_audit_ok_when_guard_leads(fleet_home, capsys):
    ok, message = fleet_guard_path.audit()

    assert ok is True
    assert message.startswith("ok: frota/bin/gh em primeiro")
    assert fleet_guard_path.main(["--check"]) == 0
    assert "ok: frota/bin/gh em primeiro" in capsys.readouterr().out


def test_audit_fails_when_order_is_broken(fleet_home, monkeypatch, capsys):
    guard, local_bin = fleet_home
    broken = os.pathsep.join([str(local_bin), "/usr/bin", str(guard)])

    def _broken_run_env(_env):
        return {"PATH": broken}

    monkeypatch.setattr(local_mod, "_make_run_env", _broken_run_env)

    ok, message = fleet_guard_path.audit()

    assert ok is False
    assert message.startswith("FALHA: frota/bin/gh fora do primeiro lugar")
    assert fleet_guard_path.main(["--check"]) == 1
    assert "FALHA:" in capsys.readouterr().err


def test_audit_ok_without_guard_dir(monkeypatch, capsys):
    monkeypatch.setattr(known_dirs, "fleet_guard_dirs", lambda: ())
    monkeypatch.setenv("HERMES_PROFILE", "fleet-test")

    ok, message = fleet_guard_path.audit()

    assert ok is True
    assert "sem wrapper da frota" in message
    assert fleet_guard_path.main(["--check"]) == 0
    assert "sem wrapper da frota" in capsys.readouterr().out


def test_fleet_guard_dirs_derives_from_hermes_root_not_home(monkeypatch, tmp_path):
    """Regression: the guard dir comes from the Hermes root, never ``expanduser("~")``.

    A harness that repoints HOME (the CI runner's ``/home/runner``) must not make the
    existence probe touch that account's real ``.hermes``; with an isolated
    HERMES_HOME the probe stays under ``get_default_hermes_root()``.
    """
    fake_home = tmp_path / "arbitrary-home"
    (fake_home / ".hermes" / "frota" / "bin").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(fake_home))

    root = get_default_hermes_root()
    assert not Path(root).is_relative_to(fake_home)
    assert known_dirs.fleet_guard_dirs() == ()

    guard = Path(root) / "frota" / "bin"
    guard.mkdir(parents=True)
    dirs = known_dirs.fleet_guard_dirs()

    assert dirs == (str(guard),)
    assert Path(dirs[0]).is_relative_to(root)
    assert not Path(dirs[0]).is_relative_to(fake_home)
