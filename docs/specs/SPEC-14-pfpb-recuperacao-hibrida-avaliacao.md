# SPEC-14 — Recuperação PFPB: Busca Lexical, Vetorial, Híbrida e Avaliação Comparativa

**Objetivo:** especificar a camada de recuperação PFPB no `engenharia-dados` (estratégias lexical, vetorial no ChromaDB e híbrida via RRF), filtros prévios ao ranking, regras de listagem/proximidade/abstenção, contrato independente de HTTP, integração ao chat existente e benchmark comparativo `dev`/`test` congelado.

**Escopo e limites:**
- Toda a implementação, vetorização, integração ao chat e benchmark comparativo fica no **`engenharia-dados`**, operando exclusivamente sobre releases Gold aprovados pela [SPEC-13](SPEC-13-pfpb-ingestao-atualizacao-curadoria-releases.md).
- A vetorização utiliza a API de embeddings configurada para os complementares (`models/gemini-embedding-2` via `rag.core.providers.google_embeddings` / `rag.core.config.get_settings()`).
- O contrato público de consulta e as evidências do benchmark destinam-se também ao consumo futuro pelo colega responsável pela portação ao `development/backend` (fora desta etapa).

---

## 1. Estratégias de Recuperação e Pré-Filtragem Vetorial

As três estratégias operam sobre **o mesmo release Gold aprovado** (`establishments.jsonl` + `chunks.jsonl` validados por `release.json`):

| Estratégia | Mecanismo | Índice / Fonte |
|---|---|---|
| **Lexical** *(padrão inicial)* | BM25 (IDF positivo em tokens PT-BR normalizados) sobre `chunks.jsonl` | Índice em memória reconstruível |
| **Vetorial** | Similaridade de embeddings (`models/gemini-embedding-2`) | ChromaDB em `data/vectorstore/chroma/pfpb/<release_fingerprint>/` |
| **Híbrida** | Combinação BM25 + Vetorial por **RRF** (`k = 60` inicial, como na [SPEC-11](SPEC-11-complementares-medallion-airflow-chromadb.md)) | BM25 em memória + ChromaDB |

### 1.1 Contratos de metadados, pré-filtro real e erro explícito

- **Metadados padronizados com a SPEC-13:** cada documento indexado no ChromaDB grava `establishment_id`, `chunk_sha256`, `ra_canonica`, `subarea`, `cep_digits`, `cnpj_digits`, `coord_precision`, `coord_verified`, `review_status` e `release_version`.
- **Filtros explícitos anteriores ao ranking:** filtros de `cnpj_digits`, `ra_canonica` e `cep_digits` restringem o conjunto elegível **antes** da seleção `top_k`:
  - No BM25, o score é computado somente sobre os chunks elegíveis.
  - No ChromaDB, o candidato vetorial **deve respeitar o conjunto elegível antes da seleção `top_k`** (usando filtro `where` nativo no ChromaDB ou restrição equivalente ao subconjunto elegível antes do ranking); **pós-filtrar resultados globais não atende ao requisito**.
  - Similaridade lexical ou vetorial **nunca relaxa filtros explícitos**.
- **RA desconhecida (`ra_canonica = null`):** um estabelecimento com `ra_canonica = null` **permanece fora do filtro de uma RA específica**, mas continua pesquisável e retornável por busca de **nome ou endereço** quando esse filtro de RA não estiver ativo.
- **Indisponibilidade/incompatibilidade do índice vetorial:** estratégias `vector` e `hybrid` exigem índice ChromaDB compatível com o `release_fingerprint`, modelo e dimensão configurados (`index.json`). Qualquer ausência ou divergência gera **erro explícito**, **sem fallback silencioso para lexical**.

---

## 2. Listagens, Contagens, Proximidade e Abstenção

### 2.1 Consultas estruturadas com paginação

- Consultas de **identificação exata** (ex.: CNPJ), **listagem** (ex.: farmácias em uma RA ou CEP) ou **contagem** consultam diretamente `establishments.jsonl` após os filtros aplicáveis, utilizando **paginação explícita (`limit`, `offset`, `has_more`, `next_offset`)**.
- **Chat com seleção e continuidade:** nessas consultas, o chat apresenta uma seleção legível (ex.: até 5 itens por página) acompanhada do **`total_filtered` exato** e **indicação clara de continuidade** para consultar os próximos registros, sem confundir uma página com a lista completa.
- Para buscas ranqueadas abertas, o padrão de contexto recuperado é de **até 5 estabelecimentos (`top_k = 5`)**, contendo somente os registros recuperados e a proveniência necessária, com medição separada de tokens (identificando estimativas).

### 2.2 Proximidade e coordenadas verificadas

- Afirmações ou ordenação por **proximidade** exigem simultaneamente:
  1. **Localização informada na consulta** (CEP, RA ou coordenadas do usuário); e
  2. **Coordenadas verificadas com precisão adequada** nos registros candidatos (`coord_verified = true` e `coord_precision` em `{"oficial", "geocoded_address"}`).
- Sem localização na consulta → retornar `missing_location`.
- Sem cobertura suficiente de coordenadas verificadas (ex.: `latitude/longitude = null`, `coord_verified = false` ou `coord_precision = "geocoded_cep"`) → retornar `unavailable_info` (ou listar a RA explicitando que **não há coordenadas verificadas para indicar a mais próxima**).

### 2.3 Abstenção para termos inexistentes

- Um **termo inexistente** (ex.: nome comercial ou logradouro inexistente no cadastro) **não deve retornar um estabelecimento apenas porque o vetor sempre encontra um vizinho mais próximo**.
- Critérios de abstenção (limiar mínimo de similaridade vetorial / cobertura de tokens relevantes / combinação BM25) devem ser **calibrados exclusivamente no split `dev`** antes do congelamento do `test`.
- Estados obrigatórios separados: `matched`, `no_results`, `ambiguous_query`, `missing_location`, `unavailable_info` e `index_error` (para erro explícito de índice vetorial).

---

## 3. Contrato Independente de HTTP e Roteamento no Chat

### 3.1 Exemplos de contrato (`PFPBQueryRequest` e `PFPBQueryResult`)

**Entrada (`PFPBQueryRequest`):**
```json
{
  "query": "Drogaria Rosário em Taguatinga",
  "strategy": "lexical",
  "filters": {
    "cnpj_digits": null,
    "ra_canonica": "Taguatinga",
    "cep_digits": null
  },
  "top_k": 5,
  "offset": 0,
  "limit": 5,
  "user_location": null
}
```

**Saída (`PFPBQueryResult`):**
```json
{
  "status": "matched",
  "query_mode": "ranked",
  "strategy": "lexical",
  "filters_applied": {
    "cnpj_digits": null,
    "ra_canonica": "Taguatinga",
    "cep_digits": null
  },
  "total_filtered": 49,
  "pagination": {
    "offset": 0,
    "limit": 5,
    "returned": 5,
    "has_more": true,
    "next_offset": 5
  },
  "records": [
    {
      "establishment_id": "pfpb-00447821001142-9f3a1c8b20",
      "cnpj_digits": "00447821001142",
      "pharmacy_name": "DROGARIA ROSARIO S/A",
      "address": "ST QNH AREA ESPECIAL 4, SN",
      "bairro_original": "TAGUATINGA NORTE (TAGUATINGA)",
      "ra_canonica": "Taguatinga",
      "subarea": "Taguatinga Norte",
      "ra_resolution_method": "alias_table",
      "ra_resolution_rule_ref": "df_ra_aliases_v1#taguatinga_norte",
      "cep_digits": null,
      "cep": null,
      "phone": null,
      "latitude": null,
      "longitude": null,
      "coord_precision": null,
      "coord_source": null,
      "coord_collected_at_utc": null,
      "coord_verified": false,
      "google_maps_url": "https://www.google.com/maps/search/?api=1&query=...",
      "active": null,
      "score": 4.821,
      "provenance": {
        "source_url": "https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular/publicacoes/farmacias_credenciadas_pfpb_atualizada.xlsx/@@download/file",
        "sheet_name": "Farmácias Cadastradas",
        "source_row": 12451,
        "source_declared_updated_at": "2026-06-01"
      }
    }
  ],
  "release": {
    "release_version": "pfpb-v1-aprovado-2026-12-01",
    "release_fingerprint": "...",
    "xlsx_sha256": "a681fb30e448a95ea86c81f8efbe00124d7bdf2bb22a2d7e0a1d3d1577f24670",
    "canonical_dataset_sha256": "..."
  },
  "provenance": {
    "stock_realtime": false,
    "coordinates_verified": false,
    "note": "Presença na lista indica credenciamento na versão consultada; não comprova operação ativa nem estoque."
  },
  "token_usage": {
    "context_tokens": 215,
    "estimated": true,
    "method": "heuristic_chars_div_4"
  }
}
```

### 3.2 Roteamento no chat do `engenharia-dados`

O orquestrador de chat (`src/rag/consolidated/chat.py`) deve separar com precisão os quatro escopos:

1. **Endereços e estabelecimentos PFPB:** aciona `search_pfpb` sobre o release Gold aprovado do PFPB.
2. **Regras e documentos necessários** *(como funciona, quem tem direito, receitas, procuração, prazos)*: vai para os **complementares** (`search_complementary`, [SPEC-11](SPEC-11-complementares-medallion-airflow-chromadb.md)).
3. **Presença de medicamentos no elenco:** usa o **catálogo documental já existente** em `engenharia-dados` (`ConsolidatedRelease` / `rag.consolidated.search` / `catalog.py`).
4. **Perguntas combinadas** *(ex.: "Quais documentos preciso para pegar losartana na Farmácia Popular e onde tem em Ceilândia?")*: consulta os motores pertinentes mantendo **referências, escopos e datas distintos** em blocos separados.
5. **Estoque em drogarias privadas:** responde explicitamente que o cadastro PFPB informa apenas credenciamento e endereços, **não comprova estoque nem operação ativa**.

---

## 4. Benchmark Comparativo (`dev` / `test` congelado)

### 4.1 Conjuntos separados e divisão congelada

- Manter divisão **`dev` e `test` congelada** antes da comparação final (ex.: `evals/datasets/pfpb_v1_dev.jsonl` e `evals/datasets/pfpb_v1_test.jsonl`), com calibração de parâmetros e limiares de abstenção **somente no `dev`**.
- Estruturar o benchmark em **três conjuntos explícitos**:
  1. **Ranking:** nomes, endereços do DF, abreviações (`Q`, `ST`, `CL`, `QNH`, `S/N`, `DROG`, `LTDA`), acentos, homônimos e estabelecimentos com `ra_canonica = null` encontrados por nome/endereço.
  2. **Operações estruturadas:** listagens paginadas, contagens exatas por RA/CEP, identificação por CNPJ e filtros prévios combinados (incluindo verificação de pré-filtro vetorial no ChromaDB antes do `top_k`).
  3. **Abstenção e guardrails:** termos inexistentes (que o vetor não deve preencher com vizinhos), consultas ambíguas, falta de localização, proximidade com coordenada aproximada/ausente, pedidos de estoque em drogaria privada e tentativa de acesso a registros `pending`/`suspended`/`rejected`.

### 4.2 Métricas, rigor real × simulado e entregáveis

- **Métricas:** `Hit@1`, `Hit@3`, `MRR@5`, `Recall@5` (ranking); completude e exatidão de contagem (estruturadas); precisão dos filtros (`100%`); acurácia de abstenção por classe e zero vazamentos; **latência** (`p50`/`p95`), **tokens indexados × tokens do contexto** (separados, marcando estimativas), modelo/configuração e custos da API.
- **Real × simulado:** testes offline em CI podem usar embeddings determinísticos simulados para validar filtros e contratos; **a avaliação comparativa oficial exige execução real com o provedor configurado (`models/gemini-embedding-2` no ChromaDB)**. Proibido usar métricas simuladas para afirmar qualidade semântica.
- **Entregáveis:** JSON de resultados (`evals/results/pfpb_v1_matrix.json`), **relatório Markdown** comparativo e **painel HTML comparativo** seguindo a [SPEC-12](SPEC-12-design-system-paineis-hitl.md). A estratégia **`lexical` inicia como padrão**; nenhuma superioridade vetorial é presumida.

---

## 5. Sequência de Entrega e Critérios de Aceite

### Sequência oficial de execução

1. Consolidar `SPEC-13` e `SPEC-14` e seus exemplos de contrato.
2. Implementar normalização, JSONL candidato e painel HTML conforme [SPEC-12](SPEC-12-design-system-paineis-hitl.md).
3. Após **revisão humana efetiva** (sem decisões assinadas automaticamente), publicar o release Gold imutável.
4. Construir BM25 e ChromaDB (`models/gemini-embedding-2`) e executar o benchmark comparativo `lexical` / `vector` / `hybrid` nos splits congelados.
5. Integrar ao chat do `engenharia-dados` e entregar o pacote, contrato e evidências para o colega responsável pelo `development`.

### Cenários de teste obrigatórios (SPEC-13 + SPEC-14)

- [ ] **RA ambígua** (`ra_canonica = null`, sem adivinhação; fora do filtro de RA, mas recuperável por nome/endereço).
- [ ] **CEP ausente** (`cep: null`, `cep_digits: null`, sem centroide disfarçado).
- [ ] **Coordenada aproximada** (`geocoded_cep` / `coord_verified: false` bloqueando afirmação de proximidade exata).
- [ ] **Mudança de endereço** com mesmo CNPJ (`possible_continuity` sem reassociação silenciosa).
- [ ] **Alteração apenas de proveniência/data** (`metadata_only_update` distinta de `xlsx_formatting_only`).
- [ ] **Reordenação de linhas** no XLSX (preservando `record_cadastral_sha256` e decisões aprovadas).
- [ ] **Falhas de coleta / HTTP 403 / XLSX inválido** preservando o último release aprovado.
- [ ] **Invalidação de revisão** quando há mudança cadastral real no registro.
- [ ] **Filtros vetoriais aplicados antes do `top_k`** no ChromaDB (sem pós-filtragem global) e **erro explícito** quando índice vetorial estiver ausente/incompatível.
- [ ] **Ausência de resultados** em termo inexistente (abstenção real no vetorial/híbrido, sem forçar vizinho mais próximo).


## 6. Contrato operacional consolidado

**Estado:** motores e CLI implementados, integração aditiva ao chat disponível por configuração. Índice e comparação oficiais do lote real aguardam Gold humano. Testes com embeddings sintéticos não medem qualidade semântica.

- API Python: `rag.pfpb.search.search_pfpb(question, release, strategy, index, filters, mode, limit=5, offset=0, min_similarity=0.65, rrf_k=60)`. Os argumentos após `release` são nomeados. `Release.load` rejeita manifesto/chunks adulterados e entidades sem status aprovado.
- Filtros: `cnpj_digits`, `ra_canonica`, `cep_digits` e `subarea` opcional; RA null não satisfaz nenhuma RA específica, mas continua elegível sem filtro territorial. Subáreas não são RAs. No ChromaDB, a cláusula `where` restringe IDs elegíveis **antes** da seleção vetorial; pós-filtrar um top-k global é proibido.
- Modos: `ranked`, `listing`, `count`, `exact_id`, `nearby`, `contact`. Identificação/listagem/contagem são estruturadas, sem exigir embeddings. `total_filtered` conta elegíveis; `total_matches` conta correspondências recuperadas. `next_offset` pagina listagens; contexto do chat contém até cinco fichas, com total e continuidade explícitos.
- Origem/precisão seguem SPEC-13. A versão inicial não calcula distância: `nearby` retorna `missing_location` sem região e `unavailable_info` quando não há capacidade comprovada de proximidade. Coordenadas oficiais não bastam sem verificação. Não declarar uma unidade mais próxima entre todos os cadastros quando parte da cobertura não tem coordenadas adequadas.
- Similaridade: coleção com distância cosseno. `min_similarity=0.65` é valor inicial **não calibrado**; usar dev para escolher e congelar no protocolo. BM25 exige termos com score positivo; vetorial exige limiar, e híbrida aplica o limiar ao braço vetorial antes de RRF. Similaridade não comprova identidade. Erros de índice/modelo são explícitos.
- Resposta efetiva inclui `status`, `query_mode`, `strategy`, `filters_applied`, `total_filtered`, `total_matches`, `records`, `next_offset`, `context`, `release`, `stock_realtime=false`, `token_usage`. `release` contém o manifesto íntegro; a proveniência por ficha está em `source`. Scores não são probabilidades nem comparáveis numericamente entre estratégias.
- O chat lê `APP_PFPB_RELEASE_DIR`, `APP_PFPB_STRATEGY` e, para ranking vetorial/híbrido, `APP_PFPB_INDEX_DIR`. Documentação/regras combinadas usam os complementares com canal PFPB. Presença de medicamentos no **elenco** continua no catálogo documental consolidado F04; cadastro de drogarias não contém relação de estoque ou disponibilidade.

### 6.1 Protocolo comparativo

Benchmark separado por `mode`: ranking mede Hit@1/3, MRR@5 e Recall@5; listagens percorrem todas as páginas e contagens conferem o total; abstenções verificam status separadamente. Os resultados estruturados não entram nas médias de ranking. Casos incluem `case_id`, `question`, `mode`, `filters`, `expected_status`, `expected_ids`, `group`, `review_status`.

Os rascunhos são revisados por humanos antes do congelamento. Grupos não podem atravessar dev/test. O comando `freeze` exige rótulos approved, revisor e hashes; parâmetros são congelados no protocolo. Para ajustes no desenvolvimento, criar protocolo versionado e executar somente split dev; congelar a versão final antes de usar test. Mudanças de modelo ou parâmetros exigem nova versão explícita do experimento.

A avaliação oficial usa o mesmo release/modelo/parâmetros/casos nas três estratégias e valida os hashes dos splits. O runner gera resultados em diretórios novos identificados por execução, contabiliza falhas no denominador e preserva diagnóstico. Latência: uma execução por caso, sem cache de consulta; p50/p95 descritivos, sem alegação estatística de superioridade. Tokens são estimados e custos monetários não são inventados. Construção do índice registra chamadas de embeddings e reuso; o relatório registra modelo, dimensão e configuração. Detalhes operacionais no [Guia PFPB](../guias/guia-pfpb.md).

Subáreas explícitas no chat (por exemplo, Asa Sul) aplicam RA canônica mais filtro exato de subárea; não podem ampliar silenciosamente a consulta a todo o DF. A resolução usa o vocabulário, inclusive RAs sem registros, para retornar no_results em vez de ignorar um filtro territorial.


## 7. Snapshot de outubro e contatos revisados

O lote candidato corrente passou a 412 registros de 2026-10-02; junho e seus índices/casos são históricos. Gold e benchmark continuam bloqueados até revisão humana. Campos `phone`, `google_maps_url` e `google_maps_url_kind` vêm do cadastro efetivo revisado, preservando edições manuais na publicação e consulta. URL Maps não equivale a coordenada verificada e não habilita proximidade. A origem do anexo foi confirmada por SHA-256 idêntico ao download oficial. `source_url` identifica o arquivo; `source_page_url` identifica a publicação; `source_kind=official_download`. Para anexos futuros sem correspondência demonstrada, preservar `source_url=null` e o nome do arquivo. Os casos rascunho devem apontar para IDs do snapshot atual e permanecer pending até conferência.


### Página oficial e arquivo associado

- Publicação: [lista de participantes](https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular/publicacoes/farmacias-participante-do-programa-farmacia-popular/view).
- Download resolvido a partir dessa página: [planilha XLSX](https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular/publicacoes/farmacias-participante-do-programa-farmacia-popular/@@download/file).
- O arquivo oficial é idêntico ao anexo de outubro (SHA-256 `52296daad7912c7279fec38bdab66d375332aafdbff31c011dd364e95b30f344`).
- `check-update` consulta a publicação e resolve seu único link XLSX de domínio oficial; ausência ou ambiguidade bloqueia a atualização. Depois compara hash e data interna, preservando o bloqueio de regressão.
- A data de edição da página (11/11/2026 nesta verificação) é distinta da data declarada na planilha (02/10/2026). Não alterar a referência temporal dos dados com base apenas na edição do HTML.
