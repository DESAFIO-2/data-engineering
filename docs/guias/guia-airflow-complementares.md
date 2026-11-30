# Guia Operacional — Pipeline Medalhão & Apache Airflow 3 (Fontes Complementares RemedIA `C01`–`C17`)

Este guia documenta como operar a arquitetura Medalhão (`Bronze -> Silver -> Gold`), o **Painel Visual Interativo de Validação Humana** e a DAG do **Apache Airflow 3** (`remedia_complementary_sources_medallion`) no projeto **RemedIA**.

---

## 1. Visão Geral da Arquitetura

O pipeline das 17 fontes administrativas complementares (`C01`–`C17`) do RemedIA foi estruturado em 5 etapas com governança determinística (`SHA-256`) e economia de tokens antes da vetorização no **ChromaDB** (`models/gemini-embedding-2`):

| Ordem | `task_id` no Airflow (`<verbo>_<objeto>_<contexto>`) | Camada | Script Python Equivalente | Artefatos Gerados |
| :--- | :--- | :--- | :--- | :--- |
| **1** | `collect_complementary_sources_bronze` | **Bronze** | `python -m scripts.ingest.collect_sources --check-drift` | `data/raw/complementares/*` + bloqueio `X01`/`X02` + fallback `cp1252` (BVS) |
| **2** | `discover_linked_pdfs_bronze` | **Bronze (Fase 2)** | `python -m scripts.ingest.discover_linked_pdfs` | `data/manifests/f13_linked_pdfs.json` (PDFs de 2º nível com `pending`) |
| **3** | `check_content_drift_bronze` | **Bronze** | `python -m scripts.ingest.collect_sources --check-drift` | `data/curation/complementares/drift_report.json` |
| **4** | `transform_parent_child_silver` | **Silver** | `python -m scripts.ingest.build_complementary_silver` | `parent_sections.jsonl`, `child_chunks.jsonl`, `token_cleaning_report.json` |
| **5** | `generate_review_panel_silver` | **Silver (HITL)** | `python -m scripts.ingest.review_panel --build-static` | `painel-revisao.html`, `fila-revisao.csv`, `decisoes-revisao.json` |
| **6** | `publish_approved_release_gold` | **Gold** | `python -m scripts.ingest.approve_complementares_release --if-ready` | `data/releases/complementares-v1-aprovado-<YYYY-MM-DD>/` |
| **7** | `index_approved_chunks_gold` | **Gold (Fase 2)** | `python -m scripts.ingest.index_complementares_chroma` | `data/vectorstore/chroma/complementares/*` (`models/gemini-embedding-2`) |
| **8** | `evaluate_retrieval_gates_gold` | **Gold (Fase 2)** | `python -m scripts.eval.eval_complementares_matrix` | Gate de regressão (`Hit@3 >= 90%`, `abstenção = 100%`, `0` vazamentos) |
| **9** | `export_drift_audit_report` | **Governança** | `python -m scripts.eval.export_drift_audit_report` | `drift_audit_summary.json` e `relatorio-auditoria-deriva.md` |

### Tags da DAG em Português
- `remedia`
- `fontes-complementares`
- `arquitetura-medalhao`
- `validacao-humana`
- `rag`

---

## 2. Como Operar o Painel Visual de Validação Humana

O Painel Visual Split-View (`data/curation/complementares/painel-revisao.html`) permite inspecionar lado a lado:
- **Esquerda (Bronze):** Link clicável da fonte oficial (`gov.br`, `saude.df.gov.br`, `bvsms`, `sinj.df.gov.br`), hashes `SHA-256`, excerto bruto e **Diff Visual** destacando os menus laterais e tabelas B2B removidos.
- **Direita (Silver Pai-Filho):** Alertas da auditoria de domínio, editor de texto da Seção Pai, seletores de metadados (`escopo`, `instituicao`, `canal_servico`), preview dos **Child Chunks** com cabeçalho contextual imutável (`[Projeto: RemedIA | Fonte: ... | Instituição: ... | Canal: ...]`) e botões de assinatura humana (`✅ Aprovar`, `✏️ Aprovar com Correção`, `⏸️ Suspender`, `❌ Rejeitar`).

### Modo A — Servidor Local Interativo (grava direto no disco ao clicar)
```powershell
cd c:\Users\jhiov\Documents\challenge2\engenharia-dados
.\.venv\Scripts\python.exe -m scripts.ingest.review_panel --serve --port 8765
```
Abra `http://127.0.0.1:8765` no navegador. Cada clique em **Aprovar**, **Corrigir**, **Suspender**, **Rejeitar** ou **Aceitar Recomendações da Auditoria em Lote** grava imediatamente em `data/curation/complementares/decisoes-revisao.json` e atualiza os arquivos Silver.

### Modo B — Arquivo HTML Estático (sem servidor)
Abra diretamente o arquivo `data/curation/complementares/painel-revisao.html` no navegador. As decisões ficam salvas no `localStorage` e podem ser exportadas com 1 clique pelo botão **💾 Baixar decisoes-revisao.json**.

---

## 3. Como Executar o Pipeline Completo via CLI (Windows PowerShell)

Caso queira rodar todas as etapas da DAG localmente sem subir container Docker:

```powershell
cd c:\Users\jhiov\Documents\challenge2\engenharia-dados

# 1 e 2. Verificar integridade e deriva da camada Bronze
.\.venv\Scripts\python.exe -m scripts.ingest.collect_sources --check-drift

# 3. Construir camada Silver Pai-Filho com limpeza de ruído e economia de tokens
.\.venv\Scripts\python.exe -m scripts.ingest.build_complementary_silver

# 4. Gerar o Painel Visual de Validação Humana (HTML + CSV + JSON)
.\.venv\Scripts\python.exe -m scripts.ingest.review_panel --build-static

# 5. Assinar recomendações da auditoria (ou validar decisões do painel) e publicar Release Gold
.\.venv\Scripts\python.exe -m scripts.ingest.approve_complementares_release --apply-audit-recommendations --reviewer "Jhiovana"
```

---

## 4. Como Subir o Apache Airflow 3 via Docker Desktop / WSL2

O repositório inclui `infra/airflow/Dockerfile.airflow` e `infra/airflow/docker-compose.airflow.yml` configurados para o **Apache Airflow 3.0 (Python 3.12)** com todas as dependências do projeto (`langchain-chroma`, `langchain-google-genai`, `pypdf`, `pdfplumber`, `rank-bm25`) e carregamento automático do `.env`:

```powershell
cd c:\Users\jhiov\Documents\challenge2\engenharia-dados
docker compose -f infra/airflow/docker-compose.airflow.yml up -d --build
```

1. Acompanhe o boot inicial com `docker logs -f remedia-airflow-standalone` (o comando imprime o usuário e senha gerados no modo `standalone`).
2. Acesse `http://localhost:8080`.
3. Filtre pela tag `remedia` ou `fontes-complementares`.
4. Acione a DAG `remedia_complementary_sources_medallion`.
