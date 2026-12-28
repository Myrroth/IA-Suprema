# Voz offline

## Como instalar
1. Execute `bash scripts/install_arch.sh`. O instalador prepara as dependências e tenta instalar os três modelos de voz automaticamente.
2. Caso algum download falhe, corrija a conexão ou a dependência indicada e execute `bash scripts/setup_voice.sh`. O script pode ser repetido: modelos já válidos são preservados.
3. Execute `python scripts/diagnose.py` e confirme que os itens de Vosk, Whisper tiny e voz neural aparecem como instalados.
4. Abra IA Suprema e clique em **Ativar voz**, ou marque **Ouvir ao iniciar**.
5. Diga "Suprema" e faça seu pedido. Também pode falar a frase completa, por exemplo: "Suprema, abre meu jogo".
6. Quando existir ação pendente, diga exatamente "confirmar ação" ou "cancelar ação".

Para instalar ou reparar somente o modelo que habilita a detecção da palavra de ativação, também é possível executar `python scripts/download_voice_model.py`. Os três downloads individuais são `download_voice_model.py`, `download_asr_model.py` e `download_tts_model.py`, todos dentro de `scripts/`.

## Reconhecimento de fala
Vosk small pt-BR permanece ativo para detectar a palavra de ativação e as confirmações. Depois da ativação, Whisper tiny multilíngue transcreve a fala em português e entrega o texto ao agente. Se Whisper.cpp ou o modelo Whisper não estiverem instalados, a Suprema continua usando a transcrição do Vosk como alternativa.

Whisper.cpp é executado localmente em CPU, com o idioma fixado em português e opções para reduzir transcrições inventadas em silêncio. O arquivo WAV temporário existe somente em `/dev/shm` (memória RAM) durante a transcrição e é removido logo após. Nenhum áudio é enviado à internet ou guardado em disco.

## Fala de saída
A voz neural tiny-voca pt-BR oferece uma voz feminina e uma masculina em um modelo ONNX de aproximadamente 21,4 MB. A Suprema usa a voz feminina por padrão. ONNX Runtime executa em CPU, sem PyTorch ou GPU. eSpeak NG continua disponível como alternativa quando o modelo neural ou suas dependências não estão disponíveis.

O modelo neural usa eSpeak NG como frontend fonético. Versões de eSpeak diferentes da versão de treinamento podem alterar a pronúncia de alguns nomes e palavras estrangeiras. A qualidade da fala melhora em relação à voz sintética simples, mas nenhuma síntese garante pronúncia perfeita para todo nome próprio, sigla ou idioma.

## Privacidade e limites de memória
O microfone fica desligado por padrão. O modo mãos-livres só começa após clicar em Ativar voz ou optar explicitamente por Ouvir ao iniciar; a preferência fica salva localmente. O áudio é processado no computador. O Whisper pode consumir memória adicional por alguns instantes; a Suprema pula a transcrição com Whisper quando detecta menos de 768 MiB livres dentro do limite de memória da IA e recorre ao Vosk.

Os componentes de voz executam no mesmo cgroup de 4 GiB da interface e do modelo de linguagem. Os modelos são baixados separadamente da instalação do modelo Qwen para evitar downloads grandes inesperados durante a inicialização.
