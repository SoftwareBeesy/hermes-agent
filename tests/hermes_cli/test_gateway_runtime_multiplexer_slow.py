"""A slow multiplexer is *starting*, not absent, and never makes ``ensure`` start a second owner."""
import time
from pathlib import Path

import pytest


def _home(tmp_path):
    home = tmp_path / "profiles" / "lab"
    home.mkdir(parents=True)
    return home


@pytest.mark.parametrize("error", [TimeoutError(), BlockingIOError(11, "busy")])
def test_slow_multiplexer_is_starting_not_absent(tmp_path, monkeypatch, error):
    from hermes_cli import gateway_runtime
    import hermes_cli.gateway_runtime_discovery as discovery
    import hermes_cli.gateway_runtime_multiplex as multiplex

    home, root = _home(tmp_path), tmp_path
    monkeypatch.setattr(multiplex, "multiplexer_root_for", lambda candidate: root)

    def identify(candidate, *, timeout):
        if Path(candidate) == home:
            raise FileNotFoundError
        raise error

    monkeypatch.setattr(discovery, "query_identify", identify)
    verdict = gateway_runtime.discover_gateway_endpoint(home)
    assert verdict.state == "starting"
    assert verdict.reason_code == "multiplexer_slow"


@pytest.mark.parametrize("error", [FileNotFoundError(), ConnectionRefusedError()])
def test_closed_multiplexer_socket_stays_absent(tmp_path, monkeypatch, error):
    from hermes_cli import gateway_runtime
    import hermes_cli.gateway_runtime_discovery as discovery
    import hermes_cli.gateway_runtime_multiplex as multiplex

    home, root = _home(tmp_path), tmp_path
    monkeypatch.setattr(multiplex, "multiplexer_root_for", lambda candidate: root)

    def identify(candidate, *, timeout):
        if Path(candidate) == home:
            raise FileNotFoundError
        raise error

    monkeypatch.setattr(discovery, "query_identify", identify)
    verdict = gateway_runtime.discover_gateway_endpoint(home)
    assert verdict.state == "absent"


def test_primary_control_backlog_is_a_control_timeout(tmp_path, monkeypatch):
    from hermes_cli import gateway_runtime
    import hermes_cli.gateway_runtime_discovery as discovery

    home = _home(tmp_path)
    monkeypatch.setattr(discovery, "query_identify",
                        lambda candidate, *, timeout: (_ for _ in ()).throw(BlockingIOError(11, "busy")))
    verdict = gateway_runtime.discover_gateway_endpoint(home)
    assert verdict.state == "inaccessible"
    assert verdict.reason_code == "control_timeout"


def test_ensure_waits_for_a_slow_multiplexer_without_starting_anything(tmp_path, monkeypatch):
    from hermes_cli import gateway_runtime
    import hermes_cli.gateway_runtime_discovery as discovery
    import hermes_cli.gateway_runtime_multiplex as multiplex
    import hermes_cli.gateway_runtime_service as service
    import hermes_cli.gateway_runtime_start as runtime_start

    home, root = _home(tmp_path), tmp_path
    monkeypatch.setattr(multiplex, "multiplexer_root_for", lambda candidate: root)

    def identify(candidate, *, timeout):
        if Path(candidate) == home:
            raise FileNotFoundError
        raise TimeoutError

    monkeypatch.setattr(discovery, "query_identify", identify)
    monkeypatch.setattr(gateway_runtime, "run_elsewhere_verdict", lambda candidate: None)
    monkeypatch.setattr(gateway_runtime, "_update_fenced", lambda homes: False)
    monkeypatch.setattr(runtime_start, "spawn_unmanaged_gateway",
                        lambda *args, **kwargs: pytest.fail("spawned a second gateway"))
    monkeypatch.setattr(service, "discover_existing_gateway_service",
                        lambda *args, **kwargs: pytest.fail("requested a gateway job"))
    monkeypatch.setattr(service, "start_existing_gateway_service",
                        lambda *args, **kwargs: pytest.fail("started a gateway service"))
    started = time.monotonic()
    verdict = gateway_runtime.ensure_gateway_runtime(home, timeout=0.4)
    assert time.monotonic() - started < 2.0
    assert verdict.state == "starting"
    assert verdict.reason_code == "deadline"
