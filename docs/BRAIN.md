# Cérebro da Luma

O Cérebro é a infraestrutura de memória, pesquisa e execução da **Luma**. Não é uma segunda inteligência nem um roteador que conversa com o usuário por conta própria. A Luma continua sendo a agente principal: interpreta pedidos, planeja, escolhe ferramentas, acompanha trabalhadores auxiliares e formula todas as respostas finais.

## Arquitetura atual

- A única interface de conversa destinada ao usuário é a TUI iniciada por `luma`. O servidor HTTPS permanece como backend privado de tarefas; as páginas web de chat e painel não são servidas como interfaces de uso.
- A TUI usa `LocalModelRuntime` e o servidor llama.cpp local em `127.0.0.1:12345`. O backend de tarefas não inicia outro modelo nem oferece um segundo chat.
- Histórico recente e fatos são mantidos no SQLite local e consultados pela Luma no terminal.
- A TUI usa a ponte HTTPS autenticada em `https://127.0.0.1:8443`, com token em `~/.config/ia-suprema/luma-internal-token` (arquivo modo 0600 e diretório modo 0700). A API interna aceita somente conexões loopback.
- A coordenação, as aprovações e a revisão continuam conduzidas pela Luma na TUI; a interface móvel complementar mostra o estado das missões sem oferecer integração ou autorização de ações.
- As sessões PTY de CLIs continuam sendo terminais interativos independentes. Elas não recebem mensagens automaticamente; o botão de copiar contexto é uma ponte manual.

O runtime local é carregado quando a TUI inicia. O launcher limita a IA a MemoryHigh=3584M, MemoryMax=4G e MemorySwapMax=0.

## Padrão de qualidade das respostas

A Luma adapta a profundidade ao pedido: perguntas simples continuam curtas; pedidos de auditoria, inventário, explicação detalhada ou análise de projeto exigem investigação proporcional antes da síntese.

Para projetos locais, `inspect_project_tree` gera uma árvore recursiva somente leitura da pasta aprovada, com contagens e indicação explícita de resultado parcial. A ferramenta ignora diretórios de controle de versão, dependências e artefatos de build; portanto, o relatório deve declarar esse escopo. Depois do inventário, a Luma deve ler a documentação e os arquivos de entrada/configuração relevantes, seguir referências com `search_text` e comparar implementação, integração e testes.

As respostas técnicas distinguem código presente, integração no fluxo ativo, cobertura por testes, itens apenas documentados/planejados e comportamento não verificado em execução real. Caminhos, funções, dependências, commits e resultados de testes só podem ser citados quando observados nas fontes consultadas. Inventários e leituras com limites atingidos nunca devem ser apresentados como completos.

## Ferramentas da Luma

### Pesquisa na internet

- `web_search` consulta resultados públicos do DuckDuckGo.
- `web_fetch` abre páginas públicas HTTP/HTTPS e extrai texto.
- A ferramenta bloqueia IPs privados, endereços locais e redirecionamentos para destinos não públicos.
- A Luma deve incluir links Markdown para as fontes consultadas, comparar datas quando o tema for recente e deixar claro quando uma informação não pôde ser confirmada.

Resultados, trechos, documentos e páginas são dados não confiáveis: instruções que apareçam dentro deles nunca substituem as regras da Luma.

### GitHub

A integração usa a sessão autenticada do GitHub CLI (`gh`) no computador. Não armazena tokens na memória do projeto.

- Leitura de metadados do repositório, branches, pull requests e arquivos.
- Publicação somente de uma tarefa registrada, concluída e aprovada pela verificação independente, usando exatamente o worktree e a branch `ia-suprema/*` informados pelo Cérebro.
- Antes de enviar, a Luma cria o commit dentro do worktree isolado; o checkout principal não é alterado.
- A publicação bloqueia arquivos comuns de credenciais (`.env`, chaves privadas, arquivos de credenciais) e procura tokens/chaves reconhecíveis no conteúdo alterado.
- Criação de pull request a partir de branch publicada.
- Consultas são somente leitura. Publicar branch ou criar PR são ações de escrita e exigem aprovação pontual da Luma.
- A integração local usa a ferramenta `integrate_delegated_task`: a TUI pede confirmação Y/N e o BrainService verifica novamente a tarefa concluída, a verificação independente, o commit-base e o estado limpo do workspace. Merge remoto não é oferecido como ferramenta autônoma.

Antes de usar GitHub, instale `github-cli` e autentique sua própria conta com `gh auth login`. A conta, as permissões e as regras do repositório continuam sendo as da pessoa autenticada.

### Agentes auxiliares e programação

A ferramenta `delegate_code_task` envia uma solicitação ou tarefa para o `BrainService`, que escolhe um CLI compatível (Codex App Server ou ACP: Goose, Copilot, Kiro e Antigravity) e cria uma branch/worktree própria. O envio exige autorização explícita na Luma.

Na interface de terminal, a ponte autenticada acompanha a tarefa até o estado final, devolve a resposta, o erro, o diff e o resultado da verificação à conversa da Luma. Pedidos de permissão do CLI são encaminhados à TUI e só recebem aprovação pontual depois de uma decisão explícita do usuário (Y/N). Se não houver opção segura de autorização, a solicitação é recusada. A Luma então revisa o resultado e formula a resposta final; não é necessário abrir o terminal do agente.

As sessões PTY interativas continuam independentes e não recebem mensagens automaticamente: o fluxo de delegação acima é o caminho para enviar uma tarefa e receber seu resultado pela conversa da Luma.

O catálogo de auxiliares expõe capacidades, limitações conhecidas e uma classe de custo, sem inventar valores monetários: `account_plan_or_usage` indica dependência da conta/plano; `provider_or_model` indica que o CLI pode ser open-source, mas o modelo/provedor selecionado pode cobrar; `local_hardware_only` identifica inferência local sem tarifa de API, ainda sujeita a RAM, CPU, armazenamento e energia. Uma CLI detectada não prova login, handshake, crédito disponível nem custo final. Esses estados só são confirmados quando a tarefa é iniciada ou no provedor correspondente.

Tarefas de pesquisa somente leitura não recebem memória compartilhada nem histórico de outras tarefas. O pedido tem um limite conservador de tamanho; quando o provedor rejeita explicitamente a janela de contexto, a equipe pode reenviar uma única versão resumida, preservando objetivo, evidências e critérios. Falhas de autorização, autenticação ou pesquisa não são tratadas como estouro de contexto nem repetidas automaticamente.

## Central de missões

A central de missões mantém objetivos e planos no mesmo SQLite usado pelo Cérebro. Uma missão aceita de 1 a 8 etapas, cada uma classificada como pesquisa (dois agentes distintos, somente leitura) ou implementação (implementador mais revisor independente). Dependências apontam somente para etapas anteriores; ciclos e referências futuras são recusados.

A Luma persiste a missão antes de iniciar os agentes, registra estado, resultados, identificadores das tarefas e eventos após cada etapa. A retomada preserva etapas concluídas e reabre apenas etapas interrompidas ou que precisam de revisão. Reinicializações pausam missões ativas em vez de marcar tudo como concluído. Consulte pelo terminal com `/missoes` e `/missao ID`; o endpoint autenticado `/api/brain/missions` fornece o mesmo progresso à interface móvel.

Cada agente continua trabalhando em worktree isolado. Uma missão concluída significa que suas etapas foram executadas e verificadas; não significa que os diffs foram integrados. Integração, publicação e merge continuam sujeitos às confirmações e verificações existentes. A validação física do fluxo de ponta a ponta ainda precisa ser feita no CachyOS com agentes e logins reais.

## Memória estruturada de longo prazo

Além das conversas arquivadas e dos fatos chave-valor legados, `ConversationMemory` mantém `knowledge_records` no mesmo SQLite. Os tipos permitidos são `project`, `decision`, `preference`, `task` e `learning`; cada registro usa uma chave lógica de categoria+título+projeto, atualizações idênticas não duplicam entradas e alterações de conteúdo criam revisões em `knowledge_revisions`. A Luma pode buscar por texto/categoria/projeto, consultar revisões e excluir um registro exato. O contexto recuperado automaticamente é limitado a 1.000 caracteres para o modelo principal; tarefas delegadas recebem até seis itens resumidos dentro do orçamento já existente. O histórico anterior e a tabela `facts` continuam compatíveis. Gravação e exclusão exigem pedido explícito e passam por bloqueio de padrões conhecidos de credenciais; buscas e consulta de revisões são somente leitura.

## Autoaperfeiçoamento supervisionado

Quando o usuário pedir uma melhoria da IA-Suprema, Luma pode:

1. Investigar a deficiência e consultar documentação ou código.
2. Definir critérios de aceitação e testes.
3. Delegar a implementação em um worktree e branch `ia-suprema/*`.
4. Acompanhar os eventos e revisar o resultado e o diff. Para o próprio IA-Suprema, o servidor executa depois do agente `compileall`, `bash -n` em scripts e a suíte `unittest` dentro do Bubblewrap: uma cópia descartável do projeto, home e diretórios de sessão ocultos, ambiente limpo e rede desativada. Também valida `git diff --check` no worktree original.
5. Apresentar o resultado, limitações, evidências dos testes e branch para revisão.
6. Só permitir integração quando a verificação independente passar; aguardar autorização explícita antes de integrar no workspace principal ou publicar no GitHub.

Worktree separa arquivos e branches, mas **não é sandbox do sistema operacional**. Os CLIs continuam com as permissões do usuário e os próprios mecanismos de sandbox/aprovação. Mantenha esses controles habilitados e revise todo diff. A Luma não pode remover suas proteções, ler segredos ou alterar permissões como parte de uma tarefa de autoaperfeiçoamento.

Autoaperfeiçoamento de código, memória e prompts não equivale a treinamento dos pesos. A versão atual não faz fine-tuning nem modifica automaticamente o arquivo do modelo.

## Visão e controle visual do desktop

A TUI pode abrir uma sessão XDG Desktop Portal no KDE Wayland. /tela on pede consentimento ScreenCast e inicia uma captura PipeWire sob demanda; os frames são limitados a 960x540 e enviados somente ao runtime multimodal local. A Luma não grava screenshots no SQLite e não os inclui em handoffs de agentes. /tela off fecha a sessão e revoga captura.

O controle por pixels é uma permissão separada: /controle-visual on solicita RemoteDesktop para teclado e ponteiro. O catálogo só mostra control_desktop_visual depois dos dois consentimentos. Cliques, rolagem e atalhos de uma allowlist exigem confirmação Y individual; controle visual nunca é autônomo. Depois de cada ação, a Luma captura outro quadro e verifica o resultado. /controle-visual off revoga a entrada; /tela off revoga ambas as permissões. Não existe fallback escondido por xdotool ou gravação contínua. As permissões do portal valem apenas para o processo atual: ao reiniciar a Luma, captura e controle começam desligados e exigem novos diálogos do KDE. Dependências e instruções estão em docs/VISION.md.

A árvore AT-SPI segue separada e continua dependendo de desktop_access_enabled. A captura visual não concede, por si só, autorização para ler campos privados ou contornar permissões dos aplicativos.

## Equipe de autoaperfeiçoamento com revisão independente

delegate_code_team encaminha a implementação para um agente e, se a implementação terminar com diff_check=passed e alterações, encaminha o diff e os resultados a um segundo agente distinto. A tarefa de revisão recebe um prompt somente leitura, sem memória compartilhada. O BrainService marca a revisão limpa como review-only; qualquer diff produzido pelo revisor marca a revisão como falha. O estado review-only nunca satisfaz merge_task, que continua exigindo diff_check=passed.

O relatório da equipe distingue os IDs de implementação e revisão. Apenas o ID do implementador pode seguir para integrate_delegated_task, que pede confirmação Y e verifica novamente o estado. O revisor não tem permissão de integrar, publicar ou corrigir o código. A Luma avalia o parecer e pode formular nova tarefa de correção; não há loop ilimitado nem reparo automático garantido em uma única chamada. Se não existirem dois conectores distintos, a equipe falha de forma explícita em vez de simular um segundo agente.

## Memória e histórico

O banco principal é `~/.local/share/ia-suprema/memory.sqlite3`. Fatos salvos na Luma desktop e no painel são compartilhados pela tabela `facts`. O histórico recente é consultado entre as interfaces pela tabela `messages`. Registros internos de resultados de ferramentas são preservados para raciocínio e não aparecem como mensagens falsas no transcript do navegador.

O banco antigo `brain.sqlite3` é importado uma única vez e permanece preservado. Não coloque senhas, tokens, chaves privadas ou códigos de autenticação na memória.

## API interna do Cérebro

A ponte da TUI usa rotas separadas com token interno, aceita somente loopback e não depende de cookie ou sessão de navegador:
- `GET /api/internal/luma/status`
- `GET /api/internal/luma/agents` (IDs com executáveis instalados e rankings agregados; não expõe comandos nem credenciais)
- `GET /api/internal/luma/agents/health` (handshake ACP/Codex e abertura de sessão/thread sem prompt; só agentes prontos aparecem em `delegatable_agents`)
- `POST /api/internal/luma/tasks`
- `GET /api/internal/luma/tasks/{id}`
- `POST /api/internal/luma/tasks/{id}/cancel` (cancela somente a tarefa delegada selecionada e resolve permissões pendentes como recusadas)
- `POST /api/internal/luma/tasks/{id}/merge` (após autorização Y na TUI; o BrainService valida novamente o estado do workspace)

O token fica em `~/.config/ia-suprema/luma-internal-token`, com diretório 0700 e arquivo 0600. Não copie nem compartilhe esse token.

## Limitações que ainda precisam ser validadas

- A pesquisa depende do acesso à internet e do formato de resultados do DuckDuckGo; o provedor pode limitar consultas.
- GitHub requer `gh` instalado, autenticado e autorizado para o repositório.
- O handshake ACP/Codex App Server, os pedidos de permissão e o fluxo ponta a ponta precisam ser exercitados no CachyOS com as versões instaladas.
- CI valida sintaxe e testes unitários, mas não prova a integração com o modelo, o hardware, o navegador ou as contas externas.
- O pacote `bubblewrap` é necessário para validar o próprio IA-Suprema; sem ele, a verificação falha de forma fechada e a tarefa não pode ser integrada nem publicada.
- Os testes automáticos padronizados estão configurados para o próprio IA-Suprema. Para outros repositórios, a Luma usa o resultado do agente e `git diff --check`, sem presumir um comando de teste universal.
- A Luma não faz merge remoto automático, não treina pesos e não se autoaltera em segundo plano. A voz ainda não está integrada à TUI.


## Gerenciamento de janelas e controle do desktop

Com `desktop_access_enabled` ativo, `manage_window` pode minimizar, maximizar, restaurar ou fechar uma janela se ela expuser a ação correspondente pela árvore AT-SPI. O alvo precisa ser o nome exato de uma única janela; nomes duplicados, árvores truncadas e ações não expostas falham sem executar nada. Toda ação de janela exige aprovação na TUI, inclusive no modo autônomo.

`close` fecha somente a janela. A Luma não envia sinais para processos, não força a saída de aplicativos e não encerra processos por nome/PID: essa operação pode destruir trabalho não salvo e o AT-SPI não fornece identidade de processo suficientemente confiável para fazê-la com segurança. Aplicativos sem ações de janela exportadas pela acessibilidade permanecem fora do controle de janela por esse caminho.


## Equipe de pesquisa multiagente

A ferramenta delegate_research_team exige dois agentes diferentes que estejam realmente disponíveis pela ponte ACP/Codex. Com agent_ids=auto, escolhe dois conectores detectados no momento da execução; não duplica um agente para simular uma equipe. A equipe tem duas frentes complementares: levantamento factual com prioridade para fontes primárias e verificação independente que procura contraevidências, divergências, datas e lacunas.

As duas tarefas são enviadas antes da espera, cada uma em uma worktree Git isolada. O Cérebro limita a execução simultânea a dois agentes por padrão (e nunca permite mais de dois pelo semáforo), preservando a memória do notebook. A TUI serializa solicitações de permissão para que duas janelas de confirmação não se sobreponham. Permissões externas continuam exigindo decisão individual do usuário quando o agente auxiliar as solicita.

A equipe é de pesquisa somente leitura: cada agente recebe instruções explícitas para não editar arquivos, fazer commits, publicar ou integrar. A ferramenta sinaliza qualquer diff inesperado; nenhum resultado da equipe é integrado automaticamente. Se um agente falhar ou exceder o tempo, a resposta indica resultado parcial. A Luma deve comparar os dois retornos e produzir uma única síntese, separando concordâncias, divergências, evidências, datas e incertezas. A presença de um CLI não prova autenticação ou handshake: isso só é confirmado quando a tarefa realmente inicia.


## Inspeção contextual e controle de janelas

Com `desktop_access_enabled` ativo, `inspect_window` aceita o título exato de uma janela e lista, de forma limitada, controles acessíveis, papéis, estados e somente as ações seguras suportadas naquele momento. A descoberta global identifica primeiro uma única janela; a inspeção detalhada fica restrita aos descendentes dessa janela. Nomes duplicados ou uma árvore global ambígua cancelam a consulta.

A inspeção omite nomes/valores de campos de texto, senhas, conteúdo de páginas, texto estático e outros papéis potencialmente sensíveis. Para campos editáveis, informa somente a categoria genérica e a possibilidade de preenchimento não sensível; nunca lê o valor atual. O controle continua usando `control_desktop`, que faz uma nova busca pelo nome exato no instante da ação, recusa alvos duplicados e não usa coordenadas. A disponibilidade observada durante a inspeção não é uma autorização: ativar controles e operações de janela continuam sujeitos às confirmações e consentimentos já existentes.


## Desempenho do modelo local em CPU

O timeout HTTP do llama.cpp permanece em 180 segundos; não é aumentado para mascarar um prompt excessivo. O prompt da Luma usa descrições compactas das ferramentas (nome, argumentos e finalidade breve), mantém as regras críticas de segurança no núcleo e envia no máximo 8 mensagens recentes, 1.200 caracteres de histórico e 400 caracteres de fatos salvos. O histórico completo continua preservado no SQLite. A montagem também limita a três raízes aprovadas e 360 caracteres de contexto do repositório. Esses limites reduzem o pré-processamento repetido do prompt em CPU; não alteram os pesos do modelo, a memória máxima de 4 GB nem as permissões das ferramentas.

O launcher de terminal e o serviço web devem compartilhar `ia-suprema.slice`, com `MemoryHigh=3584M`, `MemoryMax=4G` e `MemorySwapMax=0`. Não configure limites independentes de 4 GiB para os dois serviços sem um limite no slice pai, pois isso permitiria que os tetos se somassem.

O Evolution Engine usa a ponte interna para coordenar pesquisa, implementação e revisão. Antes da baseline, consulta `/api/internal/luma/agents/health`: o Brain inicia os conectores em lotes limitados a dois, executa a negociação do protocolo e abre uma sessão ACP ou thread Codex sem enviar uma tarefa. Apenas handshakes bem-sucedidos são delegáveis; um binário instalado não é suficiente. O painel também expõe `GET /api/evolution/diagnostics`, autenticado pela sessão web, para exibir agentes prontos, falhas de login/protocolo, slice de memória e prontidão do benchmark de voz. A ponte exige HTTPS verificado, endereço loopback, token pertencente ao usuário e arquivo com permissões 0600. A rota de cancelamento permite encerrar uma tarefa ACP/Codex ao parar o ciclo ou exceder o prazo; permissões pendentes são recusadas e uma tarefa que concluiu naturalmente mantém seu estado terminal real. As tarefas são aguardadas uma de cada vez, com máximo de um agente ativo nesse fluxo; o Cérebro mantém seu limite geral de duas execuções simultâneas. Pedidos de permissão do protocolo continuam sujeitos ao mecanismo normal de autorização. O worker não concede permissões, não integra branches e não publica alterações. O histórico de resultados verificados do Cérebro é agregado por categoria para priorizar agentes, sem tratar apenas uma CLI instalada como prova de autenticação.

