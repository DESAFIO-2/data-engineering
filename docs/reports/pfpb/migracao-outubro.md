# Migração PFPB — planilha de outubro

## Resultado

- Snapshot atual: 02/10/2026; 412 candidatos DF, todos pendentes de revisão.
- SHA-256: `52296daad7912c7279fec38bdab66d375332aafdbff31c011dd364e95b30f344`.
- Origem inicialmente registrada como arquivo fornecido pela usuária; posteriormente confirmada por download oficial com SHA-256 idêntico. Metadados agora registram download e página de publicação, sem atribuir a URL de junho ao anexo.
- Comparação por CNPJ: 4 inclusões, 11 ausências; estas ficam somente no relatório de diferenças.
- Comparação cadastral: {'added': 4, 'modified': 395, 'unchanged': 13}. Mudanças de endereço podem alterar a identidade; referências por mesmo CNPJ não transferem aprovação.
- Bairro/RA: {'unmapped_ra': 143}. Normalização conservadora continua sujeita à revisão.
- Junho preservado em `pfpb_scraping_local/raw/snapshots/` e `pfpb_scraping_local/curation_snapshots/`.

## Revisão

- Campo Maps editável, links gerados por nome/endereço, ação de regenerar e indicação de localização não verificada.
- Link manual preservado ao corrigir outros campos. URLs HTTPS limitadas aos domínios Maps reconhecidos.
- Telefone opcional com DDD e suporte a +55, normalizado ao salvar.
- Jhiovana como revisora padrão editável. Nenhuma decisão, justificativa ou assinatura humana foi gerada automaticamente.
- O painel foi conferido em navegador, incluindo edição sem salvar, preservação do link manual, regeneração explícita e restauração sem alterações espúrias no JSON.

## Verificação

- 46 testes PFPB: layouts, telefone, Maps, gate, preservação de dados e regressão de data.
- Ruff e mypy nos arquivos afetados.
- Teste sobre o snapshot real: tentativa de instalar junho sobre outubro recusada, mantendo os bytes do XLSX de outubro.
- Rascunhos de benchmark adaptados aos IDs de outubro: 31 dev e 33 test, ainda pendentes de revisão. Rascunhos anteriores preservados com junho; nenhuma avaliação oficial foi executada.

Publicação Gold, índice oficial e benchmark real permanecem condicionados à revisão humana. Nenhuma alteração foi feita no development.

Foi adicionada repetição limitada para bloqueios transitórios de rename no Windows, sem sobrescrever destinos existentes nem alterar a exigência de revisão humana.


### Página oficial e arquivo associado

- Publicação: [lista de participantes](https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular/publicacoes/farmacias-participante-do-programa-farmacia-popular/view).
- Download resolvido a partir dessa página: [planilha XLSX](https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular/publicacoes/farmacias-participante-do-programa-farmacia-popular/@@download/file).
- O arquivo oficial é idêntico ao anexo de outubro (SHA-256 `52296daad7912c7279fec38bdab66d375332aafdbff31c011dd364e95b30f344`).
- `check-update` consulta a publicação e resolve seu único link XLSX de domínio oficial; ausência ou ambiguidade bloqueia a atualização. Depois compara hash e data interna, preservando o bloqueio de regressão.
- A data de edição da página (11/11/2026 nesta verificação) é distinta da data declarada na planilha (02/10/2026). Não alterar a referência temporal dos dados com base apenas na edição do HTML.
