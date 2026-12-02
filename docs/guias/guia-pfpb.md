# PFPB — curadoria, atualização e recuperação

**Estado:** infraestrutura implementada; lote real pendente de revisão humana. Nenhum release PFPB homologado, índice real ou resultado comparativo oficial foi fabricado. Portação para `development` é responsabilidade do colega consumidor.

## 1. Preparar e revisar

**Lote atual:** outubro (02/10/2026), 412 candidatos pendentes. Junho foi preservado e a comparação mostra 4 CNPJs incluídos e 11 ausentes; estes não entram no lote atual. O cabeçalho do painel identifica a data e apresenta o relatório de diferenças.

No painel, o telefone pode ser preenchido manualmente com DDD, inclusive +55. Vazio significa null. O campo Maps já contém busca por nome/endereço, aceita link HTTPS reconhecido do Maps e permite regenerar a busca. Links inseridos manualmente não são sobrescritos por outras correções. Jhiovana aparece como revisora padrão; o nome é editável e não aprova registros automaticamente.

Para importar outro arquivo fornecido pela usuária, sem modificar o original em Downloads:

```powershell
# Na raiz challenge2; coleta e arquivo bruto continuam na pasta isolada.
python pfpb_scraping_local/snapshot.py 'C:\caminho\Farmacias participantes do PFPB - 02.10.2026.xlsx'
```

O importador registra origem de arquivo fornecido, sem inventar URL oficial. A rotina `check-update` recusa planilhas com data anterior ao snapshot corrente, preservando outubro e registrando regressão.


Na raiz de `engenharia-dados`, PowerShell:

```powershell
$env:PYTHONPATH='src'
.\.venv\Scripts\python.exe -m scripts.ingest.pfpb_pipeline prepare
.\.venv\Scripts\python.exe -m scripts.ingest.pfpb_pipeline panel --serve --port 8766
```

Abrir [painel local](http://127.0.0.1:8766/). O comando `prepare` produz `data/curation/pfpb/candidates.jsonl`, `batch.json`, `decisoes-revisao.json` e `painel-revisao.html`. O servidor grava decisões validadas em disco. Corrigir usa um objeto JSON de campos efetivos, sem apagar a origem. Aprovar cadastro com CEP/RA/telefone desconhecido é permitido, preservando null. Erros de CNPJ/endereço e coordenadas inválidas bloqueiam aprovação.

Alternativamente, abrir o HTML sem servidor, exportar as decisões e importar:

```powershell
.\.venv\Scripts\python.exe -m scripts.ingest.pfpb_pipeline import-decisions --decisions C:\caminho\decisoes-revisao.json
```

Salvar no navegador sem servidor não altera o arquivo em disco. A importação valida hashes, campos e decisões. O lote permanece pendente até revisão efetiva por uma pessoa; testes usam apenas fixtures sintéticas temporárias.

## 2. Publicar e consultar

Somente após resolver todas as pendências, escolher um nome novo de release:

```powershell
.\.venv\Scripts\python.exe -m scripts.ingest.pfpb_pipeline publish --release data/releases/pfpb-v1-aprovado-AAAA-MM-DD
.\.venv\Scripts\python.exe -m scripts.ingest.pfpb_pipeline search --release data/releases/pfpb-v1-aprovado-AAAA-MM-DD --mode listing --ra Taguatinga
.\.venv\Scripts\python.exe -m scripts.ingest.pfpb_pipeline search --release data/releases/pfpb-v1-aprovado-AAAA-MM-DD --question 'QNH 4'
```

Publicação é imutável e atômica por diretório. A identidade usa CNPJ e endereço de origem normalizado; correções humanas não reescrevem a origem. Reverter significa selecionar o release anterior, sem modificá-lo.

## 3. Atualizar manualmente

```powershell
.\.venv\Scripts\python.exe -m scripts.ingest.pfpb_pipeline check-update --previous data/releases/pfpb-v1-aprovado-AAAA-MM-DD
```

Sem release aprovado, omitir `--previous`. A coleta é delegada a `../pfpb_scraping_local/check_update.py`; o repositório não armazena XLSX, cache HTTP ou cache de geocodificação. Coleta usa headers condicionais e snapshots anteriores por hash. Falhas não substituem o Gold. A análise canônica diferencia alterações cadastrais, metadados e formatação. O comando regenera o painel, reaproveita decisões compatíveis e sinaliza ausências, sem inativação automática.

Nominatim permanece bloqueado pelo 403 observado. Enriquecimento opcional e seus serviços são descritos na SPEC-13. Nenhuma tarefa agendada foi criada.

## 4. Indexar e comparar

Depois do Gold aprovado, usando o provedor de embeddings já configurado em `.env`:

```powershell
.\.venv\Scripts\python.exe -m scripts.ingest.pfpb_pipeline index --release data/releases/pfpb-v1-aprovado-AAAA-MM-DD
```

O comando retorna o diretório do índice. Embeddings são persistidos por hash/modelo/receita e reaproveitados entre releases, sem reaproveitar metadados antigos. A coluna de similaridade é cosseno, não probabilidade. O limiar inicial 0,65 ainda precisa de calibração em dev.

Os arquivos `evals/datasets/pfpb_v1_dev_draft.jsonl` e `pfpb_v1_test_draft.jsonl` são **rascunhos gerados**, com rótulos pendentes. Devem ser conferidos e complementados por uma pessoa: dados gerados automaticamente não são gabarito aprovado. Não usar todos os exemplos de uma mesma rede nos dois splits; o campo `group` impede sobreposição declarada. Antes de congelar, adaptar os IDs ao release aprovado e validar pertinência das perguntas.

```powershell
.\.venv\Scripts\python.exe -m scripts.eval.eval_pfpb_matrix freeze --dev evals/datasets/pfpb_v1_dev.jsonl --test evals/datasets/pfpb_v1_test.jsonl --protocol evals/datasets/pfpb_v1_protocol.json --reviewer 'NOME DO REVISOR' --min-similarity 0.65
.\.venv\Scripts\python.exe -m scripts.eval.eval_pfpb_matrix evaluate --dev evals/datasets/pfpb_v1_dev.jsonl --test evals/datasets/pfpb_v1_test.jsonl --protocol evals/datasets/pfpb_v1_protocol.json --release data/releases/pfpb-v1-aprovado-AAAA-MM-DD --index CAMINHO_DO_INDICE --split dev
```

Após calibrar em dev e congelar a versão final do protocolo, executar o mesmo comando com `--split test`. Protocolo existente não é sobrescrito; ajustes exigem nova versão explícita. O resultado é JSON, relatório Markdown e HTML em diretório novo sob `docs/reports/pfpb`. Falhas são incluídas no denominador, sem índices simulados nas conclusões oficiais. Valores monetários permanecem indisponíveis sem preços documentados; chamadas de construção e reuso estão no manifesto do índice.

## 5. Chat e contrato para o consumidor

Configuração aditiva no ambiente ou `.env`, sem substituir o release documental consolidado:

```text
APP_PFPB_RELEASE_DIR=data/releases/pfpb-v1-aprovado-AAAA-MM-DD
APP_PFPB_STRATEGY=lexical
APP_PFPB_INDEX_DIR=data/vectorstore/chroma/pfpb/INDICE
```

Sem release configurado, perguntas de localização PFPB recebem diagnóstico explícito; não há busca em candidatos. Padrão lexical; vector/hybrid exigem índice compatível. Regras/documentação combinadas usam o release complementar aprovado, configurável por `APP_PFPB_COMPLEMENTARY_RELEASE_DIR`. Elenco medicamentoso continua no catálogo F04; estoque privado não está disponível.

Contrato Python independente de HTTP: `rag.pfpb.data.Release.load` + `rag.pfpb.search.search_pfpb`. O colega do `development` recebe o release, manifestos, contrato e relatório real após as etapas humanas. O cadastro não dá evidência de estoque nem de operação atual.

## 6. Verificação

```powershell
.\.venv\Scripts\python.exe -m pytest tests/unit/rag/test_pfpb.py
.\.venv\Scripts\ruff.exe check src/rag/pfpb scripts/ingest/pfpb_pipeline.py scripts/eval/eval_pfpb_matrix.py tests/unit/rag/test_pfpb.py
.\.venv\Scripts\python.exe -m mypy src/rag/pfpb --follow-imports silent
```

Os testes ChromaDB usam embeddings sintéticos declarados e dados temporários. Eles comprovam filtros, compatibilidade e reuso, sem medir qualidade semântica ou aprovar dados reais.


## 7. Preservar a comparação de junho/outubro

Ao reprocessar a migração, `--previous` também aceita o diretório de uma curadoria arquivada (além de um Gold):

```powershell
.\.venv\Scripts\python.exe -m scripts.ingest.pfpb_pipeline prepare --previous ../pfpb_scraping_local/curation_snapshots/a681fb30e448a95ea86c81f8efbe00124d7bdf2bb22a2d7e0a1d3d1577f24670
```

Nenhuma decisão foi assinada pelo agente durante a migração. Histórico de junho não deve ser confundido com um release aprovado.


### Página oficial e arquivo associado

- Publicação: [lista de participantes](https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular/publicacoes/farmacias-participante-do-programa-farmacia-popular/view).
- Download resolvido a partir dessa página: [planilha XLSX](https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular/publicacoes/farmacias-participante-do-programa-farmacia-popular/@@download/file).
- O arquivo oficial é idêntico ao anexo de outubro (SHA-256 `52296daad7912c7279fec38bdab66d375332aafdbff31c011dd364e95b30f344`).
- `check-update` consulta a publicação e resolve seu único link XLSX de domínio oficial; ausência ou ambiguidade bloqueia a atualização. Depois compara hash e data interna, preservando o bloqueio de regressão.
- A data de edição da página (11/11/2026 nesta verificação) é distinta da data declarada na planilha (02/10/2026). Não alterar a referência temporal dos dados com base apenas na edição do HTML.


## Sugestão ao final da ficha

A sugestão aparece apenas para consulta ao final de cada ficha: ação sugerida, motivo e correções propostas. Ela não seleciona a decisão nem preenche justificativa ou campos cadastrais. A pessoa revisora confere os dados e usa um dos quatro botões de decisão. Decisões existentes são preservadas; Jhiovana permanece como revisora padrão editável. Carregar a ficha não grava aprovação, assinatura ou data.
