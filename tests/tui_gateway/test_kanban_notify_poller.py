"""Tests for the TUI-side kanban notification poller (issue #59890).

``kanban_create`` auto-subscribes TUI/desktop sessions with
``platform="tui"`` / ``chat_id=HERMES_SESSION_KEY``, but no component ever
read those rows back: the gateway notifier skips them (no "tui" messaging
adapter) and the TUI notification poller only watched process completions.
``last_event_id`` stayed 0 forever and no notification was ever delivered.

These tests cover the delivery half that now lives in tui_gateway/server.py:
``_collect_kanban_notifications`` (cursor claim + formatting + archive-only
unsubscribe) and ``_format_kanban_event_text``.
"""

from types import SimpleNamespace
from unittest.mock import patch

from hermes_cli import kanban_db as kb
from hermes_cli import kanban_db_connect as kbc
from hermes_cli import kanban_db_notify as kbn
from hermes_cli import projects_db as pdb
from tui_gateway.server import (
    _collect_kanban_notifications,
    _format_kanban_event_text,
)

SESSION_KEY = "tui-session-key-1"


def _session(key: str = SESSION_KEY) -> dict:
    return {"session_key": key}


def _create_subscribed_task(*, chat_id: str = SESSION_KEY, platform: str = "tui"):
    conn = kbc.connect()
    try:
        tid = kb.create_task(conn, title="notify tui", assignee="worker")
        kbn.add_notify_sub(conn, task_id=tid, platform=platform, chat_id=chat_id)
        return tid
    finally:
        conn.close()


def _complete(tid: str, summary: str = "all done") -> None:
    conn = kbc.connect()
    try:
        kb.complete_task(conn, tid, summary=summary)
    finally:
        conn.close()


def _sub_rows(tid: str) -> list:
    conn = kbc.connect()
    try:
        return kbn.list_notify_subs(conn, task_id=tid)
    finally:
        conn.close()


class TestCollectKanbanNotifications:
    def test_zero_sub_board_is_never_opened_writable(self):
        conn = kbc.connect()
        conn.close()
        kb.create_board("second-board")

        with patch.object(kbc, "connect", wraps=kbc.connect) as spy_connect:
            texts = _collect_kanban_notifications(_session())

        assert texts == []
        spy_connect.assert_not_called()

    def test_done_reopen_notifies_once_per_event_until_archive(self):
        tid = _create_subscribed_task()
        _complete(tid, summary="shipped the fix")

        first = _collect_kanban_notifications(_session())

        assert len(first) == 1
        assert tid in first[0]
        assert "done" in first[0]
        assert "shipped the fix" in first[0]
        rows = _sub_rows(tid)
        assert len(rows) == 1, "done must retain the originating session"
        first_cursor = rows[0]["last_event_id"]

        # The retained subscription must not replay the completed event.
        assert _collect_kanban_notifications(_session()) == []

        conn = kbc.connect()
        try:
            with kb.write_txn(conn):
                conn.execute(
                    "UPDATE tasks SET status = 'ready' WHERE id = ?", (tid,)
                )
                kb._append_event(conn, tid, "status", {"status": "ready"})
            assert kb.complete_task(conn, tid, summary="review corrections")
        finally:
            conn.close()

        reopened = _collect_kanban_notifications(_session())

        assert len(reopened) == 2
        assert "ready" in reopened[0]
        assert "review corrections" in reopened[1]
        rows = _sub_rows(tid)
        assert len(rows) == 1
        assert rows[0]["chat_id"] == SESSION_KEY
        assert rows[0]["last_event_id"] > first_cursor
        assert _collect_kanban_notifications(_session()) == []

        conn = kbc.connect()
        try:
            assert kb.archive_task(conn, tid)
        finally:
            conn.close()

        # Archive is notification-terminal and removes the retained route.
        assert _collect_kanban_notifications(_session()) == []
        assert _sub_rows(tid) == []

    def test_matching_tui_sub_delivers_and_advances_cursor(self):
        tid = _create_subscribed_task()
        pre_cursor = _sub_rows(tid)[0]["last_event_id"]
        conn = kbc.connect()
        try:
            kb.block_task(conn, tid, reason="waiting on review")
        finally:
            conn.close()

        with patch.object(kbc, "connect", wraps=kbc.connect) as spy_connect:
            first = _collect_kanban_notifications(_session())
            second = _collect_kanban_notifications(_session())

        assert len(first) == 1
        assert "blocked" in first[0]
        assert "waiting on review" in first[0]
        assert second == []
        assert spy_connect.called
        # Blocked is not a final status -> subscription stays alive so a
        # respawned task's next terminal event still reaches the user.
        rows = _sub_rows(tid)
        assert len(rows) == 1
        assert rows[0]["last_event_id"] > pre_cursor

    def test_non_tui_subscription_does_not_open_board_writable(self):
        tid = _create_subscribed_task(platform="telegram", chat_id="chat-1")
        # New subs start caught up at creation time (issue #29905); record the
        # pre-completion cursors so we can assert they were never claimed.
        pre_cursor = _sub_rows(tid)[0]["last_event_id"]
        _complete(tid)

        with patch.object(kbc, "connect", wraps=kbc.connect) as spy_connect:
            texts = _collect_kanban_notifications(_session())

        assert texts == []
        spy_connect.assert_not_called()
        rows = _sub_rows(tid)
        assert len(rows) == 1
        assert rows[0]["last_event_id"] == pre_cursor

    def test_other_tui_session_does_not_open_board_writable(self):
        tid = _create_subscribed_task(chat_id="some-other-session")
        pre_cursor = _sub_rows(tid)[0]["last_event_id"]
        _complete(tid)

        with patch.object(kbc, "connect", wraps=kbc.connect) as spy_connect:
            texts = _collect_kanban_notifications(_session())

        assert texts == []
        spy_connect.assert_not_called()
        rows = _sub_rows(tid)
        assert len(rows) == 1
        assert rows[0]["last_event_id"] == pre_cursor

    def test_probe_error_falls_back_to_writable_delivery(self, monkeypatch):
        tid = _create_subscribed_task()
        _complete(tid, summary="fallback delivery")

        def fail_probe(*args, **kwargs):
            raise OSError("probe unavailable")

        monkeypatch.setattr(kbn, "count_notify_subs", fail_probe)
        with patch.object(kbc, "connect", wraps=kbc.connect) as spy_connect:
            texts = _collect_kanban_notifications(_session())

        assert len(texts) == 1
        assert tid in texts[0]
        spy_connect.assert_called_once()

    def test_no_session_key_is_a_noop(self):
        tid = _create_subscribed_task()
        _complete(tid)

        assert _collect_kanban_notifications({"session_key": ""}) == []
        assert _collect_kanban_notifications({"session_key": None}) == []
        assert len(_sub_rows(tid)) == 1

    def test_profile_scoped_session_reads_the_shared_board(self, tmp_path):
        """The kanban board is shared across profiles BY DESIGN (see the
        hermes_cli/kanban_db.py module docstring): ``kanban_home()`` anchors on
        ``get_default_hermes_root()``, which resolves the process env and
        ignores context-local profile overrides. A Desktop session bound to a
        non-launch profile (``session["profile_home"]``) must therefore still
        have its subscription claimed from the one shared board — the poller
        needs no per-profile home binding.
        """
        from hermes_constants import (
            reset_hermes_home_override,
            set_hermes_home_override,
        )

        tid = _create_subscribed_task()
        _complete(tid, summary="cross-profile delivery")

        other_profile_home = tmp_path / "profiles" / "reviewer"
        other_profile_home.mkdir(parents=True)
        session = {
            "session_key": SESSION_KEY,
            "profile_home": str(other_profile_home),
        }
        # Simulate the strictest case: a context-local profile override is
        # active while the poller collects (as a profile-bound RPC would set).
        token = set_hermes_home_override(str(other_profile_home))
        try:
            texts = _collect_kanban_notifications(session)
        finally:
            reset_hermes_home_override(token)

        assert len(texts) == 1
        assert tid in texts[0]
        assert "cross-profile delivery" in texts[0]
        # Completion is reversible, so the shared-board subscription remains
        # owned by this exact Desktop session until the task is archived.
        rows = _sub_rows(tid)
        assert len(rows) == 1
        assert rows[0]["chat_id"] == SESSION_KEY


class TestFormatKanbanEventText:
    SUB = {"task_id": "t_abc123"}
    TASK = SimpleNamespace(title="build the thing", assignee="worker", result=None)

    def test_silent_kinds_return_none(self):
        for kind in ("archived", "unblocked"):
            ev = SimpleNamespace(kind=kind, payload={})
            assert _format_kanban_event_text(self.SUB, self.TASK, ev, "main") is None


    def test_timed_out_with_bad_payload_does_not_raise(self):
        ev = SimpleNamespace(kind="timed_out", payload={"limit_seconds": "not-a-number"})
        text = _format_kanban_event_text(self.SUB, self.TASK, ev, "")
        assert "timed out" in text


class TestNotificationPollerLoopKanbanWiring:
    """Drive a real TUI subscription through ``_notification_poller_loop``.

    Covers the wiring above ``_collect_kanban_notifications``: status.update
    emission, agent-turn dispatch when the session is idle, and the
    busy-session pending buffer that flushes once the session goes idle.
    """

    def _start_poller(self, session: dict, monkeypatch):
        import threading
        from tui_gateway import server

        emits: list = []
        submits: list = []
        monkeypatch.setattr(server, "_KANBAN_POLL_SECONDS", 0.01)
        monkeypatch.setattr(
            server, "_emit", lambda event, sid, payload=None: emits.append((event, payload))
        )
        def accept(rid, sid, sess, text):
            # Model execution is replaced, including its concrete admission receipt.
            server._emit("message.start", sid)
            submits.append(text)
            return True
        monkeypatch.setattr(server, "_run_prompt_submit", accept)
        stop = threading.Event()
        thread = threading.Thread(
            target=server._notification_poller_loop,
            args=(stop, "sid-poller-test", session),
            daemon=True,
        )
        thread.start()
        return stop, thread, emits, submits

    @staticmethod
    def _wait_for(predicate, timeout: float = 5.0) -> bool:
        import time as _time

        deadline = _time.monotonic() + timeout
        while _time.monotonic() < deadline:
            if predicate():
                return True
            _time.sleep(0.02)
        return False

    def _poller_session(self, *, running: bool = False) -> dict:
        import threading

        return {
            "session_key": SESSION_KEY,
            "history_lock": threading.Lock(),
            "running": running,
        }

    def test_idle_session_gets_status_update_and_agent_turn(self, monkeypatch):
        tid = _create_subscribed_task()
        _complete(tid, summary="poller e2e done")
        session = self._poller_session(running=False)

        stop, thread, emits, submits = self._start_poller(session, monkeypatch)
        try:
            assert self._wait_for(lambda: submits), "agent turn was never dispatched"
        finally:
            stop.set()
            thread.join(timeout=5)

        status_texts = [p["text"] for e, p in emits if e == "status.update" and p]
        assert any(tid in t for t in status_texts), status_texts
        assert any(e == "message.start" for e, _ in emits)
        assert any(tid in text for text in submits), submits
        assert session["running"] is True  # poller claimed the turn
        assert not session.get("_kanban_pending")

    def test_busy_session_buffers_then_flushes_when_idle(self, monkeypatch):
        tid = _create_subscribed_task()
        _complete(tid, summary="buffered while busy")
        session = self._poller_session(running=True)

        stop, thread, emits, submits = self._start_poller(session, monkeypatch)
        try:
            # Busy: the status line appears and the event is buffered, but no
            # agent turn is dispatched while another turn is running.
            assert self._wait_for(
                lambda: any(e == "status.update" for e, _ in emits)
                and session.get("_kanban_pending")
            )
            assert not submits

            with session["history_lock"]:
                session["running"] = False

            assert self._wait_for(lambda: submits), "pending batch never flushed"
        finally:
            stop.set()
            thread.join(timeout=5)

        assert any(tid in text for text in submits), submits
        assert session["_kanban_pending"] == []
        assert session["running"] is True


class TestProjectBoardWall:
    """A project tab's cwd narrows delivery to the project's linked board."""

    @staticmethod
    def _create_on(board: str, title: str) -> str:
        conn = kbc.connect(board=board)
        try:
            tid = kb.create_task(conn, title=title, assignee="worker")
            kbn.add_notify_sub(conn, task_id=tid, platform="tui", chat_id=SESSION_KEY)
            return tid
        finally:
            conn.close()

    @staticmethod
    def _complete_on(board: str, tid: str, summary: str) -> None:
        conn = kbc.connect(board=board)
        try:
            kb.complete_task(conn, tid, summary=summary)
        finally:
            conn.close()

    @staticmethod
    def _project(tmp_path, *, name: str, board_slug):
        path = tmp_path / name.lower()
        path.mkdir()
        with pdb.connect_closing() as conn:
            pdb.create_project(conn, name=name, primary_path=str(path), board_slug=board_slug)
        return str(path)

    def test_only_the_linked_board_is_delivered(self, tmp_path):
        kb.create_board("wall-alpha")
        kb.create_board("wall-beta")
        alpha = self._create_on("wall-alpha", "alpha event")
        beta = self._create_on("wall-beta", "beta event")
        self._complete_on("wall-alpha", alpha, "alpha summary")
        self._complete_on("wall-beta", beta, "beta summary")
        cwd = self._project(tmp_path, name="Alpha", board_slug="wall-alpha")

        texts = _collect_kanban_notifications({"session_key": SESSION_KEY, "cwd": cwd})

        joined = "\n".join(str(t) for t in texts)
        assert alpha in joined
        assert "alpha summary" in joined
        assert beta not in joined
        assert "beta summary" not in joined

    def test_project_without_a_board_stays_on_default_board(self, tmp_path):
        kb.create_board("free-alpha")
        kb.create_board("free-beta")
        default = self._create_on(kb.DEFAULT_BOARD, "default event")
        alpha = self._create_on("free-alpha", "free alpha")
        beta = self._create_on("free-beta", "free beta")
        self._complete_on(kb.DEFAULT_BOARD, default, "default summary")
        self._complete_on("free-alpha", alpha, "free alpha summary")
        self._complete_on("free-beta", beta, "free beta summary")
        cwd = self._project(tmp_path, name="Unlinked", board_slug=None)

        texts = _collect_kanban_notifications({"session_key": SESSION_KEY, "cwd": cwd})

        joined = "\n".join(str(t) for t in texts)
        assert default in joined
        assert "default summary" in joined
        assert alpha not in joined
        assert beta not in joined

    def test_uppercase_linked_board_slug_still_delivers_that_board(self, tmp_path):
        kb.create_board("wall-upper")
        kb.create_board("other-upper")
        linked = self._create_on("wall-upper", "linked event")
        other = self._create_on("other-upper", "other event")
        self._complete_on("wall-upper", linked, "linked summary")
        self._complete_on("other-upper", other, "other summary")
        cwd = self._project(tmp_path, name="Upper", board_slug="wall-upper")
        with pdb.connect_closing() as conn:
            conn.execute("UPDATE projects SET board_slug = ' WALL-UPPER ' WHERE primary_path = ?", (cwd,))
            conn.commit()

        texts = _collect_kanban_notifications({"session_key": SESSION_KEY, "cwd": cwd})

        joined = "\n".join(str(t) for t in texts)
        assert linked in joined
        assert "linked summary" in joined
        assert other not in joined

    def test_scope_false_delivers_all_boards(self, tmp_path):
        from hermes_constants import get_hermes_home

        home = get_hermes_home()
        home.mkdir(parents=True, exist_ok=True)
        (home / "config.yaml").write_text(
            "kanban:\n  project_board_scope: false\n", encoding="utf-8"
        )
        kb.create_board("off-alpha")
        kb.create_board("off-beta")
        alpha = self._create_on("off-alpha", "off alpha")
        beta = self._create_on("off-beta", "off beta")
        self._complete_on("off-alpha", alpha, "off alpha summary")
        self._complete_on("off-beta", beta, "off beta summary")
        cwd = self._project(tmp_path, name="Alpha", board_slug="off-alpha")

        texts = _collect_kanban_notifications({"session_key": SESSION_KEY, "cwd": cwd})

        joined = "\n".join(str(t) for t in texts)
        assert alpha in joined
        assert "off alpha summary" in joined
        assert beta in joined
        assert "off beta summary" in joined

    def test_projects_db_error_fails_open(self, tmp_path, monkeypatch):
        kb.create_board("open-alpha")
        kb.create_board("open-beta")
        alpha = self._create_on("open-alpha", "open alpha")
        beta = self._create_on("open-beta", "open beta")
        self._complete_on("open-alpha", alpha, "open alpha summary")
        self._complete_on("open-beta", beta, "open beta summary")

        def fail_lookup(*args, **kwargs):
            raise OSError("projects.db unavailable")

        monkeypatch.setattr(pdb, "project_for_path", fail_lookup)
        texts = _collect_kanban_notifications(
            {"session_key": SESSION_KEY, "cwd": str(tmp_path / "broken")}
        )

        joined = "\n".join(str(t) for t in texts)
        assert alpha in joined
        assert beta in joined
