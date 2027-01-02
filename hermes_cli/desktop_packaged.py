"""Localizar o app Electron empacotado (vivo ou em staging) sob um diretório de saída.

Extraído de ``main_desktop`` para que ``linux_desktop_entry`` e ``doctor_platform``
possam achar o app sem pagar o custo de arranque de importar ``main_desktop``
(``tests/hermes_cli/test_desktop_packaged_brand.py``). Não importa ``main_desktop``.

Duas camadas, nesta ordem:

1. Os nomes históricos (``Hermes.app``/``Hermes.exe``/``hermes``/``Hermes``),
   comportamento idêntico ao detector original — inclusive a preferência por
   máquina PE no win32 e o desempate por mtime. O app upstream continua a ser
   achado exatamente como hoje.
2. Uma varredura ciente da marca, só quando a camada 1 não acha nada. O fork
   nomeia o executável pelo ``displayName`` da identidade (``bee.bot`` no Linux,
   ``bee.bot.exe`` no Windows, ``bee.bot.app`` no macOS); o detector fixo não o
   via e dava o staging como vazio.

A plataforma entra como dado (``packaged_executable_in(release_dir, platform)``)
para os três braços serem testados no Linux sem fingir ``sys.platform``.
"""

from __future__ import annotations

import os
import platform
import sys
from pathlib import Path
from typing import Optional

# ─── Camada 1: os nomes históricos ──────────────────────────────────────────

_LEGACY_MAC_GLOB = "mac*/Hermes.app/Contents/MacOS/Hermes"
_LEGACY_WIN_UNPACKED = ("win-unpacked", "win-ia32-unpacked", "win-arm64-unpacked")
_LEGACY_LINUX_UNPACKED = ("linux-unpacked", "linux-arm64-unpacked")
_LEGACY_LINUX_NAMES = ("hermes", "Hermes")

# ─── Camada 2: a varredura ciente da marca ──────────────────────────────────

_LINUX_UNPACKED = ("linux-unpacked", "linux-arm64-unpacked")
_LINUX_HELPER_NAMES = frozenset({"chrome-sandbox", "chrome_crashpad_handler"})
_LINUX_HELPER_SUFFIXES = (".so", ".pak", ".bin", ".dat", ".json", ".html", ".txt", ".yml")

_WIN_UNPACKED = ("win-unpacked", "win-ia32-unpacked", "win-arm64-unpacked")

_MAC_APP_GLOB = "mac*/*.app"

# ─── PE (Windows): os mesmos helpers do gate de integridade ─────────────────

_PE_MACHINE_I386 = 0x014C
_PE_MACHINE_AMD64 = 0x8664
_PE_MACHINE_ARM64 = 0xAA64

_PE_MACHINE_NAMES = {
    _PE_MACHINE_I386: "x86 (32-bit)", _PE_MACHINE_AMD64: "x64 (AMD64)", _PE_MACHINE_ARM64: "ARM64",
}

_MACHINE_ATTRIBUTE_USER_ENABLED = 0x00000001


def _kernel32():
    import ctypes

    return ctypes.WinDLL("kernel32", use_last_error=True)


def _windows_user_runnable_pe_machines() -> Optional[set]:
    """Máquinas PE que este host roda em modo usuário (GetMachineTypeAttributes).

    É a única API que reporta emulação AMD64-sobre-ARM64. ``None`` quando
    indisponível (Windows anterior ao 22000).
    """
    import ctypes
    from ctypes import wintypes

    kernel32 = _kernel32()
    kernel32.GetMachineTypeAttributes.argtypes = [wintypes.USHORT, ctypes.POINTER(ctypes.c_int)]
    kernel32.GetMachineTypeAttributes.restype = ctypes.c_long

    runnable = set()
    for machine in (_PE_MACHINE_ARM64, _PE_MACHINE_AMD64, _PE_MACHINE_I386):
        attributes = ctypes.c_int(0)
        if kernel32.GetMachineTypeAttributes(machine, ctypes.byref(attributes)):
            continue
        if attributes.value & _MACHINE_ATTRIBUTE_USER_ENABLED:
            runnable.add(machine)
    return runnable or None


def _windows_native_machine() -> str:
    """Nome da máquina nativa do Windows em vocabulário PE (maiúsculas)."""
    if sys.platform == "win32":
        from hermes_platform.host import facts

        return {"arm64": "ARM64", "amd64": "AMD64", "x86": "X86"}.get(
            facts.native_arch(), (platform.machine() or "").upper()
        )
    return (platform.machine() or "").upper()


def _expected_windows_pe_machines() -> set:
    """Máquinas PE que este host carrega: GetMachineTypeAttributes, senão por nome."""
    if sys.platform == "win32":
        try:
            runnable = _windows_user_runnable_pe_machines()
        except (OSError, AttributeError, TypeError, ValueError):
            runnable = None
        if runnable:
            return runnable
    machine = _windows_native_machine().upper()
    if machine in ("AMD64", "X86_64", "X64"):
        return {_PE_MACHINE_AMD64, _PE_MACHINE_I386}
    if machine in ("ARM64", "AARCH64"):
        return {_PE_MACHINE_ARM64, _PE_MACHINE_AMD64}
    if machine in ("X86", "I386", "I486", "I586", "I686"):
        return {_PE_MACHINE_I386}
    return {_PE_MACHINE_AMD64, _PE_MACHINE_ARM64, _PE_MACHINE_I386}


def _parse_pe_machine(path: Path) -> int:
    """Campo COFF machine do PE em ``path``; ``ValueError`` quando não é um PE completo."""
    import struct

    try:
        file_size = path.stat().st_size
    except OSError as exc:
        raise ValueError(f"unreadable: {exc}")
    if file_size < 512:
        raise ValueError(f"file is only {file_size} bytes — far too small to be a Windows executable")
    with path.open("rb") as fh:
        head = fh.read(64)
        if len(head) < 64 or head[:2] != b"MZ":
            raise ValueError(
                "missing MZ header — not a Windows executable (a truncated or non-binary file saved as .exe?)"
            )
        e_lfanew = struct.unpack_from("<I", head, 0x3C)[0]
        if e_lfanew <= 0 or e_lfanew + 24 > file_size:
            raise ValueError("corrupt DOS header: PE header offset points past end of file")
        fh.seek(e_lfanew)
        pe_head = fh.read(24)
        if len(pe_head) < 24 or pe_head[:4] != b"PE\x00\x00":
            raise ValueError("missing PE signature — corrupt executable header")
        machine, n_sections = struct.unpack_from("<HH", pe_head, 4)
        size_of_optional = struct.unpack_from("<H", pe_head, 20)[0]
        fh.seek(e_lfanew + 24 + size_of_optional)
        max_section_end = 0
        for _ in range(n_sections):
            section = fh.read(40)
            if len(section) < 40:
                raise ValueError("truncated PE section table")
            size_of_raw, pointer_to_raw = struct.unpack_from("<II", section, 16)
            max_section_end = max(max_section_end, pointer_to_raw + size_of_raw)
        if file_size < max_section_end:
            raise ValueError(
                f"truncated executable: file is {file_size} bytes but its PE sections extend to "
                f"{max_section_end} bytes"
            )
    return machine


def _pe_machine_or_none(path: Path) -> Optional[int]:
    try:
        return _parse_pe_machine(path)
    except ValueError:
        return None


def _prefer_host_pe(candidates: list[Path]) -> list[Path]:
    """Entre PE de várias arquiteturas, fica com as compatíveis com o host; cai para todas se nenhuma parsear."""
    expected = _expected_windows_pe_machines()
    matching = [p for p in candidates if _pe_machine_or_none(p) in expected]
    return matching or candidates


# ─── Camada 2: varreduras por plataforma ────────────────────────────────────


def _linux_brand_executable(release_dir: Path) -> Optional[Path]:
    """O maior executável de topo que não é ajudante do Electron, por dir de unpack."""
    for dist in _LINUX_UNPACKED:
        unpacked = release_dir / dist
        if not unpacked.is_dir():
            continue
        best: Optional[Path] = None
        for entry in unpacked.iterdir():
            if not entry.is_file() or not os.access(entry, os.X_OK):
                continue
            name = entry.name
            if name in _LINUX_HELPER_NAMES or name.startswith("lib"):
                continue
            if name.lower().endswith(_LINUX_HELPER_SUFFIXES):
                continue
            if best is None or entry.stat().st_size > best.stat().st_size:
                best = entry
        if best is not None:
            return best
    return None


def _windows_brand_executable(release_dir: Path) -> Optional[Path]:
    """O maior ``*.exe`` de topo cujo nome não começa por ``chrome``, por dir de unpack."""
    for dist in _WIN_UNPACKED:
        unpacked = release_dir / dist
        if not unpacked.is_dir():
            continue
        candidates = [
            entry
            for entry in unpacked.iterdir()
            if entry.is_file()
            and entry.suffix.lower() == ".exe"
            and not entry.name.lower().startswith("chrome")
        ]
        if not candidates:
            continue
        candidates = _prefer_host_pe(candidates)
        return max(candidates, key=lambda p: p.stat().st_size)
    return None


def _largest_executable(directory: Path) -> Optional[Path]:
    if not directory.is_dir():
        return None
    best: Optional[Path] = None
    best_size = -1
    for entry in directory.iterdir():
        if not entry.is_file() or not os.access(entry, os.X_OK):
            continue
        size = entry.stat().st_size
        if size > best_size:
            best, best_size = entry, size
    return best


def _app_bundle_executable(bundle: Path) -> Optional[Path]:
    """``Contents/MacOS/<CFBundleExecutable>``; sem plist resolvido, o maior executável de ``MacOS``."""
    macos = bundle / "Contents" / "MacOS"
    if not macos.is_dir():
        return None
    info = bundle / "Contents" / "Info.plist"
    if info.is_file():
        try:
            import plistlib

            with info.open("rb") as fh:
                executable_name = plistlib.load(fh).get("CFBundleExecutable")
        except (OSError, ValueError, plistlib.InvalidFileException):
            executable_name = None
        if isinstance(executable_name, str) and executable_name:
            candidate = macos / executable_name
            if candidate.is_file():
                return candidate
    return _largest_executable(macos)


def _darwin_brand_executable(release_dir: Path) -> Optional[Path]:
    for bundle in sorted(release_dir.glob(_MAC_APP_GLOB)):
        if bundle.is_dir():
            executable = _app_bundle_executable(bundle)
            if executable is not None:
                return executable
    return None


def _brand_executable_in(release_dir: Path, platform_name: str) -> Optional[Path]:
    if platform_name == "darwin":
        return _darwin_brand_executable(release_dir)
    if platform_name == "win32":
        return _windows_brand_executable(release_dir)
    return _linux_brand_executable(release_dir)


# ─── Superfície pública ─────────────────────────────────────────────────────


def _legacy_executable_in(release_dir: Path, platform_name: str) -> Optional[Path]:
    """Camada 1: os nomes históricos, byte-idêntico ao detector original."""
    if platform_name == "darwin":
        candidates = list(release_dir.glob(_LEGACY_MAC_GLOB))
    elif platform_name == "win32":
        candidates = [release_dir / d / "Hermes.exe" for d in _LEGACY_WIN_UNPACKED]
    else:
        candidates = [
            release_dir / d / n for d in _LEGACY_LINUX_UNPACKED for n in _LEGACY_LINUX_NAMES
        ]

    existing = [p for p in candidates if p.exists()]
    if not existing:
        return None
    if platform_name == "win32" and len(existing) > 1:
        preferred = _prefer_host_pe(existing)
        if preferred:
            existing = preferred
    return max(existing, key=lambda p: p.stat().st_mtime)


def packaged_executable_in(release_dir: Path, platform: str = sys.platform) -> Optional[Path]:
    """Executável do app Electron desempacotado sob ``release_dir`` (vivo ou staging).

    ``release_dir`` é o ``directories.output`` do electron-builder — o
    ``apps/desktop/release`` vivo ou um staging do stage-and-swap (#86443).
    """
    legacy = _legacy_executable_in(release_dir, platform)
    if legacy is not None:
        return legacy
    return _brand_executable_in(release_dir, platform)


def packaged_app_bundle_in(release_dir: Path) -> Optional[Path]:
    """O ``.app`` do macOS sob ``release_dir`` (para o doctor), ciente da marca.

    Prefere ``Hermes.app`` como hoje; sem ele, qualquer ``mac*/*.app``.
    """
    legacy = [p for p in release_dir.glob("mac*/Hermes.app") if p.is_dir()]
    if legacy:
        return max(legacy, key=lambda p: p.stat().st_mtime)
    bundles = [p for p in release_dir.glob(_MAC_APP_GLOB) if p.is_dir()]
    return max(bundles, key=lambda p: p.stat().st_mtime) if bundles else None
