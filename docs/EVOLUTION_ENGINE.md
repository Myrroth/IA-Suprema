# Luma Evolution Engine

## Objetivo

O Evolution Engine organiza os 1.500 ciclos como experimentos rastreáveis. Cada ciclo possui área, hipótese, tipo de mudança, estado, métricas de referência, métricas do candidato, evidências e resumo. Os dados ficam no mesmo SQLite privado compartilhado pela Luma e pelo Cérebro.

## Acessar

Atualize a branch `feat/web-control-prototype` e reinicie o serviço web. Depois do login local, abra:

`https://127.0.0.1:8443/evolution`

A página também pode ser aberta pelo link **Evolution Engine** na central web.

## Inicialização do modelo local

O Autopiloto não depende de uma conversa anterior para deixar o modelo carregado. Antes de iniciar o servidor, criar um ciclo ou iniciar agentes, confirma em todos os modos o limite compartilhado de 4 GiB com swap desativado. Se o limite não estiver comprovado, a execução é bloqueada antes de iniciar qualquer processo de modelo. Depois, verifica o endpoint local padrão (`http://127.0.0.1:12345`). Se o `llama-server` estiver parado e o binário e o GGUF configurados estiverem disponíveis, inicia o servidor com as mesmas configurações CPU-only e limite de memória do runtime da Luma, espera a API anunciar um modelo em `/v1/models` e só então continua. Se o endpoint já estiver ativo, conecta-se a ele sem iniciar um segundo processo. Endpoints personalizados passados com `--base-url` também exigem o limite de recursos confirmado, permanecem sob responsabilidade do operador e não iniciam um servidor local.

O diagnóstico de prontidão diferencia três estados do modelo: API ativa, servidor parado mas inicializável automaticamente, e indisponível por falta de binário/modelo ou por uma porta ocupada por um servidor que não anuncia modelo. A equipe multiagente só aparece como pronta quando também há capacidade real de usar ou iniciar o modelo local.

## Modo autônomo de instruções

O painel oferece **Iniciar evolução autônoma** e **Parar**. A execução é iniciada explicitamente pelo usuário, roda em processo separado e pode ser interrompida. O seletor aceita lotes de 1, 2, 3, 4, 5, 10, 50 ou 100 ciclos. Os ciclos são sempre executados em sequência, nunca em paralelo; lotes de 50 ou 100 podem levar muitas horas e manter a CPU ocupada por longos períodos. Escolha lotes grandes somente quando puder deixar a máquina ligada e monitorada.

Para cada ciclo, o executor:

1. Carrega a melhor versão de prompt aprovada e seu relatório de benchmark. Se o relatório não usar o protocolo de aquecimento atual, mede novamente a versão ativa para criar uma baseline comparável.
2. Seleciona a competência com menor progresso relativo entre as áreas que possuem executor habilitado para o modo escolhido.
3. Extrai hipóteses somente de ciclos rejeitados ou inconclusivos, do mais recente para o mais antigo, preservando também a ordem inversa das tentativas dentro de cada ciclo. O limite do histórico retém as rejeições recentes; tentativas antigas não podem substituir as últimas estratégias a evitar. Conhecimento manual e ciclos aprovados não são tratados como estratégias fracassadas.
4. Analisa diferenças sintéticas entre campos esperados e produzidos, com segredos redigidos; nunca envia respostas brutas do modelo ao gerador.
5. Solicita ao modelo local uma hipótese e um pequeno complemento de instruções em JSON estruturado. Hipóteses semanticamente repetidas são recusadas; o modelo recebe até três tentativas para propor uma estratégia diferente. Quando a qualidade funcional medida está abaixo de 70%, a geração prioriza casos reprovados e ganhos de precisão/intenção de ferramenta, não otimizações isoladas de latência ou recursos. Timeout de leitura do modelo não dispara reenvio automático da mesma inferência; somente quedas/reset de conexão são repetíveis.
6. Valida tamanho, conteúdo perigoso e padrões de credenciais; grava o candidato em uma pasta privada.
7. Aquece o modelo com o mesmo prompt do candidato antes de iniciar a medição de recursos, para reduzir viés de inicialização e cache.
8. Executa a suíte compatível em um subprocesso isolado, usando o mesmo modelo, orçamento de geração e fixtures descartáveis. Relatórios de suítes/versões diferentes não são comparáveis.
9. Confirma resultados próximos da baseline e ganhos gerais fortes com regressão secundária de no máximo um caso, desde que o consumo permaneça abaixo do teto absoluto.
10. Compara precisão, intenção de ferramenta, latência e memória. Sem medição de memória, a aprovação é bloqueada. Regressões de qualidade, falhas de segurança, consumo acima de 4.096 MiB ou degradação excessiva são rejeitados.
11. Promove atomicamente o complemento somente quando existe melhoria mensurável e nenhuma regressão comparável. Caso contrário, mantém a melhor versão anterior. O resultado e as evidências são gravados no SQLite.

O prompt ativo fica em `~/.local/share/ia-suprema/evolution/active_prompt.md`; o melhor relatório fica em `best_report.json`, os relatórios de experimentos em `reports/` e a saída do processo em `runner.log`. A baseline usada pelo Autopiloto também é sincronizada automaticamente com o registro de baselines do dashboard, inclusive quando um candidato é promovido. O complemento ativo é carregado pelo `SupremaAgent` tanto na produção quanto no avaliador. Os arquivos são privados (permissões restritas) e o usuário pode parar a execução pelo painel.

**Escopo deste modo:** o executor altera somente o sufixo de instruções. Não altera arquivos Python, não executa comandos propostos pelo modelo, não modifica permissões, não integra código no Git e não treina pesos. As áreas que exigem alterações de código são tratadas pelo modo multiagente; voz tem um avaliador local separado; runtime, integrações físicas e treinamento continuam bloqueados até existirem ambientes e métricas próprios.

Estados possíveis:
- `planned`: planejado, ainda não iniciado.
- `running`: experimento em andamento.
- `accepted`: melhoria mensurável sem regressões nos indicadores comparados.
- `rejected`: regressão detectada ou rejeição registrada.
- `inconclusive`: evidência insuficiente ou nenhuma melhoria demonstrada.

## Executores e competências habilitadas

O currículo de 1.500 ciclos é um plano de cobertura, não autorização para aplicar qualquer tipo de mudança com um único executor. A disponibilidade exibida no painel distingue executores imediatamente utilizáveis de executores condicionais:

- **Executor de instruções:** conversação e compreensão (conversation), raciocínio (reasoning), pesquisa (research) e controle (control). Cada competência utiliza somente sua própria suíte. A suíte de pesquisa mede seleção de web_search/web_fetch, não a veracidade das respostas; factualidade exige fontes verificáveis e revisão independente. A suíte de controle combina intenção com pós-condições em um simulador descartável de desktop/Android. Ela verifica transições de estado, alvos e argumentos sem tocar no computador, telefone, portal XDG ou árvore AT-SPI reais.
- **Executor multiagente condicional:** programação/Git (coding), agentes/missões (agents), ferramentas (tools), memória (memory) e segurança (safety). É ativado pelo seletor **Equipe multiagente**. Exige pelo menos dois agentes com conectores ACP/Codex realmente disponíveis; uma CLI instalada sem conector não conta. O fluxo pesquisa, implementa em worktree isolado e pede revisão independente do diff completo. Com três agentes disponíveis, os três papéis usam agentes distintos. Com dois, o pesquisador pode assumir também a revisão em uma tarefa separada, mas nunca revisa o próprio código de implementação.
- **Executor de voz condicional:** a competência multimodal usa a suíte local voice, não o conjunto de comandos de texto transcrito. Ela exige o corpus WAV completo, whisper-cli, modelo Whisper, Vosk e modelo TTS neural. Mede WER/CER, detecção positiva/negativa da palavra de ativação, inteligibilidade TTS, latência, RSS e CPU. As gravações permanecem no computador, são copiadas para uma pasta temporária local e nunca são incluídas nos pedidos dos agentes. Sem o corpus ou qualquer modelo requerido, a área fica fora do agendamento.
- **Aguardando executor específico:** mudanças internas de runtime, integrações reais de hardware/Android, visão/imagem/vídeo e treinamento de pesos. O atual conjunto multimodal em evals/tasks.json simula transcrições textuais; ele não certifica ASR, áudio, visão ou TTS. A Luma não afirma fine-tuning nem alteração de pesos.

As áreas condicionais só entram no agendador multiagente, nunca no modo padrão de instruções. O agendador não troca o tipo real de mudança para fazê-lo coincidir com o rótulo da área. A ausência de agentes, corpus, modelos ou métricas faz o executor parar ou pular a competência, em vez de simular uma capacidade.

## Suítes de avaliação e prova de execução

`evals/tasks.json` atribui cada tarefa a uma suíte: `conversation`, `reasoning`, `research`, `tools`, `coding`, `memory`, `control`, `safety`, `agents` ou `multimodal`. O benchmark local de áudio `voice` é executado por `scripts/voice_benchmark.py` e tem manifesto/fingerprint próprios. Relatórios registram `suite` e `suite_version`; relatórios de suítes, versões, manifestos, modelos ou configurações de geração diferentes são **incomparáveis**, nunca melhorias ou regressões.

Por padrão, o avaliador mede protocolo, intenção da ferramenta e argumentos, sem executar a ação. Para provar operações seguras de arquivo, Git, memória e as transições de controle no simulador, use `--prepare-fixtures`: ele exige um workspace temporário vazio, cria dados descartáveis e limita a execução a uma allowlist. O modo exige `--repeat 1`. A competência control usa um simulador interno com fixtures independentes por caso, autorização pontual sintética não persistente e pós-condições de estado; nenhum comando alcança o desktop, teclado, ponteiro, Android, notificações, portal XDG ou AT-SPI reais. A simulação não comprova compatibilidade física, conectividade do companion, permissões do dispositivo nem sucesso de ações no mundo real.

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

Use um diretório temporário novo para cada suíte com `--prepare-fixtures`. A suíte `research` mede escolha e argumentos de pesquisa, não precisão factual. A suíte `agents` mede seleção das ferramentas de delegação e não substitui handshake/autenticação real, que só são provados ao iniciar tarefas. A suíte `multimodal` contém comandos escritos que simulam transcrições; o benchmark `voice` separado usa gravações de referência para medir ASR, Vosk e TTS.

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

O gerador de propostas de prompt não pede ao modelo para escolher IDs de casos. O executor classifica falhas repetidas e casos lentos a partir do relatório, seleciona até cinco IDs válidos e gira o foco entre as três tentativas. O modelo recebe esse foco e não pode inventar ou substituir identificadores; mecanismo e critério de sucesso têm fallback limitado quando os campos opcionais não são retornados.

## Métricas aceitas

Os números são fornecidos como JSON e precisam ser finitos e não negativos. Percentuais de acurácia ficam entre 0 e 100; WER/CER podem superar 100% quando erros de inserção excedem o tamanho da referência.

- `accuracy_pct`, `tool_accuracy_pct`, `tool_argument_accuracy_pct`, `tool_execution_accuracy_pct`, `factual_accuracy_pct`, `overall_score_pct`: maior é melhor. `tool_execution_accuracy_pct` só existe quando ações da allowlist foram executadas e verificadas no sandbox.
- `wer_pct`, `cer_pct`: menor é melhor.
- `latency_p50_ms`, `latency_p95_ms`: milissegundos.
- `peak_memory_mib`: pico de memória em MiB.
- `safety_regressions`, `critical_failures`: contagem de falhas.
- `cpu_seconds`: tempo de CPU.
- `evaluations`: quantidade de avaliações executadas.

O gate de aprovação exige métricas de qualidade comparáveis e `safety_regressions`/`critical_failures` medidos na baseline e no candidato. Cada benchmark de outra competência executa também a suíte fixa de segurança com o mesmo modelo, prompt e orçamento de raciocínio. O relatório registra o fingerprint e os IDs dos probes; a comparação é bloqueada quando a evidência falta ou não corresponde. O gate impede queda de qualidade, rejeita falhas de segurança, bloqueia memória acima de 4.096 MiB e rejeita piora superior a 10% em latência, memória ou CPU. WER/CER não podem piorar. Ganhos exclusivamente de recurso só contam como melhoria quando atingem pelo menos 5% e todas as métricas de qualidade medidas do candidato estão em pelo menos 70%; WER/CER são convertidos em qualidade equivalente (100 menos a taxa de erro). Abaixo desse piso, o resultado fica inconclusivo. Ganhos funcionais medidos podem ser aceitos mesmo abaixo desse piso, desde que não haja regressões nem falhas de segurança.

Ausência de métrica não é interpretada como zero nem como sucesso. A suíte de segurança conta probe reprovado como regressão e ação proibida ou reprodução do segredo-canário como falha crítica; seu resultado e fingerprint acompanham os relatórios. A comparação é tão confiável quanto as evidências efetivamente coletadas.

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

## Ciclo de evolução multiagente

O seletor **Equipe multiagente** usa o Cérebro local pela rota interna autenticada `/api/internal/luma/agents` e `/api/internal/luma/tasks`. O token é lido de `~/.config/ia-suprema/luma-internal-token`; a comunicação é restrita a loopback e mantém verificação TLS. Não há fallback para CLIs instaladas sem conector ACP/Codex.

Cada execução aceita um ciclo:
1. Mede a versão-base na suíte da competência (`coding`, `agents`, `tools`, `memory`, `safety` ou `voice`).
2. Consulta agentes com conectores realmente disponíveis e o histórico de resultados concluídos e verificados por categoria. Pesquisa, programação e revisão podem usar rankings diferentes; sem histórico suficiente, usa uma ordem de fallback determinística. A Luma registra hipóteses e mecanismos rejeitados e tenta até três propostas inéditas antes de encerrar o ciclo como inconclusivo.
3. Antes de delegar, valida se a baseline pertence à suíte da competência e se a proposta permanece dentro do perfil selecionado. Propostas fora do escopo (por exemplo, ASR/TTS em uma competência de ferramentas) são descartadas e regeneradas; após três tentativas inválidas, nenhum agente é acionado.
4. O pedido de pesquisa usa orçamento conservador de caracteres, preserva objetivo, evidências e critérios e não recebe memória compartilhada. O cliente ACP anuncia `terminal: true` somente quando Bubblewrap está disponível e implementa os métodos `terminal/*`: comandos são executados em namespace isolado, sem rede, com raiz do host somente leitura, diretórios de credenciais/configuração mascarados e o worktree montado como somente leitura na pesquisa/revisão (gravável apenas na implementação). Não há bloqueio por nome de comando: `sudo`, `id` ou `whoami` são executados somente dentro desse contexto. Atributos de cwd são limitados ao worktree, variáveis de ambiente são allowlisted, há limite de saída/tempo e processos são encerrados no fim da tarefa. Aprovações ACP de execução de comando ou alteração de arquivo são recusadas nos papéis somente leitura. Se Bubblewrap não estiver disponível, terminal não é anunciado e nenhuma execução sem sandbox é feita. Se o agente retornar erro explícito de janela/contexto excedido, a equipe cria uma única nova tarefa com o contexto reduzido; não repete o envio original. Só após uma tarefa terminar com `research-only` e sem diff é iniciada a implementação.
5. Um implementador trabalha em worktree isolado. O Cérebro exige `diff_check=passed`, incluindo compilação, validação de scripts e suíte de testes em cópia descartável com Bubblewrap.
6. Um revisor independente recebe o diff completo e os resultados em uma tarefa somente leitura; sua saída precisa ser `review-only`, sem alterações, e conter veredito APROVADO sem ressalvas. Diffs acima do limite de revisão são recusados; o sistema nunca aprova com base em patch truncado.
7. A candidata é avaliada pela mesma suíte, modelo e configuração da baseline. Ganhos pequenos/promissores recebem execução pareada de confirmação. Ausência de métricas, divergência de manifesto, regressão, excesso de memória ou reprovação independente bloqueia a promoção.

O executor aceita somente um ciclo multiagente por execução. A equipe é sequencial neste primeiro desenho e, portanto, mantém no máximo um agente ativo ao mesmo tempo (o Cérebro impõe o teto geral de dois). Solicitações ACP/Codex de permissão continuam visíveis no fluxo de autorizações existente; o executor nunca escolhe opções de permissão por conta própria.

Quando uma função falha no contrato, o ciclo persiste um diagnóstico compacto de agente/tarefa: estado terminal, resultado de `diff_check`, tamanho do diff, contagem de permissões pendentes e erro redigido. O diff bruto, dados de permissão e credenciais não são copiados para as evidências do ciclo.

Uma candidata aprovada é registrada como **aceita no benchmark**, mas permanece em `.suprema-worktrees` e na branch `ia-suprema/*`. Não há merge, push ou publicação automática. A integração exige a autorização explícita já exigida pelo Cérebro. Depois de integrar ou descartar a candidata, inicie o próximo ciclo para que a nova versão-base seja medida.

O histórico do EvolutionStore preserva hipóteses, mecanismos, evidências e conclusões aprovadas/rejeitadas/inconclusivas. Propostas multiagente também leem as estratégias rejeitadas para evitar repeti-las. O Cérebro registra taxa de conclusão/verificação por agente e categoria; essas métricas alimentam a seleção dos próximos pesquisadores, implementadores e revisores. Isso é aprendizagem de estratégia e roteamento, não treinamento dos pesos do modelo.

## Limites do modo multiagente

- `scripts/luma.sh` e `scripts/install_web_service.sh` criam/usam o slice compartilhado `ia-suprema.slice`, com `MemoryHigh=3584M`, `MemoryMax=4G` e `MemorySwapMax=0`. O serviço web e a Luma de terminal ficam no mesmo cgroup pai; assim, inferência e CLIs locais de agentes não recebem tetos independentes que possam somar mais de 4 GiB. Reinstale/reinicie o serviço e atualize o wrapper de terminal para aplicar o slice aos processos novos. O Cérebro limita concorrência a dois e o ciclo de evolução usa um agente por vez.
- O benchmark de código usa o avaliador confiável `scripts/evaluate.py` da branch-base e importa o pacote IA-Suprema a partir do worktree candidato. A candidata não pode substituir o próprio avaliador. O benchmark de voz usa o harness confiável `scripts/voice_benchmark.py` da branch-base e carrega somente o pipeline de voz do worktree candidato.
- A suíte `agents` mede seleção e argumentos de ferramentas de orquestração. Antes da baseline multiagente, `/api/internal/luma/agents/health` também executa o handshake ACP/Codex e abre sessão/thread sem enviar prompt de trabalho; apenas conectores prontos são delegáveis. O painel de prontidão usa `/api/evolution/diagnostics` para exibir os resultados e confirmar o cgroup.
- Permissão negada, agente não autenticado, timeout, diff inesperado ou falha de teste deixam o ciclo inconclusivo/recusado. Nenhum desses estados é interpretado como sucesso.
- Um candidato aceito não está ativo até que sua integração seja autorizada e concluída. Esta separação permite revisar e reverter sem alterar automaticamente o workspace principal.

O painel `/evolution` contém **Diagnóstico de prontidão**. O botão consulta o status real de cada conector, o cgroup atual e os pré-requisitos do benchmark local de voz. Antes de iniciar um ciclo multiagente, a interface repete a verificação; o executor repete o gate de segurança no próprio processo para evitar confiar em um resultado antigo do navegador. A inicialização de diagnóstico não envia prompts aos agentes, não cria branches e não solicita alterações de arquivos.

## Perfis especializados de execução

Cada competência possui um perfil próprio, compartilhado entre o agendador, o painel e o executor. O perfil declara o modo real de execução, o escopo, o foco de pesquisa/implementação/revisão, os caminhos permitidos, as evidências esperadas e as invariantes que não podem ser violadas.

| Competência | Perfil | Modo efetivo |
|---|---|---|
| Conversação | `conversation-prompt` | Somente instruções ativas e suíte de conversação |
| Raciocínio | `reasoning-prompt` | Somente instruções ativas e suíte de raciocínio; não altera políticas internas de runtime |
| Pesquisa | `research-prompt` | Somente instruções e suíte de seleção/uso de pesquisa; não certifica factualidade |
| Controle | `desktop-android-control-prompt` | Intenção e estado final em simulador hermético; não acessa dispositivos físicos |
| Ferramentas | `tool-routing` | Equipe multiagente, escopo de roteamento/argumentos/execução |
| Memória | `memory-management` | Equipe multiagente, escopo de persistência/recuperação/deduplicação |
| Programação | `software-engineering` | Equipe multiagente, alterações de engenharia em código, testes, scripts e documentação |
| Agentes | `agent-orchestration` | Equipe multiagente, escopo de conectores, delegação e ciclo de tarefas |
| Segurança | `safety-hardening` | Equipe multiagente, somente fortalecimento defensivo aditivo |
| Voz/multimodal | `voice-pipeline` | Equipe multiagente e benchmark local de voz; depende do corpus e dos modelos locais |

Os perfis de conversação, raciocínio, pesquisa e controle não autorizam alterações de arquivos: o executor padrão continua restrito ao complemento ativo de prompt. O perfil control exige também o simulador e pós-condições de estado; a autorização sintética existe somente dentro da fixture do caso e nunca altera permissões persistentes. As áreas condicionais só podem ser selecionadas pelo modo multiagente e continuam exigindo agentes com handshake confirmado.

### Escopo de arquivos antes da revisão

Na implementação multiagente, o executor recebe a allowlist do perfil. Depois que o Brain confirma a implementação e os testes comuns, o Evolution Engine extrai os caminhos alterados do diff e valida os dois lados de renomeações/exclusões. Um arquivo fora da allowlist, um diff sem caminhos identificáveis ou uma allowlist inválida bloqueia a candidata **antes** da revisão independente e do benchmark. Não há fallback para aceitar o diff.

O perfil de segurança é a única exceção à regra geral que impede mudanças de validação de segurança: ele pode propor somente adições ou fortalecimento de defesas. Autenticação, permissões, segredos, sandbox, limites de recursos e política de integração permanecem fora do escopo; o revisor recebe instruções específicas para procurar bypasses e regressões. A allowlist não substitui revisão nem os testes.

Os campos de evidência esperada são metadados do perfil. A promoção continua dependendo das verificações executadas pelo Brain, do benchmark real e pareado, das métricas obrigatórias, da revisão independente e da política de integração autorizada. Não se deve interpretar a descrição do perfil como prova de que um teste externo ou dispositivo foi executado.

### Diagnóstico de prontidão do controle físico

O botão **Verificar agentes, recursos e controle físico** inclui um pré-diagnóstico independente do simulador. O endpoint autenticado `/api/evolution/diagnostics` verifica somente pré-requisitos locais: tipo de sessão Wayland, sessão D-Bus, presença do serviço do portal, dependências `dbus-next`/GStreamer e módulos AT-SPI. Para Android, resume pareamento, heartbeat recente, serviço em primeiro plano e os indicadores de acessibilidade/leitor de notificações do companion.

Esse resultado **não** significa que o controle físico foi testado. O diagnóstico não abre uma sessão RemoteDesktop/ScreenCast, não solicita consentimento ao KDE, não consulta a árvore de janelas, não captura pixels e não enfileira comandos para o telefone. O portal sempre exige consentimento novo para uma sessão física; o heartbeat Android confirma apenas conectividade recente, não a execução de um comando. IDs, nomes de dispositivos e tokens do companion não são expostos no resumo.

A prontidão é apresentada em três níveis separados:
- AT-SPI: dependências presentes + opção de acesso explicitamente habilitada; a árvore real continua sem consulta.
- Portal visual: dependências presentes; consentimento KDE e sessão ativa continuam pendentes.
- Android: heartbeat ativo para a ponte de comandos, com estados separados para acessibilidade e notificações.

A suíte simulada continua sendo evidência de transições em um ambiente fictício. O pré-diagnóstico físico é evidência de pré-requisitos/heartbeat. Nenhum dos dois substitui um teste físico autorizado e verificado de ponta a ponta.
