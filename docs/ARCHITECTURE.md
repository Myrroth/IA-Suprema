# Arquitetura

## Interface flutuante

A interface principal é o painel completo de conversa, mas a aplicação inicia diretamente
no HUD flutuante; a janela grande permanece oculta até o botão de expansão ser acionado.
O Toplevel do HUD apresenta apenas a última pergunta, a resposta e um status curto.
Ele é arrastável, ajusta a altura conforme o conteúdo, limita sua posição aos limites da
tela, faz uma transição curta de opacidade e pulsa discretamente o indicador durante
escuta, análise e fala. Fechar o painel principal apenas o oculta e mantém a sessão de voz
ativa; o botão de energia no HUD encerra o aplicativo.

No KDE Plasma/Wayland, a permanência acima de todas as janelas depende das regras do
compositor e da camada XWayland usada pelo Tk. O código solicita `-topmost` e transparência
quando disponíveis, mas a confirmação visual precisa ser feita na sessão real do usuário.

## Hardware-alvo
CachyOS/Arch x86_64, Intel Core i5-12450H, 8 GB de RAM. GPU dedicada não é requisito; llama.cpp é iniciado com --n-gpu-layers 0.

## Componentes
1. Tkinter: painel de conversa e HUD flutuante em paleta grafite/cinza-prata.
2. SupremaAgent: contexto, parser JSON, cadeia autônoma allowlisted e validação das ferramentas.
3. ToolExecutor: ferramentas fixas, sem shell genérico; autonomia persistente configurável e acesso controlado à pasta pessoal.
4. ConversationMemory: histórico SQLite local e fatos duradouros explícitos, injetados no contexto com orçamento de 1.200 caracteres.
5. LocalModelRuntime: llama-server via API compatível com OpenAI no loopback, com saída JSON guiada por esquema.
6. systemd cgroup: teto de 4 GiB para interface e processos filhos.

## Modelo inicial
Qwen3.5 2B Q4_K_M em GGUF, arquivo de 1,31 GB publicado por SoAIHQ, com SHA-256 fixado e verificado pelo instalador. Contexto 16.384 por padrão (configuração limitada a 32.768), uma sequência em paralelo, seis threads de CPU, lote 256, micro-lote 64 e cache KV Q8 para reduzir buffers temporários. O modelo Qwen3.5-2B declara contexto nativo muito maior, mas o aplicativo usa um limite conservador para manter a inferência dentro do cgroup de 4 GiB. O tamanho do arquivo não representa o RSS final: contexto, buffers, servidor e GUI também consomem RAM.

## Inicialização do motor
llama-server --host 127.0.0.1 --port 12345 --ctx-size 2048 --threads 6 --threads-batch 4 --parallel 1 --batch-size 256 --ubatch-size 64 --n-gpu-layers 0 --cache-type-k q8_0 --cache-type-v q8_0

## Memória
O script cria um scope systemd do usuário com MemoryHigh=3584M, MemoryMax=4G e MemorySwapMax=0. A GUI, llama-server e a voz ficam no mesmo cgroup. O aplicativo lê memory.current, memory.max e memory.peak e mostra RAM atual e pico no cabeçalho. Se cgroup v2 ou systemd do usuário não estiver disponível, a inicialização é bloqueada. O limite não inclui KDE nem outros aplicativos. MemoryMax impede ultrapassar 4 GiB, mas o kernel pode encerrar processos dentro do cgroup se houver pressão de memória; o pico real e a velocidade ainda precisam ser medidos no notebook.

## Estado e próximos passos
A voz local em português, ativação exclusiva por Luma, reconhecimento Whisper Quality,
resposta determinística para perguntas sobre o horário local, autonomia contínua com allowlist,
acesso opcional à pasta pessoal, diagnóstico, leitura/edição com backup, abertura de aplicativos
e HUD flutuante fazem parte da versão atual. O controle visual do desktop no Wayland e a pesquisa
interna com fontes confiáveis continuam no roteiro; ainda não são capacidades implementadas.


## Processos abertos pela IA
## Acesso visual inicial
A inspeção somente-leitura usa o leitor opcional AT-SPI para obter nomes, funções e estados
dos elementos que os aplicativos exportam. A configuração `desktop_access_enabled` começa
desativada e precisa ser habilitada pelo usuário. Campos de texto e senha são omitidos.
Esse leitor não captura pixels nem envia eventos de entrada.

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

A inspeção AT-SPI atual é independente dessa autorização de captura/entrada: ela só lê
metadados de acessibilidade e não concede acesso a pixels, mouse, teclado ou área de
transferência. A pesquisa interna terá uma allowlist de domínios e manterá os metadados das fontes apenas para auditoria; a conversa normal exibirá somente a síntese.

Aplicativos externos, Konsole, arquivos e jogos Godot são iniciados por systemd-run em scopes irmãos dentro de app.slice. Assim, não herdam o MemoryMax=4G do processo da IA. Se não for possível criar o scope separado, a ferramenta recusa abrir o aplicativo em vez de colocá-lo dentro do limite da IA.

## Diagnóstico offline
`python scripts/diagnose.py` verifica Python/Tkinter, llama-server, cgroup v2, systemd do usuário, hash do GGUF, dependências de voz, integração do desktop, porta local e telemetria disponível. Pode salvar relatório JSON; não faz chamadas de rede nem inclui caminhos pessoais no relatório.
