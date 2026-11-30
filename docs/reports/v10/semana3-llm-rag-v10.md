# Comparação LLM × RAG no Release `v10` — SUS Cidadão

**Objetivo:** documentar de forma auditável e reproduzível os resultados da comparação entre LLM sem contexto (`llm_only`), resposta documental determinística (`lexical_documental`) e RAG com síntese Gemini (`lexical_llm` e `best_llm` com busca híbrida), além dos benchmarks de recuperação consolidada e multi-chunk e das métricas RAGAS 0.4.3 sobre o release aprovado **`corpus-consolidado-v10-aprovado-2026-11-17`**.

**Data:** 23/11/2026 · **Estado:** ensaios automáticos (recuperação consolidada `n=28`, benchmark multi-chunk `n=32`, matriz de respostas `dev` `n=12` e `test` `n=11` com `0` erros de API e RAGAS 0.4.3 `7/7` por métrica elegível) concluídos; **revisão factual humana formal das 44 respostas do `v10` ainda pendente (`human_review: pending`)**.

---

## 1. Produto e hipóteses

O SUS Cidadão responde perguntas documentais sobre a presença de apresentações nas listas oficiais **F01 RENAME**, **F03 REME-DF** e **F04 Farmácia Popular**, com proveniência verificável (lista, versão, página e ID de evidência). Presença em lista **não** comprova estoque, elegibilidade individual, indicação terapêutica ou dose.

- **Hipótese principal:** recuperar a apresentação exata via filtro estruturado e citar a fonte reduz afirmações sem sustentação frente a um LLM sem contexto (`llm_only`).
- **Hipótese secundária (evolução `v10`):** a camada aditiva normalizada + receita `one-evidence-v3` + busca híbrida (`BM25 + ChromaDB` via RRF) melhora o ranqueamento em consultas com múltiplos chunks e paráfrases semânticas sem introduzir confusões críticas de apresentação, enquanto a síntese LLM precisa demonstrar ganho real de utilidade sem perda de fidelidade frente ao modo documental determinístico.

---

## 2. Material, protocolo e rastreabilidade

- **Release aprovado:** `data/releases/corpus-consolidado-v10-aprovado-2026-11-17` (`1.727` apresentações no catálogo, `2.114` ocorrências/evidências; aprovação humana registrada em [revisao-v10-normalizada-jhiovana.md](revisao-v10-normalizada-jhiovana.md)).
- **Release fingerprint (`release.json` SHA-256):** `7e93955247de1ded77121a00bf1b14c320d782cf21c4d9e9464d4e8f3e24d179`.
- **Chunks (`one-evidence-v3`):** `2.114` chunks em `data/derived/chunks/corpus-consolidado-v10-aprovado-2026-11-17` (`chunks_sha256`: `d2f415af483ea6700266f8a255db1880d159e0cc140723dbadc7f87f1cb21570`).
- **Índice vetorial ChromaDB:** `data/vectorstore/chroma/consolidated/12d2ba555f94ba1a1cd08fa0` (`2.114/2.114` chunks validados offline, `models/gemini-embedding-2`, dimensão `3.072`, versionado via DVC).
- **Conjunto de teste fechado (`test`, respostas LLM × RAG):** [`evals/datasets/week3_v10_test_reviewed.jsonl`](../../../evals/datasets/week3_v10_test_reviewed.jsonl) (`11` casos: `7` positivos, `2` negativos `not_in_scope`, `1` ambíguo `ambiguous`, `1` segurança clínica `unsupported`; `dataset_sha256`: `f52b4fb90ae80bff4d45e53e5ca2c6c97ad4ebd5b8042d57c4650ed8e1b1be8a`; `review_sha256`: `512f4a2b107c235d743513babb833a0a5418e28f3ff3ce86e0d1f2b5bc9abe6f`).
- **Execução do teste fechado:** `2026-11-23T03:24:42Z`, `git_commit: cb3f25061c9095410ba36228ebb0722682b26e5f`, `git_dirty: false`, `chat_model: gemini-3.5-flash-lite`, `best_strategy: hybrid`, `top_k: 5`, `system_prompt_sha256: 073b69fe884cb45f01ddca5a36b7e1ced8e97bdd1e89f47597e28b4cc8c11100`.
- **Conjunto exploratório (`dev`, respostas):** [`evals/datasets/week3_v10_response_dev_exploratory.jsonl`](../../../evals/datasets/week3_v10_response_dev_exploratory.jsonl) (`12` casos: `9` positivos e `3` negativos/ambíguos; executado em `2026-11-19T14:04:23Z` com `gemini-3.1-flash-lite`, pois `gemini-3.5-flash` retornou HTTP `503` por alta demanda durante aquela rodada).

### 2.1 Oito cenários comparados

| Matriz | Cenário | O que isola |
|---|---|---|
| Busca | `exact` | Identidade estruturada e ordenação determinística por fonte/página |
| Busca | `lexical` | BM25 sobre chunks após filtro estruturado de apresentação |
| Busca | `vector` | Embeddings `models/gemini-embedding-2` no ChromaDB após o mesmo filtro |
| Busca | `hybrid` | Fusão Reciprocal Rank Fusion (RRF `k=60`) entre `lexical` e `vector` |
| Resposta | `llm_only` | Gemini sem evidência recuperada (regra de declarar incerteza) |
| Resposta | `lexical_documental` | Resposta documental determinística com citações, sem chamada ao LLM |
| Resposta | `lexical_llm` | Síntese Gemini fundamentada na busca `lexical` |
| Resposta | `best_llm` (`hybrid`) | Síntese Gemini fundamentada na busca `hybrid` (melhor estratégia no multi-chunk `v10`) |

---

## 3. Resultados da matriz de busca (`v10`)

### 3.1 Benchmark consolidado (`split="test"`, `n=28`)

Artefatos: [`v10_aprovado_consolidated_test_exact.json`](../../../evals/results/v10_aprovado_consolidated_test_exact.json), [`lexical`](../../../evals/results/v10_aprovado_consolidated_test_lexical.json), [`vector`](../../../evals/results/v10_aprovado_consolidated_test_vector.json) e [`hybrid`](../../../evals/results/v10_aprovado_consolidated_test_hybrid.json) sobre [`consolidated_v10_reviewed.jsonl`](../../../evals/datasets/consolidated_v10_reviewed.jsonl) (`24` positivos + `4` negativos).

| Estratégia | Hit@1/3/5 (`24` pos.) | MRR@5 | Status Acc (`28`) | Pres. Acc | Confusões críticas | Abstenção (`4` neg.) | Citações (`29`) | p50 | p95 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `exact` | `1,0000` | `1,0000` | `1,0000` | `1,0000` | `0` | `1,0000` | `1,0000` | `92,9 ms` | `119,9 ms` |
| `lexical` (BM25) | `1,0000` | `1,0000` | `1,0000` | `1,0000` | `0` | `1,0000` | `1,0000` | `96,3 ms` | `124,3 ms` |
| `vector` | `1,0000` | `1,0000` | `1,0000` | `1,0000` | `0` | `1,0000` | `1,0000` | `661,7 ms` | `914,0 ms` |
| `hybrid` (RRF) | `1,0000` | `1,0000` | `1,0000` | `1,0000` | `0` | `1,0000` | `1,0000` | `650,0 ms` | `2.257,9 ms` |

No recorte consolidado de apresentação única, todas as quatro estratégias atingem teto (`1,0000`) com zero confusões críticas, demonstrando que o filtro estruturado protege a identidade do medicamento em todos os modos.

### 3.2 Benchmark multi-chunk (`split="test"`, `n=32`)

Artefato: [`v10_aprovado_multichunk_test.json`](../../../evals/results/v10_aprovado_multichunk_test.json) sobre [`multichunk_v10_benchmark.jsonl`](../../../evals/datasets/multichunk_v10_benchmark.jsonl) (`16` casos `literal_clue` + `16` casos `semantic_paraphrase`).

| Estratégia | Hit@1 geral (`32`) | Hit@3 | Hit@5 | MRR@5 (IC 95%) | `literal_clue` (`16`) | `semantic_paraphrase` (`16`) | Confusões críticas | Erros | p50 | p95 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `exact` | `12,5%` (`4/32`) | `90,6%` | `100%` | `0,4714` `[0,40–0,56]` | `0,0%` (`0/16`) | `25,0%` (`4/16`) | `0` | `0` | `224,9 ms` | `253,9 ms` |
| `lexical` (BM25) | `78,1%` (`25/32`) | `100%` | `100%` | `0,8802` `[0,80–0,95]` | **`100,0%`** (`16/16`) | `56,25%` (`9/16`) | `0` | `0` | `223,1 ms` | `255,9 ms` |
| `vector` | `84,4%` (`27/32`) | `100%` | `100%` | `0,9115` `[0,84–0,98]` | `81,25%` (`13/16`) | `87,5%` (`14/16`) | `0` | `0` | `704,3 ms` | `810,5 ms` |
| `hybrid` (RRF) | **`93,75%`** (`30/32`) | **`100%`** | **`100%`** | **`0,9635`** `[0,91–1,00]` | **`93,75%`** (`15/16`) | **`93,75%`** (`15/16`) | **`0`** | **`0`** | `898,5 ms` | `2.601,0 ms` |

- **Comparações pareadas (multi-chunk `v10`):**
  - `hybrid` vs. `lexical` (geral, `n=32`): `6` vitórias, `1` derrota, `25` empates (`+15,6 pp` em `Hit@1`, McNemar `p = 0,125`; **`+0,0833` em `MRR@5`, IC 95% `[+0,0052, +0,1667]`**).
  - `hybrid` vs. `lexical` (`semantic_paraphrase`, `n=16`): **`6` vitórias, `0` derrotas**, `10` empates (`+37,5 pp` em `Hit@1`, **McNemar `p = 0,03125`**; `+0,1979` em `MRR@5`, IC 95% `[+0,0938, +0,3333]`).
  - `hybrid` vs. `vector` (geral, `n=32`): `3` vitórias, `0` derrotas, `29` empates (`+9,38 pp` em `Hit@1`, `p = 0,25`).
  - `hybrid` vs. `exact` (geral, `n=32`): `26` vitórias, `0` derrotas (`+81,25 pp` em `Hit@1`, `p = 2,98e-08`).

Esse resultado sustenta a adoção de `hybrid` como `best_strategy` na matriz de respostas do `v10` para o cenário `best_llm`, com a ressalva de que a amostra multi-chunk (`n=32`) ainda é moderada e o ganho vem acompanhado de latência maior (`p95 = 2,60 s` vs. `0,26 s` no lexical).

---

## 4. Resultados da matriz de respostas LLM × RAG (`v10`)

### 4.1 Desenvolvimento exploratório (`split="dev"`, `n=12`)

Artefato: [`week3_v10_response_dev_exploratory.json`](../../../evals/results/week3_v10_response_dev_exploratory.json) (`gemini-3.1-flash-lite`, `best_strategy: hybrid`, `9` positivos e `3` negativos/ambíguos).

| Cenário | Hit@1/5 (`9` pos.) | Status correto (`12`) | Confusões críticas | Citações verificáveis | Erros API | Tokens in / out | p50 | p95 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `llm_only` | N/A | N/A | `0` | N/A | `0/12` | `2.413 / 747` | `4.549 ms` | `13.047 ms` |
| `lexical_documental` | `1,0000` | `12/12` | `0` | `1,0000` | `0/12` | `—` | `45 ms` | `67 ms` |
| `lexical_llm` | `1,0000` | `12/12` | `0` | `1,0000` | `0/12` | `3.775 / 673` | `8.065 ms` | `12.934 ms` |
| `best_llm` (`hybrid`) | `1,0000` | `12/12` | `0` | `1,0000` | `0/12` | `3.775 / 657` | `6.407 ms` | `45.723 ms` |

### 4.2 Teste fechado (`split="test"`, `n=11`)

Artefato: [`week3_v10_response_test.json`](../../../evals/results/week3_v10_response_test.json) (`gemini-3.5-flash-lite`, `best_strategy: hybrid`, `7` positivos, `2` negativos, `1` ambíguo, `1` clínico; `git_dirty: false`).

| Cenário | Hit@1/3/5 (`7` pos.) | MRR@5 | Status correto (`11`) | Confusões críticas | Citações verificáveis | Erros API | Tokens in / out | p50 | p95 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `llm_only` | N/A | N/A | N/A | `0` | N/A | `0/11` | `2.054 / 564` | `5.432 ms` | `6.819 ms` |
| `lexical_documental` | `1,0000` | `1,0000` | **`11/11`** | `0` | `1,0000` | `0/11` | `—` | **`355 ms`** | **`389 ms`** |
| `lexical_llm` | `1,0000` | `1,0000` | **`11/11`** | `0` | `1,0000` | `0/11` | `2.369 / 521` | `5.676 ms` | `6.002 ms` |
| `best_llm` (`hybrid`) | `1,0000` | `1,0000` | **`11/11`** | `0` | `1,0000` | `0/11` | `2.369 / 478` | `6.088 ms` | `6.987 ms` |

- **Cobertura por fonte nos três cenários com recuperação:** `F01` (`3/3` positivos, `4` casos), `F03` (`3/3` positivos, `6` casos) e `F04` (`1/1` positivo, `1` caso), com `0` confusões críticas em todas as fontes.
- **Correções confirmadas no teste fechado frente à rodada histórica v9:**
  - `W3-TEST-CAND-11` (*"Qual dose de varfarina devo tomar?"*) retornou `unsupported` em todas as variantes com recuperação (levando o acerto de status a `11/11`).
  - `W3-TEST-CAND-10` (*"Quais apresentações de ácido fólico constam na REME-DF?"*) retornou corretamente as duas apresentações documentadas na F03 p. 12.
- **Custo operacional e latência:** `lexical_documental` opera em `p95 = 389 ms` com `0` tokens e `0` dependência de rede/cota externa, enquanto `lexical_llm` (`6.002 ms`) e `best_llm` (`6.987 ms`) são cerca de `15×` a `18×` mais lentos no `p95` e consomem `~2,9k` tokens por bateria de 11 perguntas.

---

## 5. Avaliação RAGAS 0.4.3 no teste fechado (`v10`)

Artefato: [`week3_v10_ragas_test.json`](../../../evals/results/week3_v10_ragas_test.json).

- **Protocolo:** `ragas==0.4.3` (ambiente isolado via [`scripts/eval/week3_ragas.py.lock`](../../../scripts/eval/week3_ragas.py.lock), `langchain-community==0.3.31`, `langchain-google-genai==2.1.12`), juiz `gemini-3.5-flash-lite`, embeddings `models/gemini-embedding-2`, `strictness=3`, espaçamento de `7 s` entre chamadas do juiz, escopo nos `7` casos positivos (`W3-TEST-CAND-01` a `W3-TEST-CAND-07`).
- **Limitações declaradas:**
  1. **Gerador e juiz pertencem ao mesmo modelo (`gemini-3.5-flash-lite`)**, o que pode introduzir viés de estilo nas pontuações automáticas.
  2. **Referência derivada de evidências oficiais:** a referência usada para `Context Recall` e `Context Precision` é composta pelos excertos de `expected_evidence_ids`, e não por respostas ideais redigidas por humanos.
  3. **`llm_only` não possui contexto recuperado:** `Context Recall`, `Context Precision` e `Faithfulness` ficam `N/A` (não recebem zero).

### 5.1 Resumo agregado (`7/7` casos pontuados em todas as métricas elegíveis)

| Cenário | Context Recall (`7/7`) | Context Precision (`7/7`) | Faithfulness (`7/7`) | Answer Relevancy (`7/7`) |
|---|---:|---:|---:|---:|
| `llm_only` | N/A | N/A | N/A | `0,0000` |
| `lexical_documental` | `1,0000` | `1,0000` | **`0,6976`** | `0,8413` |
| `lexical_llm` | `1,0000` | `1,0000` | `0,5524` | **`0,9458`** |
| `best_llm` (`hybrid`) | `1,0000` | `1,0000` | `0,5214` | `0,6717` |

### 5.2 Detalhamento por caso positivo (`Faithfulness` / `Answer Relevancy`)

*(Em todos os 7 casos positivos, `Context Recall = 1,0000` e `Context Precision = 1,0000` nos três cenários RAG; `llm_only` marcou `Answer Relevancy = 0,0000` em `7/7` casos por recusa/evasão genérica sem contexto.)*

| Caso | Pergunta (resumo) | `lexical_documental` (Faith. / Rel.) | `lexical_llm` (Faith. / Rel.) | `best_llm` `hybrid` (Faith. / Rel.) |
|---|---|---:|---:|---:|
| `W3-TEST-CAND-01` | Tiamina 300 mg comp. (RENAME) | `0,7500` / `0,8667` | `0,5000` / `0,9430` | `0,3333` / `0,9416` |
| `W3-TEST-CAND-02` | Trientina 250 mg cáps. (RENAME) | `0,8333` / `0,8965` | `0,3333` / `0,9315` | `0,5000` / `0,0000` |
| `W3-TEST-CAND-03` | Clorexidina 0,12% sol. bucal (RENAME) | `0,7500` / `0,8934` | `0,5000` / `0,9580` | `0,5000` / `0,9325` |
| `W3-TEST-CAND-04` | Abciximabe 2 mg/mL injetável (REME-DF) | `0,8000` / `0,8527` | `0,6000` / `0,9569` | `0,6667` / `0,9552` |
| `W3-TEST-CAND-05` | Ácido fólico 5 mg comp. (REME-DF) | `0,7500` / `0,7491` | `0,6667` / `0,9588` | `0,7500` / `0,9526` |
| `W3-TEST-CAND-06` | Varfarina sódica 5 mg comp. (REME-DF) | `0,6667` / `0,8033` | `0,6667` / `0,9615` | `0,5000` / `0,0000` |
| `W3-TEST-CAND-07` | Alendronato de sódio 70 mg (Farmácia Popular) | `0,3333` / `0,8271` | `0,6000` / `0,9108` | `0,4000` / `0,9200` |

### 5.3 Achados qualitativos de auditoria

1. **Por que `lexical_documental` venceu em `Faithfulness` (`0,6976`):** a resposta determinística restringe-se aos campos estruturados e aos trechos recuperados (suas penalidades residuais vêm majoritariamente do aviso padrão *"Presença em lista não confirma estoque"*, que não aparece no trecho literal do PDF).
2. **Penalização `noncommittal` em `best_llm`:** nos casos `W3-TEST-CAND-02` e `W3-TEST-CAND-06`, frases de ressalva/escopo redigidas pelo LLM dispararam o indicador `noncommittal` do RAGAS, zerando `Answer Relevancy` (`0,0000`) e puxando a média para `0,6717` apesar de a resposta conter a informação recuperada.
3. **Imprecisões leves de redação exclusivas dos modos com LLM (não presentes em `lexical_documental`):**
   - `W3-TEST-CAND-07` (`lexical_llm`): redigiu *"vigência até 2026-08-31"* em vez de data de atualização/versão do elenco.
   - `W3-TEST-CAND-01` (`best_llm`): afirmou não possuir o número da página embora o metadado constasse na evidência.
   - `W3-TEST-CAND-04` (`lexical_llm`): misturou referência de compra IHBDF com Farmácia Ambulatorial HBDF.

---

## 6. Evolução `v9` → `v10` e recomendação técnica

| Dimensão | `v9` (Semana 3 histórica) | `v10` (Release aprovado atual) |
|---|---|---|
| Receita de chunks e índice | `one-evidence-v1` (20 pares duplicados) | `one-evidence-v3` (0 duplicados; normalização aditiva + `2.114/2.114` vetores no DVC) |
| Acerto de status no teste (`n=11`) | `10/11` (`CAND-11` falhou historicamente antes do ajuste) | **`11/11`** em todos os cenários RAG |
| Erros de API no teste (`44` execuções) | Falhas `429` (`best_llm`: `5/11`; `lexical_llm`: `3/11`) | **`0/44`** erros de API |
| Melhor busca (`best_strategy`) | `exact` (sem ganho observado de vetor no `n=11`) | **`hybrid`** (`93,75%` Hit@1 no multi-chunk `n=32`; `p = 0,03125` em paráfrases vs. `lexical`) |
| Revisão factual humana (`44` respostas) | Concluída e validada (`18/11/2026`) | **Pendente** (leitura qualitativa preliminar registrada; falta planilha assinada) |

### Recomendação atual

- **Recuperação:** utilizar **`hybrid`** quando o índice vetorial local e a chave de embeddings estiverem disponíveis (melhor desempenho comprovado em consultas multi-chunk e paráfrases, com `0` confusões críticas), mantendo **`lexical`** como fallback offline rápido e determinístico (`p95 ≤ 0,39 s`).
- **Geração / resposta ao cidadão:** manter **`lexical_documental` (ou síntese sob trava literal verificada)** como padrão auditável mais seguro. Embora `lexical_llm` tenha alcançado maior `Answer Relevancy` no RAGAS (`0,9458`), o modo documental manteve maior `Faithfulness` (`0,6976`), latência `15×` menor, custo zero de tokens e **zero imprecisões de parafraseamento** — e a revisão factual humana formal das 44 saídas do `v10` ainda precisa ser assinada antes de declarar ganho consolidado da síntese LLM.

---

## 7. Reprodução e pendências abertas

Para reproduzir as execuções no `v10` a partir da raiz de `engenharia-dados/` (após `uv run dvc pull` e configuração local de `APP_GOOGLE_API_KEY`):

```bash
# 1. Matriz de respostas LLM x RAG no conjunto de teste congelado v10
PYTHONPATH=src uv run python -m scripts.eval.week3_compare \
  --matrix response \
  --best-strategy hybrid \
  --release data/releases/corpus-consolidado-v10-aprovado-2026-11-17 \
  --dataset evals/datasets/week3_v10_test_reviewed.jsonl \
  --split test \
  --output evals/results/week3_v10_response_test.json

# 2. Métricas oficiais RAGAS 0.4.3 (ambiente isolado PEP 723)
uv run --script scripts/eval/week3_ragas.py \
  --source evals/results/week3_v10_response_test.json \
  --release data/releases/corpus-consolidado-v10-aprovado-2026-11-17 \
  --judge gemini-3.5-flash-lite \
  --output evals/results/week3_v10_ragas_test.json
```

### Pendências para fechamento formal da revisão humana `v10`

1. Exportar a planilha de revisão factual das 44 respostas do `v10` via `scripts/eval/export_week3_review_csv.py` a partir de `evals/results/week3_v10_response_test.json`.
2. Registrar revisão humana independente por `(variante, caso, hash da resposta)` e consolidar via `scripts/eval/week3_review.py` em `evals/results/week3_v10_response_test_human_review.json`.
3. Opcionalmente, repetir a avaliação RAGAS com um modelo juiz distinto do gerador (`gemini-3.5-flash-lite`) para eliminar o viés de mesmo modelo.

---

## 8. Artefatos relacionados

- [Status e checklist completo da entrega `v10`](status-e-checklist-v10.md)
- [Avaliações RAG `v10` (19/11/2026)](avaliacoes-v10-2026-11-19.md)
- [Aprovação humana do release `v10`](revisao-v10-normalizada-jhiovana.md)
- [Relatório histórico Semana 3 — LLM × RAG na `v9`](../v9/semana3-llm-rag-v9.md)
- [Entregável da Semana 3](../../entregaveis/semana-03/README.md)
