# Cérebro da Luma

O Cérebro é a infraestrutura de memória, pesquisa e execução da **Luma**. Não é uma segunda inteligência nem um roteador que conversa com o usuário por conta própria. A Luma continua sendo a agente principal: interpreta pedidos, planeja, escolhe ferramentas, acompanha trabalhadores auxiliares e formula todas as respostas finais.

## Arquitetura atual

- A interface web em `/luma` instancia a mesma classe `SupremaAgent` usada pelo aplicativo desktop.
- As duas interfaces usam `LocalModelRuntime` e se conectam ao servidor llama.cpp local em `127.0.0.1:12345`. Se o servidor já estiver saudável, a segunda interface se conecta a ele em vez de iniciar um segundo modelo. Um lock de inicialização serializa as duas interfaces, e o HUD mantém o modelo carregado enquanto a central web estiver ativa.
- Histórico recente e fatos são consultados no mesmo `memory.sqlite3`; as conversas feitas no desktop e na interface web alimentam o contexto das próximas respostas.
- Ambas as interfaces usam o mesmo `BrainService`: a Luma web chama-o diretamente, e a Luma desktop usa uma ponte HTTPS em `https://127.0.0.1:8443`, autenticada por token em `~/.config/ia-suprema/luma-internal-token` (arquivo modo 0600 e diretório modo 0700). A API interna aceita somente conexões loopback.
- O painel `/brain` é a área operacional: fatos, tarefas, eventos, aprovações, diffs e worktrees. Novas tarefas só podem ser iniciadas pela conversa da Luma; o console não envia tarefas diretamente aos agentes.
- As sessões PTY de CLIs continuam sendo terminais interativos independentes. Elas não recebem mensagens automaticamente; o botão de copiar contexto é uma ponte manual.

O runtime é carregado sob demanda quando a Luma recebe a primeira mensagem na interface web. O serviço web e os seus processos filhos ficam limitados a 4 GiB de RAM e sem swap pela unidade systemd instalada pelo script atualizado.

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
- Merge remoto não é automático nem exposto como ferramenta da Luma; a integração local continua manual.

Antes de usar GitHub, instale `github-cli` e autentique sua própria conta com `gh auth login`. A conta, as permissões e as regras do repositório continuam sendo as da pessoa autenticada.

### Agentes auxiliares e programação

A ferramenta `delegate_code_task` envia uma solicitação ou tarefa para o `BrainService`, que escolhe um CLI compatível (Codex App Server ou ACP: Goose, Copilot, Kiro e Antigravity) e cria uma branch/worktree própria. O envio exige autorização explícita na Luma.

Na interface desktop, a ponte autenticada acompanha a tarefa até o estado final, devolve a resposta, o erro, o diff e o resultado da verificação à própria conversa da Luma. Pedidos de permissão do CLI são encaminhados ao HUD e só recebem aprovação pontual depois de uma decisão explícita do usuário, por botão ou voz. Se não houver opção segura de autorização, a solicitação é recusada. A Luma então revisa o resultado e formula a resposta final; não é necessário abrir o terminal do agente.

As sessões PTY interativas continuam independentes e não recebem mensagens automaticamente: o fluxo de delegação acima é o caminho para enviar uma tarefa e receber seu resultado pela conversa da Luma.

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

## Memória e histórico

O banco principal é `~/.local/share/ia-suprema/memory.sqlite3`. Fatos salvos na Luma desktop e no painel são compartilhados pela tabela `facts`. O histórico recente é consultado entre as interfaces pela tabela `messages`. Registros internos de resultados de ferramentas são preservados para raciocínio e não aparecem como mensagens falsas no transcript do navegador.

O banco antigo `brain.sqlite3` é importado uma única vez e permanece preservado. Não coloque senhas, tokens, chaves privadas ou códigos de autenticação na memória.

## API da Luma

- `GET /luma`: interface de conversa principal.
- `GET /api/luma/status`: estado do modelo e workspace.
- `GET /api/luma/history`: histórico recente compartilhado.
- `POST /api/luma/chat`: enviar mensagem à Luma.
- `POST /api/luma/action`: aprovar uma vez ou recusar a ação pendente.
- `/brain`: console de memória, agentes auxiliares, tarefas e revisão.

As rotas de usuário exigem a sessão HTTPS autenticada do painel e permanecem restritas à máquina/rede local. A ponte desktop usa rotas separadas com token interno, aceita somente loopback e não depende do cookie do navegador:
- `GET /api/internal/luma/status`
- `POST /api/internal/luma/tasks`
- `GET /api/internal/luma/tasks/{id}`

O token fica em `~/.config/ia-suprema/luma-internal-token`, com diretório 0700 e arquivo 0600. Não copie nem compartilhe esse token.

## Limitações que ainda precisam ser validadas

- A pesquisa depende do acesso à internet e do formato de resultados do DuckDuckGo; o provedor pode limitar consultas.
- GitHub requer `gh` instalado, autenticado e autorizado para o repositório.
- O handshake ACP/Codex App Server, os pedidos de permissão e o fluxo ponta a ponta precisam ser exercitados no CachyOS com as versões instaladas.
- CI valida sintaxe e testes unitários, mas não prova a integração com o modelo, o hardware, o navegador ou as contas externas.
- O pacote `bubblewrap` é necessário para validar o próprio IA-Suprema; sem ele, a verificação falha de forma fechada e a tarefa não pode ser integrada nem publicada.
- Os testes automáticos padronizados estão configurados para o próprio IA-Suprema. Para outros repositórios, a Luma usa o resultado do agente e `git diff --check`, sem presumir um comando de teste universal.
- A Luma não faz merge remoto automático, não treina pesos e não se autoaltera em segundo plano.
