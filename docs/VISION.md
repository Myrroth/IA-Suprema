# Visão local

A IA Suprema usa o próprio Qwen3.5-2B com um projetor multimodal (`mmproj`) opcional do mesmo modelo. A análise acontece localmente no llama.cpp; a imagem não é enviada a um serviço externo e os bytes em base64 não são guardados no histórico SQLite.

## Ativar uma vez

Dentro do repositório, execute:

```bash
python scripts/download_vision_model.py
```

O instalador baixa aproximadamente 668 MB, retoma downloads interrompidos e valida o SHA-256 antes de aceitar o arquivo. Ele fica em:

`~/.local/share/ia-suprema/models/mmproj-Qwen3.5-2B-f16.gguf`

Feche e abra a IA Suprema depois do download. O servidor só carrega o projetor na inicialização.

## Usar

Clique em **Anexar imagem**, escolha um arquivo PNG, JPG/JPEG ou WEBP de até 8 MB e envie uma pergunta. Também é possível anexar a imagem e fazer a pergunta por voz enquanto o microfone está ativo.

Exemplos:
- "Descreva o que aparece nesta imagem."
- "Leia o texto deste print."
- "O que está diferente entre estes objetos?" (anexe uma imagem por vez).

Se o projetor ainda não existir, a interface informa o comando de instalação. A presença do arquivo ativa `--mmproj` e mantém o processamento visual em CPU. O modelo e o contexto continuam sujeitos ao limite de memória de 4 GiB; imagens grandes e perguntas longas podem demorar mais. A instalação do projetor é opcional para quem só usa texto e voz.


## Observar a tela do desktop no Wayland

A TUI oferece captura de tela autorizada por XDG Desktop Portal + PipeWire. A captura é pontual: a Luma pede um quadro apenas quando precisa responder sobre a tela ou verificar uma ação. Não há gravação contínua, FPS de vídeo, arquivo permanente nem envio automático a agentes auxiliares.

No CachyOS/Arch, instale os componentes do portal KDE e captura com:

    sudo pacman -S --needed xdg-desktop-portal xdg-desktop-portal-kde pipewire gstreamer gst-plugins-base gst-plugins-good gst-plugin-pipewire libsecret

O instalador CachyOS/Arch (`bash scripts/install_arch.sh`) já instala o portal KDE, PipeWire, GStreamer, `libsecret` e os extras Python `[voice,desktop]` no ambiente virtual da Luma. Para atualizar uma instalação existente, atualize o repositório e execute novamente:

    bash scripts/install_arch.sh

O ambiente virtual usado pelo comando `luma` fica em `~/.local/share/ia-suprema/venv`.

Feche e reabra a TUI após instalar dependências ou alterar os portais.

### Permissões no terminal

- /tela on: habilita a captura e solicita imediatamente autorização do KDE para compartilhar um monitor/janela. O primeiro quadro serve para testar o PipeWire.
- /tela status: mostra se a captura está habilitada.
- /tela off: encerra a sessão do portal, fecha o descritor PipeWire e desativa também o controle visual.
- /controle-visual on: solicita uma sessão RemoteDesktop com teclado e ponteiro. O KDE precisa conceder ambos.
- /controle-visual off: fecha a sessão ativa, desativa o controle da Luma e remove o token salvo se a persistência estava habilitada.
- /controle-visual status: mostra o estado do controle e se a persistência foi solicitada.
- /controle-visual persist on: opta explicitamente por solicitar restauração entre sessões. Exige RemoteDesktop v2, `xdg-desktop-portal-kde` 6.6.6+ e Secret Service funcional; o KDE ainda precisa conceder a opção de restaurar no diálogo.
- /controle-visual persist off: fecha a sessão ativa, remove o token local do KDE Wallet/Secret Service e volta à autorização por sessão.

O controle usa apenas cliques, clique duplo, botão direito, rolagem e uma lista fixa de teclas/atalhos seguros. Coordenadas precisam referir-se ao último quadro recebido. Cada ação precisa de confirmação individual na TUI; controle visual nunca entra na lista de ações autônomas. Depois de cada ação, a Luma captura um novo quadro e verifica o resultado antes de decidir o próximo passo.

### Privacidade e recursos

- As capturas são feitas sob demanda, redimensionadas mantendo a proporção para caber em 960×540 e processadas pelo modelo multimodal local.
- O JPEG temporário é removido após a conversão; os bytes em base64 só existem durante a inferência e não são gravados no SQLite.
- Capturas de tela nunca são incluídas em handoffs de agentes. A Luma deve compartilhar apenas texto mínimo necessário e sem credenciais.
- A sessão fica ativa até /tela off ou até o encerramento do processo luma; o portal pode mostrar seus próprios indicadores de compartilhamento. `/tela` e o controle visual sempre começam desligados após reiniciar a Luma.
- A preferência `desktop_visual_persistence_requested` guarda somente o opt-in do usuário; o token XDG nunca é salvo no `settings.json`. Ele é guardado no KDE Wallet/Secret Service por `secret-tool`, é de uso único e é rotacionado após cada restauração.
- A persistência só é solicitada com RemoteDesktop v2 e `xdg-desktop-portal-kde` 6.6.6 ou superior. Sem versão compatível, sem Secret Service desbloqueado ou sem token retornado pelo KDE, a sessão continua apenas até o encerramento do processo e a Luma declara isso.
- `/controle-visual persist off` e a revogação por voz fecham a sessão da Luma e removem a credencial local. O portal KDE pode manter a permissão persistente internamente; para revogar também esse registro, use os controles de permissões/compartilhamento do próprio KDE. A Luma não afirma remover uma permissão interna que o portal não expõe por API.
- Se o usuário negar o diálogo, o backend não tenta contornar o portal nem usa captura por coordenadas de ferramentas externas.
- Não há inferência contínua em 30 FPS. Isso preserva CPU e memória no notebook.

Se o portal não aparecer, confirme que xdg-desktop-portal e xdg-desktop-portal-kde estão ativos para a sessão KDE Wayland. Se a captura iniciar mas não produzir imagem, confira gst-launch-1.0 e o plugin pipewiresrc com gst-inspect-1.0 pipewiresrc. A ausência de qualquer dependência resulta em erro explícito, sem fallback oculto.
