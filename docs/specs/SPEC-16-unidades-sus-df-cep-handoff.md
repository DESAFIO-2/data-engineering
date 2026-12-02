# SPEC-16 — Unidades Públicas SUS-DF e Resolução `CEP -> UBS` (Handoff para `development`)

**Objetivo:** especificar o release curado **`unidades-sus-df-v1-aprovado-2026-12-01`**, o vocabulário territorial `df_ra_territorio.json` e o contrato do resolvedor `CEP -> UBS` (`rag.locations.cep_resolver`) produzidos no `engenharia-dados` para futura portação controlada ao repositório `development`.

**Escopo e limites:**
- Toda a implementação desta etapa reside no **`engenharia-dados`** (branch `feat/cep-ubs-territorio`), sem alterações em `development/`.
- Os registros de UBS/CEAF/Atenção Secundária permanecem estritamente separados das drogarias privadas do PFPB (`pfpb-v1-aprovado-2026-12-01` / [SPEC-15](SPEC-15-pfpb-integracao-pagina-farmacias.md)).
- Conforme [SPEC-10](SPEC-10-cep-ubs-privacidade.md), a sugestão por CEP indica **Região Administrativa e 2–3 UBS próximas para confirmação do cidadão**, não substitui a verificação de adscrição territorial da Equipe de Saúde da Família e não comprova estoque ou atendimento individual.

---

## 1. Release Gold Publicado (`unidades-sus-df-v1-aprovado-2026-12-01`)

| Artefato / Campo | Valor verificado em [`release.json`](../../data/releases/unidades-sus-df-v1-aprovado-2026-12-01/release.json) | Papel na portação |
|---|---|---|
| `release_version` | `unidades-sus-df-v1-aprovado-2026-12-01` | Identificador imutável da versão |
| `published_at_utc` | `2026-12-01T22:29:09.893634+00:00` | Data/hora UTC da geração |
| `release_fingerprint` | `1ad7c423815173e2c02f34539b8e3ff57972c7c8652e918b3cb51773ebc7757e` | Chave de integridade global |
| `canonical_dataset_sha256` | `7988a97db67b686161a68f57fd0adf849fbe0ff89940c361fdb0a010601b5eac` | Hash canônico das `228` unidades |
| `units.jsonl` (SHA-256) | `203a6fb13bc7cb4ab6b7d581ee8a38ad6f0f8625e933f9e05c7440ec83b3c3d5` | Base canônica completa (`228` registros) |
| `df_pharmacies_geolocated.json` (SHA-256) | `d8f124d1f7b3bc5597cd652fc5c4b17160eef86b455ac39b88354e816b83781a` | Projeção retrocompatível para `development/data/processed/` |

### 1.1 Melhorias aplicadas sobre os 231 registros anteriores

- **Deduplicação CEAF (`231 -> 228`):** mesclados os 3 pares duplicados (`CEAF-ASA-SUL`/`2816741`, `CEAF-CEILANDIA`/`6926967`, `CEAF-GAMA`/`9317368`), preservando `covered_ras`, coordenadas e CNES oficial de 7 dígitos.
- **Normalização territorial (`228/228`):** 100% das unidades possuem `ra_canonica` alinhada a [pfpb_ra_aliases.json](../../data/vocab/pfpb_ra_aliases.json) e [df_ra_territorio.json](../../data/vocab/df_ra_territorio.json) (30 RAs).
- **Enriquecimento CNES/DATASUS:** `180` unidades com `cep`/`cep_digits`, `127` com `phone` normalizado e **`9` UBS** que estavam sem coordenadas passaram a ter `latitude`/`longitude` oficiais (`coord_source = "cnes_datasus"`, totalizando **`180/184` UBS geolocalizadas**; `4` códigos CNES `0010944`, `7360584`, `7360606`, `7686455` retornaram `404` no CNES e permanecem `coord_verified = false`).
- **Saneamento de encoding:** correção de caracteres inválidos em endereços (ex.: `N\ufffd 2` -> `Nº 2`).

---

## 2. Resolvedor `CEP -> UBS` (`src/rag/locations/cep_resolver.py`)

### 2.1 Fluxo de resolução e proteção contra centroide falso

1. **Validação estrita:** aceita `^\s*(?:\d{8}|\d{5}-\d{3}|\d{2}\.\d{3}-\d{3})\s*$`, rejeitando `00000000` e entradas inválidas com `status = "invalid_cep"`.
2. **Fonte primária oficial — GeoServer SES-DF (`HttpCepProvider`):** para CEPs na faixa do DF (`700`–`736`), consulta `https://infomapas.saude.df.gov.br/proxy_geoserver/wfs`:
   - `mapas_df:CEPS_2024` (`CQL_FILTER=CEP={cep}`): obtém logradouro, `Região_Ad`, `Região_de` e coordenadas granulares (`X_FINAL`, `Y_FINAL`);
   - `dgie:ubs_sesdf_area` (`CQL_FILTER=INTERSECTS(geom, POINT({X_FINAL} {Y_FINAL}))`): obtém a **UBS de referência oficial** (`ubs_referencia`: `cnes`, `ubs`, `endereco`, `cep`, `telefone`, `horario_de`, `sala_de_va`, `coleta_mat`), retornando **apenas essa única UBS oficial** (`is_reference = true`, `ubs` única em `buscar_ubs_por_cep`, sem `ubs_sugeridas`). A lista de até `limite` sugestões só entra quando o fallback é acionado sem polígono oficial.
   - *(Obs.: a coluna `farmacia` de `dgie:ubs_sesdf` retorna `"NÃO"` em todas as 183 feições e é ignorada.)*
3. **Fallback automático (`BrasilAPI v2` → `ViaCEP`):** acionado quando o CEP não consta em `CEPS_2024` (ex.: CEPs recentes ou fora do DF) ou quando o GeoServer está indisponível. Timeout curto (`5s`), cache LRU em memória com TTL (24h) e **zero gravação de CEP/endereço em logs ou disco**.
4. **Filtro territorial DF:** se `uf != "DF"`, retorna `status = "out_of_df"` (`atendido_no_df = false`, `ubs_proximas = ()`).
5. **Descarte do centroide genérico de Brasília (no fallback):** `coordenada_valida_cep_df()` rejeita `(-15.77972, -47.92972)` (tolerância `0.002°`), usando o centroide da RA/subárea via `pfpb_ra_aliases.json` + `df_ra_territorio.json` e mantendo `distance_km = null` quando `precisao_coordenada != "cep_exato"`.

### 2.2 Estados e contrato de saída (`CepResolutionResult`)

- `status`: `"resolved" | "out_of_df" | "invalid_cep" | "not_found" | "service_unavailable"`
- `precisao_coordenada`: `"cep_exato" | "ra_centroide" | "indisponivel"`
- Campos principais: `cep`, `cep_digits`, `uf`, `cidade`, `bairro`, `logradouro`, `regiao_administrativa`, `subarea`, `regiao_saude`, `atendido_no_df`, `fonte`, `aviso`, `disclaimer`, `ubs_referencia`, `ubs_proximas[]`.

---

## 3. Checklist para a Portação no `development` (Parte 2)

1. Fixar o commit SHA desta branch da `engenharia-dados` conforme `development/docs/runbooks/portacoes.md`.
2. **Importar** `df_pharmacies_geolocated.json` (de `unidades-sus-df-v1-aprovado-2026-12-01`) + `df_ra_territorio.json` (e, se aplicável, `pfpb_ra_aliases.json`) para `development/data/processed/` com manifesto de hashes.
3. **Adaptar** `cep_resolver.py` para a Clean Architecture do `development/backend/` (`domain/`, `application/`, `infrastructure/external/cep_client.py` usando `httpx`).
4. Expor `GET /api/v1/locations/cep?cep=...&limite=3` via **query parameter** (para redação automática `?cep=REDACTED` no `RedigirQueryString` do `telemetry.py`) e rota pública protegida por `RateLimitMiddleware`, consumida em `mobile/src/app/(auth)/cadastro.tsx`.
5. Atualizar `Usuario` em `mobile/src/state/auth.ts` para guardar `cep` e `regiaoAdministrativa`, mantendo retrocompatibilidade com `farmacias.tsx` e `zelo.tsx`.
