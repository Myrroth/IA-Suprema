# Segurança e permissões

Regra central: o usuário concede autorização persistente ao modo autônomo; o modelo solicita ferramentas; o aplicativo valida; o executor fixo realiza somente operações locais permitidas.

## Autonomia contínua
A autonomia contínua vem ativada por padrão, conforme solicitado pelo usuário, e pode ser revogada pelo controle na interface ou pela voz (“Luma, desative a autonomia”). Enquanto ativa, ferramentas locais permitidas são executadas em cadeia de até oito etapas, sem confirmação repetida. O aplicativo valida nome, argumentos e caminhos antes de executar. Abrir apps, ler, pesquisar, diagnosticar, criar e editar arquivos com backup podem ocorrer sem confirmação por etapa. Enviar itens à lixeira, apagar memórias, ações externas e ferramentas não incluídas na allowlist continuam em confirmação manual.

## Arquivos
- O acesso à pasta pessoal (`~/`) fica habilitado por padrão, conforme autorização persistente do usuário, e pode ser revogado no controle **Acesso à pasta pessoal**. Outros locais fora da pasta pessoal ainda precisam ser adicionados explicitamente.
- Fatos duradouros só são gravados quando o usuário pede explicitamente e aprova a ferramenta. O executor também bloqueia padrões óbvios de senhas, tokens, chaves privadas e códigos de autenticação; essa filtragem é uma barreira adicional, não um detector perfeito de todo segredo.
- O usuário pode consultar e remover fatos na tela Memórias. Limpar conversa remove somente o histórico de mensagens, não os fatos duradouros.
- As permissões podem ser revisadas e revogadas a qualquer momento pelo botão Gerenciar acessos; a revogação é persistida e aplicada ao executor em uso.
- Caminhos fora das pastas autorizadas são recusados após resolução de caminhos simbólicos.
- Leitura de texto: até 256 KiB.
- Criação/substituição: conteúdo até 100 KiB. Edição pontual: trecho de busca e substituição até 20 KiB.
- Substituição exige SHA-256 retornado por leitura anterior e gera backup local. Edição pontual exige que o trecho antigo apareça exatamente uma vez; se for ambíguo, a operação é recusada.
- Alterações coordenadas de até 8 arquivos exigem hash individual, trecho único em cada arquivo, pré-validação do conjunto e backup de todos antes da gravação. A interface mostra uma prévia antes/depois. Em falha durante a gravação, o executor tenta restaurar os arquivos já substituídos.
- Renomeação/movimentação nunca sobrescrevem destino.
- Exclusão é somente envio à lixeira por gio; não há exclusão permanente.

## Acesso visual ao desktop
A inspeção AT-SPI é opcional e começa desativada. O usuário precisa ativá-la no controle
**Acesso visual ao desktop** ou por voz (“Luma, ative acesso visual ao desktop”).
Quando autorizada, a Luma consulta somente nomes de janelas e controles, funções e estados
expostos pela árvore de acessibilidade. Não lê valores de campos de texto, senhas ou conteúdo
de páginas, e não envia cliques nem teclas. A permissão pode ser revogada pelo mesmo controle
ou por voz (“Luma, revogue acesso visual ao desktop”). Aplicativos podem expor árvores
incompletas ou nenhum elemento acessível.

O leitor usa os pacotes opcionais `at-spi2-core` e `python-atspi` no Arch/CachyOS.
A instalação desses pacotes não concede, por si só, permissão de controle do mouse/teclado.

A captura visual usa XDG ScreenCast/PipeWire e o controle de entrada usa XDG RemoteDesktop;
ambos exigem consentimento próprio do portal KDE. Cada clique, rolagem ou atalho continua
exigindo confirmação individual na TUI e é seguido por uma nova inspeção/captura de
verificação. A Luma não tenta contornar o portal nem usa fallback por coordenadas sem a
permissão correspondente.

A restauração entre sessões é opcional e começa desligada. O usuário precisa executar
`/controle-visual persist on`; a Luma só a solicita quando a interface RemoteDesktop é v2,
o pacote `xdg-desktop-portal-kde` é 6.6.6 ou superior e uma gravação/remoção de teste no
Secret Service funciona. A decisão final continua no diálogo do KDE. O token retornado,
de uso único, fica somente no KDE Wallet/Secret Service via `secret-tool`, nunca no
`settings.json`; depois de restaurar, a Luma substitui o token pelo novo recebido.

`/controle-visual persist off`, `/controle-visual off`, `/tela off` e a revogação por voz
desligam a autorização local e removem o token do cofre quando a opção persistente estava
ativa. A API XDG usada pela Luma não expõe uma operação para excluir diretamente o registro
interno de permissão persistente do portal; para removê-lo também, o usuário precisa usar
os controles de permissão/compartilhamento do KDE. A Luma não declara uma revogação total
desse registro somente por apagar seu token local.

## Aplicativos e comandos
Não há shell genérico nem shell=True. Aplicativos externos, jogos, Godot e terminais são iniciados em scopes irmãos do systemd, separados do cgroup de 4 GiB da IA; se a separação não for possível, a inicialização do aplicativo é recusada. A allowlist de diagnósticos contém Git status/log/diff, versões do Python e Godot e uname. Abrir aplicativos usa arquivos .desktop. Abrir projetos Godot exige project.godot numa pasta aprovada. Não há sudo, instalação de pacotes, alteração de permissões ou execução de scripts gerados pelo modelo.

## Voz e microfone
A voz inicia automaticamente por padrão e pode ser desligada na interface ou por voz. Quando ativa, Vosk processa áudio em memória local e espera exclusivamente a palavra de ativação Luma; variantes fonéticas aceitas são tratadas somente no início da frase, e o nome antigo “Suprema” não ativa mais a assistente. Não há gravação nem upload do áudio. Quando a autonomia estiver desligada, uma ação pendente aceita as frases específicas confirmar ação ou cancelar ação. A síntese inicial usa eSpeak NG e tem som mais sintético que uma voz neural.

## Rede e dados
O servidor local escuta em 127.0.0.1:12345. O histórico de mensagens e os fatos explícitos da Luma ficam em `~/.local/share/ia-suprema/memory.sqlite3`; o cérebro web usa o mesmo arquivo e adiciona tabelas próprias para tarefas, eventos e permissões. O arquivo é protegido com modo 0600 e a pasta de dados com 0700. O histórico bruto da conversa não é enviado aos agentes; tarefas recebem fatos e resumos selecionados. Sessões PTY independentes recebem contexto somente por cópia e colagem manual. Depois do download inicial do modelo, a inferência não exige internet.

## Limite de memória
O lançador exige cgroup v2 e systemd do usuário, aplicando MemoryHigh=3584M, MemoryMax=4G e MemorySwapMax=0 ao mesmo cgroup da interface e do subprocesso llama-server. Se não conseguir aplicar o limite, falha fechado. O valor é um limite configurado no kernel, não uma medição de consumo real no Acer. Se um pedido de memória ultrapassar o limite, o kernel pode encerrar o modelo ou a aplicação dentro do cgroup em vez de permitir que a IA ultrapasse 4 GiB.

## Limites da primeira versão
As ferramentas são validadas por allowlist; autonomia contínua executa um subconjunto local sem confirmação por etapa. Shell genérico, sudo, exclusão permanente, compras e envio externo não são concedidos. Ações que removem dados ou não pertencem à allowlist autônoma continuam protegidas.


## Anexos enviados pelo celular

A página HTTPS `/mobile` aceita um arquivo por mensagem. O servidor valida MIME, extensão, assinatura e tamanho antes de processar: até 16 MiB no total e 8 MiB para imagens. Imagens são encaminhadas ao modelo visual local; documentos TXT/Markdown/CSV/JSON, DOCX e PDFs são extraídos para texto (PDF até 25 páginas); áudio é convertido e transcrito com Whisper local até 120 segundos, desde que haja pelo menos 1 GiB livre no cgroup; vídeo é limitado a 90 segundos e gera apenas um quadro de amostra, não análise integral de movimento nem transcrição da trilha sonora. A extração de PDF exige poppler; áudio/vídeo exigem ffmpeg.

O arquivo original é processado em diretório temporário com modo 0700, arquivo modo 0600 e removido ao fim da requisição. O conteúdo extraído é identificado como dado de arquivo não confiável. O histórico pode guardar o texto extraído/transcrição, mas não mantém uma cópia persistente do arquivo binário. Use HTTPS e a senha do servidor; não exponha o serviço à internet pública.

Na ponte Android, a inspeção de acessibilidade omite nós editáveis e protegidos por senha, não percorre seus descendentes e não usa seus valores como alvos de clique por texto. A digitação remota rejeita campos de senha. A leitura de notificações omite itens `VISIBILITY_SECRET` e mascara códigos numéricos em contextos reconhecidos de OTP/PIN/senha/verificação. Essas heurísticas reduzem exposição acidental, mas não substituem as permissões concedidas pelo usuário nem garantem detectar todo segredo.

## Diagnóstico de controle desktop/Android

O diagnóstico de prontidão do Evolution é uma consulta de pré-requisitos, não uma sessão de controle. Ele verifica disponibilidade de componentes locais e heartbeat do companion, mas não abre o XDG RemoteDesktop/ScreenCast, não pede consentimento ao KDE, não lê a tela/árvore AT-SPI e não envia comandos ao Android. A sessão visual continua dependente de consentimento explícito e renovado; comandos Android continuam passando pelo token pareado, heartbeat e validações do companion. O resumo não divulga IDs ou nomes de dispositivos. Um estado "pronto para teste" nunca deve ser apresentado como prova de que uma ação física ocorreu.
