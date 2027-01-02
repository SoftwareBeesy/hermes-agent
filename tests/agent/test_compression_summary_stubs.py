"""Oversized, reproducible tool results reach the summarizer as one-line stubs.

Only the summary-input copy changes: the transcript keeps the full body. A
``skill_view`` body, a ``search_files`` listing and a ``read_file`` of a
directory are recoverable with one call, so the summarizer gets a pointer plus
the size/count instead of thousands of characters. File reads and failures are
never stubbed, and a skill stub keeps the canonical prune marker.
"""

import json
from unittest.mock import patch

from agent.context_compressor import (
    ContextCompressor,
    _collect_ghosted_skill_names,
    _extract_pruned_skill_names,
    _skill_pruned_marker,
)
from agent.compaction.summary_ceiling import summary_input_tool_stub


def _mk_compressor(**overrides):
    kwargs = dict(
        model="test/model",
        threshold_percent=0.85,
        protect_first_n=2,
        protect_last_n=2,
        quiet_mode=True,
        tail_mode="lean",
    )
    kwargs.update(overrides)
    with patch("agent.context_compressor.get_model_context_length", return_value=100_000):
        compressor = ContextCompressor(**kwargs)
        _ = compressor.context_length
    compressor._session_id = "sess-summary-stubs"
    return compressor


def _call(turns, call_id, name, arguments, content):
    turns.append({
        "role": "assistant",
        "content": "",
        "tool_calls": [{
            "id": call_id, "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)},
        }],
    })
    turns.append({"role": "tool", "tool_call_id": call_id, "content": content})


def _turns_with_bulky_tools():
    turns = [{"role": "user", "content": "Load the skill and browse the tree."}]
    _call(
        turns, "skill", "skill_view", {"name": "huge-skill"},
        "SKILL_BODY_SECRET " * 3_000,
    )
    _call(
        turns, "search", "search_files", {"pattern": "TODO", "target": "content", "path": "src/"},
        json.dumps({"total_count": 4321, "filler": "SEARCH_BODY_SECRET " * 300}),
    )
    _call(
        turns, "dir", "read_file", {"path": "/tmp/bigdir"},
        json.dumps({"is_directory": True, "total_entries": 250, "path": "/tmp/bigdir", "filler": "DIR_BODY_SECRET " * 300}),
    )
    _call(
        turns, "file", "read_file", {"path": "notes.txt"},
        "PLAIN_FILE_SECRET " * 300,
    )
    _call(
        turns, "error", "search_files", {"pattern": "boom"},
        json.dumps({"error": "boom", "body": "ERROR_BODY_SECRET " * 300}),
    )
    return turns


def test_bulky_reproducible_results_become_one_line_stubs():
    compressor = _mk_compressor()
    turns = _turns_with_bulky_tools()
    text = "\n".join(compressor._serialize_records_for_summary(turns))

    assert "[skill_view] name=huge-skill (" in text
    assert _skill_pruned_marker("huge-skill") in text
    assert "[search_files] content search for 'TODO' in src/ -> 4321 matches" in text
    assert "[read_file] /tmp/bigdir is a directory (250 entries)" in text
    for body in ("SKILL_BODY_SECRET", "SEARCH_BODY_SECRET", "DIR_BODY_SECRET"):
        assert body not in text


def test_skill_name_stays_discoverable_after_stubbing():
    turns = _turns_with_bulky_tools()
    assert "huge-skill" in _collect_ghosted_skill_names(turns)

    text = "\n".join(_mk_compressor()._serialize_records_for_summary(turns))
    assert "huge-skill" in _extract_pruned_skill_names(text)


def test_file_reads_failures_and_archived_stubs_are_never_stubbed():
    compressor = _mk_compressor()
    turns = _turns_with_bulky_tools()
    text = "\n".join(compressor._serialize_records_for_summary(turns))
    assert "PLAIN_FILE_SECRET" in text
    assert "ERROR_BODY_SECRET" in text

    archived = "ARCHIVE_BODY_SECRET" + ("x" * 1_500) + " — full result: /home/u/.hermes/cache/pruned/abc.txt"
    assert summary_input_tool_stub("search_files", "{}", archived) is None


def test_both_lean_and_legacy_summarizer_inputs_get_the_stubs():
    turns = _turns_with_bulky_tools()
    model_text = "## Goal\nLoad the skill."
    for mode in ("lean", "legacy"):
        compressor = _mk_compressor(tail_mode=mode)
        captured = {}

        def fake_call_llm(messages, _started_at, *_args):
            captured["text"] = "\n".join(message.get("content") or "" for message in messages)
            return model_text

        with patch.object(compressor, "_call_summary_llm", side_effect=fake_call_llm):
            compressor._generate_summary(turns)

        assert "[skill_view] name=huge-skill (" in captured["text"], mode
        assert "SKILL_BODY_SECRET" not in captured["text"], mode
