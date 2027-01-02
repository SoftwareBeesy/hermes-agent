"""Contract: the bundled github auth guide must not teach bot-unsafe credentials.

The guide ships inside the package, so every new profile is seeded from it
(``tools/skills_sync.py`` copies ``skills/`` from the project root) and
``reset_bundled_skill(name, restore=True)`` re-seeds an existing profile. A
recipe that writes gh's credential store turns a short-lived App token into the
machine's general login and breaks every shared routine that relied on it.
"""

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
AUTH_DOC = REPO / "skills" / "software-development" / "github" / "references" / "auth.md"
CREDENTIAL_STORE_WRITE = re.compile(r">\s*~?/?\.config/gh/hosts\.yml")


@pytest.fixture(scope="module")
def doc_text() -> str:
    return AUTH_DOC.read_text(encoding="utf-8")


def test_auth_doc_carries_the_fleet_rule_banner(doc_text):
    assert "Regra da frota" in doc_text


def test_auth_doc_does_not_teach_token_login(doc_text):
    assert "auth login --with-token" not in doc_text


def test_auth_doc_does_not_write_the_credential_store(doc_text):
    offenders = [ln for ln in doc_text.splitlines() if CREDENTIAL_STORE_WRITE.search(ln)]
    assert offenders == []
