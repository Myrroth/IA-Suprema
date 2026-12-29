# Servidor Web da IA-Suprema — Protótipo 0.1

O servidor web adiciona uma central de controle ao aplicativo local Luma sem substituir seu HUD, memória ou ferramentas existentes.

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

## Cérebro integrado e limites de escopo

O painel mantém os terminais interativos e agora inclui a página **Cérebro** (`/brain`). Ela guarda fatos no mesmo `memory.sqlite3` usado pela Luma, importa uma única vez o antigo `brain.sqlite3` sem apagá-lo e inclui fatos comuns e resumos de tarefas no contexto das delegações. Para sessões PTY independentes, há um botão para copiar o contexto e colá-lo manualmente após o login. O histórico bruto de conversas da Luma não é compartilhado automaticamente. O cérebro ainda não transmite uma única conversa em tempo real a todos os agentes. Consulte [docs/BRAIN.md](BRAIN.md) para o fluxo e os limites.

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
sudo pacman -S --needed uv mkcert nss avahi nss-mdns
sudo systemctl enable --now avahi-daemon
~~~

Ative a resolução mDNS no NSS, caso o instalador do CachyOS ainda não tenha feito isso. Em /etc/nsswitch.conf, a linha hosts: deve incluir mdns_minimal [NOTFOUND=return] antes de resolve/dns, conforme a documentação do pacote nss-mdns.

## Instalação e primeira execução

Na raiz do clone do repositório:

~~~bash
uv sync --extra web
bash scripts/setup_web_tls.sh
bash scripts/run_web.sh
~~~

Na primeira execução o terminal imprimirá uma senha aleatória do painel. Guarde-a: a senha em texto puro não é salva nem exibida novamente.

Abra no próprio computador:

~~~text
https://NOME-DO-HOST.local:8443
~~~

O script mostra o endereço exato do host. Aceite somente o certificado criado por você com mkcert; não ignore alertas de certificado em endereços que não sejam o host local esperado.

## Iniciar automaticamente com o KDE

Depois de concluir a primeira execução e validar o painel:

~~~bash
bash scripts/install_web_service.sh
~~~

O instalador cria e ativa um serviço systemd --user. Para consultar:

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

## Próximas entregas

1. Testar handshake ACP e Codex App Server com todas as versões de CLI realmente instaladas no Acer.
2. Unificar a memória do cérebro com a memória desktop da Luma, com migração e consentimento explícitos.
3. Melhorar a revisão pós-execução com testes específicos do projeto, verificação independente e resumo de regressões.
4. Adicionar retomada de tarefas interrompidas e controles para cancelar/reexecutar tarefas pendentes.
5. Planejar colaboração multiagente encadeada e sincronização opcional com GitHub.


Consulte também [docs/BRAIN.md](BRAIN.md) para instalação, segurança, memória compartilhada e delegação.
