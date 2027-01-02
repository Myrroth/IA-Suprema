# Luma

**Uma assistente local, privada e autônoma sob seu controle.**

Projeto CPU-first para o Acer Aspire A515-57 (Intel Core i5-12450H, 8 GB RAM, CachyOS), com meta de no máximo **4 GiB para a IA inteira** — interface, motor e processos filhos.

> Estado honesto: esta é a fundação de software. O repositório pode ser testado por CI, mas ainda não há medições reais no Acer. Não prometemos velocidade, estabilidade ou consumo medido antes de executar no hardware-alvo.

## Primeira fase: Luma no terminal

A interface oficial da Luma é um agente interativo de terminal (TUI), com visual escuro e painel de conversa inspirado em agentes de programação.

- Inicie com `luma` depois de instalar o projeto.
- A Luma usa o modelo local llama.cpp, a memória SQLite e o mesmo catálogo de ferramentas do agente principal.
- Digite pedidos em português; use Shift+Enter para criar novas linhas, Enter para enviar e Esc ou Ctrl+C para sair. Pressione Esc ou Ctrl+C para sair.
- Cole texto com Ctrl+Shift+V no Konsole: a colagem mantém as quebras de linha. Use PgUp/PgDn ou a roda do mouse para navegar no histórico e Ctrl+C para sair.
- A Luma reserva até 2.200 tokens para respostas normais e até 4.096 tokens quando você pede explicitamente uma explicação longa ou detalhada.
- Para anexar uma imagem copiada, pressione Ctrl+V dentro da Luma e depois Enter. O suporte usa wl-paste no Wayland ou xclip no X11; imagens PNG, JPEG e WebP de até 8 MiB são aceitas.
- Ações que exigem aprovação aparecem na própria interface: Y permite a etapa e N recusa.
- Pedidos de permissão de agentes auxiliares também retornam à interface da Luma.
- O acesso ao diretório pessoal segue a configuração persistente `full_home_access`; isso não equivale a executar qualquer comando como root. Não há shell irrestrito nem elevação silenciosa.
- O backend local de tarefas é infraestrutura privada, não uma segunda interface de chat.

A instalação não cria atalho gráfico nem inicia Tkinter. Quando `voice_autostart` está ativo, o microfone e a fala local iniciam dentro da própria TUI; não há janela, HUD nem serviço gráfico separado. A voz pode ser desligada com `/voz off` e reativada com `/voz on`.



### Companion Android

O companion Android nativo é opcional. Ele compartilha o chat e o histórico visível com a Luma e pode executar um conjunto fechado de ações de interface depois do pareamento. A instalação, a confiança no certificado HTTPS e as permissões de Acessibilidade/Notificações precisam ser configuradas no próprio aparelho. O chat sincroniza a transcrição em tempo real entre celular e TUI. Se uma solicitação móvel gerar uma ação, a prévia aparece no terminal e só pode ser aprovada/recusada lá, por uma ponte autenticada em loopback; o celular nunca recebe a interface de aprovação. As permissões do Android continuam sob controle do sistema e do usuário.

O companion não oferece shell arbitrário, acesso irrestrito a SMS/contatos, captura oculta, desbloqueio de tela nem bypass de permissões. A implementação de controle precisa ser validada fisicamente no aparelho antes de ser considerada operacional.

### Memória, histórico e comandos da TUI

A conversa visível é persistida no SQLite e compartilhada entre a TUI e o companion conectado ao mesmo serviço. A tela de chat mostra somente mensagens do usuário e respostas finais da Luma; resultados internos de ferramentas permanecem no contexto operacional.

- `/clear`: arquiva a conversa atual e limpa o contexto ativo. Não apaga o arquivo de conversas nem os fatos duradouros.
- `/resume`: resume o contexto ativo com o modelo local, arquiva a transcrição e mantém um resumo compacto para continuar sem carregar todo o histórico.
- `/conversas`: lista conversas arquivadas e seus IDs.
- `/conversas ID`: abre uma transcrição arquivada.
- `/resume ID`: restaura uma conversa arquivada como conversa ativa.
- `/metricas`: mostra quantidade de chamadas, taxa de sucesso e latência média/p95/máxima das ferramentas e chamadas do modelo.
- `/voz on|off`: ativa ou desativa microfone, palavra de ativação e fala local dentro da TUI.
- `/desktop on|off`: habilita ou revoga a leitura/controle acessível AT-SPI.
- `/desktop-text-auto on|off`: concede ou revoga autorização persistente para preencher campos não sensíveis; ativar botões/links continua exigindo aprovação.
- `/tela on|off|status`: abre/fecha a captura pontual do desktop pelo portal KDE; o consentimento é solicitado pelo sistema e não persiste entre reinicializações.
- `/controle-visual on|off|status`: solicita teclado e ponteiro pelo RemoteDesktop Portal; cada ação visual exige aprovação Y.
- `/agentes-auto on|off`: concede ou revoga autorização persistente para iniciar delegações e revisões independentes.
- `/ajuda`: mostra os comandos disponíveis.

Os comandos são locais à TUI e não são enviados ao modelo. O histórico é preservado até que o usuário o remova explicitamente do banco.

### Controle acessível do notebook

Quando `desktop_access_enabled` estiver habilitado, a Luma pode mapear a árvore AT-SPI e, após aprovação explícita de cada ação, ativar um botão/menu/link identificado por nome exato ou preencher um campo de texto não sensível. Ela não lê o valor do campo, recusa controles de senha e cancela nomes ambíguos. Isso funciona somente em aplicativos que exportam controles AT-SPI.

Para habilitar os controles acessíveis por nome, instale `sudo pacman -S --needed at-spi2-core python-atspi` e use `/desktop on`. A autorização persistente de texto começa desativada.

A visão por pixels usa XDG ScreenCast + PipeWire. Use `/tela on` e aceite o diálogo do KDE; a Luma captura um quadro até 960×540 somente quando precisa observar ou verificar uma ação. O processamento é multimodal local, sem gravar a imagem no SQLite nem enviá-la aos agentes. `/tela off` fecha a sessão.

O controle visual usa RemoteDesktop Portal. Ative `/controle-visual on` e aceite teclado e ponteiro no diálogo do KDE. A versão inicial limita a entrada visual a cliques, rolagem e uma lista fechada de teclas/atalhos; cada operação exige confirmação Y e é seguida por nova captura. Para campos acessíveis, o preenchimento por nome continua sujeito às permissões AT-SPI. Captura e controle voltam desligados quando a Luma reinicia. Wayland continua respeitando as permissões dos portais.

Detalhes técnicos, dependências e solução de problemas: [docs/VISION.md](docs/VISION.md).

## Instalação no CachyOS / Arch

```bash
git clone https://github.com/Myrroth/IA-Suprema.git
cd IA-Suprema
bash scripts/install_arch.sh
python scripts/download_model.py
luma
```

O instalador inclui wl-clipboard e xclip para permitir anexar imagens da área de transferência no Wayland e no X11. Também instala PortAudio/PyAudio do repositório Arch e o extra Python `[voice]` (Vosk, NumPy e ONNX Runtime). O ambiente virtual é criado com acesso aos módulos nativos do sistema para que a extensão binária PyAudio instalada pelo pacman fique visível dentro da Luma. O modelo é executado localmente em CPU, com o limite de memória definido pelo runtime do projeto. O primeiro carregamento pode demorar.

Para corrigir uma instalação antiga, atualize o repositório e execute novamente `bash scripts/install_arch.sh`. Isso instala a dependência nativa e atualiza o ambiente virtual já existente. Para conferir o resultado sem iniciar a TUI:

```bash
~/.local/share/ia-suprema/venv/bin/python -c "import pyaudio, vosk, numpy, onnxruntime; print('Áudio pronto:', pyaudio.__file__); print('Vosk:', vosk.__file__); print('NumPy:', numpy.__version__); print('ONNX Runtime:', onnxruntime.__version__)"
```

O PyAudio é fornecido pelo pacote oficial `python-pyaudio` do Arch e depende do PortAudio; não instale a cópia do sistema isoladamente esperando que um ambiente virtual sem acesso aos pacotes do sistema a enxergue.

Mensagens nativas de sondagem do ALSA/JACK/PortAudio são retiradas da tela para não corromper a TUI. Os diagnósticos permanecem em `~/.local/state/ia-suprema/audio-backend.log` (ou `$XDG_STATE_HOME/ia-suprema/audio-backend.log`), com tamanho limitado; falhas reais de abertura/captura continuam sendo reportadas pela Luma.

## Luma Evolution Engine

O painel local de evolução fica em `https://127.0.0.1:8443/evolution`. Ele mantém o currículo de 1.500 ciclos, experimentos, métricas, baselines e aprendizados no SQLite compartilhado. Os dados começam vazios: nenhuma geração, pontuação ou avaliação é inventada. A primeira entrega registra e compara experimentos; não executa agentes, aplica patches, faz merge ou treina pesos automaticamente. Veja [docs/EVOLUTION_ENGINE.md](docs/EVOLUTION_ENGINE.md) para o fluxo e os gates de aprovação.

## Os 1.500 ciclos

A meta é melhoria supervisionada e mensurável, não repetir o benchmark cegamente. O avaliador atual executa a matriz de casos e mede comportamento; ele não treina os pesos. O protocolo, os comandos e a distinção entre avaliação e fine-tuning estão em [docs/TRAINING.md](docs/TRAINING.md). A inferência final continuará limitada a 4 GiB.

O arquivo do modelo é distribuído separadamente e tem seus próprios termos de licença. Consulte a página do fornecedor antes de redistribuir os pesos.


## Backend local do Cérebro

O servidor HTTPS local é infraestrutura privada para o Cérebro: recebe tarefas da TUI, coordena CLIs com ACP/Codex, acompanha permissões e devolve diffs e verificações. Ele não é uma segunda interface de conversa. As páginas de chat e painel no navegador foram retiradas do fluxo de uso; a interface principal é somente o terminal com `luma`.

A TUI verifica o endpoint autenticado de loopback em `https://127.0.0.1:8443` antes de anunciar delegação. Se o serviço não estiver ativo, a conversa com o modelo local continua disponível e a Luma informa que a delegação está offline. Para ativar o backend no CachyOS/Arch, instale as dependências `uv`, `mkcert` e `nss`, configure os certificados com `bash scripts/setup_web_tls.sh` e instale/inicie `bash scripts/install_web_service.sh`.

O Cérebro cria worktrees e branches `ia-suprema/*`, executa as verificações independentes e só integra uma tarefa no workspace quando a Luma recebe autorização explícita na TUI. Publicação de branch e criação de PR são operações separadas, também sujeitas à aprovação. Worktree não é sandbox do sistema operacional; CLIs mantêm suas próprias permissões. Nada disso treina os pesos do modelo.

### Delegação e troca de contexto

A Luma pode encaminhar tarefas aos conectores detectados: Codex App Server, Goose ACP, GitHub Copilot ACP, Kiro ACP e Antigravity ACP. Claude Code, Devin e Aider podem aparecer como CLIs instaladas, mas não possuem adaptador de delegação neste fluxo. Uma CLI instalada não significa que esteja autenticada; o login e o handshake só são confirmados quando a tarefa começa.

Peça, por exemplo, `Consulte o Codex para revisar esta implementação` ou `Peça ao Goose para investigar este erro`. A Luma inclui no pedido o objetivo, até oito mensagens recentes da sessão atual e a identidade Git do projeto (repositório, branch e commit). Padrões comuns de credenciais são mascarados. O pacote completo aparece na prévia; pressione `Y` para enviar ou `N` para cancelar, mesmo quando o modo autônomo está ativo.

O resultado, a branch, a verificação e um trecho do diff retornam à memória da conversa. Para tarefas não triviais de programação, arquitetura ou depuração, a política do agente exige um segundo agente diferente para revisão independente, quando houver outro conector delegável. Tarefas independentes usam worktrees e branches separados. `/agentes-auto on` autoriza persistentemente o início dessas delegações; permissões solicitadas pelos agentes, integração no workspace, publicação e merge continuam exigindo aprovação separada. O contexto transferido é limitado e não inclui automaticamente todo o histórico ou memórias persistentes.
