# Visão local

A IA Suprema usa o próprio Qwen3.5-2B com um projetor multimodal (`mmproj`) opcional do mesmo modelo. A análise acontece localmente no llama.cpp; a imagem não é enviada a um serviço externo e os bytes em base64 não são guardados no histórico SQLite.

## Ativar uma vez

Dentro do repositório, execute:

```bash
python scripts/download_vision_model.py
```

O instalador baixa aproximadamente 668 MB, retoma downloads interrompidos e valida o SHA-256 antes de aceitar o arquivo. Ele fica em:

`~/.local/share/ia-suprema/models/mmproj-Qwen3.5-2B-f16.gguf`

Feche e abra a IA Suprema depois do download. O servidor só carrega o projetor na inicialização.

## Usar

Clique em **Anexar imagem**, escolha um arquivo PNG, JPG/JPEG ou WEBP de até 8 MB e envie uma pergunta. Também é possível anexar a imagem e fazer a pergunta por voz enquanto o microfone está ativo.

Exemplos:
- "Descreva o que aparece nesta imagem."
- "Leia o texto deste print."
- "O que está diferente entre estes objetos?" (anexe uma imagem por vez).

Se o projetor ainda não existir, a interface informa o comando de instalação. A presença do arquivo ativa `--mmproj` e mantém o processamento visual em CPU. O modelo e o contexto continuam sujeitos ao limite de memória de 4 GiB; imagens grandes e perguntas longas podem demorar mais. A instalação do projetor é opcional para quem só usa texto e voz.
