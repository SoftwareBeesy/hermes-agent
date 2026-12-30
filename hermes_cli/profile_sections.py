"""A pasta do bot nasce do Escopo do SOUL — fonte única da regra.

Um perfil pode declarar, numa seção ``## Escopo`` do seu ``SOUL.md``, a suíte ou o repo a que
pertence (``- suite: atende-paco`` / ``- repo: SoftwareBeesy/beesy-bee``). Esta módulo traduz
essa declaração para o ``ui_meta["hermes-bots"]`` que o roster do Desktop já lê
(``sectionId``/``sectionName``), sem clique em "Move to project".

As funções são pequenas e puras (texto e caminho, sem rede) para poderem ser chamadas tanto na
criação do perfil quanto no caminho quente do roster e pelo verificador da frota.

Regras de não sobrescrever (ver :func:`plan_filing`): uma pasta escolhida à mão nunca é trocada
por causa do Escopo; ids legados ``sec-…`` só são normalizados quando o nome bate com o canônico
do escopo.
"""

from __future__ import annotations

import contextlib
import re
import sys
import threading
import unicodedata
from pathlib import Path
from typing import Iterator, Optional

# Rótulos canônicos das suítes da frota. O slug normalizado é a chave; fora desta tabela o nome
# é montado título-por-palavra.
SUITE_LABELS = {
    "atende-paco": "Atende Paco",
    "falepaco": "FalePaco",
    "mework360": "meWork360",
    "mecloud": "meCloud",
    "beesy": "bee.fabric",
    "me360": "me360",
    "hellopaco": "HelloPaco",
}

_SCOPE_HEADING = "## escopo"
_SCOPE_LINE_RE = re.compile(r"^\s*[-*]\s*(suite|repo)\s*:\s*(.*)$", re.IGNORECASE)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_EMPTY_VALUES = {"", "-", "—", "–"}

# Lock de último recurso fora do gateway. Dentro dele, :func:`_ui_meta_lock` usa o mesmo lock do
# CAS de ``_configure_ui_meta`` para que os dois escritores de ``profile.yaml`` não se cruzem.
_FALLBACK_LOCK = threading.Lock()


def _fold(value: str) -> str:
    """Minúsculas sem acento (NFKD) — base de slug e de comparação de nome."""
    text = unicodedata.normalize("NFKD", value or "")
    return "".join(ch for ch in text if not unicodedata.combining(ch)).lower()


def _slug(value: str) -> str:
    """``Atende Paco`` / ``atende_paco`` -> ``atende-paco``."""
    return _NON_ALNUM_RE.sub("-", _fold(value).strip()).strip("-")


def _same_name(left: str, right: str) -> bool:
    """Igualdade de nome sem acento, espaço, pontuação ou caixa."""
    if not left or not right:
        return False
    return _component_key(left) == _component_key(right)


def _component_key(value: str) -> str:
    return "".join(ch for ch in _fold(value) if ch.isalnum())


def _clean_scope_value(raw: str) -> Optional[str]:
    """Valor da linha do Escopo: corta anotação entre parênteses; ``—``/``-``/vazio = ausente."""
    value = (raw or "").split("(", 1)[0].strip()
    # Anotação pode vir sem parêntese de fechamento; o corte acima já resolve o caso comum.
    return value if value not in _EMPTY_VALUES else None


def parse_scope(text: str) -> dict:
    """Lê **só** a seção ``## Escopo`` de um SOUL e devolve ``{"suite", "repo"}``.

    Aceita ``- suite: X`` e ``- repo: owner/repo`` (com ``*`` ou ``-`` como marcador); a
    anotação entre parênteses é descartada. ``—``, ``-`` ou vazio contam como ausente. Quando as
    duas linhas existem, ``suite`` manda em :func:`desired_section`.
    """
    out: dict = {"suite": None, "repo": None}
    in_scope = False
    for line in (text or "").splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            in_scope = stripped.lower() == _SCOPE_HEADING
            continue
        if not in_scope:
            continue
        match = _SCOPE_LINE_RE.match(line)
        if not match:
            continue
        key = match.group(1).lower()
        value = _clean_scope_value(match.group(2))
        if value is not None and out[key] is None:
            out[key] = value
    return out


def _title_words(slug: str) -> str:
    words = [word for word in slug.split("-") if word]
    return " ".join(word[:1].upper() + word[1:] for word in words) or slug


def section_for_suite(slug: str) -> tuple[str, str]:
    """``atende-paco`` -> ``("suite-atende-paco", "Atende Paco")``."""
    key = _slug(slug)
    return f"suite-{key}", SUITE_LABELS.get(key) or _title_words(key)


def section_for_repo(value: str) -> tuple[str, str]:
    """``SoftwareBeesy/beesy-bee`` -> ``("repo-beesy-bee", "beesy-bee")``."""
    repo_name = (value or "").rstrip("/").split("/")[-1]
    return f"repo-{_slug(repo_name)}", repo_name


def _section_for_auto_key(auto_key: Optional[str]) -> Optional[tuple[str, str]]:
    key = (auto_key or "").strip()
    if key.startswith("suite:"):
        return section_for_suite(key.split(":", 1)[1])
    if key.startswith("repo:"):
        return section_for_repo(key.split(":", 1)[1])
    return None


def _soul_text(profile_dir: Path) -> str:
    try:
        return (Path(profile_dir) / "SOUL.md").read_text(encoding="utf-8-sig")
    except OSError:
        return ""


def desired_section(profile_dir: Path) -> Optional[tuple[str, str, str]]:
    """``(section_id, section_name, auto_key)`` declarados no Escopo, ou ``None``.

    ``auto_key`` é ``suite:<slug>`` ou ``repo:<owner/repo>`` — gravado em ``sectionAuto`` para o
    Desktop distinguir "pasta gerada pelo escopo" de "pasta escolhida à mão".
    """
    scope = parse_scope(_soul_text(profile_dir))
    if scope["suite"]:
        section_id, section_name = section_for_suite(scope["suite"])
        return section_id, section_name, f"suite:{_slug(scope['suite'])}"
    if scope["repo"]:
        section_id, section_name = section_for_repo(scope["repo"])
        return section_id, section_name, f"repo:{scope['repo'].strip()}"
    return None


def _load_profile(profile_dir: Path) -> dict:
    path = Path(profile_dir) / "profile.yaml"
    if not path.is_file():
        return {}
    try:
        import hermes_yaml as yaml

        data = yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _bots_meta(profile_dir: Path) -> dict:
    ui_meta = _load_profile(profile_dir).get("ui_meta")
    bots = ui_meta.get("hermes-bots") if isinstance(ui_meta, dict) else None
    return bots if isinstance(bots, dict) else {}


def _text(value) -> Optional[str]:
    text = str(value).strip() if value is not None else ""
    return text or None


@contextlib.contextmanager
def _ui_meta_lock() -> Iterator[None]:
    """Mesmo lock do CAS de ``_configure_ui_meta`` quando rodando dentro do gateway."""
    server = sys.modules.get("tui_gateway.server")
    lock = getattr(server, "_profile_ui_meta_lock", None) if server is not None else None
    with lock if lock is not None else _FALLBACK_LOCK:
        yield


def plan_filing(profile_dir: Path) -> dict:
    """Compara o ``ui_meta["hermes-bots"]`` atual com a pasta desejada pelo Escopo.

    ``estado``:
      * ``no-scope`` — o SOUL não declara suíte nem repo;
      * ``unchanged`` — já está na pasta e com o rótulo/auto_key certos;
      * ``filed`` — há o que gravar (``motivo`` diz: ``ausente``, ``escopo`` ou ``legado``);
      * ``kept-manual`` — a pasta atual foi escolhida à mão e não é sobrescrita.
    """
    profile_dir = Path(profile_dir)
    bots = _bots_meta(profile_dir)
    current_id = _text(bots.get("sectionId"))
    current_name = _text(bots.get("sectionName"))
    previous_auto = _text(bots.get("sectionAuto"))
    desired = desired_section(profile_dir)
    plan = {
        "perfil": profile_dir.name,
        "estado": "no-scope",
        "motivo": None,
        "escopo": None,
        "sectionId": current_id,
        "sectionName": current_name,
        "sectionAuto": previous_auto,
        "desired_section_id": None,
        "desired_section_name": None,
    }
    if desired is None:
        return plan
    section_id, section_name, auto_key = desired
    plan.update(escopo=auto_key, desired_section_id=section_id, desired_section_name=section_name)

    if current_id == section_id:
        if current_name == section_name and previous_auto == auto_key:
            plan["estado"] = "unchanged"
        else:
            plan["estado"] = "filed"
            plan["motivo"] = "rotulo"
        return plan
    if not current_id:
        plan["estado"] = "filed"
        plan["motivo"] = "ausente"
        return plan
    # O id atual é o que este módulo gravou para o sectionAuto anterior: o Escopo mudou.
    previous = _section_for_auto_key(previous_auto)
    if previous and previous[0] == current_id:
        plan["estado"] = "filed"
        plan["motivo"] = "escopo"
        return plan
    # Migração: id aleatório legado cujo nome já é o canônico do escopo não é escolha contrária.
    if current_id.startswith("sec-") and _same_name(current_name or "", section_name):
        plan["estado"] = "filed"
        plan["motivo"] = "legado"
        return plan
    plan["estado"] = "kept-manual"
    plan["motivo"] = "manual"
    return plan


def apply_filing(profile_dir: Path, dry_run: bool = False) -> dict:
    """Grava ``sectionId``/``sectionName``/``sectionAuto`` no ``ui_meta["hermes-bots"]``.

    Incrementa ``_ui_meta_revisions["hermes-bots"]`` (o CAS do gateway) e escreve via
    ``utils.atomic_yaml_write``. ``dry_run`` devolve o plano sem tocar no arquivo. Pastas manuais
    (``kept-manual``) e perfis sem escopo nunca são escritos.
    """
    profile_dir = Path(profile_dir)
    if dry_run:
        plan = plan_filing(profile_dir)
        plan["aplicado"] = False
        return plan
    with _ui_meta_lock():
        plan = plan_filing(profile_dir)
        if plan["estado"] != "filed":
            plan["aplicado"] = False
            return plan
        data = _load_profile(profile_dir)
        ui_meta = data.get("ui_meta")
        ui_meta = dict(ui_meta) if isinstance(ui_meta, dict) else {}
        bots = ui_meta.get("hermes-bots")
        bots = dict(bots) if isinstance(bots, dict) else {}
        bots["sectionId"] = plan["desired_section_id"]
        bots["sectionName"] = plan["desired_section_name"]
        bots["sectionAuto"] = plan["escopo"]
        ui_meta["hermes-bots"] = bots
        data["ui_meta"] = ui_meta
        raw_revisions = data.get("_ui_meta_revisions")
        raw_revisions = raw_revisions if isinstance(raw_revisions, dict) else {}
        revisions = {str(k): max(0, int(v)) for k, v in raw_revisions.items()
                     if isinstance(v, int) and not isinstance(v, bool)}
        revisions["hermes-bots"] = revisions.get("hermes-bots", 0) + 1
        data["_ui_meta_revisions"] = revisions
        from utils import atomic_yaml_write

        atomic_yaml_write(profile_dir / "profile.yaml", data, sort_keys=False)
    plan.update(aplicado=True, sectionId=plan["desired_section_id"],
                sectionName=plan["desired_section_name"], sectionAuto=plan["escopo"])
    return plan


def _audit_state(plan: dict) -> str:
    if plan["estado"] == "unchanged":
        return "ok"
    if plan["estado"] == "kept-manual":
        return "fora"
    if plan.get("motivo") == "legado":
        return "legado"
    return "ausente"


def audit(root_profiles_dir: Path) -> list[dict]:
    """Uma linha por perfil com escopo: ``{perfil, escopo, sectionId, sectionName, estado}``.

    ``estado``: ``ok`` (pasta certa), ``ausente`` (sem pasta ou desatualizada), ``fora`` (pasta
    manual divergente) ou ``legado`` (id ``sec-…`` normalizável). Perfis sem escopo são omitidos.
    """
    rows: list[dict] = []
    try:
        entries = sorted(Path(root_profiles_dir).iterdir(), key=lambda p: p.name)
    except OSError:
        return rows
    for entry in entries:
        if entry.name.startswith(".") or not entry.is_dir():
            continue
        plan = plan_filing(entry)
        if plan["estado"] == "no-scope":
            continue
        rows.append({
            "perfil": entry.name,
            "escopo": plan["escopo"],
            "sectionId": plan["sectionId"],
            "sectionName": plan["sectionName"],
            "estado": _audit_state(plan),
        })
    return rows
