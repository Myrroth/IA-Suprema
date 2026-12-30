# Luma no celular

## Primeira integração

O endpoint `/mobile` oferece uma interface responsiva de chat para o celular. Ela usa a mesma API, instância de Luma e banco SQLite que a interface do notebook. O histórico compartilhado é carregado de `ConversationMemory.recent_shared`, portanto as mensagens feitas por um dispositivo aparecem no outro.

O celular é deliberadamente um terminal de chat: não solicita microfone, não oferece terminal de agentes, não controla a tela do Android e não aprova ações pendentes. Quando uma mensagem pede uma operação que exige autorização, a página informa que a autorização deve ser feita no notebook.

## Conectar

1. Inicie o serviço web no notebook: `systemctl --user start ia-suprema-web` (ou use `bash scripts/run_web.sh`).
2. Mantenha celular e notebook na mesma rede Wi-Fi privada.
3. Abra `https://NOME-DO-HOST.local:8443/mobile` ou `https://IP-PRIVADO-DO-NOTEBOOK:8443/mobile`.
4. Confirme que o certificado é o certificado local gerado por mkcert. Se o Android não confiar nele, instale somente o certificado da autoridade raiz pública do mkcert no aparelho; nunca copie a chave privada do servidor nem desative a validação TLS.
5. Entre com a senha inicial do serviço web.

Não configure encaminhamento de portas no roteador. O serviço foi projetado para rede local confiável, não para exposição direta à internet.

## O que está e não está integrado

**Disponível nesta etapa:** chat pelo navegador do celular, autenticação por senha existente, histórico SQLite compartilhado e envio de pedidos para o cérebro central que roda no notebook. O notebook continua sendo o host do modelo e das ferramentas.

**Ainda não disponível:** aplicativo Android nativo, canal persistente de dispositivo pareado, notificações push, acesso aos arquivos/contatos/SMS do Android, captura de tela do celular, serviço de acessibilidade Android, controle remoto do aparelho e execução de ações do notebook quando o celular está fora da rede local.

A integração de controle Android exige um companion nativo com permissões concedidas explicitamente no próprio aparelho (por exemplo, serviço de acessibilidade para interação, Notification Listener para notificações e MediaProjection para captura de tela). Não é possível conceder essas permissões remotamente pelo notebook nem obter acesso irrestrito a dados protegidos do Android. Essa etapa precisa de instalação e validação física no celular.

## Testes

A suíte `tests/test_mobile_chat.py` verifica que a página móvel existe, chama somente os endpoints de chat/histórico/login e não inclui captura de microfone, terminal remoto ou botões de aprovação de ações.
