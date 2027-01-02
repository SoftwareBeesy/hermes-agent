"""Acceptance tests for the card-as-work-state block (KANSTATE1).

The card carries its seven-field work state so a worker without history resumes
from the card. Parsing is unit-tested directly; the rest goes through the real
``build_worker_context`` surface seeded in a temp HERMES_HOME, matching the
repo's kanban test pattern (``tests/plugins/test_kanban_attachments.py``).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc
from hermes_cli.kanban_work_state import (
    CANONICAL_FIELDS,
    is_state_comment,
    missing_fields,
    parse_work_state,
    strip_work_state,
)

STATE_HEADING = "## Estado de trabalho"
SECTION_HEADING = STATE_HEADING

FIELD_VALUES = {
    "objetivo": "entregar o endpoint de pedidos",
    "aceite": "teste de aceite verde",
    "feito": "endpoint criado em api/pedidos.py",
    "próximo passo": "rodar a suíte de pedidos",
    "decisões aplicáveis": "D-003",
    "evidências": "pytest -> 7 passed",
    "bloqueio": "nada no caminho",
}


def _block(labels: dict[str, str]) -> str:
    lines = [STATE_HEADING]
    lines += [f"- {labels[field]}: {FIELD_VALUES[field]}" for field in CANONICAL_FIELDS]
    return "\n".join(lines)


@pytest.fixture
def kanban_home(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    kb._INITIALIZED_PATHS.clear()
    kb.init_db()
    return home


@pytest.fixture
def conn(kanban_home):
    connection = kbc.connect()
    try:
        yield connection
    finally:
        connection.close()


def _state_section(ctx: str) -> str:
    start = ctx.index(SECTION_HEADING)
    rest = ctx[start:]
    end = rest.find("\n## ", 1)
    return rest if end == -1 else rest[:end]


# ---------------------------------------------------------------------------
# parse_work_state
# ---------------------------------------------------------------------------


def test_parse_accepts_accent_case_and_english_aliases():
    variants = (
        {field: field for field in CANONICAL_FIELDS},
        {
            "objetivo": "Objetivo",
            "aceite": "Aceite",
            "feito": "Feito",
            "próximo passo": "proximo passo",
            "decisões aplicáveis": "decisoes aplicaveis",
            "evidências": "evidencias",
            "bloqueio": "Bloqueio",
        },
        {
            "objetivo": "goal",
            "aceite": "acceptance",
            "feito": "done",
            "próximo passo": "next step",
            "decisões aplicáveis": "decisions",
            "evidências": "evidence",
            "bloqueio": "blocker",
        },
    )
    for labels in variants:
        parsed = parse_work_state(_block(labels))
        assert parsed is not None
        assert set(parsed) == set(CANONICAL_FIELDS)
        assert parsed == FIELD_VALUES


def test_parse_returns_none_without_heading():
    body = "## Notas\n- isto: não é estado\n- outro bullet solto\n"
    assert parse_work_state(body) is None
    assert parse_work_state("") is None
    assert is_state_comment(body) is False


def test_parse_treats_empty_markers_as_present_but_empty():
    parsed = parse_work_state(f"{STATE_HEADING}\n- objetivo: nenhum\n- feito: -\n")
    assert parsed == {"objetivo": "", "feito": ""}
    assert missing_fields(parsed) == [
        "aceite",
        "próximo passo",
        "decisões aplicáveis",
        "evidências",
        "bloqueio",
    ]


# ---------------------------------------------------------------------------
# build_worker_context surface
# ---------------------------------------------------------------------------


def test_worker_context_carries_all_seven_fields(conn):
    body = _block({field: field for field in CANONICAL_FIELDS})
    task_id = kb.create_task(conn, title="retomada", body=body)
    kb.add_comment(conn, task_id, "operator", "nota normal da thread")

    ctx = kb.build_worker_context(conn, task_id)
    section = _state_section(ctx)

    positions = [section.index(f"- {field}:") for field in CANONICAL_FIELDS]
    assert positions == sorted(positions), "fields must appear in canonical order"
    for field in CANONICAL_FIELDS:
        assert f"- {field}: {FIELD_VALUES[field]}" in section
    assert ctx.index(SECTION_HEADING) < ctx.index("## Comment thread")


def test_work_state_precedes_body(conn):
    body = (
        "Contexto original do card.\n\n"
        "## Escopo\n- só y.py\n\n"
        f"{_block({field: field for field in CANONICAL_FIELDS})}\n"
    )
    task_id = kb.create_task(conn, title="ordem", body=body)
    kb.add_comment(conn, task_id, "operator", "nota normal da thread")

    ctx = kb.build_worker_context(conn, task_id)

    assert ctx.index("# Kanban task") < ctx.index(STATE_HEADING) < ctx.index("## Body")
    assert ctx.index(STATE_HEADING) < ctx.index("## Comment thread")
    assert ctx.index("## Body") < ctx.index("## Escopo")
    assert ctx.count(STATE_HEADING) == 1


def test_newest_state_comment_supersedes_body(conn):
    body = f"{STATE_HEADING}\n- feito: nada\n- objetivo: entregar\n"
    task_id = kb.create_task(conn, title="retomada", body=body)
    snapshot = (
        f"{STATE_HEADING}\n"
        "- objetivo: entregar\n"
        "- feito: contexto renderizado\n"
    )
    kb.add_comment(conn, task_id, "snap-author", snapshot)

    ctx = kb.build_worker_context(conn, task_id)
    assert "contexto renderizado" in _state_section(ctx)
    assert "nada" not in ctx
    assert ctx.count(STATE_HEADING) == 1
    assert "comment from worker `snap-author`" not in ctx


def test_missing_fields_are_named(conn):
    body = (
        f"{STATE_HEADING}\n"
        "- objetivo: entregar\n"
        "- aceite: teste verde\n"
        "- feito: nada ainda\n"
    )
    task_id = kb.create_task(conn, title="retomada", body=body)

    ctx = kb.build_worker_context(conn, task_id)
    section = _state_section(ctx)
    missing_line = next(
        line for line in section.splitlines() if line.startswith("campo ausente do snapshot:")
    )
    for missing in ("próximo passo", "decisões aplicáveis", "evidências", "bloqueio"):
        assert missing in missing_line
        assert f"- {missing}: (ausente)" in section
    for present in ("objetivo", "aceite", "feito"):
        assert present not in missing_line


def test_card_without_state_renders_unchanged(conn):
    task_id = kb.create_task(conn, title="card antigo", body="corpo sem bloco de estado")
    kb.add_comment(conn, task_id, "operator", "comentário comum")

    ctx = kb.build_worker_context(conn, task_id)
    assert "Estado de trabalho" not in ctx
    assert "## Body" in ctx
    assert "## Comment thread" in ctx
    assert "comentário comum" in ctx


# ---------------------------------------------------------------------------
# strip_work_state removes only the parsed block, never the body around it
# ---------------------------------------------------------------------------


def test_strip_work_state_keeps_text_outside_the_block(conn):
    block = _block({field: field for field in CANONICAL_FIELDS})
    paragraph = "Contexto original do card."
    bodies = {
        "top": f"{block}\n\n{paragraph}\n",
        "middle": f"Introdução.\n\n{block}\n\n{paragraph}\n",
        "end": f"{paragraph}\n\n{block}\n",
    }

    for placement, body in bodies.items():
        stripped = strip_work_state(body)
        assert paragraph in stripped, placement
        assert STATE_HEADING not in stripped, placement
        assert "- objetivo:" not in stripped, placement

    assert strip_work_state("corpo sem bloco\n") == "corpo sem bloco\n"

    task_id = kb.create_task(conn, title="retomada", body=bodies["top"])
    ctx = kb.build_worker_context(conn, task_id)
    assert paragraph in ctx
    assert ctx.count(STATE_HEADING) == 1


# ---------------------------------------------------------------------------
# the rendered section round-trips: a worker can copy it back as a comment
# ---------------------------------------------------------------------------


def test_rendered_state_section_round_trips_as_new_snapshot(conn):
    body = _block({field: field for field in CANONICAL_FIELDS})
    task_id = kb.create_task(conn, title="retomada", body=body)

    first_ctx = kb.build_worker_context(conn, task_id)
    section = _state_section(first_ctx)
    assert section.startswith(STATE_HEADING)

    kb.add_comment(conn, task_id, "copying-worker", section)
    second_ctx = kb.build_worker_context(conn, task_id)

    assert "fonte: comentário de `copying-worker`" in second_ctx
    assert second_ctx.count(STATE_HEADING) == 1
    for field in CANONICAL_FIELDS:
        assert second_ctx.count(f"- {field}:") == 1, field
