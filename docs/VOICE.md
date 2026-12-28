# Voz offline

## Como usar
1. Instale as dependências com `bash scripts/install_arch.sh`. O script instala Vosk, Whisper.cpp, ONNX Runtime CPU e PyAudio.
2. Baixe o reconhecedor de ativação com `python scripts/download_voice_model.py`.
3. Baixe Whisper tiny multilíngue com `python scripts/download_asr_model.py`.
4. Baixe a voz neural pt-BR com `python scripts/download_tts_model.py`.
5. Abra IA Suprema e clique em Ativar voz, ou marque Ouvir ao iniciar.
6. Diga "Suprema" e depois faça seu pedido. Também pode falar a frase completa, por exemplo: "Suprema, abre meu jogo".
7. Quando existir ação pendente, diga exatamente "confirmar ação" ou "cancelar ação".

## Reconhecimento de fala
Vosk small pt-BR permanece ativo para detectar a palavra de ativação e as confirmações. Depois da ativação, Whisper tiny multilíngue transcreve a fala em português e entrega o texto ao agente. Se Whisper.cpp ou o modelo Whisper não estiverem instalados, a Suprema continua usando a transcrição do Vosk como alternativa.

Whisper.cpp é executado localmente em CPU, com o idioma fixado em português e opções para reduzir transcrições inventadas em silêncio. O arquivo WAV temporário existe somente em `/dev/shm` (memória RAM) durante a transcrição e é removido logo após. Nenhum áudio é enviado à internet ou guardado em disco.

## Fala de saída
A voz neural tiny-voca pt-BR oferece uma voz feminina e uma masculina em um modelo ONNX de aproximadamente 21,4 MB. A Suprema usa a voz feminina por padrão. ONNX Runtime executa em CPU, sem PyTorch ou GPU. eSpeak NG continua disponível como fallback quando o modelo neural ou suas dependências não estão disponíveis.

O modelo neural usa eSpeak NG como frontend fonético. Versões de eSpeak diferentes da versão de treinamento podem alterar a pronúncia de alguns nomes e palavras estrangeiras. A qualidade da fala melhora em relação à voz sintética simples, mas nenhuma síntese garante pronúncia perfeita para todo nome próprio, sigla ou idioma.

## Privacidade e limites de memória
O microfone fica desligado por padrão. O modo mãos-livres só começa após clicar em Ativar voz ou optar explicitamente por Ouvir ao iniciar; a preferência fica salva localmente. O áudio é processado no computador. O Whisper pode consumir memória adicional por alguns instantes; a Suprema pula a transcrição com Whisper quando detecta menos de 768 MiB livres dentro do limite de memória da IA e recorre ao Vosk.

Os componentes de voz executam no mesmo cgroup de 4 GiB da interface e do modelo de linguagem. Os modelos são baixados separadamente para evitar downloads automáticos inesperados durante a inicialização.
