# Segurança e permissões

Regra central: o modelo sugere; o aplicativo valida; o usuário autoriza; o executor fixo realiza.

## Aprovação individual
Cada chamada de ferramenta aparece na interface com motivo e argumentos. O usuário pode autorizar ou recusar. Uma tarefa pode ter até quatro etapas; cada ação precisa de nova autorização. A IA não executa operações em cadeia sem nova autorização e não afirma que concluiu algo antes do resultado do executor.

## Arquivos
- O acesso a arquivos começa desabilitado: o usuário seleciona as pastas autorizadas.
- Fatos duradouros só são gravados quando o usuário pede explicitamente e aprova a ferramenta. O executor também bloqueia padrões óbvios de senhas, tokens, chaves privadas e códigos de autenticação; essa filtragem é uma barreira adicional, não um detector perfeito de todo segredo.
- O usuário pode consultar e remover fatos na tela Memórias. Limpar conversa remove somente o histórico de mensagens, não os fatos duradouros.
- As permissões podem ser revisadas e revogadas a qualquer momento pelo botão Gerenciar acessos; a revogação é persistida e aplicada ao executor em uso.
- Caminhos fora das pastas autorizadas são recusados após resolução de caminhos simbólicos.
- Leitura de texto: até 256 KiB.
- Criação/substituição: conteúdo até 100 KiB. Edição pontual: trecho de busca e substituição até 20 KiB.
- Substituição exige SHA-256 retornado por leitura anterior e gera backup local. Edição pontual exige que o trecho antigo apareça exatamente uma vez; se for ambíguo, a operação é recusada.
- Alterações coordenadas de até 8 arquivos exigem hash individual, trecho único em cada arquivo, pré-validação do conjunto e backup de todos antes da gravação. A interface mostra uma prévia antes/depois. Em falha durante a gravação, o executor tenta restaurar os arquivos já substituídos.
- Renomeação/movimentação nunca sobrescrevem destino.
- Exclusão é somente envio à lixeira por gio; não há exclusão permanente.

## Aplicativos e comandos
Não há shell genérico nem shell=True. Aplicativos externos, jogos, Godot e terminais são iniciados em scopes irmãos do systemd, separados do cgroup de 4 GiB da IA; se a separação não for possível, a inicialização do aplicativo é recusada. A allowlist de diagnósticos contém Git status/log/diff, versões do Python e Godot e uname. Abrir aplicativos usa arquivos .desktop. Abrir projetos Godot exige project.godot numa pasta aprovada. Não há sudo, instalação de pacotes, alteração de permissões ou execução de scripts gerados pelo modelo.

## Voz e microfone
A voz é opcional e desligada por padrão. O usuário pode ativá-la pelo botão em cada sessão ou marcar explicitamente “Ouvir ao iniciar” para persistir essa escolha. Quando ativa, Vosk processa áudio em memória local e espera a palavra de ativação Suprema; não há gravação ou upload do áudio. Com uma ação pendente, a voz só aceita as frases específicas confirmar ação ou cancelar ação. A síntese inicial usa eSpeak NG e tem som mais sintético que uma voz neural.

## Rede e dados
O servidor local escuta em 127.0.0.1:12345. Histórico fica em ~/.local/share/ia-suprema. Depois do download inicial do modelo, a inferência não exige internet.

## Limite de memória
O lançador exige cgroup v2 e systemd do usuário, aplicando MemoryHigh=3584M, MemoryMax=4G e MemorySwapMax=0 ao mesmo cgroup da interface e do subprocesso llama-server. Se não conseguir aplicar o limite, falha fechado. O valor é um limite configurado no kernel, não uma medição de consumo real no Acer. Se um pedido de memória ultrapassar o limite, o kernel pode encerrar o modelo ou a aplicação dentro do cgroup em vez de permitir que a IA ultrapasse 4 GiB.

## Limites da primeira versão
As ações são aprovadas pela interface e os comandos são uma allowlist curta. Voz offline, confirmação falada, alterações coordenadas de até oito arquivos com prévia e automação limitada a quatro etapas estão implementadas; importar patches externos e executar testes de projetos em sandbox permanecem no roteiro.
