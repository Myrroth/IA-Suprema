# Roteiro de desenvolvimento

**Critério de status:** `[x]` significa implementação no repositório com testes automatizados quando aplicáveis; não significa validação física no Acer/Android. Os itens `[ ]` mantêm explícitos os testes reais, dependências ou recursos ainda pendentes.

## Marco 0 — Fundação no repositório
- [x] Identidade visual, documentação e estrutura do projeto.
- [x] Aplicativo desktop com interface de chat.
- [x] Inferência local por CPU via llama.cpp.
- [x] Histórico SQLite e memória duradoura separada, opt-in, com tela para consultar/remover e limite de contexto.
- [x] Aprovação de pastas e ferramentas de sistema controladas.
- [x] Aprovação por ação e cadeia limitada a quatro etapas.
- [x] Limite cgroup de 4 GiB para a IA.
- [x] Suíte unitária e GitHub Actions.
- [x] Suíte de avaliação de seleção de ferramentas.
- [x] Diagnóstico offline de pré-instalação e solução de problemas.

## Marco 1 — Integração de software (ainda sem hardware real)
- [x] Reconhecimento offline pt-BR com Vosk e wake word.
- [x] Síntese offline neural tiny-voca pt-BR com fallback eSpeak NG.
- [x] Microfone mãos-livres ativado por padrão em instalações novas, indicador de escuta e desligamento pela interface/voz.
- [x] Confirmação falada de ações por frase explícita.
- [x] Leitura por intervalo, busca de texto, criação de pasta/arquivo.
- [x] Edição pontual com SHA-256, backup e recusa de correspondência ambígua.
- [x] Abrir aplicativos, Konsole e projetos Godot em scopes separados.
- [ ] Validar todos os argumentos, versões e chat template no Arch/CachyOS.
- [ ] Testar fluxos reais do desktop e dispositivo de áudio.

- [x] Conversação por voz com janela automática de continuação de até 25 segundos após resposta, encerramento por voz e cancelamento durante ações/permissões pendentes.

## Marco 2 — Validação no Acer
- [ ] Confirmar o modelo e o servidor compilados pelo pacote do CachyOS.
- [ ] Medir pico de RAM do grupo da IA com voz desligada e ligada.
- [ ] Confirmar que nenhum cenário ultrapassa MemoryMax=4G.
- [ ] Medir inicialização e tokens por segundo no i5-12450H.
- [ ] Ajustar contexto, threads e cache sem aumentar o teto de 4 GiB.
- [ ] Verificar latência e precisão de reconhecimento com o microfone real.
- [ ] Avaliar uma voz neural Piper pt-BR se houver folga de RAM.

## Marco 3 — Agente de programação avançado
- [x] Revisar prévia unified-diff antes/depois e aprovar alterações coordenadas de até 8 arquivos, com hashes individuais e backups.
- [ ] Importar e aplicar patches unified-diff externos.
- [ ] Executar testes de projetos dentro de sandbox temporário.
- [ ] Integrar operações Git mais amplas sem shell genérico.
- [ ] Criar recuperação e desfazer assistido de alterações.
- [ ] Ampliar a matriz de testes de prompt injection e caminhos simbólicos.

## Marco 4 — 1.500 ciclos mensuráveis
Os ciclos serão melhoria supervisionada e avaliada, não 1.500 repetições cegas do mesmo treino. Cada ciclo deverá:
1. Rodar um conjunto de avaliação fixo e registrar a pontuação-base.
2. Identificar falhas e criar um exemplo de regressão.
3. Propor uma mudança rastreável (dados, prompt, ferramenta ou pesos).
4. Rodar testes unitários e de segurança.
5. Comparar qualidade, latência, memória e regressões.
6. Manter ou reverter a mudança com base em critérios definidos.

Treinamento LoRA depende de dados licenciados, validação separada e infraestrutura adequada. A inferência final permanece limitada a 4 GiB; o treinamento pode acontecer em ambiente de maior capacidade sem mudar esse limite.

O protocolo dos ciclos e a separação entre benchmark e fine-tuning estão descritos em [docs/TRAINING.md](TRAINING.md).

## Marco 5 — Luma em segundo plano e orbe
- [x] Criar um orbe circular compacto, arrastável e com indicador pulsante.
- [x] Ocultar painel e orbe enquanto aguarda a palavra de ativação.
- [x] Manter somente o detector Vosk e a captura local de áudio no estado ocioso.
- [x] Carregar o modelo GGUF somente após a chamada e descarregá-lo após dois minutos sem atividade.
- [x] Instalar e controlar a instância única por serviço systemd do usuário, com limite de 4 GiB.
- [x] Reabrir o painel pelo orbe ou pelo segundo acionamento do atalho do KDE.
- [ ] Validar forma circular, transparência, sobreposição, consumo ocioso e foco na sessão real do KDE/Wayland.

## Marco 6 — Controle visual do desktop
- [x] Capturar tela sob demanda pelo XDG ScreenCast/PipeWire e interpretar localmente com o projetor multimodal.
- [x] Implementar inspeção AT-SPI somente-leitura, opcional e desativada por padrão; lê nomes, funções e estados, omitindo valores de campos de texto e senha.
- [ ] Testar e calibrar a árvore AT-SPI em Brave, Dolphin, configurações do KDE, editor e Godot; aplicativos podem não expor todos os elementos.
- [x] Implementar sessão XDG RemoteDesktop para clique, clique duplo, botão direito, rolagem e atalhos permitidos no KDE Plasma/Wayland (arrastar/soltar ainda não suportado).
- [x] Revogar a sessão ativa de teclado/ponteiro por comando direto de voz (“Luma, pare”, “revogue o controle da tela”, “desative o controle visual”), sem passar pelo modelo; falha ao fechar a sessão força o encerramento do cliente do portal.
- [x] Oferecer opt-in explícito `/controle-visual persist on|off`; negociar RemoteDesktop v2 com `persist_mode=2`, exigir xdg-desktop-portal-kde 6.6.6+ e testar Secret Service antes do diálogo; guardar e rotacionar restore tokens de uso único somente no KDE Wallet/Secret Service, nunca em settings.json; falhas, concessão parcial de dispositivos e revogação por voz desabilitam a restauração local.
- [x] Após cada ação visual, capturar um novo quadro e pedir ao modelo que verifique o resultado; interromper se a captura de verificação falhar.
- [x] Após ações AT-SPI, exigir snapshot completo anterior e comparar metadados seguros posteriores; se não houver mudança observável ou a inspeção falhar, não afirmar sucesso.
- [ ] Validar no Acer/CachyOS o diálogo real do KDE, restauração após reiniciar Luma e remoção do token/permissão pelo painel do portal; o backend de integração não pode apagar diretamente o registro interno de permissão mantido pelo KDE.
- [ ] Testar Brave, Dolphin, configurações do KDE, editor de texto e Godot.
- [ ] Manter proteção adicional para exclusão permanente, compras, envio de mensagens, alterações administrativas e ações externas.

## Marco 7 — Pesquisa interna com fontes confiáveis
- [x] Implementar pesquisa web local, com ferramentas genéricas e ferramentas factuais separadas para busca/leitura de páginas sem abrir painéis ou links na conversa.
- [x] Usar lista configurável de domínios confiáveis em settings.json, com defaults para documentação oficial, órgãos públicos, universidades, organismos internacionais e veículos/editoriais identificados.
- [x] Validar o domínio inicial e cada redirecionamento; extrair autor e datas publicadas pela página, e instruir a Luma a distinguir publicação de acontecimento e declarar metadados ausentes.
- [x] Guardar em SQLite privado título, domínio, autoria, datas de publicação/atualização, trecho extraído, consulta de origem, estado e SHA-256; limitar a retenção a 500 registros.
- [x] Mostrar por padrão uma síntese própria, sem URLs; declarar explicitamente quando a allowlist não sustentar a resposta e nunca promover busca genérica a fonte confiável.
- [x] Permitir que o usuário peça a listagem das fontes registradas e abra uma fonte no Brave por ID, somente após pedido explícito e revalidação da allowlist atual.


A pesquisa registra fontes descobertas e consultadas no banco SQLite privado compartilhado, com IDs estáveis, metadados fornecidos pela página, trechos limitados e hash do texto extraído. A listagem só é invocada quando solicitada; a abertura no Brave usa um ID registrado, exige aprovação e valida novamente o domínio contra a allowlist vigente. A retenção é limitada a 500 fontes.

## Marco 8 — Painel web e sessões de agentes (protótipo 0.1)

- [x] Criar servidor FastAPI com HTTPS local e autenticação própria.
- [x] Criar painel responsivo com status, agentes disponíveis, sessões e terminal no navegador.
- [x] Detectar CLIs instaladas sem afirmar que uma conta está autenticada quando isso não foi verificado.
- [x] Expor capacidades, limitações, protocolos disponíveis e classe de custo por agente no catálogo, sem inferir autenticação ou preço exato.
- [x] Iniciar/encerrar CLIs em sessões PTY com transporte WebSocket.
- [x] Restringir executáveis a uma lista conhecida e o workspace ao repositório autorizado.
- [x] Limitar sessões simultâneas para proteger a RAM do notebook.
- [x] Documentar TLS, mDNS, serviço systemd do usuário e limites de integração.
- [ ] Validar o servidor, TUI, certificados e terminais no Acer/CachyOS real.
- [x] Implementar o cliente de protocolo ACP para Goose, Antigravity, Copilot e Kiro, com saída incremental e pedidos de permissão pontuais.
- [x] Implementar cliente inicial Codex App Server para threads, turnos e eventos.
- [x] Criar memória SQLite explícita compartilhada entre tarefas delegadas e contexto de tarefas anteriores.
- [x] Criar roteador local via Ollama com fallback previsível e catálogo de conectores compatíveis.
- [x] Criar fila persistente, eventos, recuperação de tarefas interrompidas e limite de uma execução simultânea por padrão.
- [x] Adicionar worktrees por tarefa, diff-check, revisão visual e integração manual sujeita à validação do HEAD/workspace.
- [ ] Validar o handshake, autenticação e pedidos de permissão em cada CLI na máquina Acer real.
- [ ] Integrar com consentimento a memória desktop já usada pela Luma.
- [ ] Adicionar revisão independente por testes específicos de cada projeto, cancelamento e retomada manual.
- [ ] Criar colaboração encadeada de vários agentes, sem executar múltiplas tarefas pesadas em paralelo no Acer.


## Marco 9 — Cérebro compartilhado e coordenação web

O primeiro núcleo está implementado na branch do protótipo web: memória explícita SQLite, roteamento de agentes via Ollama/fallback, delegação por ACP/Codex App Server, aprovação pontual, worktrees e merge manual. O marco só deve ser considerado validado após testes de integração no CachyOS com os CLIs e logins disponíveis. O worktree não é uma sandbox do sistema operacional; cada CLI continua com seus próprios limites e permissões.


## Marco 10 — Central de missões (primeira entrega)

- [x] Persistir objetivos, plano de etapas, dependências, estados, eventos e IDs das tarefas no SQLite compartilhado.
- [x] Validar dependências sem ciclos/referências futuras e limitar planos a oito etapas.
- [x] Executar pesquisa com dois agentes distintos e implementação com revisão independente.
- [x] Registrar resultados etapa a etapa e pausar a missão quando houver falha ou aprovação incompleta.
- [x] Recuperar missões interrompidas como pausadas e permitir retomada sem repetir etapas concluídas.
- [x] Expor consulta autenticada de missões para terminal e interface móvel.
- [x] Permitir que o celular solicite retomada de missão; a TUI confirma Y/N e mantém aprovações dos agentes no notebook.
- [x] Permitir que o celular envie novo objetivo; o modelo local gera 2–8 etapas, a TUI apresenta o plano e só cria/executa após Y, com associação atômica do pedido à missão.
- [x] Exibir resultados/erros/IDs de implementação e revisão no painel móvel, consultar relatórios autenticados e baixar os diffs registrados sem expor caminhos de worktree.
- [ ] Executar missão real no Acer/CachyOS com Codex/Goose e revisar o fluxo de permissões no terminal.
- [ ] Validar retomada após interromper o serviço durante uma tarefa real.
- [x] Permitir compartilhamento explícito e limitado de artefatos verificados entre etapas selecionadas, preservando worktrees isolados e validando hash/tamanho.
- [ ] Medir RAM/CPU de uma missão completa no Acer.

A missão concluída registra execução e revisão das etapas. Ela não faz merge das branches dos agentes automaticamente; cada integração continua sendo uma ação separada e protegida.


## Marco 11 — Anexos multimídia pelo navegador móvel

- [x] Enviar fotos do navegador do celular para a visão local.
- [x] Extrair TXT, Markdown, CSV, JSON, DOCX e PDF no notebook sem reter o arquivo original.
- [x] Transcrever áudio com Whisper local, limite de 120 segundos e proteção por memória livre.
- [x] Receber vídeo e encaminhar um quadro de amostra ao modelo visual, declarando que não equivale a compreensão temporal.
- [x] Validar assinatura, MIME, extensão, nome e limite de 16 MiB (8 MiB para imagens), usando diretórios temporários restritos.
- [ ] Validar upload real pelo navegador Android, conexões TLS locais e limites no Acer.
- [x] Adicionar seletor SAF e envio direto no APK nativo, com limites locais de tamanho e endpoint HTTPS autenticado.
- [ ] Validar envio real de imagem/documento/áudio/vídeo no SM-A075M e medir memória durante uploads.
- [x] O companion omite valores atuais de campos editáveis/senhas, não seleciona campos editáveis pelo seu texto e filtra notificações secretas/códigos de autenticação reconhecidos; testes unitários cobrem a política.
- [ ] Validar fisicamente a leitura e as permissões no SM-A075M; a filtragem heurística não é garantia de detecção de todo segredo.
- [x] Implementar análise limitada a quatro quadros temporais por montagem e transcrição opcional da trilha de áudio com Whisper local, cancelando a transcrição quando faltar 1 GiB livre; o vídeo completo não é enviado como sequência nem interpretado como movimento contínuo.


## Marco 12 — Memória estruturada de longo prazo

- [x] Categorias persistentes de projetos, decisões, preferências, tarefas e aprendizados.
- [x] Chave lógica por categoria/título/projeto para evitar duplicações.
- [x] Histórico de revisões e atualização sem perder a versão anterior.
- [x] Busca por texto, categoria e projeto; exclusão precisa.
- [x] Contexto resumido recuperado automaticamente no terminal e para agentes delegados, com limite de caracteres.
- [x] Bloqueio adicional de padrões conhecidos de credenciais e gravação/exclusão somente mediante pedido explícito e gate da ferramenta.
- [x] Expor fatos simples e memória organizada no companion móvel: criar/atualizar, buscar, revisar e excluir com histórico removido na mesma transação.
- [ ] Validar a recuperação de memória em sessões reais no Acer e medir impacto no prompt/latência.


## Marco 13 — Laboratório de evolução comparável

- [x] Registrar versão Git, ambiente, endpoint, rótulo, horário e contagem de ferramentas.
- [x] Medir latência por caso, precisão, p50 e p95 (base já existente).
- [x] Amostrar RSS de processos de inferência conhecidos, CPU/RAM de cgroup v2 e recursos do avaliador quando disponíveis.
- [x] Comparar relatório candidato com baseline e calcular deltas.
- [x] Sinalizar regressão e candidato a rollback sem alterar automaticamente modelo ou código.
- [ ] Executar benchmarks repetidos no Acer com condições controladas e verificar que o modelo fica dentro da meta de RAM.
- [ ] Automatizar testes A/B multi-modelo e comparar qualidade de voz/visão além das 42 tarefas textuais atuais.


## Marco 14 — Luma Evolution Engine
- [x] Criar ledger SQLite persistente para ciclos, eventos, aprendizados e baselines.
- [x] Definir currículo equilibrado de 1.500 ciclos em dez áreas.
- [x] Criar painel local autenticado para visão geral, experimentos, conhecimento, EvoGraph, mutações, métricas e modelos.
- [x] Registrar ciclos e evidências com validação numérica e gate conservador de regressões.
- [x] Bloquear scores artificiais: métricas vazias e campos não medidos permanecem desconhecidos.
- [x] Registrar automaticamente conclusões dos ciclos na base de conhecimento do laboratório.
- [x] Conectar o runner Evolution ao avaliador confiável por suíte, em workspace descartável, com processo único, medição do cgroup e evidência de segurança obrigatória.
- [x] Conectar pesquisa, implementação isolada e revisão independente ao ciclo multiagente, com gates de diff, suíte, perfil de competência e autorização humana.
- [x] Selecionar casos-alvo automaticamente a partir de falhas repetidas e latência observada, alternando o foco entre tentativas sem depender de IDs inventados pelo modelo.
- [x] Exigir ganho funcional ou ganho material de recurso (mínimo 5%) com qualidade medida mínima de 70% para aprovar otimizações somente de recurso.
- [ ] Adicionar histórico de custo somente quando houver dados reais de provedores/uso.
- [ ] Executar ciclos no Acer e validar a UI/SQLite no serviço CachyOS real.
- [ ] Preparar LoRA somente após dataset revisado, treinamento externo, métricas separadas e export validado.

**Limite desta entrega:** o Evolution Engine executa o avaliador local e pode coordenar pesquisa somente leitura, implementação isolada e revisão independente quando houver conectores elegíveis, orçamento de memória confirmado e autorização. Uma candidata aprovada no ledger não é integrada automaticamente ao repositório, não faz merge e não modifica os pesos do modelo.
