# SPEC-11 — Pipeline Medalhão, Painel HITL, Airflow 3 e RAG Híbrido para Fontes Complementares (`C01`–`C17`)

**Objetivo:** especificar a ingestão, governança humana visual (Human-in-the-Loop), indexação vetorial em ChromaDB (`models/gemini-embedding-2`), recuperação híbrida `Parent-Child` e orquestração em Apache Airflow 3 para as 17 fontes administrativas complementares (`C01`–`C17`) do projeto **RemedIA** (anteriormente SUS Cidadão) em `engenharia-dados`.

**Estado (atualizado em 2026-11-29):** Fase 1 e núcleo da Fase 2 concluídos em `engenharia-dados`. Release Gold homologado publicado em `data/releases/complementares-v1-aprovado-2026-11-29/` (**36** Seções Pai, **118** Child Chunks ativos, **1** exclusão `C10-S01`), indexado no ChromaDB com `models/gemini-embedding-2` (**3.072** dimensões) e validado em benchmark ao vivo (`Hit@1 = 100,00%`, `Hit@3 = 100,00%`, `MRR@5 = 1,0000`, `0` vazamentos). Portação para `development` permanece fora deste escopo (atribuição do colega responsável por `development`). Coleta ao vivo da página agregadora `F13` aguarda snapshot/execução dedicada.

---

## 1. Decisão Arquitetural

O corpus complementar (`C01`–`C17`) reúne portais institucionais (`gov.br/saude`, `saude.df.gov.br`, `info.saude.df.gov.br`) e atos normativos da BVS/MS (`Portaria GM/MS nº 13/2020`, `Portaria GM/MS nº 12.091/2026`). Diferente do catálogo tabular (`F01`/`F03`/`F04`), essas fontes trazem regras procedimentais, prazos de receita, regionalização e documentação por canal de atendimento.

Para evitar diluição vetorial, desperdício de tokens em ruído HTML/B2B e risco de resposta com regra fora de vigência ou de outro canal, adota-se:

1. **Arquitetura Medalhão (`Bronze -> Silver -> Gold`)** com rastreabilidade `SHA-256` ponta a ponta;
2. **Limpeza estrutural pré-embedding** (reduzindo o corpo em **44,01%**, de `152.015` para `85.120` caracteres antes da vetorização);
3. **Modelagem `Parent-Child` com Cabeçalho Contextual Imutável**: busca híbrida em *Child Chunks* coesos e promoção determinística para a **Seção Pai íntegra**;
4. **Painel Visual Interativo de Validação Humana (`review_panel.py`)** como porta obrigatória antes do Gate Gold;
5. **Stack Vetorial Oficial Mantida:** **ChromaDB** (`data/vectorstore/chroma/complementares/`) + **`models/gemini-embedding-2`** + **`BM25` via RRF ($k=60$)** (sem `pgvector` e sem `ollama/bge-m3`).

---

## 2. Contratos por Camada

### 2.1 Camada Bronze (`scripts/ingest/collect_sources.py`)

- **Allowlist HTTPS oficial:** `www.gov.br` (restrito a `/saude/`, `/hubrasil/`, `/anvisa/`), `www.saude.df.gov.br`, `saude.df.gov.br`, `info.saude.df.gov.br`, `bvsms.saude.gov.br`, `www.sinj.df.gov.br` e `sinj.df.gov.br`.
- **Blocklist explícita (`BLOCKED_URL_MARKERS`):** bloqueia `cbm.df.gov.br` (`X01` — POMED/CBMDF) e `nota_informativa_9.pdf` (`X02` — LF-LAM).
- **Decodificação HTML resiliente (`decode_html_bytes`):** tenta UTF-8 e aplica fallback automático `cp1252` / `latin-1` quando portais legados da BVS (`C16`, `C17`) apresentam sequências inválidas (`\ufffd`).
- **Detecção de deriva (`--check-drift`):** valida `sha256` do arquivo bruto e `text_sha256` do texto extraído de todas as 17 fontes, emitindo `data/curation/complementares/drift_report.json`.

### 2.2 Camada Silver Pai-Filho (`scripts/ingest/build_complementary_silver.py`)

- **Contratos Pydantic estritos (`extra="forbid"`):** `ParentSectionModel` e `ChildChunkModel`.
- **Regras de limpeza e economia de tokens:**
  - Remoção de menus laterais Liferay (`ONCOLOGIA / Farmácias Vivas...`) e carimbos CMS em `C02`, `C03` e `C04`;
  - Poda de artigos B2B de credenciamento/multa a CNPJ de drogaria e do Anexo II (reembolso em centavos por UF, ~54 mil chars) em `C17`;
  - Correção de mojibake (`n\ufffdo` -> `não`), remoção de nota intrusiva da Consultoria Jurídica BVS, compactação de pontilhados e poda da seção interna de avaliação/autorizador SIA/SUS em `C16`;
  - Exclusão (`review_status="rejected"`) do formulário LME em branco `C10-S01` por extração linear desordenada (coberto normativamente por `C09` e `C16`).
- **Segmentação coesa (`split_into_child_bodies` e `split_legislation_into_child_bodies`):**
  - Seções gerais agrupam blocos atômicos sem quebrar linhas terminadas em `:`, `?`, `|` nem separar perguntas/cabeçalhos de seus itens;
  - Atos normativos (`C16-S01`, `C17-S01`) quebram exclusivamente em fronteiras jurídicas completas (`Art. XX` + `Parágrafo único`/`§` + incisos + alíneas, `CAPÍTULO`, `ANEXO`).
- **Cabeçalho contextual imutável nos Child Chunks:**
  `[Projeto: RemedIA | Fonte: <source_id> | Instituição: <instituicao> | Canal: <canal_servico> | Território: <territory> | Seção: <section_heading> | Snapshot: <YYYY-MM-DD>]`
- **Preservação de revisão humana:** edições de texto e decisões assinadas em `decisoes-revisao.json` são preservadas entre reconstruções enquanto `source_text_sha256` e `section_sha256` conferirem; mudanças no texto limpo reabrem automaticamente apenas a seção alterada para `pending`.

### 2.3 Painel Visual HITL (`scripts/ingest/review_panel.py`)

- Gera `painel-revisao.html` (Split-View autocontido), `fila-revisao.csv` e `decisoes-revisao.json`.
- **Modo servidor local (`--serve --port 8765`):** utiliza `ThreadingHTTPServer`, grava decisões diretamente em disco via `POST /api/decisions` sob trava (`threading.Lock`), trata desconexões especulativas de navegador no Windows (`ConnectionAbortedError` / `BrokenPipeError`) e desativa cache `localStorage` antigo quando servido via `http://`.

### 2.4 Gate e Camada Gold (`scripts/ingest/approve_complementares_release.py`)

- O Gate Gold (`evaluate_gold_gate`) **bloqueia** promoção se qualquer seção estiver `pending`, não possuir `reviewer`/`rationale` ou apresentar divergência de `section_sha256`.
- Pacote imutável gerado em `data/releases/complementares-v1-aprovado-2026-11-29/`:
  - `release.json` (assinatura e SHA-256 de todos os artefatos)
  - `parent_sections.jsonl` (**36** seções homologadas: `30 approved`, `6 corrected` incluindo `C06-Q06`)
  - `chunks.jsonl` (**118** Child Chunks ativos)
  - `exclusions.jsonl` (**1** exclusão: `C10-S01`)
  - `domain_review.json` (trilha completa das assinaturas humanas)

---

## 3. Busca Híbrida `Parent-Child` e Indexação ChromaDB

- **Indexador (`src/rag/consolidated/complementary_index.py` e `scripts/ingest/index_complementares_chroma.py`):**
  - Valida integridade SHA-256 do release Gold via `ComplementaryRelease.load()`;
  - Constrói/abre coleção ChromaDB `remedia_complementares_consolidado` indexada por fingerprint em `data/vectorstore/chroma/complementares/<fingerprint>/` com `index.json` contendo modelo (`models/gemini-embedding-2`), dimensão (`3072`) e contagem (`118`);
  - Grava metadados de pré-filtro (`source_id`, `escopo`, `instituicao`, `canal_servico`, `territory`, `vigente`, `homologado`, `parent_section_id`).
- **Motor de busca (`src/rag/consolidated/complementary_search.py`):**
  1. **Guardrail CRAG-lite de entrada:** intercepta prompt injection, estoque em tempo real, posologia/diagnóstico clínico, `X01` (POMED/CBMDF), `X02` (LF-LAM), duração de jejum e `C06-Q06` caso esteja em `exclusions` no release carregado;
  2. **Filter-First:** infere filtros conservadores de canal (`farmacia_popular`, `atencao_secundaria`, `ceaf`, `cesaf`, `ubs`, `cbaf`) mantendo sempre `homologado=True` e `vigente=True`;
  3. **Hybrid Child Search:** ranqueia os Child Chunks elegíveis por `BM25` (IDF positivo em tokens normalizados) + `ChromaDB` via RRF ($k=60$);
  4. **Parent Promotion:** agrupa por `parent_section_id` usando `max(child_score)` e devolve a **Seção Pai completa** com URL, hash e metadados.

---

## 4. Expansão (`F13` + `Docling` opcional) e Orquestração Apache Airflow 3

- **Crawler de 2º nível (`scripts/ingest/discover_linked_pdfs.py`):** extrai links `.pdf` de páginas agregadoras (`F13`) respeitando `safe_url()` e registrando candidatos com `review_status="pending"` em `data/manifests/f13_linked_pdfs.json`.
- **Extrator complexo (`scripts/ingest/extract_complex_pdfs_docling.py`):** grupo opcional `docling = ["docling>=2.0"]` em `pyproject.toml`, com fallback automático para `pdfplumber` preservando tabelas Markdown.
- **DAG Airflow 3 (`dags/complementares_medallion_dag.py`):**
  - `dag_id = "remedia_complementary_sources_medallion"` (`schedule="@weekly"`, zero I/O no import);
  - `tags = ["remedia", "fontes-complementares", "arquitetura-medalhao", "validacao-humana", "rag"]`;
  - Tasks seguindo `<verbo>_<objeto>_<contexto>` em `snake_case`:
    1. `collect_complementary_sources_bronze`
    2. `discover_linked_pdfs_bronze`
    3. `check_content_drift_bronze`
    4. `transform_parent_child_silver`
    5. `generate_review_panel_silver`
    6. `publish_approved_release_gold`
    7. `index_approved_chunks_gold`
    8. `evaluate_retrieval_gates_gold`
    9. `export_drift_audit_report`
- **Containerização multi-arquitetura (Windows & macOS Apple Silicon / Intel):** `infra/airflow/Dockerfile.airflow` (`apache/airflow:3.0.0-python3.12`) + `infra/airflow/docker-compose.airflow.yml` + [guia operacional](../guias/guia-airflow-complementares.md).

---

## 5. Resultados Observados e Critérios de Aceite

- **Benchmark ao vivo (`models/gemini-embedding-2` no ChromaDB, 24 casos em `evals/datasets/complementares_v1_benchmark.jsonl`):**
  - `lexical`: `Hit@1 = 94,74%`, `Hit@3 = 100,00%`, `MRR@5 = 0,9737`, `Precisão Canal = 100,00%`, `Abstenção = 100,00%`, `0` vazamentos;
  - `vector` (`models/gemini-embedding-2`): `Hit@1 = 100,00%`, `Hit@3 = 100,00%`, `MRR@5 = 1,0000`, `Precisão Canal = 100,00%`, `Abstenção = 100,00%`, `0` vazamentos;
  - `hybrid` (`ChromaDB + BM25 RRF`): `Hit@1 = 100,00%`, `Hit@3 = 100,00%`, `MRR@5 = 1,0000`, `Precisão Canal = 100,00%`, `Abstenção = 100,00%`, `0` vazamentos.
- **Qualidade de código:** `ruff check --select F,I,B,UP` limpo; `mypy src` com `0` erros em **71** arquivos; `pytest tests/unit/pipeline/test_complementares_medallion.py tests/unit/pipeline/test_complementares_fase2.py` com **9 passed**.

Referências internas: [Guia Airflow](../guias/guia-airflow-complementares.md), [Relatório de Avaliação](../reports/v11/avaliacao-complementares-chroma-gemini-embedding-2.md) e [Auditoria de Deriva](../reports/v11/relatorio-auditoria-deriva.md).

---

## 6. Checklist de Execução, Grafo Airflow e Pendências Operacionais

### 6.1 Entregas Concluídas — Fase 1 e Fase 2 (`T01`–`T13`)

| ID | Task | Status | Artefatos Principais |
| :--- | :--- | :---: | :--- |
| **T01** | Evoluir coletor Bronze (`sinj.df.gov.br`, bloqueio `X01`/`X02`, fallback `cp1252` e detector `--check-drift`) | **Concluída** | `scripts/ingest/collect_sources.py`, `drift_report.json` |
| **T02** | Construir camada Silver `Parent-Child` com limpeza pré-embedding (`-44,01%` no corpo) e cabeçalho `[Projeto: RemedIA \| ...]` | **Concluída** | `scripts/ingest/build_complementary_silver.py`, `parent_sections.jsonl`, `child_chunks.jsonl` |
| **T03** | Aplicar *re-chunking* jurídico hierárquico (`Art. XX` + `§`/incisos/alíneas) em `C16-S01` e `C17-S01` | **Concluída** | `scripts/ingest/build_complementary_silver.py` (`clean_legislation_text`, `split_legislation_into_child_bodies`) |
| **T04** | Criar Painel Visual Interativo Split-View + servidor local (`--serve --port 8765`, `ThreadingHTTPServer`) | **Concluída** | `scripts/ingest/review_panel.py`, `painel-revisao.html`, `fila-revisao.csv`, `decisoes-revisao.json` |
| **T05** | Executar validação humana das 37 seções (`30 approved`, `6 corrected`, `1 rejected`, `0 pending`) | **Concluída** | `data/curation/complementares/decisoes-revisao.json` |
| **T06** | Publicar release Gold imutável (`36` Seções Pai, `118` Child Chunks, `1` exclusão `C10-S01`) | **Concluída** | `scripts/ingest/approve_complementares_release.py`, `data/releases/complementares-v1-aprovado-2026-11-29/` |
| **T07** | Criar DAG Apache Airflow 3 (`remedia_complementary_sources_medallion`) e guia operacional | **Concluída** | `dags/complementares_medallion_dag.py`, `docs/guias/guia-airflow-complementares.md` |
| **T08** | Frente 1: Indexador ChromaDB (`models/gemini-embedding-2`, `3.072d`) + busca híbrida `Parent-Child` (RRF + CRAG-lite) | **Concluída** | `src/rag/consolidated/complementary_index.py`, `complementary_search.py`, `scripts/ingest/index_complementares_chroma.py` |
| **T09** | Frente 2: Crawler de 2º nível para `F13` e extrator PDF (`Docling` opcional + fallback `pdfplumber`) | **Concluída** | `scripts/ingest/discover_linked_pdfs.py`, `scripts/ingest/extract_complex_pdfs_docling.py`, `pyproject.toml` |
| **T10** | Frente 3: Benchmark científico (`lexical` × `vector` × `hybrid`) em 24 casos e painel HTML | **Concluída** | `evals/datasets/complementares_v1_benchmark.jsonl`, `scripts/eval/eval_complementares_matrix.py`, `docs/reports/v11/` |
| **T11** | Frente 4: Relatório consolidado de auditoria de deriva e expansão da DAG Airflow 3 para 9 tasks | **Concluída** | `scripts/eval/export_drift_audit_report.py`, `dags/complementares_medallion_dag.py` |
| **T12** | Preparar imagem Docker multi-arch (`Dockerfile.airflow` + `docker-compose.airflow.yml`) para Windows e MacBook | **Concluída** | `infra/airflow/Dockerfile.airflow`, `infra/airflow/docker-compose.airflow.yml` |
| **T13** | Garantir suíte automatizada (`pytest`), lint (`ruff`) e tipagem estrita (`mypy src`) | **Concluída** | `tests/unit/pipeline/test_complementares_medallion.py`, `tests/unit/pipeline/test_complementares_fase2.py` |

### 6.2 Grafo das 9 Tasks no Apache Airflow 3

```text
collect_complementary_sources_bronze
  ├──► check_content_drift_bronze
  │      └──► transform_parent_child_silver
  │             └──► generate_review_panel_silver
  │                    └──► publish_approved_release_gold
  │                           ├──► index_approved_chunks_gold
  │                           │      └──► evaluate_retrieval_gates_gold
  │                           └──► export_drift_audit_report
  └──► discover_linked_pdfs_bronze
         └──► export_drift_audit_report
```

### 6.3 Pendências Operacionais Futuras

- [ ] **P01 — Subir e acionar a DAG na UI do Airflow (`http://localhost:8080`)**: executar `docker compose -f infra/airflow/docker-compose.airflow.yml up -d --build` (no Windows ou MacBook com >= 4 GB de RAM no Docker Desktop).
- [ ] **P02 — Coleta ao vivo dos PDFs vinculados de `F13` (Protocolos SES-DF) + revisão humana**: executar `discover_linked_pdfs.py --fetch-pdfs` e revisar novos candidatos no Painel Visual antes de incorporá-los a um futuro release `v2`.
- [ ] **P03 — Versionamento DVC do índice vetorial complementar (opcional)**: quando desejado, adicionar `data/vectorstore/chroma/complementares` ao fluxo DVC no Google Drive compartilhado (observando exclusões vigentes do `.gitignore`).
- *(Fora de escopo neste repositório)*: portação para `development` permanece sob responsabilidade do colega designado.
