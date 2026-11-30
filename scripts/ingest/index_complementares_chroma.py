"""Constrói ou valida o índice vetorial ChromaDB (`models/gemini-embedding-2`) das Fontes Complementares."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from rag.consolidated.complementary_index import (
    ComplementaryRelease,
    build_complementary_index,
    open_complementary_index,
)
from rag.core.config import DEFAULT_EMBEDDING_MODEL, ROOT, get_settings
from rag.core.providers import google_embeddings

DEFAULT_COMPLEMENTARY_RELEASE = ROOT / "data/releases/complementares-v1-aprovado-2026-11-29"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--release-dir",
        type=Path,
        default=DEFAULT_COMPLEMENTARY_RELEASE,
        help="Diretório do release Gold aprovado das fontes complementares.",
    )
    parser.add_argument(
        "--vector-dir",
        type=Path,
        default=None,
        help="Diretório raiz do ChromaDB (padrão: APP_RAG_VECTOR_DIR / data/vectorstore/chroma).",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=None,
        help="Modelo de embedding (padrão: models/gemini-embedding-2).",
    )
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--rpm", type=int, default=80)
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Apenas valida o índice existente sem chamar a API de embeddings.",
    )
    args = parser.parse_args()

    settings = get_settings()
    model = args.model or settings.rag_embedding_model or DEFAULT_EMBEDDING_MODEL
    vector_dir = args.vector_dir or (ROOT / settings.rag_vector_dir)
    release = ComplementaryRelease.load(args.release_dir)

    if not settings.has_google_api_key:
        raise RuntimeError(
            "Nenhuma chave APP_GOOGLE_API_KEY configurada no .env para models/gemini-embedding-2."
        )

    keys = settings.google_api_keys
    embeddings = google_embeddings(model, keys[0], fallback_keys=keys[1:])

    if args.verify_only:
        open_complementary_index(release, base=vector_dir, model=model, embeddings=embeddings)
        print(
            json.dumps(
                {
                    "status": "verified",
                    "release_id": release.manifest["release_id"],
                    "model": model,
                    "chunks": len(release.chunks),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    location = build_complementary_index(
        release=release,
        base=vector_dir,
        model=model,
        embeddings=embeddings,
        batch_size=args.batch_size,
        requests_per_minute=args.rpm,
    )
    print(
        json.dumps(
            {
                "status": "indexed",
                "release_id": release.manifest["release_id"],
                "model": model,
                "location": str(location),
                "chunks": len(release.chunks),
                "parents": len(release.parents),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
