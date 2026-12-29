"""Shadow gate of the fleet's teste real on ``complete_task`` — observes, never refuses.

The gate loads the framework library by path (``TESTE_REAL_MODULO``), runs
``analisar(board, task)`` and appends one diário line at ``TESTE_REAL_LOG``
(fail-open: the card always completes; the diário records what the analysis
said — passa / recusaria / erro / modulo_ausente / lento / off).
"""

import json
from pathlib import Path

import pytest

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc


@pytest.fixture
def conn(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    db_path = kb.kanban_db_path(board="default")
    kb._INITIALIZED_PATHS.discard(str(db_path.resolve()))
    kb.init_db()
    with kbc.connect() as c:
        yield c


@pytest.fixture
def diario(tmp_path, monkeypatch):
    log = tmp_path / "frota" / "guardrails" / "teste-real.jsonl"
    monkeypatch.setenv("TESTE_REAL_LOG", str(log))
    for var in (
        "TESTE_REAL_MODULO",
        "TESTE_REAL_MODO",
        "TESTE_REAL_DESLIGADO",
        "TESTE_REAL_ORCAMENTO_S",
        "TESTE_REAL_POLITICA",
    ):
        monkeypatch.delenv(var, raising=False)
    return log


def _politica(tmp_path: Path, motivo: str) -> Path:
    """politica.json where the fixture-patched Path.home() puts it."""
    path = tmp_path / ".hermes" / "frota" / "guardrails" / "politica.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"R-TESTE-REAL": motivo}), encoding="utf-8")
    return path


def _ready_task(conn) -> str:
    tid = kb.create_task(conn, title="demo", assignee="coder")
    assert kb.claim_task(conn, tid, claimer=kb._claimer_id()) is not None
    return tid


def _fake_modulo(
    tmp_path,
    *,
    veredito="passa",
    modo="sombra",
    explode=False,
    name="fake_teste_real.py",
):
    explode_src = "    raise RuntimeError('boom do teste real')\n"
    ok_src = (
        "    return {'veredito': "
        f"{veredito!r}, 'faltando': ['reexecutar o uso real'],"
        " 'ultima_acao': 'mutation em producao', 'executores': ['bot-a'],"
        " 'cobertura': 'tela'}\n"
    )
    source = (
        "import time\n"
        "def modo():\n"
        f"    return {modo!r}\n"
        "def analisar(board, task):\n" + (explode_src if explode else ok_src)
    )
    path = tmp_path / name
    path.write_text(source, encoding="utf-8")
    return path


def _linhas(diario: Path) -> list[dict]:
    if not diario.exists():
        return []
    return [
        json.loads(line)
        for line in diario.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_veredito_aponta_nao_bloqueia_e_registra_recusaria(
    conn, diario, monkeypatch, tmp_path
):
    modulo = _fake_modulo(tmp_path, veredito="aponta")
    monkeypatch.setenv("TESTE_REAL_MODULO", str(modulo))
    tid = _ready_task(conn)
    assert kb.complete_task(conn, tid, summary="pronto") is True
    assert (
        conn.execute("SELECT status FROM tasks WHERE id = ?", (tid,)).fetchone()[
            "status"
        ]
        == "done"
    )
    linhas = _linhas(diario)
    assert len(linhas) == 1
    linha = linhas[0]
    assert linha["sombra"] is True
    assert linha["veredito"] == "aponta"
    assert linha["motivo"] == "recusaria"
    assert linha["caminho"] == "encerramento"
    assert linha["task_id"] == tid
    assert linha["board"].endswith(".db")
    assert "faltando" in linha and linha["faltando"] == ["reexecutar o uso real"]


def test_veredito_passa_registra_passa(conn, diario, monkeypatch, tmp_path):
    modulo = _fake_modulo(tmp_path, veredito="passa")
    monkeypatch.setenv("TESTE_REAL_MODULO", str(modulo))
    tid = _ready_task(conn)
    assert kb.complete_task(conn, tid, summary="pronto") is True
    linhas = _linhas(diario)
    assert len(linhas) == 1
    assert linhas[0]["veredito"] == "passa"
    assert linhas[0]["motivo"] == "passa"


def test_excecao_do_modulo_nao_impede_conclusao(conn, diario, monkeypatch, tmp_path):
    modulo = _fake_modulo(tmp_path, explode=True)
    monkeypatch.setenv("TESTE_REAL_MODULO", str(modulo))
    tid = _ready_task(conn)
    assert kb.complete_task(conn, tid, summary="pronto") is True
    assert (
        conn.execute("SELECT status FROM tasks WHERE id = ?", (tid,)).fetchone()[
            "status"
        ]
        == "done"
    )
    linhas = _linhas(diario)
    assert len(linhas) == 1
    assert linhas[0]["motivo"] == "erro"
    assert linhas[0]["erro"] == "RuntimeError"
    assert linhas[0]["veredito"] is None


def test_modo_off_nao_escreve_nada(conn, diario, monkeypatch, tmp_path):
    modulo = _fake_modulo(tmp_path, veredito="aponta")
    monkeypatch.setenv("TESTE_REAL_MODULO", str(modulo))
    monkeypatch.setenv("TESTE_REAL_MODO", "off")
    tid = _ready_task(conn)
    assert kb.complete_task(conn, tid, summary="pronto") is True
    assert (
        conn.execute("SELECT status FROM tasks WHERE id = ?", (tid,)).fetchone()[
            "status"
        ]
        == "done"
    )
    assert _linhas(diario) == []


def test_modulo_ausente_registra_uma_vez(conn, diario, monkeypatch, tmp_path):
    monkeypatch.setenv("TESTE_REAL_MODULO", str(tmp_path / "nao-existe.py"))
    tid = _ready_task(conn)
    assert kb.complete_task(conn, tid, summary="pronto") is True
    tid2 = _ready_task(conn)
    assert kb.complete_task(conn, tid2, summary="pronto") is True
    linhas = _linhas(diario)
    assert len(linhas) == 1
    assert linhas[0]["motivo"] == "modulo_ausente"
    assert linhas[0]["veredito"] is None


def test_modo_off_env_biblioteca_ausente_nao_escreve_nada(
    conn, diario, monkeypatch, tmp_path
):
    monkeypatch.setenv("TESTE_REAL_MODO", "off")
    monkeypatch.setenv("TESTE_REAL_MODULO", str(tmp_path / "nao-existe.py"))
    tid = _ready_task(conn)
    assert kb.complete_task(conn, tid, summary="pronto") is True
    assert (
        conn.execute("SELECT status FROM tasks WHERE id = ?", (tid,)).fetchone()[
            "status"
        ]
        == "done"
    )
    assert _linhas(diario) == []


def test_modo_off_politica_biblioteca_ausente_nao_escreve_nada(
    conn, diario, monkeypatch, tmp_path
):
    _politica(tmp_path, "off")
    monkeypatch.setenv("TESTE_REAL_MODULO", str(tmp_path / "nao-existe.py"))
    tid = _ready_task(conn)
    assert kb.complete_task(conn, tid, summary="pronto") is True
    assert (
        conn.execute("SELECT status FROM tasks WHERE id = ?", (tid,)).fetchone()[
            "status"
        ]
        == "done"
    )
    assert _linhas(diario) == []


def test_desligado_nao_escreve_nada(conn, diario, monkeypatch, tmp_path):
    modulo = _fake_modulo(tmp_path, veredito="aponta")
    monkeypatch.setenv("TESTE_REAL_MODULO", str(modulo))
    monkeypatch.setenv("TESTE_REAL_DESLIGADO", "1")
    tid = _ready_task(conn)
    assert kb.complete_task(conn, tid, summary="pronto") is True
    assert _linhas(diario) == []


def test_conclusao_de_review_registra_caminho_revisao(
    conn, diario, monkeypatch, tmp_path
):
    modulo = _fake_modulo(tmp_path, veredito="aponta")
    monkeypatch.setenv("TESTE_REAL_MODULO", str(modulo))
    tid = _ready_task(conn)
    assert kb.request_review(conn, tid, summary="olhar", force=True) is True
    assert kb.complete_task(conn, tid) is True
    linhas = _linhas(diario)
    assert len(linhas) == 1
    assert linhas[0]["caminho"] == "revisao"
    assert linhas[0]["motivo"] == "recusaria"


def test_modo_bloqueio_registra_e_libera(conn, diario, monkeypatch, tmp_path):
    modulo = _fake_modulo(tmp_path, veredito="aponta", modo="bloqueio")
    monkeypatch.setenv("TESTE_REAL_MODULO", str(modulo))
    tid = _ready_task(conn)
    assert kb.complete_task(conn, tid, summary="pronto") is True
    assert (
        conn.execute("SELECT status FROM tasks WHERE id = ?", (tid,)).fetchone()[
            "status"
        ]
        == "done"
    )
    linhas = _linhas(diario)
    assert len(linhas) == 1
    assert linhas[0]["motivo"] == "bloqueio_pendente_de_autorizacao"
    assert linhas[0]["veredito"] == "aponta"


def test_orcamento_estourado_registra_lento_e_libera(
    conn, diario, monkeypatch, tmp_path
):
    modulo = _fake_modulo(tmp_path, veredito="passa", name="fake_lento.py")
    modulo.write_text(
        "import time\n"
        "def modo():\n"
        "    return 'sombra'\n"
        "def analisar(board, task):\n"
        "    time.sleep(0.2)\n"
        "    return {'veredito': 'passa'}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("TESTE_REAL_MODULO", str(modulo))
    monkeypatch.setenv("TESTE_REAL_ORCAMENTO_S", "0.01")
    tid = _ready_task(conn)
    assert kb.complete_task(conn, tid, summary="pronto") is True
    assert (
        conn.execute("SELECT status FROM tasks WHERE id = ?", (tid,)).fetchone()[
            "status"
        ]
        == "done"
    )
    linhas = _linhas(diario)
    assert len(linhas) == 1
    assert linhas[0]["motivo"] == "lento"
    assert linhas[0]["veredito"] is None
