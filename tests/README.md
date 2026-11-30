# Suíte de Testes (`tests/`)

**Objetivo:** organizar as verificações automatizadas por domínio para facilitar manutenção e execuções direcionadas.

## Estrutura

| Pasta | Escopo |
|---|---|
| `tests/unit/rag/` | Motor RAG (`core`, `consolidated`, `legacy`, `cli`), guardrails, normalização, curadoria e regressões de releases (`v6`–`v10`) |
| `tests/unit/storage/` | Camadas Medallion (`FileBronzeStorage`, `FileSilverStorage` SQLite, restart e schema drift) |
| `tests/unit/ingestion/` | Conectores base, contratos de ingestão e cliente ao vivo InfoSaúde-DF |
| `tests/unit/pipeline/` | DAGs Airflow 3, pipeline de fontes complementares, empacotamento (`package_delivery.py`) e sumarização |
| `tests/integration/` | Testes de integração com ChromaDB local |

## Execução

```bash
# Sem depender de artefatos DVC (clone limpo):
uv run pytest -m "not dvc"

# Suíte completa (após `uv run dvc pull`):
uv run pytest
```
