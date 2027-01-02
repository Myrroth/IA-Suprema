# Servidor Web da IA-Suprema — Luma central

O servidor web oferece uma segunda interface para a mesma Luma do aplicativo desktop. A página `/luma` é a conversa principal; `/brain` é o console de memória e tarefas auxiliares.

## O que este protótipo faz

- Painel responsivo em português, servido pelo próprio computador.
- HTTPS local com certificado criado por mkcert.
- Senha exclusiva do painel; o servidor persiste somente um hash PBKDF2 com salt.
- Descoberta automática das CLIs instaladas: Codex, Devin CLI, Antigravity, GitHub Copilot CLI, Kiro CLI, Claude Code, Goose, Aider e Ollama.
- Inicialização e encerramento de cada CLI em um pseudo-terminal (PTY), acessível pelo navegador via WebSocket.
- Entrada e saída do terminal em tempo real com xterm.js.
- Sessões no workspace local do repositório. No protótipo, caminhos fora da raiz autorizada são recusados.
- Modelos Ollama descobertos por ollama list; a sessão só inicia um modelo que já esteja instalado.
- Limite padrão de duas sessões simultâneas, ajustável entre uma e três.
- A autenticação dos provedores continua sendo feita pelas próprias CLIs; nenhuma senha ou chave de API de fornecedor é copiada para a configuração da Suprema.

## Luma central, pesquisa, GitHub e delegação

A interface móvel **Luma Chat** (`/mobile`) executa a classe `SupremaAgent` por meio da mesma instância web e compartilha o modelo local, o histórico recente e os fatos SQLite. A antiga rota `/luma` permanece desativada. O modelo é carregado quando a primeira mensagem chega. A segunda interface se conecta a um llama-server saudável já em execução, evitando uma cópia adicional do modelo.

A Luma pode pesquisar com DuckDuckGo, ler páginas públicas, consultar branches/arquivos/PRs do GitHub via `gh` e delegar programação a agentes ACP/Codex em worktrees. Pesquisa e consultas GitHub são somente leitura; delegar, publicar branches e criar PRs exigem aprovação. Merge no workspace principal permanece manual. Para GitHub, instale `github-cli` e execute `gh auth login`.

O console **Cérebro** (`/brain`) mantém fatos, tarefas, eventos e diffs. Sessões PTY interativas continuam separadas e só recebem contexto por cópia/colagem manual. Consulte [docs/BRAIN.md](BRAIN.md) para detalhes e limites.

Claude Code exige uma assinatura ou outro acesso que inclua o produto. Devin, Codex, Copilot, Antigravity e Kiro têm cotas e condições próprias. Instalar uma CLI não concede um plano pago nem remove limites do fornecedor.

## Requisitos no CachyOS / Arch Linux

- Python 3.11 ou superior.
- uv.
- mkcert e nss para criar e confiar no certificado local.
- avahi e nss-mdns para resolver NOME-DO-HOST.local.
- As CLIs dos agentes que você pretende usar.
- xterm.js é carregado pelo navegador a partir do jsDelivr; portanto, o terminal visual precisa de acesso à internet. O servidor e as sessões continuam locais.

Instale a base:

~~~bash
sudo pacman -S --needed uv mkcert nss avahi nss-mdns at-spi2-core python-atspi
sudo systemctl enable --now avahi-daemon
~~~

Ative a resolução mDNS no NSS, caso o instalador do CachyOS ainda não tenha feito isso. Em /etc/nsswitch.conf, a linha hosts: deve incluir mdns_minimal [NOTFOUND=return] antes de resolve/dns, conforme a documentação do pacote nss-mdns.

## Instalação e primeira execução

Na raiz do clone do repositório. O `run_web.sh` prepara automaticamente o ambiente Python com os extras de voz/desktop e as bibliotecas do sistema:

~~~bash
bash scripts/setup_web_tls.sh
bash scripts/run_web.sh
~~~

Na primeira execução o terminal imprimirá uma senha aleatória do painel. Guarde-a: a senha em texto puro não é salva nem exibida novamente.

Abra no próprio computador o endereço HTTPS informado pelo servidor. Para usar somente o chat no celular, abra `https://NOME-DO-HOST.local:8443/mobile` em um aparelho na mesma rede Wi-Fi privada e entre com a mesma senha. O chat móvel compartilha o histórico SQLite, não oferece voz nem aprovação de ações e não controla o Android. Consulte [docs/MOBILE_COMPANION.md](MOBILE_COMPANION.md) para os limites e instruções.

O script mostra o endereço exato do host. Aceite somente o certificado criado por você com mkcert; não ignore alertas de certificado em endereços que não sejam o host local esperado.

## Iniciar automaticamente com o KDE

Depois de concluir a primeira execução e validar o painel:

~~~bash
bash scripts/install_web_service.sh
~~~

O instalador prepara o mesmo ambiente Python usado pelo diagnóstico: cria/recria o `.venv` com acesso aos pacotes do sistema, instala os extras `web`, `desktop` e `voice`, e então cria/ativa um serviço systemd --user. Isso garante que `dbus-next` e Vosk estejam no ambiente do painel e que o pacote de sistema `python-atspi` seja visível. Para consultar:

~~~bash
systemctl --user status ia-suprema-web
journalctl --user -u ia-suprema-web -f
~~~

Para parar/desativar:

~~~bash
systemctl --user disable --now ia-suprema-web
~~~

## Acesso pela rede local

O servidor escuta em 0.0.0.0 para permitir acesso por outros aparelhos da mesma rede. A API rejeita clientes cujo IP não seja loopback, privado ou link-local e exige senha. Não crie encaminhamento de portas no roteador, não publique o serviço na internet e não desative o firewall. Para abrir em outro aparelho, use o IP privado do notebook e instale nele a autoridade raiz local do mkcert; não transfira a chave privada do certificado. mDNS em Android/iOS pode variar por rede e aparelho.

O protótipo não deve ser executado em Wi-Fi público ou rede que você não controla.

## Limites e permissões

- O backend só inicia executáveis presentes em uma lista fechada. Não existe endpoint de shell genérico.
- Cada processo é iniciado no diretório do repositório e herda as permissões de usuário da CLI.
- As próprias CLIs podem executar comandos ou modificar arquivos de acordo com suas configurações de sandbox/aprovação. Revise essas configurações no primeiro uso.
- O painel limita sessões simultâneas para proteger a RAM do Acer.
- A senha do painel fica em ~/.config/ia-suprema/web-auth.json; o certificado e a chave privada ficam em ~/.config/ia-suprema/tls/. Esses arquivos nunca devem ser commitados.
- Para redefinir a senha, pare o servidor e execute uv run --extra web ia-suprema-web --reset-password; será criada uma nova senha inicial e o servidor iniciará normalmente se os certificados estiverem presentes.

## Próximas validações

1. Testar no Acer a primeira inicialização da Luma web e a reutilização do llama-server desktop.
2. Confirmar `gh auth status` e consultar o repositório real da conta do usuário.
3. Exercitar pesquisa web, delegação ACP/Codex, permissões e recuperação de tarefas com CLIs autenticadas.
4. Medir memória real com desktop e serviço web ativos simultaneamente.
5. Adicionar avaliação independente das alterações delegadas antes de qualquer merge.


Consulte também [docs/BRAIN.md](BRAIN.md) para instalação, segurança, memória compartilhada e delegação.
