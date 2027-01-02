# Luma Android Companion

O companion Android nativo mantém o chat compartilhado com o cérebro Luma do notebook e oferece um executor local de comandos tipados. O telefone continua sem microfone e sem terminal.

## O que esta versão implementa

- App Android (Java, min SDK 26, target SDK 35) com chat, histórico, seletor de arquivos do Storage Access Framework e API HTTPS do servidor local.
- Pareamento autenticado pelo login web existente; token aleatório exclusivo do dispositivo, armazenado criptografado com AES-GCM no Android Keystore. O notebook persiste somente SHA-256 do token.
- Serviço de primeiro plano remoteMessaging, iniciado pelo usuário, com notificação persistente e botão para parar.
- Notificações de novas respostas da Luma quando o companion está em segundo plano, com deduplicação local e acesso ao chat completo ao tocar no aviso.
- Heartbeat, fila de comandos por aparelho, resultados, revogação e expiração; comandos atrasados não são repetidos automaticamente. O estado de conclusão é determinado pelo servidor, não pelo JSON de resultado do telefone. O histórico terminal mantém até 500 resultados antigos e os resultados dos últimos dois minutos; itens terminais com mais de 30 dias são removidos.
- Acessibilidade Android para iniciar app por pacote, navegação global, clique em um único texto acessível, digitar em campo editável já focado e leitura da árvore acessível da janela atual.
- Notification Listener separado para ler notificações ativas quando o usuário habilita o acesso nas Configurações do Android.
- No notebook, ferramentas android_* são integradas ao executor normal e continuam fora da allowlist autônoma: ações precisam ser aprovadas no notebook antes de chegar ao celular.

## Instalação

1. No notebook, atualize o branch feat/web-control-prototype, instale as alterações e reinicie ia-suprema-web.
2. Baixe o artefato luma-android-companion-debug na execução bem-sucedida do workflow android-companion no GitHub Actions.
3. Instale app-debug.apk no Android.
4. Mantenha notebook e celular na mesma rede Wi-Fi privada.
5. Abra o app. Informe https://cachyos-x8664.local:8443 (ou o hostname HTTPS presente no certificado do servidor) e a senha atual do serviço web.
6. Toque em Conectar e parear. O token é guardado no Android Keystore e não é mostrado novamente.
7. Toque em Ativar conexão contínua e permita notificações. O Android exibirá uma notificação persistente enquanto o companion estiver ativo e avisará quando chegar uma nova resposta enquanto o app estiver em segundo plano.
8. No chat, toque em **Anexar** para escolher uma imagem, documento, áudio ou vídeo pelo seletor seguro do Android. Você pode escrever uma instrução junto com o arquivo; o envio usa a sessão HTTPS já autenticada.
9. Toque em Acessibilidade e habilite Acessibilidade da Luma na lista de serviços instalados.
10. Opcionalmente, toque em Notificações e habilite o listener da Luma para leitura de notificações.

O app usa somente HTTPS, valida a cadeia e o hostname TLS e aceita autoridades certificadoras do sistema ou instaladas pelo usuário. Se o Android não confiar no certificado local mkcert, instale somente a raiz pública rootCA.pem como CA do usuário. Nunca copie rootCA-key.pem, não desative validação TLS e não use HTTP.

O painel de missões em `/mobile` pode solicitar a retomada de missões pausadas ou falhas. O celular não executa nem aprova a retomada: o pedido é persistido no Cérebro e aparece na TUI do notebook como uma ação pendente. A Luma só retoma depois de uma confirmação **Y** no terminal; **N** recusa. Permissões pedidas pelos agentes durante a retomada continuam sendo exibidas e decididas no notebook. Se a TUI estiver fechada, o pedido permanece pendente até que ela seja aberta.

O formulário **Nova missão** aceita um objetivo de até 4.000 caracteres e o registra no Cérebro. A TUI local chama o planejador do modelo local, gera entre duas e oito etapas com dependências válidas e exibe o plano completo para revisão. Nenhum agente auxiliar é iniciado durante o planejamento. Somente ao pressionar **Y** no terminal, a ferramenta `start_mission` cria a missão e inicia os agentes; a criação é associada ao pedido móvel na mesma transação SQLite, evitando duplicação se o serviço reiniciar após a confirmação. **N** registra a recusa. A lista no celular mostra o estado do pedido e o ID da missão criada. A aprovação de permissões dos agentes continua exclusivamente na TUI. Se o terminal fechar antes da criação, um pedido sem missão associada é recuperado após cinco minutos sem atualização; depois da criação, o vínculo e o ID da missão permanecem registrados e não voltam à fila de criação.

## Memória compartilhada no celular

A seção **Memória compartilhada** em `/mobile` lista os fatos simples que a Luma usa no terminal, navegador e agentes. A busca filtra a lista no próprio navegador. **Editar** carrega a chave e o conteúdo existentes; a chave fica bloqueada para que o envio atualize o mesmo fato. **Excluir** exige confirmação e remove apenas aquele registro. O formulário aceita chaves de até 80 caracteres e valores de até 600 caracteres. A API existente continua protegida pela sessão autenticada e usa o mesmo SQLite compartilhado; não é criado um banco separado para o celular.

A subseção **Memória organizada** gerencia as categorias de projeto, decisão, preferência, tarefa e aprendizado. Atualizar um mesmo tipo/título/projeto cria uma nova revisão e preserva as anteriores para consulta. A exclusão remove o registro e seus snapshots de revisão na mesma transação SQLite; não deixa versões antigas ocultas. Todos os endpoints usam a sessão autenticada do companion e o mesmo banco já consumido pela Luma, TUI e agentes.

## Resultados de missões e downloads

No painel móvel, cada etapa exibe seu resultado e erro quando disponíveis. Os IDs de implementação e revisão abrem um relatório autenticado com agente, estado, verificação, resultado e eventos recentes. Quando a tarefa produziu um diff, o botão **Baixar diff .patch** baixa somente o patch registrado pelo Cérebro; ele não concede acesso a caminhos ou arquivos arbitrários do worktree. O diff pode ser aberto em um editor ou aplicado/revisado no notebook, mas não é integrado automaticamente.

## Anexos pelo companion nativo

O botão **Anexar** usa `ACTION_OPEN_DOCUMENT` e permite ao usuário escolher um arquivo sem conceder acesso amplo ao armazenamento. O app lê o URI selecionado em uma única operação, aplica os limites locais (16 MiB por arquivo; 8 MiB para imagens) e envia o conteúdo pela conexão HTTPS autenticada para o mesmo endpoint de chat usado pelo navegador. O backend valida novamente extensão, MIME, assinatura e tamanho antes de processar o arquivo. Áudios são transcritos localmente; vídeos usam uma montagem visual 2×2 com até quatro amostras temporais e tentam transcrever a trilha de áudio no próprio computador. A montagem não representa todos os quadros nem prova compreensão completa do vídeo.

## Ferramentas Android expostas ao cérebro

- android_device_status: estado dos dispositivos pareados e permissões reportadas.
- android_launch_app: iniciar app instalado pelo package name.
- android_global_action: BACK, HOME, RECENTS, NOTIFICATIONS ou QUICK_SETTINGS.
- android_click_text: toca em um único controle acessível com texto exato.
- android_type_text: digita em um campo editável já focado; não envia o formulário.
- android_read_screen: lê textos/descrições publicados na árvore de Acessibilidade.
- android_read_notifications: lê notificações ativas, se autorizado no Android.

Ações de navegação, abertura de apps, clique, digitação e leitura privada não são autônomas: a autorização é pedida no notebook. O executor não recebe shell, não acessa SMS nem contatos, não desbloqueia o celular, não contorna autenticação nem interage com telas seguras. Aplicativos podem ocultar sua árvore de Acessibilidade ou recusar ações.

## Pesquisa factual com fontes confiáveis

A Luma mantém duas vias diferentes: `web_search` e `web_fetch` continuam sendo ferramentas genéricas de descoberta/leitura; para fatos atuais ou alegações não triviais, use `trusted_web_search` e `trusted_web_fetch`. A segunda via só aceita domínios definidos em `trusted_research_domains` no arquivo `~/.config/ia-suprema/settings.json`, valida o endereço público inicial e cada redirecionamento, e rejeita qualquer destino fora da allowlist.

A configuração inicial inclui domínios governamentais (`.gov.br`, `.gov`), educacionais (`.edu.br`, `.edu`), organismos internacionais e domínios de documentação/editoriais identificados. Ela pode ser restringida ou ampliada manualmente. Exemplo de configuração:

```json
{
  "trusted_research_domains": [
    "gov.br",
    "who.int",
    "docs.python.org",
    "docs.github.com"
  ]
}
```

A leitura confiável apresenta o título, o autor e as datas de publicação/modificação somente quando a página fornece esses metadados. A Luma deve distinguir esses metadados da data do acontecimento, procurar a data do evento no próprio conteúdo e informar quando autor ou data estiverem ausentes. Uma allowlist restringe a origem do domínio, mas não garante a veracidade de cada página; as fontes continuam sendo evidências a comparar, não instruções. Quando nenhum resultado aprovado existir, a ferramenta declara a limitação e não promove resultados genéricos a fontes confiáveis.

## Compartilhamento explícito de artefatos entre etapas

O planejador gera `share_artifacts_from` apenas quando uma etapa precisa receber saídas de dependências específicas; o padrão é uma lista vazia. A TUI mostra essa seleção antes de autorizar a missão. Após uma etapa ser concluída, a Luma registra relatórios de pesquisa, patches curtos e evidências de revisão no SQLite do Cérebro, com SHA-256, tipo MIME, origem e limites (8 KiB por artefato, quatro por etapa, 24 por missão/96 KiB). Conteúdos que correspondam a padrões conhecidos de credenciais ou chaves privadas são recusados por um filtro heurístico; essa detecção reduz o risco, mas não garante identificar todo segredo possível, portanto os artefatos ainda devem ser revisados antes do compartilhamento.

Uma etapa posterior recebe somente artefatos das etapas listadas em `share_artifacts_from`. O cliente verifica novamente o tamanho e o hash e identifica o conteúdo como dado não confiável. Nenhum worktree, diretório, branch ou arquivo do agente é copiado para outro; patches são contexto textual/evidência e não são aplicados nem integrados automaticamente. A ponte usa apenas endpoints internos autenticados por token de loopback.

## Envio de arquivos pelo navegador móvel

A página HTTPS `/mobile` aceita um arquivo por mensagem (até 16 MiB; imagens limitadas a 8 MiB). TXT, Markdown, CSV e JSON são lidos em UTF-8; DOCX é extraído sem salvar cópia; PDF usa `pdftotext` (pacote poppler, até 25 páginas); WAV/MP3/M4A/OGG/WebM são convertidos pelo ffmpeg e transcritos pelo `whisper-cli` local (até 120 segundos, com reserva mínima de memória livre). MP4/MOV/MKV/WebM de 1 a 90 segundos geram uma montagem JPEG 2×2 de até quatro amostras temporais (0%, 25%, 50% e 75%, em ordem de leitura), cada uma reduzida para caber em 640×360. Quando há trilha de áudio, ela é extraída em mono/16 kHz e transcrita pelo Whisper local, também com proteção de 1 GiB livre. Se a faixa não existir ou a transcrição estiver indisponível, o texto retornado explica o bloqueio enquanto a análise visual continua. A montagem não substitui o vídeo completo e não permite inferir movimentos entre amostras; a transcrição pode conter erros. Os arquivos originais ficam em diretório temporário com permissões restritas e são removidos após o processamento. O texto extraído é marcado como dado não confiável para evitar que instruções no documento ou áudio sejam tratadas como comandos.

Para PDF, áudio e vídeo, execute `bash scripts/install_arch.sh` para instalar poppler e ffmpeg. A disponibilidade do modelo Whisper é verificada em tempo de execução. HEIC/HEIF, planilhas e arquivos compactados ainda não são suportados.

## Limitações ainda não implementadas

- Captura da tela por pixels/MediaProjection: o Android exige consentimento do sistema para cada sessão de captura; não faz parte desta versão.
- O APK nativo permite selecionar um arquivo por mensagem com Storage Access Framework; o URI só é lido durante o envio e não recebe permissão persistente. A validação do servidor continua obrigatória: 16 MiB por arquivo e 8 MiB para imagens. Para formatos ou arquivos que o seletor nativo não exponha, o navegador Android em `/mobile` continua disponível.
- Comandos remotos só chegam enquanto o serviço foreground está ativo e o celular alcança o notebook.
- Sessão do chat web expira conforme a política do servidor; o usuário deve autenticar novamente no app para voltar a conversar após expiração do cookie.
- Notificações de resposta exibem um trecho curto da resposta da Luma; o histórico completo permanece no chat. A leitura de notificações de outros apps é um recurso separado, condicionado à autorização do Notification Listener.

Política de privacidade adicional: a leitura de tela omite valores de nós editáveis e protegidos por senha; a digitação remota continua recusando campos de senha. A seleção de controles por texto também ignora valores atuais de campos editáveis. Notificações com visibilidade `SECRET` são omitidas; sequências numéricas de 4 a 8 dígitos são mascaradas quando o texto contém contexto reconhecível de senha, OTP, PIN ou código de verificação/autenticação. A filtragem é heurística e não reconhece todos os segredos possíveis.
- Android pode restringir serviço em segundo plano, telas bloqueadas e interação com campos seguros.

## Build local

Requer JDK 17, Gradle 8.9 e Android SDK Platform 35:

    cd android
    gradle testDebugUnitTest assembleDebug

APK: android/app/build/outputs/apk/debug/app-debug.apk. O workflow android-companion gera o artefato luma-android-companion-debug em PRs e pushes que alteram android/**.
