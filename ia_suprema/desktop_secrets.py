from __future__ import annotations

import secrets
import shutil
import subprocess


_APPLICATION = "ia-suprema"
_PURPOSE = "desktop-restore-token"
_LABEL = "Luma — autorização persistente do desktop"


def _attributes(purpose: str = _PURPOSE, session: str = "remote-control") -> list[str]:
    return [
        "application", _APPLICATION,
        "purpose", purpose,
        "session", session,
    ]


def _run_secret_tool(
    action: str,
    *,
    token: str | None = None,
    purpose: str = _PURPOSE,
    session: str = "remote-control",
) -> subprocess.CompletedProcess[str]:
    executable = shutil.which("secret-tool")
    if not executable:
        raise RuntimeError(
            "Armazenamento seguro indisponível: instale libsecret/secret-tool e "
            "configure o KDE Wallet ou outro provedor Secret Service."
        )
    command = [executable, action]
    if action == "store":
        command.append("--label=" + _LABEL)
    command.extend(_attributes(purpose, session))
    try:
        run_options = {
            "capture_output": True,
            "text": True,
            "timeout": 10,
            "check": False,
        }
        if action == "store":
            # Passing input= makes subprocess.run create the pipe itself.
            run_options["input"] = token
        else:
            run_options["stdin"] = subprocess.DEVNULL
        return subprocess.run(command, **run_options)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("O cofre de segredos não respondeu à solicitação da Luma.") from exc


def _validate_token(token: str) -> str:
    if (
        not isinstance(token, str)
        or not token
        or len(token) > 2048
        or any(not character.isprintable() or character.isspace() for character in token)
    ):
        raise ValueError("O portal retornou um token de restauração inválido.")
    return token


def probe_secret_service() -> None:
    """Verify the Secret Service can store and delete a test item before requesting persistence."""
    session = "probe-" + secrets.token_hex(12)
    marker = "luma-secret-service-probe-" + secrets.token_hex(16)
    stored = False
    try:
        result = _run_secret_tool(
            "store", token=marker, purpose="desktop-persistence-probe", session=session
        )
        if result.returncode != 0:
            raise RuntimeError(
                "O cofre Secret Service não aceitou uma gravação de teste. "
                "Desbloqueie o KDE Wallet e tente novamente."
            )
        stored = True
    finally:
        if stored:
            cleared = _run_secret_tool(
                "clear", purpose="desktop-persistence-probe", session=session
            )
            if cleared.returncode != 0:
                raise RuntimeError(
                    "Não foi possível remover a entrada de teste do cofre de segredos."
                )


def load_restore_token() -> str | None:
    result = _run_secret_tool("lookup")
    if result.returncode != 0:
        return None
    value = result.stdout.strip()
    return _validate_token(value) if value else None


def store_restore_token(token: str) -> None:
    safe_token = _validate_token(token)
    # The XDG token is single-use. Remove the consumed token first so duplicate
    # Secret Service items cannot make a later lookup return stale credentials.
    clear_restore_token()
    result = _run_secret_tool("store", token=safe_token)
    if result.returncode != 0:
        raise RuntimeError(
            "O portal concedeu persistência, mas a Luma não conseguiu guardar o token "
            "no cofre seguro. A sessão não será mantida como autorização persistente."
        )


def clear_restore_token() -> None:
    result = _run_secret_tool("clear")
    if result.returncode != 0:
        # A ausência do item já é o estado desejado; report provider errors only when
        # the backend emitted a diagnostic. A later persistence preflight tests the vault.
        if result.stderr.strip():
            raise RuntimeError("Não consegui remover a autorização salva do cofre de segredos.")
