"""Sudo privilege-flag guard: only sudo's own option region is inspected.

A flag after the command word belongs to the command (`sudo ls -la`), and a long flag that merely
starts with a dangerous prefix (`--arg`, `--apply`) is an application flag, not sudo's. The real
privilege chain is a short flag reading stdin/askpass or opening a shell in sudo's option region.
"""
import pytest

from tools.approval import detect_dangerous_command


@pytest.mark.parametrize("command", [
    # --arg / --apply / --alvo are flags of the runbook-exec command, not sudo.
    "sudo -n -u runbookexec /usr/local/bin/runbook-exec run "
    "work-nextcloud-image/criar-usuario-servico --arg alvo=lab --arg tenant=me360 --dry-run",
    "sudo -n runbook-exec run work-nextcloud-image/criar-usuario-servico --apply",
    "sudo -n runbook-exec run x --alvo lab",
    # -la / -A belong to ls, not sudo.
    "sudo -n ls -la /etc/runbook-exec",
    "sudo ls -A /etc/sudoers.d",
    "sudo -n true",
    # The sudo options that take a value consume it without exposing the command's flags.
    "sudo -n -u runbookexec bash /tmp/x.sh",
    "sudo -n -u mecloud360 docker info --format '{{.ServerVersion}}'",
    "sudo -n -u mecloud360 /usr/local/bin/runbook-exec replay --preflight "
    "--manifest=ops/runbooks/x.yaml",
])
def test_sudo_application_flags_and_command_flags_are_not_privilege_escalation(command):
    is_dangerous, _, _ = detect_dangerous_command(command)
    assert is_dangerous is False, command


@pytest.mark.parametrize("command", [
    "sudo -S true",
    "sudo -s",
    "sudo -i",
    "sudo --login",
    "sudo --stdin true",
    "sudo --askpass true",
    "sudo -nS true",
    "sudo -u root -s",
    "echo pw | sudo -S id",
    "sudo -n -A true",
])
def test_sudo_privilege_flags_in_option_region_are_blocked(command):
    is_dangerous, _, _ = detect_dangerous_command(command)
    assert is_dangerous is True, command


def test_single_flag_and_combined_flag_keep_their_distinct_labels():
    _, _, single = detect_dangerous_command("sudo --askpass true")
    assert single == "sudo with privilege flag (stdin/askpass/shell/login)"
    _, _, combined = detect_dangerous_command("sudo -nS true")
    assert combined == "sudo with combined-flag privilege escalation"
