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
