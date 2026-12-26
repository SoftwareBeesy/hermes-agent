"""A card whose completion contract names a PR was unreachable by the worker.

``kanban_complete`` advertised ``metadata`` as a bare object (no ``properties``), so the
model finished with ``{}``, ``published_pr`` never reached the handler, and the
``pr_acceptance`` gate answered ``classification='missing'`` on nine consecutive calls.
The parameter must declare the keys the tool description asks for.
"""
from __future__ import annotations

from tools import kanban_tools_schemas as kts

PUBLISHED_PR = "https://github.com/SoftwareBeesy/work-GF-meOffice/pull/302"


def _metadata_prop(schema: dict) -> dict:
    return schema["parameters"]["properties"]["metadata"]


def test_complete_metadata_declares_published_pr():
    prop = _metadata_prop(kts.KANBAN_COMPLETE_SCHEMA)
    assert prop["type"] == "object"
    assert prop.get("additionalProperties") is True
    assert "published_pr" in prop["properties"]
    assert prop["properties"]["published_pr"]["type"] == "string"
    assert "contract" in prop["properties"]["published_pr"]["description"]


def test_complete_metadata_declares_the_documented_facts():
    props = set(_metadata_prop(kts.KANBAN_COMPLETE_SCHEMA)["properties"])
    assert props == {"published_pr", "changed_files", "tests_run",
                     "commit", "findings", "decisions"}


def test_request_review_metadata_uses_the_same_declaration():
    complete = _metadata_prop(kts.KANBAN_COMPLETE_SCHEMA)
    review = _metadata_prop(kts.KANBAN_REQUEST_REVIEW_SCHEMA)
    assert review.get("additionalProperties") is True
    assert set(review["properties"]) == set(complete["properties"])


def test_published_pr_survives_the_handler_path():
    """Nada entre o schema e o handler pode descartar ``published_pr``."""
    from tools import kanban_tools as kt

    metadata = {"published_pr": PUBLISHED_PR, "changed_files": ["tools/x.py"],
                "tests_run": 4}
    kt._require_dict_metadata(metadata)          # não levanta
    out = kt._redact_metadata(dict(metadata))    # não filtra chaves
    assert out["published_pr"] == PUBLISHED_PR
    assert out["changed_files"] == ["tools/x.py"]
    assert out["tests_run"] == 4


def test_published_pr_binds_the_contract(monkeypatch, tmp_path):
    """O elo medido: ``prepare_acceptance`` casa ``metadata.published_pr`` com o
    contrato ``OWNER/REPO`` e reescreve o contrato para a URL do PR."""
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / ".hermes"))
    from pathlib import Path as _Path
    monkeypatch.setattr(_Path, "home", lambda: tmp_path)

    from hermes_cli import kanban_db as kb
    from hermes_cli import kanban_db_connect as kbc
    from hermes_cli import kanban_pr_acceptance_store as store

    kb._INITIALIZED_PATHS.clear()
    kb.init_db()
    conn = kbc.connect()
    try:
        tid = kb.create_task(conn, title="pr-card", assignee="test-worker",
                             completion_contract="SoftwareBeesy/work-GF-meOffice")
        kb.claim_task(conn, tid)
        run_id = kb._current_run_id(conn, tid)
        # Não exercita a rede: só prova que a URL sai do metadata e chega ao contrato.
        seen = {}

        def _stub(contract, published_pr, assignee=None, **kwargs):
            seen.update({"contract": contract, "published_pr": published_pr,
                         "assignee": assignee, **kwargs})
            return {"ok": True, "classification": "accepted",
                    "head_sha": None, "pr_url": published_pr,
                    "checks": [], "detail": ""}

        monkeypatch.setattr(store, "collect_acceptance", _stub)
        snapshot, receipt = store.prepare_acceptance(
            conn, tid, run_id, {"published_pr": PUBLISHED_PR})
        assert receipt["ok"] is True
        assert receipt["pr_url"] == PUBLISHED_PR
        contract = conn.execute(
            "SELECT completion_contract FROM tasks WHERE id=?", (tid,)).fetchone()[0]
        assert contract == PUBLISHED_PR
        assert "waiver" in seen and seen["waiver"] is None
    finally:
        conn.close()
