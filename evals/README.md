# Avaliações, Benchmarks e Revisões (`evals/`)

**Objetivo:** indexar os conjuntos de avaliação (`datasets/`), resultados congelados (`results/`) e planilhas de revisão humana (`reviews/`), separando os artefatos ativos (`v10` e `complementares`) do histórico congelado (`v1`–`v9`).

> **Nota de organização:** os arquivos permanecem em caminhos planos dentro de `datasets/`, `results/` e `reviews/` para preservar referências em testes automatizados (`tests/`), scripts de avaliação (`scripts/eval/`), `package_delivery.py` e relatórios históricos (`docs/reports/`).

## 1. Artefatos ativos (`v10` e Fontes Complementares)

| Frente | Datasets (`evals/datasets/`) | Resultados (`evals/results/`) |
|---|---|---|
| **Catálogo consolidado `v10` (teste fechado)** | `consolidated_v10_reviewed.jsonl` | `v10_aprovado_consolidated_test_{exact,lexical,vector,hybrid}.json` |
| **Benchmark multi-chunk `v10`** | `multichunk_v10_benchmark.jsonl` | `v10_aprovado_multichunk_test.json` |
| **Semana 3 — LLM × RAG + RAGAS (`v10`)** | `week3_v10_test_reviewed.jsonl`, `week3_v10_response_dev_exploratory.jsonl`, `week3_v10_channel_dev_draft.jsonl` | `week3_v10_response_test.json`, `week3_v10_ragas_test.json`, `week3_v10_response_dev_exploratory.json` |
| **Fontes complementares (`C01`–`C17`, `v1`)** | `complementares_v1_benchmark.jsonl` | `complementares_v1_matrix.json` |

## 2. Histórico congelado (`v1`–`v9` e rascunhos)

- **Lote legado inicial:** `datasets/retrieval_lote1.jsonl` (fixture de testes de integração sem DVC).
- **Linhagem Golden Set e versões anteriores (`v1`–`v9`):** `datasets/golden_v{1,2,3}_draft.jsonl`, `datasets/consolidated_v{5,6,7,8,9}*.jsonl`, `datasets/multichunk_v9_benchmark.jsonl`, `datasets/week3_v9_*.json*`.
- **Resultados e revisões históricas (`v1`–`v9`):** `results/consolidated_v{5,7,8,9}_*.json`, `results/dev_*.{csv,jsonl,md}`, `results/multichunk_v9_*.json`, `results/week3_v9_*.json`, `results/week3_documental_*.json` e planilhas em `reviews/week3_v9_*.csv`.
