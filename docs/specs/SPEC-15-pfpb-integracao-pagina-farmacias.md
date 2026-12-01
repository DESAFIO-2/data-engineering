# SPEC-15 — Cadastro PFPB: Integração na Página de Farmácias do Aplicativo

**Objetivo:** especificar o contrato de entrega, os requisitos de API (`development/backend`) e o comportamento de interface (`development/mobile`) para exibir os estabelecimentos credenciados do Programa Farmácia Popular do Brasil (PFPB — DF) na aba **Farmácias** do aplicativo, a partir do release Gold aprovado no `engenharia-dados`.

**Escopo e limites:**
- Este documento define a especificação técnica dentro de **`engenharia-dados/docs/specs/`** para orientar a equipe responsável pelo repositório **`development/`**.
- **Nenhuma alteração em `development/`** é executada pelo fluxo de engenharia de dados (`engenharia-dados`).
- Todos os números e metadados desta especificação baseiam-se diretamente no release Gold imutável **`pfpb-v1-aprovado-2026-12-01`** ([`release.json`](../../data/releases/pfpb-v1-aprovado-2026-12-01/release.json)).

---

## 1. Índice Vetorial e Embeddings: Não São Necessários para a Página

**Resposta objetiva:** **não é necessário construir nem carregar índice vetorial (`ChromaDB` / embeddings)** para exibir, filtrar e buscar a lista de farmácias do PFPB em uma página do aplicativo.

| Caso de uso | Mecanismo necessário | Usa índice vetorial (`index`)? | Fonte utilizada |
|---|---|---|---|
| **Página / aba de Farmácias no app** (listar por RA, buscar por nome/endereço/bairro/CNPJ, paginar, abrir rota no Maps) | Filtro estruturado + normalização textual determinística (ou `BM25` lexical em memória) | **Não** | [`establishments.jsonl`](../../data/releases/pfpb-v1-aprovado-2026-12-01/establishments.jsonl) |
| **Chat em linguagem natural com recuperação semântica** (`strategy="vector"` ou `"hybrid"` no [SPEC-14](SPEC-14-pfpb-recuperacao-hibrida-avaliacao.md)) | Embeddings Gemini + coleção ChromaDB por `release_fingerprint` | **Sim** (opcional e restrito ao chat) | `chunks.jsonl` + `data/vectorstore/chroma/pfpb/` |

**Por que a página dispensa índice vetorial:**
1. No contrato atual do PFPB ([`src/rag/pfpb/search.py`](../../src/rag/pfpb/search.py)), os modos estruturados (`listing`, `count`, `exact_id`) consultam diretamente os registros de `establishments.jsonl` em memória, sem acessar o ChromaDB.
2. A página equivalente já existente no backend (`LocalPharmacyStockRepository.find_nearby` em `development/backend`) já opera por normalização textual PT-BR sem acentos sobre snapshot JSON local, sem embeddings nem chamadas a LLM.
3. Evitar índice vetorial na página elimina latência de rede/modelo, custo de API de embeddings e dependência de sincronização do ChromaDB no servidor da aplicação.

---

## 2. Base Gold Aprovada e Entregáveis do `engenharia-dados`

### 2.1 Identificação e hashes do release de referência

| Campo / Artefato | Valor verificado em `pfpb-v1-aprovado-2026-12-01` | Papel na portação |
|---|---|---|
| `release_version` | `pfpb-v1-aprovado-2026-12-01` | Identificador da versão aprovada |
| `published_at_utc` | `2026-12-01T18:44:01.646943+00:00` | Data/hora de publicação Gold |
| `release_fingerprint` | `11a6446e3e6cefc4aa35c9ed84f854ae39db218dce8247a4c4803d1815b36e6b` | Chave de integridade global do manifesto |
| `canonical_dataset_sha256` | `fe41787508bd729baac7d2dc37888b15810bbae76752cdc8eb68d900ac737502` | Hash do conjunto aprovado (`328` registros) |
| `release.json` (SHA-256) | `73ffee37504108af69f8a0cbfd49068d50ee3950dbc4117289f2799e39257b0e` | Manifesto verificável do release |
| `establishments.jsonl` (SHA-256) | `8cbfbb6e188432292c8aed35ea452622d598f31c0d27bd37fbe875e613068256` | **Fonte única a ser servida na página** (`328` itens) |
| `exclusions.jsonl` (SHA-256) | `7c8a21a63eba55ac5c2ac0a4d208eca5de652960e437f8bd38d5ed42dad69401` | Auditoria dos **`84` suspensos** (**não exibir no app**) |
| `domain_review.json` (SHA-256) | `fd5fecf5ae8293ea3c413de7371b8dd5eaf358c76bbc8ef51eed27ebca7493e9` | Histórico das `412` decisões (`Jhiovana`) |
| Fonte oficial da planilha | `Farmacias participantes do PFPB - 02.10.2026.xlsx` (`2026-10-02`, SHA-256 `52296daad7912c7279fec38bdab66d375332aafdbff31c011dd364e95b30f344`) | Proveniência exibível ao cidadão |

### 2.2 Cobertura observada nos `328` registros aprovados

- **Status de revisão no Gold:** `240` `corrected` + `88` `approved` (`0` `pending`; os `84` `suspended` ficam retidos em `exclusions.jsonl`, detalhados em [relatorio-suspensas-outubro.md](../reports/pfpb/relatorio-suspensas-outubro.md)).
- **`name`:** `328/328` preenchidos (`0` vazios).
- **`razao_social`:** `179/328` preenchidos (casos em que houve normalização de Nome Fantasia na curadoria).
- **`ra_canonica`:** `328/328` mapeados (`0` sem RA), distribuídos em **`30` Regiões Administrativas** (maiores concentrações: Plano Piloto `63`, Ceilândia `36`, Taguatinga `28`, Gama `22`, Samambaia `20`).
- **`subarea`:** `167/328` preenchidos (ex.: `Norte`, `Sul`).
- **`google_maps_url`:** `328/328` preenchidos (`16` links `manual`, `312` `generated_search`).
- **`cep`, `phone`, `latitude`, `longitude`:** `0/328` preenchidos (`null` e `coord_verified = false` neste release).

> **Regra de isolamento:** o aplicativo deve consumir **apenas** `establishments.jsonl` validado por `release.json` (preferencialmente com manifesto de origem em `development/data/manifests/`, no mesmo padrão de proveniência já adotado para os releases consolidados). Nunca ler `candidates.jsonl`, `decisoes-revisao.json` ou `exclusions.jsonl` para exibição ao usuário final.

---

## 3. Contrato de Dados (`establishments.jsonl` → API e UI)

Cada linha de `establishments.jsonl` segue o contrato da [SPEC-13](SPEC-13-pfpb-ingestao-atualizacao-curadoria-releases.md). O mapeamento recomendado para os DTOs do aplicativo é:

| Campo em `establishments.jsonl` | Uso na API / UI | Observação obrigatória |
|---|---|---|
| `establishment_id` | Chave única do estabelecimento (`id` / `key` no React) | Usar em vez de `cnes`; redes têm múltiplas filiais |
| `cnpj_digits` | Identificador oficial (`14` dígitos) e filtro exato opcional | Formatável na UI como `XX.XXX.XXX/XXXX-XX` |
| `name` | Título principal do card na lista | Sempre usar o campo efetivo `name`, nunca substituir por `official.item.name` |
| `razao_social` | Subtítulo / desambiguação opcional e termo indexável na busca | Útil quando `name` for o Nome Fantasia de rede (ex.: `DROGAFUJI` / `DROGARIA ALAMEDA LTDA`) |
| `address` | Endereço exibido no card | Exibir com `bairro_original` ou `ra_canonica` para contexto |
| `bairro_original` | Detalhe territorial original e busca por texto | Preserva referência local (ex.: `TAGUATINGA NORTE (TAGUATINGA)`) |
| `ra_canonica` | Filtro principal por Região Administrativa | Compatível com `regiaoDaUbs(usuario.ubs)` na aba `farmacias.tsx` |
| `subarea` | Filtro/contexto secundário opcional e busca por texto | Ex.: `Norte`, `Sul` |
| `google_maps_url` | Ação do botão `"Como chegar"` | Abrir diretamente quando presente |
| `latitude`, `longitude`, `coord_verified` | Metadados geográficos | Como `coord_verified = false`, **não** calcular nem exibir `distance_km` |
| `phone` | Telefone de contato | `null` neste release — omitir botão/badge de telefone quando `null` |
| `source.source_declared_updated_at` | Rodapé de atualização da fonte | Exibir data da planilha (`2026-10-02`) e fonte oficial Ministério da Saúde / PFPB |

---

## 4. Requisitos para o Backend (`development/backend`)

### Etapa 1 — Carregamento e validação do release Gold

- **Objetivo:** carregar a base PFPB aprovada no backend de forma determinística, imutável e independente do ChromaDB.
- **Requisitos ou regras:**
  1. Copiar ou referenciar os artefatos `release.json` e `establishments.jsonl` do release `pfpb-v1-aprovado-2026-12-01` para o diretório de dados do backend, com registro de hashes SHA-256 em manifesto.
  2. Validar `release.json` (fingerprint e SHA-256 de `establishments.jsonl`, podendo reutilizar `rag.pfpb.data.Release.load` ou validação equivalente) na inicialização do repositório.
  3. Garantir que o repositório aceite apenas registros com `review_status` em `{"approved", "corrected"}` e jamais exponha registros de `exclusions.jsonl`.
- **Critérios de conclusão:** carregamento falha explicitamente se `establishments.jsonl` for corrompido ou divergir de `release.json`; `328` estabelecimentos carregados em memória sem chamada externa ou embedding.

### Etapa 2 — Exposição na API HTTP para listagem, busca e paginação

- **Objetivo:** disponibilizar os estabelecimentos PFPB para a aba de Farmácias, respeitando paginação real e filtragem determinística.
- **Requisitos ou regras:**
  1. Expor via nova rota dedicada (ex.: `GET /api/v1/pharmacies/pfpb`) **ou** estender `GET /api/v1/pharmacies/nearby` com filtro explícito de rede (ex.: `rede: Literal["todas", "sus_df", "pfpb"] = "sus_df"` mantendo compatibilidade retroativa dos clientes atuais).
  2. Suportar parâmetros de consulta:
     - `ra`: filtro exato normalizado (sem acentos/caixa) sobre `ra_canonica` (ex.: `"Taguatinga"`, `"Plano Piloto"`, `"Ceilândia"`).
     - `q`: busca textual determinística (tokens normalizados em `name`, `razao_social`, `address`, `bairro_original`, `ra_canonica`, `subarea` e `cnpj_digits`).
     - `offset` (`>= 0`, padrão `0`) e `limite` (`1..50`, padrão `15`), retornando `total` exato de correspondências e indicador `has_more` / `next_offset` (pois há RAs com `28`, `36` e `63` farmácias).
  3. Ordenar resultados por relevância textual (quando `q` estiver preenchido) ou alfabeticamente por `(name, address, establishment_id)`. **Não** ordenar por distância geográfica nem preencher `distance_km` enquanto `coord_verified = false`.
  4. Incluir nos metadados da resposta campos explícitos de transparência: `network = "PFPB"`, `stock_realtime = false`, `coordinates_verified = false`, `source_declared_updated_at = "2026-10-02"` e `source_url`.
- **Critérios de conclusão:** consultas por RA e texto retornam `total` exato, paginação sem perda nem duplicidade, latência local sem chamadas à API Gemini, e `0` ocorrências de CNPJs suspensos (`exclusions.jsonl`).

---

## 5. Requisitos para o Aplicativo Mobile (`development/mobile`)

### Etapa 1 — Adaptação da aba `Farmácias` (`src/app/(tabs)/farmacias.tsx`)

- **Objetivo:** integrar a rede credenciada PFPB na experiência atual da aba **Farmácias** sem confundir estabelecimentos privados com unidades públicas da SES-DF.
- **Requisitos ou regras:**
  1. **Seletor de rede / escopo de estabelecimento:** além do alternador de localização (`Minha região` vs. `Todo o DF`), adicionar filtro de tipo de rede (ex.: `SUS-DF` | `Farmácia Popular` | `Todas`), atualizando dinamicamente o subtítulo da tela para contemplar farmácias públicas (UBS / Alto Custo) e drogarias privadas credenciadas ao PFPB.
  2. **Identificação visual do card:** usar pílula distinta nos cards do PFPB (ex.: `Farmácia Popular`) e usar `establishment_id` como chave única do item na lista.
  3. **Limitações visíveis ao cidadão (obrigatório):** quando houver resultados do PFPB, exibir de forma clara e objetiva:
     - Que são farmácias privadas credenciadas ao Programa Farmácia Popular (presença na lista indica credenciamento na data da fonte, **sem consulta de estoque em tempo real** e sem garantia de funcionamento atual);
     - Omitir métrica de distância (`km`/`m`) quando `distance_km == null` e exibir a data da fonte oficial (`02/10/2026`).
  4. **Paginação / carregamento incremental:** exibir a contagem total encontrada na região/busca (ex.: `28 cadastradas em Taguatinga`) e oferecer controle explícito (`Ver mais` / paginação com `offset`) quando `total > itens exibidos`.
  5. **Rota no Maps:** ligar o botão `"Como chegar"` diretamente em `google_maps_url`.
  6. **Orientação documental coerente:** manter o bloco `"O que levar"` coerente com o filtro ativo, diferenciando regras gerais do PFPB (receita válida, CPF/documento oficial, regras do programa) de exigências específicas do Alto Custo (como LME).
- **Critérios de conclusão:** cidadão consegue filtrar por sua RA ou todo o DF, alternar ou buscar drogarias do Farmácia Popular pelo nome/endereço, navegar além dos 15 primeiros itens e abrir a rota no Google Maps sem ver distância inventada nem promessa de estoque.

---

## 6. Critérios Gerais de Aceite e Fronteira entre Equipes

1. **Responsabilidades:** `engenharia-dados` entrega o release Gold `pfpb-v1-aprovado-2026-12-01` validado e esta especificação; a implementação no código FastAPI/React Native pertence ao time de `development`.
2. **Sem dependência vetorial para a página:** testes de API e interface da página de Farmácias devem passar sem ChromaDB inicializado e sem chave de API de embeddings.
3. **Integridade da curadoria:** nenhum dos `84` registros de `exclusions.jsonl` pode aparecer em buscas ou listagens no app.
4. **Relações com outras especificações:**
   - [SPEC-13 — Ingestão, curadoria e releases Gold](SPEC-13-pfpb-ingestao-atualizacao-curadoria-releases.md)
   - [SPEC-14 — Recuperação lexical/vetorial/híbrida e chat](SPEC-14-pfpb-recuperacao-hibrida-avaliacao.md)
   - [Guia operacional PFPB](../guias/guia-pfpb.md)
   - [Relatório de cadastros suspensos — Lote de Outubro](../reports/pfpb/relatorio-suspensas-outubro.md)
