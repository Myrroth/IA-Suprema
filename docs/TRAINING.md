# Treinamento e os 1.500 ciclos

## O que existe hoje

A IA Suprema ainda usa um modelo base Qwen3.5 2B Q4_K_M. O repositório não contém pesos ajustados por nós, e nenhuma etapa de fine-tuning foi executada.

Há três atividades diferentes:

1. **Inferência:** carregar o modelo e responder localmente. É esta atividade que precisa respeitar o teto de 4 GiB.
2. **Avaliação:** enviar casos conhecidos ao modelo e medir se ele escolhe a resposta, ferramenta e argumentos corretos. `scripts/evaluate.py` faz isso e salva relatórios JSON.
3. **Treinamento:** alterar pesos por fine-tuning (por exemplo, LoRA). Isso requer dados preparados, treino de verdade, validação e exportação de um novo modelo. Repetir a avaliação não treina pesos.

## Como interpretar 1.500 ciclos

A meta é um processo de melhoria controlada, não executar o mesmo prompt 1.500 vezes. Cada ciclo supervisionado deve:

1. Registrar a versão do código, o identificador/hash do modelo e o resultado-base.
2. Identificar erros reproduzíveis em um caso de avaliação.
3. Preparar uma mudança pequena e rastreável: prompt, ferramenta, memória, exemplos de avaliação ou, numa fase posterior, pesos.
4. Executar os testes unitários e de segurança.
5. Rodar a matriz fixa de 39 casos e comparar com a linha de base.
6. Aceitar a mudança somente quando melhorar o comportamento desejado sem regressões relevantes; caso contrário, reverter.

A avaliação repetida é útil para medir consistência, mas não conta como ciclo de melhoria por si só.

## Executar somente a avaliação

Com o servidor local já iniciado, escolha uma pasta de projeto que esteja autorizada e rode:

```bash
python scripts/evaluate.py \
  --base-url http://127.0.0.1:12345 \
  --workspace "$HOME/Projetos/meu-projeto" \
  --repeat 1 \
  --output "$HOME/.local/share/ia-suprema/evaluations/baseline.json"
```

Cada repetição executa todos os casos do arquivo `evals/tasks.json`. Com 39 casos, `--repeat 10` significa até 390 solicitações ao modelo; `--repeat 1500` significa até 58.500. Isso **não** atualiza os pesos do modelo. Checkpoints são gravados no intervalo configurado para que o relatório sobreviva a interrupções.

Os casos que criam ou movem arquivos são avaliados pela intenção e pelos argumentos, sem executar a ação real. A avaliação não deve ser apontada para uma pasta com dados importantes; use uma pasta de teste descartável.

## Futuro fine-tuning

O fine-tuning só será considerado quando existir um conjunto de exemplos licenciado e revisado, separado em treino, validação e teste. Não incluiremos senhas, tokens, dados privados de terceiros ou arquivos de projeto sem autorização.

O treinamento não pode contaminar o conjunto de teste. Um modelo candidato precisará superar a linha de base em tarefas definidas, manter as recusas de segurança e caber no limite de 4 GiB durante a inferência final.

O treino de adaptadores pode exigir mais memória que a inferência e não deve ser confundido com a execução final. Não vamos prometer que o Acer consegue treinar um modelo de 2B dentro de 4 GiB: primeiro mediremos a viabilidade e só então escolheremos uma estratégia. O requisito fixo é que o aplicativo final continue executando localmente em CPU com teto de 4 GiB.
