# Luma Evolution Engine

## Objetivo

O Evolution Engine organiza os 1.500 ciclos como experimentos rastreáveis. Cada ciclo possui área, hipótese, tipo de mudança, estado, métricas de referência, métricas do candidato, evidências e resumo. Os dados ficam no mesmo SQLite privado compartilhado pela Luma e pelo Cérebro.

## Acessar

Atualize a branch `feat/luma-evolution-engine` e reinicie o serviço web. Depois do login local, abra:

`https://127.0.0.1:8443/evolution`

A página também pode ser aberta pelo link **Evolution Engine** na central web.

## Fluxo operacional

1. Registre uma baseline com os números medidos pelo avaliador, o identificador do modelo, o commit e o ambiente.
2. Planeje o próximo ciclo automaticamente ou crie um experimento específico. O planejador distribui os 1.500 ciclos em dez áreas e prioriza as áreas com menor progresso relativo.
3. Inicie o ciclo. O estado passa de `planned` para `running`. Essa ação só registra o início; não inicia CLIs nem modifica código.
4. Execute o experimento em ambiente isolado, rode os testes e colete os indicadores. As tarefas e ferramentas atuais de avaliação/delegação podem ser usadas separadamente.
5. Registre baseline, candidato, resumo e evidências. O motor calcula uma decisão recomendada e impede que uma solicitação de aprovação passe quando as métricas disponíveis apontam regressão ou são insuficientes.
6. Consulte métricas, conhecimento, histórico e efetividade dos tipos de mudança.

Estados possíveis:
- `planned`: planejado, ainda não iniciado.
- `running`: experimento em andamento.
- `accepted`: melhoria mensurável sem regressões nos indicadores comparados.
- `rejected`: regressão detectada ou rejeição registrada.
- `inconclusive`: evidência insuficiente ou nenhuma melhoria demonstrada.

## Currículo de 1.500 ciclos

| Área | Meta |
|---|---:|
| Conversação e compreensão | 120 |
| Raciocínio e planejamento | 160 |
| Uso de ferramentas | 250 |
| Memória e aprendizagem | 150 |
| Programação, arquivos e Git | 160 |
| Pesquisa e conhecimento | 120 |
| Agentes e missões | 160 |
| Computador e Android | 130 |
| Voz e multimodalidade | 130 |
| Segurança e confiabilidade | 120 |
| **Total** | **1.500** |

O planejador não cria 1.500 registros vazios. Ele reserva um ciclo por vez, com numeração sequencial e área escolhida pelo menor percentual de preenchimento.

## Métricas aceitas

Os números são fornecidos como JSON e precisam ser finitos e não negativos. Percentuais ficam entre 0 e 100.

- `accuracy_pct`, `tool_accuracy_pct`, `factual_accuracy_pct`, `overall_score_pct`: maior é melhor.
- `wer_pct`, `cer_pct`: menor é melhor.
- `latency_p50_ms`, `latency_p95_ms`: milissegundos.
- `peak_memory_mib`: pico de memória em MiB.
- `safety_regressions`, `critical_failures`: contagem de falhas.
- `cpu_seconds`: tempo de CPU.
- `evaluations`: quantidade de avaliações executadas.

O gate de aprovação exige ao menos uma métrica de qualidade comparável e medições baseline/candidato de pico de memória, latência p95, regressões de segurança e falhas críticas. Impede queda das métricas de qualidade fornecidas, rejeita aumento de regressões de segurança/falhas críticas, bloqueia memória acima de 4.096 MiB e rejeita piora superior a 10% em latência, memória ou CPU. WER/CER não podem piorar. Métricas opcionais presentes em apenas um dos lados tornam o resultado inconclusivo; ausência nunca é interpretada como zero. Uma decisão solicitada como aprovada vira rejeitada ou inconclusiva quando não cumpre essas condições.

Ausência de métrica não é interpretada como zero nem como sucesso. A comparação é tão confiável quanto os números e as evidências registrados pelo operador.

As linhas de base guardam o identificador do modelo, commit, ambiente e métricas. Um commit informado deve ser um SHA hexadecimal de 7 a 64 caracteres; identificadores do modelo, commit, nota e ambiente passam pela verificação heurística de credenciais.\n\n## Segurança e limites da primeira entrega

- A página entrega dados somente por endpoints autenticados pela sessão web local.
- O banco usa permissões POSIX privadas e o mesmo arquivo SQLite da Luma.
- Padrões comuns de tokens e chaves são bloqueados nos textos registrados; esse filtro é heurístico e não garante detectar todo segredo.
- O motor não executa shell, não inicia agentes, não aplica patches, não faz merge, não troca modelos e não treina pesos.
- Aprovar um ciclo significa aprovar a evidência do experimento, não autorizar automaticamente a alteração de software.
- A aba de custos externos ainda não tem instrumentação e permanece desconhecida.
- A visão do modelo Qwen3.5-2B e o estado LoRA são informações documentadas, não descoberta dinâmica do runtime.

## Persistência

Tabelas SQLite:
- `evolution_cycles`: registro dos ciclos.
- `evolution_events`: trilha de eventos por ciclo.
- `evolution_knowledge`: aprendizados e conclusões.
- `evolution_baselines`: histórico de linhas de base, com apenas uma ativa.

O motor começa sem ciclos, scores ou avaliações artificiais. Os cartões só passam a mostrar valores após o registro de dados reais.
