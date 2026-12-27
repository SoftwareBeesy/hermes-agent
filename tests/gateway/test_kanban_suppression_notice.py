"""The stuck-dispatcher notice names the held cards (DSPGATE1/R3)."""

from __future__ import annotations

from hermes_cli.kanban_db_dispatch import DispatchResult, describe_suppression


def test_names_card_ids_per_reason_in_queue_order():
    res = DispatchResult(
        respawn_guarded=[
            ("t_a", "active_pr"),
            ("t_b", "recent_success"),
            ("t_c", "active_pr"),
        ],
        rate_limited=["t_d"],
        skipped_nonspawnable=["t_e", "t_f"],
        skipped_locked=True,
        memory_pressure="critical",
    )
    text = describe_suppression([res])
    assert "active_pr=2 (t_a, t_c)" in text
    assert "recent_success=1 (t_b)" in text
    assert "rate_limited=1 (t_d)" in text
    assert "nonspawnable=2 (t_e, t_f)" in text
    assert "skipped_locked=1" in text
    assert "memory_pressure=critical" in text


def test_caps_ids_at_five_and_reports_the_remainder():
    res = DispatchResult(skipped_nonspawnable=[f"t_{i:02d}" for i in range(7)])
    text = describe_suppression([res])
    assert "nonspawnable=7 (t_00, t_01, t_02, t_03, t_04, +2)" in text


def test_empty_results_are_an_empty_notice():
    assert describe_suppression([]) == ""
    assert describe_suppression([None]) == ""


def test_ids_from_every_tick_are_ordered_as_delivered():
    first = DispatchResult(skipped_nonspawnable=["t_a"])
    second = DispatchResult(skipped_nonspawnable=["t_b"])
    assert describe_suppression([first, second]) == "nonspawnable=2 (t_a, t_b)"
