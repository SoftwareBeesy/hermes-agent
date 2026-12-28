"""CARDTXT1 — the NOME/ENTREGA card-text detector against ten real fleet cards.

The fixture (tests/hermes_cli/fixtures/cardtxt1-casos.json) holds five cards
born off-pattern and five on-pattern, cut from the real boards with the
verdict preserved. Contracts checked here: the ``achados`` list comes out in
the public ORDEM order (the warning line is read by a human) and a card in
pattern yields ``None`` — the detector never refuses anything.
"""

from __future__ import annotations

import json
from pathlib import Path

from hermes_cli.card_texto import conferir_texto_do_card, linha_de_aviso

_CASOS = json.loads(
    (Path(__file__).with_name("fixtures") / "cardtxt1-casos.json").read_text(encoding="utf-8")
)


def test_ten_real_cards_verdicts_in_public_order():
    for caso in _CASOS:
        conferencia = conferir_texto_do_card(caso["title"], caso["body"])
        if caso["achados"]:
            assert conferencia is not None, caso["card"]
            assert conferencia["achados"] == caso["achados"], caso["card"]
        else:
            assert conferencia is None, caso["card"]


def test_every_warning_says_nothing_was_refused():
    for caso in _CASOS:
        conferencia = conferir_texto_do_card(caso["title"], caso["body"])
        if not conferencia:
            continue
        assert conferencia["aviso"].endswith("Nada foi recusado: o card foi criado."), caso["card"]
        assert linha_de_aviso(conferencia).startswith("⚠  "), caso["card"]


def test_entrega_rule_counts_markdown_titles_and_labels_but_not_a_loose_word():
    """CARDTXT3: a markdown title or a labeled `Entrega:`/`Entrega.` counts; the
    loose word `entrega` in prose and depth-4 headings keep flagging sem_entrega."""
    calando = (
        "## O que fica pronto: o relatorio do quadro sai em CSV assinado",
        "### O que fica pronto",
        "**O QUE FICA PRONTO:** assim que o merge entrar",
        "*_O que fica pronto_* assim que o merge entrar",
        "- o que fica pronto: o relatorio do quadro sai em CSV assinado",
        "> Entrega: PR por front",
        "**Entrega:** Run ESCUTA1 no runner",
        "**Entrega.** Run ESCUTA1 no runner",
        "_Entrega._ Run ESCUTA1 no runner",
        "Entrega. Run ESCUTA1 no runner",
    )
    for corpo in calando:
        assert conferir_texto_do_card("titulo limpo", corpo) is None, corpo

    avisando = (
        "Entrega em 3 dias depois da aprovacao do desenho",
        "entrega prevista para amanha",
        "Entregamos isso no proximo ciclo",
        "o prazo de entrega e amanha",
        "#### O que fica pronto",
    )
    for corpo in avisando:
        conferencia = conferir_texto_do_card("titulo limpo", corpo)
        assert conferencia is not None, corpo
        assert conferencia["achados"] == ["sem_entrega"], corpo
