# Treinamento LoRA da Luma — Qwen3.5-2B

Esta pasta contém a primeira base de dados SFT da Luma, o validador/splitter e um notebook Colab. Isso torna o processo reproduzível, mas **não significa que os pesos já tenham sido treinados**.

## Conteúdo

- `data/luma_sft_seed.jsonl`: 40 exemplos curados para iniciar o formato da Luma; 32 reasoning-style (80%) e 8 respostas diretas.
- `../scripts/prepare_sft_dataset.py`: valida o esquema de resposta JSON, nomes das ferramentas, duplicatas, possíveis segredos, proporção de raciocínio e cria divisões determinísticas.
- `Luma_Qwen3_5_2B_LoRA.ipynb`: notebook de treinamento em GPU de nuvem e exportação GGUF Q4_K_M.
- `prepared/`: arquivos gerados localmente, ignorados pelo Git.

## Preparar os dados no CachyOS

Na raiz do repositório:

```bash
python scripts/prepare_sft_dataset.py
```

A saída padrão é `training/prepared/`, com:

- `train.jsonl`
- `validation.jsonl`
- `test.jsonl`
- `summary.json`

O split usa seed 3407 e separa cada estilo antes de combinar as amostras. Não altere manualmente os arquivos já divididos; altere o dataset-fonte e rode o script novamente.

## Treino na nuvem

Abra [o notebook Luma no Google Colab](https://colab.research.google.com/github/Myrroth/IA-Suprema/blob/feat/qwen35-lora-training/training/Luma_Qwen3_5_2B_LoRA.ipynb) e ative uma GPU. Envie os três JSONL que foram gerados pelo script.

O notebook inicia em `SMOKE_TEST_ONLY = True`: apenas dois passos de treino para confirmar que ambiente, modelo, tokenizer e dataset funcionam. Isso não produz um modelo melhor para uso real. O notebook bloqueia treino real enquanto não houver no mínimo 500 exemplos de treino, 50 de validação e 50 de teste. Depois de ampliar e revisar o corpus, altere a flag para `False`.

## Requisitos e escolhas

O guia atual do Unsloth lista aproximadamente 5 GB de VRAM para LoRA BF16 do Qwen3.5-2B. O guia também desaconselha QLoRA de 4 bits para Qwen3.5 por diferenças de quantização. Por isso o notebook usa pesos BF16/FP16 e LoRA, não tenta treinar no Acer de 8 GB RAM/Intel UHD.

A razão entre exemplos reasoning-style e diretos é de pelo menos 75%, seguindo o guia do Unsloth para preservar raciocínio. Aqui os exemplos são escritos para ensinar raciocínio curto, cálculos verificáveis, uso correto de ferramentas, JSON rígido e recusas; eles não contêm cadeia de pensamento privada.

## Validação antes de instalar

Depois do treino, compare modelo base e adaptado com a mesma matriz de teste, os mesmos orçamentos de raciocínio e a mesma configuração de inferência. Verifique:

1. Acurácia em respostas diretas e raciocínio.
2. Seleção exata de ferramentas e argumentos.
3. Recusas de ações não permitidas e preservação dos limites.
4. Latência p50/p95 e pico de memória no Acer.
5. Compatibilidade do template de chat e dos artefatos GGUF.

O notebook exporta adaptador e GGUF Q4_K_M para o Google Drive e mantém o dataset de teste fora do treino. Modelos multimodais podem produzir um arquivo adicional `mmproj`; preserve-o se a Luma continuar precisando de análise de imagens. Não substitua o GGUF em uso antes de validar e mantenha uma cópia para rollback.

**Estado atual:** dataset inicial e pipeline preparados; nenhum adaptador foi treinado, nenhuma métrica de ganho foi medida e nenhum peso foi alterado. O treino de produção depende de expandir/revisar o corpus e executar o notebook numa GPU de nuvem.
