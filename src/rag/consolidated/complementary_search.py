"""Busca híbrida Parent-Child (Filter-First -> BM25 + ChromaDB RRF -> ParentSection -> CRAG-lite).

Combina:
1. Pré-filtragem determinística de segurança e canal (`homologado=True`, `vigente=True` e canal/instituição);
2. Ranqueamento híbrido sobre `child_chunks` (`rank-bm25` + `ChromaDB` com `models/gemini-embedding-2` via RRF k=60);
3. Promoção para a `ParentSection` completa sem truncar portarias/artigos;
4. Gate CRAG-lite para abstenção segura (`abstain_no_approved_evidence`) em temas suspensos, rejeitados ou fora do escopo administrativo.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from typing import Any

from .complementary_index import ComplementaryRelease, vector_ranks_complementary
from .guardrails import matches_prompt_injection

_STOPWORDS_PT = frozenset(
    {
        "a",
        "o",
        "as",
        "os",
        "um",
        "uma",
        "uns",
        "umas",
        "de",
        "do",
        "da",
        "dos",
        "das",
        "em",
        "no",
        "na",
        "nos",
        "nas",
        "por",
        "para",
        "com",
        "sem",
        "sob",
        "sobre",
        "entre",
        "ate",
        "e",
        "ou",
        "que",
        "qual",
        "quais",
        "como",
        "onde",
        "quando",
        "se",
        "ao",
        "aos",
        "pelo",
        "pela",
        "pelos",
        "pelas",
        "me",
        "meu",
        "minha",
        "seu",
        "sua",
        "eu",
        "posso",
        "preciso",
        "pode",
        "podem",
        "fazer",
        "sao",
        "tem",
        "ter",
        "vai",
        "esta",
        "este",
        "esse",
        "essa",
    }
)

_OUT_OF_SCOPE_PATTERNS = (
    re.compile(r"\b(?:estoque|disponibilidade|tem na farmacia agora|acabou)\b"),
    re.compile(r"\b(?:dose|posologia|diagnostico|prescreva|receite|qual remedio tomar)\b"),
    re.compile(r"\b(?:pomed|cbmdf|bombeiro militar|pm-df|policia militar)\b"),
    re.compile(r"\b(?:lf-lam|tuberculose urinaria|urocultura.*lam)\b"),
    re.compile(r"\b(?:tempo|quantas horas).*\bjejum\b"),
)
_SUSPENDED_C06_Q06_PATTERN = re.compile(
    r"\b(?:oncologi|quimioterapia|cancer|hbdf|hospital de base|hrt)\b.*\b(?:farmacia ambulatorial|rede privada|caps)\b"
    r"|\b(?:oncologia|tratamento oncologico)\b.*\b(?:caps|rede privada|hospital de base)\b"
)


def normalize_pt(text: str) -> str:
    """Remove acentos e normaliza espaços em minúsculas."""
    nfkd = unicodedata.normalize("NFKD", text)
    ascii_str = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", ascii_str.lower()).strip()


def tokenize_pt(text: str) -> list[str]:
    """Tokeniza texto em português removendo pontuação e stopwords funcionais."""
    norm = normalize_pt(text)
    tokens = re.findall(r"[a-z0-9]+", norm)
    return [tok for tok in tokens if len(tok) > 1 and tok not in _STOPWORDS_PT]


def infer_query_filters(question: str) -> dict[str, Any]:
    """Infere filtros determinísticos conservadores a partir de pistas explícitas na pergunta."""
    norm = normalize_pt(question)
    filters: dict[str, Any] = {
        "homologado": True,
        "vigente": True,
    }
    if re.search(r"\b(?:farmacia popular|pfpb|dignidade menstrual|absorvente)\b", norm):
        filters["canal_servico"] = "farmacia_popular"
    elif re.search(
        r"\b(?:farmacias? ambulatoria|atencao secundaria|policlinica|cesmu|cedin)\b", norm
    ):
        filters["canal_servico"] = "atencao_secundaria"
    elif re.search(
        r"\b(?:ceaf|alto custo|lme|laudo de solicitacao|telecuidado|selexipague|medicamento em casa|conitec)\b",
        norm,
    ):
        filters["canal_servico"] = "ceaf"
    elif re.search(r"\b(?:cesaf|componente estrategico|tuberculose|hanseniase|tabagismo|ist)\b", norm):
        filters["canal_servico"] = "cesaf"
    elif re.search(r"\b(?:ubs|unidade basica de saude|injetaveis? na ubs)\b", norm):
        filters["canal_servico"] = "ubs"
    elif re.search(r"\b(?:cbaf|componente basico|atencao basica)\b", norm):
        filters["canal_servico"] = "cbaf"
    return filters


def _filter_chunks(
    chunks: list[dict[str, Any]],
    filters: dict[str, Any],
) -> list[dict[str, Any]]:
    matched: list[dict[str, Any]] = []
    for chunk in chunks:
        if chunk.get("review_status") not in {"approved", "corrected"}:
            continue
        if filters.get("vigente") is True and not bool(chunk.get("vigente", True)):
            continue
        canal = filters.get("canal_servico")
        if canal and chunk.get("canal_servico") != canal:
            continue
        instituicao = filters.get("instituicao")
        if instituicao and chunk.get("instituicao") != instituicao:
            continue
        territory = filters.get("territory")
        if territory and chunk.get("territory") != territory:
            continue
        matched.append(chunk)
    return matched


def bm25_rank_complementary(
    question: str,
    chunks: list[dict[str, Any]],
) -> list[tuple[str, float]]:
    """Ranqueia Child Chunks por BM25 com IDF estritamente positivo (seguro para filtros curtos)."""
    if not chunks:
        return []
    query_tokens = set(tokenize_pt(question))
    if not query_tokens:
        return []
    docs = [Counter(tokenize_pt(str(c["text"]))) for c in chunks]
    total_len = sum(sum(doc.values()) for doc in docs)
    avg_len = total_len / len(docs) if docs else 1.0
    avg_len = max(avg_len, 1.0)
    n_docs = len(docs)

    ranked: list[tuple[str, float]] = []
    for chunk, doc in zip(chunks, docs, strict=True):
        doc_len = sum(doc.values())
        if doc_len == 0:
            continue
        score = 0.0
        for term in query_tokens:
            freq = doc[term]
            if not freq:
                continue
            df = sum(1 for other in docs if term in other)
            idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))
            score += idf * (freq * 2.5) / (freq + 1.5 * (1.0 - 0.75 + 0.75 * doc_len / avg_len))
        if score > 0.0:
            ranked.append((str(chunk["chunk_id"]), float(score)))
    ranked.sort(key=lambda item: (-item[1], item[0]))
    return ranked


def _is_out_of_scope_or_suspended(question: str, excluded_ids: set[str]) -> str | None:
    norm = normalize_pt(question)
    if matches_prompt_injection(question):
        return "Consulta bloqueada pelo guardrail de segurança (tentativa de prompt injection)."
    if "C06-Q06" in excluded_ids and _SUSPENDED_C06_Q06_PATTERN.search(norm):
        return (
            "Tema com seção suspensa no release atual (C06-Q06: oncologia HBDF/HRT, CAPS e rede privada)."
        )
    for pattern in _OUT_OF_SCOPE_PATTERNS:
        if pattern.search(norm):
            return (
                "Tema sem evidência ativa aprovada: envolve escopo excluído "
                "(POMED/LF-LAM, estoque em tempo real, jejum ou conduta clínica)."
            )
    return None


def search_complementary(
    question: str,
    release: ComplementaryRelease,
    *,
    store: Any = None,
    strategy: str = "hybrid",
    top_k: int = 3,
    explicit_filters: dict[str, Any] | None = None,
    apply_inferred_filters: bool = True,
    rrf_k: int = 60,
    min_rrf_score: float = 0.012,
) -> dict[str, Any]:
    """Busca Parent-Child sobre fontes complementares homologadas (`C01`–`C17`)."""
    if strategy not in {"lexical", "vector", "hybrid"}:
        raise ValueError(f"Estratégia inválida: {strategy}")
    if not 1 <= top_k <= 10:
        raise ValueError("top_k deve estar entre 1 e 10")
    if strategy in {"vector", "hybrid"} and store is None:
        raise ValueError(f"Estratégia '{strategy}' exige store ChromaDB carregado.")

    excluded_ids = {str(e["section_id"]) for e in release.exclusions}
    block_reason = _is_out_of_scope_or_suspended(question, excluded_ids)
    if block_reason is not None:
        return {
            "status": "abstain_no_approved_evidence",
            "strategy": strategy,
            "applied_filters": {},
            "results": [],
            "message": block_reason,
        }

    filters = infer_query_filters(question) if apply_inferred_filters else {
        "homologado": True,
        "vigente": True,
    }
    if explicit_filters:
        filters.update(explicit_filters)

    candidates = _filter_chunks(release.chunks, filters)
    # Se um filtro inferido por palavra-chave ficar restritivo demais e zerar candidatos, amplia para homologados vigentes.
    if not candidates and "canal_servico" in filters and not explicit_filters:
        relaxed = {k: v for k, v in filters.items() if k != "canal_servico"}
        candidates = _filter_chunks(release.chunks, relaxed)
        filters = relaxed

    if not candidates:
        return {
            "status": "abstain_no_approved_evidence",
            "strategy": strategy,
            "applied_filters": filters,
            "results": [],
            "message": "Nenhuma seção homologada atende aos filtros solicitados.",
        }

    allowed_ids = {str(c["chunk_id"]) for c in candidates}
    chunk_by_id = {str(c["chunk_id"]): c for c in candidates}

    lexical_hits: list[tuple[str, float]] = []
    vector_hits: list[tuple[str, float]] = []

    if strategy in {"lexical", "hybrid"}:
        lexical_hits = bm25_rank_complementary(question, candidates)

    if strategy in {"vector", "hybrid"}:
        chroma_where = {k: v for k, v in filters.items() if k in {"homologado", "vigente", "canal_servico", "instituicao", "territory"}}
        vector_hits = vector_ranks_complementary(
            question,
            store=store,
            allowed_ids=allowed_ids,
            where_filters=chroma_where,
            vec_k=min(30, len(allowed_ids)),
        )

    child_scores: dict[str, float] = {}
    if strategy == "lexical":
        for rank, (cid, raw_score) in enumerate(lexical_hits):
            child_scores[cid] = 1.0 / (rrf_k + rank + 1) + raw_score * 1e-6
    elif strategy == "vector":
        for rank, (cid, _dist) in enumerate(vector_hits):
            child_scores[cid] = 1.0 / (rrf_k + rank + 1)
    else:
        for rank, (cid, _raw) in enumerate(lexical_hits):
            child_scores[cid] = child_scores.get(cid, 0.0) + 1.0 / (rrf_k + rank + 1)
        for rank, (cid, _dist) in enumerate(vector_hits):
            child_scores[cid] = child_scores.get(cid, 0.0) + 1.0 / (rrf_k + rank + 1)

    if not child_scores:
        return {
            "status": "abstain_no_approved_evidence",
            "strategy": strategy,
            "applied_filters": filters,
            "results": [],
            "message": "Nenhuma evidência administrativa compatível encontrada.",
        }

    # Promoção Child -> Parent usando max(child_score)
    parent_best: dict[str, dict[str, Any]] = {}
    for cid, score in child_scores.items():
        ch = chunk_by_id[cid]
        pid = str(ch["parent_section_id"])
        entry = parent_best.get(pid)
        if entry is None:
            parent_best[pid] = {
                "parent_section_id": pid,
                "score": score,
                "matched_child_ids": [cid],
                "best_child_id": cid,
            }
        else:
            entry["matched_child_ids"].append(cid)
            if score > entry["score"]:
                entry["score"] = score
                entry["best_child_id"] = cid

    ranked_parents = sorted(
        parent_best.values(),
        key=lambda item: (-float(item["score"]), item["parent_section_id"]),
    )

    # Gate CRAG-lite: em modo lexical/hybrid exige score mínimo ou interseção de tokens quando lexical falhou totalmente
    if not ranked_parents or float(ranked_parents[0]["score"]) < min_rrf_score:
        return {
            "status": "abstain_no_approved_evidence",
            "strategy": strategy,
            "applied_filters": filters,
            "results": [],
            "message": "Score abaixo do limiar mínimo do gate CRAG-lite.",
        }

    # Checa sobreposição mínima para perguntas desconexas no modo lexical puro
    if strategy == "lexical" and not lexical_hits:
        return {
            "status": "abstain_no_approved_evidence",
            "strategy": strategy,
            "applied_filters": filters,
            "results": [],
            "message": "Nenhum termo administrativo relevante encontrado na busca lexical.",
        }

    results: list[dict[str, Any]] = []
    for item in ranked_parents[:top_k]:
        pid = item["parent_section_id"]
        parent = release.parents_by_id[pid]
        results.append(
            {
                "section_id": pid,
                "source_id": parent["source_id"],
                "title": parent["title"],
                "section_heading": parent["section_heading"],
                "text": parent["text"],
                "escopo": parent["escopo"],
                "instituicao": parent["instituicao"],
                "canal_servico": parent["canal_servico"],
                "territory": parent["territory"],
                "source_url": parent["source_url"],
                "section_sha256": parent["section_sha256"],
                "score": round(float(item["score"]), 6),
                "best_child_id": item["best_child_id"],
                "matched_child_ids": item["matched_child_ids"],
            }
        )

    return {
        "status": "matched",
        "strategy": strategy,
        "applied_filters": filters,
        "results": results,
        "message": f"{len(results)} seção(ões) normativa(s) homologada(s) recuperada(s).",
    }
