# SPEC-13 — Cadastro PFPB: Ingestão Local, Atualização, Curadoria HTML e Releases JSONL


**Lote candidato atual (30/11/2026):** arquivo fornecido pela usuária `Farmacias participantes do PFPB - 02.10.2026.xlsx`, data interna **2026-10-02**, **412 registros DF**. SHA-256 `52296daad7912c7279fec38bdab66d375332aafdbff31c011dd364e95b30f344`. A origem foi confirmada por igualdade binária com o download oficial: `source_kind=official_download`, `source_url` para o download e `source_page_url` para a página de publicação. Junho permanece como snapshot histórico. **Jhiovana** é o nome padrão editável da revisora, sem assinatura ou decisão automática.

**Objetivo:** especificar o fluxo completo no `engenharia-dados` para ingestão local, normalização territorial, validação cadastral, rotina manual de atualização, curadoria humana em painel HTML (padrão [SPEC-12](SPEC-12-design-system-paineis-hitl.md)) e publicação de releases JSONL imutáveis dos estabelecimentos do Distrito Federal credenciados ao Programa Farmácia Popular do Brasil (PFPB).

**Escopo e limites:**
- Toda a implementação de ingestão, curadoria, releases JSONL, índices e avaliação fica no **`engenharia-dados`**.
- Scripts de coleta, planilhas brutas e caches de enriquecimento permanecem isolados em `pfpb_scraping_local/`.
- A portação para **`development/backend`** será conduzida por outro colega após aprovação humana e entrega do contrato e das evidências; fica **fora desta etapa**.

---

## 1. Fluxo Ponta a Ponta e Evidência do Lote Inicial

```text
Planilha oficial local (pfpb_scraping_local/raw/primary.xlsx)
  │
  ▼  normalização + aliases territoriais + validação cadastral + 3 hashes + diff
Candidatos JSONL (data/curation/pfpb/candidates.jsonl) — todos pendentes de revisão
  │
  ▼  painel visual HITL Split-View (SPEC-12 / scripts/_panel_theme.py)
Decisões humanas assinadas (data/curation/pfpb/decisoes-revisao.json)
  │
  ▼  Gate Gold (0 pendências, aprovação humana efetiva, hashes íntegros)
Release Gold imutável (data/releases/pfpb-v<N>-aprovado-<YYYY-MM-DD>/)
  ├── establishments.jsonl
  ├── chunks.jsonl
  ├── release.json
  ├── domain_review.json
  └── exclusions.jsonl
  │
  ▼  índices derivados e reconstruíveis (SPEC-14)
BM25 em memória + ChromaDB (data/vectorstore/chroma/pfpb/<release_fingerprint>/)
```

### 1.1 Evidência observada no lote inicial (snapshot de referência)

Os números abaixo registram o estado **observado neste snapshot inicial** para rastreabilidade, **sem fixar `419` como requisito ou expectativa rígida para futuras coletas**:

- **Arquivo local inspecionado:** `pfpb_scraping_local/raw/primary.xlsx` (aba `"Farmácias Cadastradas"`, cabeçalho na linha `13`, colunas `B` a `I`).
- **Hash binário do XLSX (`xlsx_sha256`):** `a681fb30e448a95ea86c81f8efbe00124d7bdf2bb22a2d7e0a1d3d1577f24670`.
- **Atualização declarada na planilha:** `01/06/2026` (`2026-06-01`).
- **Candidato preliminar (`pfpb_scraping_local/df_pfpb_pharmacies_candidato.json`):** `419` registros do DF deduplicados por `(cnpj_digits, endereço normalizado)`, sem CEP (`0/419`), sem telefone (`0/419`) e sem coordenadas verificadas (`0/419`); **todos pendentes de revisão humana** (`review_status = "pending"`), sem aprovação automática.

### 1.2 Isolamento de `pfpb_scraping_local` e separação de CNES/UBS

- **Isolamento:** `pipeline.py`, `fetch_pfpb_details.py`, `inspect_sources.py`, `validate.py`, `evaluate_cnes.py`, `raw/` e `cache/` permanecem em `pfpb_scraping_local/`. A planilha XLSX não é consultada diretamente durante perguntas do usuário; os índices em memória, BM25 e ChromaDB são sempre **derivados e reconstruíveis** a partir do release aprovado.
- **Conjunto CNES das UBS separado:** o cruzamento CNES para UBS (`pfpb_scraping_local/evaluate_cnes.py`, `cache/cnes_evaluation.json`, `cache/ubs_enrichment_candidates.json`) constitui um conjunto distinto, **sem misturar contatos, CEPs ou telefones de UBS aos cadastros de drogarias privadas do PFPB**.

---

## 2. Contrato Cadastral, Normalização Territorial e Validação

### 2.1 Identidade individual e rastreabilidade

- Cada estabelecimento é uma entidade individual identificada por **CNPJ (14 dígitos)** + **endereço normalizado** (ex.: `pfpb-<cnpj14>-<sha256_prefix_endereco>`), sem colapsar filiais do mesmo CNPJ em endereços diferentes.
- Todo registro preserva a origem tabular: `sheet_name`, `source_row`, `source_url`, `source_declared_updated_at`, `source_collected_at_utc` e `xlsx_sha256`.

### 2.2 Campos canônicos do contrato cadastral (consistentes com a SPEC-14)

| Campo | Tipo | Definição e Regra |
|---|---|---|
| `establishment_id` | `string` | Identificador determinístico baseado em `cnpj_digits` + endereço normalizado |
| `cnpj_digits` | `string` | 14 dígitos numéricos validados (ou sinalizado em `inconsistencies` se inválido) |
| `pharmacy_name` | `string` | Nome cadastrado na planilha oficial (não presumir nome fantasia) |
| `address` | `string` | Endereço normalizado preservando conteúdo oficial |
| `bairro_original` | `string` | Valor literal da coluna `BAIRRO` na fonte |
| `ra_canonica` | `string \| null` | RA oficial do DF normalizada pela tabela de aliases, ou `null` quando desconhecida/ambígua |
| `subarea` | `string \| null` | Subdivisão territorial quando identificada (ex.: `"Asa Norte"`, `"Asa Sul"` em Plano Piloto; `null` se inexistente) |
| `ra_resolution_method` | `string` | Método aplicado: `"alias_table"`, `"address_rule"`, `"cep_reference"`, `"human_correction"` ou `"unresolved"` |
| `ra_resolution_rule_ref` | `string \| null` | Identificador versionado da regra/tabela usada (ex.: `"df_ra_aliases_v1#asa_norte"`) |
| `cep_digits` | `string \| null` | Exatamente 8 dígitos (`^\d{8}$`) ou `null` |
| `cep` | `string \| null` | Representação formatada (`XXXXX-XXX`) quando `cep_digits` existir, ou `null` |
| `phone` | `string \| null` | Telefone validado com origem/data, ou `null` |
| `latitude` / `longitude` | `number \| null` | Coordenadas finitas dentro do DF, ou `null` |
| `coord_precision` | `string \| null` | Enum estrito: `"oficial"`, `"geocoded_address"`, `"geocoded_cep"` ou `null` |
| `coord_source` | `string \| null` | Fonte da coordenada (ex.: `"planilha_oficial"`, `"nominatim"`, `"cnes"`) ou `null` |
| `coord_collected_at_utc` | `string \| null` | Data/hora UTC da coleta da coordenada, ou `null` |
| `coord_verified` | `boolean` | Indica se a coordenada passou por conferência humana/documental (`false` por padrão; inclusive coordenadas oficiais exigem conferência antes de `true`) |
| `google_maps_url` | `string` | Usa `latitude,longitude` apenas quando `coord_verified = true` e `coord_precision` em `{"oficial", "geocoded_address"}`; caso contrário, usa busca textual codificada |
| `active` | `boolean \| null` | `null` por padrão; presença na lista indica credenciamento na versão consultada e **não comprova operação ativa nem estoque** |

### 2.3 Regras de normalização territorial (aliases, subáreas e CEP)

- A normalização territorial usa uma **tabela versionada de aliases** (ex.: `data/curation/pfpb/df_ra_aliases_v1.json`) referenciada em `ra_resolution_rule_ref`.
- **Proibido adivinhar RA:** bairro genérico ou ambíguo (ex.: `"NORTE"`, `"SETOR TRADICIONAL"`, `"SETOR HABITACIONAL TORORO (SAN"` ou abreviação ambígua sem contexto inequívoco) recebe **`ra_canonica = null`**, `ra_resolution_method = "unresolved"` e flag de inconsistência para decisão humana no painel.
- Subdivisões como **Asa Norte** e **Asa Sul** são registradas em `subarea` (mantendo a `ra_canonica` conforme a tabela oficial do DF, ex.: `"Plano Piloto"` com `subarea: "Asa Norte"`).
- **CEP para sugerir RA:** permitido apenas mediante **referência territorial documentada** (`ra_resolution_method = "cep_reference"` + `ra_resolution_rule_ref`); qualquer ambiguidade territorial abre revisão humana obrigatória.
- **Coordenadas e centroide de CEP:** coordenadas oficiais também exigem conferência antes de marcar `coord_verified = true`. Um centroide de CEP (`coord_precision = "geocoded_cep"`) **nunca habilita afirmações de proximidade exata**.

### 2.4 Validações e separação de camadas (`official` × `enrichments` × `human_corrections`)

- **Validações obrigatórias:** dígitos e verificador do CNPJ (módulo 11), duplicatas exatas `(cnpj_digits, endereço normalizado)` e quase-duplicatas, integridade do endereço, `cep_digits` (8 dígitos), par `(latitude, longitude)` finito dentro dos limites do DF e consistência de `coord_verified`.
- **Separação de origem:** cada registro mantém separadamente:
  1. `official`: campos literais e normalizados da planilha PFPB (`sheet_name`, `source_row`, nome, CNPJ, endereço, `bairro_original`, data credenciamento);
  2. `enrichments`: valores candidatos de fontes externas com `source`, `collected_at_utc` e `verified`;
  3. `human_corrections`: edições explícitas feitas no painel com `reviewer`, `reviewed_at_utc`, `rationale` e valor anterior preservado.

---

## 3. Enriquecimento Opcional na Pasta Isolada (`pfpb_scraping_local`)

A execução de enriquecimento é **opcional** e ocorre exclusivamente em `pfpb_scraping_local/`:

- **ViaCEP** para validar CEP candidato; **BrasilAPI** como alternativa registrada quando aplicável e documentada.
- **Nominatim** para resolução de endereço, obrigatoriamente com **cache local em disco** e **limite máximo de 1 requisição por segundo**.
- **Interrupção imediata por bloqueio/limitação:** ao receber HTTP `403`, `429` ou limitação do provedor, **interromper o serviço imediatamente** e persistir o diagnóstico no cache.
- **Respeito ao bloqueio 403 já observado:** o bloqueio `403` do Nominatim já registrado em `pfpb_scraping_local/cache/` permanece respeitado; **não tentar contorná-lo** nem rotacionar cabeçalhos/identidades para evadir bloqueio.
- **Não bloqueante para aprovação:** nenhum enriquecimento é obrigatório para aprovar um cadastro válido cujos campos desconhecidos permaneçam `null`.

---

## 4. Hashes, Diff e Rotina Manual de Atualização (`check-update`)

### 4.1 Separação dos três conceitos de hash

| Hash | Escopo e Regra de Cálculo | Finalidade |
|---|---|---|
| **1. Hash binário do XLSX (`xlsx_sha256`)** | `SHA-256` dos bytes brutos do arquivo `.xlsx` | Integridade do download e curto-circuito imediato em reexecuções idênticas |
| **2. Hash cadastral por registro (`record_cadastral_sha256`)** | `SHA-256` do JSON canônico (`sort_keys=True`, UTF-8) dos campos normalizados relevantes do estabelecimento (`cnpj_digits`, `pharmacy_name`, `address`, `bairro_original`, `ra_canonica`, `subarea`, `cep_digits`, `phone`, coordenadas verificadas), **excluindo** `source_row`, ordem na planilha, timestamps de coleta e decisões humanas | Detectar mudança real no registro; reordenar linhas ou mudar `source_row` **não altera** este hash nem invalida revisão |
| **3. Hash do conjunto canônico (`canonical_dataset_sha256`)** | `SHA-256` da lista de registros ordenada deterministicamente por `establishment_id` e serializada com chaves estáveis (`sort_keys=True`), UTF-8 e política explícita de normalização | Distinguir mudança de formatação/proveniência de alteração cadastral real |

### 4.2 Fluxo manual (`check-update`, sem agendamento automático)

1. Consultar a fonte oficial respeitando cache local e requisições condicionais (`ETag` / `If-None-Match` e `Last-Modified` / `If-Modified-Since`) quando suportadas.
2. Registrar URL consultada, headers HTTP, timestamp UTC da coleta, data de atualização declarada na planilha e `xlsx_sha256`.
3. **Sem alteração binária (`304 Not Modified` ou `xlsx_sha256` igual):** encerrar sem nova curadoria e sem refazer embeddings.
4. **Mudança binária sem mudança cadastral (`canonical_dataset_sha256` idêntico):**
   - Se `source_declared_updated_at` e `source_url`/proveniência permanecerem iguais → registrar `xlsx_formatting_only` (auditoria apenas; **não reabre revisão nem refaz embeddings**).
   - Se apenas `source_declared_updated_at` ou a proveniência mudar → registrar explicitamente como **`metadata_only_update`** (atualização de metadados/proveniência, distinguindo-a de mera formatação, sem obrigar reaprovação cadastral dos registros inalterados).
5. **Mudanças cadastrais (`canonical_dataset_sha256` alterado):**
   - Calcular diff por registro: `added`, `modified` (`record_cadastral_sha256` alterado), `unchanged` e `missing_from_source`.
   - Reabrir revisão **somente para os registros afetados** (`added`, `modified`, `missing_from_source`); registros com `record_cadastral_sha256` preservado mantêm sua aprovação humana.
   - **Ausência na nova planilha (`missing_from_source`):** não implica inativação automática; exige decisão humana no painel.
   - **Mudança de endereço com mesmo CNPJ:** altera a identidade (`establishment_id`); quando o mesmo `cnpj_digits` surgir com novo endereço enquanto outro endereço do mesmo CNPJ desaparecer, apresentar o par no painel como **`possible_continuity`** para análise humana, **sem reassociação silenciosa**.
6. **Falhas e bloqueios:** erros HTTP, timeouts, bloqueios ou planilhas inválidas (aba/colunas ausentes, arquivo corrompido, zero registros DF) preservam intacto o último release aprovado e geram diagnóstico estruturado; **nunca substituir a base por lista vazia**.
7. **Reuso de embeddings após aprovação:** após aprovação humana efetiva e geração do novo release Gold, reutilizar embeddings existentes cujo `chunk_sha256`, `embedding_model` e configuração de coleção permaneçam iguais.

---

## 5. Artefatos do Release Gold e Exemplos de Contrato

O release aprovado (`data/releases/pfpb-v<N>-aprovado-<YYYY-MM-DD>/`) contém:

| Artefato | Finalidade |
|---|---|
| `establishments.jsonl` | Cadastro estruturado aprovado (1 linha por estabelecimento `approved` ou `corrected`) |
| `chunks.jsonl` | Texto curto de recuperação, **um por estabelecimento** (`1:1`), com nome, endereço e `ra_canonica`/`subarea`/`bairro_original` e contexto mínimo PFPB-DF (sem repetir CNPJ, URLs, hashes, datas ou decisões no texto do embedding) |
| `release.json` | Versão, datas, contagens, hashes (`xlsx_sha256`, `canonical_dataset_sha256`, hashes dos artefatos), contrato e medição de tokens dos chunks (marcando `estimated: true` quando estimada) |
| `domain_review.json` | Trilha completa das decisões humanas assinadas |
| `exclusions.jsonl` | Registros `suspended` ou `rejected` preservados para auditoria e garantia de zero vazamento |

### Exemplo de contrato — `establishments.jsonl` (1 linha)

```json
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
  "google_maps_url": "https://www.google.com/maps/search/?api=1&query=DROGARIA%20ROSARIO%20S%2FA%20ST%20QNH%20AREA%20ESPECIAL%204%2C%20SN%20TAGUATINGA%20NORTE%20DF",
  "active": null,
  "official": {
    "sheet_name": "Farmácias Cadastradas",
    "source_row": 12451,
    "source_url": "https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular/publicacoes/farmacias_credenciadas_pfpb_atualizada.xlsx/@@download/file",
    "source_declared_updated_at": "2026-06-01",
    "source_collected_at_utc": "2026-11-30T23:14:04Z",
    "xlsx_sha256": "a681fb30e448a95ea86c81f8efbe00124d7bdf2bb22a2d7e0a1d3d1577f24670"
  },
  "enrichments": {},
  "human_corrections": [],
  "record_cadastral_sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "review_status": "approved"
}
```

### Exemplo de contrato — `chunks.jsonl` (1 linha, cardinalidade 1:1)

```json
{
  "chunk_id": "chk-pfpb-00447821001142-9f3a1c8b20",
  "establishment_id": "pfpb-00447821001142-9f3a1c8b20",
  "chunk_text": "Farmácia credenciada PFPB-DF (Taguatinga - Taguatinga Norte) | DROGARIA ROSARIO S/A | ST QNH AREA ESPECIAL 4, SN, Taguatinga, DF",
  "chunk_sha256": "7b2a9d1044c0...",
  "token_count": 29,
  "token_count_estimated": true,
  "token_measurement_method": "heuristic_chars_div_4",
  "metadata": {
    "ra_canonica": "Taguatinga",
    "subarea": "Taguatinga Norte",
    "cep_digits": null,
    "cnpj_digits": "00447821001142",
    "coord_precision": null,
    "coord_verified": false,
    "review_status": "approved"
  }
}
```

---

## 6. Painel Visual HTML (SPEC-12) e Critérios de Aceite

- **Design system obrigatório:** importar `THEME_HEAD_SNIPPET`, `THEME_BASE_CSS`, `THEME_TOGGLE_BUTTON_HTML` e `THEME_TOGGLE_SCRIPT` de `scripts/_panel_theme.py`.
- **Filtros:** `ra_canonica`, `review_status` (`pending`, `approved`, `corrected`, `suspended`, `rejected`), alteração (`added`, `modified`, `unchanged`, `missing_from_source`, `possible_continuity`) e inconsistência (`invalid_cnpj`, `duplicate`, `unresolved_ra`, `incomplete_address`, `unverified_coords`).
- **Comparação:** linha original da planilha × cadastro normalizado candidato × versão anteriormente aprovada.
- **Ações e persistência:** aprovar, corrigir, suspender ou rejeitar exigindo `reviewer`, `rationale`, `reviewed_at_utc` e gravando `record_cadastral_sha256`. Persistência via servidor local (`ThreadingHTTPServer` + `POST /api/decisions` com `threading.Lock`) e exportação/importação JSON para uso sem servidor (`file://`).
- **Gate Gold:** publicação bloqueada com qualquer `pending`, decisão sem assinatura ou divergência de `record_cadastral_sha256`; **nenhuma decisão assinada automaticamente**. Release anterior permanece disponível e reversível.

### Critérios de aceite e testes mínimos da SPEC-13

- [ ] Snapshot inicial (`419` registros observados) importado integralmente como `pending`, preservando `sheet_name`, `source_row` e `xlsx_sha256`.
- [ ] Testes cobrindo **RA ambígua** (`ra_canonica: null`, sem adivinhação), **CEP ausente**, **coordenada aproximada** (`geocoded_cep` / `coord_verified: false`), **reordenação de linhas** (sem invalidar revisão), **alteração apenas de proveniência/data** (`metadata_only_update`), **mudança de endereço com mesmo CNPJ** (`possible_continuity`), **falhas de coleta/bloqueio 403**, **invalidação de revisão por mudança cadastral** e **reversão de release**.


## 7. Contrato canônico consolidado e estado de implementação

**Estado:** normalização, revisão HTML, gate Gold, atualização manual e interfaces de consulta implementados. Release real e benchmark oficial dependem de revisão humana; nenhuma homologação é inferida dos testes automatizados.

### 7.1 Evidência do snapshot inicial de junho (histórico)

O arquivo local tem 2.497.259 bytes, SHA-256 `a681fb30e448a95ea86c81f8efbe00124d7bdf2bb22a2d7e0a1d3d1577f24670`, data declarada 2026-06-01. Foram observados 419 registros DF, sem CEP, telefone ou coordenadas. Essa contagem não é constante nem requisito de futuras atualizações. O importador confere candidato e auditoria contra células da planilha e rejeita lote vazio/divergente.

### 7.2 Campos efetivos e resolução territorial

Os campos de consulta são `cnpj_digits`, `name`, `address`, `bairro_original`, `ra_canonica`, `subarea`, `ra_resolution_method`, `ra_rule_reference`, `cep_digits`, `cep`, `phone`, `latitude`, `longitude`, `coord_precision`, `coord_source`, `coord_collected_at_utc`, `coord_verified`, `active` e `google_maps_url`.

- `bairro_original` preserva a origem; RA desconhecida é null. `data/vocab/pfpb_ra_aliases.json` é uma tabela versionada de aliases exatos, sujeita à revisão de cada cadastro. Asa Norte/Asa Sul são subáreas de Plano Piloto; Sudoeste/Octogonal forma uma RA. Não inferir RA de bairro genérico.
- CEP válido tem oito dígitos e representação `00000-000`. Inferência territorial por faixas exige uma referência documentada e versionada; a versão inicial **não possui essa referência e não executa essa inferência**.
- `coord_precision`: `oficial`, `geocoded_address`, `geocoded_cep` ou null. Origem e coleta são independentes de `coord_verified`, inicialmente false. Até coordenada oficial exige conferência. Centroide de CEP não comprova proximidade exata.
- Maps usa coordenadas verificadas de origem oficial/endereço; nos demais casos usa busca textual codificada. Aprovação cadastral com RA/CEP/coordenadas ausentes é permitida, mantendo null.
- `official` contém os valores da origem; `enrichments` preserva candidatos secundários e verificação; `human_corrections` registra correções sem apagar a origem. A visão efetiva aprovada aplica a correção humana explícita sobre valores normalizados oficiais; inferência secundária só é promovida por correção revisada.

### 7.3 Geocodificação opcional isolada

A execução opcional continua em `pfpb_scraping_local/pipeline.py --enrich`: Nominatim por endereço, cache persistente por URL e intervalo mínimo de 1,1 segundo; CEP candidato validado com ViaCEP. BrasilAPI é alternativa explicitamente acionável e registrada, sem troca automática para contornar bloqueios. Na coleta observada Nominatim retornou 403; o serviço permanece bloqueado no cache e não é requisito para publicação cadastral. Não existe geocodificador integralmente offline nesta versão; execução local e serviço remoto são conceitos distintos.

### 7.4 Hashes e atualização

Serialização: UTF-8, Unicode NFC e espaços normalizados na ingestão textual, chaves ordenadas, separadores compactos, null preservado, sem NaN. Hash de registro abrange os campos efetivos em `rag.pfpb.data.FIELDS`; exclui linha, ordem da planilha, timestamps, decisões e proveniência. Hash do conjunto ordena deterministicamente as projeções canônicas antes de calcular SHA-256. Hash binário é independente.

`input_content_sha256` preserva o hash anterior à correção humana, permitindo reaproveitar sua decisão quando a origem não muda. Hash do chunk controla reuso de embeddings separadamente. Mudança de endereço pode alterar identidade; `possible_previous_ids` apresenta continuidade possível por CNPJ sem reassociação automática.

Eventos: `unchanged`, `xlsx_formatting_only`, `provenance_updated`, `data_changed`. Mudanças apenas de URL/data declarada/proveniência não são automaticamente formatação; atualização de metadados não refaz embeddings quando o texto permanece igual. Ausências entram na revisão e exigem `missing_action=keep_with_caveat|exclude`.

O coletor externo é `pfpb_scraping_local/check_update.py`; mantém snapshots anteriores, headers condicionais e diagnóstico. A CLI do repositório invoca-o explicitamente no comando `check-update`. Nenhuma rotina agendada foi criada.

### 7.5 Operação

Comandos e sequência de revisão/publicação: [Guia PFPB](../guias/guia-pfpb.md). Os nomes de chaves desta seção prevalecem sobre rótulos ilustrativos anteriores. Gold não é publicado enquanto houver pendências, decisão inválida ou inconsistência cadastral bloqueante.


## 8. Migração de outubro, Maps e telefone

- Leitura por nomes normalizados de cabeçalho: `Farmácia` ou `Razão Social`, CNPJ, endereço, bairro, município e UF; sem letras de coluna fixas. Datas reconhecem `Data da atualização: 01 de junho de 2026` e `Data : 02/10/2026`.
- `differences.json` e resumo do painel comparam junho/outubro por CNPJ: 4 inclusões e 11 ausências. Ausentes ficam no relatório, **fora dos 412 candidatos atuais**. Endereços também mudaram: referências por mesmo CNPJ são apenas comparação e possível continuidade; não transferem identidade ou assinatura automaticamente.
- Brutos de junho e metadados permanecem em `pfpb_scraping_local/raw/snapshots/<sha256>/`; candidatos, painel e decisões anteriores em `pfpb_scraping_local/curation_snapshots/<sha256>/`. Fonte com data anterior ao lote corrente é recusada antes de substituição. Sem URL demonstrada, não atribuir o link de junho ao arquivo de outubro.
- Acrescenta-se `google_maps_url_kind=generated_search|generated_coordinates|manual` ao contrato. Campo Maps editável, abrir link e regenerar por nome/endereço; link manual é preservado ao corrigir outros campos. Regeneração explícita retorna ao modo gerado. URL aceita somente HTTPS com domínio Maps reconhecido, sem credenciais; não valida localização nem preenche coordenadas.
- Telefones manuais são opcionais e normalizados para `(DD) XXXX-XXXX` ou `(DD) 9XXXX-XXXX`; aceita `+55`, valida DDD e comprimento, preserva null quando vazio. Links e telefone não entram no texto dos embeddings, mas ficam no cadastro aprovado.
- Revisor padrão global e por ficha: Jhiovana, editável. Decisões existentes mantêm seu próprio revisor. Justificativa e aprovação continuam explícitas; data de revisão somente ao salvar uma decisão.
- O contrato de outubro desta seção substitui qualquer regra anterior que acrescentasse registros ausentes ao conjunto candidato.


### Página oficial e arquivo associado

- Publicação: [lista de participantes](https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular/publicacoes/farmacias-participante-do-programa-farmacia-popular/view).
- Download resolvido a partir dessa página: [planilha XLSX](https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular/publicacoes/farmacias-participante-do-programa-farmacia-popular/@@download/file).
- O arquivo oficial é idêntico ao anexo de outubro (SHA-256 `52296daad7912c7279fec38bdab66d375332aafdbff31c011dd364e95b30f344`).
- `check-update` consulta a publicação e resolve seu único link XLSX de domínio oficial; ausência ou ambiguidade bloqueia a atualização. Depois compara hash e data interna, preservando o bloqueio de regressão.
- A data de edição da página (11/11/2026 nesta verificação) é distinta da data declarada na planilha (02/10/2026). Não alterar a referência temporal dos dados com base apenas na edição do HTML.


## Sugestão ao final da ficha

A sugestão aparece apenas para consulta ao final de cada ficha: ação sugerida, motivo e correções propostas. Ela não seleciona a decisão nem preenche justificativa ou campos cadastrais. A pessoa revisora confere os dados e usa um dos quatro botões de decisão. Decisões existentes são preservadas; Jhiovana permanece como revisora padrão editável. Carregar a ficha não grava aprovação, assinatura ou data.
