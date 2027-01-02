"""``commands.catalog`` carries ``desktop.slash_menu`` as ``menu`` without touching discovery.

The curated menu is user config for the desktop's bare-``/`` popover: it must reflect the file
order and descriptions, normalize the shape, drop bad rows and never break the catalog. Nothing
is filtered from ``pairs``/``skills`` — search and the TUI still see everything.
"""
from importlib import import_module
from types import SimpleNamespace

from tui_gateway.command_discovery import command_catalog

_SIX = [
    {"command": "/premium", "description": "Conversa em Sonnet que consulta o Opus só quando você pede"},
    {"command": "/deliberar", "description": "Debate com réplica e juiz entre os modelos"},
    {"command": "/btw", "description": "Pergunta rápida sem sair da conversa"},
    {"command": "/stop", "description": "Para o que o bot está fazendo agora"},
    {"command": "/compress", "description": "Resume a conversa para gastar menos contexto"},
    {"command": "/new", "description": "Começa uma conversa nova"},
]


def _catalog(desktop=..., *, absent=False):
    config = {} if absent else {"desktop": desktop}
    stubs = {
        "hermes_cli.plugins": SimpleNamespace(get_plugin_commands=dict),
        "agent.skill_commands": SimpleNamespace(
            get_interactive_skill_commands=lambda: {"/skill-a": {"description": "A", "name": "skill-a"}}),
    }
    return command_catalog(load_cfg=lambda: config, module_loader=lambda name: stubs.get(name) or import_module(name))


def test_six_entries_keep_file_order_and_descriptions():
    result = _catalog({"slash_menu": _SIX})
    assert result["menu"] == [[row["command"], row["description"]] for row in _SIX]
    # Additive: a curated menu never removes anything search or the TUI rely on.
    assert result["pairs"]
    assert "/skill-a" in result["skills"]


def test_a_bare_string_entry_has_an_empty_description():
    assert _catalog({"slash_menu": ["/help"]})["menu"] == [["/help", ""]]


def test_a_missing_leading_slash_is_added():
    assert _catalog({"slash_menu": [{"command": "premium"}]})["menu"] == [["/premium", ""]]


def test_duplicates_and_malformed_entries_are_dropped():
    menu = _catalog({"slash_menu": [
        {"command": "/new", "description": "first"},
        {"command": "new", "description": "duplicate case-insensitively"},
        {"description": "no command"},
        42,
        {"command": "/x", "description": 5},
        "/stop",
    ]})["menu"]
    assert menu == [["/new", "first"], ["/stop", ""]]


def test_an_absent_key_is_an_empty_menu():
    assert _catalog(absent=True)["menu"] == []


class _QuaseDict:
    """Tem .get() como um dict teria — só a guarda de tipo impede o menu."""

    def get(self, key, default=None):
        if key == "slash_menu":
            return [{"command": "/fantasma", "description": "não deveria aparecer"}]
        return default


def test_a_desktop_lookalike_with_get_cannot_inject_a_menu():
    """A guarda ``isinstance(desktop, dict)`` é o que barra o sósia; sem ela o
    ``.get()`` entregaria a entrada e o menu apareceria."""
    result = _catalog(_QuaseDict())

    assert result["menu"] == []
    # Additive: a guarda rejeita o menu e NÃO derruba o resto do catálogo.
    assert result["pairs"]
    assert "/skill-a" in result["skills"]


def test_a_non_dict_desktop_leaves_the_catalog_complete():
    result = _catalog("lixo")
    assert result["menu"] == []
    # The menu is additive: discovery still lists registry commands and skills.
    assert result["pairs"]
    assert "/skill-a" in result["skills"]


def test_empty_and_blank_commands_are_dropped_instead_of_becoming_a_bare_slash():
    menu = _catalog({"slash_menu": [
        {"command": ""},
        "",
        "   ",
        {"command": " \t "},
        {"command": "/stop", "description": "Para o que o bot está fazendo agora"},
    ]})["menu"]

    assert menu == [["/stop", "Para o que o bot está fazendo agora"]]
    assert ["/", ""] not in menu


def test_a_non_list_slash_menu_leaves_the_catalog_complete():
    result = _catalog({"slash_menu": "lixo"})
    assert result["menu"] == []
    # The menu is additive: discovery still lists registry commands and skills.
    assert result["pairs"]
    assert "/skill-a" in result["skills"]


def test_the_menu_is_capped_at_the_first_thirty_entries_in_file_order():
    entries = [f"/cmd-{i}" for i in range(1, 32)]
    menu = _catalog({"slash_menu": entries})["menu"]
    assert menu == [[command, ""] for command in entries[:30]]
