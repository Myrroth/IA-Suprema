# Luma

**Uma assistente local, privada e autônoma sob seu controle.**

Projeto CPU-first para o Acer Aspire A515-57 (Intel Core i5-12450H, 8 GB RAM, CachyOS), com meta de no máximo **4 GiB para a IA inteira** — interface, motor e processos filhos.

> Estado honesto: esta é a fundação de software. O repositório pode ser testado por CI, mas ainda não há medições reais no Acer. Não prometemos velocidade, estabilidade ou consumo medido antes de executar no hardware-alvo.

## Fundação incluída

- HUD flutuante Python/Tkinter, sem moldura de janela, com núcleo holográfico ciano, conversa integrada e campo de comando no próprio painel.
- Seleção persistente do microfone, detecção parcial da palavra de ativação durante a escuta normal e encerramento de fala tolerante a pausas.
- Inferência local por llama.cpp, somente em 127.0.0.1.
- Modelo inicial Qwen3.5 2B Q4_K_M (arquivo de 1,31 GB), validado por SHA-256.
- Contexto de 16.384 tokens por padrão (ajustável até 32.768), seis threads, uma requisição paralela, lote 256 e micro-lote 64.
- Limite cgroup: MemoryMax=4G e MemorySwapMax=0; o painel completo mostra RAM atual e pico acumulado quando aberto.
- Memória SQLite em dois níveis: histórico de conversa e fatos duradouros salvos quando você pedir explicitamente.
- Tela **Memórias** para consultar e esquecer fatos salvos; **Limpar conversa** não apaga essas memórias.
- Acesso persistente à pasta pessoal (~/), com controle visível para revogar esse acesso e pastas extras autorizadas separadamente.
- Diagnóstico somente leitura da RAM física, cache, swap e processos que mais consomem memória; análise do armazenamento; ferramentas controladas para buscar/ler arquivos por trecho, editar código por substituição exata com SHA-256 e backup, criar pastas/arquivos, mover, enviar à lixeira, abrir aplicativos, Konsole e projetos Godot.
- Comandos de diagnóstico em allowlist fixa; nenhum shell genérico.
- Autonomia contínua: encadeia até oito ferramentas locais permitidas sem confirmação repetida; a lixeira e outras ações fora da allowlist autônoma continuam protegidas.
- Voz offline: Vosk detecta somente **Luma** como palavra de ativação; Whisper base multilíngue transcreve comandos em português, recebe contexto de nomes do ambiente e expressões de horário, com correções contextuais para erros conhecidos; tiny-voca pt-BR gera fala neural. eSpeak NG permanece como alternativa.
- Inspeção visual inicial: leitura AT-SPI opcional, ativada pelo usuário, para obter nomes e estados de janelas/controles sem ler campos de texto e sem clicar ou digitar.
- Visão local opcional: anexos PNG/JPG/WEBP são analisados pelo Qwen3.5-2B com projetor multimodal local. Ative uma vez com `python scripts/download_vision_model.py` (aprox. 668 MB); as imagens não são guardadas no histórico.
- Calibração de voz reproduzível: grava 19 comandos no microfone selecionado, compara os perfis Whisper por WER/CER e avalia falsos alarmes da palavra de ativação.
- Testes unitários e GitHub Actions.
- HUD holográfico flutuante, sem janela principal, com núcleo circular animado, conversa e entrada de texto no próprio painel. A Luma fica residente em segundo plano sem mostrar interface; o detector Vosk local aguarda somente a palavra “Luma”. O HUD aparece quando chamada, pode ser arrastado e pode ser ocultado sem desligar a escuta. O modelo principal é carregado sob demanda e descarregado após dois minutos sem atividade.

## Instalação futura no CachyOS

1. Clone este repositório e entre na pasta.
2. Execute `bash scripts/install_arch.sh`. Além das dependências e dos três modelos de voz offline, ele instala o serviço `luma.service` do usuário e atualiza o atalho do KDE. O serviço não é iniciado automaticamente no login.
3. Baixe o modelo de linguagem com `python scripts/download_model.py`.
4. Se algum download de voz falhar, execute novamente `bash scripts/setup_voice.sh` depois de corrigir a conexão ou dependência indicada.
5. Execute `python scripts/diagnose.py` para um diagnóstico offline.
6. Abra Luma pelo menu de aplicativos. Ela inicia silenciosa em segundo plano; diga “Luma” para chamar o HUD e depois faça seu pedido. Você também pode digitar no campo inferior. Abrir Luma pelo menu novamente enquanto o serviço estiver ativo mostra o mesmo HUD. Use o botão × para ocultá-lo sem desligar a escuta. Para encerrar, diga “Luma, desligar” ou use o menu ⋯. A escuta local permanece ativa enquanto o serviço estiver ligado; o modelo de conversa é carregado apenas após a chamada e descarregado depois de dois minutos ocioso.
7. Para habilitar análise de imagens, execute opcionalmente `python scripts/download_vision_model.py` e reinicie a IA.
8. Para calibrar reconhecimento e fala com o seu microfone, execute `python scripts/voice_benchmark.py all`.

O lançador exige cgroup v2 e systemd do usuário. Se não conseguir impor 4 GiB, recusa-se a iniciar sem proteção. O detector de palavra de ativação continua usando microfone e memória em segundo plano; não é consumo zero. Jogos, Godot e outros aplicativos abertos pela IA usam scopes separados e não entram no limite de memória da IA. Consulte docs/SECURITY.md, docs/ARCHITECTURE.md e docs/VOICE.md.

## Os 1.500 ciclos

A meta é melhoria supervisionada e mensurável, não repetir o benchmark cegamente. O avaliador atual executa a matriz de casos e mede comportamento; ele não treina os pesos. O protocolo, os comandos e a distinção entre avaliação e fine-tuning estão em [docs/TRAINING.md](docs/TRAINING.md). A inferência final continuará limitada a 4 GiB.

O arquivo do modelo é distribuído separadamente e tem seus próprios termos de licença. Consulte a página do fornecedor antes de redistribuir os pesos.


## Protótipo de servidor web

A IA-Suprema agora inclui uma central HTTPS local para detectar, iniciar, acompanhar e encerrar CLIs de agentes no navegador. O protótipo conecta Codex, Devin CLI, Antigravity, GitHub Copilot CLI, Kiro CLI, Claude Code, Goose, Aider e modelos Ollama instalados, cada um em seu próprio pseudo-terminal.

Na raiz do repositório, no CachyOS/Arch:

~~~bash
sudo pacman -S --needed uv mkcert nss avahi nss-mdns
sudo systemctl enable --now avahi-daemon
uv sync --extra web
bash scripts/setup_web_tls.sh
bash scripts/run_web.sh
~~~

Na primeira execução, guarde a senha inicial mostrada no terminal. Abra o endereço HTTPS .local exibido pelo servidor. Para iniciar com o KDE depois de validar o funcionamento, execute **bash scripts/install_web_service.sh**.

O painel usa as CLIs e os logins oficiais; não armazena credenciais de fornecedores. Além dos terminais interativos, a página **Cérebro** oferece memória SQLite compartilhada entre tarefas delegadas, roteamento local via Ollama, conectores iniciais ACP/Codex App Server, fila, aprovações pontuais e worktrees com revisão manual de diff. As sessões PTY independentes e a memória desktop Luma ainda não compartilham contexto automaticamente. Limita por padrão duas sessões PTY e uma tarefa de orquestração simultânea. Consulte [docs/WEB_SERVER.md](docs/WEB_SERVER.md) e [docs/BRAIN.md](docs/BRAIN.md) para requisitos, segurança e limitações.


## Cérebro compartilhado e delegação

A branch de desenvolvimento do servidor web também adiciona a página **Cérebro** (`/brain`): memória explícita SQLite, roteamento com Ollama local, delegação por ACP/Codex App Server, histórico, pedidos de permissão pontuais e revisão Git em worktrees antes de integrar. O acesso é feito pelo menu da central web. Leia [docs/BRAIN.md](docs/BRAIN.md) antes de usar: worktrees não são sandbox do sistema operacional, os CLIs conservam suas permissões, e a compatibilidade dos protocolos deve ser testada no equipamento real. A memória de fatos usa agora o mesmo SQLite da Luma; a migração preserva o banco antigo do cérebro, o histórico bruto das conversas continua separado e sessões PTY recebem contexto por cópia manual. Não há fine-tuning automático.
