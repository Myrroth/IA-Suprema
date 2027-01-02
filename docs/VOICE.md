# Voz offline

## Como instalar
1. Execute `bash scripts/install_arch.sh`. O instalador prepara as dependências e tenta instalar os três modelos de voz automaticamente.
2. Caso algum download falhe, corrija a conexão ou a dependência indicada e execute `bash scripts/setup_voice.sh`. O script pode ser repetido: modelos já válidos são preservados.
3. Execute `python scripts/diagnose.py` e confirme que Vosk, Whisper base e voz neural aparecem como instalados.
4. Abra Luma. A opção **Ouvir ao iniciar** vem ativada por padrão e mantém o microfone ativo sem precisar clicar toda vez. Você pode desligá-la no painel.
5. Diga "Luma" e faça seu pedido. Exemplo: "Luma, abre o Brave".
6. Se a autonomia estiver desligada e existir ação pendente, diga "confirmar ação" ou "cancelar ação".

Para instalar ou reparar somente o modelo que habilita a detecção da palavra de ativação, execute `python scripts/download_voice_model.py`. Os três downloads individuais ficam em `scripts/`.

## Reconhecimento de fala
Vosk small pt-BR permanece ativo para detectar exclusivamente a palavra de ativação Luma e confirmações. Durante a fala da própria Luma, o reconhecimento parcial procura “Luma” e interrompe a reprodução assim que ela é detectada, sem desligar o microfone. O nome antigo “Suprema” não ativa mais a assistente. Depois da ativação, Whisper base multilíngue transcreve a fala em português e entrega o texto ao agente. O Whisper recebe vocabulário contextual com CachyOS, KDE Plasma, Wayland, Acer, Godot, Luma, Brave Browser e expressões de horário. Uma regra contextual corrige “que oração são” para “que horas são”, mas não altera menções normais a orações. Depois da transcrição, perguntas sobre a hora atual são direcionadas diretamente ao relógio local do computador; a resposta não depende de o modelo de linguagem adivinhar a hora.

A detecção parcial da palavra de ativação também funciona durante a escuta normal, não apenas enquanto a Luma fala. As variantes fonéticas “luna” e “lu ma” também são aceitas somente no início da frase; “minha prima” e “a lua” não devem ativar a assistente. Quando a ativação é detectada no início de uma frase, a gravação continua até o final da fala para que comandos ditos em sequência (“Luma, abra o navegador”) não sejam perdidos. Variantes fonéticas comuns são aceitas somente como prefixo de ativação. O Vosk usa tempos de encerramento tolerantes a pausas (quando a versão instalada expõe `SetEndpointerDelays`): 5 s de silêncio inicial, 0,75 s de silêncio final e limite de 25 s por enunciado; versões antigas mantêm os padrões internos.

Depois que a reprodução de cada resposta falada termina, a Luma abre uma janela curta de continuação de até 25 segundos. O prazo só começa após o áudio terminar; síntese interrompida ou falha de reprodução não abre a janela. Durante esse intervalo, você pode fazer a próxima pergunta sem repetir “Luma”; se não houver fala, o listener volta automaticamente ao modo de palavra de ativação. Diga **“Luma, encerrar conversa”** para fechar o intervalo antes do prazo. A janela é cancelada assim que uma ação ou permissão exige confirmação; nesse caso, “confirmar ação” e “cancelar ação” continuam protegidos pelo fluxo normal. A janela abre novamente após a próxima resposta, desde que não haja aprovação pendente.

O botão **Microfone** permite selecionar explicitamente uma entrada, por exemplo o microfone do fone de ouvido. A escolha fica salva em `~/.config/ia-suprema/settings.json`. Se o dispositivo escolhido desaparecer ou não puder ser aberto, a Luma tenta voltar ao microfone padrão do sistema e informa a troca. O benchmark usa a mesma entrada salva.

A Luma remove da transcrição variantes comuns em que o Whisper pode escrever o nome de ativação incorretamente, por exemplo “lu na” e “lu ma”, sem aceitar variantes do nome antigo. Essa limpeza só ocorre depois que o Vosk já detectou a palavra de ativação; não altera comandos digitados nem falas normais. Se a transcrição contiver somente o nome de ativação, ela não será enviada como pedido vazio: o período para falar o comando permanece aberto.

O Whisper base é maior que o modelo tiny anterior e pode reconhecer melhor nomes e frases em português, mas exige mais memória e CPU durante a transcrição. Para respeitar o limite de 4 GiB da Luma, a transcrição é pulada quando restam menos de 1 GiB livres no cgroup; nesse caso, o Vosk é usado como alternativa. A execução de reconhecimento ocorre localmente, com o idioma fixado em português e sem envio de áudio pela rede. O WAV temporário existe somente em `/dev/shm` (memória RAM) durante a transcrição e é removido logo após.

## Calibração e resultados reais

A configuração ativa do Whisper é escolhida pelos resultados do benchmark local. Na avaliação de referência anterior, com 18 comandos, o perfil quality obteve 10/18 correspondências exatas, WER de 9,31% e CER de 3,31%; o perfil fast obteve 9/18, WER de 12,01% e CER de 3,81%. O benchmark agora inclui um 19º comando específico para testar “Que horas são?”. O quality foi escolhido para a execução normal, com latência média de aproximadamente 0,92 s, contra 0,84 s do fast. O vocabulário contextual inclui termos que apresentaram confusão, como SSD, ocupando, compras, Documentos, pare de falar, sem fazer, mostre e Brave. O mesmo modelo Whisper base é mantido para respeitar a memória disponível.

Para comparar o reconhecimento com a sua voz e o seu fone, execute:

```bash
python scripts/voice_benchmark.py all
```

O teste grava 19 comandos, seis chamadas positivas para Luma e seis frases negativas (incluindo “minha prima”, “a lua”, “uma pergunta” e uma frase que começa com o nome antigo “Suprema”), usando o microfone selecionado no botão **Microfone**. As seis frases extras repetem os termos que deram mais erros na avaliação anterior. Compara WER (erro por palavra), CER (erro por caractere), correspondência exata, tempo de transcrição, taxa de detecção, tempo até detectar a palavra e falsos alarmes do Vosk. Também gera três amostras WAV da voz feminina com parâmetros diferentes. Os arquivos e relatórios ficam em `~/.local/share/ia-suprema/voice-benchmark/`.

Para completar somente o que estiver faltando, use `python scripts/voice_benchmark.py record-missing`: as gravações válidas existentes são preservadas e apenas arquivos ausentes, vazios ou incompatíveis são refeitos. Para regravar intencionalmente todas as referências, use `python scripts/voice_benchmark.py record`. Para repetir somente a avaliação, use `python scripts/voice_benchmark.py evaluate`; ela exige as 31 gravações WAV válidas e informa os IDs ausentes/inválidos antes de comparar. Para recriar as amostras de fala, use `python scripts/voice_benchmark.py tts`.

WER e CER são taxas de erro, não taxas de acerto. A comparação só mede o microfone, o ambiente, as frases e o modelo do seu computador; não representa uma taxa universal. A qualidade natural da voz de saída precisa ser comparada ouvindo os três WAVs, porque duração e volume não medem naturalidade.

## Inspeção visual do desktop
Ative **Acesso visual ao desktop** no painel ou diga “Luma, ative acesso visual ao desktop”.
A inspeção AT-SPI identifica janelas e controles, funções e estados, sem coletar valores digitados,
texto corrido de páginas ou senhas. No KDE Wayland, captura por pixels e entrada remota são
recursos separados do portal XDG: use `/tela on` para solicitar a captura e `/controle-visual on`
para solicitar mouse/teclado. Cada ação visual exige confirmação individual e é verificada por
uma nova captura; não é controle autônomo. As permissões do portal valem somente na sessão atual.
Para revogar, use `/tela off`, `/controle-visual off` ou diga “Luma, revogue acesso visual ao desktop”.
Consulte `docs/VISION.md` para dependências, comandos e limites.

## Fala de saída
A voz neural tiny-voca pt-BR oferece uma voz feminina e uma masculina em um modelo ONNX de aproximadamente 21,4 MB. A Luma usa a voz feminina por padrão. ONNX Runtime executa em CPU, sem PyTorch ou GPU. eSpeak NG continua disponível como alternativa quando o modelo neural ou suas dependências não estão disponíveis.

As respostas da conversa interpretam a marcação Markdown: negrito, itálico, títulos, listas, citações e blocos de código são exibidos com estilo, sem mostrar os delimitadores. Antes da síntese, esses delimitadores são removidos do texto falado. Quando a voz está ativa, a resposta aparece progressivamente acompanhando o avanço da reprodução neural; no eSpeak NG, o avanço visual é estimado. Sem voz ativa, a resposta aparece completa imediatamente.

O modelo neural é leve, mas a naturalidade ainda pode ficar abaixo de vozes neurais maiores. Ele usa eSpeak NG como frontend fonético. Versões de eSpeak diferentes da versão de treinamento podem alterar a pronúncia de alguns nomes e palavras estrangeiras. Nenhuma síntese garante pronúncia perfeita para todo nome próprio, sigla ou idioma.

## Privacidade e limites de memória
O modo mãos-livres inicia automaticamente por padrão nas instalações novas e a preferência fica salva localmente. O microfone permanece ativo enquanto a voz está ligada, inclusive durante a fala da assistente, para permitir interrupções pela palavra de ativação. Ele só deixa de ouvir quando você desliga a voz pela interface ou por comando de voz. O áudio é processado no computador, e o arquivo temporário de reconhecimento existe apenas em memória compartilhada. Os modelos são baixados separadamente da instalação do Qwen para evitar downloads grandes inesperados durante a inicialização.

Os componentes de voz executam no mesmo cgroup de 4 GiB da interface e do modelo de linguagem. O reconhecimento Whisper é pulado temporariamente quando a memória livre do cgroup cai abaixo de 1 GiB, preservando memória para a conversa.
