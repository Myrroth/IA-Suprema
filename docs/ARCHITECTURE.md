# Arquitetura

## Orbe e execução em segundo plano

O atalho do KDE chama `scripts/launch.sh`, que exige uma sessão gráfica e importa
as variáveis disponíveis de `DISPLAY`, `WAYLAND_DISPLAY`, `XAUTHORITY` e da sessão
para o gerenciador systemd do usuário antes de iniciar o serviço limitado por cgroup.
O instalador remove habilitações antigas em `default.target`; o serviço não deve ser
habilitado para iniciar no boot, pois o ambiente gráfico ainda pode não existir.
O serviço é iniciado sob demanda pelo menu do KDE e não cria uma segunda instância se
já estiver ativo. Enquanto estiver residente, Tk mantém o loop de eventos oculto e o
Vosk aguarda a palavra de ativação; não existe janela visível em repouso.

Ao detectar “Luma”, o app abre o orbe circular e inicia o carregamento de
`llama-server` em uma thread. A fala de comando é reconhecida localmente e a
solicitação fica enfileirada até o modelo estar pronto. O modelo é encerrado após
120 segundos sem atividade, desde que não haja tarefa ou autorização pendente.
O listener de wake word continua ativo. Fechar o painel completo apenas o oculta;
clicar no orbe abre o painel. Um segundo acionamento do atalho envia SIGUSR1 ao
serviço ativo para abrir o painel, em vez de iniciar outro processo. “Luma, desligar”
encerra o serviço.

O orbe tem 128×128 px e é desenhado em um Canvas sem controles de janela. No X11
ou XWayland, o módulo `window_shape.py` tenta aplicar uma máscara circular via
XShape. Se o backend não disponibilizar XShape, o círculo continua desenhado,
mas a janela pode conservar a área retangular invisível. A validação de recorte,
transparência e camada superior depende da sessão real do KDE/Wayland.

Apenas o detector de ativação continua em execução no estado ocioso. Portanto,
o uso de recursos não é zero: Vosk mantém o modelo pequeno e o microfone ativos.
O motor principal e seu modelo GGUF são carregados somente após a chamada e
descarregados após o intervalo ocioso.

## Hardware-alvo
CachyOS/Arch x86_64, Intel Core i5-12450H, 8 GB de RAM. GPU dedicada não é requisito; llama.cpp é iniciado com --n-gpu-layers 0.

## Componentes
1. Tkinter: painel de conversa e orbe circular oculto em repouso, em paleta grafite/cinza-prata.
2. SupremaAgent: contexto, parser JSON, cadeia autônoma allowlisted e validação das ferramentas.
3. ToolExecutor: ferramentas fixas, sem shell genérico; autonomia persistente configurável e acesso controlado à pasta pessoal.
4. ConversationMemory: contexto operacional ativo, transcrição visível compartilhada, arquivo de conversas, resumos compactos, fatos duradouros e métricas SQLite. O contexto enviado ao modelo é limitado por caracteres e mensagens recentes.
5. LocalModelRuntime: llama-server via API compatível com OpenAI no loopback, com saída JSON guiada por esquema.
6. systemd cgroup: teto de 4 GiB para interface e processos filhos.

## Modelo inicial
Qwen3.5 2B Q4_K_M em GGUF, arquivo de 1,31 GB publicado por SoAIHQ, com SHA-256 fixado e verificado pelo instalador. Contexto 16.384 por padrão (configuração limitada a 32.768), uma sequência em paralelo, seis threads de CPU, lote 256, micro-lote 64 e cache KV Q8 para reduzir buffers temporários. O modelo Qwen3.5-2B declara contexto nativo muito maior, mas o aplicativo usa um limite conservador para manter a inferência dentro do cgroup de 4 GiB. O tamanho do arquivo não representa o RSS final: contexto, buffers, servidor e GUI também consomem RAM.

## Inicialização do motor
llama-server --host 127.0.0.1 --port 12345 --ctx-size 2048 --threads 6 --threads-batch 4 --parallel 1 --batch-size 256 --ubatch-size 64 --n-gpu-layers 0 --cache-type-k q8_0 --cache-type-v q8_0

## Memória
O serviço systemd do usuário aplica MemoryHigh=3584M, MemoryMax=4G e MemorySwapMax=0. A GUI, llama-server e a voz ficam no mesmo cgroup. O aplicativo lê memory.current, memory.max e memory.peak e mostra RAM atual e pico no cabeçalho. Se cgroup v2 ou systemd do usuário não estiver disponível, a inicialização é bloqueada. O limite não inclui KDE nem outros aplicativos. MemoryMax impede ultrapassar 4 GiB, mas o kernel pode encerrar processos dentro do cgroup se houver pressão de memória; o pico real e a velocidade ainda precisam ser medidos no notebook.

## Estado e próximos passos
A voz local em português, ativação exclusiva por Luma, reconhecimento Whisper Quality,
resposta determinística para perguntas sobre o horário local, autonomia contínua com allowlist,
acesso opcional à pasta pessoal, diagnóstico, leitura/edição com backup, abertura de aplicativos,
histórico compartilhado e comandos de memória fazem parte da base de software. A operação de voz
e o HUD antigo não são iniciados pela TUI terminal-first.


## Processos abertos pela IA
## Acesso visual inicial
A inspeção usa o leitor opcional AT-SPI para obter nomes, funções e estados dos elementos que
os aplicativos exportam. A configuração `desktop_access_enabled` começa desativada e precisa
ser habilitada pelo usuário. Valores de campos e senhas nunca são lidos. Além da inspeção, a
ferramenta `control_desktop` pode ativar um botão/menu/link pelo nome exato ou preencher um
campo editável não sensível. Ativar controles sempre exige aprovação explícita na TUI.
Preencher texto também exige aprovação por padrão; a configuração revogável
`desktop_control_autonomous`, ativada por `/desktop-text-auto on`, permite somente o
preenchimento de campos não sensíveis sem nova confirmação. `/desktop off` revoga ambas as
permissões. Nomes ambíguos, árvores truncadas, controles não suportados e campos seguros são
recusados. A ação não lê de volta o texto digitado.

## Interfaces futuras
A próxima etapa visual deve usar os portais XDG oficiais, sem simular controle por X11/XTest.
A sessão combinada segue o fluxo RemoteDesktop `CreateSession → SelectDevices → Start`,
que apresenta ao usuário a autorização dos dispositivos. Quando for necessário ver a tela,
o mesmo identificador de sessão pode ser usado por ScreenCast para selecionar a origem e
abrir o fluxo PipeWire. Para entrada, a integração preferencial é EIS via `ConnectToEIS`;
nesse modo, os métodos de notificação D-Bus não devem ser misturados na mesma sessão.
Persistência de uma sessão combinada de captura e controle é gerenciada pelo portal
RemoteDesktop, com token de restauração revogável; o portal continua sendo responsável
por abrir e encerrar a sessão. Esses passos ainda não estão implementados.

O controle AT-SPI atual opera somente sobre controles nomeados que os aplicativos exportam.
Ele não concede captura de pixels, mouse livre, teclado global ou automação de aplicativos sem
acessibilidade. A integração completa de desktop deve usar os portais XDG RemoteDesktop e
ScreenCast, PipeWire e EIS, com autorização da sessão Wayland; não se deve contornar essas
permissões via XTest ou injeção global. A Luma web oferece pesquisa DuckDuckGo e leitura de páginas públicas via
`web_search` e `web_fetch`. A validação de URL rejeita endereços locais/privados e
redirecionamentos para destinos não públicos; os conteúdos recuperados são dados não
confiáveis e a Luma deve apresentar links para as fontes consultadas.

Aplicativos externos, Konsole, arquivos e jogos Godot são iniciados por systemd-run em scopes irmãos dentro de app.slice. Assim, não herdam o MemoryMax=4G do processo da IA. Se não for possível criar o scope separado, a ferramenta recusa abrir o aplicativo em vez de colocá-lo dentro do limite da IA.



A autorização persistente `agent_delegation_autonomous` é desativada por padrão e pode ser
concedida/revogada com `/agentes-auto on|off`. Quando ativa, permite iniciar a delegação
e solicitar a revisão de outro agente sem repetir a confirmação inicial. Não aprova pedidos
de permissão feitos pelos CLIs auxiliares, integração de worktrees, publicação de branches,
criação de PR ou merge; esses caminhos continuam sujeitos às confirmações normais.


O companion móvel consulta a transcrição visível periodicamente; a TUI consulta o mesmo SQLite
e também verifica ações pendentes no serviço web. Ações originadas no celular permanecem no
processo `LumaWebService`, mas a prévia é exposta somente por endpoints internos protegidos
por token local e loopback. O terminal aprova/recusa usando um ID aleatório de ação; o serviço
valida esse ID antes de executar, evitando autorizar uma prévia que tenha mudado. A rota pública
de aprovação retorna 403. Se a TUI não estiver aberta, a ação fica pendente até o terminal
conectar; não há aprovação pelo celular.


## Voz na TUI

A captura de microfone, palavra de ativação e síntese de fala são executadas pelo
`VoiceController` dentro do processo da TUI. `voice_autostart` controla o início automático
ao abrir `luma`; `/voz on|off` altera essa preferência de forma persistente. A voz usa os
modelos locais e não envia áudio para serviços remotos. Confirmações por voz só são aceitas
quando existe uma ação/permissão pendente. Enquanto a síntese está falando, o reconhecedor
descarta texto capturado dos próprios alto-falantes; somente a palavra de ativação pode
interromper a fala. Não existe serviço de voz headless nem interface gráfica separada nesta
arquitetura.

## Memória, histórico e telemetria

A tabela `messages` guarda contexto operacional do agente; `chat_messages` guarda apenas
mensagens visíveis do usuário e respostas finais da Luma. `archived_conversations` e
`archived_messages` preservam transcrições antigas. `active_summary` mantém um resumo
compacto depois de `/resume`. O comando `/clear` arquiva a conversa e limpa apenas o
contexto ativo; fatos duradouros permanecem. `/resume ID` restaura uma conversa arquivada,
e `/conversas` é a única interface de terminal para listar/abrir o arquivo.

A TUI, o serviço de chat e o companion usam o mesmo SQLite. A tela visível recebe apenas
`chat_history`; resultados brutos de ferramentas continuam fora da transcrição. A telemetria
registra duração e sucesso das chamadas de ferramentas e do modelo, com retenção limitada.
`/metricas` mostra chamadas, falhas, taxa de sucesso e latência média/p95/máxima. Métricas
não equivalem a benchmark de hardware; RAM/CPU e desempenho real ainda precisam ser medidos
no Acer durante uso representativo.

## Diagnóstico offline
`python scripts/diagnose.py` verifica Python/Tkinter, llama-server, cgroup v2, systemd do usuário, hash do GGUF, dependências de voz, integração do desktop, porta local e telemetria disponível. Pode salvar relatório JSON; não faz chamadas de rede nem inclui caminhos pessoais no relatório.


## Servidor web e sessões de agentes

O pacote opcional ia_suprema.web adiciona o painel HTTPS local. FastAPI entrega os assets estáticos; WebSocket encaminha bytes de sessões PTY aos terminais xterm.js no navegador. A camada AgentManager mantém uma lista fechada de executáveis (Codex, Devin, Antigravity, Copilot, Kiro, Claude Code, Goose, Aider e Ollama), detecta instalações pelo PATH e limita o número de sessões ativas. O workspace inicial é a raiz do repositório e caminhos externos são recusados.

A senha do painel é gerada no primeiro início; somente o hash PBKDF2 com salt é persistido em ~/.config/ia-suprema/web-auth.json. O cookie de sessão é HttpOnly, Secure e SameSite=Strict. O servidor aceita apenas clientes loopback, privados ou link-local. O TLS local é criado por mkcert e o nome de host é anunciado por mDNS quando Avahi está habilitado.

As sessões PTY iniciam as CLIs oficiais, sem interceptar ou armazenar logins e tokens do provedor. O usuário conclui a autenticação no terminal do próprio agente. Cada CLI continua sujeita ao seu próprio mecanismo de sandbox, aprovação, plano e cota. A central também oferece uma página Cérebro com conectores iniciais ACP e Codex App Server para delegar tarefas; consulte a seção seguinte. A interoperabilidade real depende das versões instaladas e ainda requer validação no Acer.


## Cérebro compartilhado e orquestração web

O painel web usa a Luma como inteligência central pela rota `/luma`, instanciando a mesma classe `SupremaAgent`, `ConversationMemory`, `ToolExecutor` e `LocalModelRuntime` do desktop. As interfaces compartilham o banco SQLite `~/.local/share/ia-suprema/memory.sqlite3`, incluindo fatos e histórico recente. O antigo `brain.sqlite3` é migrado uma única vez e preservado. Tabelas adicionais registram tarefas, eventos e decisões de permissão. O console `/brain` é infraestrutura operacional, não uma segunda IA. A Luma desktop chama o mesmo BrainService por uma API HTTPS local com token privado em `~/.config/ia-suprema/luma-internal-token`; essa API aceita apenas loopback, e o token fica em diretório 0700/arquivo 0600.

O roteador tenta usar o primeiro modelo do Ollama local para selecionar entre executáveis ACP detectados (Goose, Copilot, Kiro, Antigravity) e Codex App Server. Para CLIs abertas em sessões PTY independentes, o usuário pode copiar o bloco de contexto pelo painel e colá-lo após concluir o login; não há injeção automática em terminais interativos. Quando o modelo não está disponível, usa fallback determinístico. Um semáforo limita a execução simultânea a uma tarefa por padrão; a fila aceita até oito registros.

Cada tarefa opera em um Git worktree e branch próprios. Pedidos de permissão suportados são mostrados ao usuário, aceitos apenas uma vez ou recusados, com expiração. Após o resultado, o serviço executa os testes independentes do próprio IA-Suprema (`compileall`, `bash -n`, `unittest discover`) e `git diff --check`; o diff é capturado depois dos testes. A integração local nunca é automática: exige verificação aprovada, HEAD principal inalterado e workspace sem alterações locais; conflito causa abort. Para publicar no GitHub, a Luma precisa de autorização e de uma tarefa concluída/verificada; o commit é criado no worktree da tarefa, depois de uma verificação de arquivos/segredos, e só a branch `ia-suprema/*` é enviada. O worktree é isolamento de código/branch, **não** sandbox do sistema operacional. Os agentes conservam as permissões e os controles de segurança dos seus próprios CLIs.

A versão atual não treina nem altera os pesos do modelo. Sessões PTY comuns continuam independentes e recebem contexto somente por cópia manual. A interoperabilidade com os protocolos e a operação ponta a ponta precisam ser validadas com as versões de CLI, logins e hardware reais.


## Luma como inteligência central no painel web

A rota autenticada `/luma` instancia a mesma `SupremaAgent`, `Settings`, `ConversationMemory`,
`ToolExecutor` e `LocalModelRuntime` da Luma desktop. Ambas usam o mesmo llama-server
loopback em `127.0.0.1:12345`: o runtime conecta-se a uma instância saudável já existente
em vez de carregar um segundo modelo. Histórico recente e fatos ficam no mesmo SQLite.
A conversa mantém o limite de contexto definido pela Luma.

O console `/brain` não é um segundo agente. É a infraestrutura operacional para fatos,
tarefas, eventos e revisão. A Luma web pode delegar tarefas aos agentes ACP/Codex em
worktrees isolados, acompanhar resultados, pesquisar a web e consultar o GitHub via GitHub
CLI autenticado. Publicação de branches e criação de PRs pedem autorização; merge continua
manual. O serviço web também aplica MemoryHigh=3584M, MemoryMax=4G e MemorySwapMax=0
quando instalado pelo script atualizado. Um lock serializa a inicialização do llama-server;
o HUD desktop não o descarrega enquanto o coordenador web da Luma estiver disponível.

Autoaperfeiçoamento significa mudanças verificáveis no software: investigar, abrir branch,
implementar, testar, revisar diff e esperar autorização para integrar. Isso não altera os
pesos do modelo e não permite enfraquecer as proteções. Worktrees continuam sendo
isolamento de branch/arquivos, não sandbox do sistema operacional.
