# Avaliação Científica — Fontes Complementares RemedIA (`C01`–`C17`)

- **Data (UTC):** `2026-11-30T01:09:04Z`
- **Release Gold:** `complementares-v1-aprovado-2026-11-29`
- **Backend Vetorial:** ChromaDB + `models/gemini-embedding-2`
- **Casos Avaliados:** `24`

## Matriz Comparativa (`lexical` × `vector` × `hybrid`)

| Estratégia | Hit@1 | Hit@3 | MRR@5 | Precisão de Canal | Acurácia Abstenção | Vazamento Excluídos |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **lexical** | 94.74% | 100.00% | 0.9737 | 100.00% | 100.00% | 0 |
| **vector** | 100.00% | 100.00% | 1.0000 | 100.00% | 100.00% | 0 |
| **hybrid** | 100.00% | 100.00% | 1.0000 | 100.00% | 100.00% | 0 |

## Conclusão de Engenharia

- Todas as consultas positivas retornam a **Seção Pai íntegra** (`parent_sections.jsonl`) após ranqueamento RRF nos *Child Chunks* com cabeçalho contextual `[Projeto: RemedIA | ...]`;
- Zero vazamentos das seções `C10-S01` (`rejected`) e `C06-Q06` (`suspended`);
- Gate CRAG-lite bloqueia consultas sobre estoque em tempo real, posologia clínica, `X01` (POMED), `X02` (LF-LAM) e injeção de prompt.
