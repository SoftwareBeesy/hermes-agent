"""CARDTXT1 — ``kanban_create`` never refuses a card over its text (D-065).

The NOME/ENTREGA check is advisory only: a card born off-pattern must still be
created, exit 0 / ``ok: true``, with the warning carried in ``aviso_texto`` —
and a detector failure must not even remove the key, just omit it.
"""
from __future__ import annotations

import json

import pytest


@pytest.fixture
def create_env(monkeypatch, tmp_path):
    """Isolated board home; synthetic assignees stand in for installed profiles."""
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    from hermes_cli import profiles_run_elsewhere

    monkeypatch.setattr(profiles_run_elsewhere, "profile_exists_here", lambda name: True)
    from hermes_cli import kanban_db as kb

    kb._INITIALIZED_PATHS.clear()
    kb.init_db()


def test_off_pattern_card_is_created_and_warns(create_env):
    from hermes_cli import kanban_db as kb, kanban_db_connect as kbc
    from tools import kanban_tools as kt

    title = "[devs] Levar o fix do KEEPINST (#397) ao bundle do tenant (.144) pelo runbook"
    out = kt._handle_create({"title": title, "assignee": "peer"})
    d = json.loads(out)
    assert d["ok"] is True, d
    assert "aviso_texto" in d, d
    aviso = d["aviso_texto"]
    assert aviso["achados"] == ["nome_com_etiqueta", "nome_com_numero_de_pr", "sem_corpo"]
    assert aviso["aviso"].endswith("Nada foi recusado: o card foi criado.")
    with kbc.connect_closing() as conn:
        task = kb.get_task(conn, d["task_id"])
    assert task is not None
    assert task.title == title


def test_on_pattern_card_is_created_without_warning_key(create_env):
    from tools import kanban_tools as kt

    out = kt._handle_create({
        "title": "meStorage volta a receber atualizações",
        "assignee": "peer",
        "body": "O QUE FICA PRONTO: as correções novas voltam a chegar ao sistema de armazenamento.",
    })
    d = json.loads(out)
    assert d["ok"] is True, d
    assert "aviso_texto" not in d, d


def test_detector_failure_cannot_block_creation(create_env, monkeypatch):
    from hermes_cli import kanban_db as kb, kanban_db_connect as kbc
    from hermes_cli import card_texto
    from tools import kanban_tools as kt

    def _boom(*a, **kw):
        raise RuntimeError("detector quebrado")

    monkeypatch.setattr(card_texto, "conferir_texto_do_card", _boom)
    out = kt._handle_create({"title": "card criado mesmo com detector quebrado",
                             "assignee": "peer"})
    d = json.loads(out)
    assert d["ok"] is True, d
    assert "aviso_texto" not in d, d
    with kbc.connect_closing() as conn:
        assert kb.get_task(conn, d["task_id"]) is not None


def test_cli_create_detector_failure_still_creates_card_and_exits_0(create_env, monkeypatch, capsys):
    """CARDTXT3: the CLI create path (_cmd_create) is defended at the call site —
    a raising detector cannot escape after the card landed; it only means
    "no warning", and the command still exits 0 with no ``aviso_texto``."""
    import argparse

    from hermes_cli import kanban as k, kanban_db as kb, kanban_db_connect as kbc
    from hermes_cli import kanban_parser

    def _boom(*a, **kw):
        raise RuntimeError("detector quebrado")

    monkeypatch.setattr(k, "conferir_texto_do_card", _boom)
    parser = kanban_parser.build_parser(argparse.ArgumentParser().add_subparsers())
    args = parser.parse_args(["create", "card criado mesmo com detector quebrado",
                              "--assignee", "peer", "--json"])
    assert k._cmd_create(args) == 0
    d = json.loads(capsys.readouterr().out)
    assert d.get("id"), d
    assert "aviso_texto" not in d, d
    with kbc.connect_closing() as conn:
        task = kb.get_task(conn, d["id"])
    assert task is not None
    assert task.title == "card criado mesmo com detector quebrado"
