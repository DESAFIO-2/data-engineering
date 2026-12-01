"""Filter-first BM25, ChromaDB cosine e fusão RRF para o cadastro PFPB."""

from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

from rag.pfpb.data import Release, digest, normalize, read, write

INDEX_RECIPE = "pfpb-cosine-v1"


class IndexUnavailableError(ValueError):
    """Índice ausente/incompatível; nunca autoriza fallback silencioso."""


def build_index(
    release: Release, base: Path, model: str, embeddings: Any, batch_size: int = 20
) -> Path:
    import chromadb

    if not 1 <= batch_size <= 128:
        raise ValueError("batch_size inválido")
    fingerprint = release.manifest["release_fingerprint"]
    location = base / digest([fingerprint, model, INDEX_RECIPE])[:24]
    location.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(location / "chroma"))
    collection = client.get_or_create_collection(
        "remedia_pfpb_consolidado", metadata={"hnsw:space": "cosine"}
    )
    # Cache separado por modelo e receita; independente do release para reuso incremental.
    cache_path = base / ("embedding-cache-" + digest([model, INDEX_RECIPE])[:24] + ".json")
    cache = read(cache_path) if cache_path.exists() else {}
    calls, reused = 0, 0
    rows = {r["establishment_id"]: r for r in release.records}
    for offset in range(0, len(release.chunks), batch_size):
        batch = release.chunks[offset : offset + batch_size]
        missing = {c["chunk_sha256"]: c["text"] for c in batch if c["chunk_sha256"] not in cache}
        if missing:
            values = embeddings.embed_documents(list(missing.values()))
            if len(values) != len(missing):
                raise ValueError("Provedor retornou quantidade incorreta de embeddings")
            for key, vector in zip(missing, values, strict=True):
                if not vector or not all(math.isfinite(v) for v in vector):
                    raise ValueError("Embedding inválido")
                cache[key] = vector
            calls += 1
            write(cache_path, cache)
        reused += len(batch) - len(missing)
        collection.upsert(
            ids=[c["establishment_id"] for c in batch],
            embeddings=[cache[c["chunk_sha256"]] for c in batch],
            documents=[c["text"] for c in batch],
            metadatas=[
                {
                    "establishment_id": c["establishment_id"],
                    "cnpj_digits": rows[c["establishment_id"]]["cnpj_digits"],
                    "ra_canonica": rows[c["establishment_id"]]["ra_canonica"] or "",
                    "cep_digits": rows[c["establishment_id"]]["cep_digits"] or "",
                    "chunk_sha256": c["chunk_sha256"],
                    "release_fingerprint": fingerprint,
                }
                for c in batch
            ],
        )
    dims = {len(cache[c["chunk_sha256"]]) for c in release.chunks}
    if len(dims) != 1 or collection.count() != len(release.chunks):
        raise ValueError("Dimensão/cardinalidade do índice incorreta")
    write(
        location / "index.json",
        dict(
            release_fingerprint=fingerprint,
            model=model,
            recipe=INDEX_RECIPE,
            embedding_dim=next(iter(dims)),
            count=collection.count(),
            embedding_calls=calls,
            reused_chunks=reused,
            indexed_tokens_estimated=sum(c["token_stats"]["tokens"] for c in release.chunks),
        ),
    )
    return location


class VectorIndex:
    def __init__(self, release: Release, location: Path, model: str, embeddings: Any) -> None:
        import chromadb

        try:
            metadata = read(location / "index.json")
            if (
                metadata["release_fingerprint"] != release.manifest["release_fingerprint"]
                or metadata["model"] != model
                or metadata["recipe"] != INDEX_RECIPE
            ):
                raise IndexUnavailableError("Índice incompatível com release/modelo")
            self.collection = chromadb.PersistentClient(
                path=str(location / "chroma")
            ).get_collection("remedia_pfpb_consolidado")
            if self.collection.count() != len(release.records):
                raise IndexUnavailableError("Índice incompleto")
            self.fingerprint = metadata["release_fingerprint"]
            self.dim = metadata["embedding_dim"]
            self.embeddings = embeddings
        except (OSError, KeyError, ValueError) as exc:
            raise IndexUnavailableError("Índice ausente ou incompatível") from exc

    def rank(self, question: str, eligible: set[str], limit: int) -> list[tuple[str, float]]:
        if not eligible:
            return []
        vector = self.embeddings.embed_query(question)
        if len(vector) != self.dim or not all(math.isfinite(v) for v in vector):
            raise IndexUnavailableError("Dimensão/valores da consulta incompatíveis")
        where: Any = {"establishment_id": {"$in": sorted(eligible)}}
        result = self.collection.query(
            query_embeddings=[vector],
            where=where,
            n_results=min(limit, len(eligible)),
            include=["distances"],
        )
        if result["distances"] is None:
            raise IndexUnavailableError("ChromaDB não retornou distâncias")
        return [
            (key, 1.0 - distance)
            for key, distance in zip(result["ids"][0], result["distances"][0], strict=True)
        ]


def tokens(text: str) -> list[str]:
    ignored = {
        "a",
        "o",
        "de",
        "da",
        "do",
        "das",
        "dos",
        "em",
        "no",
        "na",
        "e",
        "um",
        "uma",
        "farmacia",
        "farmacias",
        "popular",
        "pfpb",
        "df",
        "cadastro",
        "onde",
        "fica",
        "qual",
        "quais",
        "tem",
        "por",
        "favor",
        "endereco",
    }
    return [t for t in re.findall(r"\w+", normalize(text)) if t not in ignored]


def bm25(question: str, chunks: list[dict[str, Any]]) -> list[tuple[str, float]]:
    docs = [Counter(tokens(c["text"])) for c in chunks]
    average = sum(sum(d.values()) for d in docs) / max(1, len(docs)) or 1
    result = []
    for c, doc in zip(chunks, docs, strict=True):
        score = 0.0
        for token in set(tokens(question)):
            freq = doc[token]
            if freq:
                df = sum(token in d for d in docs)
                idf = math.log(1 + (len(docs) - df + 0.5) / (df + 0.5))
                score += (
                    idf * freq * 2.5 / (freq + 1.5 * (0.25 + 0.75 * sum(doc.values()) / average))
                )
        if score > 0:
            result.append((c["establishment_id"], score))
    return sorted(result, key=lambda pair: (-pair[1], pair[0]))


def search_pfpb(
    question: str,
    release: Release,
    *,
    strategy: str = "lexical",
    index: Any = None,
    filters: dict[str, str] | None = None,
    mode: str = "ranked",
    limit: int = 5,
    offset: int = 0,
    min_similarity: float = 0.65,
    rrf_k: int = 60,
) -> dict[str, Any]:
    if strategy not in ("lexical", "vector", "hybrid") or mode not in (
        "ranked",
        "listing",
        "count",
        "exact_id",
        "nearby",
        "contact",
    ):
        raise ValueError("Estratégia/modo inválido")
    if not 1 <= limit <= 100 or offset < 0 or rrf_k < 1 or not -1 <= min_similarity <= 1:
        raise ValueError("Paginação/limiar inválido")
    filters = dict(filters or {})
    if set(filters) - {"cnpj_digits", "ra_canonica", "cep_digits", "subarea"}:
        raise ValueError("Filtro desconhecido")
    if mode == "exact_id" and not filters.get("cnpj_digits"):
        raise ValueError("exact_id exige CNPJ explícito")
    for key, size in (("cnpj_digits", 14), ("cep_digits", 8)):
        if key in filters:
            filters[key] = re.sub(r"\D", "", filters[key])
            if len(filters[key]) != size:
                raise ValueError(f"{key} inválido")
    eligible = [
        r
        for r in release.records
        if all(normalize(str(r.get(k) or "")) == normalize(v) for k, v in filters.items())
    ]
    query = normalize(question)
    status = "matched"
    ranked: list[tuple[str, Any]] = []
    if re.search(r"\b(estoque|saldo|disponibilidade|disponivel|tem .* agora)\b", query):
        status = "unavailable_info"
    elif mode == "nearby":
        status = "unavailable_info" if filters else "missing_location"
    elif not eligible:
        status = "no_results"
    elif mode == "ranked":
        if strategy != "lexical" and (
            index is None or index.fingerprint != release.manifest["release_fingerprint"]
        ):
            raise IndexUnavailableError("Índice compatível obrigatório")
        ids = {r["establishment_id"] for r in eligible}
        chunks = [c for c in release.chunks if c["establishment_id"] in ids]
        lexical = bm25(question, chunks)
        vector = index.rank(question, ids, len(ids)) if strategy != "lexical" else []
        vector = [(key, score) for key, score in vector if score >= min_similarity]
        if strategy == "lexical":
            ranked = lexical
        elif strategy == "vector":
            ranked = vector
        else:
            scores: dict[str, float] = {}
            for ranking in (lexical, vector):
                for position, (key, _) in enumerate(ranking, 1):
                    scores[key] = scores.get(key, 0.0) + 1 / (rrf_k + position)
            ranked = sorted(scores.items(), key=lambda p: (-p[1], p[0]))
        if not ranked:
            status = "no_results"
        name_matches = [r for r in eligible if normalize(r["name"]) == query]
        if len(name_matches) > 1 and not filters:
            status = "ambiguous_query"
    else:
        ranked = [
            (r["establishment_id"], None)
            for r in sorted(eligible, key=lambda r: (normalize(r["name"]), r["establishment_id"]))
        ]
        if mode == "contact" and all(not r.get("phone") for r in eligible):
            status = "unavailable_info"
    by_id = {r["establishment_id"]: r for r in eligible}
    records = [by_id[key] | {"score": score} for key, score in ranked[offset : offset + limit]]
    if mode == "count":
        records = []
    context = [
        {
            "establishment_id": r["establishment_id"],
            "name": r["name"],
            "address": r["address"],
            "ra_canonica": r["ra_canonica"],
            "google_maps_url": r["google_maps_url"],
            "phone": r["phone"],
            "source": r["source"],
            "sheet_name": r["sheet_name"],
            "source_row": r["source_row"],
        }
        for r in records[:5]
    ]
    return dict(
        status=status,
        query_mode=mode,
        strategy=strategy if mode == "ranked" else "structured",
        filters_applied=filters,
        total_filtered=len(eligible),
        total_matches=len(ranked),
        records=records,
        next_offset=offset + limit if offset + limit < len(ranked) and mode != "count" else None,
        release=release.manifest,
        stock_realtime=False,
        context=context,
        token_usage={
            "context_tokens": math.ceil(len(str(context)) / 4),
            "estimated": True,
            "method": "heuristic_chars_div_4",
        },
    )


def render_reply(result: dict[str, Any]) -> str:
    messages = {
        "no_results": "Nenhum cadastro aprovado corresponde à consulta.",
        "ambiguous_query": "Há estabelecimentos homônimos; informe RA ou endereço.",
        "missing_location": "Informe a região para consultar os cadastros.",
        "unavailable_info": "A base não comprova estoque, contato ausente ou proximidade exata.",
    }
    lines = [messages.get(result["status"], f"Cadastros encontrados: {result['total_filtered']}.")]
    for r in result["context"]:
        source = r["source"]
        source_label = source.get("source_url") or source.get(
            "source_filename", "arquivo fornecido"
        )
        lines.append(
            f"- {r['name']} — {r['address']} — {r['google_maps_url']}\n"
            f"  Fonte: {source_label}; "
            f"atualização declarada "
            f"{source['source_declared_updated_at']}; aba {r['sheet_name']}, "
            f"linha {r['source_row']}."
        )
    if result["next_offset"] is not None:
        lines.append(f"Há mais resultados; próxima posição: {result['next_offset']}.")
    lines.append("Credenciamento na lista não comprova operação atual nem estoque.")
    return "\n".join(lines)
