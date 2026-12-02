"""CLI local PFPB: prepare, panel, publish, index e search; coleta permanece externa."""

from __future__ import annotations

import argparse
import html
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from rag.pfpb.data import Release, apply_decision, jsonl, now, prepare, publish, read, write
from rag.pfpb.search import VectorIndex, build_index, search_pfpb
from rag.pfpb.suggestions import suggest_review
from scripts._panel_theme import (
    THEME_BASE_CSS,
    THEME_HEAD_SNIPPET,
    THEME_TOGGLE_BUTTON_HTML,
    THEME_TOGGLE_SCRIPT,
)

ROOT = Path(__file__).resolve().parents[2]
CURATION = ROOT / "data/curation/pfpb"
LOCAL = ROOT.parent / "pfpb_scraping_local"
ALIASES = ROOT / "data/vocab/pfpb_ra_aliases.json"


def panel(curation: Path) -> Path:
    aliases_data = read(ALIASES) if ALIASES.exists() else {"aliases": {}}
    state = dict(
        rows=jsonl(curation / "candidates.jsonl"),
        decisions=read(curation / "decisoes-revisao.json"),
        batch=read(curation / "batch.json"),
        default_reviewer="Jhiovana",
        differences=read(curation / "differences.json")
        if (curation / "differences.json").exists()
        else {},
        ras=sorted({a["ra"] for a in aliases_data.get("aliases", {}).values() if a.get("ra")}),
    )
    state["suggestions"] = {
        r["establishment_id"]: suggest_review(r, aliases_data) for r in state["rows"]
    }
    template = Path(__file__).with_name("pfpb_review.html").read_text(encoding="utf-8")
    for key, value in {
        "__HEAD__": THEME_HEAD_SNIPPET,
        "__CSS__": THEME_BASE_CSS,
        "__TOGGLE__": THEME_TOGGLE_BUTTON_HTML,
        "__SCRIPT__": THEME_TOGGLE_SCRIPT,
        "__STATE__": json.dumps(state, ensure_ascii=False).replace("<", "\\u003c"),
    }.items():
        template = template.replace(key, value)
    path = curation / "painel-revisao.html"
    path.write_text(template, encoding="utf-8")
    return path


def save_decisions(curation: Path, decisions: dict[str, Any]) -> None:
    rows = {r["establishment_id"]: r for r in jsonl(curation / "candidates.jsonl")}
    for key, decision in decisions.items():
        if key not in rows:
            raise ValueError("Identidade não pertence ao lote")
        apply_decision(rows[key], decision)
        decision["reviewed_at_utc"] = decision.get("reviewed_at_utc") or now()
    write(curation / "decisoes-revisao.json", decisions)


def serve(curation: Path, port: int) -> None:
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path != "/":
                self.send_error(404)
                return
            with lock:
                body = panel(curation).read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            if self.path != "/api/decisions":
                self.send_error(404)
                return
            origin = self.headers.get("Origin")
            if origin and origin != f"http://127.0.0.1:{port}":
                self.send_error(403)
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 65536 or self.headers.get("Content-Type") != "application/json":
                    raise ValueError("Payload inválido")
                payload = json.loads(self.rfile.read(size))
                with lock:
                    decisions = read(curation / "decisoes-revisao.json")
                    decisions[payload["id"]] = payload["decision"]
                    save_decisions(curation, decisions)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"saved":true}')
            except (ValueError, KeyError, TypeError) as exc:
                self.send_error(400, html.escape(str(exc)))
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                return

    print(f"Painel: http://127.0.0.1:{port}/ — Ctrl+C encerra")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=(
            "prepare",
            "panel",
            "import-decisions",
            "publish",
            "index",
            "search",
            "check-update",
        ),
    )
    parser.add_argument("--local", type=Path, default=LOCAL)
    parser.add_argument("--curation", type=Path, default=CURATION)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--release", type=Path)
    parser.add_argument("--decisions", type=Path)
    parser.add_argument("--index", type=Path)
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--question", default="")
    parser.add_argument("--strategy", choices=("lexical", "vector", "hybrid"), default="lexical")
    parser.add_argument("--mode", default="ranked")
    parser.add_argument("--ra")
    parser.add_argument("--cep")
    parser.add_argument("--cnpj")
    parser.add_argument("--offset", type=int, default=0)
    args = parser.parse_args()
    if args.command == "check-update":
        import subprocess
        import sys

        # Somente o coletor externo acessa a rede e grava arquivos brutos/cache.
        subprocess.run([sys.executable, str(args.local / "check_update.py")], check=True)
        result = prepare(args.local, args.curation, ALIASES, args.previous)
        panel(args.curation)
    elif args.command == "prepare":
        result = prepare(args.local, args.curation, ALIASES, args.previous)
        panel(args.curation)
    elif args.command == "panel":
        result = {"panel": str(panel(args.curation))}
        if args.serve:
            serve(args.curation, args.port)
    elif args.command == "import-decisions":
        if args.decisions is None:
            parser.error("--decisions obrigatório")
        save_decisions(args.curation, read(args.decisions))
        result = {"saved": True}
        panel(args.curation)
    elif args.command == "publish":
        if args.release is None:
            parser.error("--release obrigatório")
        result = publish(args.curation, args.release)
    else:
        if args.release is None:
            parser.error("--release obrigatório")
        release = Release.load(args.release)
        index = None
        if args.command == "index" or args.strategy != "lexical":
            from rag.core.config import get_settings
            from rag.core.providers import google_embeddings

            settings = get_settings()
            embeddings = google_embeddings(settings.rag_embedding_model, settings.google_api_keys)
            if args.command == "index":
                location = build_index(
                    release,
                    ROOT / "data/vectorstore/chroma/pfpb",
                    settings.rag_embedding_model,
                    embeddings,
                )
                result = {"index": str(location)}
            else:
                if args.index is None:
                    parser.error("--index obrigatório para vector/hybrid")
                index = VectorIndex(release, args.index, settings.rag_embedding_model, embeddings)
        if args.command == "search":
            filters = {
                k: v
                for k, v in {
                    "ra_canonica": args.ra,
                    "cep_digits": args.cep,
                    "cnpj_digits": args.cnpj,
                }.items()
                if v
            }
            result = search_pfpb(
                args.question,
                release,
                strategy=args.strategy,
                index=index,
                filters=filters,
                mode=args.mode,
                offset=args.offset,
            )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
