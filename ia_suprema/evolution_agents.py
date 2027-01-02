from __future__ import annotations

"""Bounded multi-agent workflow used by the autonomous evolution engine.

The runner talks only to the authenticated loopback Brain API. Research and
review tasks are read-only; implementation runs in the Brain's isolated
worktree and must pass the Brain's project checks before it can be reviewed.
No task is merged by this module.
"""

import json
import os
import re
import ssl
import stat
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .evolution_profiles import validate_diff_scope


CONFIG_DIR = Path.home() / ".config" / "ia-suprema"
TOKEN_FILE = CONFIG_DIR / "luma-internal-token"
MKCERT_ROOT = Path.home() / ".local" / "share" / "mkcert" / "rootCA.pem"
DEFAULT_BRAIN_URL = "https://127.0.0.1:8443"
AGENT_PRIORITY = ("goose", "codex", "copilot", "kiro", "antigravity")
TERMINAL_STATES = frozenset({"completed", "failed", "cancelled", "merged"})
MAX_RESEARCH_PROMPT_CHARS = 4800
RETRY_RESEARCH_PROMPT_CHARS = 3000


def _clip_prompt_text(value: Any, limit: int) -> str:
    text = str(value or "").strip()
    if len(text) <= limit:
        return text
    if limit <= 1:
        return "…"[:limit]
    clipped = text[:limit - 1].rsplit(" ", 1)[0].rstrip()
    return (clipped or text[:limit - 1]) + "…"


def _compact_research_prompt(prompt: str, max_chars: int = RETRY_RESEARCH_PROMPT_CHARS) -> str:
    """Shrink a research handoff while retaining objective, context, criteria and safety header."""
    text = str(prompt or "")
    max_chars = min(max_chars, max(1500, int(len(text) * 0.70)))
    objective_marker = "OBJETIVO:\n"
    context_marker = "\n\nCONTEXTO:\n"
    criteria_marker = "\n\nCRITÉRIOS DE SUCESSO:\n"
    delivery_marker = "\nENTREGA:"
    objective_at = text.find(objective_marker)
    context_at = text.find(context_marker, objective_at + len(objective_marker)) if objective_at >= 0 else -1
    criteria_at = text.find(criteria_marker, context_at + len(context_marker)) if context_at >= 0 else -1
    if min(objective_at, context_at, criteria_at) < 0:
        marker = "\n[Pesquisa resumida para caber na janela de contexto.]\n"
        tail_size = min(500, max_chars // 4)
        head_size = max(0, max_chars - len(marker) - tail_size)
        tail = text[-tail_size:] if tail_size else ""
        return (text[:head_size] + marker + tail)[:max_chars]

    head = text[:objective_at + len(objective_marker)]
    objective = text[objective_at + len(objective_marker):context_at]
    context = text[context_at + len(context_marker):criteria_at]
    criteria_and_delivery = text[criteria_at + len(criteria_marker):]
    criteria, found, delivery = criteria_and_delivery.partition(delivery_marker)
    delivery_text = (delivery_marker + delivery) if found else ""
    fixed_size = len(head) + len(context_marker) + len(criteria_marker) + len(delivery_text)
    available = max(0, max_chars - fixed_size)
    objective_budget = int(available * 0.30)
    context_budget = int(available * 0.48)
    criteria_budget = available - objective_budget - context_budget
    compact = (
        head + _clip_prompt_text(objective, objective_budget)
        + context_marker + _clip_prompt_text(context, context_budget)
        + criteria_marker + _clip_prompt_text(criteria, criteria_budget)
        + delivery_text
    )
    return compact[:max_chars]


def _is_context_overflow(result: dict[str, Any]) -> bool:
    detail = " ".join(
        str(result.get(key) or "")
        for key in ("error", "result", "message")
    )
    patterns = (
        r"exceeds? the available context size",
        r"context (?:size|window|length).{0,80}(?:exceed|limit|maximum|4096)",
        r"request\s*\(\d+\s*tokens?\)",
        r"too many tokens",
        r"maximum context length",
        r"prompt is too long",
    )
    return any(re.search(pattern, detail, re.IGNORECASE) for pattern in patterns)


class EvolutionBridgeError(RuntimeError):
    """The authenticated Brain bridge or an agent task failed."""


class BrainBridgeClient:
    """Small, TLS-verified client for the private loopback Brain API."""

    def __init__(
        self,
        base_url: str | None = None,
        token_file: Path | None = None,
        timeout: float = 20.0,
        poll_interval: float = 2.0,
    ) -> None:
        self.base_url = (base_url or os.environ.get("LUMA_BRAIN_URL") or DEFAULT_BRAIN_URL).rstrip("/")
        parsed = urllib.parse.urlsplit(self.base_url)
        if parsed.scheme != "https" or not parsed.hostname:
            raise EvolutionBridgeError("A ponte interna exige HTTPS com certificado verificado.")
        if parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise EvolutionBridgeError("A ponte de evolução aceita somente o Cérebro local.")
        self.token_file = Path(token_file or TOKEN_FILE).expanduser()
        self.timeout = max(2.0, min(60.0, float(timeout)))
        self.poll_interval = max(0.25, min(10.0, float(poll_interval)))
        self._token = self._read_token()
        self._ssl_context = ssl.create_default_context()
        if MKCERT_ROOT.is_file():
            try:
                self._ssl_context.load_verify_locations(cafile=str(MKCERT_ROOT))
            except (OSError, ssl.SSLError):
                # Keep the platform trust store; never disable certificate checks.
                pass

    def _read_token(self) -> str:
        try:
            if self.token_file.is_symlink():
                raise EvolutionBridgeError("O arquivo do token interno não pode ser link simbólico.")
            info = self.token_file.stat()
            if not stat.S_ISREG(info.st_mode):
                raise EvolutionBridgeError("O token interno não é um arquivo regular.")
            if hasattr(os, "getuid") and info.st_uid != os.getuid():
                raise EvolutionBridgeError("O token interno pertence a outro usuário.")
            if info.st_mode & 0o077:
                raise EvolutionBridgeError("As permissões do token interno devem ser 0600.")
            token = self.token_file.read_text(encoding="utf-8").strip()
        except EvolutionBridgeError:
            raise
        except OSError as exc:
            raise EvolutionBridgeError(
                "Token interno do Cérebro indisponível; inicie o serviço web da Luma."
            ) from exc
        if not 40 <= len(token) <= 256:
            raise EvolutionBridgeError("O token interno do Cérebro está vazio ou inválido.")
        return token

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        url = self.base_url + path
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(
            url,
            data=data,
            headers={
                "X-Luma-Internal-Token": self._token,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method=method.upper(),
        )
        try:
            with urllib.request.urlopen(
                request, timeout=self.timeout, context=self._ssl_context
            ) as response:
                raw = response.read(1_000_001)
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read(1200).decode("utf-8", errors="replace")
            except OSError:
                pass
            if exc.code in {401, 403}:
                raise EvolutionBridgeError("O Cérebro recusou a autenticação interna.") from exc
            raise EvolutionBridgeError(
                f"Falha na ponte do Cérebro (HTTP {exc.code}): {detail[:900]}"
            ) from exc
        except (OSError, TimeoutError, ssl.SSLError) as exc:
            raise EvolutionBridgeError(
                "Não foi possível acessar o Cérebro local. Confirme que ia-suprema-web.service está ativo."
            ) from exc
        if len(raw) > 1_000_000:
            raise EvolutionBridgeError("Resposta do Cérebro excedeu o limite de 1 MB.")
        try:
            result = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise EvolutionBridgeError("O Cérebro retornou uma resposta inválida.") from exc
        if not isinstance(result, dict):
            raise EvolutionBridgeError("Formato inesperado na resposta do Cérebro.")
        return result

    def inventory(self) -> dict[str, Any]:
        response = self._request("GET", "/api/internal/luma/agents/health")
        available = response.get("delegatable_agents")
        if not isinstance(available, list):
            raise EvolutionBridgeError("O Cérebro não informou os agentes com handshake confirmado.")
        normalized = [
            str(item).casefold()
            for item in available
            if isinstance(item, str) and str(item).casefold() in AGENT_PRIORITY
        ]
        rankings = response.get("performance_rankings")
        statuses = response.get("agents")
        return {
            "delegatable_agents": normalized,
            "performance_rankings": rankings if isinstance(rankings, dict) else {},
            "agent_statuses": statuses if isinstance(statuses, list) else [],
        }

    def agents(self) -> list[str]:
        return list(self.inventory()["delegatable_agents"])

    def submit(self, prompt: str, agent_id: str) -> dict[str, Any]:
        response = self._request(
            "POST", "/api/internal/luma/tasks",
            {"prompt": prompt[:12000], "agent_id": agent_id},
        )
        task = response.get("task")
        if not isinstance(task, dict) or not task.get("id"):
            raise EvolutionBridgeError("O Cérebro não retornou o identificador da tarefa.")
        return task

    def task(self, task_id: str) -> dict[str, Any]:
        response = self._request("GET", f"/api/internal/luma/tasks/{urllib.parse.quote(task_id, safe='')}")
        task = response.get("task")
        if not isinstance(task, dict):
            raise EvolutionBridgeError("O Cérebro não retornou o estado da tarefa.")
        return task

    def cancel(self, task_id: str) -> dict[str, Any]:
        response = self._request(
            "POST",
            f"/api/internal/luma/tasks/{urllib.parse.quote(task_id, safe='')}/cancel",
        )
        task = response.get("task")
        if not isinstance(task, dict):
            raise EvolutionBridgeError("O Cérebro não confirmou o cancelamento da tarefa.")
        return task

    def wait(
        self,
        task_id: str,
        on_update: Callable[[dict[str, Any]], None] | None = None,
        timeout_seconds: float = 3600.0,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + max(30.0, min(7200.0, float(timeout_seconds)))
        last_signature = None
        try:
            while time.monotonic() < deadline:
                task = self.task(task_id)
                state = str(task.get("state") or "unknown")
                pending = task.get("pending_permissions")
                pending_count = len(pending) if isinstance(pending, list) else 0
                signature = (state, pending_count, len(str(task.get("diff") or "")))
                if signature != last_signature and on_update is not None:
                    on_update({
                        "task_id": task_id,
                        "state": state,
                        "pending_permissions": pending_count,
                        "agent_id": str(task.get("agent_id") or ""),
                    })
                    last_signature = signature
                if state in TERMINAL_STATES:
                    return task
                if pending_count and on_update is not None:
                    # Provider permission prompts remain in the existing Brain UI.
                    # The evolution worker never chooses permission options.
                    on_update({
                        "task_id": task_id,
                        "state": "awaiting_permission",
                        "pending_permissions": pending_count,
                        "agent_id": str(task.get("agent_id") or ""),
                    })
                time.sleep(self.poll_interval)
            self.cancel(task_id)
            raise EvolutionBridgeError(
                f"A tarefa {task_id} excedeu o prazo e foi cancelada; "
                "o resultado não será tratado como concluído."
            )
        except BaseException:
            # A stopped evolution cycle must not leave a delegated CLI running.
            try:
                self.cancel(task_id)
            except Exception:
                pass
            raise


def _normalized_text(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", str(value or "").casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _approved_verdict(value: str) -> bool:
    text = _normalized_text(value)
    if "aprovado" not in text:
        return False
    return not any(
        phrase in text for phrase in (
            "reprovado", "aprovado com ressalva", "com ressalva",
            "nao aprovado", "nao foi aprovado", "nao aprovo",
        )
    )


class EvolutionAgentTeam:
    """Runs research -> implementation -> independent review, never over two at once."""

    def __init__(
        self,
        bridge: BrainBridgeClient,
        status_callback: Callable[..., None] | None = None,
        timeout_seconds: float = 3600.0,
    ) -> None:
        self.bridge = bridge
        self.status_callback = status_callback
        self.timeout_seconds = timeout_seconds

    def _status(self, stage: str, message: str, **extra: Any) -> None:
        if self.status_callback is not None:
            self.status_callback(stage=stage, message=message, **extra)

    @staticmethod
    def _choose_agents(
        available: list[str],
        rankings: dict[str, Any] | None = None,
    ) -> tuple[str, str, str]:
        ordered = [item for item in AGENT_PRIORITY if item in set(available)]
        if len(ordered) < 2:
            raise EvolutionBridgeError(
                "A evolução multiagente precisa de pelo menos dois agentes distintos "
                "com conectores ACP/Codex disponíveis."
            )
        rankings = rankings if isinstance(rankings, dict) else {}

        def ranked(category: str, excluded: set[str]) -> str | None:
            rows = rankings.get(category)
            if not isinstance(rows, list):
                return None
            for row in rows:
                if not isinstance(row, dict):
                    continue
                agent_id = str(row.get("agent_id") or "").casefold()
                if agent_id in ordered and agent_id not in excluded:
                    return agent_id
            return None

        researcher = ranked("research", set()) or ordered[0]
        implementer = ranked("coding", {researcher}) or next(
            item for item in ordered if item != researcher
        )
        distinct_reviewers = {researcher, implementer} if len(ordered) >= 3 else {implementer}
        reviewer = ranked("testing", distinct_reviewers) or next(
            (item for item in ordered if item not in distinct_reviewers),
            researcher,
        )
        if reviewer == implementer:
            raise EvolutionBridgeError("O revisor precisa ser diferente do implementador.")
        return researcher, implementer, reviewer

    def _run_role(
        self,
        role: str,
        agent_id: str,
        prompt: str,
        progress_prefix: str,
    ) -> dict[str, Any]:
        active_prompt = prompt
        retry_history: list[dict[str, Any]] = []
        max_attempts = 2 if progress_prefix == "research" else 1
        for attempt_number in range(max_attempts):
            self._status(
                "delegating",
                f"Enviando tarefa para {role} ({agent_id})."
                if attempt_number == 0 else
                f"Reenviando pesquisa com contexto reduzido para {agent_id}.",
            )
            submitted = self.bridge.submit(active_prompt, agent_id)
            task_id = str(submitted["id"])

            def update(item: dict[str, Any]) -> None:
                state = str(item.get("state") or "unknown")
                waiting = int(item.get("pending_permissions") or 0)
                message = (
                    f"{role}: aguardando autorização do agente ({waiting} solicitação(ões))."
                    if state == "awaiting_permission"
                    else f"{role}: {state}."
                )
                self._status(
                    "agent_permission" if state == "awaiting_permission" else "delegating",
                    message,
                    agent_task_id=task_id,
                    agent_state=state,
                )

            result = self.bridge.wait(
                task_id, on_update=update, timeout_seconds=self.timeout_seconds
            )
            payload = {
                "role": role,
                "agent_id": str(result.get("agent_id") or agent_id),
                "task_id": task_id,
                "state": str(result.get("state") or "unknown"),
                "diff_check": str(result.get("diff_check") or ""),
                "result": str(result.get("result") or "")[:12000],
                "error": str(result.get("error") or "")[:1500],
                "diff": str(result.get("diff") or "")[:80000],
                "branch": str(result.get("branch") or ""),
                "worktree": str(result.get("worktree") or ""),
                "pending_permissions": result.get("pending_permissions") or [],
            }
            if (
                attempt_number == 0
                and max_attempts > 1
                and payload["state"] == "failed"
                and _is_context_overflow(payload)
            ):
                compact = _compact_research_prompt(
                    active_prompt, max_chars=RETRY_RESEARCH_PROMPT_CHARS
                )
                if len(compact) < len(active_prompt):
                    retry_history.append({
                        "task_id": task_id,
                        "agent_id": agent_id,
                        "state": payload["state"],
                        "error": payload["error"][:500],
                    })
                    active_prompt = compact
                    continue
            if retry_history:
                payload["retry_history"] = retry_history
            return payload
        raise EvolutionBridgeError("A equipe não conseguiu concluir a tarefa após a recuperação de contexto.")

    def run(
        self,
        objective: str,
        context: str,
        success_criteria: str,
        inventory: dict[str, Any] | None = None,
        execution_profile: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        inventory = inventory if isinstance(inventory, dict) else self.bridge.inventory()
        profile = execution_profile if isinstance(execution_profile, dict) else {}
        profile_id = str(profile.get("id") or "")
        if execution_profile is not None and (
            not profile_id or profile.get("mode") != "agent_team"
        ):
            raise EvolutionBridgeError("Perfil de execução especializado inválido para a equipe multiagente.")
        available = inventory.get("delegatable_agents")
        if not isinstance(available, list):
            raise EvolutionBridgeError("Inventário de agentes inválido.")
        rankings = inventory.get("performance_rankings") or {}
        researcher_id, implementer_id, reviewer_id = self._choose_agents(available, rankings)
        self._status(
            "team_selected",
            "Equipe confirmada: pesquisa, implementação e revisão independente.",
            agents={
                "researcher": researcher_id,
                "implementer": implementer_id,
                "reviewer": reviewer_id,
                "available": available,
            },
            executor_profile=profile_id or "generic",
        )

        research_prompt = (
            "[EQUIPE DE PESQUISA — SOMENTE LEITURA]\n"
            "PAPEL: pesquisador técnico da evolução da Luma.\n"
            f"PERFIL ESPECIALIZADO: {profile_id or 'genérico'}\n"
            f"ESCOPO: {_clip_prompt_text(profile.get('scope') or 'Melhoria limitada ao objetivo e aos critérios.', 360)}\n"
            f"FOCO DA PESQUISA: {_clip_prompt_text(profile.get('research_focus') or 'Investigar causa observável e riscos.', 440)}\n"
            "Leia somente os arquivos e testes diretamente relacionados ao objetivo. "
            "Diferencie fatos observados de hipóteses; não modifique arquivos. Quando necessário, use apenas "
            "inspeções locais pelo terminal ACP isolado em Bubblewrap, sem rede, com o worktree somente leitura.\n\n"
            f"OBJETIVO:\n{_clip_prompt_text(objective, 1050)}\n\n"
            f"CONTEXTO:\n{_clip_prompt_text(context, 1500)}\n\n"
            f"CRITÉRIOS DE SUCESSO:\n{_clip_prompt_text(success_criteria, 520)}\n"
            "ENTREGA: arquivos/linhas relevantes, causa provável, alternativas, riscos e testes. "
            "Não alegue verificações não realizadas."
        )
        research_prompt = _compact_research_prompt(
            research_prompt, max_chars=MAX_RESEARCH_PROMPT_CHARS
        )
        research = self._run_role("pesquisador", researcher_id, research_prompt, "research")
        if research["state"] != "completed" or research["diff_check"] != "research-only" or research["diff"].strip():
            pending = research.get("pending_permissions")
            if isinstance(pending, (list, tuple)):
                pending_count = len(pending)
            elif isinstance(pending, (int, float)) and not isinstance(pending, bool):
                pending_count = max(0, int(pending))
            else:
                pending_count = 0
            reasons = []
            if pending_count:
                reasons.append(f"{pending_count} autorização(ões) pendente(s)")
            if research["state"] != "completed":
                reasons.append(f"estado={research['state']}")
            if research["diff_check"] != "research-only":
                reasons.append(f"diff_check={research['diff_check'] or 'ausente'} (esperado: research-only)")
            if research["diff"].strip():
                reasons.append(f"diff inesperado com {len(research['diff'].encode('utf-8'))} bytes")
            if research.get("error"):
                reasons.append("erro informado pelo agente")
            detail = "; ".join(reasons) or "contrato de leitura não confirmado"
            return {
                "decision": "blocked",
                "message": (
                    "A pesquisa foi bloqueada pelo contrato somente leitura: "
                    + detail + ". Implementação e revisão não foram iniciadas."
                ),
                "available_agents": available,
                "research": research,
                "implementation": None,
                "review": None,
            }

        allowed_paths = profile.get("allowed_paths") if isinstance(profile.get("allowed_paths"), list) else []
        invariants = profile.get("invariants") if isinstance(profile.get("invariants"), list) else []
        profile_directive = ""
        if profile:
            profile_directive = (
                f"PERFIL ESPECIALIZADO: {profile_id}\n"
                f"ESCOPO: {str(profile.get('scope') or '')[:900]}\n"
                f"FOCO DA IMPLEMENTAÇÃO: {str(profile.get('implementation_focus') or '')[:1000]}\n"
                "ARQUIVOS PERMITIDOS (allowlist estrita): "
                + ", ".join(str(item) for item in allowed_paths)[:1400]
                + "\nINVARIANTES OBRIGATÓRIAS: "
                + "; ".join(str(item) for item in invariants)[:1000]
                + "\n"
            )
        implementation_prompt = (
            "[AUTOAPERFEIÇOAMENTO — IMPLEMENTAÇÃO]\n"
            "PAPEL: implementador técnico. Você trabalha em um worktree isolado desta tarefa. "
            "Implemente somente a melhoria solicitada, acrescente testes e rode a suíte existente. "
            "Não faça commit, push, merge, publicação ou alterações em permissões, autenticação, "
            "segredos, sandbox ou limites de recursos. Não remova testes nem enfraqueça gates.\n"
            + profile_directive + "\n"
            f"OBJETIVO:\n{objective[:1800]}\n\nCONTEXTO:\n{context[:1800]}\n\n"
            f"PESQUISA VALIDADA:\n{research['result'][:4200]}\n\n"
            f"CRITÉRIOS DE ACEITAÇÃO:\n{success_criteria[:900]}\n"
            "Antes de concluir, confira o diff, sintaxe e testes. Descreva exatamente o que foi alterado."
        )
        implementation = self._run_role(
            "implementador", implementer_id, implementation_prompt, "implementation"
        )
        if (
            implementation["state"] != "completed"
            or implementation["diff_check"] != "passed"
            or not implementation["diff"].strip()
            or not implementation["worktree"]
        ):
            return {
                "decision": "blocked",
                "message": "A implementação não passou pela verificação automática; revisão e benchmark bloqueados.",
                "available_agents": available,
                "research": research,
                "implementation": implementation,
                "review": None,
            }

        scope_check = None
        if profile:
            scope_check = validate_diff_scope(
                str(implementation.get("diff") or ""), profile
            )
            if not scope_check["passed"]:
                return {
                    "decision": "blocked",
                    "message": (
                        "A candidata alterou arquivos fora do escopo autorizado; "
                        "revisão e benchmark bloqueados."
                    ),
                    "available_agents": available,
                    "agents": {
                        "researcher": researcher_id,
                        "implementer": implementer_id,
                        "reviewer": reviewer_id,
                    },
                    "execution_profile": profile_id,
                    "scope_check": scope_check,
                    "research": research,
                    "implementation": implementation,
                    "review": None,
                    "merge_policy": "O diff fora da allowlist nunca é revisado nem avaliado.",
                }

        # A reviewer must see the complete patch. A truncated diff cannot
        # support an independent approval, so require the implementation agent
        # to split oversized changes into smaller, auditable steps.
        review_diff = str(implementation.get("diff") or "")
        if len(review_diff) > 4300:
            return {
                "decision": "review-incomplete",
                "message": (
                    "O diff excede o limite seguro de revisão independente. "
                    "A candidata não será aprovada com base em um patch parcial; "
                    "solicite ao implementador uma alteração menor."
                ),
                "available_agents": available,
                "agents": {
                    "researcher": researcher_id,
                    "implementer": implementer_id,
                    "reviewer": reviewer_id,
                },
                "research": research,
                "implementation": implementation,
                "review": None,
                "merge_policy": "Nenhuma integração é permitida sem revisão integral do diff.",
            }

        review_prompt = (
            "[REVISÃO DE CÓDIGO — SOMENTE LEITURA]\n"
            "PAPEL: revisor independente. Revise o diff e os resultados sem alterar arquivos. "
            "Use somente inspeções locais no terminal ACP isolado em Bubblewrap, com o worktree somente leitura. "
            "Procure bugs, regressões, falhas de segurança, mudanças fora "
            "do escopo, testes frágeis e descumprimento dos critérios. Não aceite a conclusão "
            "do implementador sem evidência.\n"
            f"PERFIL ESPECIALIZADO: {profile_id or 'genérico'}\n"
            f"FOCO DA REVISÃO: {str(profile.get('review_focus') or 'Revisar correção, riscos e testes.')[:1000]}\n"
            f"ESCOPO VALIDADO: {json.dumps(scope_check, ensure_ascii=False)[:1200]}\n\n"
            f"OBJETIVO:\n{objective[:1200]}\n\n"
            f"CRITÉRIOS:\n{success_criteria[:700]}\n\n"
            f"RELATÓRIO DO IMPLEMENTADOR:\n{implementation['result'][:1600]}\n\n"
            f"VERIFICAÇÃO AUTOMÁTICA:\n{implementation['diff_check'][:900]}\n\n"
            f"DIFF:\n{implementation['diff'][:4300]}\n"
            "\nENTREGA: veredito APROVADO, APROVADO COM RESSALVAS ou REPROVADO; "
            "liste achados por severidade com arquivo/trecho e testes ausentes. "
            "Não altere o worktree."
        )
        review = self._run_role("revisor", reviewer_id, review_prompt, "review")
        review_clean = (
            review["state"] == "completed"
            and review["diff_check"] == "review-only"
            and not review["diff"].strip()
        )
        approved = review_clean and _approved_verdict(review["result"])
        return {
            "decision": "review-ready" if approved else "review-incomplete",
            "message": (
                "Implementação verificada e revisão independente aprovada; candidata ainda isolada."
                if approved else
                "A revisão independente não aprovou integralmente a candidata; nada deve ser integrado."
            ),
            "available_agents": available,
            "agents": {
                "researcher": researcher_id,
                "implementer": implementer_id,
                "reviewer": reviewer_id,
            },
            "performance_rankings_used": rankings,
            "agent_statuses": inventory.get("agent_statuses") or [],
            "execution_profile": profile_id or "generic",
            "scope_check": scope_check,
            "research": research,
            "implementation": implementation,
            "review": review,
            "candidate": {
                "branch": implementation["branch"],
                "worktree": implementation["worktree"],
                "task_id": implementation["task_id"],
            },
            "merge_policy": (
                "Nenhum merge é automático. A candidata precisa passar pelo benchmark pareado e "
                "continuar sujeita à autorização explícita de integração."
            ),
        }
