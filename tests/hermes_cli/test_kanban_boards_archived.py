"""Regressão KBNBIRTH2 A: quadro arquivado não pode esconder fila viva nem aceitar card.

Cobre o defeito medido: ``boards list`` omitia quadros arquivados mesmo com
cards vivos (ou pior, mostrava ``(empty)`` quando a leitura do DB falhava), e
``kanban create --board <arquivado>`` inseria em um quadro que o dispatcher
nunca visita. O escape explícito ``--allow-archived`` continua disponível.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from hermes_cli import kanban_boards as kbb
from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc
from hermes_cli import kanban_parser


@pytest.fixture
def fresh_home(tmp_path, monkeypatch):
    home = tmp_path / "hermes_home"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    for var in (
        "HERMES_KANBAN_DB",
        "HERMES_KANBAN_WORKSPACES_ROOT",
        "HERMES_KANBAN_HOME",
        "HERMES_KANBAN_BOARD",
    ):
        monkeypatch.delenv(var, raising=False)
    try:
        import hermes_constants

        hermes_constants._cached_default_hermes_root = None  # type: ignore[attr-defined]
    except Exception:
        pass
    kb._INITIALIZED_PATHS.clear()
    return home


def _args(*, all_boards: bool = False, as_json: bool = False) -> argparse.Namespace:
    return argparse.Namespace(all=all_boards, json=as_json)


def _create_card(board: str, title: str, *, status: str = "ready") -> str:
    with kbc.connect_closing(board=board) as conn:
        tid = kb.create_task(conn, title=title, assignee="worker")
        conn.execute("UPDATE tasks SET status = ? WHERE id = ?", (status, tid))
    return tid


def _archived_board_with(*, slug: str, live: bool = False) -> None:
    kb.create_board(slug)
    if live:
        _create_card(slug, "card vivo", status="ready")
    _create_card(slug, "card concluído", status="done")
    kb.write_board_metadata(slug, archived=True)


def test_archived_board_with_live_card_is_listed_by_default(fresh_home, capsys):
    _archived_board_with(slug="framework", live=True)

    assert kbb._cmd_boards_list(_args()) == 0
    out = capsys.readouterr().out

    assert "framework" in out
    assert "[archived]" in out
    assert "ready=1" in out
    assert "done=1" in out


def test_archived_board_without_live_card_is_hidden_unless_all(fresh_home, capsys):
    _archived_board_with(slug="infra", live=False)

    assert kbb._cmd_boards_list(_args()) == 0
    assert "infra" not in capsys.readouterr().out

    assert kbb._cmd_boards_list(_args(all_boards=True)) == 0
    out_all = capsys.readouterr().out
    assert "infra" in out_all
    assert "[archived]" in out_all


def test_json_matches_the_visible_table_set(fresh_home, capsys):
    _archived_board_with(slug="framework", live=True)
    _archived_board_with(slug="infra", live=False)

    assert kbb._cmd_boards_list(_args()) == 0
    table = capsys.readouterr().out
    assert kbb._cmd_boards_list(_args(as_json=True)) == 0
    payload = json.loads(capsys.readouterr().out)

    slugs = {entry["slug"] for entry in payload}
    assert "framework" in slugs
    assert "infra" not in slugs
    assert "framework" in table and "infra" not in table
    for entry in payload:
        assert "counts_error" in entry
        assert "live" in entry
        assert "total" in entry


def test_count_error_is_not_reported_as_empty(fresh_home, capsys, monkeypatch):
    _archived_board_with(slug="broken", live=False)

    def boom(**_kwargs):
        raise RuntimeError("db travado")

    monkeypatch.setattr(kbb.kbc, "connect_closing", boom)

    assert kbb._cmd_boards_list(_args()) == 0
    out = capsys.readouterr().out
    broken_lines = [line for line in out.splitlines() if "broken" in line]
    assert broken_lines, out
    assert "[archived]" in broken_lines[0]
    assert "contagem indisponível" in broken_lines[0]
    assert "(empty)" not in broken_lines[0]


def test_create_refuses_archived_board_and_names_the_exits(fresh_home):
    _archived_board_with(slug="old", live=True)

    with kbc.connect_closing(board="old") as conn:
        with pytest.raises(ValueError) as exc:
            kb.create_task(conn, title="novo card", assignee="worker", board="old")

    message = str(exc.value)
    assert "old" in message
    assert "arquivado" in message
    assert "invisíveis" in message
    assert "hermes kanban boards create" in message
    assert "--allow-archived" in message


def test_scoped_board_context_also_refuses_archived(fresh_home):
    _archived_board_with(slug="old", live=True)

    with kb.scoped_current_board("old"):
        with kbc.connect_closing() as conn:
            with pytest.raises(ValueError, match="arquivado"):
                kb.create_task(conn, title="novo card", assignee="worker")


def test_allow_archived_creates_the_card(fresh_home):
    _archived_board_with(slug="old", live=True)

    with kbc.connect_closing(board="old") as conn:
        tid = kb.create_task(
            conn, title="card explícito", assignee="worker", board="old", allow_archived=True,
        )
        assert kb.get_task(conn, tid) is not None

    with kbc.connect_closing() as conn:
        assert kb.get_task(conn, tid) is None


def test_create_parser_exposes_allow_archived():
    parser = argparse.ArgumentParser()
    kanban_parser.build_parser(parser.add_subparsers(dest="cmd"))
    ns = parser.parse_args(["kanban", "create", "t", "--assignee", "w", "--allow-archived"])
    assert ns.allow_archived is True
