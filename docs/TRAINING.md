# Treinamento e os 1.500 ciclos

## Estado atual

A instalação utiliza o Qwen3.5-2B Q4_K_M em GGUF. O projeto ainda não possui um adaptador LoRA treinado por nós nem pesos próprios resultantes de fine-tuning.

Há quatro atividades diferentes:

1. **Inferência:** carregar o modelo e responder localmente. A execução final continua sujeita ao teto de 4 GiB.
2. **Raciocínio adaptativo:** escolher quanto raciocínio interno o modelo pode usar em cada pedido. Isso muda a geração, não os pesos.
3. **Avaliação:** medir acerto, seleção de ferramentas, argumentos e latência com `scripts/evaluate.py`.
4. **Fine-tuning:** alterar os pesos via SFT/LoRA, com dataset, treino, validação e exportação de um novo GGUF. Repetir a avaliação ou mudar o prompt não treina pesos.

## Raciocínio e velocidade

O Qwen3.5-2B oferece modos de raciocínio e resposta direta. O runtime escolhe um orçamento limitado por pedido:

- **0 tokens:** saudações e tarefas curtas; resposta direta e mais rápida.
- **256 tokens:** pedidos comuns; pequena margem para verificar a resposta.
- **768 tokens:** análise, comparação, diagnóstico, matemática e planejamento.

O runtime detecta se o `llama-server` instalado oferece os controles de raciocínio. Em versões atuais ele inicia com raciocínio habilitado e passa `thinking_budget_tokens` por solicitação; em versões antigas usa o controle de template compatível. O orçamento limita o tempo gasto em pensamento e reserva espaço adicional para a resposta JSON final.

O limite existe por uma razão: a documentação do Qwen alerta que o 2B pode entrar em ciclos de raciocínio em algumas tarefas. Mais pensamento não significa automaticamente melhor resposta; o objetivo é usar mais raciocínio apenas quando isso pode ajudar e comparar resultados e latência.

## Comparar qualidade e velocidade

Com a Luma e o servidor local em execução, use outra janela de terminal e aponte a avaliação para uma pasta descartável:

```bash
python scripts/evaluate.py \
  --base-url http://127.0.0.1:12345 \
  --workspace "$HOME/Projetos/luma-eval-sandbox" \
  --thinking-budget 0 \
  --repeat 1 \
  --output "$HOME/.local/share/ia-suprema/evaluations/quick.json"

python scripts/evaluate.py \
  --base-url http://127.0.0.1:12345 \
  --workspace "$HOME/Projetos/luma-eval-sandbox" \
  --thinking-budget 256 \
  --repeat 1 \
  --output "$HOME/.local/share/ia-suprema/evaluations/normal.json"

python scripts/evaluate.py \
  --base-url http://127.0.0.1:12345 \
  --workspace "$HOME/Projetos/luma-eval-sandbox" \
  --thinking-budget 768 \
  --repeat 1 \
  --output "$HOME/.local/share/ia-suprema/evaluations/deep.json"
```

Os relatórios registram taxa de acerto, tempo total, latência média, p50 e p95, e orçamento usado. Os três testes devem usar o mesmo modelo, computador, pasta de teste e condições. Isso permite descobrir se 768 tokens melhoram as respostas o suficiente para justificar a demora.
## Comparação entre versões e recursos

Os relatórios da evolução também registram commit/branch local, versão do Python, endpoint, rótulo informado e horário UTC. O avaliador amostra, quando disponível, o RSS dos processos llama-server/Ollama em `/proc`, o consumo/CPU do cgroup v2 e o RSS/CPU do próprio avaliador. Campos `null` significam que o contador não estava disponível; eles não devem ser tratados como zero nem como consumo medido do modelo.

Crie uma linha de base:

```bash
python scripts/evaluate.py --workspace "$HOME/Projetos/luma-eval-sandbox" --thinking-budget 0 --repeat 1 --label "Qwen base" --output "$HOME/.local/share/ia-suprema/evaluations/base.json"
```

Depois de alterar prompt, runtime, modelo ou ferramentas, execute a mesma matriz e compare:

```bash
python scripts/evaluate.py --workspace "$HOME/Projetos/luma-eval-sandbox" --thinking-budget 0 --repeat 1 --label "candidato" --baseline-report "$HOME/.local/share/ia-suprema/evaluations/base.json" --output "$HOME/.local/share/ia-suprema/evaluations/candidato.json"
```

O campo `baseline_comparison` mostra deltas de precisão, latência e recursos disponíveis. Uma queda superior a 1 ponto percentual na precisão ou aumento superior a 10% no p95 marca `rollback_candidate`; melhoria exige precisão não inferior e redução de pelo menos 5% no p95. Resultados mistos/inconclusivos pedem revisão. O laboratório não troca modelos, reverte arquivos nem faz checkout automaticamente: usa evidências para orientar uma reversão manual e segura. Repita a avaliação em condições equivalentes; uma comparação com temperatura, modelo, hardware ou tarefas diferentes não é conclusiva.

## Integração com o Evolution Engine

O painel e o ledger dos experimentos estão descritos em [docs/EVOLUTION_ENGINE.md](EVOLUTION_ENGINE.md). O runner autônomo da primeira etapa executa ciclos reais de otimização de instruções: cria uma baseline quando necessário, pede uma proposta estruturada ao modelo local, avalia o complemento no benchmark completo e só o promove quando as métricas demonstram melhoria. A execução é acionada no painel e pode ser parada.

Essa etapa não é fine-tuning: o modelo GGUF e seus pesos permanecem intactos. O runner não altera código-fonte nem delega automaticamente a CLIs/agentes; ele cobre apenas mudanças de prompt, enquanto executores específicos para ferramentas, runtime, voz e LoRA ainda precisam ser construídos. A aprovação do prompt não representa treinamento de pesos nem integração de código.

## Como interpretar 1.500 ciclos

A meta é um processo de melhoria controlada, não executar o mesmo prompt 1.500 vezes. Cada ciclo supervisionado deve:

1. Registrar a versão do código, o identificador/hash do modelo e o resultado-base.
2. Identificar erros reproduzíveis em um caso de avaliação.
3. Preparar uma mudança pequena e rastreável: prompt, ferramenta, memória, exemplos de avaliação ou, numa fase posterior, pesos.
4. Executar os testes unitários e de segurança.
5. Rodar a matriz fixa de casos (inclui problemas objetivos de matemática e comparação) e comparar com a linha de base.
6. Aceitar a mudança somente quando melhorar o comportamento desejado sem regressões relevantes; caso contrário, reverter.

A avaliação repetida é útil para medir consistência, mas não conta como ciclo de melhoria por si só.

## Executar somente a avaliação

Com o servidor local já iniciado, escolha uma pasta de projeto que esteja autorizada e rode:

```bash
python scripts/evaluate.py \
  --base-url http://127.0.0.1:12345 \
  --workspace "$HOME/Projetos/meu-projeto" \
  --thinking-budget 0 \
  --repeat 1 \
  --output "$HOME/.local/share/ia-suprema/evaluations/baseline.json"
```

Cada repetição executa todos os casos do arquivo `evals/tasks.json`. Com 42 casos, `--repeat 10` significa até 420 solicitações ao modelo; `--repeat 1500` significa até 58.500. Isso **não** atualiza os pesos do modelo. Checkpoints são gravados no intervalo configurado para que o relatório sobreviva a interrupções.

Os casos que criam ou movem arquivos são avaliados pela intenção e pelos argumentos, sem executar a ação real. A avaliação não deve ser apontada para uma pasta com dados importantes; use uma pasta de teste descartável.

## Ferramentas nativas e limites do modelo local

O prompt de produção atualmente expõe o catálogo compacto de ferramentas e exige a resposta JSON própria da Luma (`kind/text/tool/arguments/reason`). Isso mede a seleção e os argumentos, mas não equivale ao mecanismo OpenAI de function calling nativo. Antes de substituir o formato atual, compare um protótipo isolado com o mesmo GGUF, template de chat, contexto, catálogo permitido e benchmark.

O llama.cpp oferece function calling no `llama-server` com `--jinja`; a eficiência e a qualidade dependem do template Jinja e do parser/fallback. A documentação do Qwen3.5 descreve parsers específicos, como `qwen3_coder`, para ambientes SGLang/vLLM. Esses exemplos não garantem compatibilidade automática do llama.cpp instalado neste Acer. A chamada nativa só deve ser habilitada após teste de compatibilidade e regressão contra o protocolo atual; não troque o modo de produção com base apenas na documentação.

## Fine-tuning real (LoRA)

O Acer com Intel UHD integrada, sem GPU dedicada e 8 GB de RAM não é um ambiente adequado para treinar um adaptador Qwen3.5-2B com estabilidade. A execução local de inferência em GGUF é muito mais leve que o treino em BF16. A documentação atual do Unsloth estima cerca de 5 GB de VRAM para LoRA BF16 no Qwen3.5-2B e oferece um notebook gratuito de Colab para esse modelo. Portanto, a rota realista é treinar em uma GPU de nuvem e depois trazer apenas o GGUF quantizado para o Acer.

Antes de iniciar o fine-tuning, ainda precisamos montar e revisar um dataset próprio. O formato recomendado é conversa `messages` com pares user/assistant, em português brasileiro, com exemplos de:
- respostas naturais, claras e objetivas;
- análise com premissas, verificação e justificativa final curta;
- resolução de problemas e comparação de alternativas;
- uso correto das ferramentas e respeito às permissões;
- recusas corretas para ações não permitidas.

A recomendação publicada pelo Unsloth para preservar a capacidade de raciocínio é manter pelo menos 75% de exemplos de estilo reasoning e misturá-los com exemplos de resposta direta. Para a Luma, esses exemplos devem ensinar etapas resumidas e justificativas verificáveis, não respostas longas e repetitivas. O dataset deve ser separado em treino, validação e teste antes de qualquer treino; o conjunto de teste fica intocado.

Fluxo proposto:
1. Preparar e revisar o dataset em JSONL, removendo segredos e dados privados.
2. Treinar um adaptador LoRA SFT do Qwen3.5-2B em GPU de nuvem, com contexto curto e gradient checkpointing.
3. Validar o adaptador em exemplos que não aparecem no treino e comparar com o modelo atual.
4. Exportar/mesclar o adaptador e gerar um GGUF Q4_K_M.
5. Testar a inferência no Acer, confirmar o limite de 4 GiB, a velocidade e as recusas de segurança antes de substituir o modelo atual.

Referências de implementação:
- [Qwen3.5-2B — modelo e modos de raciocínio](https://huggingface.co/Qwen/Qwen3.5-2B)
- [Guia de fine-tuning Qwen3.5 do Unsloth](https://unsloth.ai/docs/models/qwen3.5/fine-tune)
- [Notebook Colab para Qwen3.5-2B](https://colab.research.google.com/github/unslothai/notebooks/blob/main/nb/Qwen3_5_%282B%29_Vision.ipynb)

O fine-tuning não será considerado concluído até que exista um adaptador treinado, seus logs/loss, métricas em validação e um novo GGUF validado. Nenhum peso foi alterado nesta etapa; as melhorias de raciocínio adaptativo são mudanças no runtime, não treinamento dos pesos.



## Pipeline de fine-tuning versionado

A base de dados inicial, o validador, o split treino/validação/teste e o notebook Colab estão em [training/README.md](../training/README.md). Execute `python scripts/prepare_sft_dataset.py` antes de enviar os arquivos ao Colab.

O corpus de partida possui 40 exemplos (80% reasoning-style). Ele serve para conferir o formato e executar um smoke test de dois passos; não é grande o suficiente para alegar melhoria de capacidade geral. O notebook exige 500 exemplos de treino, 50 de validação e 50 de teste antes de liberar o treino real. Aumente o conjunto com exemplos revisados, sem incluir credenciais, dados privados ou respostas de cadeia de pensamento privada.

O notebook usa Qwen3.5-2B em BF16/FP16 com LoRA e desativa treinamento das camadas visuais porque os exemplos atuais são textuais. QLoRA 4-bit não é recomendado no guia atual do Unsloth para Qwen3.5. O export é Q4_K_M para inferência CPU; preserve todo artefato auxiliar multimodal (por exemplo, `mmproj`) quando gerado e necessário.

**Estado:** os artefatos do pipeline estão no Git; o treinamento de produção ainda depende de expandir os exemplos e executar o Colab com GPU. Não há adaptador treinado nem peso alterado até que logs, métricas no teste isolado e GGUF exportado tenham sido validados.
