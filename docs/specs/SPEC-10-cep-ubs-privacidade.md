# SPEC-10 — Endereço/CEP para UBS de referência no DF

**Estado (atualizado em 2026-12-01):** descoberta técnica concluída e base/resolvedor implementados no `engenharia-dados` (`src/rag/locations/`, release `unidades-sus-df-v1-aprovado-2026-12-01` e [SPEC-16](SPEC-16-unidades-sus-df-cep-handoff.md)), com integração ao GeoServer oficial da SES-DF (`proxy_geoserver/wfs`) e fallback `BrasilAPI v2 -> ViaCEP`.

## Descoberta verificada (2026-12-01)

1. **Portal oficial [Busca Saúde UBS](https://info.saude.df.gov.br/busca-saude-ubs/) e GeoServer SES-DF (`DGIE/SETIS`):**
   - A página incorpora `<iframe src="https://infomapas.saude.df.gov.br/mapa_busca_ubs/">` (aplicação Streamlit). Embora `/geoserver/...` retorne `503`, o GeoServer oficial da SES-DF está exposto via proxy público em:
     - **WFS:** `https://infomapas.saude.df.gov.br/proxy_geoserver/wfs` (`GetCapabilities` 1.1.0 validado, `200 application/xml`)
     - **WMS:** `https://infomapas.saude.df.gov.br/proxy_geoserver/wms` (`GetCapabilities` 1.1.1 validado, `200 application/vnd.ogc.wms_xml`)
   - **Camadas validadas contra o site oficial:**
     - `mapas_df:CEPS_2024` (**35.386** registros, CRS `EPSG:3857` / `EPSG:4326` / `EPSG:4674` / `EPSG:31983`): filtro `CQL_FILTER=CEP=<8_digitos>` devolve `LOG`, `Região_Ad`, `Região_de` e coordenadas granulares (`X_FINAL`, `Y_FINAL`).
     - `dgie:ubs_sesdf_area` (**183** polígonos `MultiPolygon`): filtro espacial `CQL_FILTER=INTERSECTS(geom, POINT(<X_FINAL> <Y_FINAL>))` devolve a **UBS de referência territorial oficial** (`cnes`, `ubs`, `endereco`, `cep`, `telefone`, `horario_de`, `regiao_adm`, `sala_de_va`, `coleta_mat`).
     - `dgie:ubs_sesdf` (**183** pontos): nota crítica observada — a coluna `farmacia` vem preenchida como `"NÃO"` em todas as 183 feições; não deve ser usada para inferir ausência de dispensação de medicamentos.
   - **Validação cruzada com o site:** `70040010` → `UBS 1 ASA NORTE` (`0010707`); `72215010` → `UBS 3 CEILANDIA` (`0010995`), idênticos ao painel oficial.
2. **Provedores de fallback (`BrasilAPI v2` e `ViaCEP`):**
   - Usados automaticamente se o CEP não constar em `mapas_df:CEPS_2024` (ex.: CEPs novos ou fora do DF) ou em indisponibilidade do GeoServer.
   - A `BrasilAPI v2` (`open-cep`) retorna o **mesmo centroide genérico de Brasília** (`-15.77972, -47.92972`) para RAs distintas; o resolvedor **descarta** esse centroide genérico e extrai `(ra_canonica, subarea)` pelo campo `bairro` usando [pfpb_ra_aliases.json](../../data/vocab/pfpb_ra_aliases.json) e [df_ra_territorio.json](../../data/vocab/df_ra_territorio.json) (+ fallback por prefixo de CEP DF).
3. **Cadastro oficial de unidades (`InfoSaúde-DF` + `CNES/DATASUS`):**
   - A base curada `unidades-sus-df-v1-aprovado-2026-12-01` consolida **228** unidades únicas (deduplicando os 3 pares CEAF), normaliza `ra_canonica` em **228/228 (100%)** através de 30 RAs e enriquece via `/cnes/estabelecimentos` **180 CEPs**, **127 telefones** e **9** coordenadas que faltavam em UBS (totalizando **180/184 UBS** geolocalizadas; os 4 códigos CNES `0010944`, `7360584`, `7360606` e `7686455` retornaram `404` no CNES e permanecem `coord_verified=false`).

## Fato confirmado e objetivo

O [Busca Saúde UBS da SES/DF](https://info.saude.df.gov.br/busca-saude-ubs/) informa que endereço ou CEP residencial pode localizar a UBS de referência. A mesma página informa que farmácia básica, vacinação e urgência podem ser procuradas em qualquer UBS, independentemente da referência territorial. Portanto, a funcionalidade futura deve devolver **referência territorial** e **serviços disponíveis** como atributos distintos; referência não prova estoque nem elegibilidade.

## Descoberta obrigatória antes do código

Inspecionar a página oficial e o aplicativo incorporado, identificar os serviços realmente chamados, sua titularidade, URLs, métodos, parâmetros, esquemas, limites, data de observação e política de uso. Confirmar a origem da base de endereços/CEPs e a versão dos polígonos territoriais. Um endpoint observado publicamente não implica contrato de estabilidade nem autorização para uso ilimitado. Guardar exemplos reproduzíveis somente com **endereço público de teste**, sem residência real de usuário.

Se houver GeoServer, registrar `GetCapabilities`, camada, CRS, operação espacial, geometria e atributos retornados. Validar unidade, território e serviços contra o resultado do site oficial. Até completar essa etapa, nenhuma URL suposta entrará no contrato operacional.

## Fluxo previsto

1. Receber CEP ou endereço apenas para a consulta corrente. CEP genérico ou múltiplos endereços exige seleção explícita; não assumir o primeiro resultado.
2. Geocodificar o endereço escolhido e retornar coordenada com precisão/incerteza informada pelo provedor. Endereço sem ponto inequívoco pede esclarecimento.
3. Consultar o território oficial pela coordenada. Sem cobertura, fronteira ou sobreposição retornam estado explícito e orientação para consultar o site oficial; não escolher a UBS mais próxima silenciosamente.
4. Ligar território à unidade e serviços por identificador oficial estável, com versão/data da camada. Informar a UBS de referência como resultado territorial, não como confirmação de atendimento individual ou estoque.
5. Se qualquer serviço estiver indisponível, retornar erro temporário e link para o site oficial. Não reutilizar uma região de conversa anterior como resposta para um endereço novo.

Contrato proposto: entrada efêmera `{cep_or_address}`; saída `{status, selected_address_label?, territory_id?, ubs_id?, ubs_name?, services[], source_url, source_updated_at?, queried_at, ambiguity_options[]}`. `status` distingue `resolved`, `ambiguous_address`, `generic_cep`, `no_geocode`, `no_territory`, `overlapping_territories`, `service_unavailable`. Não retornar coordenadas completas ao modelo de linguagem nem registrá-las em logs.

## Privacidade e validação

CEP, endereço e coordenadas podem relacionar-se a pessoa identificável. Usar apenas os campos necessários, em memória e pelo tempo da requisição. Não gravar em banco, histórico de chat, cache, analytics, traces, exceções ou logs; aplicar redação de parâmetros inclusive em URLs e ferramentas de observabilidade. Antes da consulta, informar quais serviços externos receberão os dados. O texto “Usamos seu CEP ou endereço apenas para localizar sua UBS de referência. Não salvamos essas informações em nossos sistemas.” só poderá ser publicado após verificar esses controles e completar os destinatários externos efetivamente usados. Revisão de privacidade deve registrar finalidade, necessidade, transparência, segurança e base legal aplicável; ver [princípios da LGPD — Ministério da Saúde](https://www.gov.br/saude/pt-br/acesso-a-informacao/lgpd/principios/principios/).

Testes de aceite: endereço público com resultado igual ao site oficial, CEP genérico, endereços homônimos, fronteira e sobreposição, ausência de geocodificação, falha de cada provedor, ausência de vazamento de CEP/endereço/coordenadas em logs e histórico, e distinção entre referência territorial, serviços e estoque. Ativar somente após revisão de privacidade e dos provedores registrados.
