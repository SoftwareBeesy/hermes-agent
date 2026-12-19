"""Guard D-001 (card t_3e26148e): credential/identity ``gh`` calls stay PATH-bound.

The fleet shim refuses with exit 2 when ``GH_TOKEN`` is empty. For the three callers that hand
out or attest a credential (``github_api._gh_cli_token``, ``doctor_state._gh_authenticated`` and
``web_git._gh``), that refusal is the rule — resolving the real absolute binary there would make
the bot act with the host's personal login, which D-001 forbids. This test locks that decision so
nobody "fixes" these call sites to bypass the shim.
"""

from __future__ import annotations

import sys

import pytest


def _write_exe(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)
    return path


@pytest.mark.platforms("linux")
def test_credential_callers_stay_refused_under_a_refusing_path_shim(tmp_path, monkeypatch):
    from hermes_cli import doctor_state, github_api, web_git
    from hermes_platform.resolver import known_dirs
    from hermes_platform.resolver.github_cli import github_cli_command

    shim = _write_exe(
        tmp_path / "shim" / "gh",
        f"#!{sys.executable}\n"
        "import sys\n"
        "sys.stderr.write('gh (wrapper de bot): recusado - GH_TOKEN vazio.\\n')\n"
        "sys.exit(2)\n",
    )
    real = _write_exe(
        tmp_path / "real" / "gh",
        f"#!{sys.executable}\n"
        "print('synthetic-real-gh-success')\n"
        "sys.exit(0)\n",
    )
    monkeypatch.setenv("PATH", f"{shim.parent}:/usr/bin:/bin")
    monkeypatch.setattr(known_dirs, "github_cli_dirs", lambda: (str(real.parent),))
    assert github_cli_command(known_dirs=known_dirs.github_cli_dirs()) == str(real)

    monkeypatch.setattr(github_api, "_gh_cli_probed", False)
    monkeypatch.setattr(github_api, "_gh_cli_cache", None)
    assert github_api._gh_cli_token() is None

    assert doctor_state._gh_authenticated() is False

    ok, _stdout, stderr = web_git._gh(str(tmp_path), ["auth", "status"])
    assert ok is False
    assert "recusado" in stderr
