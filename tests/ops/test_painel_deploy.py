"""Behaviour contracts for ops/runbooks/painel-deploy*.sh.

The scripts run as the executor does: ``/bin/bash <script> <flags>`` with a
minimal env. The install-dir is a local git repo, ``node`` is a fake that
writes a new ``web_dist/index.html``, the kit holds the two themes and a demo
plugin, and a loopback ``http.server`` serves the three dashboard endpoints so
the embedded smoke runs without production or network.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
from ruamel.yaml import YAML

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNBOOK_DIR = REPO_ROOT / "ops" / "runbooks"
RUNBOOK = RUNBOOK_DIR / "painel-deploy.sh"
ROLLBACK = RUNBOOK_DIR / "painel-deploy-rollback.sh"
APPLY_MANIFEST = RUNBOOK_DIR / "painel-deploy.runbook.yaml"
ROLLBACK_MANIFEST = RUNBOOK_DIR / "painel-deploy-rollback.runbook.yaml"

SYSTEM_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

MANIFEST_FIELDS = {
    "name",
    "description",
    "sha256",
    "timeout_s",
    "args",
    "exit_codes",
    "smoke",
    "rollback",
}
ARG_FIELDS = {"flag", "required", "kind", "pattern", "default"}
VERDICTS = {"ok", "aborted", "recovered", "unrecovered"}

OLD_INDEX = "<!doctype html><html><body><script src=\"/assets/index-old.js\"></script></body></html>\n"
NEW_INDEX = "<!doctype html><html><body><script src=\"/assets/index-abc123.js\"></script></body></html>\n"

BEebot_THEME = "name: beebot\nlabel: Bee.Bot\n"
ESCURO_THEME = "name: beebot-escuro\nlabel: Bee.Bot Escuro\n"

PLUGIN_MANIFEST = {"name": "demo", "label": "Demo", "entry": "dist/index.js"}

FAKE_NODE = """#!/usr/bin/env bash
set -uo pipefail
if [ "${FAKE_NODE_FAIL:-0}" = "1" ]; then
  echo "vite build failed" >&2
  exit 1
fi
mkdir -p hermes_cli/web_dist/assets
cat > hermes_cli/web_dist/index.html <<'HTML'
<!doctype html><html><body><script src="/assets/index-abc123.js"></script></body></html>
HTML
printf 'console.log(1)' > hermes_cli/web_dist/assets/index-abc123.js
echo "built hermes_cli/web_dist/index.html"
"""


def _git(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": os.environ.get("PATH", SYSTEM_PATH),
        "HOME": os.environ.get("HOME", "/tmp"),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
    }
    cmd = [
        "git",
        "-c",
        "user.name=test",
        "-c",
        "user.email=test@example.com",
        "-c",
        "commit.gpgsign=false",
        *args,
    ]
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} falhou: {proc.stderr}")
    return proc


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _last_json(proc: subprocess.CompletedProcess[str]) -> dict:
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    assert lines, f"stdout vazio: {proc.stderr}"
    return json.loads(lines[-1])


class _Dashboard:
    """Loopback dashboard cutting the real endpoints + the installed index bytes."""

    def __init__(self, install: Path, active: str = "beebot") -> None:
        self.install = install
        self.active = active
        self.requests: list[str] = []
        dashboard = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                dashboard.requests.append(self.path)
                if self.path == "/api/dashboard/themes":
                    self._json({"themes": [], "active": dashboard.active})
                elif self.path in ("/api/dashboard/plugins", "/api/dashboard/plugins/rescan"):
                    self._json({"plugins": []})
                elif self.path == "/":
                    index = dashboard.install / "hermes_cli" / "web_dist" / "index.html"
                    self._bytes(200, index.read_bytes() if index.is_file() else b"")
                elif self.path.startswith("/assets/"):
                    self._bytes(200, b"console.log(1)")
                else:
                    self._bytes(404, b"not found")

            def _json(self, payload: dict) -> None:
                self._bytes(200, json.dumps(payload).encode())

            def _bytes(self, code: int, body: bytes) -> None:
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args) -> None:
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self) -> "_Dashboard":
        self.thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


@pytest.fixture
def fleet(tmp_path: Path) -> SimpleNamespace:
    root = tmp_path / "fleet"
    root.mkdir()
    exec_home = root / "exec-home"
    exec_home.mkdir()

    install = root / "install"
    install.mkdir()
    _git("init", "-q", "-b", "release", cwd=install)
    (install / "README").write_text("base\n")
    build = install / "scripts" / "build"
    build.mkdir(parents=True)
    (build / "web.mjs").write_text("// fake build\n")
    (install / "web" / "node_modules").mkdir(parents=True)
    (install / "web" / "public").mkdir(parents=True)
    (install / "web" / "public" / "favicon.ico").write_bytes(b"ico")
    webdist = install / "hermes_cli" / "web_dist"
    (webdist / "assets").mkdir(parents=True)
    (webdist / "index.html").write_text(OLD_INDEX)
    (webdist / "assets" / "index-old.js").write_text("console.log(0)")
    _git("add", "-A", cwd=install)
    _git("commit", "-q", "-m", "base", cwd=install)
    head = _git("rev-parse", "HEAD", cwd=install).stdout.strip()

    bin_dir = root / "bin"
    bin_dir.mkdir()
    node = bin_dir / "node"
    node.write_text(FAKE_NODE)
    node.chmod(0o755)

    home = root / "hermes-home"
    (home / "dashboard-themes").mkdir(parents=True)
    (home / "dashboard-themes" / "beebot.yaml").write_text("name: antigo\n")
    (home / "plugins" / "other" / "dashboard").mkdir(parents=True)
    (home / "plugins" / "other" / "dashboard" / "manifest.json").write_text("{}")
    (home / "config.yaml").write_text("model: {}\n")

    kit = root / "kit"
    themes = kit / "kit" / "dashboard-themes"
    themes.mkdir(parents=True)
    (themes / "beebot.yaml").write_text(BEebot_THEME)
    (themes / "beebot-escuro.yaml").write_text(ESCURO_THEME)
    plugin = kit / "kit" / "dashboard-plugins" / "demo" / "dashboard"
    (plugin / "dist").mkdir(parents=True)
    (plugin / "manifest.json").write_text(json.dumps(PLUGIN_MANIFEST))
    (plugin / "dist" / "index.js").write_text("console.log('demo')")

    backup = root / "backup"

    return SimpleNamespace(
        root=root,
        exec_home=exec_home,
        install=install,
        head=head,
        bin=bin_dir,
        home=home,
        kit=kit,
        backup=backup,
        old_index_sha=_sha256(webdist / "index.html"),
    )


def _env(fleet: SimpleNamespace, extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {
        "PATH": f"{fleet.bin}:{SYSTEM_PATH}",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TZ": "UTC",
        "HOME": str(fleet.exec_home),
        "RUNBOOK_PROFILE": "lab",
    }
    if extra:
        env.update(extra)
    return env


def _run(
    script: Path,
    args: list[str],
    fleet: SimpleNamespace,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["/bin/bash", str(script), *args],
        cwd=str(fleet.root),
        env=_env(fleet, extra_env),
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )


def _args(
    fleet: SimpleNamespace,
    port: int,
    *,
    expect: str | None = None,
    extra: list[str] | None = None,
) -> list[str]:
    args = [
        "--install-dir",
        str(fleet.install),
        "--hermes-home",
        str(fleet.home),
        "--port",
        str(port),
        "--kit-dir",
        str(fleet.kit),
        "--backup-dir",
        str(fleet.backup),
        "--alvo",
        "lab",
    ]
    if expect is not None:
        args += ["--expect-head", expect]
    if extra:
        args += extra
    return args


def _rollback_args(fleet: SimpleNamespace, port: int, *extra: str) -> list[str]:
    return [
        "--install-dir",
        str(fleet.install),
        "--hermes-home",
        str(fleet.home),
        "--port",
        str(port),
        "--backup-dir",
        str(fleet.backup),
        "--alvo",
        "lab",
        *extra,
    ]


def _load_manifest(path: Path) -> dict:
    return YAML(typ="safe").load(path.read_text(encoding="utf-8"))


def test_dry_run_creates_no_backup_and_mutates_nothing(fleet: SimpleNamespace) -> None:
    before = _sha256(fleet.install / "hermes_cli" / "web_dist" / "index.html")
    args = _args(fleet, 9120, expect=fleet.head, extra=["--sem-plugins"])
    i = args.index("--backup-dir")
    del args[i : i + 2]
    proc = _run(RUNBOOK, ["--dry-run", *args], fleet)
    assert proc.returncode == 0, proc.stderr
    data = _last_json(proc)
    assert data["dry_run"] is True
    assert data["bkp"].endswith("Z")
    assert not (fleet.backup).exists()
    assert not (fleet.home / "backups" / "painel").exists()
    assert _sha256(fleet.install / "hermes_cli" / "web_dist" / "index.html") == before


def test_apply_without_expect_head_aborts(fleet: SimpleNamespace) -> None:
    proc = _run(RUNBOOK, ["--apply", *_args(fleet, 9120, extra=["--sem-plugins"])], fleet)
    assert proc.returncode == 2, proc.stderr
    assert "--expect-head" in proc.stderr
    assert not fleet.backup.exists()


def test_apply_with_drift_aborts_showing_both_hashes(fleet: SimpleNamespace) -> None:
    wrong = "0" * 40
    proc = _run(RUNBOOK, ["--apply", *_args(fleet, 9120, expect=wrong, extra=["--sem-plugins"])], fleet)
    assert proc.returncode == 2, proc.stderr
    assert fleet.head in proc.stderr
    assert wrong in proc.stderr
    assert not fleet.backup.exists()


def test_full_apply_creates_verified_backup_and_installs(fleet: SimpleNamespace) -> None:
    with _Dashboard(fleet.install) as dash:
        proc = _run(RUNBOOK, ["--apply", *_args(fleet, dash.port, expect=fleet.head)], fleet)
    assert proc.returncode == 0, proc.stderr
    data = _last_json(proc)
    assert data["verdict"] == "ok"
    assert data["web_dist"]["build"] == "sim"
    assert data["temas"]["beebot"] == "instalado"
    assert data["plugins"]["instalados"] == ["demo"]
    assert data["tema_ativo"] == "beebot"
    assert data["smoke"] == {"themes": 200, "plugins": 200, "index": 200}

    bkp = Path(data["bkp"])
    assert bkp == fleet.backup
    for name in ("web_dist.tar.gz", "dashboard-themes.tar.gz", "plugins.tar.gz", "SHA256SUMS", "META.json"):
        assert (bkp / name).is_file(), name
    meta = json.loads((bkp / "META.json").read_text())
    assert meta["expect_head"] == fleet.head
    assert meta["web_dist_index_sha256"] == fleet.old_index_sha
    assert (fleet.home / "backups" / "painel" / "ULTIMO").read_text().strip() == str(fleet.backup)

    assert (fleet.home / "dashboard-themes" / "beebot.yaml").read_text() == BEebot_THEME
    assert (fleet.home / "dashboard-themes" / "beebot-escuro.yaml").read_text() == ESCURO_THEME
    assert (fleet.home / "plugins" / "demo" / "dashboard" / "manifest.json").is_file()
    new_sha = _sha256(fleet.install / "hermes_cli" / "web_dist" / "index.html")
    assert new_sha != fleet.old_index_sha


def test_second_apply_is_idempotent(fleet: SimpleNamespace) -> None:
    with _Dashboard(fleet.install) as dash:
        first = _run(RUNBOOK, ["--apply", *_args(fleet, dash.port, expect=fleet.head)], fleet)
        assert first.returncode == 0, first.stderr
        sha_after_first = _sha256(fleet.install / "hermes_cli" / "web_dist" / "index.html")
        second = _run(RUNBOOK, ["--apply", *_args(fleet, dash.port, expect=fleet.head)], fleet)
    assert second.returncode == 0, second.stderr
    data = _last_json(second)
    assert data["temas"]["beebot"] == "igual"
    assert data["temas"]["beebot-escuro"] == "igual"
    assert data["plugins"]["iguais"] == ["demo"]
    assert _sha256(fleet.install / "hermes_cli" / "web_dist" / "index.html") == sha_after_first


def test_rollback_restores_bytes_and_removes_plugin(fleet: SimpleNamespace) -> None:
    with _Dashboard(fleet.install) as dash:
        applied = _run(RUNBOOK, ["--apply", *_args(fleet, dash.port, expect=fleet.head)], fleet)
    assert applied.returncode == 0, applied.stderr
    assert (fleet.install / "hermes_cli" / "web_dist" / "index.html").read_text() == NEW_INDEX

    rolled = _run(ROLLBACK, _rollback_args(fleet, 9120), fleet)
    assert rolled.returncode == 0, rolled.stderr
    data = _last_json(rolled)
    assert data["verdict"] == "ok"
    assert data["web_dist"]["index_sha256"] == fleet.old_index_sha
    assert _sha256(fleet.install / "hermes_cli" / "web_dist" / "index.html") == fleet.old_index_sha
    assert not (fleet.home / "plugins" / "demo").exists()
    assert (fleet.home / "plugins" / "other" / "dashboard" / "manifest.json").is_file()
    assert (fleet.home / "dashboard-themes" / "beebot.yaml").read_text() == "name: antigo\n"

    again = _run(ROLLBACK, _rollback_args(fleet, 9120), fleet)
    assert again.returncode == 0, again.stderr
    assert _last_json(again)["verdict"] == "nada a desfazer"


def test_missing_plugins_without_sem_plugins_aborts(fleet: SimpleNamespace) -> None:
    shutil.rmtree(fleet.kit / "kit" / "dashboard-plugins")
    proc = _run(RUNBOOK, ["--apply", *_args(fleet, 9120, expect=fleet.head)], fleet)
    assert proc.returncode == 2, proc.stderr
    assert "--sem-plugins" in proc.stderr
    assert not fleet.backup.exists()

    with _Dashboard(fleet.install) as dash:
        ok = _run(RUNBOOK, ["--apply", *_args(fleet, dash.port, expect=fleet.head, extra=["--sem-plugins"])], fleet)
    assert ok.returncode == 0, ok.stderr
    data = _last_json(ok)
    assert data["plugins"]["instalados"] == []
    assert data["plugins"]["motivo"] == "--sem-plugins declarado"


def test_plugin_entry_escaping_dashboard_aborts(fleet: SimpleNamespace) -> None:
    manifest = fleet.kit / "kit" / "dashboard-plugins" / "demo" / "dashboard" / "manifest.json"
    manifest.write_text(json.dumps({"name": "demo", "label": "Demo", "entry": "../fora.js"}))
    proc = _run(RUNBOOK, ["--apply", *_args(fleet, 9120, expect=fleet.head)], fleet)
    assert proc.returncode == 2, proc.stderr
    assert "manifest de plugin invalido" in proc.stderr
    assert not fleet.backup.exists()


def test_plugin_entry_absolute_aborts(fleet: SimpleNamespace) -> None:
    manifest = fleet.kit / "kit" / "dashboard-plugins" / "demo" / "dashboard" / "manifest.json"
    manifest.write_text(json.dumps({"name": "demo", "label": "Demo", "entry": "/etc/passwd"}))
    proc = _run(RUNBOOK, ["--apply", *_args(fleet, 9120, expect=fleet.head)], fleet)
    assert proc.returncode == 2, proc.stderr
    assert "manifest de plugin invalido" in proc.stderr
    assert not fleet.backup.exists()


def test_plugin_dir_symlink_outside_kit_aborts(fleet: SimpleNamespace) -> None:
    plugins = fleet.kit / "kit" / "dashboard-plugins"
    demo = plugins / "demo"
    shutil.rmtree(demo)
    outside = fleet.root / "fora-do-kit"
    (outside / "dashboard" / "dist").mkdir(parents=True)
    (outside / "dashboard" / "manifest.json").write_text(json.dumps(PLUGIN_MANIFEST))
    (outside / "dashboard" / "dist" / "index.js").write_text("console.log('fora')")
    demo.symlink_to(outside, target_is_directory=True)

    proc = _run(RUNBOOK, ["--apply", *_args(fleet, 9120, expect=fleet.head)], fleet)
    assert proc.returncode == 2, proc.stderr
    assert "plugin fora do kit: demo -> " in proc.stderr
    assert not fleet.backup.exists()


def test_plugin_dashboard_symlink_outside_plugin_aborts(fleet: SimpleNamespace) -> None:
    dashboard = fleet.kit / "kit" / "dashboard-plugins" / "demo" / "dashboard"
    shutil.rmtree(dashboard)
    outside = fleet.root / "dashboard-fora"
    (outside / "dist").mkdir(parents=True)
    (outside / "manifest.json").write_text(json.dumps(PLUGIN_MANIFEST))
    (outside / "dist" / "index.js").write_text("console.log('fora')")
    dashboard.symlink_to(outside, target_is_directory=True)

    proc = _run(RUNBOOK, ["--apply", *_args(fleet, 9120, expect=fleet.head)], fleet)
    assert proc.returncode == 2, proc.stderr
    assert "dashboard fora do plugin:" in proc.stderr
    assert not fleet.backup.exists()


def test_plugin_manifest_without_entry_uses_loader_default(fleet: SimpleNamespace) -> None:
    dashboard = fleet.kit / "kit" / "dashboard-plugins" / "demo" / "dashboard"
    (dashboard / "manifest.json").write_text(json.dumps({"name": "demo", "label": "Demo"}))
    assert (dashboard / "dist" / "index.js").is_file()

    with _Dashboard(fleet.install) as dash:
        proc = _run(RUNBOOK, ["--apply", *_args(fleet, dash.port, expect=fleet.head)], fleet)
    assert proc.returncode == 0, proc.stderr
    data = _last_json(proc)
    assert data["verdict"] == "ok"
    assert data["plugins"]["instalados"] == ["demo"]
    assert (fleet.home / "plugins" / "demo" / "dashboard" / "dist" / "index.js").is_file()


def test_plugin_manifest_without_entry_missing_dist_aborts(fleet: SimpleNamespace) -> None:
    dashboard = fleet.kit / "kit" / "dashboard-plugins" / "demo" / "dashboard"
    (dashboard / "manifest.json").write_text(json.dumps({"name": "demo", "label": "Demo"}))
    (dashboard / "dist" / "index.js").unlink()

    proc = _run(RUNBOOK, ["--apply", *_args(fleet, 9120, expect=fleet.head)], fleet)
    assert proc.returncode == 2, proc.stderr
    assert "dist ausente:" in proc.stderr
    assert not fleet.backup.exists()


def test_resume_flag_is_rejected(fleet: SimpleNamespace) -> None:
    proc = _run(RUNBOOK, ["--resume"], fleet)
    assert proc.returncode == 2, proc.stderr
    assert "argumento desconhecido: --resume" in proc.stderr


def test_smoke_green_and_red(fleet: SimpleNamespace) -> None:
    with _Dashboard(fleet.install) as dash:
        green = _run(
            RUNBOOK,
            ["--smoke", "--install-dir", str(fleet.install), "--port", str(dash.port), "--alvo", "lab"],
            fleet,
        )
    assert green.returncode == 0, green.stderr
    assert green.stdout.strip().splitlines()[-1] == "SMOKE OK"

    with _Dashboard(fleet.install, active="outro") as bad:
        red = _run(
            RUNBOOK,
            ["--smoke", "--install-dir", str(fleet.install), "--port", str(bad.port), "--alvo", "lab"],
            fleet,
        )
    assert red.returncode == 3
    assert "SMOKE FAIL" in red.stderr


def test_build_failure_exits_3_with_backup_present(fleet: SimpleNamespace) -> None:
    before = _sha256(fleet.install / "hermes_cli" / "web_dist" / "index.html")
    proc = _run(
        RUNBOOK,
        ["--apply", *_args(fleet, 9120, expect=fleet.head, extra=["--sem-plugins"])],
        fleet,
        extra_env={"FAKE_NODE_FAIL": "1"},
    )
    assert proc.returncode == 3, proc.stderr
    assert fleet.backup.is_dir()
    assert (fleet.backup / "web_dist.tar.gz").is_file()
    assert _sha256(fleet.install / "hermes_cli" / "web_dist" / "index.html") == before


def test_dist_src_skips_build(fleet: SimpleNamespace) -> None:
    dist = fleet.root / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(NEW_INDEX)
    (dist / "assets" / "index-abc123.js").write_text("console.log(1)")
    with _Dashboard(fleet.install) as dash:
        proc = _run(
            RUNBOOK,
            ["--apply", *_args(fleet, dash.port, expect=fleet.head, extra=["--dist-src", str(dist), "--sem-plugins"])],
            fleet,
        )
    assert proc.returncode == 0, proc.stderr
    data = _last_json(proc)
    assert data["web_dist"]["build"] == "nao"
    assert (fleet.install / "hermes_cli" / "web_dist" / "index.html").read_text() == NEW_INDEX


@pytest.mark.parametrize(
    ("manifest", "name"),
    [(APPLY_MANIFEST, "painel-deploy"), (ROLLBACK_MANIFEST, "painel-deploy-rollback")],
)
def test_manifest_schema(manifest: Path, name: str) -> None:
    data = _load_manifest(manifest)
    assert data["name"] == name
    assert set(data) <= MANIFEST_FIELDS
    assert isinstance(data["timeout_s"], int) and data["timeout_s"] <= 1800
    assert re.fullmatch(r"[0-9a-f]{64}", data["sha256"])
    args = data.get("args") or {}
    assert args
    for spec in args.values():
        assert set(spec) <= ARG_FIELDS
        assert spec["kind"] in {"switch", "value"}
        assert spec["flag"].startswith("--")
        if "pattern" in spec:
            re.compile(spec["pattern"])
    codes = data.get("exit_codes") or {}
    for code, verdict in codes.items():
        assert str(code).isdigit()
        assert verdict in VERDICTS
        if int(code) != 0:
            assert verdict != "ok"
    assert data["smoke"]
    for step in data["smoke"]:
        assert step["type"] in {"cmd", "http"}
        if step["type"] == "http":
            assert re.match(r"^https?://", step["url"])
            assert isinstance(step["expect"], int) and 100 <= step["expect"] <= 599
            if "{{port}}" in step["url"]:
                assert "port" in args
        else:
            assert step["argv"]
            if "expect_stdout" in step:
                re.compile(step["expect_stdout"])
    if name == "painel-deploy":
        assert data["rollback"]["runbook"] == "painel-deploy-rollback"
    else:
        assert "rollback" not in data


def test_deploy_manifest_declares_smoke_and_no_resume_arg() -> None:
    args = _load_manifest(APPLY_MANIFEST)["args"]
    assert args["smoke"] == {"flag": "--smoke", "kind": "switch"}
    assert "resume" not in args


def test_manifest_sha_matches_script() -> None:
    for manifest, script in ((APPLY_MANIFEST, RUNBOOK), (ROLLBACK_MANIFEST, ROLLBACK)):
        data = _load_manifest(manifest)
        assert data["sha256"] == _sha256(script), (
            f"{manifest.name} desatualizado: rode sha256sum {script}"
        )


def test_deploy_rollback_target_exists() -> None:
    target = _load_manifest(APPLY_MANIFEST)["rollback"]["runbook"]
    assert (RUNBOOK_DIR / f"{target}.sh").is_file()
    assert (RUNBOOK_DIR / f"{target}.runbook.yaml").is_file()