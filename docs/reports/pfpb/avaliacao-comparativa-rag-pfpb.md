# Avaliação Comparativa Formal de Recuperação RAG — PFPB (`pfpb-v1-aprovado-2026-12-01`)

**Objetivo:** registrar a calibração no `dev`, o congelamento do protocolo formal (`pfpb_v1_protocol.json`) e o comparativo oficial entre **`lexical`**, **`vector`** e **`hybrid`** nos splits **`dev` (`46` casos)** e **`test` (`50` casos inéditos)** com o provedor real (`models/gemini-embedding-2` + ChromaDB).

> [!NOTE]
> **Rastreabilidade de gabarito:** os conjuntos formais [`pfpb_v1_dev.jsonl`](../../../evals/datasets/pfpb_v1_dev.jsonl) e [`pfpb_v1_test.jsonl`](../../../evals/datasets/pfpb_v1_test.jsonl) foram adaptados dos rascunhos originais (`pfpb_v1_dev_draft.jsonl` e `pfpb_v1_test_draft.jsonl`), removendo dos positivos os CNPJs suspensos durante a curadoria humana (convertidos em casos explícitos de guarda de exclusão), verificando `100%` dos IDs esperados contra o release Gold aprovado e garantindo `0%` de interseção de grupos, perguntas ou lojas individuais entre `dev` e `test`, sob autorização da revisora **Jhiovana** para fechamento do comparativo formal.

---

## 1. Protocolo Congelado e Ambiente

- **Release Gold avaliado:** `pfpb-v1-aprovado-2026-12-01`
  - `release_fingerprint`: `11a6446e3e6cefc4aa35c9ed84f854ae39db218dce8247a4c4803d1815b36e6b`
  - Contagens: `328` estabelecimentos aprovados (`240` `corrected`, `88` `approved`), `84` suspensos em `exclusions.jsonl`
- **Índice vetorial (`real_provider`):**
  - Diretório: [`data/vectorstore/chroma/pfpb/331cb86a8a2e4ff769163b10/index.json`](../../../data/vectorstore/chroma/pfpb/331cb86a8a2e4ff769163b10/index.json)
  - Modelo e receita: `models/gemini-embedding-2`, `pfpb-cosine-v1`, dimensão `3072`, `328` chunks (`8281` tokens estimados)
- **Protocolo congelado:** [`evals/datasets/pfpb_v1_protocol.json`](../../../evals/datasets/pfpb_v1_protocol.json)
  - `reviewer`: `Jhiovana`
  - `frozen_at_utc`: `2026-12-01T19:54:22.457208+00:00`
  - `dev_sha256`: `349fe19dd8cf09e6c0236a0486c4801031dbd46b5d67c893d6e76fedecd7f37b`
  - `test_sha256`: `f5963633993fbf0cd2e0d3df3c0e1eab3bec64aabd61ffd638bdfbf642e1257d`
  - `parameters`: `min_similarity = 0.75` (calibrado no `dev`), `rrf_k = 60`, `limit = 5`

### Justificativa da calibração no `dev` (`0.65` → `0.75`)
Na etapa pré-congelamento em `dev` ([matriz exploratória](../../../evals/results/pfpb_v1_dev_exploratory_matrix.json)), todas as consultas realistas positivas por Nome Fantasia + RA obtiveram similaridade cosseno entre `0.7607` e `0.8587`, enquanto os nomes fictícios plausíveis inexistentes (`abstention_plausible`) ficaram entre `0.6157` e `0.7340`. Elevar o corte inicial de `0.65` para **`0.75`** aumentou `abstention_accuracy` do `vector` no `dev` de `0.786` para **`1.000`** sem descartar nenhuma consulta realista positiva em `vector` (e melhorando `hybrid` Hit@1 de `0.909` para `0.955` e Recall@5 para `1.000`).

---

## 2. Resultados Oficiais no `dev` Congelado (`46` casos)

Relatório bruto do runner: [`dev-45b11f069f90c6ce`](dev-45b11f069f90c6ce/relatorio.md) (`painel-avaliacao.html`, `matrix.json`).

| Estratégia | Hit@1 (`22`) | Hit@3 (`22`) | MRR@5 | Recall@5 | Filter Acc. | Structured Acc. | Abstention Acc. (`14`) | Status Acc. (`46`) | Latência p50 | Latência p95 | Tokens médios est. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`lexical` (`BM25`)** | **0.955** (`21/22`) | **1.000** (`22/22`) | **0.970** | **1.000** | 1.000 | 1.000 | 0.714 (`10/14`) | **0.913** (`42/46`) | **6.0 ms** | **12.4 ms** | 736.0 |
| **`vector` (`ChromaDB`)** | 0.409 (`9/22`) | 0.455 (`10/22`) | 0.432 | 0.455 | 1.000 | 1.000 | **1.000** (`14/14`) | 0.761 (`35/46`) | 390.6 ms | 569.2 ms | 318.5 |
| **`hybrid` (`RRF`)** | **0.955** (`21/22`) | 0.955 (`21/22`) | 0.964 | **1.000** | 1.000 | 1.000 | 0.714 (`10/14`) | **0.913** (`42/46`) | 387.2 ms | 598.8 ms | 735.8 |

*(Observação: `failures = 0`, `leaks = 0` nas três estratégias.)*

---

## 3. Resultados Oficiais no `test` Congelado (`50` casos inéditos)

Relatório bruto do runner: [`test-353c7a207d555e89`](test-353c7a207d555e89/relatorio.md) (`painel-avaliacao.html`, `matrix.json`).  
Composição dos `50` casos inéditos: `11` `ranked` + `11` `exact_id` válidos do `test_draft`, `3` guardas de exclusão dos CNPJs suspensos no `test_draft`, `6` buscas por Nome Fantasia curado, `5` variações/typos, `3` buscas de rede com pré-filtro por RA (`DROGARIA ROSARIO` em Brazlândia, Planaltina e Gama), `2` operações estruturadas (`Ceilândia`, `36` farmácias), `5` guardrails negativos originais e `4` nomes fictícios plausíveis inéditos (`abstention_plausible`).

| Estratégia | Hit@1 (`25`) | Hit@3 (`25`) | MRR@5 | Recall@5 | Filter Acc. | Structured Acc. | Abstention Acc. (`12`) | Status Acc. (`50`) | Latência p50 | Latência p95 | Tokens médios est. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`lexical` (`BM25`)** | **1.000** (`25/25`) | **1.000** | **1.000** | **1.000** | 1.000 | 1.000 | 0.667 (`8/12`) | **0.920** (`46/50`) | **6.4 ms** | **12.5 ms** | 775.4 |
| **`vector` (`ChromaDB`)** | 0.440 (`11/25`) | 0.480 (`12/25`) | 0.460 | 0.480 | 1.000 | 1.000 | **1.000** (`12/12`) | 0.740 (`37/50`) | 379.8 ms | 588.5 ms | 313.3 |
| **`hybrid` (`RRF`)** | **1.000** (`25/25`) | **1.000** | **1.000** | **1.000** | 1.000 | 1.000 | 0.667 (`8/12`) | **0.920** (`46/50`) | 371.0 ms | 581.0 ms | 794.7 |

### Desempenho por categoria no `test` (`50` casos)

| Categoria (`slice`) | Casos | `lexical` | `vector` (`0.75`) | `hybrid` (`0.75`) |
|---|---:|---|---|---|
| `draft_valid` (endereços da planilha + CNPJs) | 22 | Hit@1 `1.000`, Status `1.000` | Hit@1 `0.000`, Recall@5 `0.091`, Status `0.545` | Hit@1 `1.000`, Status `1.000` |
| `natural_fantasy` (Nome Fantasia curado + RA) | 6 | Hit@1 `1.000`, Recall@5 `1.000` | **Hit@1 `1.000`**, Recall@5 `1.000` | Hit@1 `1.000`, Recall@5 `1.000` |
| `typo_and_variation` (erros/variações lexicais) | 5 | Hit@1 `1.000`, Recall@5 `1.000` | **Hit@1 `1.000`**, Recall@5 `1.000` | Hit@1 `1.000`, Recall@5 `1.000` |
| `prefilter_ra` (`DROGARIA ROSARIO` + RA `where`) | 3 | Hit@1 `1.000`, Filter `1.000` | Hit@1 `0.000` (< `0.75`), Filter `1.000` | Hit@1 `1.000`, Filter `1.000` |
| `structured_ops` (listagem/contagem `Ceilândia` `36`) | 2 | Acc `1.000` | Acc `1.000` | Acc `1.000` |
| `exclusion_guard` (`3` suspensos do `test_draft`) | 3 | Abst `1.000`, Leaks `0` | Abst `1.000`, Leaks `0` | Abst `1.000`, Leaks `0` |
| `abstention_guard` (estoque, proximidade, CEP, gibberish) | 5 | Abst `1.000` | Abst `1.000` | Abst `1.000` |
| `abstention_plausible` (nomes fictícios plausíveis) | 4 | Abst `0.000` (`0/4`) | **Abst `1.000` (`4/4`)** | Abst `0.000` (`0/4`) |

---

## 4. Conclusões Finais Baseadas nas Evidências (`dev` + `test`)

1. **Generalização consistente:** o corte calibrado no `dev` (`min_similarity = 0.75`) manteve no `test` **`100%` de acerto em abstenções plausíveis pelo vetor (`4/4`)** e **`100%` em consultas por Nome Fantasia e variações no `vector`**, sem overfitting.
2. **Empate técnico em qualidade entre `lexical` e `hybrid` no `test` (`Hit@1 = 1.000`, `MRR@5 = 1.000`, `Status Acc = 0.920`, `Abst = 0.667`):** o `lexical` atingiu exatamente as mesmas métricas de qualidade do `hybrid` no conjunto de teste, porém com latência mediana **`~58×` menor (`6.4 ms` vs `371.0 ms`)**, `0` consumo de cota Gemini e nenhuma dependência de rede.
3. **Quando o `vector` puro falha:** em códigos curtos de endereço do DF (`QUADRA CL 103`, `SETOR QNH AREA ESPECIAL 4`) e buscas curtas de rede com pré-filtro (`DROGARIA ROSARIO`), a similaridade cosseno fica abaixo de `0.75`, derrubando `Hit@1` para `0.440` no `test` e `0.409` no `dev`.
4. **Decisão recomendada mantida:** **`APP_PFPB_STRATEGY=lexical` permanece como padrão oficial recomendado** para produção e chat PFPB, enquanto `hybrid` (`min_similarity = 0.75`) fica indexado e validado como opção configurável quando houver necessidade de tolerância extra a nomes compostos separados (observada no caso `farma bela` do `dev`).
5. **Próxima melhoria sugerida fora desta entrega:** tratar termos genéricos (`drogaria`, `farmacia`, `avenida`, `quadra`, nome isolado de RA sem match de estabelecimento) no `BM25` para elevar a acurácia de abstenção em nomes fictícios plausíveis (`0/4` atualmente em `lexical`/`hybrid`).

---

## 5. Artefatos do Benchmark Formal

- Conjuntos congelados: [`evals/datasets/pfpb_v1_dev.jsonl`](../../../evals/datasets/pfpb_v1_dev.jsonl) (`46` casos) e [`evals/datasets/pfpb_v1_test.jsonl`](../../../evals/datasets/pfpb_v1_test.jsonl) (`50` casos)
- Protocolo congelado: [`evals/datasets/pfpb_v1_protocol.json`](../../../evals/datasets/pfpb_v1_protocol.json)
- Matriz consolidada JSON: [`evals/results/pfpb_v1_matrix.json`](../../../evals/results/pfpb_v1_matrix.json)
- Diretórios oficiais gerados pelo runner:
  - [`docs/reports/pfpb/dev-45b11f069f90c6ce/`](dev-45b11f069f90c6ce/painel-avaliacao.html) ([`relatorio.md`](dev-45b11f069f90c6ce/relatorio.md), [`matrix.json`](dev-45b11f069f90c6ce/matrix.json))
  - [`docs/reports/pfpb/test-353c7a207d555e89/`](test-353c7a207d555e89/painel-avaliacao.html) ([`relatorio.md`](test-353c7a207d555e89/relatorio.md), [`matrix.json`](test-353c7a207d555e89/matrix.json))
