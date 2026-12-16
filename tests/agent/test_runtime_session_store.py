import json
import os
from pathlib import Path

import pytest

import agent.runtime_session_store as rss
from agent.runtime_session_store import RuntimeSessionStore, WorkerPersistenceError, WorkerRPC


def test_outbox_freezes_failed_payload_and_reopens_exclusively(tmp_path):
    scope = {'session_id': 's', 'execution_id': 'w', 'epoch': 1}
    rows = [{'role': 'user', 'content': 'frozen'}]
    def unavailable(method, **params):
        rows[0]['content'] = 'caller changed'
        raise TimeoutError('offline')
    store = RuntimeSessionStore(unavailable, scope, tmp_path / 'private')
    try:
        with pytest.raises(TimeoutError):
            store.append_messages_batch('s', rows)
        disk = json.loads(store.path.read_text())
        assert disk['pending'][0]['payload']['messages'][0]['content'] == 'frozen'
        assert store.journal['pending'] == disk['pending']
        with pytest.raises(WorkerPersistenceError, match='outbox_in_use'):
            RuntimeSessionStore(unavailable, scope, tmp_path / 'private')
        with pytest.raises(WorkerPersistenceError, match='offline'):
            store.queue_token_counts('s', input_tokens=1)
    finally:
        with pytest.raises(WorkerPersistenceError, match='offline'):
            store.close()
    seen = []
    def commit(method, **params):
        seen.append(params)
        return {'count': 1, 'annotations': [{'_row_id': 42}]}
    restored = RuntimeSessionStore(commit, scope, tmp_path / 'private')
    try:
        assert restored.retry_pending() == []  # reopening already reconciled the acknowledged journal
        assert seen[0]['payload']['messages'][0]['content'] == 'frozen'
        assert json.loads(restored.path.read_text())['pending'] == []
    finally:
        restored.close()


@pytest.mark.platforms('posix')
def test_outbox_has_private_posix_mode(tmp_path):
    store = RuntimeSessionStore(lambda *a, **k: {}, {'session_id': 's'}, tmp_path / 'private')
    try:
        assert store.path.stat().st_mode & 0o077 == 0
    finally:
        store.close()


def test_outbox_capacity_failure_does_not_advance_or_discard(tmp_path):
    def unavailable(*args, **kwargs):
        raise TimeoutError('offline')
    store = RuntimeSessionStore(unavailable, {'session_id': 's'}, tmp_path / 'private', max_bytes=500)
    try:
        before = store.path.read_bytes()
        with pytest.raises(WorkerPersistenceError, match='outbox_full'):
            store.append_messages_batch('s', [{'role': 'user', 'content': 'x' * 1000}])
        assert store.path.read_bytes() == before
        assert store.failure == 'outbox_full'
    finally:
        with pytest.raises(WorkerPersistenceError, match='outbox_full'):
            store.close()


def test_worker_turn_wait_callbacks_remain_local(tmp_path):
    attempts, notices = [], []
    def rpc(method, **params):
        attempts.append(params)
        return {'value': len(attempts) > 1}
    store = RuntimeSessionStore(rpc, {'session_id': 's'}, tmp_path / 'private')
    try:
        assert store.acquire_session_turn_lease('s', 'holder', wait_seconds=3,
            poll_interval_seconds=.01, on_wait=notices.append)
        assert notices and len(attempts) == 2
        assert all(set(row['payload']) == {'holder', 'ttl_seconds'} for row in attempts)
        assert not store.acquire_session_turn_lease('s', 'holder', should_abort=lambda: True)
    finally:
        store.close()


def test_outbox_filesystem_failure_is_sticky(tmp_path, monkeypatch):
    store = RuntimeSessionStore(lambda *a, **k: {}, {'session_id': 's'}, tmp_path / 'private')
    def fail_replace(*args):
        raise OSError('disk unavailable')
    monkeypatch.setattr('agent.runtime_session_store.os.replace', fail_replace)
    try:
        with pytest.raises(OSError, match='disk unavailable'):
            store.queue_token_counts('s', input_tokens=1)
        assert store.failure == 'disk unavailable'
    finally:
        store._outbox_owner.close()


def test_outbox_journal_survives_a_cross_device_rename(tmp_path, monkeypatch):
    """The journal publishes through utils.atomic_replace: a bind-mounted outbox whose rename
    fails EXDEV falls back to copy+fsync instead of failing every worker write, and the
    journal stays owner-only (POSIX mode bits; Windows has none to check)."""
    import errno
    import stat
    real_replace = os.replace
    def exdev_replace(src, dst):
        if str(dst).endswith('pending.json'):
            raise OSError(errno.EXDEV, 'cross-device link')
        return real_replace(src, dst)
    monkeypatch.setattr(os, 'replace', exdev_replace)
    store = RuntimeSessionStore(lambda *a, **k: {}, {'session_id': 's'}, tmp_path / 'private')
    try:
        journal = store.path
        assert json.loads(journal.read_text())['scope'] == {'session_id': 's'}
        if os.name == 'posix':
            assert stat.S_IMODE(journal.stat().st_mode) == 0o600
        assert [p.name for p in journal.parent.iterdir() if p.name.startswith('.pending-')] == []
    finally:
        store._outbox_owner.close()


def test_worker_store_persists_and_restores_the_tools_prefix_pin(tmp_path):
    """persist_agent_tool_names writes the pin through the worker facade and a rebuilt worker
    agent reads it back from the same row (F26). Without the facade method the pin stays NULL
    and a config flip between turns silently forks the cached tools[] prefix."""
    from types import SimpleNamespace
    from persistence_assembly import open_persistence, profile_scope
    from tests.fixtures.storage_read import session_row
    from tests.fixtures.storage_seed import seed_session
    from tools.mcp_tool_agent import persist_agent_tool_names
    db = open_persistence(profile_scope(home=tmp_path))
    try:
        seed_session(db, 'owned', 'cli', system_prompt='prefix')
        epoch = db.runtime.begin_epoch(instance_id='fixture')
        scope = dict(epoch=epoch, execution_id='worker', session_id='owned', generation=0)
        db.worker_executions.register(**scope, kind='compute', adoption_secret='test-secret')
        store = RuntimeSessionStore(lambda method, **p: db.worker_executions.persist_operation(**p), scope,
                                    tmp_path / 'outbox')
        try:
            tools = [{'type': 'function', 'function': {'name': n, 'parameters': {}}}
                     for n in ('terminal', 'tool_search', 'tool_describe', 'tool_call')]
            persist_agent_tool_names(SimpleNamespace(_session_db=store, session_id='owned', tools=tools))
            seed_session(db, 'direct', 'cli', system_prompt='prefix')
            with open_persistence(profile_scope(home=tmp_path)) as persistence:
                persist_agent_tool_names(SimpleNamespace(_session_db=db, persistence=persistence,
                                                         session_id='direct', tools=tools))
            # The same pin the direct store writes (the RPC canonicalizes key order for its receipt
            # digest): a worker-pinned session rebuilt in-process reads back version + tools intact.
            assert (json.loads(session_row(db, 'owned')['tool_names'])
                    == json.loads(session_row(db, 'direct')['tool_names']))
            assert json.loads(store.get_session('owned')['tool_names'])['tools'] == tools
            with pytest.raises(WorkerPersistenceError, match='permission_denied'):
                store.update_session_tool_names('foreign', ['terminal'])
            with pytest.raises(Exception, match='invalid_params'):
                store.update_session_tool_names('owned', [{'not': 'a name'}])
        finally:
            store._outbox_owner.close()
    finally:
        db.close()


class _ReceiptLink:
    """A fake owner link: deterministic receipt outcomes, no wall-clock wait."""

    def __init__(self, timeout_on=()):
        self.timeout_on = set(timeout_on)
        self.receives = []
        self.requests = []
        self.snapshots = []
        self.snapshot_path = None
        self.result = {'count': 1, 'annotations': [{}]}

    def send(self, request_id, message):
        self.requests.append(json.loads(message))
        if self.snapshot_path is not None:
            self.snapshots.append(json.loads(Path(self.snapshot_path).read_text()))

    def receive(self, timeout):
        self.receives.append(timeout)
        if len(self.receives) in self.timeout_on:
            raise TimeoutError('worker_receipt_timeout')
        return {'jsonrpc': '2.0', 'id': self.requests[-1]['id'], 'result': self.result}


def _store_with_link(tmp_path, monkeypatch, link):
    monkeypatch.setattr(WorkerRPC, '_connection', lambda self: link)
    return RuntimeSessionStore(WorkerRPC(tmp_path / 'home'), {'session_id': 's'}, tmp_path / 'private')


def test_worker_persist_waits_out_an_owner_pause_within_its_budget(tmp_path, monkeypatch):
    link = _ReceiptLink()
    store = _store_with_link(tmp_path, monkeypatch, link)
    try:
        assert store.append_messages_batch('s', [{'role': 'user', 'content': 'kept'}]) == 1
        assert store.failure is None
        # A ~50 s virtual owner stall fits inside the derived floor; the old fixed 20 s did not.
        assert link.receives == [rss.worker_persist_receipt_budget()]
        assert link.receives[0] >= 50.0
        assert json.loads(store.path.read_text())['pending'] == []
    finally:
        store._outbox_owner.close()


def test_worker_persist_resends_its_journal_entry_once_after_a_receipt_timeout(tmp_path, monkeypatch):
    link = _ReceiptLink(timeout_on={1})
    store = _store_with_link(tmp_path, monkeypatch, link)
    link.snapshot_path = store.path
    try:
        assert store.append_messages_batch('s', [{'role': 'user', 'content': 'kept'}]) == 1
        assert store.failure is None
        assert len(link.receives) == 2                                  # exactly one resend
        assert link.requests[0]['params'] == link.requests[1]['params']
        assert link.requests[0]['params']['sequence'] == 1
        assert link.snapshots[0]['pending'][0]['sequence'] == 1         # entry was on disk when sent
        disk = json.loads(store.path.read_text())
        assert disk['pending'] == [] and disk['next_sequence'] == 2
    finally:
        store._outbox_owner.close()


def test_worker_persist_is_sticky_after_two_receipt_timeouts(tmp_path, monkeypatch):
    link = _ReceiptLink(timeout_on={1, 2})
    store = _store_with_link(tmp_path, monkeypatch, link)
    try:
        with pytest.raises(TimeoutError, match='worker_receipt_timeout'):
            store.append_messages_batch('s', [{'role': 'user', 'content': 'x'}])
        assert store.failure == 'worker_receipt_timeout'
        assert len(link.receives) == 2                                  # no third attempt
        with pytest.raises(WorkerPersistenceError, match='worker_receipt_timeout'):
            store.queue_token_counts('s', input_tokens=1)               # sticky: no further RPC
        assert len(link.receives) == 2
    finally:
        store._outbox_owner.close()
