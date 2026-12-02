# Documentação do projeto

**Objetivo:** localizar os entregáveis semanais, especificações normativas, relatórios técnicos e guias operacionais do projeto **SUS Cidadão**, mantendo claro o estado de cada informação.

## 1. Entregáveis de Base de Conhecimento e RAG (Challenge 2)

- [Índice dos entregáveis](entregaveis/README.md) — entregáveis sob responsabilidade deste repositório (base de conhecimento e RAG).
- [Semana 2 — Primeiro mecanismo RAG](entregaveis/semana-02/README.md) — base de conhecimento, curadoria, releases `v5`–`v10`, indexação e recuperação.
- [Semana 3 — Respostas baseadas em evidências](entregaveis/semana-03/README.md) — comparação LLM × RAG, métricas RAGAS e revisão factual.

## 2. Especificações normativas

- [Especificação funcional do MVP](specs/SPEC-02-functional-mvp.md) — escopo, comportamentos, privacidade e aceite.
- [Arquitetura da Engenharia de Dados](specs/SPEC-00-architecture.md) — visão das camadas e responsabilidades.
- [Ingestão de dados vivos](specs/SPEC-01-eda-and-sync.md) — contratos técnicos e armazenamento temporal; ADR de storage permanece em análise.

## 3. Arquitetura, corpus e fontes

- [Arquitetura do RAG ampliado](specs/SPEC-04-rag-architecture.md)
- [Corpus e curadoria](specs/SPEC-07-corpus-curation.md)
- [Fontes complementares](fontes/fontes-complementares.md)
- [Levantamento inicial de fontes](fontes/levantamento-fontes.md)
- [InfoSaúde-DF no RAG](specs/SPEC-05-infosaude-live-api.md)
- [RAG híbrido com ChromaDB](specs/SPEC-06-chromadb-vectorstore.md)
- [RAG híbrido v7](specs/SPEC-09-rag-hibrido-v7.md)
- [CEP → UBS e privacidade](specs/SPEC-10-cep-ubs-privacidade.md) — frente separada.
- [Pipeline Medalhão, Painel HITL, Airflow 3 e RAG Híbrido (Fontes Complementares C01–C17)](specs/SPEC-11-complementares-medallion-airflow-chromadb.md) — **RemedIA**, Fase 1, Fase 2 e checklist de execução homologados.
- [Design System dos Painéis Visuais Minimalistas](specs/SPEC-12-design-system-paineis-hitl.md) — tokens do modo noturno preto (`#0c0d10`), alternância claro/escuro e padrões compartilhados via `scripts/_panel_theme.py`.

## 4. Avaliação, relatórios e publicação

- [Avaliação documental de RAG](specs/SPEC-03-golden-dataset-and-evaluation.md)
- [Avaliação científica das fontes complementares (ChromaDB + Gemini Embeddings 2)](reports/v11/avaliacao-complementares-chroma-gemini-embedding-2.md) — benchmark `lexical` × `vector` × `hybrid` ao vivo (**Hit@1 = 100%**, **MRR@5 = 1,0000**) no release `complementares-v1-aprovado-2026-11-29`.
- [Relatório de auditoria de deriva e governança HITL](reports/v11/relatorio-auditoria-deriva.md) — integridade Bronze `17/17` e trilha de aprovação humana.
- [Relatório Medalhão e integridade da v10](reports/v10/relatorio-medalhao-v10.md) — verificação `Bronze -> Silver -> Gold -> ChromaDB` do catálogo consolidado (`1.727` apresentações / `2.114` evidências).
- [Comparação LLM × RAG na v10](reports/v10/semana3-llm-rag-v10.md) — matriz de 8 cenários, multi-chunk (`hybrid`), RAGAS 0.4.3 e recomendações no release aprovado `v10`.
- [Semana 3: comparação LLM × RAG na v9 (histórico)](reports/v9/semana3-llm-rag-v9.md) — protocolo original, resultados de desenvolvimento/teste, RAGAS e revisão factual v9.
- [Revisão e publicação do corpus](specs/SPEC-08-publication.md)
- [Guia de métricas do RAG](../src/rag/README.md)
- Demais auditorias, validações e revisões de releases v6–v9 estão catalogadas no [índice de relatórios](reports/README.md).

## 5. Demonstrações e guias operacionais

- [Índice consolidado v5](demos/indice-consolidado-v5.md)
- [Demonstração chat v5 (antes/depois)](demos/demo-chat-v5.md)
- [Demonstração chat v5 com Gemini](demos/demo-chat-v5-modelo.md)
- [Demonstração busca progressiva e estoque](demos/demo-busca-progressiva-estoque.md)
- [Validação do chat v5](demos/validacao-chat-v5.md)
- [Regressão validada — Liraglutida](demos/regressao-liraglutida.md)
- [Guia de versionamento de dados (DVC + Drive)](guias/guia-dvc-drive.md)
- [Guia operacional — Pipeline Medalhão, Painel Visual HITL e Apache Airflow 3](guias/guia-airflow-complementares.md) — cobre as DAGs `remedia_complementary_sources_medallion` (`C01`–`C17`) e `remedia_consolidated_catalog_medallion` (`v10`).

## 6. Padrão editorial

- Cada documento começa com um título descritivo e uma linha **Objetivo**.
- Seções de segundo nível são numeradas em sequência; especificações usam etapas numeradas quando a ordem de entendimento ou execução é relevante.
- Quando aplicável, etapas de especificação usam **Objetivo**, **Requisitos ou regras** e **Critérios de conclusão**.
- Especificações e catálogos mantêm sua forma própria. Não se converte intenção em resultado nem observação em requisito.
- Usar Markdown consistente: níveis de título sem saltos, tabelas com cabeçalho, listas paralelas, comandos em blocos cercados e links relativos entre documentos.
- Declarar dependências, decisões em aberto, limitações e estado de revisão onde forem relevantes. Não preencher lacunas com decisões presumidas.

## PFPB — cadastro e recuperação

- [SPEC-13: ingestão, atualização e curadoria](specs/SPEC-13-pfpb-ingestao-atualizacao-curadoria-releases.md)
- [SPEC-14: recuperação e avaliação](specs/SPEC-14-pfpb-recuperacao-hibrida-avaliacao.md)
- [SPEC-15: integração na página de Farmácias do aplicativo](specs/SPEC-15-pfpb-integracao-pagina-farmacias.md)
- [Avaliação comparativa RAG PFPB (`dev` e `test` formais congelados)](reports/pfpb/avaliacao-comparativa-rag-pfpb.md)
- [Guia operacional PFPB](guias/guia-pfpb.md) — release Gold `pfpb-v1-aprovado-2026-12-01` publicado; portação para development separada.
