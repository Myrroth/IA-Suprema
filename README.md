# Luma

**Uma assistente local, privada e autônoma sob seu controle.**

Projeto CPU-first para o Acer Aspire A515-57 (Intel Core i5-12450H, 8 GB RAM, CachyOS), com meta de no máximo **4 GiB para a IA inteira** — interface, motor e processos filhos.

> Estado honesto: esta é a fundação de software. O repositório pode ser testado por CI, mas ainda não há medições reais no Acer. Não prometemos velocidade, estabilidade ou consumo medido antes de executar no hardware-alvo.

## Primeira fase: Luma no terminal

A interface oficial da Luma é um agente interativo de terminal (TUI), com visual escuro e painel de conversa inspirado em agentes de programação.

- Inicie com `luma` depois de instalar o projeto.
- A Luma usa o modelo local llama.cpp, a memória SQLite e o mesmo catálogo de ferramentas do agente principal.
- Digite pedidos em português, pressione Enter para enviar, use PgUp/PgDn para navegar e Ctrl+C para sair.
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

O modelo é executado localmente em CPU, com o limite de memória definido pelo runtime do projeto. O primeiro carregamento pode demorar.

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

O painel tem a Luma como inteligência central na rota **`/luma`**. A interface web usa a mesma classe `SupremaAgent`, o mesmo modelo local e o mesmo SQLite da Luma desktop, incluindo histórico recente compartilhado. Luma pode pesquisar na internet, consultar branches/arquivos/PRs do GitHub via GitHub CLI autenticado e delegar programação a agentes ACP/Codex. A página **Cérebro** (`/brain`) é o console operacional para memória, tarefas, eventos e revisão; não é uma segunda IA.

A Luma pode iniciar melhorias em worktrees e branches `ia-suprema/*`, acompanhar testes e apresentar diffs. Delegação, publicação de branch e criação de PR exigem aprovação; integração ao workspace e merge remoto não são automáticos. O modelo é reutilizado quando já está ativo no desktop e o serviço web impõe MemoryHigh=3584M, MemoryMax=4G e MemorySwapMax=0. Sessões PTY continuam independentes e recebem contexto manualmente. Worktree não é sandbox do sistema operacional e os CLIs conservam as permissões próprias. Nada disso treina os pesos do modelo. Leia [docs/WEB_SERVER.md](docs/WEB_SERVER.md), [docs/BRAIN.md](docs/BRAIN.md) e [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
