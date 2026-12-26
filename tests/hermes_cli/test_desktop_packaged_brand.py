"""Detecção do app Electron empacotado ciente da marca do produto (#DESKBRAND1).

O build do fork nomeia o executável pelo ``displayName`` da identidade
(``bee.bot`` no Linux, ``bee.bot.exe`` no Windows, ``bee.bot.app`` no macOS),
mas a detecção procurava só os nomes upstream (``Hermes``/``hermes``). O
staging era dado como vazio e o update nunca fechava o desktop.

As funções puras recebem a plataforma como dado, para os três braços serem
cobertos no Linux sem fingir ``sys.platform``.
"""

from __future__ import annotations

import os
import plistlib
from pathlib import Path

import pytest

from hermes_cli import desktop_packaged as dp
from hermes_cli import linux_desktop_entry as lde
from hermes_cli import main_desktop


def _write(path: Path, *, executable: bool = False, size: int | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if size is not None:
        # Ficheiro esparso: o tamanho lógico é o que a seleção por tamanho lê.
        with path.open("wb") as fh:
            fh.truncate(size)
    else:
        path.write_bytes(b"x")
    if executable:
        path.chmod(0o755)
    return path


def _real_linux_helpers(unpacked: Path) -> None:
    """A listagem real de um ``linux-unpacked`` empacotado (brief §1)."""
    _write(unpacked / "chrome-sandbox", executable=True)
    _write(unpacked / "chrome_crashpad_handler", executable=True)
    _write(unpacked / "libffmpeg.so")
    _write(unpacked / "libvk_swiftshader.so")
    _write(unpacked / "libvulkan.so.1")
    _write(unpacked / "resources.pak")
    _write(unpacked / "chrome_100_percent.pak")
    _write(unpacked / "chrome_200_percent.pak")
    _write(unpacked / "icudtl.dat")
    _write(unpacked / "snapshot_blob.bin")
    _write(unpacked / "v8_context_snapshot.bin")
    _write(unpacked / "version")
    _write(unpacked / "vk_swiftshader_icd.json")
    _write(unpacked / "LICENSE.electron.txt")
    _write(unpacked / "LICENSES.chromium.html")
    (unpacked / "locales").mkdir(parents=True, exist_ok=True)
    (unpacked / "resources").mkdir(parents=True, exist_ok=True)


def _staging_with_bee_bot(tmp_path: Path) -> Path:
    staging = tmp_path / "release"
    unpacked = staging / "linux-unpacked"
    _real_linux_helpers(unpacked)
    # 229 MB simulados: maior que qualquer ajudante.
    _write(unpacked / "bee.bot", executable=True, size=229_031_240)
    return staging


def test_staging_com_bee_bot_e_encontrado(tmp_path):
    staging = _staging_with_bee_bot(tmp_path)

    assert dp.packaged_executable_in(staging, "linux") == staging / "linux-unpacked" / "bee.bot"


def test_staging_vazio_devolve_none(tmp_path):
    staging = tmp_path / "release"
    staging.mkdir()

    assert dp.packaged_executable_in(staging, "linux") is None


def test_nome_legado_continua_a_ganhar(tmp_path):
    unpacked = tmp_path / "release" / "linux-unpacked"
    _write(unpacked / "Hermes")
    _write(unpacked / "bee.bot", executable=True, size=1024)

    assert dp.packaged_executable_in(tmp_path / "release", "linux") == unpacked / "Hermes"


def test_ajudantes_do_electron_nunca_sao_o_app(tmp_path):
    unpacked = tmp_path / "release" / "linux-unpacked"
    _write(unpacked / "chrome-sandbox", executable=True)
    _write(unpacked / "chrome_crashpad_handler", executable=True)
    _write(unpacked / "libffmpeg.so")
    _write(unpacked / "resources.pak")

    assert dp.packaged_executable_in(tmp_path / "release", "linux") is None


def test_win32_encontra_exe_da_marca(tmp_path):
    unpacked = tmp_path / "release" / "win-unpacked"
    _write(unpacked / "chrome_crashpad_handler.exe", executable=True, size=4096)
    app = _write(unpacked / "bee.bot.exe", executable=True, size=8_192)

    assert dp.packaged_executable_in(tmp_path / "release", "win32") == app


def test_darwin_usa_cf_bundle_executable(tmp_path):
    macos = tmp_path / "release" / "mac-arm64" / "bee.bot.app" / "Contents" / "MacOS"
    plist = macos.parent / "Info.plist"
    plist.parent.mkdir(parents=True)
    with plist.open("wb") as fh:
        plistlib.dump({"CFBundleExecutable": "bee.bot"}, fh)
    app = _write(macos / "bee.bot", executable=True)

    assert dp.packaged_executable_in(tmp_path / "release", "darwin") == app


def test_linux_desktop_entry_reconhece_app_da_marca(tmp_path):
    root = tmp_path / "checkout"
    unpacked = root / "apps" / "desktop" / "release" / "linux-unpacked"
    _write(unpacked / "bee.bot", executable=True, size=1024)

    assert lde._desktop_argv_tail(root) == ["desktop", "--skip-build"]

    empty = tmp_path / "empty"
    assert lde._desktop_argv_tail(empty) == ["desktop"]


@pytest.mark.platforms("linux")
def test_main_desktop_delega_para_o_modulo_novo(tmp_path):
    staging = _staging_with_bee_bot(tmp_path)

    assert main_desktop._desktop_packaged_executable_in(staging) == (
        staging / "linux-unpacked" / "bee.bot"
    )
