# Voz offline

## Como usar
1. Instale as dependências com scripts/install_arch.sh (inclui python-pyaudio e PortAudio).
2. Baixe o modelo de linguagem com scripts/download_model.py.
3. Baixe o reconhecimento pt-BR com scripts/download_voice_model.py.
4. Abra IA Suprema e clique em Ativar voz, ou marque Ouvir ao iniciar para ativar o modo mãos-livres automaticamente nas próximas sessões.
5. Diga "Suprema" e depois faça seu pedido. Também pode falar a frase completa, por exemplo: "Suprema, abre meu jogo".
6. Quando existir ação pendente, diga exatamente "confirmar ação" ou "cancelar ação".

## Privacidade
O microfone fica desligado por padrão. O modo mãos-livres começa após clicar em Ativar voz ou após o usuário optar explicitamente por Ouvir ao iniciar; essa preferência fica salva localmente. O reconhecimento usa Vosk localmente; o áudio não é enviado à internet e não é gravado em arquivo. Para desligar, use Desativar voz ou diga "Suprema, desative a voz".

## Memória e recursos
O modelo Vosk small pt-BR tem download em torno de 31 MB. A documentação oficial do Vosk informa aproximadamente 300 MB de RAM em execução para modelos pequenos. A IA Suprema soma esse consumo ao modelo de linguagem, ao contexto, à interface e aos buffers; todos ficam sujeitos ao limite de 4 GiB do cgroup.

O modelo small de português é um compromisso entre tamanho e precisão. A documentação publica taxas de erro relativamente altas em alguns conjuntos de avaliação, então sotaque, ruído e nomes próprios podem afetar o reconhecimento. A voz não deve autorizar nada caso não reconheça uma das frases de confirmação definidas.

## Fala de saída
A primeira versão usa eSpeak NG em português brasileiro para manter o pacote pequeno e offline. A voz é sintética e menos natural que um modelo neural. Uma voz neural Piper pt-BR será avaliada depois, desde que o consumo total permaneça abaixo dos 4 GiB.
