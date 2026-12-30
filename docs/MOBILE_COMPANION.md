# Luma Android Companion

Aplicativo Android nativo para manter o chat compartilhado com a Luma e executar um conjunto explícito de comandos no aparelho pareado. O cérebro continua no notebook; o Android funciona como cliente de chat e executor local autorizado.

## O que existe nesta versão

- Login HTTPS no servidor Luma e registro do aparelho com um token aleatório exclusivo.
- Token do aparelho armazenado criptografado com chave AES-GCM do Android Keystore; o servidor armazena somente SHA-256 do token.
- Serviço em primeiro plano do tipo \`remoteMessaging\`, iniciado pelo usuário, com notificação persistente e ação para parar.
- Fila de comandos com escopo por dispositivo, heartbeat, resultados, revogação e repetição limitada de comandos não confirmados.
- Serviço de Acessibilidade para abrir apps, executar ações globais, clicar em um texto único, digitar em campo editável focado e ler texto acessível da janela atual.
- Leitor de notificações separado, habilitado manualmente nas configurações do Android.
- Chat nativo com o mesmo histórico e a mesma API do notebook. O aplicativo não usa microfone e não oferece um terminal.

## Instalar e parear

1. No notebook, atualize o branch e reinicie o serviço web.
2. Instale o APK \`app-debug.apk\` gerado pela tarefa Android do GitHub Actions.
3. Abra o app e informe \`https://cachyos-x8664.local:8443\` (ou o hostname HTTPS que consta no certificado mkcert) e a senha do servidor.
4. Toque em **Conectar e parear**. O token é emitido uma única vez e guardado no Android Keystore.
5. Toque em **Ativar conexão contínua** para iniciar o serviço foreground.
6. Toque em **Ativar Acessibilidade da Luma** e habilite o serviço na tela de Acessibilidade do Android.
7. Opcionalmente, habilite **Acesso às notificações da Luma** nas configurações do sistema.

Se Android não confiar na autoridade mkcert, instale a raiz pública \`rootCA.pem\` como certificado de CA do usuário. O app aceita certificados de usuário instalados pelo Android, mas mantém a validação de cadeia e do hostname. Nunca copie a chave privada \`rootCA-key.pem\`, não desative TLS e não use HTTP.

## Comandos disponíveis para o cérebro

- \`android_device_status\`: informa aparelhos pareados, conexão recente e permissões reportadas.
- \`android_launch_app\`: abre um app pelo nome de pacote instalado.
- \`android_global_action\`: BACK, HOME, RECENTS, NOTIFICATIONS ou QUICK_SETTINGS.
- \`android_click_text\`: toca em um único elemento acessível que corresponda ao texto.
- \`android_type_text\`: insere texto em um campo editável que já esteja focado.
- \`android_read_screen\`: lê texto/descrições disponibilizados pela árvore de Acessibilidade.
- \`android_read_notifications\`: lê notificações ativas quando o Notification Listener está habilitado.

As ações que alteram a interface não fazem parte da lista autônoma: a Luma precisa de autorização no notebook antes de enfileirá-las. O executor Android não recebe shell, não lê SMS/contatos, não desbloqueia o aparelho, não contorna autenticação e não consegue interagir com telas protegidas ou aplicativos que ocultem sua árvore de Acessibilidade.

## Limites reais

A conexão contínua depende do serviço foreground estar ativo, do notebook estar acessível e do sistema não encerrar o processo. O Android pode restringir o início de apps em segundo plano, ações em telas bloqueadas e a interação com apps seguros. Elementos não acessíveis não podem ser encontrados por texto; leitura visual de pixels/captura de tela não está nesta primeira compilação. Leitura de notificações exige permissão separada. O usuário pode parar o serviço, desabilitar as permissões ou revogar o dispositivo no notebook.

## Build

Requer JDK 17, Gradle 8.9 e Android SDK Platform 35:

\`\`\`bash
cd android
gradle testDebugUnitTest assembleDebug
\`\`\`

O APK de debug será criado em \`android/app/build/outputs/apk/debug/app-debug.apk\`. O workflow \`android-companion.yml\` compila e publica o APK como artefato em cada push/PR.
