# Luma Evolution Engine

## Objetivo

O Evolution Engine organiza os 1.500 ciclos como experimentos rastreáveis. Cada ciclo possui área, hipótese, tipo de mudança, estado, métricas de referência, métricas do candidato, evidências e resumo. Os dados ficam no mesmo SQLite privado compartilhado pela Luma e pelo Cérebro.

## Acessar

Atualize a branch `feat/web-control-prototype` e reinicie o serviço web. Depois do login local, abra:

`https://127.0.0.1:8443/evolution`

A página também pode ser aberta pelo link **Evolution Engine** na central web.

## Fluxo operacional

1. Planeje o próximo ciclo automaticamente ou crie um experimento específico. O planejador distribui os 1.500 ciclos em dez áreas e prioriza as áreas com menor progresso relativo.
2. Clique em **Iniciar** para mover o ciclo de `planned` para `running`. Isso ainda não executa código.
3. No ciclo em execução, escolha o orçamento de raciocínio e clique em **Executar benchmark · 42 casos**. A operação chama somente o script fixo `scripts/evaluate.py`, uma vez, com workspace descartável privado e endpoint `127.0.0.1:12345`. Não executa ferramentas propostas pelo modelo, não inicia agentes, não altera arquivos do projeto e não treina pesos.
4. O runner exige servidor local saudável e pelo menos 1 GiB livre no limite de memória antes de iniciar. Apenas um benchmark pode ficar ativo por vez. O processo tem limite de 30 minutos; reinícios deixam a execução como interrompida e o ciclo inconclusivo.
5. O relatório JSON completo fica em `~/.local/share/ia-suprema/evaluations` com permissões privadas. O SQLite guarda ID, resumo e métricas, não as respostas brutas do modelo. A interface atualiza o estado e oferece o relatório autenticado para download.
6. Se ainda não houver baseline, o primeiro benchmark termina como inconclusivo. Use **Usar como baseline** somente depois que a precisão, p50/p95, memória de pico amostrada do cgroup e métricas de segurança estiverem disponíveis e sem falhas críticas. Uma execução sem memória medida não pode virar baseline.
7. Com baseline ativa, a execução seguinte é comparada automaticamente e o ciclo é concluído como aprovado, rejeitado ou inconclusivo segundo o gate. Consulte métricas, conhecimento, histórico e efetividade dos tipos de mudança.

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

O gate de aprovação exige ao menos uma métrica de qualidade comparável, impede queda das métricas de qualidade fornecidas, rejeita aumento de regressões de segurança/falhas críticas, bloqueia memória acima de 4.096 MiB e rejeita piora superior a 10% em latência, memória ou CPU. WER/CER não podem piorar. Uma decisão solicitada como aprovada vira rejeitada ou inconclusiva quando não cumpre essas condições.

Ausência de métrica não é interpretada como zero nem como sucesso. A comparação é tão confiável quanto os números e as evidências registrados pelo operador.

## Segurança e limites da primeira entrega

- A página entrega dados somente por endpoints autenticados pela sessão web local.
- O banco usa permissões POSIX privadas e o mesmo arquivo SQLite da Luma.
- Padrões comuns de tokens e chaves são bloqueados nos textos registrados; esse filtro é heurístico e não garante detectar todo segredo.
- O runner usa argumentos fixos para `scripts/evaluate.py`; workspace e relatório são criados sob `~/.local/share/ia-suprema` com permissões 0700/0600. Não aceita comando, caminho de workspace, URL de modelo ou script arbitrário pela API.
- O runner não executa shell nem ferramentas sugeridas pelo modelo: a suíte valida somente o formato e os argumentos propostos por meio de `ToolExecutor.validate`. Não inicia agentes, não aplica patches, não faz merge, não troca modelos e não treina pesos.
- A avaliação é limitada a uma repetição dos 42 casos e a um worker ativo global. Exige ao menos 1 GiB livre e o servidor local saudável; o processo é encerrado após 30 minutos.
- Precisão, p50/p95, falhas em recusas críticas e regressões de segurança são derivadas dos resultados da suíte. A memória só é registrada quando os cgroups v2 do avaliador e do processo de inferência são localizados e os contadores `memory.current` são legíveis. O leitor agrega os grupos distintos e elimina sobreposição pai/filho (o contador do pai já inclui os descendentes); também agrega CPU quando `cpu.stat` está disponível. Se `memory.max` for finito, a folga por grupo também é respeitada; se o cgroup for ilimitado, o teto global de 4 GiB da Luma continua sendo aplicado. O avaliador interrompe a execução quando uma amostra ultrapassa 4 GiB. O pico registrado é o maior uso agregado amostrado, não uma medição física independente do modelo. Se não for possível localizar o processo de inferência ou validar o caminho do cgroup, a memória permanece ausente e o ciclo não pode ser aprovado.
- Se o relatório não estiver completo, se faltarem os casos críticos, ou se houver um padrão semelhante a credencial na saída bruta, o resultado não pode ser aceito; no último caso o relatório completo é removido.
- Aprovar um ciclo significa aprovar a evidência do experimento, não autorizar automaticamente a alteração de software.
- A aba de custos externos ainda não tem instrumentação e permanece desconhecida.
- A visão do modelo Qwen3.5-2B e o estado LoRA são informações documentadas, não descoberta dinâmica do runtime.

## Persistência

Tabelas SQLite:
- `evolution_cycles`: registro dos ciclos.
- `evolution_events`: trilha de eventos por ciclo.
- `evolution_knowledge`: aprendizados e conclusões.
- `evolution_baselines`: histórico de linhas de base, com apenas uma ativa.
- `evolution_runs`: fila/estado do benchmark local, PID, resumo, métricas e referência privada ao relatório JSON; reinícios marcam execuções pendentes/em curso como interrompidas.

O motor começa sem ciclos, scores ou avaliações artificiais. Os cartões só passam a mostrar valores após o registro de dados reais.
