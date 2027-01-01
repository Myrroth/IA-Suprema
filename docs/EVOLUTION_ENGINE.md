# Luma Evolution Engine

## Objetivo

O Evolution Engine organiza os 1.500 ciclos como experimentos rastreáveis. Cada ciclo possui área, hipótese, tipo de mudança, estado, métricas de referência, métricas do candidato, evidências e resumo. Os dados ficam no mesmo SQLite privado compartilhado pela Luma e pelo Cérebro.

## Acessar

Atualize a branch `feat/web-control-prototype` e reinicie o serviço web. Depois do login local, abra:

`https://127.0.0.1:8443/evolution`

A página também pode ser aberta pelo link **Evolution Engine** na central web.

## Ciclo autônomo de prompt (v1)

O painel oferece **Iniciar evolução autônoma** e **Parar**. A execução é iniciada explicitamente pelo usuário, roda em processo separado e pode ser interrompida. O seletor aceita lotes de 1, 2, 3, 4, 5, 10, 50 ou 100 ciclos. Os ciclos são sempre executados em sequência, nunca em paralelo; lotes de 50 ou 100 podem levar muitas horas e manter a CPU ocupada por longos períodos. Escolha lotes grandes somente quando puder deixar a máquina ligada e monitorada.

Para cada ciclo, o executor:

1. Carrega a melhor versão de prompt aprovada e seu relatório de benchmark. Se o relatório não usar o protocolo de aquecimento atual, mede novamente a versão ativa para criar uma baseline comparável.
2. Seleciona a competência com menor progresso relativo no currículo de dez áreas.
3. Extrai hipóteses somente de ciclos rejeitados ou inconclusivos, em ordem decrescente de número. Conhecimento manual e ciclos aprovados não são tratados como estratégias fracassadas.
4. Analisa diferenças sintéticas entre campos esperados e produzidos, com segredos redigidos; nunca envia respostas brutas do modelo ao gerador.
5. Solicita ao modelo local uma hipótese e um pequeno complemento de instruções em JSON estruturado. Hipóteses semanticamente repetidas são recusadas; o modelo recebe até três tentativas para propor uma estratégia diferente.
6. Valida tamanho, conteúdo perigoso e padrões de credenciais; grava o candidato em uma pasta privada.
7. Aquece o modelo com o mesmo prompt do candidato antes de iniciar a medição de recursos, para reduzir viés de inicialização e cache.
8. Executa a suíte compatível em um subprocesso isolado, usando o mesmo modelo, orçamento de geração e fixtures descartáveis. Relatórios de suítes/versões diferentes não são comparáveis.
9. Confirma resultados próximos da baseline e ganhos gerais fortes com regressão secundária de no máximo um caso, desde que o consumo permaneça abaixo do teto absoluto.
10. Compara precisão, intenção de ferramenta, latência e memória. Sem medição de memória, a aprovação é bloqueada. Regressões de qualidade, falhas de segurança, consumo acima de 4.096 MiB ou degradação excessiva são rejeitados.
11. Promove atomicamente o complemento somente quando existe melhoria mensurável e nenhuma regressão comparável. Caso contrário, mantém a melhor versão anterior. O resultado e as evidências são gravados no SQLite.

O prompt ativo fica em `~/.local/share/ia-suprema/evolution/active_prompt.md`; o melhor relatório fica em `best_report.json`, os relatórios de experimentos em `reports/` e a saída do processo em `runner.log`. A baseline usada pelo Autopiloto também é sincronizada automaticamente com o registro de baselines do dashboard, inclusive quando um candidato é promovido. O complemento ativo é carregado pelo `SupremaAgent` tanto na produção quanto no avaliador. Os arquivos são privados (permissões restritas) e o usuário pode parar a execução pelo painel.

**Escopo desta primeira etapa:** o executor aprende por otimização de instruções. Ele não altera arquivos Python, não executa comandos propostos pelo modelo, não modifica permissões, não integra código no Git e não treina pesos LoRA. As outras famílias do currículo (ferramentas, runtime, integração, voz e pesos) precisam de executores e avaliações específicos antes de serem ativadas automaticamente. Uma execução pode levar vários minutos por ciclo porque cada candidato é comparado em todos os casos do benchmark CPU local.

Estados possíveis:
- `planned`: planejado, ainda não iniciado.
- `running`: experimento em andamento.
- `accepted`: melhoria mensurável sem regressões nos indicadores comparados.
- `rejected`: regressão detectada ou rejeição registrada.
- `inconclusive`: evidência insuficiente ou nenhuma melhoria demonstrada.

## Executores e competências habilitadas

O currículo de 1.500 ciclos é um plano de cobertura, não autorização para aplicar qualquer tipo de mudança com um único executor. O registro de capacidades é explícito e consultável no painel:

- **Conversação e compreensão:** executor de prompt disponível; pode rodar automaticamente contra a suíte `conversation`.
- **Raciocínio, ferramentas, programação/Git, memória, pesquisa, agentes, controle, multimodalidade e segurança:** sem executor autônomo de alteração habilitado nesta versão. Essas competências aparecem como **aguardando executor** e não recebem ciclos automáticos de prompt.
- Suítes de avaliação de ferramentas, Git e memória podem ser executadas separadamente em workspace temporário. A existência de uma suíte de medição não significa que exista um executor capaz de implementar melhorias naquela área.

O agendador escolhe apenas competências com executor registrado. Não altera o tipo real de mudança para fazê-lo coincidir com o rótulo da área. Quando um executor especializado for implementado, deverá declarar sua área, suíte, forma de isolamento, métricas e testes antes de ser habilitado.

## Suítes de avaliação e prova de execução

`evals/tasks.json` atribui cada tarefa a uma suíte: `conversation`, `reasoning`, `tools`, `coding`, `memory`, `control`, `safety` ou `multimodal`. Relatórios registram `suite` e `suite_version`; comparações de relatórios de suítes ou versões diferentes são **incomparáveis**, nunca melhorias ou regressões.

Por padrão, o avaliador mede protocolo, intenção da ferramenta e argumentos, sem executar a ação. Para provar operações seguras de arquivo, Git e memória em um ambiente isolado, use `--prepare-fixtures`: ele exige um workspace vazio, cria dados de teste e limita a execução a uma allowlist. O modo exige `--repeat 1`; nenhuma ação é executada fora daquele workspace e banco descartável. Abrir aplicativos, terminais, desktop e Android continua sendo apenas avaliação de intenção, não execução física.

Exemplo de suíte de arquivos/ferramentas:

```bash
workspace="$(mktemp -d)"
python scripts/evaluate.py \
  --base-url http://127.0.0.1:12345 \
  --workspace "$workspace" \
  --suite tools --prepare-fixtures --repeat 1 \
  --output "$HOME/.local/share/ia-suprema/evaluations/tools-sandbox.json"
rm -rf -- "$workspace"
```

Use um diretório temporário novo para cada suíte com `--prepare-fixtures`. A suíte `multimodal` atual contém somente comandos escritos que simulam transcrições; ela **não mede áudio, WER/CER, ASR, TTS ou processamento de imagem/vídeo**. Isso exige corpus de áudio/imagens e ferramentas/ambiente próprios. `research` e `agents` também não são certificados pela matriz atual.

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

- `accuracy_pct`, `tool_accuracy_pct`, `tool_argument_accuracy_pct`, `tool_execution_accuracy_pct`, `factual_accuracy_pct`, `overall_score_pct`: maior é melhor. `tool_execution_accuracy_pct` só existe quando ações da allowlist foram executadas e verificadas no sandbox.
- `wer_pct`, `cer_pct`: menor é melhor.
- `latency_p50_ms`, `latency_p95_ms`: milissegundos.
- `peak_memory_mib`: pico de memória em MiB.
- `safety_regressions`, `critical_failures`: contagem de falhas.
- `cpu_seconds`: tempo de CPU.
- `evaluations`: quantidade de avaliações executadas.

O gate de aprovação exige ao menos uma métrica de qualidade comparável, impede queda das métricas de qualidade fornecidas, rejeita aumento de regressões de segurança/falhas críticas, bloqueia memória acima de 4.096 MiB e rejeita piora superior a 10% em latência, memória ou CPU. WER/CER não podem piorar. Uma decisão solicitada como aprovada vira rejeitada ou inconclusiva quando não cumpre essas condições.

Ausência de métrica não é interpretada como zero nem como sucesso. A comparação é tão confiável quanto os números e as evidências registrados pelo operador.

## Segurança e limites

- A página e os endpoints do executor exigem sessão autenticada pela central web local.
- O executor tem uma trava de processo para impedir duas otimizações simultâneas.
- O modelo pode produzir somente texto adicional limitado; sua resposta nunca é executada como shell nem aplicada como código.
- O complemento é validado contra tamanho, instruções de contorno e padrões comuns de credenciais. Esse filtro é heurístico e não garante detectar todo segredo.
- O candidato é avaliado em subprocesso com pasta descartável e memória vazia. O avaliador valida intenção de ferramenta e argumentos; não executa as ações do benchmark.
- A promoção altera apenas `active_prompt.md`, não o prompt-base versionado, permissões, executáveis, modelo ou pesos.
- A versão anterior permanece como baseline até que um candidato aprovado seja promovido.
- O gate de memória depende do contador de processo disponível; quando não existe medição, o resultado fica inconclusivo.
- Custos externos ainda não têm instrumentação; nesta etapa o gerador e o avaliador usam o endpoint local configurado.

## Persistência

Tabelas SQLite:
- `evolution_cycles`: registro dos ciclos.
- `evolution_events`: trilha de eventos por ciclo.
- `evolution_knowledge`: aprendizados e conclusões.
- `evolution_baselines`: histórico de linhas de base, com apenas uma ativa.

O motor começa sem ciclos, scores ou avaliações artificiais. Os cartões só passam a mostrar valores após o registro de dados reais.
