# Luma Android Companion

O companion Android nativo mantém o chat compartilhado com o cérebro Luma do notebook e oferece um executor local de comandos tipados. O telefone continua sem microfone e sem terminal.

## O que esta versão implementa

- App Android (Java, min SDK 26, target SDK 35) com chat, histórico e API HTTPS do servidor local.
- Pareamento autenticado pelo login web existente; token aleatório exclusivo do dispositivo, armazenado criptografado com AES-GCM no Android Keystore. O notebook persiste somente SHA-256 do token.
- Serviço de primeiro plano remoteMessaging, iniciado pelo usuário, com notificação persistente e botão para parar.
- Heartbeat, fila de comandos por aparelho, resultados, revogação e expiração; comandos atrasados não são repetidos automaticamente.
- Acessibilidade Android para iniciar app por pacote, navegação global, clique em um único texto acessível, digitar em campo editável já focado e leitura da árvore acessível da janela atual.
- Notification Listener separado para ler notificações ativas quando o usuário habilita o acesso nas Configurações do Android.
- No notebook, ferramentas android_* são integradas ao executor normal e continuam fora da allowlist autônoma: ações precisam ser aprovadas no notebook antes de chegar ao celular.

## Instalação

1. No notebook, atualize o branch feat/android-companion-control, instale as alterações e reinicie ia-suprema-web.
2. Baixe o artefato luma-android-companion-debug na execução bem-sucedida do workflow android-companion no GitHub Actions.
3. Instale app-debug.apk no Android.
4. Mantenha notebook e celular na mesma rede Wi-Fi privada.
5. Abra o app. Informe https://cachyos-x8664.local:8443 (ou o hostname HTTPS presente no certificado do servidor) e a senha atual do serviço web.
6. Toque em Conectar e parear. O token é guardado no Android Keystore e não é mostrado novamente.
7. Toque em Ativar conexão contínua. O Android exibirá uma notificação persistente enquanto o companion estiver ativo.
8. Toque em Acessibilidade e habilite Acessibilidade da Luma na lista de serviços instalados.
9. Opcionalmente, toque em Notificações e habilite o listener da Luma para leitura de notificações.

O app usa somente HTTPS, valida a cadeia e o hostname TLS e aceita autoridades certificadoras do sistema ou instaladas pelo usuário. Se o Android não confiar no certificado local mkcert, instale somente a raiz pública rootCA.pem como CA do usuário. Nunca copie rootCA-key.pem, não desative validação TLS e não use HTTP.

## Ferramentas Android expostas ao cérebro

- android_device_status: estado dos dispositivos pareados e permissões reportadas.
- android_launch_app: iniciar app instalado pelo package name.
- android_global_action: BACK, HOME, RECENTS, NOTIFICATIONS ou QUICK_SETTINGS.
- android_click_text: toca em um único controle acessível com texto exato.
- android_type_text: digita em um campo editável já focado; não envia o formulário.
- android_read_screen: lê textos/descrições publicados na árvore de Acessibilidade.
- android_read_notifications: lê notificações ativas, se autorizado no Android.

Ações de navegação, abertura de apps, clique, digitação e leitura privada não são autônomas: a autorização é pedida no notebook. O executor não recebe shell, não acessa SMS nem contatos, não desbloqueia o celular, não contorna autenticação nem interage com telas seguras. Aplicativos podem ocultar sua árvore de Acessibilidade ou recusar ações.

## Limitações ainda não implementadas

- Captura da tela por pixels/MediaProjection: o Android exige consentimento do sistema para cada sessão de captura; não faz parte desta versão.
- Arquivos do celular: ainda não há seletor Storage Access Framework nem acesso ao armazenamento.
- Comandos remotos só chegam enquanto o serviço foreground está ativo e o celular alcança o notebook.
- Sessão do chat web expira conforme a política do servidor; o usuário deve autenticar novamente no app para voltar a conversar após expiração do cookie.
- Notificações podem conter dados pessoais; a leitura só acontece mediante autorização da Luma e ativação do Notification Listener pelo usuário.
- Android pode restringir serviço em segundo plano, telas bloqueadas e interação com campos seguros.

## Build local

Requer JDK 17, Gradle 8.9 e Android SDK Platform 35:

    cd android
    gradle testDebugUnitTest assembleDebug

APK: android/app/build/outputs/apk/debug/app-debug.apk. O workflow android-companion gera o artefato luma-android-companion-debug em PRs e pushes que alteram android/**.
