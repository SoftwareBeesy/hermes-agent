"""Shadow gate of the fleet's teste real on ``complete_task`` — observes, never refuses.

The gate loads the framework library by path (``TESTE_REAL_MODULO``), runs
``analisar(board, task)`` and appends one diário line at ``TESTE_REAL_LOG``
(fail-open: the card always completes; the diário records what the analysis
said — passa / recusaria / erro / modulo_ausente / lento / off).
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc
from hermes_cli.kanban_db_dispatch import UNVERIFIED_WORKER_FINGERPRINT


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


# Each subprocess is a fresh `hermes kanban complete`: claim a new card and
# complete it through the gate, against the shared journal.
_GATE_SUBPROCESSO = (
    "from hermes_cli import kanban_db as kb\n"
    "from hermes_cli import kanban_db_connect as kbc\n"
    "kb.init_db()\n"
    "with kbc.connect() as conn:\n"
    "    tid = kb.create_task(conn, title='demo', assignee='coder')\n"
    "    kb.claim_task(conn, tid, claimer=kb._claimer_id())\n"
    "    assert kb.complete_task(conn, tid, summary='pronto') is True\n"
)


def _rodar_gate_subprocesso(tmp_path: Path, diario: Path, modulo: Path) -> None:
    (tmp_path / ".hermes").mkdir(exist_ok=True)
    env = {
        **os.environ,
        "HERMES_HOME": str(tmp_path / ".hermes"),
        "TESTE_REAL_LOG": str(diario),
        "TESTE_REAL_MODULO": str(modulo),
        # A política da frota é por usuário; aponta para um caminho isolado
        # para o subprocesso não ler a do desenvolvedor.
        "TESTE_REAL_POLITICA": str(tmp_path / "politica-isolada.json"),
        "PYTHONPATH": str(Path(kb.__file__).resolve().parents[1]),
    }
    for var in (
        "TESTE_REAL_MODO",
        "TESTE_REAL_DESLIGADO",
        "TESTE_REAL_ORCAMENTO_S",
    ):
        env.pop(var, None)
    resultado = subprocess.run(
        [sys.executable, "-c", _GATE_SUBPROCESSO],
        check=False,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert resultado.returncode == 0, resultado.stderr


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


def test_claim_viva_live_claim_error_nao_grava_no_diario(
    conn, diario, monkeypatch, tmp_path
):
    """Sonda do revisor (F4): claim viva recusa o encerramento com
    ``LiveClaimError`` e o diário não ganha linha nenhuma — o portão analisa
    antes, mas só grava depois do commit. O caso normal (override explícito
    do operador) continua gravando exatamente uma linha."""
    modulo = _fake_modulo(tmp_path, veredito="aponta")
    monkeypatch.setenv("TESTE_REAL_MODULO", str(modulo))
    tid = _ready_task(conn)
    # A sonda: um worker VIVO dono do claim (o próprio processo de teste,
    # com fingerprint "unverified" que a vivacidade aceita).
    with kb.write_txn(conn):
        conn.execute(
            "UPDATE tasks SET worker_pid = ?, worker_started_at = ? WHERE id = ?",
            (os.getpid(), UNVERIFIED_WORKER_FINGERPRINT, tid),
        )
    with pytest.raises(kb.LiveClaimError):
        kb.complete_task(conn, tid, summary="pronto")
    # Recusado e revertido: zero linha no diário.
    assert _linhas(diario) == []
    assert (
        conn.execute("SELECT status FROM tasks WHERE id = ?", (tid,)).fetchone()[
            "status"
        ]
        == "running"
    )
    # O caso normal: o encerramento commita e UMA linha é gravada.
    assert kb.complete_task(conn, tid, summary="pronto", force=True) is True
    linhas = _linhas(diario)
    assert len(linhas) == 1
    assert linhas[0]["motivo"] == "recusaria"
    assert linhas[0]["task_id"] == tid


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


def test_import_quebrado_uma_linha_na_janela(conn, diario, monkeypatch, tmp_path):
    """Biblioteca quebrada: a falha fica em cache e o erro é uma linha por janela."""
    quebrado = tmp_path / "quebrado.py"
    cargas = tmp_path / "cargas.txt"
    quebrado.write_text(
        "import pathlib\n"
        f"_p = pathlib.Path({str(cargas)!r})\n"
        "_p.write_text(str(int(_p.read_text()) + 1) if _p.exists() else '1')\n"
        "raise RuntimeError('quebra na carga')\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("TESTE_REAL_MODULO", str(quebrado))
    tid = _ready_task(conn)
    assert kb.complete_task(conn, tid, summary="pronto") is True
    tid2 = _ready_task(conn)
    assert kb.complete_task(conn, tid2, summary="pronto") is True
    linhas = _linhas(diario)
    assert len(linhas) == 1
    assert linhas[0]["motivo"] == "erro"
    assert linhas[0]["erro"] == "RuntimeError"
    # Circuit breaker: a segunda conclusão não re-executou a biblioteca.
    assert cargas.read_text(encoding="utf-8") == "1"


def test_import_quebrado_uma_linha_entre_processos(tmp_path, diario):
    quebrado = tmp_path / "quebrado.py"
    quebrado.write_text("raise RuntimeError('quebra na carga')\n", encoding="utf-8")
    _rodar_gate_subprocesso(tmp_path, diario, quebrado)
    _rodar_gate_subprocesso(tmp_path, diario, quebrado)
    linhas = _linhas(diario)
    assert len(linhas) == 1
    assert linhas[0]["motivo"] == "erro"


def test_modulo_ausente_uma_linha_entre_processos(tmp_path, diario):
    """Cada encerramento é um processo novo: o diário guarda o último aviso."""
    modulo = tmp_path / "nao-existe.py"
    _rodar_gate_subprocesso(tmp_path, diario, modulo)
    _rodar_gate_subprocesso(tmp_path, diario, modulo)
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


def test_orcamento_corta_a_espera_de_verdade(conn, diario, monkeypatch, tmp_path):
    """O orçamento é um limite de espera real, não uma comparação pós-análise.

    A biblioteca dorme 5s — bem acima do orçamento e de qualquer folga de
    carga do runner. ``complete_task`` tem de voltar em menos de 1,5s com a
    análise abandonada (thread daemon), com motivo ``lento`` do relógio.
    """
    modulo = tmp_path / "fake_lento_5s.py"
    modulo.write_text(
        "import time\n"
        "def modo():\n"
        "    return 'sombra'\n"
        "def analisar(board, task):\n"
        "    time.sleep(5)\n"
        "    return {'veredito': 'passa'}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("TESTE_REAL_MODULO", str(modulo))
    monkeypatch.setenv("TESTE_REAL_ORCAMENTO_S", "0.05")
    tid = _ready_task(conn)
    comecou = time.monotonic()
    assert kb.complete_task(conn, tid, summary="pronto") is True
    decorrido = time.monotonic() - comecou
    assert decorrido < 1.5, f"complete_task esperou a análise: {decorrido:.2f}s"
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
    # O custo do relógio do portão, não o da análise que ficou para trás.
    assert linhas[0]["custo_ms"] < 1500


def test_canario_da_biblioteca_nao_chega_ao_diario(conn, diario, monkeypatch, tmp_path):
    """F6: campos da biblioteca passam pela lista fechada — credencial em
    ``faltando``, perfil inválido em ``executores`` e ``acoes`` não numérico
    não chegam ao diário."""
    modulo = tmp_path / "fake_vazador.py"
    modulo.write_text(
        "def modo():\n"
        "    return 'sombra'\n"
        "def analisar(board, task):\n"
        "    return {\n"
        "        'veredito': 'aponta',\n"
        "        'faltando': [\"curl -H 'Authorization: Bearer CANARIO-123'\"\n"
        "                     ' https://api.exemplo.com'],\n"
        "        'executores': ['bot-a', 'a/b c'],\n"
        "        'acoes': 'muitas',\n"
        "        'cobertura': 'tela',\n"
        "    }\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("TESTE_REAL_MODULO", str(modulo))
    tid = _ready_task(conn)
    assert kb.complete_task(conn, tid, summary="pronto") is True
    linhas = _linhas(diario)
    assert len(linhas) == 1
    linha = linhas[0]
    bruto = json.dumps(linha, ensure_ascii=False)
    assert "CANARIO-123" not in bruto
    assert "Bearer" not in bruto
    assert linha["acoes"] is None
    assert linha["executores"] == ["bot-a"]
    assert linha["cobertura"] is None
    faltando = linha["faltando"]
    assert len(faltando) == 1
    # A redação é cirúrgica: o que não é segredo continua legível.
    assert faltando[0] == "curl -H '[redigido]' https://api.exemplo.com"


def test_campos_da_biblioteca_na_lista_fechada():
    """F6, bordas dos quatro campos: formas aceitas e tudo o que cai fora."""
    # acoes: int sim (bool não é int), string numérica vira int, resto null.
    assert kb._teste_real_acoes(3) == 3
    assert kb._teste_real_acoes("7") == 7
    assert kb._teste_real_acoes(True) is None
    assert kb._teste_real_acoes(2.5) is None
    assert kb._teste_real_acoes("muitas") is None
    # executores: só o padrão, no máximo 8; não-lista vira null.
    assert kb._teste_real_executores(["bot-a", "a/b c", "x" * 65]) == ["bot-a"]
    assert len(kb._teste_real_executores([f"bot-{i}" for i in range(20)])) == 8
    assert kb._teste_real_executores("bot-a") is None
    # cobertura: só os três níveis declarados.
    assert kb._teste_real_cobertura("parcial") == "parcial"
    assert kb._teste_real_cobertura("tela") is None
    assert kb._teste_real_cobertura(None) is None
    # faltando: no máximo 8, truncado em 120 e redigido; não-lista vira null.
    assert kb._teste_real_faltando([f"item-{i}" for i in range(20)]) == [
        f"item-{i}" for i in range(8)
    ]
    assert kb._teste_real_faltando(["x" * 500]) == ["x" * 120]
    assert kb._teste_real_faltando([1, "ok", None]) == ["ok"]
    assert kb._teste_real_faltando("reexecutar") is None
    assert kb._teste_real_faltando(["senha=muito-secreta"]) == ["[redigido]"]
    assert kb._teste_real_faltando(['token="segredo"']) == ["[redigido]"]
    assert kb._teste_real_faltando(["https://user:pass@host/path"]) == [
        "https[redigido]host/path"
    ]


def test_veredito_passa_sem_producao_registra_motivo_decidido(
    conn, diario, monkeypatch, tmp_path
):
    modulo = _fake_modulo(tmp_path, veredito="passa_sem_producao")
    monkeypatch.setenv("TESTE_REAL_MODULO", str(modulo))
    tid = _ready_task(conn)
    assert kb.complete_task(conn, tid, summary="pronto") is True
    linhas = _linhas(diario)
    assert len(linhas) == 1
    assert linhas[0]["veredito"] == "passa_sem_producao"
    assert linhas[0]["motivo"] == "passa_sem_producao"
    assert linhas[0]["motivo"] != "indeterminado"


def test_motivo_do_diario_decide_todo_veredito_da_biblioteca():
    assert kb._teste_real_motivo("sombra", "passa") == "passa"
    assert kb._teste_real_motivo("sombra", "passa_sem_producao") == "passa_sem_producao"
    assert kb._teste_real_motivo("sombra", "aponta") == "recusaria"
    for fora in ("qualquer-novo", "", None):
        assert kb._teste_real_motivo("sombra", fora) == "indeterminado"
    assert (
        kb._teste_real_motivo("bloqueio", "aponta")
        == "bloqueio_pendente_de_autorizacao"
    )


def test_modulo_ausente_grava_em_maquina_recem_ligada(
    conn, diario, monkeypatch, tmp_path
):
    """monotonic() conta desde o boot: com menos que a janela de uptime o
    primeiro aviso de módulo ausente tem de sair mesmo assim."""
    monkeypatch.setenv("TESTE_REAL_MODULO", str(tmp_path / "nao-existe.py"))
    tid = _ready_task(conn)
    # Relógio de máquina recém-ligada: sempre crescente e sempre < 3600 s.
    relogio = iter(range(12_000, 99_000))
    monkeypatch.setattr(kb.time, "monotonic", lambda: next(relogio) / 1000.0)
    assert kb.complete_task(conn, tid, summary="pronto") is True
    linhas = _linhas(diario)
    assert len(linhas) == 1
    assert linhas[0]["motivo"] == "modulo_ausente"
    assert linhas[0]["veredito"] is None
