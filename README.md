# Luma

**Uma assistente local, privada e autônoma sob seu controle.**

Projeto CPU-first para o Acer Aspire A515-57 (Intel Core i5-12450H, 8 GB RAM, CachyOS), com meta de no máximo **4 GiB para a IA inteira** — interface, motor e processos filhos.

> Estado honesto: esta é a fundação de software. O repositório pode ser testado por CI, mas ainda não há medições reais no Acer. Não prometemos velocidade, estabilidade ou consumo medido antes de executar no hardware-alvo.

## Primeira fase: Luma no terminal

A interface oficial da Luma é um agente interativo de terminal (TUI), com visual escuro e painel de conversa inspirado em agentes de programação.

- Inicie com `luma` depois de instalar o projeto.
- A Luma usa o modelo local llama.cpp, a memória SQLite e o mesmo catálogo de ferramentas do agente principal.
- Digite pedidos em português; use Shift+Enter para criar novas linhas e Enter para enviar.
- Cole texto com Ctrl+Shift+V no Konsole: a colagem mantém as quebras de linha. Use PgUp/PgDn para navegar no histórico e Ctrl+C para sair.
- Para anexar uma imagem copiada, pressione Ctrl+V dentro da Luma e depois Enter. O suporte usa wl-paste no Wayland ou xclip no X11; imagens PNG, JPEG e WebP de até 8 MiB são aceitas.
- Ações que exigem aprovação aparecem na própria interface: Y permite a etapa e N recusa.
- Pedidos de permissão de agentes auxiliares também retornam à interface da Luma.
- O acesso ao diretório pessoal segue a configuração persistente `full_home_access`; isso não equivale a executar qualquer comando como root. Não há shell irrestrito nem elevação silenciosa.
- O backend local de tarefas é infraestrutura privada, não uma segunda interface de chat.

A instalação não cria atalho gráfico nem inicia Tkinter. Esta fase entrega o ponto de entrada e a interface TUI; voz, HUD antigo e outras interfaces não são iniciados por `luma`.

## Instalação no CachyOS / Arch

```bash
git clone https://github.com/Myrroth/IA-Suprema.git
cd IA-Suprema
bash scripts/install_arch.sh
python scripts/download_model.py
luma
```

O instalador inclui wl-clipboard e xclip para permitir anexar imagens da área de transferência no Wayland e no X11. O modelo é executado localmente em CPU, com o limite de memória definido pelo runtime do projeto. O primeiro carregamento pode demorar.

## Os 1.500 ciclos

A meta é melhoria supervisionada e mensurável, não repetir o benchmark cegamente. O avaliador atual executa a matriz de casos e mede comportamento; ele não treina os pesos. O protocolo, os comandos e a distinção entre avaliação e fine-tuning estão em [docs/TRAINING.md](docs/TRAINING.md). A inferência final continuará limitada a 4 GiB.

O arquivo do modelo é distribuído separadamente e tem seus próprios termos de licença. Consulte a página do fornecedor antes de redistribuir os pesos.


## Backend local do Cérebro

O servidor HTTPS local é infraestrutura privada para o Cérebro: recebe tarefas da TUI, coordena CLIs com ACP/Codex, acompanha permissões e devolve diffs e verificações. Ele não é uma segunda interface de conversa. As páginas de chat e painel no navegador foram retiradas do fluxo de uso; a interface principal é somente o terminal com `luma`.

A TUI verifica o endpoint autenticado de loopback em `https://127.0.0.1:8443` antes de anunciar delegação. Se o serviço não estiver ativo, a conversa com o modelo local continua disponível e a Luma informa que a delegação está offline. Para ativar o backend no CachyOS/Arch, instale as dependências `uv`, `mkcert` e `nss`, configure os certificados com `bash scripts/setup_web_tls.sh` e instale/inicie `bash scripts/install_web_service.sh`.

O Cérebro cria worktrees e branches `ia-suprema/*`, executa as verificações independentes e só integra uma tarefa no workspace quando a Luma recebe autorização explícita na TUI. Publicação de branch e criação de PR são operações separadas, também sujeitas à aprovação. Worktree não é sandbox do sistema operacional; CLIs mantêm suas próprias permissões. Nada disso treina os pesos do modelo.
