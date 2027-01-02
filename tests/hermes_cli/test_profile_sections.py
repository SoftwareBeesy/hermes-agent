"""A pasta do bot nasce do ``## Escopo`` do SOUL (``hermes_cli.profile_sections``).

Cobre a regra pura (parse, ids/nomes canônicos, fallback de repo) e os dois lados do filing:
o gancho de ``create_profile`` e o plano que nunca sobrescreve uma pasta escolhida à mão.
"""

from __future__ import annotations

from pathlib import Path

import hermes_yaml as yaml
import pytest

import hermes_constants
from hermes_cli import profile_sections as sections
from hermes_cli.profiles import create_profile

SCOPE_SUITE = """# Bot

## Escopo

- suite: atende-paco (board atende-paco)

## Outra

- suite: ignorada
"""


@pytest.fixture()
def home(tmp_path, monkeypatch):
    root = tmp_path / ".hermes"
    root.mkdir()
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("HERMES_HOME", str(root))
    monkeypatch.setattr(hermes_constants, "_default_hermes_root_memo", None)
    return root


def _profile_yaml(profile_dir: Path) -> dict:
    return yaml.safe_load((profile_dir / "profile.yaml").read_text(encoding="utf-8")) or {}


def _bots(profile_dir: Path) -> dict:
    return (_profile_yaml(profile_dir).get("ui_meta") or {}).get("hermes-bots") or {}


def _write_soul(profile_dir: Path, text: str) -> None:
    (profile_dir / "SOUL.md").write_text(text, encoding="utf-8")


def _write_bots(profile_dir: Path, **bots) -> None:
    data = _profile_yaml(profile_dir)
    ui_meta = data.get("ui_meta") if isinstance(data.get("ui_meta"), dict) else {}
    ui_meta["hermes-bots"] = {**(ui_meta.get("hermes-bots") or {}), **bots}
    data["ui_meta"] = ui_meta
    (profile_dir / "profile.yaml").write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


class TestParseScope:
    def test_suite_with_parenthesised_annotation(self):
        text = "## Escopo\n- suite: atende-paco (board atende-paco)\n"
        assert sections.parse_scope(text)["suite"] == "atende-paco"

    def test_dash_value_is_absent(self):
        assert sections.parse_scope("## Escopo\n- suite: —\n") == {"suite": None, "repo": None}

    def test_repo_is_the_fallback(self):
        scope = sections.parse_scope("## Escopo\n- repo: SoftwareBeesy/beesy-bee\n")
        assert scope == {"suite": None, "repo": "SoftwareBeesy/beesy-bee"}

    def test_only_the_scope_section_counts(self):
        assert sections.parse_scope(SCOPE_SUITE)["suite"] == "atende-paco"


class TestCanonicalSections:
    def test_suite_id_and_label(self):
        assert sections.section_for_suite("atende-paco") == ("suite-atende-paco", "Atende Paco")
        assert sections.section_for_suite("beesy") == ("suite-beesy", "bee.fabric")
        assert sections.section_for_suite("nova suite") == ("suite-nova-suite", "Nova Suite")

    def test_repo_id_and_name(self):
        assert sections.section_for_repo("SoftwareBeesy/beesy-bee") == ("repo-beesy-bee", "beesy-bee")


class TestCreateProfileFilesTheScope:
    def test_new_profile_is_filed_without_a_click(self, home):
        profile_dir = create_profile("atende", no_alias=True, no_skills=True, soul=SCOPE_SUITE)

        bots = _bots(profile_dir)
        assert bots["sectionId"] == "suite-atende-paco"
        assert bots["sectionName"] == "Atende Paco"
        assert bots["sectionAuto"] == "suite:atende-paco"

    def test_repo_scope_files_under_the_repo_folder(self, home):
        soul = "## Escopo\n- repo: SoftwareBeesy/beesy-bee\n"
        profile_dir = create_profile("beesy", no_alias=True, no_skills=True, soul=soul)

        bots = _bots(profile_dir)
        assert (bots["sectionId"], bots["sectionName"]) == ("repo-beesy-bee", "beesy-bee")


class TestApplyFiling:
    def _profile(self, home, soul=SCOPE_SUITE):
        return create_profile("bot", no_alias=True, no_skills=True, soul=soul)

    def test_changed_scope_refiles_the_previous_auto_folder(self, home):
        profile_dir = self._profile(home)
        _write_soul(profile_dir, "## Escopo\n- suite: falepaco\n")

        plan = sections.plan_filing(profile_dir)
        assert (plan["estado"], plan["motivo"]) == ("filed", "escopo")
        sections.apply_filing(profile_dir)
        assert _bots(profile_dir)["sectionId"] == "suite-falepaco"
        assert sections.plan_filing(profile_dir)["estado"] == "unchanged"

    def test_manual_folder_is_never_overwritten_and_reads_as_outside(self, home):
        profile_dir = self._profile(home)
        _write_bots(profile_dir, sectionId="suite-clients", sectionName="Clients", sectionAuto=None)

        plan = sections.plan_filing(profile_dir)
        assert plan["estado"] == "kept-manual"
        sections.apply_filing(profile_dir)
        assert _bots(profile_dir)["sectionId"] == "suite-clients"

        rows = sections.audit(home / "profiles")
        assert [(r["perfil"], r["estado"]) for r in rows] == [("bot", "fora")]

    def test_legacy_random_id_with_canonical_name_normalizes(self, home):
        profile_dir = self._profile(home)
        _write_bots(profile_dir, sectionId="sec-abcd-1234", sectionName="atende paco", sectionAuto=None)

        plan = sections.plan_filing(profile_dir)
        assert (plan["estado"], plan["motivo"]) == ("filed", "legado")
        sections.apply_filing(profile_dir)
        assert _bots(profile_dir)["sectionId"] == "suite-atende-paco"

    def test_missing_folder_is_audited_and_fixed(self, home):
        profile_dir = self._profile(home)
        _write_bots(profile_dir, sectionId=None, sectionName=None, sectionAuto=None)

        rows = sections.audit(home / "profiles")
        assert [r["estado"] for r in rows] == ["ausente"]
        sections.apply_filing(profile_dir)
        assert [r["estado"] for r in sections.audit(home / "profiles")] == ["ok"]
