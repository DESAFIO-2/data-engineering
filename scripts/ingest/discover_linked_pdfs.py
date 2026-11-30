"""Crawler de 2º Nível para Páginas Agregadoras (F13 — Protocolos SES-DF) do RemedIA.

Nunca indexa a página agregadora como se fosse a regra normativa; extrai apenas links `.pdf`
dentro da allowlist HTTPS oficial (`safe_url`), registra proveniência (`source_index_url`,
`resolved_pdf_url`, `sha256`, `review_status="pending"`) e opcionalmente baixa os PDFs filhos.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from scripts.ingest.collect_sources import ROOT, digest, fetch, safe_url

DEFAULT_F13_INDEX_URL = "https://www.saude.df.gov.br/acesso-vigentes"
DEFAULT_OUTPUT_DIR = ROOT / "data/raw/complementares/f13_protocolos"
DEFAULT_DISCOVERY_MANIFEST = ROOT / "data/manifests/f13_linked_pdfs.json"

_VIGENCIA_RE = re.compile(
    r"\b\d{2}/\d{2}/\d{4}\b|\bvigente\b|\batualizad[oa]\s+em\s+\d{2}/\d{2}/\d{4}",
    re.IGNORECASE,
)


class _PdfLinkParser(HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self._in_anchor = False
        self._current_href: str | None = None
        self._text_parts: list[str] = []
        self.links: list[dict[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "a":
            attr_map = dict(attrs)
            href = (attr_map.get("href") or "").strip()
            if href:
                self._in_anchor = True
                self._current_href = href
                self._text_parts = []

    def handle_data(self, data: str) -> None:
        if self._in_anchor:
            self._text_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._in_anchor:
            href = self._current_href or ""
            label = re.sub(r"\s+", " ", "".join(self._text_parts)).strip()
            resolved = urljoin(self.base_url, href)
            if ".pdf" in resolved.split("?", 1)[0].lower():
                self.links.append({"href": href, "url": resolved, "label": label or resolved})
            self._in_anchor = False
            self._current_href = None
            self._text_parts = []


def extract_allowed_pdf_links(
    html_text: str,
    *,
    base_url: str = DEFAULT_F13_INDEX_URL,
    resolve_dns: bool = False,
) -> list[dict[str, Any]]:
    """Extrai links `.pdf` válidos e permitidos pela allowlist HTTPS oficial."""
    parser = _PdfLinkParser(base_url=base_url)
    parser.feed(html_text)
    discovered: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    for item in parser.links:
        pdf_url = item["url"]
        if pdf_url in seen_urls:
            continue
        try:
            safe_url(pdf_url, resolve=resolve_dns)
        except ValueError as exc:
            discovered.append(
                {
                    "pdf_id": f"F13-BLOCKED-{len(discovered) + 1:03d}",
                    "label": item["label"],
                    "url": pdf_url,
                    "source_index_url": base_url,
                    "allowed": False,
                    "rejection_reason": str(exc),
                    "review_status": "rejected",
                }
            )
            seen_urls.add(pdf_url)
            continue

        seen_urls.add(pdf_url)
        slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", Path(pdf_url.split("?", 1)[0]).stem).strip("-")
        vigencia_match = _VIGENCIA_RE.search(item["label"])
        discovered.append(
            {
                "pdf_id": f"F13-{len([d for d in discovered if d.get('allowed')]) + 1:03d}",
                "slug": slug or f"protocolo-{len(discovered) + 1}",
                "label": item["label"],
                "url": pdf_url,
                "source_index_url": base_url,
                "vigencia_hint": vigencia_match.group(0) if vigencia_match else "",
                "allowed": True,
                "review_status": "pending",
            }
        )
    return discovered


def discover_and_optionally_fetch_pdfs(
    *,
    index_html_path: Path | None = None,
    index_url: str = DEFAULT_F13_INDEX_URL,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    manifest_path: Path = DEFAULT_DISCOVERY_MANIFEST,
    fetch_pdfs: bool = False,
    resolve_dns: bool = True,
) -> dict[str, Any]:
    """Descobre PDFs filhos a partir de HTML local ou URL de índice (`F13`) e salva manifesto."""
    if index_html_path is not None and index_html_path.exists():
        html_text = index_html_path.read_text(encoding="utf-8", errors="replace")
    else:
        body, final_url, _headers, _status = fetch(index_url)
        index_url = final_url
        html_text = body.decode("utf-8", errors="replace")

    entries = extract_allowed_pdf_links(
        html_text,
        base_url=index_url,
        resolve_dns=resolve_dns and fetch_pdfs,
    )

    output_dir.mkdir(parents=True, exist_ok=True)
    downloaded_count = 0
    for entry in entries:
        if not entry.get("allowed"):
            continue
        if fetch_pdfs:
            try:
                pdf_bytes, final_pdf_url, _headers, status = fetch(entry["url"])
                file_sha = digest(pdf_bytes)
                target = output_dir / f"{entry['pdf_id']}-{file_sha[:12]}.pdf"
                if not target.exists():
                    target.write_bytes(pdf_bytes)
                entry["resolved_pdf_url"] = final_pdf_url
                entry["http_status"] = status
                entry["sha256"] = file_sha
                entry["local_path"] = str(target.relative_to(ROOT))
                entry["download_status"] = "downloaded"
                downloaded_count += 1
            except Exception as exc:  # noqa: BLE001
                entry["download_status"] = "failed"
                entry["error"] = f"{type(exc).__name__}: {exc}"
        else:
            entry["download_status"] = "discovered_only"

    manifest = {
        "project": "RemedIA",
        "source_index_id": "F13",
        "source_index_url": index_url,
        "discovered_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "policy": "Nunca indexar página agregadora diretamente; enviar PDFs extraídos para review_status='pending'.",
        "summary": {
            "total_links": len(entries),
            "allowed_pdfs": sum(1 for e in entries if e.get("allowed")),
            "blocked_pdfs": sum(1 for e in entries if not e.get("allowed")),
            "downloaded_pdfs": downloaded_count,
        },
        "entries": entries,
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index-html", type=Path, default=None)
    parser.add_argument("--index-url", type=str, default=DEFAULT_F13_INDEX_URL)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--manifest-out", type=Path, default=DEFAULT_DISCOVERY_MANIFEST)
    parser.add_argument("--fetch-pdfs", action="store_true")
    args = parser.parse_args()

    result = discover_and_optionally_fetch_pdfs(
        index_html_path=args.index_html,
        index_url=args.index_url,
        output_dir=args.output_dir,
        manifest_path=args.manifest_out,
        fetch_pdfs=args.fetch_pdfs,
    )
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
