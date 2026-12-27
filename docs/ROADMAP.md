# Roteiro de desenvolvimento

## Marco 0 — Fundação
- [x] Identidade e documentação.
- [x] Aplicativo desktop.
- [x] Motor llama.cpp por CPU.
- [x] Memória SQLite.
- [x] Pastas aprovadas e ferramentas controladas.
- [x] Aprovação individual.
- [x] Lançador com limite cgroup de 4 GiB.
- [x] Testes unitários e CI configurada.
- [x] Executar CI e corrigir falhas encontradas na fundação inicial.
- [x] Criar suíte de avaliação de seleção de ferramentas; medir qualidade real no Acer depois.

## Marco 1 — Integração
- [ ] Confirmar compatibilidade do modelo/chat template com llama.cpp do Arch.
- [ ] Testar operações em pasta descartável.
- [ ] Testar abertura de aplicativos .desktop, Konsole e projeto Godot.
- [ ] Medir pico de RAM, inicialização e tokens/s no Acer.
- [ ] Ajustar contexto/threads/cache sem retirar MemoryMax=4G.

## Marco 2 — Voz offline
- [ ] Reconhecimento de fala em português brasileiro.
- [ ] Síntese de voz offline.
- [ ] Push-to-talk e modo mãos-livres opcional, desligado por padrão.
- [ ] Confirmação falada para autorizar/recusar ações.
- [ ] Indicador claro quando o microfone estiver ativo.

## Marco 3 — Agente de desenvolvimento
- [ ] Navegação e busca de código em pastas autorizadas.
- [ ] Git diff e criação de patches.
- [ ] Preview, backup e aplicação de patch.
- [ ] Testes de projetos em diretório temporário.
- [ ] Mais comandos via allowlist e aprovação individual.

## Marco 4 — 1.500 ciclos mensuráveis
Cada ciclo roda avaliações, registra falhas, propõe uma alteração rastreável, executa testes e compara resultados com a versão anterior. Não serão 1.500 repetições cegas do mesmo treino. LoRA depende de dados licenciados e validação separada. O treino não precisa ocorrer no notebook; a inferência final continuará sob 4 GiB.
