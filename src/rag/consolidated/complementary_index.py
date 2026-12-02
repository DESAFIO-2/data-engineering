"""Indexação vetorial retomável no ChromaDB para Fontes Complementares (RemedIA).

Usa `models/gemini-embedding-2` (ou qualquer instância compatível de Embeddings)
e organiza os índices por fingerprint do release Gold em `data/vectorstore/chroma/complementares/`.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

COMPLEMENTARY_COLLECTION_NAME = "remedia_complementares_consolidado"


def digest(raw: bytes) -> str:
    return sha256(raw).hexdigest()


def json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


@dataclass(frozen=True)
class ComplementaryRelease:
    """Release Gold imutável das fontes complementares (C01-C17)."""

    folder: Path
    manifest: dict[str, Any]
    parents: list[dict[str, Any]]
    chunks: list[dict[str, Any]]
    exclusions: list[dict[str, Any]]
    domain_review: dict[str, Any]
    parents_by_id: dict[str, dict[str, Any]]
    fingerprint: str
    chunks_sha256: str

    @classmethod
    def load(cls, folder: Path) -> ComplementaryRelease:
        folder = folder.resolve()
        manifest_path = folder / "release.json"
        if not manifest_path.exists():
            raise FileNotFoundError(f"release.json não encontrado em {folder}")
        manifest_raw = manifest_path.read_bytes()
        manifest = json.loads(manifest_raw)
        if manifest.get("architecture") != "medallion-parent-child-gold":
            raise ValueError("Release não pertence à arquitetura medallion-parent-child-gold")

        parents_path = folder / "parent_sections.jsonl"
        chunks_path = folder / "chunks.jsonl"
        exclusions_path = folder / "exclusions.jsonl"
        review_path = folder / "domain_review.json"
        for req_path in (parents_path, chunks_path, exclusions_path, review_path):
            if not req_path.exists():
                raise FileNotFoundError(f"Artefato obrigatório ausente no release Gold: {req_path}")

        artifacts = manifest.get("artifacts", {})
        expected_hashes = {
            "parent_sections_sha256": parents_path,
            "chunks_sha256": chunks_path,
            "exclusions_sha256": exclusions_path,
            "domain_review_sha256": review_path,
        }
        for key, artifact_path in expected_hashes.items():
            raw_bytes = artifact_path.read_text(encoding="utf-8").encode("utf-8")
            actual_hash = sha256(raw_bytes).hexdigest()
            if artifacts.get(key) != actual_hash:
                raise ValueError(f"Hash divergente para {artifact_path.name} ({key})")

        parents = _load_jsonl(parents_path)
        chunks = _load_jsonl(chunks_path)
        exclusions = _load_jsonl(exclusions_path)
        domain_review = json.loads(review_path.read_text(encoding="utf-8"))

        excluded_ids = {str(item["section_id"]) for item in exclusions}
        for parent in parents:
            if parent["section_id"] in excluded_ids:
                raise ValueError(
                    "Seção excluída/suspensa vazou para parent_sections: "
                    f"{parent['section_id']}"
                )
            if parent.get("review_status") not in {"approved", "corrected"}:
                raise ValueError(f"Seção não homologada em parent_sections: {parent['section_id']}")
        for chunk in chunks:
            if chunk["parent_section_id"] in excluded_ids:
                raise ValueError(
                    f"Chunk de seção excluída/suspensa vazou para chunks.jsonl: {chunk['chunk_id']}"
                )

        parents_by_id = {str(p["section_id"]): p for p in parents}
        for chunk in chunks:
            if chunk["parent_section_id"] not in parents_by_id:
                raise ValueError(
                    f"Chunk órfão sem Seção Pai correspondente: {chunk['chunk_id']}"
                )

        return cls(
            folder=folder,
            manifest=manifest,
            parents=parents,
            chunks=chunks,
            exclusions=exclusions,
            domain_review=domain_review,
            parents_by_id=parents_by_id,
            fingerprint=digest(manifest_raw)[:24],
            chunks_sha256=str(artifacts["chunks_sha256"]),
        )


def complementary_index_location(
    base: Path,
    release: ComplementaryRelease,
    model: str,
) -> Path:
    """Diretório isolado por fingerprint do release Gold + modelo de embedding."""
    key = digest(
        f"{release.fingerprint}|{release.chunks_sha256}|{model}|langchain_google_genai.embed_documents".encode()
    )[:24]
    return base / "complementares" / key


def _complementary_store(location: Path, embeddings: Any) -> Any:
    from langchain_chroma import Chroma

    return Chroma(
        collection_name=COMPLEMENTARY_COLLECTION_NAME,
        embedding_function=embeddings,
        persist_directory=str(location),
    )


def _chunk_metadata(chunk: dict[str, Any], release_id: str) -> dict[str, str | bool]:
    return {
        "chunk_id": str(chunk["chunk_id"]),
        "parent_section_id": str(chunk["parent_section_id"]),
        "source_id": str(chunk["source_id"]),
        "escopo": str(chunk["escopo"]),
        "instituicao": str(chunk["instituicao"]),
        "canal_servico": str(chunk["canal_servico"]),
        "territory": str(chunk["territory"]),
        "vigente": bool(chunk.get("vigente", True)),
        "homologado": True,
        "release_id": release_id,
        "source_url": str(chunk.get("source_url", "")),
        "parent_section_sha256": str(chunk.get("parent_section_sha256", "")),
    }


def build_complementary_index(
    release: ComplementaryRelease,
    base: Path,
    model: str,
    embeddings: Any,
    batch_size: int = 32,
    requests_per_minute: int = 80,
) -> Path:
    """Constrói de forma retomável o índice ChromaDB dos Child Chunks complementares."""
    from langchain_core.documents import Document

    if not 1 <= batch_size <= 128:
        raise ValueError("batch_size inválido")
    if not 1 <= requests_per_minute <= 100000:
        raise ValueError("requests_per_minute inválido")

    location = complementary_index_location(base, release, model)
    location.mkdir(parents=True, exist_ok=True)
    marker = location / "index.json"
    release_id = str(release.manifest.get("release_id", ""))
    expected_marker: dict[str, Any] = {
        "project": "RemedIA",
        "release_id": release_id,
        "release_fingerprint": release.fingerprint,
        "chunks_sha256": release.chunks_sha256,
        "embedding_model": model,
        "embedding_api": "langchain_google_genai.embed_documents",
        "count": len(release.chunks),
    }
    if marker.exists() and any(
        json.loads(marker.read_bytes()).get(k) != v for k, v in expected_marker.items()
    ):
        raise ValueError("Índice complementar existente incompatível com o release atual")

    store = _complementary_store(location, embeddings)
    current = store.get(include=["documents"])
    expected_texts = {str(c["chunk_id"]): str(c["text"]) for c in release.chunks}
    if any(
        cid not in expected_texts or text != expected_texts[cid]
        for cid, text in zip(current["ids"], current["documents"], strict=True)
    ):
        raise ValueError("Índice complementar contém IDs ou textos divergentes")

    present = set(current["ids"])
    pending = [c for c in release.chunks if str(c["chunk_id"]) not in present]
    for start in range(0, len(pending), batch_size):
        batch_started = time.monotonic()
        batch = pending[start : start + batch_size]
        docs = [
            Document(
                page_content=str(c["text"]),
                metadata=_chunk_metadata(c, release_id=release_id),
            )
            for c in batch
        ]
        for attempt in range(6):
            try:
                store.add_documents(docs, ids=[str(c["chunk_id"]) for c in batch])
                break
            except Exception as exc:
                if re.search(
                    r"(?:per day limit exceeded|daily quota|requests per day)", str(exc), re.I
                ):
                    raise RuntimeError(
                        "Cota diária de embeddings esgotada; índice parcial "
                        "preservado para retomada"
                    ) from exc
                if attempt == 5 or not re.search(
                    r"429|RESOURCE_EXHAUSTED|503|UNAVAILABLE|500|INTERNAL", str(exc), re.I
                ):
                    raise
                retry = re.search(r"retry in ([\d.]+)s", str(exc), re.I)
                delay = float(retry.group(1)) + 3 if retry else 10 * 2**attempt
                time.sleep(min(90, max(5, delay)))
        minimum_seconds = 60 * len(batch) / requests_per_minute
        remaining = minimum_seconds - (time.monotonic() - batch_started)
        if remaining > 0 and start + len(batch) < len(pending):
            time.sleep(remaining)

    indexed = store.get(include=["documents"])
    if {
        cid: text for cid, text in zip(indexed["ids"], indexed["documents"], strict=True)
    } != expected_texts:
        raise ValueError("Índice complementar incompleto ou divergente")

    vectors = store.get(include=["embeddings"])["embeddings"]
    dimensions = {len(v) for v in vectors}
    if len(dimensions) != 1 or next(iter(dimensions)) < 1:
        raise ValueError("Dimensões dos embeddings complementares inconsistentes")

    expected_marker["embedding_dimension"] = next(iter(dimensions))
    temp = location / "index.tmp"
    temp.write_bytes(json_bytes(expected_marker))
    temp.replace(marker)
    return location


def open_complementary_index(
    release: ComplementaryRelease,
    base: Path,
    model: str,
    embeddings: Any,
) -> Any:
    """Abre e valida um índice ChromaDB já construído para o release Gold."""
    location = complementary_index_location(base, release, model)
    marker = location / "index.json"
    if not marker.exists():
        raise FileNotFoundError(
            f"Índice ChromaDB das complementares não construído em {location}"
        )
    store = _complementary_store(location, embeddings)
    indexed = store.get(include=["documents"])
    expected_texts = {str(c["chunk_id"]): str(c["text"]) for c in release.chunks}
    if {
        cid: text for cid, text in zip(indexed["ids"], indexed["documents"], strict=True)
    } != expected_texts:
        raise ValueError("Índice complementar incompleto ou alterado")

    saved = json.loads(marker.read_bytes())
    expected_marker = {
        "release_fingerprint": release.fingerprint,
        "chunks_sha256": release.chunks_sha256,
        "embedding_model": model,
        "embedding_api": "langchain_google_genai.embed_documents",
        "count": len(release.chunks),
    }
    if any(saved.get(k) != v for k, v in expected_marker.items()):
        raise ValueError("Marcador index.json do índice complementar divergente")

    vectors = store.get(include=["embeddings"])["embeddings"]
    if any(len(v) != saved.get("embedding_dimension") for v in vectors):
        raise ValueError("Dimensão dos vetores do índice complementar divergente")
    return store


def _chroma_where(filters: dict[str, Any] | None) -> dict[str, Any] | None:
    if not filters:
        return None
    clauses: list[dict[str, Any]] = []
    for k, v in sorted(filters.items()):
        if v is not None:
            clauses.append({k: v})
    if not clauses:
        return None
    if len(clauses) == 1:
        return clauses[0]
    return {"$and": clauses}


def vector_ranks_complementary(
    question: str,
    store: Any,
    allowed_ids: set[str],
    where_filters: dict[str, Any] | None = None,
    vec_k: int = 25,
) -> list[tuple[str, float]]:
    """Executa busca vetorial filtrada no ChromaDB, ordenando `(chunk_id, distance)`."""
    if not allowed_ids:
        return []
    k = min(max(vec_k, 1), max(len(allowed_ids), 1))
    where = _chroma_where(where_filters)
    kwargs: dict[str, Any] = {"k": k}
    if where is not None:
        kwargs["filter"] = where

    if hasattr(store, "similarity_search_with_score"):
        raw_scored = store.similarity_search_with_score(question, **kwargs)
        filtered = [
            (str(doc.metadata["chunk_id"]), float(score))
            for doc, score in raw_scored
            if str(doc.metadata.get("chunk_id")) in allowed_ids
        ]
        filtered.sort(key=lambda item: item[1])
        seen: set[str] = set()
        deduped: list[tuple[str, float]] = []
        for cid, score in filtered:
            if cid not in seen:
                seen.add(cid)
                deduped.append((cid, score))
        return deduped

    raw_docs = store.similarity_search(question, **kwargs)
    seen_ids: set[str] = set()
    ordered: list[tuple[str, float]] = []
    for idx, doc in enumerate(raw_docs):
        cid = str(doc.metadata.get("chunk_id", ""))
        if cid in allowed_ids and cid not in seen_ids:
            seen_ids.add(cid)
            ordered.append((cid, float(idx)))
    return ordered
