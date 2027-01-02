"""Exact-head GitHub acceptance for explicitly declared PR tasks.

Network work happens outside SQLite transactions. The lifecycle owner persists
receipts only after rechecking the captured run/status/contract under its lock.

``gh`` runs as the card's assignee profile (``profile_home``), not the ambient
login: :func:`_gh_env` resolves that profile's own credentials/config for the
subprocess — a multi-profile host's default ``gh`` login cannot read another
org's private repos (#122689).

The binary itself is resolved by absolute install path (:func:`_gh_path`), not by
the caller's ``PATH``: a fleet/bot worker session can put a refusal wrapper for
``gh`` ahead of the real binary, and this gate measures a PR with the assignee
profile's login — it must never be answered by a PATH shim's identity policy.

In ``merged_no_required_checks`` mode the head is accepted when every completed
run is ``success``/``neutral``/``skipped``, or when a blocking run was already
just as red (same check name + GitHub App, same verdict) at the PR's own
``base.sha`` — recorded in ``receipt["pre_existing"]``. A ``pending`` run is never
set aside. The proof is check-level, not test-level: GitHub exposes a verdict per
check, not per test, so the gate says "this check was already red", never "the
same test failed".
"""
from __future__ import annotations

import json
import logging
import re
import subprocess
from pathlib import Path
from urllib.parse import quote

logger = logging.getLogger(__name__)

_REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_PR = re.compile(r"https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/pull/([1-9][0-9]*)")

# The literal placeholder from the docs/help text is not a repository: a card that stores it can
# never satisfy collect_acceptance(), so it must never be accepted as a contract.
_PLACEHOLDER_CONTRACTS = frozenset({"owner/repo"})
_CANCELLED_PROVEN = "cancelled_proven"
# Um check vermelho/cancelado do head pode ser curado por prova de descendência: o mesmo check
# (nome + GitHub App) concluiu ``success`` num commit descendente do merge (na branch ou no head
# de um PR aberto contra ela). Só ``success`` cura; neutral/skipped não provam nada aqui.
_CURED_DOWNSTREAM = "cured_downstream"
_NON_BLOCKING = frozenset({"success", "neutral", "skipped", _CANCELLED_PROVEN, _CURED_DOWNSTREAM})
# A merged head can carry a check-run that was already red before the diff existed -- a defect the base
# commit brought along. In this mode (merged PR, no required checks) such a run is not evidence about the
# merged change, so the gate may set it aside -- but only with proof: the same check (name + GitHub App)
# must be just as red at the PR's own base sha, measured in the same acceptance read.
_PRE_EXISTING_RED = frozenset({"failure", "infra"})
# Classifications a nominal waiver may cover: a ``cancelled`` check-run falls through
# ``_classify`` to ``infra``. ``_NON_BLOCKING`` is deliberately untouched: it stays the
# passing set for required-check repos and the rest of this module.
_WAIVABLE = frozenset({"infra"})
_SAME_TREE_PROOF_LIMIT = 6
_DOWNSTREAM_CURE_LIMIT = 12


def is_placeholder_contract(value: str | None) -> bool:
    """True when ``value`` is the documentation placeholder rather than a real repository."""
    return isinstance(value, str) and value.strip().lower() in _PLACEHOLDER_CONTRACTS


def contract_repo(value: str | None) -> str | None:
    """Repository a contract points at: ``owner/repo`` for repo text, the URL's repo for a PR URL."""
    if not isinstance(value, str):
        return None
    match = _PR.fullmatch(value)
    if match:
        return match.group(1)
    return value if _REPO.fullmatch(value) else None


def pr_state(url: str, *, profile_home: str | None = None) -> dict:
    """REST read of one PR: state OPEN|CLOSED|MERGED, the merged flag and the head sha."""
    match = _PR.fullmatch(url) if isinstance(url, str) else None
    if not match:
        raise ValueError("not a GitHub PR URL")
    repo, number = match.group(1), int(match.group(2))
    data = _api(f"repos/{repo}/pulls/{number}", profile_home=profile_home)
    return {
        "repo": repo,
        "number": number,
        "state": "MERGED" if data.get("merged") else str(data["state"]).upper(),
        "merged": bool(data.get("merged")),
        "head_sha": (data.get("head") or {}).get("sha"),
    }


def validate_contract(value: str | None) -> str:
    if value is None or value == "local-only":
        return "local-only"
    if is_placeholder_contract(value):
        raise ValueError(
            "completion_contract must name a real repository: 'OWNER/REPO' is the documentation "
            "placeholder, not a repo. Pass '<owner>/<repo>' (e.g. 'SoftwareBeesy/hermes-agent') or "
            "the exact GitHub PR URL, or 'local-only' when no PR gate is required"
        )
    if not isinstance(value, str) or not (_REPO.fullmatch(value) or _PR.fullmatch(value)):
        raise ValueError("completion_contract must be local-only, OWNER/REPO, or an exact GitHub PR URL")
    return value


# OS-user install locations of the real ``gh`` live in ``hermes_platform``'s one path table
# (``known_dirs.github_cli_dirs``). A PATH shim (a bot/fleet wrapper) is never trusted here: the
# gate measures the PR with the assignee profile's login.

def _gh_candidate_dirs() -> tuple[str, ...]:
    """Absolute install dirs searched (in order) before the caller's ``PATH``.

    A seam, not config: tests point it at a temp dir so they never execute a real ``gh``.
    """
    from hermes_platform.resolver import known_dirs

    return known_dirs.github_cli_dirs()


def _gh_path() -> str | None:
    """The real ``gh`` binary, or None when none is installed.

    Resolved by absolute install path (``_gh_candidate_dirs``) *before* ``PATH``: a worker
    session's ``PATH`` can put a bot wrapper first (it refuses when ``GH_TOKEN`` is empty,
    which the gate's ``inherit_credentials=False`` env guarantees), and the gate must run the
    real binary with the assignee profile's own login. Only when no absolute candidate exists
    does this fall back to the caller's ``PATH`` (the historical behaviour).
    """
    try:
        from hermes_platform.resolver.github_cli import locate_github_cli

        command = locate_github_cli(known_dirs=_gh_candidate_dirs()).command
    except Exception:  # health: allow BLE001 -- a receipt label must never fail the gate
        return None
    return str(command[0]) if command else None


def _gh_refusal_detail(returncode: int, binary: str) -> str:
    return (
        f"the gh binary at {binary} refused the acceptance read (exit {returncode}) before any "
        "HTTP response; fix that binary's identity/credentials or the wrapper that stands in for it"
    )


# A gh process can exit before any HTTP response for two very different reasons: a PATH
# wrapper/identity refusal (permanent, ``auth``) or a transport failure on the way to
# GitHub (transient, ``infra``). These markers identify the latter in gh's stderr, which is
# read in memory only to classify — it is never persisted (credentials/host details).
_TRANSPORT_FAILURE_MARKERS = (
    "could not resolve host",
    "no such host",
    "temporary failure in name resolution",
    "server misbehaving",
    "connection refused",
    "connection reset by peer",
    "network is unreachable",
    "no route to host",
    "connection timed out",
    "i/o timeout",
    "tls handshake timeout",
    "certificate signed by unknown authority",
    "transport connection broken",
    "proxyconnect tcp",
    "dial tcp",
    "dial udp",
)


def _is_transport_failure(stderr: str) -> bool:
    lowered = stderr.lower()
    return any(marker in lowered for marker in _TRANSPORT_FAILURE_MARKERS)


def _api(endpoint: str, *, query: str | None = None, paginate: bool = False,
         profile_home: str | None = None, warn: bool = True):
    binary = _gh_path() or "gh"
    command = [binary, "api", endpoint, "--hostname", "github.com"]
    if query is not None:
        command += ["-f", "query=" + query]
    if paginate:
        command += ["--paginate", "--slurp"]
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, encoding="utf-8", errors="replace", timeout=30,
                                check=True, env=_gh_env(profile_home))
    except subprocess.CalledProcessError as exc:
        # 401/403/404 = the login cannot see this repository (wrong profile identity
        # or missing grant), not a transient API failure. Persist only the status
        # code + endpoint, never gh's stderr (credentials/host details).
        denied = re.search(r"HTTP (40[134])", exc.stderr or "")
        if denied:
            raise _GateAuthError(f"HTTP {denied[1]} on {endpoint.split('?')[0]}") from None
        if exc.returncode == 4:  # gh's authentication-required exit: this profile has no login
            raise _GateAuthError(f"gh has no login for {endpoint.split('?')[0]}") from None
        if re.search(r"HTTP \d{3}", exc.stderr or ""):
            # A real API response that was not an identity denial (5xx and friends): transient.
            raise
        if _is_transport_failure(exc.stderr or ""):
            # gh tried to reach GitHub and the network refused it (DNS, connect, proxy, TLS):
            # a transient infrastructure failure, not the wrapper/identity refusal below.
            if warn:
                logger.warning(
                    "gh acceptance read failed: %s returncode=%s argv=%s",
                    type(exc).__name__, exc.returncode, command,
                )
            raise
        # No HTTP response and no transport failure: a wrapper/binary refused before reaching
        # GitHub. Repeating the same call cannot fix that; name the binary and exit code.
        if warn:
            logger.warning(
                "gh acceptance read failed: %s returncode=%s argv=%s",
                type(exc).__name__, exc.returncode, command,
            )
        raise _GateGhRefusedError(_gh_refusal_detail(exc.returncode, binary)) from None
    except FileNotFoundError as exc:
        if warn:
            logger.warning(
                "gh acceptance read failed: %s argv=%s", type(exc).__name__, command,
            )
        raise _GateGhRefusedError(
            "no gh executable was found (absolute install paths and PATH); "
            "install gh or put it on PATH"
        ) from None
    value = json.loads(result.stdout)
    if isinstance(value, dict) and value.get("errors"):
        raise ValueError("GitHub returned incomplete GraphQL evidence")
    return value


class _GateAuthError(RuntimeError):
    """gh was refused at HTTP 401/403/404 (or GraphQL returned no repository):
    this profile's login cannot see the repo — an identity problem to fix, not
    an infrastructure blip to retry."""


class _GateGhRefusedError(_GateAuthError):
    """The gh binary refused before any HTTP call (a PATH wrapper exit, or no binary):
    an identity/environment problem, never a retryable API blip. A transport failure
    (DNS/connect/proxy) also exits without an HTTP status, but is classified ``infra``."""


# Every key gh can read a login from, github.com and GitHub Enterprise alike. All of them are
# dropped from the launcher's env for a routed child; only _GH_GITHUB_LOGIN_KEYS come back.
_GH_LOGIN_KEYS = (
    "GH_TOKEN",
    "GITHUB_TOKEN",
    "GH_ENTERPRISE_TOKEN",
    "GITHUB_ENTERPRISE_TOKEN",
    "GH_HOST",
    "GH_CONFIG_DIR",
)
# Every call here targets github.com (`--hostname github.com`, github.com PR URLs), where gh
# ignores the enterprise token vars and GH_HOST. So only these are re-added from the profile, and
# only these prove a login: an enterprise-only profile must still get the fail-closed pin below,
# or gh falls through to the launcher's ~/.config/gh/hosts.yml for github.com.
_GH_GITHUB_LOGIN_KEYS = ("GH_TOKEN", "GITHUB_TOKEN", "GH_CONFIG_DIR")
# Not a login, but gh cannot reach github.com without them where the profile's .env sets them
# (a proxy in .env is documented; a routed child loses the launcher's .env copy).
_GH_TRANSPORT_KEYS = ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "NO_PROXY", "https_proxy",
                      "http_proxy", "all_proxy", "no_proxy", "SSL_CERT_FILE", "SSL_CERT_DIR")


def _gh_env(profile_home: str | None) -> dict[str, str] | None:
    """Child env for ``gh``: the card's profile identity when one is resolvable.

    The completion boundary runs in the worker (assignee), the CLI, or a
    reviewer/dispatcher turn, so an ambient ``gh`` login is whichever process
    happened to call it (#122689). gh needs only its own login, so the env keeps
    the provider scrub — ``served_profile_child_env(inherit_credentials=False)``,
    its "caller re-adds the few keys the child needs" contract — and re-adds
    exactly gh's github.com login keys (``_GH_GITHUB_LOGIN_KEYS``) from the target profile's own secret scope
    instead of overlaying the whole scope (#134669: the gh child never needs
    the assignee's provider keys or adapter secrets).
    ``None`` keeps the ambient env — unassigned cards behave exactly as before.

    The pin only fires for a *routed* home (`_is_routed_home`): when the target profile is the
    caller's own, the child keeps the launcher's HOME and, without a login in that profile's
    `.env`, gh reads `~/.config/gh/hosts.yml` — the box's login. So per-profile acceptance holds
    only where the profile has a login of its own; the receipt states which login answered
    (`gh_login` / `gh_identity`) instead of implying isolation that may not exist.

    This only builds the child's environment. The binary it runs is ``_gh_path()``'s absolute
    real ``gh``, deliberately not the caller's ``PATH`` (a bot wrapper there would answer with
    its own identity policy instead of the profile's login).
    """
    if not profile_home:
        return None
    from agent.secret_scope import build_profile_secret_scope
    from tools.environments.local import _is_routed_home, hermes_subprocess_env, served_profile_child_env
    base = hermes_subprocess_env(inherit_credentials=False)
    routed = _is_routed_home(profile_home)
    if routed:
        # The launcher's own gh login must not reach the child: GH_TOKEN/GITHUB_TOKEN are
        # already scrubbed by hermes_subprocess_env, but the enterprise trio (GH_HOST,
        # GH_/GITHUB_ENTERPRISE_TOKEN) is on no strip list, and a surviving ambient token
        # would reach the child (#122689, the GHE case). The target's own github.com login keys
        # are re-added from its secret scope below.
        for key in _GH_LOGIN_KEYS:
            base.pop(key, None)
    env = served_profile_child_env(base=base, target_home=profile_home, inherit_credentials=False)
    scope = build_profile_secret_scope(Path(profile_home))
    env.update((key, scope[key]) for key in _GH_GITHUB_LOGIN_KEYS if scope.get(key))
    env.update((key, scope[key]) for key in _GH_TRANSPORT_KEYS if key in scope)  # NO_PROXY= clears
    if routed and not (env.keys() & set(_GH_GITHUB_LOGIN_KEYS)):
        # HOME/XDG_CONFIG_HOME are still the launch process's: without a login of its own the
        # child would fall through to ~/.config/gh/hosts.yml — the ambient login. Pin gh's config
        # to a profile-owned dir so it fails "not logged in" (exit 4 -> auth) instead.
        env["GH_CONFIG_DIR"] = str(Path(profile_home) / "gh")
    return env


def _assignee_profile_home(assignee: str | None) -> str | None:
    """Home whose ``gh`` login must read the contract repo — the assignee's, resolved
    exactly as the dispatcher resolves the worker's home — or None (unassigned) so the
    ambient login is used. An assigned card whose profile cannot be resolved is an
    identity failure (``auth``), never a silent fall-through to the ambient login."""
    if not assignee:
        return None
    from hermes_cli.profiles import normalize_profile_name, resolve_profile_env
    try:
        return resolve_profile_env(normalize_profile_name(assignee))
    except (FileNotFoundError, ValueError):
        raise _GateAuthError(f"assignee profile {assignee!r} cannot be resolved") from None


def _gh_login_identity(profile_home: str | None) -> tuple[str | None, str]:
    """(login that answered the acceptance, where that login came from).

    ``_gh_env`` pins the login only for a *routed* home (a card owned by another profile);
    a worker completing its own card keeps the launcher's ``HOME`` and, with no
    ``_GH_GITHUB_LOGIN_KEYS`` in its own profile ``.env``, ``gh`` falls through to
    ``~/.config/gh/hosts.yml`` — the box's login. The receipt must state which login
    answered, or ``ok: True`` implies a per-profile isolation that may not exist.

    ``"profile"`` = the login came from the target profile's own secret scope;
    ``"ambient"`` = it fell through to the caller's login;
    ``"no-login"`` = gh answered that it has no login at all (exit 4);
    ``"unknown"`` = the probe itself failed.

    Best effort by contract: this never raises and never changes the gate's verdict.
    """
    try:
        data = _api("user", profile_home=profile_home, warn=False) or {}
    except _GateAuthError as exc:
        return None, "no-login" if "no login" in str(exc) else "unknown"
    except Exception:  # health: allow BLE001 -- a receipt label must never fail the gate
        return None, "unknown"
    login = data.get("login") if isinstance(data, dict) else None
    if not login:
        return None, "no-login"
    proven = False
    if profile_home:
        # Proveniência é rótulo, não medição: se o escopo do perfil não pode ser lido
        # (import quebrado, RuntimeError do cofre), a identidade degrada para "unknown" —
        # nunca "ambient", que afirmaria uma procedência não medida — e o portão não cai.
        try:
            from agent.secret_scope import build_profile_secret_scope
            scope = build_profile_secret_scope(Path(profile_home))
            proven = any(scope.get(key) for key in _GH_GITHUB_LOGIN_KEYS)
        except Exception:  # health: allow BLE001 -- a receipt label must never fail the gate
            return str(login), "unknown"
    return str(login), "profile" if proven else "ambient"


_DEFAULT_RECOVERY = (
    "Fix required failures, rerun infrastructure checks or wait, then retry completion. "
    "Use kanban_block if human input is needed; receipts remain on the task event log."
)


def acceptance_receipt(published_pr: str | None, assignee: str | None = None, *,
                       recovery: str = _DEFAULT_RECOVERY) -> dict:
    """O único esqueleto de recibo de aceitação: nenhum chamador lista chaves à mão."""
    return {"ok": False, "classification": "missing", "head_sha": None,
            "pr_url": published_pr, "checks": [],
            "assignee": assignee, "gh_login": None, "gh_identity": "unknown",
            "gh_path": _gh_path(), "recovery": recovery}


def stamp_identity(receipt: dict, assignee: str | None, *,
                   profile_home: str | None = None) -> dict:
    """Carimba qual login do gh respondeu, com procedência medida.

    Best effort: nunca levanta e nunca muda o veredito do portão. Identidade não medida
    fica ``unknown`` — nunca ``ambient``, que afirmaria uma procedência não lida.
    """
    receipt["assignee"] = assignee
    try:
        home = profile_home if profile_home is not None else _assignee_profile_home(assignee)
        receipt["gh_login"], receipt["gh_identity"] = _gh_login_identity(home)
    except Exception:  # health: allow BLE001 -- a receipt label must never fail the gate
        receipt["gh_login"], receipt["gh_identity"] = None, "unknown"
    return receipt


def _base_red_checks(repo: str, base_sha: str, profile_home: str | None) -> dict:
    """Check-runs already red at ``base_sha``, keyed by (name, app id)."""
    pages = _api(f"repos/{repo}/commits/{base_sha}/check-runs?per_page=100&filter=latest",
                 paginate=True, profile_home=profile_home)
    runs = [run for page in pages for run in page["check_runs"]]
    if len({run["id"] for run in runs}) != pages[0]["total_count"]:
        # A short read is infra, never "the base was green": the same completeness rule as the head.
        raise ValueError("Incomplete check-run pagination")
    red = {}
    for run in runs:
        if _classify(run, base_sha, run.get("conclusion"), is_run=True) in _PRE_EXISTING_RED:
            red[(run.get("name"), (run.get("app") or {}).get("id"))] = run
    return red


def _set_aside_pre_existing_red(repo: str, current: dict | None, head_sha: str, outcomes: list,
                                receipt: dict, profile_home: str | None) -> tuple[list, list]:
    """Move head check-runs that were already red at the PR base out of the blocking outcome list."""
    candidates = [c for c in receipt["checks"] if c.get("classification") in _PRE_EXISTING_RED]
    if not candidates:
        return outcomes, []
    base_sha = ((current or {}).get("base") or {}).get("sha")
    if not isinstance(base_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", base_sha) or base_sha == head_sha:
        return outcomes, []
    red = _base_red_checks(repo, base_sha, profile_home)
    remaining = list(outcomes)
    excused = []
    for check in candidates:
        twin = red.get((check.get("name"), check.get("app_id")))
        # Same verdict only: failure at the head against cancelled at the base still blocks.
        if twin is None or twin.get("conclusion") != check.get("conclusion"):
            continue
        try:
            remaining.remove(check["classification"])
        except ValueError:
            continue
        check["classification"] = "pre_existing"
        excused.append({
            "name": check.get("name"),
            "head_check_id": check.get("id"),
            "head_conclusion": check.get("conclusion"),
            "base_check_id": twin.get("id"),
            "base_conclusion": twin.get("conclusion"),
            "base_sha": base_sha,
        })
    return remaining, excused


def _same_tree_green_evidence(repo: str, branch: str, number: int, head_sha: str,
                              names: list[str], profile_home: str | None) -> tuple:
    """Prova por ``tree``: check-runs green/neutral/skipped de outro commit com o mesmo tree."""
    head_tree = _api(f"repos/{repo}/commits/{head_sha}", profile_home=profile_home)["commit"]["tree"]["sha"]
    wanted = set(names)
    candidates = []
    seen = set({head_sha})
    for endpoint in (
        f"repos/{repo}/pulls/{number}/commits?per_page=100",
        f"repos/{repo}/commits?sha={quote(branch, safe='')}&per_page=100",
    ):
        entries = _api(endpoint, profile_home=profile_home)
        for entry in entries or []:
            sha = entry.get("sha")
            tree = ((entry.get("commit") or {}).get("tree") or {}).get("sha")
            if not sha or sha in seen or tree != head_tree:
                continue
            seen.add(sha)
            candidates.append(sha)
    candidates = candidates[:_SAME_TREE_PROOF_LIMIT]
    examined = []
    evidence = {}
    for commit_sha in candidates:
        item = {"sha": commit_sha, "tree": head_tree}
        examined.append(item)
        try:
            pages = _api(f"repos/{repo}/commits/{commit_sha}/check-runs?per_page=100&filter=latest",
                         paginate=True, profile_home=profile_home)
            runs = [run for page in pages for run in page["check_runs"]]
            if len({run["id"] for run in runs}) != pages[0]["total_count"]:
                raise ValueError("Incomplete check-run pagination")
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError,
                IndexError, RuntimeError, ImportError) as exc:
            item["error"] = str(exc) or type(exc).__name__
            continue
        for run in runs:
            name = run.get("name")
            if name not in wanted or name in evidence:
                continue
            if _classify(run, commit_sha, run.get("conclusion"), is_run=True) not in _NON_BLOCKING:
                continue
            evidence[name] = {
                "name": name,
                "commit": commit_sha,
                "conclusion": run.get("conclusion"),
                "check_id": run.get("id"),
                "url": run.get("html_url"),
                "tree": head_tree,
            }
        if wanted <= set(evidence):
            break
    missing = sorted(wanted - set(evidence))
    return head_tree, examined, evidence, missing


def _record_cancelled_refusal(cancelled_runs: list, outcomes: list, receipt: dict,
                              reason: str, detail: str, sha: str,
                              unproven_names: set | None = None) -> list:
    for run in cancelled_runs:
        classification = _classify(run, sha, "cancelled", is_run=True)
        outcomes.append(classification)
        receipt["checks"].append({
            "name": run["name"], "id": run["id"],
            "app_id": (run.get("app") or {}).get("id"),
            "url": run.get("html_url"), "head_sha": run.get("head_sha"),
            "classification": classification, "conclusion": "cancelled",
        })
    unproven = cancelled_runs if unproven_names is None else [
        run for run in cancelled_runs if run.get("name") in unproven_names]
    receipt["cancelled_without_proof"] = [
        {"name": run.get("name"), "id": run.get("id"), "url": run.get("html_url"),
         "reason": reason}
        for run in unproven
    ]
    receipt["detail"] = detail
    return outcomes


def _resolve_cancelled_runs(repo: str, branch: str, number: int, sha: str, pr: dict,
                            current: dict, cancelled_runs: list, outcomes: list,
                            receipt: dict, profile_home: str | None) -> list:
    """Waive cancelled head runs only on a merged, contained PR with same-tree green proof."""
    names = sorted({run["name"] for run in cancelled_runs})
    if any(x not in _NON_BLOCKING for x in outcomes):
        detail = (
            f"Head {sha} has cancelled check-run(s) that also need same-tree green proof: "
            f"{', '.join(names)}. A cancelled check-run is waived only for a merged PR whose "
            "merge is contained in the published branch and with a green/neutral/skipped run "
            "of another commit with the same tree.")
        return _record_cancelled_refusal(cancelled_runs, outcomes, receipt,
                                         "no_same_tree_green_run", detail, sha)
    if pr.get("state") != "MERGED" or not current.get("merged"):
        detail = (
            f"Head {sha} has cancelled check-run(s) without proof: {', '.join(names)}. "
            "A cancelled check-run is waived only after the PR is merged, its merge is "
            "contained in the published branch, and another commit with the same tree passed "
            "the same check name (success/neutral/skipped).")
        return _record_cancelled_refusal(cancelled_runs, outcomes, receipt,
                                         "not_merged", detail, sha)
    commit = current.get("merge_commit_sha") or sha
    compared = _api(f"repos/{repo}/compare/{commit}...{quote(branch, safe='')}?per_page=1",
                    profile_home=profile_home)
    status = compared.get("status")
    behind = int(compared.get("behind_by") or 0)
    if status not in {"ahead", "identical"} or behind != 0:
        detail = (
            f"Head {sha} has cancelled check-run(s) without proof: {', '.join(names)}. "
            f"Merged commit {commit} is not contained in {branch!r} "
            f"(status={status}, behind_by={behind}); a cancelled check-run is waived only with "
            "a contained merge and a green/neutral/skipped run of another commit with the same tree.")
        return _record_cancelled_refusal(cancelled_runs, outcomes, receipt,
                                         "not_contained", detail, sha)
    head_tree, examined, evidence, missing = _same_tree_green_evidence(
        repo, branch, number, sha, names, profile_home)
    if missing:
        detail = (
            f"Head {sha} has cancelled check-run(s) without same-tree green proof: "
            f"{', '.join(missing)}. A cancelled check-run is waived only when another commit "
            f"with the same tree ({head_tree}) has a run of the same check name concluding "
            "success/neutral/skipped.")
        return _record_cancelled_refusal(cancelled_runs, outcomes, receipt,
                                         "no_same_tree_green_run", detail, sha,
                                         unproven_names=set(missing))
    for run in cancelled_runs:
        proof = evidence[run["name"]]
        outcomes.append(_CANCELLED_PROVEN)
        receipt["checks"].append({
            "name": run["name"], "id": run["id"],
            "app_id": (run.get("app") or {}).get("id"),
            "url": run.get("html_url"), "head_sha": run.get("head_sha"),
            "classification": _CANCELLED_PROVEN, "conclusion": "cancelled",
            "proven_by": dict(proof),
        })
    receipt["acceptance_mode"] = "merged_no_required_checks_cancelled_proven"
    receipt["contained_commit"] = commit
    receipt["equivalent_green_evidence"] = [evidence[name] for name in sorted(evidence)]
    receipt["same_tree_commits_inspected"] = [item["sha"] for item in examined]
    return outcomes


def _downstream_candidates(repo: str, merge: str, branch: str,
                           profile_home: str | None) -> list[dict]:
    """Candidatos a cura, descendentes do merge: commits da branch e heads de PRs abertos.

    A ordem importa: os commits já publicados na branch vêm antes dos heads de PRs abertos
    contra ela. O conjunto é limitado a ``_DOWNSTREAM_CURE_LIMIT`` no total. Cada item é
    ``{"sha", "source"}``.
    """
    candidates: list[dict] = []
    seen: set = set()
    try:
        compared = _api(f"repos/{repo}/compare/{merge}...{quote(branch, safe='')}?per_page=100",
                        profile_home=profile_home)
        if compared.get("status") in {"ahead", "identical"}:
            for entry in compared.get("commits") or []:
                sha = entry.get("sha")
                if sha and sha not in seen:
                    seen.add(sha)
                    candidates.append({"sha": sha, "source": "branch"})
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError,
            IndexError, RuntimeError, ImportError):
        pass
    try:
        pulls = _api(f"repos/{repo}/pulls?state=open&base={quote(branch, safe='')}"
                     "&per_page=50&sort=updated&direction=desc", profile_home=profile_home)
        for entry in pulls or []:
            sha = (entry.get("head") or {}).get("sha")
            if sha and sha not in seen:
                seen.add(sha)
                candidates.append({"sha": sha, "source": f"pr#{entry.get('number')}"})
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError,
            IndexError, RuntimeError, ImportError):
        pass
    return candidates[:_DOWNSTREAM_CURE_LIMIT]


def _cured_downstream_evidence(repo: str, current: dict | None, branch: str, head_sha: str,
                               red_checks: list[dict],
                               profile_home: str | None) -> tuple[list[dict], int]:
    """Prova de cura: o mesmo check (nome + App) concluído ``success`` num descendente do merge.

    Devolve ``(provas, inspecionados)``. Cada prova é um dict
    ``{name, app_id, head_conclusion, cured_by_sha, source, run_id, url, candidate_conclusion}``.
    ``inspecionados`` conta só os candidatos que passaram na prova de descendência do merge.
    Só ``success`` cura; neutral/skipped não provam nada aqui. Para assim que todos os vermelhos
    estiverem curados, e o primeiro candidato vence (nunca cura duas vezes o mesmo check).
    """
    merge = (current or {}).get("merge_commit_sha")
    if not merge or not red_checks:
        return [], 0
    wanted = {(c.get("name"), c.get("app_id")) for c in red_checks}
    proofs: list[dict] = []
    resolved: set = set()
    inspected = 0
    for candidate in _downstream_candidates(repo, merge, branch, profile_home):
        sha = candidate["sha"]
        if len(resolved) == len(wanted):
            break
        if sha == head_sha:
            continue
        try:
            # Prove descendência do merge antes de ler qualquer check.
            compared = _api(f"repos/{repo}/compare/{merge}...{sha}?per_page=1",
                            profile_home=profile_home)
            if (compared.get("status") not in {"ahead", "identical"}
                    or int(compared.get("behind_by") or 0) != 0):
                continue
            inspected += 1
            pages = _api(f"repos/{repo}/commits/{sha}/check-runs?per_page=100&filter=latest",
                         paginate=True, profile_home=profile_home)
            runs = [run for page in pages for run in page["check_runs"]]
            if len({run["id"] for run in runs}) != pages[0]["total_count"]:
                raise ValueError("Incomplete check-run pagination")
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError,
                IndexError, RuntimeError, ImportError):
            continue
        for check in red_checks:
            key = (check.get("name"), check.get("app_id"))
            if key in resolved:
                continue
            for run in runs:
                if (run.get("status") != "completed" or run.get("conclusion") != "success"
                        or run.get("name") != key[0]
                        or (run.get("app") or {}).get("id") != key[1]):
                    continue
                proofs.append({
                    "name": key[0], "app_id": key[1],
                    "head_conclusion": check.get("conclusion"),
                    "cured_by_sha": sha, "source": candidate["source"],
                    "run_id": run.get("id"), "url": run.get("html_url"),
                    "candidate_conclusion": run.get("conclusion"),
                })
                resolved.add(key)
                break
        if len(resolved) == len(wanted):
            break
    return proofs, inspected


def _apply_downstream_cure(repo: str, current: dict | None, branch: str, sha: str,
                           red_checks: list[dict], outcomes: list, receipt: dict,
                           profile_home: str | None) -> list:
    """Aplica a cura aos vermelhos que sobraram bloqueantes, sem tocar nos caminhos anteriores."""
    proofs, inspected = _cured_downstream_evidence(
        repo, current, branch, sha, red_checks, profile_home)
    if not proofs:
        return outcomes
    cured_keys = {(p["name"], p["app_id"]) for p in proofs}
    for check in receipt["checks"]:
        key = (check.get("name"), check.get("app_id"))
        if key not in cured_keys or check.get("conclusion") not in {"failure", "cancelled"}:
            continue
        proof = next(p for p in proofs if (p["name"], p["app_id"]) == key)
        old = check.get("classification")
        try:
            outcomes.remove(old)
        except ValueError:
            pass
        outcomes.append(_CURED_DOWNSTREAM)
        check["classification"] = _CURED_DOWNSTREAM
        check["cured_by_sha"] = proof["cured_by_sha"]
        check["cured_source"] = proof["source"]
    receipt["cured_downstream"] = proofs
    receipt["cured_downstream_inspected"] = inspected
    receipt["acceptance_mode"] = "merged_no_required_checks_cured_downstream"
    return outcomes


def collect_acceptance(contract: str, published_pr: str | None,
                       assignee: str | None = None, *, waiver: dict | None = None) -> dict:
    receipt = acceptance_receipt(published_pr, assignee)
    if is_placeholder_contract(contract):
        receipt["detail"] = (
            "The persisted completion contract is the documentation placeholder "
            f"{contract!r}; it cannot be verified. Rebind it once the PR exists: "
            f"hermes kanban edit <task-id> --completion-contract <owner>/<repo> "
            "(or the exact PR URL) --contract-reason '<why>'"
        )
        return receipt
    try:
        profile_home = _assignee_profile_home(assignee)   # estrito: perfil inexistente = auth
        stamp_identity(receipt, assignee, profile_home=profile_home)
        declared = _PR.fullmatch(contract)
        url = contract if declared else published_pr
        match = _PR.fullmatch(url or "")
        if not match or (not declared and match[1] != contract) or (declared and published_pr and published_pr != contract):
            receipt["detail"] = "Supply metadata.published_pr matching the persisted completion contract."
            return receipt
        repo, number = match[1], int(match[2])
        receipt["pr_url"] = url
        owner, name = repo.split("/")
        query = f'{{repository(owner:{json.dumps(owner)},name:{json.dumps(name)}){{pullRequest(number:{number:d}){{headRefOid baseRefName state\n            baseRef{{branchProtectionRule{{requiredStatusChecks{{context app{{databaseId}}}}}}}}}}}}}}'
        repository = _api("graphql", query=query, profile_home=profile_home)["data"]["repository"]
        if repository is None:
            # A private repo the login cannot read resolves to null, not an error.
            raise _GateAuthError(f"HTTP 404 on graphql {repo}")
        pr = repository["pullRequest"]
        sha, branch = pr["headRefOid"], pr["baseRefName"]
        receipt["head_sha"] = sha
        if not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise ValueError("current head is unavailable")
        if pr["state"] not in {"OPEN", "MERGED"}:
            receipt["classification"] = "closed"
            receipt["detail"] = (
                f"The completion contract points at {url}, which is closed without merge; "
                "its head will never satisfy acceptance. Close the card by declaring "
                "metadata.published_pr = the PR that actually carries the deliverable in the "
                "same repository: the gate replaces the dead contract once, and only with a PR "
                "it measures green. Do not reopen the dead PR."
            )
            receipt["recovery"] = (
                "Declare metadata.published_pr = the PR that carries the deliverable "
                "(same repository) and retry completion; the gate rebinds the dead contract once."
            )
            return receipt
        protection = (pr.get("baseRef") or {}).get("branchProtectionRule") or {}
        required = {(r["context"], (r.get("app") or {}).get("databaseId")) for r in protection.get("requiredStatusChecks", [])}
        rules = _api(f"repos/{repo}/rules/branches/{quote(branch, safe='')}?per_page=100",
                     paginate=True, profile_home=profile_home)
        for page in rules:
            for rule in page:
                if rule["type"] == "required_status_checks":
                    required.update((r["context"], r.get("integration_id"))
                                    for r in rule["parameters"]["required_status_checks"])
        receipt["required"] = [{"context": c, "app_id": a} for c, a in sorted(required, key=str)]
        if not required:
            if pr["state"] != "MERGED":
                receipt["detail"] = (
                    "No repository-required checks are configured, and the PR is not merged. "
                    "Either merge the PR so its CI evidence can be accepted, or create the card "
                    "with a local-only contract when the task has no CI."
                )
                return receipt
            # A merged head with no repository-required checks: its own CI evidence is
            # the acceptance proof, but only if that evidence actually ran and passed.
            pages = _api(f"repos/{repo}/commits/{sha}/check-runs?per_page=100&filter=latest",
                         paginate=True, profile_home=profile_home)
            runs = [run for page in pages for run in page["check_runs"]]
            if len({r["id"] for r in runs}) != pages[0]["total_count"]:
                raise ValueError("Incomplete check-run pagination")
            receipt["required_source"] = "none"
            receipt["acceptance_mode"] = "merged_no_required_checks"
            outcomes = []
            cancelled_runs = []
            if pages[0]["total_count"] == 0:
                receipt["detail"] = (
                    "The repository declares no required checks and the merged head has no check "
                    "runs, so there is no CI evidence to accept (absence of proof is not proof). "
                    "A task without CI must be created with a local-only contract."
                )
            else:
                for run in runs:
                    outcome = run.get("conclusion")
                    if outcome == "cancelled" and _classify(run, sha, outcome, is_run=True) == "infra":
                        cancelled_runs.append(run)
                        continue
                    if outcome in {"neutral", "skipped"}:
                        # GitHub does not let a neutral/skipped required check block a merge,
                        # so it cannot prove anything here either: record it, don't count it.
                        receipt["checks"].append({
                            "name": run["name"], "id": run["id"],
                            "app_id": (run.get("app") or {}).get("id"),
                            "url": run.get("html_url"), "head_sha": run.get("head_sha"),
                            "classification": outcome, "conclusion": outcome,
                        })
                        continue
                    classification = _classify(run, sha, outcome, is_run=True)
                    outcomes.append(classification)
                    receipt["checks"].append({
                        "name": run["name"], "id": run["id"],
                        "app_id": (run.get("app") or {}).get("id"),
                        "url": run.get("html_url"), "head_sha": run.get("head_sha"),
                        "classification": classification, "conclusion": outcome,
                    })
        else:
            pages = _api(f"repos/{repo}/commits/{sha}/check-runs?per_page=100&filter=latest",
                         paginate=True, profile_home=profile_home)
            runs = [run for page in pages for run in page["check_runs"]]
            if len({r["id"] for r in runs}) != pages[0]["total_count"]:
                raise ValueError("Incomplete check-run pagination")
            statuses = [{**s, "sha": sha} for page in _api(f"repos/{repo}/commits/{sha}/statuses?per_page=100",
                                                           paginate=True, profile_home=profile_home) for s in page]
            outcomes = []
            for context, app_id in sorted(required, key=str):
                matching = [r for r in runs if r["name"] == context and
                            (app_id in (None, -1) or r["app"]["id"] == app_id)]
                # Authorized relaxation (required-checks branch only): acceptance is
                # graded per required context AND per reporting app, so only the newest
                # head entry of each app is classified. Older entries of the same app
                # are recorded on the receipt as superseded and never block, while a
                # cancelled/red entry that *is* an app's newest one still blocks. A
                # green from one app can never supersede another app's red.
                by_app: dict = {}
                for run in matching:
                    by_app.setdefault((run.get("app") or {}).get("id"), []).append(run)
                superseded_by_app: dict = {}
                newest_runs: list = []
                for key, group in sorted(by_app.items(), key=lambda item: str(item[0])):
                    newest = _newest_per_app(group)
                    chosen = {id(r) for r in newest}
                    superseded_by_app[key] = sorted(
                        (r for r in group if id(r) not in chosen), key=_run_recency)
                    newest_runs.extend(newest)
                matching = newest_runs
                # Status APIs expose an actor, not the originating integration ID.
                observed = [s for s in statuses if s["context"] == context]
                latest = max(observed, key=lambda s: s["id"]) if observed else None
                selected = matching + ([latest] if latest and app_id in (None, -1) else [])
                if not selected:
                    if latest and app_id is not None and app_id != -1:
                        outcomes.append(_record_unverifiable_status(receipt, latest, sha, app_id))
                    else:
                        outcomes.append("missing")
                        receipt["checks"].append({"name": context, "classification": "missing", "head_sha": sha})
                for check in selected:
                    is_run = "conclusion" in check
                    outcome = check.get("conclusion") if is_run else check["state"]
                    classification = _classify(check, sha, outcome, is_run)
                    outcomes.append(classification)
                    if is_run:
                        superseded = superseded_by_app.get(
                            (check.get("app") or {}).get("id"), [])
                    else:
                        # A commit status carries no app; only a single app group's
                        # superseded runs are unambiguously "the same app".
                        superseded = (next(iter(superseded_by_app.values()))
                                      if len(superseded_by_app) == 1 else [])
                    receipt["checks"].append({"name": context, "id": check["id"],
                        "url": check.get("html_url") or check.get("target_url"),
                        "head_sha": check.get("head_sha", check.get("sha")),
                        "classification": classification, "conclusion": outcome,
                        **({"superseded_ids": [r["id"] for r in superseded],
                            "superseded_conclusions": [r.get("conclusion") for r in superseded]}
                           if superseded else {})})
        # Re-read after all pages: old-head successes are never transferable.
        current = _api(f"repos/{repo}/pulls/{number}", profile_home=profile_home)
        if current["head"]["sha"] != sha or current["base"]["ref"] != branch or (current["state"] == "closed" and not current.get("merged")):
            receipt.update(classification="stale", detail="PR head/base changed while collecting evidence; retry.")
            return receipt
        if not required:
            receipt["merge_commit"] = current.get("merge_commit_sha")
            if any(x in _PRE_EXISTING_RED for x in outcomes):
                outcomes, excused = _set_aside_pre_existing_red(
                    repo, current, sha, outcomes, receipt, profile_home)
                if excused:
                    receipt["pre_existing"] = excused
            if cancelled_runs:
                outcomes = _resolve_cancelled_runs(
                    repo, branch, number, sha, pr, current, cancelled_runs, outcomes,
                    receipt, profile_home)
            _waived_cancelled_acceptance(pr, current, repo, branch, sha, outcomes, receipt,
                                         waiver, profile_home)
            red = [c for c in receipt["checks"]
                   if c.get("conclusion") in {"failure", "cancelled"}
                   and c.get("classification") not in _NON_BLOCKING]
            if red:
                outcomes = _apply_downstream_cure(repo, current, branch, sha, red, outcomes,
                                                  receipt, profile_home)
        else:
            contained = _merged_absent_required_acceptance(
                pr, current, repo, branch, sha, runs, outcomes, receipt, profile_home)
            if contained:
                outcomes = [x for x in outcomes if x != "missing"] or ["success"]
                receipt["contained_commit"] = contained
        blocking = [x for x in outcomes if x not in _NON_BLOCKING and x != "waived"]
        if not outcomes:
            receipt["classification"], receipt["ok"] = "missing", False
        else:
            receipt["classification"] = blocking[0] if blocking else "success"
            receipt["ok"] = not blocking
            if blocking:
                if not receipt.get("detail"):
                    blocking_set = set(blocking)
                    named = ", ".join(sorted(
                        f"{c.get('name')} ({c.get('classification')})"
                        for c in receipt["checks"]
                        if c.get("classification") in blocking_set))
                    receipt["detail"] = (
                        f"Head {sha} has check-run(s) that do not pass: {named}. "
                        "A check-run is accepted only once it completes green at the head."
                    )
                    receipt["recovery"] = (
                        "A check-run already red at the PR's own base sha is set aside with proof "
                        "(same check name + GitHub App, same verdict); a check-run red only at the "
                        "head, or not yet completed, blocks. Rerun the failing check(s) on the head "
                        "or prove the defect predates the diff, then retry completion."
                    )
            else:
                non_blocking = []
                for c in receipt["checks"]:
                    classification = c.get("classification")
                    if classification in {"skipped", "neutral"}:
                        non_blocking.append({"name": c.get("name"),
                                             "conclusion": c.get("conclusion")})
                    elif classification == _CANCELLED_PROVEN:
                        non_blocking.append({
                            "name": c.get("name"), "conclusion": c.get("conclusion"),
                            "url": c.get("url"), "proven_by": c.get("proven_by"),
                        })
                    elif classification == _CURED_DOWNSTREAM:
                        non_blocking.append({
                            "name": c.get("name"), "conclusion": "cured_downstream",
                            "cured_by_sha": c.get("cured_by_sha"), "url": c.get("url"),
                        })
                if non_blocking:
                    receipt["non_blocking"] = non_blocking
                    proven = [c for c in non_blocking if c.get("proven_by")]
                    cured = receipt.get("cured_downstream") or []
                    if proven or cured:
                        parts = []
                        if proven:
                            commits = sorted({
                                c["proven_by"].get("commit") for c in proven
                                if c["proven_by"].get("commit")})
                            parts.append(
                                f"{len(proven)} cancelled check(s) proven by same-tree runs at "
                                f"commit(s) {', '.join(commits)}: " + ", ".join(sorted({
                                    f"{c['name']}={c['proven_by']['conclusion']}@{c['proven_by']['commit']}"
                                    for c in proven})))
                        if cured:
                            parts.append(
                                f"{len(cured)} cured check(s) proven by a green descendant: "
                                + ", ".join(sorted({
                                    f"{p['name']} by {str(p['cured_by_sha'])[:7]} "
                                    f"(run {p['run_id']})" for p in cured})))
                        receipt["detail"] = (
                            f"Required checks satisfied in {receipt.get('acceptance_mode')} mode; "
                            + "; ".join(parts))
                    else:
                        if receipt.get("acceptance_mode") != "merged_waived_cancelled_check":
                            receipt["detail"] = (
                                "Required checks satisfied; %d required check(s) concluded skipped/neutral, which "
                                "GitHub counts as passing: %s" % (
                                    len(non_blocking),
                                    ", ".join(sorted({f"{c['name']}={c['conclusion']}" for c in non_blocking})))
                            )
        return receipt
    except _GateAuthError as exc:
        return fault_receipt(receipt, exc, assignee)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, IndexError,
            RuntimeError, ImportError):
        return fault_receipt(receipt, None, assignee)


def _merged_absent_required_acceptance(pr, current, repo, branch, sha, runs, outcomes,
                                       receipt, profile_home):
    """Aceita um PR já mergeado cujo check exigido nasceu depois do head.

    A ausência do contexto no head é evidência, não falha: o PR está mergeado, todos os
    check-runs que *existem* no head estão verdes, o único contexto faltante é o que a
    branch passou a exigir depois, e o commit do merge está contido na branch publicada.
    Sem essas quatro provas devolve ``None`` e o portão segue recusando.
    """
    if pr.get("state") != "MERGED":
        return None
    missing = sorted({check["name"] for check in receipt["checks"]
                      if check.get("classification") == "missing"})
    if not outcomes or not missing or any(x not in _NON_BLOCKING | {"missing"} for x in outcomes):
        return None
    if not runs or any(run.get("status") != "completed" or
                       run.get("conclusion") not in {"success", "neutral", "skipped"}
                       for run in runs):
        return None
    tried = []
    for commit in dict.fromkeys(c for c in (current.get("merge_commit_sha"), sha) if c):
        compared = _api(f"repos/{repo}/compare/{commit}...{quote(branch, safe='')}?per_page=1",
                        profile_home=profile_home)
        status = compared.get("status")
        behind = int(compared.get("behind_by") or 0)
        tried.append((commit, status, behind))
        if status in {"ahead", "identical"} and behind == 0:
            receipt["acceptance_mode"] = "merged_required_check_born_later"
            receipt["required_source"] = "absent_at_head"
            receipt["absent_required"] = missing
            receipt["merge_commit"] = current.get("merge_commit_sha")
            return commit
    measured = ", ".join(f"{commit} (status={status}, behind_by={behind})"
                         for commit, status, behind in tried)
    receipt["detail"] = (
        f"The PR is merged and the required check(s) {', '.join(missing)} do not exist at "
        f"head {sha}, but containment of the merged commit in {branch!r} could not be proven "
        f"(tried: {measured}). Restore the check on the head or prove the merge is contained."
    )
    return None


def _login_phrase(receipt: dict, assignee: str | None) -> str:
    """Frase de procedência: só afirma o que o carimbo mediu."""
    identity, login = receipt.get("gh_identity"), receipt.get("gh_login")
    if identity == "profile" and login:
        return f"assignee profile {assignee!r}'s own gh login ({login})"
    if identity == "ambient" and login:
        return f"the ambient gh login ({login})"
    if identity == "no-login":
        if assignee:
            return f"assignee profile {assignee!r}'s gh login reports no authenticated user"
        return "a gh login that reports no authenticated user"
    if assignee:
        return f"an unmeasured gh login for assignee profile {assignee!r}"
    return "a gh login whose provenance could not be measured"


def fault_receipt(receipt: dict, exc: BaseException | None, assignee: str | None) -> dict:
    """Classifica uma leitura de aceitação falha no recibo do chamador: auth vs infra."""
    if isinstance(exc, _GateGhRefusedError):
        receipt.update(classification="auth", detail=str(exc), recovery=(
            "Point the acceptance gate at a gh binary that can read the card's repository, "
            "or fix the wrapper that stands in for it; repeating the same call cannot help."
        ))
    elif isinstance(exc, _GateAuthError):
        login = _login_phrase(receipt, assignee)
        receipt.update(classification="auth",
                       detail=f"GitHub refused the acceptance read ({exc}) as {login}; "
                              "fix that profile's GitHub credentials/access to the repository, then retry completion.")
    else:
        # Nunca persiste o stderr do gh (credenciais/detalhes de host); a fase falha é acionável.
        receipt.update(classification="infra", detail="GitHub acceptance evidence unavailable or incomplete; check gh authentication/API access and retry.")
    return receipt


def _record_unverifiable_status(receipt: dict, status: dict, sha: str, app_id: int) -> str:
    """Retain observed status evidence without treating an actor as an App."""
    classification = "unverifiable_app"
    receipt["checks"].append({
        "name": status["context"], "id": status["id"], "url": status.get("target_url"),
        "head_sha": sha, "classification": classification,
        "conclusion": status["state"], "required_app_id": app_id,
    })
    receipt["detail"] = (
        "A required context exists as a commit status, but GitHub's status API does not "
        "expose its originating GitHub App ID; the configured app pin cannot be verified."
    )
    receipt["recovery"] = (
        "Obtain authoritative GitHub App attribution before retrying completion; "
        "do not remove the source pin or force completion. Use kanban_block to retain "
        "the task and workspace while this native capability is unavailable."
    )
    return classification


def _waived_cancelled_acceptance(pr, current, repo, branch, sha, outcomes, receipt,
                                 waiver, profile_home) -> bool:
    """Aceita check(s) cancelado(s) de infra sob dispensa nominal + prova equivalente.

    Só no ramo sem ``required_status_checks`` e com PR ``MERGED`` um run classificado
    ``infra`` (o que ``cancelled`` vira) deixa de bloquear, e apenas quando as quatro
    condições valem: dispensa nominal (autor ≠ assignee, com data e motivo), prova
    equivalente medida no próprio merge commit, merge commit contido na branch
    (``behind_by == 0``) e todos os outros runs do head verdes. Cada recusa deixa o
    recibo como hoje e só grava ``receipt["waiver_refused"]`` com o motivo curto.
    """
    if receipt.get("acceptance_mode") == "merged_no_required_checks_cancelled_proven":
        return False
    if not waiver or pr.get("state") != "MERGED":
        return False
    merge_commit = current.get("merge_commit_sha")
    if not re.fullmatch(r"[0-9a-f]{40}", merge_commit or ""):
        return False
    blocking = [x for x in outcomes if x not in _NON_BLOCKING]
    if not blocking:
        return False
    if any(x not in _WAIVABLE for x in blocking):
        offending = sorted({x for x in blocking if x not in _WAIVABLE})
        receipt["waiver_refused"] = (
            f"the waiver never covers {offending[0]}; only cancelled/infra runs are waivable")
        return False
    cancelled = sorted({c["name"] for c in receipt["checks"]
                        if c.get("classification") == "infra"})
    named = set((waiver.get("checks") or {}).keys())
    unnamed = set(cancelled) - named
    if unnamed:
        receipt["waiver_refused"] = (
            f"cancelled check(s) not named by the waiver: {', '.join(sorted(unnamed))}")
        return False
    extra = named - set(cancelled)
    if extra:
        receipt["waiver_refused"] = (
            f"waiver names check(s) that are not cancelled at head: {', '.join(sorted(extra))}")
        return False
    for name in cancelled:
        proof = (waiver["checks"][name] or {}).get("proof")
        proven = (
            isinstance(proof, dict)
            and all(isinstance(proof.get(key), str) and proof.get(key).strip()
                    for key in ("command", "output", "measured_at"))
            and str(proof.get("sha") or "").lower() == merge_commit.lower()
        )
        if not proven:
            receipt["waiver_refused"] = (
                f"no equivalent proof measured at the merge commit for {name}")
            return False
    compare = _api(f"repos/{repo}/compare/{merge_commit}...{branch}", profile_home=profile_home)
    behind = int(compare.get("behind_by") or 0)
    if compare.get("status") not in {"ahead", "identical"} or behind != 0:
        receipt["waiver_refused"] = (
            f"the merge commit is not contained in {branch!r} (behind_by={behind})")
        return False
    for check in receipt["checks"]:
        if check.get("classification") == "infra":
            check["classification"] = "waived"
            check["waived"] = True
    outcomes[:] = ["waived" if x == "infra" else x for x in outcomes]
    receipt.pop("cancelled_without_proof", None)
    receipt.pop("waiver_refused", None)
    receipt["acceptance_mode"] = "merged_waived_cancelled_check"
    receipt["waiver"] = {"author": waiver.get("author"), "at": waiver.get("at"),
                         "reason": waiver.get("reason")}
    waived_checks = []
    for name in cancelled:
        entry = waiver["checks"][name] or {}
        proof = entry.get("proof") or {}
        check = next(c for c in receipt["checks"] if c.get("name") == name)
        waived_checks.append({
            "name": name, "url": check.get("url"), "conclusion": check.get("conclusion"),
            "author": entry.get("author"), "at": entry.get("at"), "reason": entry.get("reason"),
            "proof": {"command": proof.get("command"), "output": proof.get("output"),
                      "measured_at": proof.get("measured_at"), "sha": proof.get("sha")},
        })
    waived_checks.sort(key=lambda c: c["name"])
    receipt["waived_checks"] = waived_checks
    receipt["detail"] = (
        f"The merged head {sha} has {len(cancelled)} cancelled check(s) "
        f"({', '.join(cancelled)}) waived by {waiver.get('author')!r} at {waiver.get('at')}; "
        f"equivalent proof was measured at the merge commit {merge_commit}."
    )
    return True


def _run_recency(run: dict) -> tuple[str, int]:
    """Order check-runs of one required context by GitHub recency (newest last).

    `filter=latest` is per check suite, so one head can carry several runs of the
    same context. `started_at` (UTC ISO 8601, `Z`) is the order GitHub uses to
    decide the merge; the run id breaks ties and stands in when it is missing.
    """
    started = run.get("started_at") or run.get("completed_at") or ""
    return (str(started), int(run.get("id") or 0))


def _newest_per_app(runs: list) -> list:
    """One check-run per reporting app: the newest of each context's attempts."""
    newest: dict = {}
    for run in runs:
        app = (run.get("app") or {}).get("id")
        keep = newest.get(app)
        if keep is None or _run_recency(run) > _run_recency(keep):
            newest[app] = run
    return [newest[key] for key in sorted(newest, key=str)]


def _classify(check: dict, sha: str, outcome: str | None, is_run: bool) -> str:
    if check.get("head_sha", check.get("sha")) != sha:
        return "stale"
    if is_run and check.get("status") != "completed":
        return "pending"
    if outcome is None:
        return "infra"
    return {"success": "success", "failure": "failure", "error": "infra", "pending": "pending",
            "neutral": "neutral", "skipped": "skipped"}.get(outcome, "infra")
