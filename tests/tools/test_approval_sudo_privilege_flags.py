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
    # A quoted/glued value option operand no longer hides the command's own flags.
    "sudo -p'x' ls -la /etc/runbook-exec",
    'sudo -u"root" ls -A /etc/sudoers.d',
    "sudo -h'h' runbook-exec run x --alvo lab",
    "sudo --user root ls -la /etc/runbook-exec",
    "sudo --prompt x true",
    # --login-class is a value-taking option, not a prefix of --login.
    "sudo --login-class staff id",
    "sudo --login-class=staff id",
    "sudo -g'docker' docker info --format '{{.ServerVersion}}'",
    # Quoted prose merely mentioning sudo stays data; the quote-removed variant fires only on a
    # command-position sudo, so this benign echo is not promoted to a privilege escalation.
    "echo 'sudo' '-s'",
    "docker exec -it app sh -c \"psql -c 'select 1'\"",
    # A quoted command word is not a sudo option; the command's own -A is not escalation.
    "sudo 'ls' -A /etc/sudoers.d",
    # A quoted option with a spaced value is sudo's option, not a privilege flag.
    "sudo '--prompt=x y' true",
    # A value option owns a flag-looking operand even when the option name is quoted.
    "sudo -p '-S' id",
    'sudo -p "-S" id',
    "sudo '-p' '-S' id",
    "sudo '-u' '-i' id",
    "sudo '--prompt' '-i' id",
    "sudo '-pS' id",
    "sudo '-np' '-S' id",
    # A benign remote sudo command (no privilege flag) stays allowed through the ssh carrier.
    "ssh host 'sudo -n ls -la /etc/runbook-exec'",
    # Lowercase -a is auth-type and takes the next word as its value; it is not a privilege flag
    # (never read it as "list"; -l is list).
    "sudo -a",
    "sudo -a pam true",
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
    # A value-taking option consumes its operand in every spelling, so a quoted/glued/`=`
    # operand cannot push the privilege flag out of the option region.
    "sudo -p'x' -i",
    "sudo -p'x' -S id",
    "sudo -p'x' -nS id",
    "sudo -p'x' -A id",
    "sudo -p'x' -s id",
    "sudo -p'x' --stdin id",
    "sudo -u'root' -S id",
    "sudo -h'x' -S id",
    "sudo -px -i",
    'sudo -p"x" --askpass id',
    "sudo --user root -s",
    "sudo --prompt='x y' -i",
    # Values that start with `-`/`#` are still the option's operand.
    "sudo -g'docker' -i",
    "sudo -u#-1 -i",
    # The flag survives shell quote removal and still reaches sudo as `-S`.
    'sudo "-S" id',
    # Quotes interleaved in the flag token: the shell removes them and sudo sees the real flag.
    "sudo '-'S id",
    'sudo "-"S id',
    "sudo '-'i id",
    "sudo '-n'S id",
    "sudo -p'x' '-'S id",
    "sudo -p'x' '-n'S id",
    # A whole option quoted as one shell word keeps the later -i inside sudo's option region.
    "sudo '--prompt=x y' -i",
    'sudo "--prompt=x y" -i',
    # A quoted dangerous long option is still blocked after quote removal.
    "sudo '--stdin' id",
    'sudo "--login" id',
    # getopt_long resolves these unambiguous prefixes to --stdin/--askpass/--shell.
    "sudo --st id",
    "sudo --as id",
    "sudo --sh id",
    # --auth-type consumes its operand, so the later -S is still sudo's own flag.
    "sudo --auth-type pam -S id",
    # --login-class consumes its operand, so the later -i is still sudo's own flag.
    "sudo --login-class staff -i id",
    "sudo '-p' '-S' -i id",
    "sudo '--prompt' 'x' -i id",
    "sudo -np x -S id",
    # ssh hands its trailing argv to the remote login shell, so a flag its LOCAL shell split with
    # quotes is still one `-S`/`-nS` word there — all four interleavings.
    "ssh host 'sudo \"-\"S id'",
    'ssh host "sudo \'-\'S id"',
    'ssh host "sudo \'-n\'S id"',
    "ssh host 'sudo -\"S\" id'",
    # ssh options that take a value do not change which word is the destination / payload.
    "ssh -p 22 host 'sudo \"-\"S id'",
    "ssh -o StrictHostKeyChecking=no host 'sudo \"-\"S id'",
    "ssh -- host 'sudo \"-\"S id'",
    # The same payload spelling is caught through other carriers that echo the command text.
    "su -c 'sudo \"-\"S id'",
    'docker exec app sh -c "sudo \'-n\'S id"',
    # -A (askpass) is gated alone and inside a bundle; lowercase -a (auth-type) is not.
    "sudo -A true",
    "sudo -nA true",
    "sudo -An true",
    "sudo -nAS true",
    "sudo -a pam -S id",
    "sudo -a pam --stdin id",
])
def test_sudo_privilege_flags_in_option_region_are_blocked(command):
    is_dangerous, _, _ = detect_dangerous_command(command)
    assert is_dangerous is True, command


def test_single_flag_and_combined_flag_keep_their_distinct_labels():
    _, _, single = detect_dangerous_command("sudo --askpass true")
    assert single == "sudo with privilege flag (stdin/askpass/shell/login)"
    _, _, combined = detect_dangerous_command("sudo -nS true")
    assert combined == "sudo with combined-flag privilege escalation"


def test_old_sudo_privilege_key_still_approves_the_renamed_key():
    """The key said `list` before the ungated -l was replaced by the gated -i/--login; session and
    permanent approvals saved under the old spelling must keep resolving to the current one."""
    from unittest import mock

    import tools.approval as approval_module
    from tools.approval import is_approved, load_permanent

    old = "sudo with privilege flag (stdin/askpass/shell/list)"
    new = "sudo with privilege flag (stdin/askpass/shell/login)"
    with mock.patch.object(approval_module, "_permanent_approved", set()):
        load_permanent({old})
        assert is_approved("legacy-sudo", new) is True
    with mock.patch.object(approval_module, "_permanent_approved", set()):
        load_permanent({new})
        assert is_approved("legacy-sudo", old) is True
