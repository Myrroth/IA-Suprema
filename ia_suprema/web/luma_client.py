from __future__ import annotations

import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable


TOKEN_FILE = Path.home() / ".config" / "ia-suprema" / "luma-internal-token"
BASE_URL = "https://127.0.0.1:8443"


class LumaTaskClient:
    """Local authenticated bridge from desktop Luma to the web BrainService."""

    @property
    def available(self) -> bool:
        return TOKEN_FILE.is_file()

    def _request(
        self, path: str, *, payload: dict[str, Any] | None = None,
        timeout: int = 120, method: str | None = None,
    ) -> dict[str, Any]:
        try:
            token = TOKEN_FILE.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise RuntimeError("A ponte local com o Cérebro não está configurada. Inicie o servidor web da Luma.") from exc
        if not token or len(token) > 256:
            raise RuntimeError("O token interno local da Luma está inválido.")
        url = BASE_URL + path
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(
            url,
            data=data,
            headers={
                "X-Luma-Internal-Token": token,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method=method or ("POST" if data is not None else "GET"),
        )
        try:
            context = ssl.create_default_context()
            with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
                result = json.loads(response.read(1_000_000).decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                detail = json.loads(exc.read().decode("utf-8")).get("detail", "")
            except (OSError, ValueError, AttributeError):
                detail = ""
            if exc.code in {401, 403}:
                raise RuntimeError("A autenticação local da Luma foi recusada. Reinicie o serviço web para renovar a ponte.") from exc
            raise RuntimeError(str(detail or f"Servidor da Luma respondeu HTTP {exc.code}")[:800]) from exc
        except (OSError, ValueError, urllib.error.URLError) as exc:
            raise RuntimeError(
                "Não foi possível alcançar o Cérebro central. Confirme que ia-suprema-web está ativo "
                "e que o certificado local está confiável."
            ) from exc
        if not isinstance(result, dict):
            raise RuntimeError("Resposta inválida do Cérebro central.")
        return result

    def server_ready(self) -> bool:
        """Check the loopback coordinator quickly; used to protect shared model lifetime."""
        try:
            result = self._request("/api/internal/luma/status", timeout=2)
            return bool(result.get("ok") and result.get("task_service"))
        except (OSError, RuntimeError, ValueError):
            return False

    def pending_action(self) -> dict[str, Any] | None:
        """Read the web companion's pending action over the authenticated loopback bridge."""
        result = self._request("/api/internal/luma/pending-action", timeout=1)
        action = result.get("action")
        return action if isinstance(action, dict) else None

    def resolve_pending_action(self, approved: bool, action_id: str) -> dict[str, Any]:
        """Approve/reject only the exact action preview previously shown by the terminal."""
        if not isinstance(approved, bool) or not isinstance(action_id, str) or len(action_id) != 32:
            raise ValueError("Decisão ou identificador de ação inválido.")
        result = self._request(
            "/api/internal/luma/action",
            payload={"approved": approved, "action_id": action_id},
            timeout=120,
        )
        if result.get("kind") not in {"action", "message"}:
            raise RuntimeError("O servidor não confirmou a decisão sobre a ação.")
        return result

    def submit(self, prompt: str, agent_id: str = "auto") -> dict[str, Any]:
        return self._request(
            "/api/internal/luma/tasks",
            payload={"prompt": prompt, "agent_id": agent_id},
        )

    def get_task(self, task_id: str, *, timeout: int = 8) -> dict[str, Any] | None:
        if not task_id or len(task_id) != 12:
            raise ValueError("Identificador de tarefa inválido.")
        result = self._request(
            "/api/internal/luma/tasks/" + urllib.parse.quote(task_id, safe=""),
            timeout=max(2, min(15, int(timeout))),
        )
        task = result.get("task")
        return task if isinstance(task, dict) else None

    def merge_task(self, task_id: str) -> dict[str, Any]:
        """Integrate a completed, independently verified task into the local workspace."""
        if not task_id or len(task_id) != 12:
            raise ValueError("Identificador de tarefa inválido.")
        result = self._request(
            "/api/internal/luma/tasks/" + urllib.parse.quote(task_id, safe="") + "/merge",
            payload={},
            timeout=120,
        )
        task = result.get("task")
        if not isinstance(task, dict) or task.get("state") != "merged":
            raise RuntimeError("O Cérebro não confirmou a integração local da tarefa.")
        return task

    def resolve_permission(
        self, task_id: str, permission_id: str, option_id: str
    ) -> None:
        if not task_id or len(task_id) != 12 or not permission_id or len(permission_id) != 12:
            raise ValueError("Identificador de tarefa ou permissão inválido.")
        if not option_id or len(option_id) > 160:
            raise ValueError("Opção de autorização inválida.")
        path = (
            "/api/internal/luma/tasks/" + urllib.parse.quote(task_id, safe="")
            + "/permissions/" + urllib.parse.quote(permission_id, safe="")
        )
        result = self._request(path, payload={"option_id": option_id}, timeout=8)
        if not result.get("ok"):
            raise RuntimeError("O Cérebro não confirmou a decisão de autorização.")


    def create_mission_artifact(
        self,
        mission_id: str,
        step_id: str,
        name: str,
        media_type: str,
        content: str,
        source_task_id: str = "",
    ) -> dict[str, Any]:
        if not isinstance(mission_id, str) or len(mission_id) != 12:
            raise ValueError("Identificador de missão inválido.")
        if not isinstance(step_id, str) or len(step_id) != 15:
            raise ValueError("Identificador de etapa inválido.")
        if not isinstance(content, str) or len(content.encode("utf-8")) > 8192:
            raise ValueError("O artefato precisa ser texto com no máximo 8 KiB.")
        path = (
            "/api/internal/luma/missions/" + urllib.parse.quote(mission_id, safe="")
            + "/artifacts"
        )
        response = self._request(
            path,
            payload={
                "step_id": step_id, "name": name, "media_type": media_type,
                "content": content, "source_task_id": source_task_id,
            },
            timeout=10,
        )
        artifact = response.get("artifact")
        if not isinstance(artifact, dict) or not artifact.get("sha256"):
            raise RuntimeError("O Cérebro não confirmou a gravação do artefato.")
        return artifact

    def list_mission_artifacts(
        self,
        mission_id: str,
        step_ids: list[str] | None = None,
        *,
        include_content: bool = True,
    ) -> list[dict[str, Any]]:
        if not isinstance(mission_id, str) or len(mission_id) != 12:
            raise ValueError("Identificador de missão inválido.")
        if step_ids is not None and (
            not isinstance(step_ids, list) or len(step_ids) > 4
            or any(not isinstance(item, str) or len(item) != 15 for item in step_ids)
            or len(set(step_ids)) != len(step_ids)
        ):
            raise ValueError("Seleção de etapas inválida.")
        if step_ids is not None and not step_ids:
            return []
        query: list[tuple[str, str]] = [("include_content", str(bool(include_content)).lower())]
        if step_ids:
            query.extend(("step_ids", item) for item in step_ids)
        path = (
            "/api/internal/luma/missions/" + urllib.parse.quote(mission_id, safe="")
            + "/artifacts?" + urllib.parse.urlencode(query)
        )
        response = self._request(path, timeout=10)
        artifacts = response.get("artifacts", [])
        if not isinstance(artifacts, list):
            raise RuntimeError("O Cérebro retornou uma lista de artefatos inválida.")
        return artifacts

    def create_mission(
        self, goal: str, steps: list[dict[str, Any]], start_request_id: str = ""
    ) -> dict[str, Any]:
        payload = {"goal": goal, "steps": steps}
        if start_request_id:
            if not isinstance(start_request_id, str) or len(start_request_id) != 12:
                raise ValueError("Identificador da solicitação de missão inválido.")
            payload["start_request_id"] = start_request_id
        result = self._request(
            "/api/internal/luma/missions",
            payload=payload,
            timeout=15,
        )
        mission = result.get("mission")
        if not isinstance(mission, dict) or not mission.get("id"):
            raise RuntimeError("O Cérebro não confirmou a criação da missão.")
        return mission

    def update_mission(self, mission_id: str, update: dict[str, Any]) -> dict[str, Any]:
        if not mission_id or len(mission_id) != 12 or not isinstance(update, dict):
            raise ValueError("Identificador ou atualização de missão inválidos.")
        result = self._request(
            "/api/internal/luma/missions/" + urllib.parse.quote(mission_id, safe=""),
            payload=update, timeout=15, method="PATCH",
        )
        mission = result.get("mission")
        if not isinstance(mission, dict):
            raise RuntimeError("O Cérebro não confirmou a atualização da missão.")
        return mission

    def get_mission(self, mission_id: str) -> dict[str, Any] | None:
        if not mission_id or len(mission_id) != 12:
            raise ValueError("Identificador de missão inválido.")
        result = self._request(
            "/api/internal/luma/missions/" + urllib.parse.quote(mission_id, safe=""),
            timeout=8,
        )
        mission = result.get("mission")
        return mission if isinstance(mission, dict) else None

    def list_missions(self, limit: int = 30) -> list[dict[str, Any]]:
        limit = max(1, min(100, int(limit)))
        result = self._request(f"/api/internal/luma/missions?limit={limit}", timeout=8)
        missions = result.get("missions", [])
        return missions if isinstance(missions, list) else []

    def resume_mission(self, mission_id: str) -> dict[str, Any]:
        if not mission_id or len(mission_id) != 12:
            raise ValueError("Identificador de missão inválido.")
        result = self._request(
            "/api/internal/luma/missions/" + urllib.parse.quote(mission_id, safe="") + "/resume",
            payload={}, timeout=15,
        )
        mission = result.get("mission")
        if not isinstance(mission, dict):
            raise RuntimeError("O Cérebro não confirmou a retomada da missão.")
        return mission




    def get_mission_start_request(self, request_id: str) -> dict[str, Any]:
        if not isinstance(request_id, str) or len(request_id) != 12:
            raise ValueError("Identificador da solicitação de missão inválido.")
        response = self._request(
            "/api/internal/luma/mission-start-requests/by-id/"
            + urllib.parse.quote(request_id, safe=""),
            timeout=8,
        )
        request = response.get("request")
        if not isinstance(request, dict):
            raise RuntimeError("O Cérebro não retornou o estado da solicitação de missão.")
        return request

    def pending_mission_start_request(self) -> dict[str, Any] | None:
        result = self._request(
            "/api/internal/luma/mission-start-requests/pending", timeout=1
        )
        request = result.get("request")
        return request if isinstance(request, dict) else None

    def update_mission_start_request(
        self,
        request_id: str,
        state: str,
        *,
        mission_id: str = "",
        result: str = "",
        error: str = "",
    ) -> dict[str, Any]:
        if not isinstance(request_id, str) or len(request_id) != 12:
            raise ValueError("Identificador da solicitação de missão inválido.")
        if state not in {"running", "rejected", "created", "failed"}:
            raise ValueError("Decisão sobre a solicitação de missão inválida.")
        response = self._request(
            "/api/internal/luma/mission-start-requests/"
            + urllib.parse.quote(request_id, safe=""),
            payload={
                "state": state, "mission_id": str(mission_id)[:32],
                "result": str(result)[:1200], "error": str(error)[:1200],
            },
            timeout=8,
            method="PATCH",
        )
        updated = response.get("request")
        if not isinstance(updated, dict):
            raise RuntimeError("O Cérebro não confirmou a decisão sobre a criação da missão.")
        return updated

    def pending_mission_resume_request(self) -> dict[str, Any] | None:
        """Read one mobile-originated mission resume request for terminal review."""
        result = self._request(
            "/api/internal/luma/mission-resume-requests/pending", timeout=1
        )
        request = result.get("request")
        return request if isinstance(request, dict) else None

    def update_mission_resume_request(
        self, request_id: str, state: str, *, result: str = "", error: str = ""
    ) -> dict[str, Any]:
        if not isinstance(request_id, str) or len(request_id) != 12:
            raise ValueError("Identificador da solicitação de retomada inválido.")
        if state not in {"running", "rejected", "completed", "failed"}:
            raise ValueError("Decisão sobre a solicitação inválida.")
        response = self._request(
            "/api/internal/luma/mission-resume-requests/"
            + urllib.parse.quote(request_id, safe=""),
            payload={"state": state, "result": str(result)[:1200], "error": str(error)[:1200]},
            timeout=8,
            method="PATCH",
        )
        updated = response.get("request")
        if not isinstance(updated, dict):
            raise RuntimeError("O Cérebro não confirmou a decisão sobre a retomada.")
        return updated

    def wait_for_task(
        self,
        task_id: str,
        *,
        permission_handler: Callable[[dict[str, Any]], bool] | None = None,
        timeout: int = 1860,
        poll_interval: float = 2.0,
    ) -> dict[str, Any]:
        """Wait for a delegated task and relay every external permission to Luma's UI.

        Missing UI approval handlers fail closed: only a reject-once option is selected.
        """
        if not task_id or len(task_id) != 12:
            raise ValueError("Identificador de tarefa inválido.")
        deadline = time.monotonic() + max(1, min(1860, int(timeout)))
        handled_permissions: set[str] = set()

        while True:
            task = self.get_task(task_id)
            if task is None:
                raise RuntimeError(f"A tarefa delegada {task_id} não foi encontrada no Cérebro.")

            for permission in task.get("pending_permissions", []):
                permission_id = str(permission.get("id", ""))
                if not permission_id or permission_id in handled_permissions:
                    continue
                handled_permissions.add(permission_id)

                payload = permission.get("payload") or {}
                options = payload.get("options") or []
                allow = next((item for item in options if item.get("kind") == "allow_once"), None)
                reject = next((item for item in options if item.get("kind") == "reject_once"), None)

                approved = False
                if allow is not None and permission_handler is not None:
                    try:
                        approved = bool(permission_handler(permission))
                    except Exception:
                        approved = False

                selected = allow if approved else reject
                if selected is None:
                    # Never improvise an approval when the protocol offers no safe option.
                    raise RuntimeError(
                        "O agente pediu uma permissão sem opção segura de autorização ou recusa."
                    )
                self.resolve_permission(task_id, permission_id, str(selected.get("optionId", "")))

            state = str(task.get("state", ""))
            if state in {"completed", "failed", "merged"}:
                return task
            if time.monotonic() >= deadline:
                return {**task, "wait_timed_out": True}
            time.sleep(max(0.25, min(10.0, float(poll_interval))))
