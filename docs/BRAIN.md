# Cérebro compartilhado da IA-Suprema

O módulo `ia_suprema.web.brain` adiciona a primeira camada de orquestração real da central. Ele não substitui a Luma: compartilha com ela a mesma tabela de fatos duradouros, mas mantém separado o histórico bruto das conversas e os registros de execução das tarefas.

## O que está implementado

- Memória explícita em SQLite em `~/.local/share/ia-suprema/memory.sqlite3`. As pastas são criadas com permissão restrita e o arquivo recebe modo 0600.
- Fatos com chave/valor que podem ser criados e removidos pelo usuário na página Cérebro.
- Contexto compartilhado: os fatos salvos pela ferramenta `remember_fact` da Luma e pela página Cérebro ficam na mesma tabela e são injetados no prompt das novas tarefas; resumos recentes de tarefas concluídas também são incluídos. O histórico bruto das conversas da Luma não é compartilhado automaticamente.
- Roteamento automático: tenta consultar o modelo Ollama local para escolher entre os agentes com protocolo detectado. Se Ollama estiver desligado, indisponível ou retornar um ID inválido, usa a ordem fixa Goose, Codex, Copilot, Kiro e Antigravity.
- Conectores por stdio: ACP para Goose, GitHub Copilot CLI, Kiro CLI e Antigravity; Codex App Server para Codex.
- Tarefas persistentes, eventos, saída incremental, resultado final e diff de revisão.
- Uma tarefa simultânea por padrão para reduzir pressão de memória no Acer; a fila aceita até oito tarefas.
- Aprovação pontual de pedidos de permissão reconhecidos pelos protocolos. A decisão expira após dez minutos; não existe opção de autorização permanente.
- Cada tarefa usa um Git worktree e branch próprios. O diff é verificado com `git diff --check`.
- Integração manual: só é permitida após conclusão, diff-check aprovado, HEAD principal inalterado e workspace principal limpo. A integração cria um commit na branch da tarefa e faz merge sem fast-forward. Conflitos provocam abort do merge.
- Worktrees concluídos podem ser removidos pela interface; os resumos e eventos permanecem no banco.

## Como usar

1. Atualize a branch `feat/web-control-prototype` e reinicie o servidor web.
2. Entre na central e abra **Cérebro** no menu ou acesse `/brain`.
3. Salve fatos duradouros e úteis, sem inserir senhas, tokens ou segredos.
4. Escreva a tarefa e deixe o roteamento em Automático, ou escolha um agente compatível.
5. Revise o agente sugerido; envie somente tarefas que você quer delegar.
6. Enquanto o agente trabalha, acompanhe os eventos e responda a pedidos de permissão. Autorize apenas ações que entenda.
7. Quando terminar, leia o resultado e o diff completo antes de usar **Revisar e integrar**. A limpeza do worktree é separada.

## Limites importantes

- **Não é uma sandbox do sistema operacional.** Git worktree separa diretórios e branches, mas os processos continuam rodando como o seu usuário e herdam permissões do CLI. Mantenha o sandbox e os modos de aprovação nativos de cada ferramenta habilitados.
- O conector fala ACP ou Codex App Server. Devin, Aider, sessões PTY interativas genéricas e Ollama direto não são agentes delegáveis por este roteador nesta versão. Eles continuam no painel de terminais/modelos.
- Detectar o executável não significa que o login está concluído, que a conta tem acesso, que existe cota disponível ou que o produto está habilitado. Cada CLI continua sob os termos e limites do fornecedor.
- A comunicação de protocolo está coberta por testes unitários de memória, roteamento, permissões e recuperação; a compatibilidade de handshake precisa ser confirmada com cada CLI e versão no computador real.
- Os fatos duradouros da Luma e do Cérebro são compartilhados em tempo real pelo mesmo SQLite. O histórico bruto das conversas não é exportado automaticamente. Sessões PTY independentes recebem contexto somente quando o usuário usa **Copiar contexto para terminal** e cola o bloco após o login.
- Guardar fatos e resumos não altera pesos do modelo. Fine-tuning, ciclos de avaliação e autoaperfeiçoamento supervisionado continuam etapas futuras.
- O roteador Ollama usa o primeiro modelo listado por `ollama list`; mantenha um modelo local adequado instalado e o serviço Ollama ativo para roteamento sem API externa.
- A execução em worktree não garante isolamento de rede, processos ou sistema de arquivos. Evite prompts que peçam operações administrativas, acesso a segredos ou ações externas sensíveis.

## API autenticada

- `GET /api/brain/agents`: conectores ACP/App Server detectados.
- `GET|POST /api/brain/memory`: listar e salvar fatos.
- `DELETE /api/brain/memory/{key}`: remover um fato.
- `POST /api/brain/route`: pré-visualizar o agente escolhido.
- `GET|POST /api/brain/tasks`: listar tarefas ou delegar uma nova.
- `GET /api/brain/tasks/{id}`: estado, eventos, resultado, diff e permissões pendentes.
- `POST /api/brain/tasks/{id}/permissions/{permission_id}`: decidir uma opção pontual.
- `POST /api/brain/tasks/{id}/merge`: revisão final e merge manual.
- `DELETE /api/brain/tasks/{id}/worktree`: remover worktree/branch de tarefa concluída.

Todas as rotas exigem a sessão HTTPS autenticada do painel e permanecem restritas a conexões locais/privadas pela camada de servidor.

- `GET /api/brain/context`: obter o bloco compacto de contexto compartilhado para copiar em sessões PTY independentes.
