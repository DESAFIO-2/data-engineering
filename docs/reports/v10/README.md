# Relatórios e decisões — Release v10

| Artefato / Release | Estado | Nota |
|---|---|---|
| [semana3-llm-rag-v10.md](semana3-llm-rag-v10.md) | **Vigente** (ensaios automáticos + RAGAS concluídos; revisão humana formal pendente) | Comparação completa LLM × RAG no release aprovado `v10` (`consolidated`, `multichunk`, `dev`, `test` e RAGAS 0.4.3). |
| [status-e-checklist-v10.md](status-e-checklist-v10.md) | Concluído | Checklist e consolidação executiva da entrega `v10`. |
| [avaliacoes-v10-2026-11-19.md](avaliacoes-v10-2026-11-19.md) | Concluído | Registro das avaliações `vector`/`hybrid` e rodada exploratória `dev`. |
| [revisao-v10-normalizada-jhiovana.md](revisao-v10-normalizada-jhiovana.md) | Aprovado | Decisão humana que aprovou `corpus-consolidado-v10-aprovado-2026-11-17`. |
| `corpus-consolidado-v10-reconciliada-2026-11-16` | **Superseded** (substituído, preservado via DVC) | Cobria apenas as 80 colisões de identidade e sobrescrevia literais nas 94 ocorrências remapeadas. Substituído pela Opção A (camada aditiva `normalized` + `CHUNK_RECIPE_V3`). Ver [template histórico](revisao-reconciliacao-v10-template.md). |
| `corpus-consolidado-v10-normalizada-2026-11-17` | Candidato promovido (`v10-aprovado`, preservado via DVC) | Preserva os literais do `v9` (exceto 54 correções auditadas de parser na `F01`), adiciona `normalized`, recalcula catálogo via identidade canônica, gera `id_map_v9_v10.json` e usa `CHUNK_RECIPE_V3`. |
