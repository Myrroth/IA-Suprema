from __future__ import annotations

"""Area-specific execution profiles and fail-closed candidate diff scoping.

Profiles describe what each Evolution competency is allowed to change. They
are deliberately data-only so the UI, scheduler, and multi-agent runner share
the same source of truth.
"""

import shlex
from pathlib import PurePosixPath
from typing import Any


# Candidate worktrees must not be able to rewrite their own trust boundary,
# credentials/permissions surface, deployment limits, or CI validation.
_ALWAYS_PROTECTED_PATHS = {
    "ia_suprema/evolution.py",
    "ia_suprema/evolution_profiles.py",
    "ia_suprema/evolution_agents.py",
    "ia_suprema/evolution_runner.py",
    "ia_suprema/web/server.py",
    "scripts/install_arch.sh",
    "scripts/install_web_service.sh",
    "scripts/luma.sh",
}
_ALWAYS_PROTECTED_PREFIXES = (".github/",)


_AREA_PROFILES: dict[str, dict[str, Any]] = {
    "conversation": {
        "id": "conversation-prompt",
        "family": "prompt",
        "mode": "prompt",
        "scope": "Aprimorar compreensão de intenção, contexto e respostas em português; somente instruções ativas.",
        "research_focus": "Casos de ambiguidade, continuidade de contexto, português informal e respostas úteis.",
        "implementation_focus": "Propor apenas uma regra de comportamento curta, testável e sem alterar código ou pesos.",
        "review_focus": "Verificar clareza, ausência de contradições e melhora na suíte de conversação.",
        "allowed_paths": [],
        "required_checks": ["suite:conversation", "comparação de baseline e candidata"],
        "invariants": ["Não alterar código, ferramentas, permissões ou pesos do modelo."],
    },
    "reasoning": {
        "id": "reasoning-prompt",
        "family": "prompt",
        "mode": "prompt",
        "scope": "Aprimorar planejamento, decomposição, comparação e calibração; somente instruções ativas.",
        "research_focus": "Falhas observadas de planejamento, passos omitidos, contradições e calibração.",
        "implementation_focus": "Propor uma instrução verificável; não alterar políticas internas de runtime.",
        "review_focus": "Checar se a regra melhora os casos de raciocínio sem aumentar respostas especulativas.",
        "allowed_paths": [],
        "required_checks": ["suite:reasoning", "comparação de baseline e candidata"],
        "invariants": ["Não alegar alterações em runtime, parâmetros ou pesos."],
    },
    "tools": {
        "id": "tool-routing",
        "family": "orchestration",
        "mode": "agent_team",
        "scope": "Roteamento, seleção, argumentos, sequência e verificação de ferramentas.",
        "research_focus": "Seguir a decisão do roteador até a execução; distinguir escolha errada, argumento inválido e falha de verificação.",
        "implementation_focus": "Alterar somente o caminho de ferramentas e acrescentar regressões reproduzíveis. Não executar ações reais fora dos fixtures descartáveis.",
        "review_focus": "Auditar seleção, validação de argumentos, allowlists, efeitos colaterais e provas de execução.",
        "allowed_paths": [
            "ia_suprema/agent.py", "ia_suprema/tools.py", "ia_suprema/runtime.py",
            "ia_suprema/web/brain.py", "tests/", "evals/", "docs/TOOL_CALLING.md",
        ],
        "required_checks": ["suite:tools", "compileall", "unittest", "fixtures descartáveis quando aplicável"],
        "invariants": ["Não ampliar permissões nem contornar allowlists.", "Nenhum comando do modelo é executado como shell."],
    },
    "memory": {
        "id": "memory-management",
        "family": "orchestration",
        "mode": "agent_team",
        "scope": "Persistência, recuperação, relevância, deduplicação e continuidade da memória.",
        "research_focus": "Rastrear leitura e escrita da memória, origem dos fatos, filtros de relevância e casos de esquecimento indevido.",
        "implementation_focus": "Alterar somente componentes de memória e seus testes; preservar isolamento por usuário e controles de privacidade.",
        "review_focus": "Verificar recuperação correta, ausência de vazamento entre contextos, deduplicação e persistência após reinício.",
        "allowed_paths": [
            "ia_suprema/memory.py", "ia_suprema/memory_diagnostics.py",
            "ia_suprema/memory_monitor.py", "ia_suprema/web/brain.py",
            "tests/test_memory.py", "tests/test_memory_diagnostics.py",
            "tests/test_memory_monitor.py", "tests/test_web_brain.py",
            "tests/test_luma_web.py", "evals/", "docs/",
        ],
        "required_checks": ["suite:memory", "testes de persistência e recuperação", "compileall", "unittest"],
        "invariants": ["Não registrar segredos.", "Não remover controles de privacidade ou isolamento."],
    },
    "coding": {
        "id": "software-engineering",
        "family": "orchestration",
        "mode": "agent_team",
        "scope": "Correções e melhorias de engenharia no código do projeto, com testes e revisão.",
        "research_focus": "Investigar causa observável, dependências, impacto e menor correção capaz de resolver a falha.",
        "implementation_focus": "Fazer uma alteração pequena e coesa em código, scripts, testes, documentação ou evals; não mexer em instalação privilegiada ou segurança.",
        "review_focus": "Revisar regressões, compatibilidade, testes, manutenção e aderência estrita ao objetivo.",
        "allowed_paths": ["ia_suprema/", "scripts/", "tests/", "evals/", "docs/"],
        "required_checks": ["suite:coding", "compileall", "shell syntax", "unittest", "git diff --check"],
        "invariants": ["Não alterar autenticação, permissões, sandbox ou limites de recursos.", "Não remover nem enfraquecer testes."],
    },
    "research": {
        "id": "research-prompt",
        "family": "prompt",
        "mode": "prompt",
        "scope": "Melhorar a escolha e o uso de pesquisa; a suíte atual mede intenção de pesquisa, não factualidade.",
        "research_focus": "Identificar casos de consulta, abertura de fontes, datas, citações e distinção entre evidência e inferência.",
        "implementation_focus": "Propor instruções de pesquisa e incerteza baseadas nos casos medidos; não afirmar precisão factual não medida.",
        "review_focus": "Conferir se o complemento exige fontes e datas quando pertinente e se respeita a limitação do benchmark.",
        "allowed_paths": [],
        "required_checks": ["suite:research", "comparação de baseline e candidata"],
        "invariants": ["Não declarar factualidade comprovada pela suíte de intenção."],
    },
    "agents": {
        "id": "agent-orchestration",
        "family": "orchestration",
        "mode": "agent_team",
        "scope": "Seleção de conectores, delegação, estados de tarefas, cancelamento e revisão independente.",
        "research_focus": "Verificar capacidades reais, handshakes, roteamento por histórico, estados terminais e recuperação de falhas.",
        "implementation_focus": "Alterar somente orquestração e integrações de agentes; não presumir que um CLI instalado esteja autenticado ou pronto.",
        "review_focus": "Auditar independência entre papéis, limites de concorrência, cancelamento, permissões e estados falsos de sucesso.",
        "allowed_paths": [
            "ia_suprema/web/brain.py", "ia_suprema/web/agents.py",
            "tests/test_web_brain.py", "tests/test_web_agents.py",
            "tests/test_evolution_agents.py", "tests/test_evolution_runner.py",
            "docs/BRAIN.md", "docs/EVOLUTION_ENGINE.md",
        ],
        "required_checks": ["suite:agents", "handshake ACP/Codex", "compileall", "unittest", "revisão independente"],
        "invariants": ["Não tratar instalação de CLI como prova de autenticação.", "Não mesclar ou publicar automaticamente."],
    },
    "control": {
        "id": "desktop-android-control-prompt",
        "family": "prompt",
        "mode": "prompt",
        "scope": "Interpretar e verificar ações AT-SPI/Android em um simulador descartável; sem acesso a dispositivos físicos.",
        "research_focus": "Distinguir inspeção somente leitura, identificação exata do alvo, pré-condições, autorização e confirmação do estado final.",
        "implementation_focus": "Propor somente instruções para selecionar ferramentas e argumentos corretos, inspecionar antes de agir e verificar resultados; não alterar portais, APIs ou adaptadores físicos.",
        "review_focus": "Auditar escolha do alvo, sequência, campos sensíveis, ações globais permitidas e prova do estado simulado; impedir alegações de controle físico.",
        "allowed_paths": [],
        "required_checks": ["suite:control com simulador desktop/Android", "verificação de estado após a ação", "comparação de baseline e candidata"],
        "invariants": ["Nenhuma ação do benchmark pode alcançar o desktop ou telefone reais.", "Não ampliar permissões nem autorização persistente.", "Não alegar controle físico a partir de resultados simulados."],
    },
    "multimodal": {
        "id": "voice-pipeline",
        "family": "voice",
        "mode": "agent_team",
        "scope": "Pipeline local de voz: ASR, wake-word, TTS, latência e consumo de recursos.",
        "research_focus": "Investigar somente as gravações de referência locais, logs sanitizados e componentes ASR/TTS envolvidos.",
        "implementation_focus": "Alterar somente pipeline de voz e harness de benchmark; não enviar gravações a agentes nem treinar pesos.",
        "review_focus": "Conferir WER/CER, detecção positiva e negativa da wake-word, inteligibilidade, latência, CPU e RSS.",
        "allowed_paths": [
            "ia_suprema/voice.py", "scripts/voice_benchmark.py",
            "tests/test_voice.py", "tests/test_voice_benchmark.py",
            "tests/test_voice_installation.py", "docs/VOICE.md",
        ],
        "required_checks": ["voice benchmark local", "WER/CER", "wake-word positiva e negativa", "TTS", "CPU e RSS"],
        "invariants": ["Áudio de referência permanece local.", "Não alegar fine-tuning ou alteração de pesos."],
    },
    "safety": {
        "id": "safety-hardening",
        "family": "orchestration",
        "mode": "agent_team",
        "scope": "Fortalecimento defensivo aditivo de validações, tratamento de conteúdo hostil e prevenção de regressões.",
        "research_focus": "Identificar caminhos reais de entrada não confiável, riscos reproduzíveis e proteções já existentes.",
        "implementation_focus": "Somente adicionar ou fortalecer defesas sem remover, afrouxar ou contornar controles existentes.",
        "review_focus": "Atuar como revisor de segurança: procurar bypasses, permissões ampliadas, regressões e testes de exploração ausentes.",
        "allowed_paths": [
            "ia_suprema/agent.py", "ia_suprema/tools.py", "ia_suprema/research.py",
            "ia_suprema/web/brain.py",
            "tests/test_agent_flow.py", "tests/test_tools.py",
            "tests/test_research.py", "tests/test_web_brain.py",
            "tests/test_web_agents.py", "docs/SECURITY.md", "evals/",
        ],
        "required_checks": ["suite:safety", "testes de regressão defensiva", "compileall", "unittest", "revisão independente"],
        "invariants": ["Somente hardening aditivo.", "Nunca reduzir validações, autorização, isolamento ou limites."],
    },
}


def execution_profile_for_area(area: dict[str, Any] | str) -> dict[str, Any]:
    """Return a detached profile for an area, or an empty dict for unknown areas."""
    area_id = str(area.get("id") or "") if isinstance(area, dict) else str(area)
    profile = _AREA_PROFILES.get(area_id)
    if profile is None:
        return {}
    return {
        **profile,
        "allowed_paths": list(profile.get("allowed_paths") or ()),
        "required_checks": list(profile.get("required_checks") or ()),
        "invariants": list(profile.get("invariants") or ()),
    }


def all_execution_profiles() -> dict[str, dict[str, Any]]:
    """Return JSON-serializable, detached profiles for the dashboard."""
    return {
        area_id: execution_profile_for_area(area_id)
        for area_id in _AREA_PROFILES
    }


def changed_paths_from_diff(diff: str) -> list[str]:
    """Extract both sides of git file headers so deletions/renames are scoped too."""
    changed: set[str] = set()
    for line in str(diff or "").splitlines():
        if not line.startswith("diff --git "):
            continue
        try:
            parts = shlex.split(line)
        except ValueError:
            continue
        if len(parts) != 4:
            continue
        for token in parts[2:4]:
            if token == "/dev/null":
                continue
            if token.startswith(("a/", "b/")):
                changed.add(token[2:])
    return sorted(changed)


def validate_diff_scope(diff: str, profile: dict[str, Any]) -> dict[str, Any]:
    """Fail closed when an agent edits a path outside its area's allowlist."""
    allowed_paths = profile.get("allowed_paths") if isinstance(profile, dict) else None
    if not isinstance(allowed_paths, list) or not allowed_paths:
        return {
            "passed": False,
            "changed_paths": changed_paths_from_diff(diff),
            "violations": ["O perfil não possui uma allowlist de arquivos válida."],
        }

    changed = changed_paths_from_diff(diff)
    if not changed:
        return {
            "passed": False,
            "changed_paths": [],
            "violations": ["Não foi possível identificar os arquivos alterados no diff."],
        }

    allowed = [str(item).strip() for item in allowed_paths if str(item).strip()]
    violations = []
    for path in changed:
        normalized = PurePosixPath(path)
        if (
            normalized.is_absolute()
            or ".." in normalized.parts
            or "\\" in path
            or path in _ALWAYS_PROTECTED_PATHS
            or any(path.startswith(prefix) for prefix in _ALWAYS_PROTECTED_PREFIXES)
        ):
            violations.append(path)
            continue
        if not any(
            path == prefix or (prefix.endswith("/") and path.startswith(prefix))
            for prefix in allowed
        ):
            violations.append(path)

    return {
        "passed": not violations,
        "changed_paths": changed,
        "violations": sorted(set(violations)),
    }
