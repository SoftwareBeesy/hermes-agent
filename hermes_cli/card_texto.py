"""NOME/ENTREGA card-text check (D-065) — pure, fail-open, advisory only.

The card name must say what it delivers (the reader is human) and the body must
open with what becomes ready. `conferir_texto_do_card` reviews the text a card
is born with and returns ``{"achados": [...], "aviso": "<pt-BR>"}`` when it is
off-pattern, or ``None`` when it is fine. It never raises, never refuses and
never rewrites the card: creation surfaces the warning and moves on. The
``achados`` ids are the per-bot counting key — do not rename them.
"""

from __future__ import annotations

import re

NOME_MAX = 80

_RE_ETIQUETA = re.compile(r"^\s*\[[^\]]{1,40}\]")
_RE_CODIGO_CARD = re.compile(r"\bt_[0-9a-f]{8}\b")
_RE_IP = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
_RE_NUMERO_PR = re.compile(r"#\d{1,6}\b")
_RE_HEX = re.compile(r"\b[0-9a-f]{7,40}\b")
# The delivery phrase only counts when it OPENS the line: up to 3 markdown
# heading/border marks (`#`, `-`, `*`, `_`, `>`, spaces) before it and emphasis
# around it. "O que fica pronto" is unambiguous with or without the colon;
# a bare "entrega" needs the label punctuation (`:` or `.`) so prose like
# "entrega em 3 dias" keeps flagging sem_entrega. Depth-4 headings are not the
# opening header the rule asks for.
_RE_ENTREGA = re.compile(
    r"(?im)^[ \t>*_-]{0,3}#{0,3}[ \t>*_-]*"
    r"(?:o que fica pronto(?![a-z0-9])[ \t>*_:]*|entrega(?![a-z0-9])[ \t>*_]*[:.][ \t>*_:]*)"
)

ORDEM = (
    "nome_longo",
    "nome_com_etiqueta",
    "nome_com_codigo",
    "nome_com_ip",
    "nome_com_numero_de_pr",
    "nome_com_sha",
    "sem_corpo",
    "sem_entrega",
)

_DICA = {
    "nome_longo": "o nome passa de 80 caracteres",
    "nome_com_etiqueta": "o nome comeca com etiqueta entre colchetes",
    "nome_com_codigo": "o nome tem codigo de card (t_...)",
    "nome_com_ip": "o nome tem endereco IP",
    "nome_com_numero_de_pr": "o nome tem numero de PR",
    "nome_com_sha": "o nome tem pedaco de sha",
    "sem_corpo": "o card esta sem corpo",
    "sem_entrega": "o corpo nao diz o que fica pronto (linha 'O QUE FICA PRONTO:' ou 'ENTREGA:')",
}


def _tem_sha(title: str) -> bool:
    for token in _RE_HEX.findall(title):
        if any(ch.isdigit() for ch in token):
            return True
    return False


def conferir_texto_do_card(title: str, body: str | None) -> dict | None:
    """None quando esta no padrao; senao {'achados': [...], 'aviso': '...'}."""
    try:
        nome = title or ""
        corpo = body or ""
        achados = set()
        if len(nome.strip()) > NOME_MAX:
            achados.add("nome_longo")
        if _RE_ETIQUETA.match(nome):
            achados.add("nome_com_etiqueta")
        if _RE_CODIGO_CARD.search(nome):
            achados.add("nome_com_codigo")
        if _RE_IP.search(nome):
            achados.add("nome_com_ip")
        if _RE_NUMERO_PR.search(nome):
            achados.add("nome_com_numero_de_pr")
        if _tem_sha(nome):
            achados.add("nome_com_sha")
        if not corpo.strip():
            achados.add("sem_corpo")
        elif not _RE_ENTREGA.search(corpo):
            achados.add("sem_entrega")
        if not achados:
            return None
        ordenados = [a for a in ORDEM if a in achados]
        detalhe = "; ".join(_DICA[a] for a in ordenados)
        aviso = (
            "texto do card fora do padrao NOME/ENTREGA (D-065): "
            + detalhe
            + ". Corrija para o proximo card: NOME = o que muda e para quem, ate "
            + str(NOME_MAX)
            + " caracteres, sem IP, PR, sha, codigo de card ou etiqueta; primeira linha do corpo "
            "'O QUE FICA PRONTO: <o que a pessoa passa a ter ou deixa de sofrer>'. "
            "Nada foi recusado: o card foi criado."
        )
        return {"achados": ordenados, "aviso": aviso}
    except Exception:  # fail-open by design: the advisory must never block creation
        return None


def linha_de_aviso(conferencia: dict) -> str:
    return "\u26a0  " + conferencia["aviso"]
