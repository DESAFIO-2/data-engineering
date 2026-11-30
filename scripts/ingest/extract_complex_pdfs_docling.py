"""Extrator offline de PDFs complexos (tabelas multi-coluna e protocolos F13) com Docling opcional.

Usa `docling` (`DocumentConverter`) quando instalado via `uv sync --extra docling` e faz fallback
automático e seguro para `pdfplumber` (já instalado no ambiente padrão do RemedIA).
Todas as seções extraídas entram na camada Silver com `review_status="pending"` para validação no Painel Visual.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts.ingest.build_complementary_silver import ROOT, SILVER_DIR

DEFAULT_PENDING_CANDIDATES = SILVER_DIR / "f13_docling_candidates.jsonl"


def _format_markdown_table(table: list[list[str | None]]) -> str:
    clean_rows = [
        [(" ".join((cell or "").split())).strip() for cell in row]
        for row in table
        if any(cell and cell.strip() for cell in row)
    ]
    if not clean_rows:
        return ""
    width = max(len(r) for r in clean_rows)
    padded = [r + [""] * (width - len(r)) for r in clean_rows]
    lines = ["| " + " | ".join(padded[0]) + " |", "| " + " | ".join("---" for _ in range(width)) + " |"]
    for row in padded[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def extract_pdf_to_markdown(pdf_path: Path, *, prefer_docling: bool = True) -> dict[str, Any]:
    """Converte um PDF em Markdown estruturado usando Docling (se instalado) ou pdfplumber."""
    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF não encontrado: {pdf_path}")

    if prefer_docling:
        try:
            from docling.document_converter import DocumentConverter  # type: ignore[import-not-found]

            converter = DocumentConverter()
            result = converter.convert(str(pdf_path))
            markdown = result.document.export_to_markdown()
            return {
                "engine": "docling",
                "markdown": markdown.strip(),
                "pdf_sha256": hashlib.sha256(pdf_path.read_bytes()).hexdigest(),
            }
        except ImportError:
            pass

    import pdfplumber

    page_blocks: list[str] = []
    with pdfplumber.open(str(pdf_path)) as pdf:
        for idx, page in enumerate(pdf.pages, start=1):
            parts: list[str] = [f"## Página {idx}"]
            text = (page.extract_text() or "").strip()
            if text:
                parts.append(text)
            for tbl in page.extract_tables() or []:
                md_tbl = _format_markdown_table(tbl)
                if md_tbl:
                    parts.append(md_tbl)
            if len(parts) > 1:
                page_blocks.append("\n\n".join(parts))

    return {
        "engine": "pdfplumber_fallback",
        "markdown": "\n\n".join(page_blocks).strip(),
        "pdf_sha256": hashlib.sha256(pdf_path.read_bytes()).hexdigest(),
    }


def extract_manifest_pdfs_to_silver_candidates(
    *,
    manifest_path: Path,
    output_jsonl: Path = DEFAULT_PENDING_CANDIDATES,
    prefer_docling: bool = True,
) -> dict[str, Any]:
    """Processa PDFs baixados no manifesto F13 em candidatos Silver (`review_status='pending'`)."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    candidates: list[dict[str, Any]] = []
    now_utc = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    for entry in manifest.get("entries", []):
        local_rel = entry.get("local_path")
        if not entry.get("allowed") or not local_rel:
            continue
        pdf_path = ROOT / local_rel
        if not pdf_path.exists():
            continue
        extracted = extract_pdf_to_markdown(pdf_path, prefer_docling=prefer_docling)
        md_text = extracted["markdown"]
        if not md_text:
            continue
        sec_id = str(entry["pdf_id"])
        candidates.append(
            {
                "section_id": sec_id,
                "source_id": manifest.get("source_index_id", "F13"),
                "title": entry["label"],
                "section_heading": entry["label"],
                "text": md_text,
                "escopo": "exame_acesso_sisreg",
                "instituicao": "SES-DF",
                "canal_servico": "atencao_secundaria",
                "territory": "DF",
                "vigente": True,
                "review_status": "pending",
                "recommended_decision": "pending",
                "audit_alert": (
                    f"EXTRAÍDO VIA {extracted['engine'].upper()} (F13): "
                    "Aguardando aprovação humana explícita no Painel Visual antes do Gate Gold."
                ),
                "source_url": entry.get("resolved_pdf_url", entry["url"]),
                "source_sha256": extracted["pdf_sha256"],
                "source_text_sha256": hashlib.sha256(md_text.encode("utf-8")).hexdigest(),
                "section_sha256": hashlib.sha256(md_text.encode("utf-8")).hexdigest(),
                "collected_at_utc": now_utc,
                "extraction_engine": extracted["engine"],
            }
        )

    output_jsonl.parent.mkdir(parents=True, exist_ok=True)
    output_jsonl.write_text(
        "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in candidates),
        encoding="utf-8",
    )
    return {
        "processed_candidates": len(candidates),
        "output_jsonl": str(output_jsonl),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--manifest",
        type=Path,
        default=ROOT / "data/manifests/f13_linked_pdfs.json",
    )
    parser.add_argument("--output-jsonl", type=Path, default=DEFAULT_PENDING_CANDIDATES)
    parser.add_argument("--no-docling", action="store_true")
    args = parser.parse_args()

    result = extract_manifest_pdfs_to_silver_candidates(
        manifest_path=args.manifest,
        output_jsonl=args.output_jsonl,
        prefer_docling=not args.no_docling,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
