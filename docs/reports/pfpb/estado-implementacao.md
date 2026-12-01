# PFPB — estado da implementação

> Atualização: o lote corrente passou para outubro, com 412 candidatos. Este documento registra o estado anterior de junho; consulte [a migração de outubro](migracao-outubro.md).

## Entrega técnica

SPEC-13 e SPEC-14 consolidadas; candidatos JSONL, normalização territorial conservadora, painel HTML, revisão com hashes, publicação imutável, atualização manual, recuperação lexical/vetorial/híbrida, indexação ChromaDB, benchmark com protocolo congelado e integração aditiva ao chat implementados. Guia: `docs/guias/guia-pfpb.md`.

## Lote observado

- Registros: 419; decisões humanas persistidas: 0.
- RA canônica reconhecida por alias revisável: 290; RA desconhecida: 129.
- Flags de qualidade: {'unmapped_ra': 129, 'possible_test_establishment': 2}.
- CEP, telefone e coordenadas: ausentes neste snapshot.
- Dois nomes indicam testes/homologação do DATASUS: conferir no painel antes de decidir exclusão. Permanecem pendentes, sem exclusão automática.
- Hash XLSX e data declarada permanecem no manifesto do lote; 419 é observação desse snapshot.

## Verificação realizada

- 20 testes PFPB passaram, incluindo ChromaDB real com embeddings **sintéticos declarados**, filtros antes do top-k, reuso de embeddings, hashes, gate, atualização e roteamento do chat.
- Ruff passou nos arquivos alterados e mypy passou no módulo PFPB e nos testes novos.
- Suíte ampliada de RAG: 260 passaram, 14 falharam, 1 pulado, 146 deselecionados. Falhas em artefatos legados de revisão ausentes/divergentes e abertura SQLite no ChromaDB em testes do benchmark consolidado. Nenhum relaxamento de governança foi feito para contornar essas falhas.
- Painel conferido em navegador: 419 pendentes, filtro de RA funcionando, filtro de testes/homologação mostrando 2 registros, tema claro/escuro funcionando e salvamento sem revisor/justificativa recusado. Nenhuma decisão humana foi preenchida pelo agente.
- Gate exercitado sobre o lote real: `Gate Gold: pendências de revisão humana`.

## Etapas pendentes de pessoa revisora

1. Conferir os cadastros e decidir no painel, especialmente RA desconhecida e registros de teste.
2. Revisar os 70 casos rascunho de benchmark (35 dev, 35 test), ampliar representatividade quando necessário e aprovar os rótulos; os casos ranqueados não recebem filtro CNPJ para evitar comparação artificial de um único candidato.
3. Publicar o Gold somente após zerar pendências; construir o índice com o provedor real e executar dev/test pelo protocolo documentado.

**Não há release PFPB aprovado, índice vetorial oficial ou métricas semânticas reais ainda.** A geração desses artefatos está bloqueada pela revisão humana exigida, não por aprovação automática dos testes. Nenhuma mudança foi feita no `development` e não foi criado agendamento automático.
