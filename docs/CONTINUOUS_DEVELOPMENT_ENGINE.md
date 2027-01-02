# Continuous Development Engine (CDE)

## Decisões

- Estratégia híbrida e prioridade para qualidade.
- Pesquisa com política `free_first`: Ollama local primeiro; Gemini API como fallback.
- Codex e conectores ACP existentes continuam responsáveis por implementação de código. Gemini/Ollama não são apresentados como conectores de edição de repositório.
- Nenhum provedor pago adicional é ativado automaticamente. A API Gemini só é usada se `GEMINI_API_KEY` estiver configurada e o Ollama estiver indisponível/limitado.
- Chaves nunca são gravadas em settings, banco, logs, prompts ou checkpoints.

## Implementação inicial

`ia_suprema/cde.py` fornece:

- `GeminiResearchProvider`: adaptador `generateContent`; modelo configurável por `LUMA_GEMINI_MODEL` (padrão `gemini-2.5-flash`).
- `OllamaResearchProvider`: adaptador local `/api/tags` e `/api/chat`; modelo por `LUMA_OLLAMA_MODEL` ou primeiro modelo instalado.
- `CDEResearchRouter`: Ollama primeiro, Gemini fallback; registra tentativas, falhas, latência e tokens retornados.
- `CDEStore`: telemetria e checkpoints duráveis SQLite em `~/.local/share/ia-suprema/cde.sqlite3`.
- `create_checkpoint`: estrutura portável de progresso.

O endpoint Ollama é restrito a loopback. Cotas não consultáveis permanecem desconhecidas; o sistema não estima artificialmente cota restante ou horário de reset.

## Configuração

Defina `GEMINI_API_KEY` no ambiente do serviço. Opcionalmente defina `LUMA_GEMINI_MODEL` e `LUMA_OLLAMA_MODEL`. Não coloque credenciais em `settings.json`, no Git ou em argumentos de linha de comando. Para systemd, use um arquivo de ambiente/credenciais com permissões restritas e disponibilize a variável ao processo.

## Uso

```python
from ia_suprema.cde import CDEResearchRouter

result = CDEResearchRouter().research("Investigue a causa e apresente evidências.")
print(result.provider, result.model, result.text)
```

## Limites desta entrega

Esta etapa adiciona adaptadores, roteamento free-first, telemetria e armazenamento de checkpoints com testes unitários. Ainda não instala um daemon, painel web, consulta de cotas privadas do ChatGPT Plus, retomada automática de processos Codex após renovação, nem integra o roteador ao fluxo de missões do Brain/Evolution. Essas integrações precisam de mudanças adicionais no ciclo de vida do serviço e testes de recuperação. O CDE não contorna autenticação ou cotas.
