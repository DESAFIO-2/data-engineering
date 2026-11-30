"""Relatório consolidado de auditoria de deriva documental e governança HITL (Fase 2 - Frente 4).

Cruza `drift_report.json`, `decisoes-revisao.json`, `token_cleaning_report.json`,
`f13_linked_pdfs.json` e o release Gold para listar:
- quais portais governamentais mudaram de `text_sha256`;
- quais seções estão suspensas/rejeitadas ou aguardando assinatura humana no Painel Visual;
- economia de tokens antes da vetorização no ChromaDB (`models/gemini-embedding-2`).
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts.ingest.build_complementary_silver import ROOT, SILVER_DIR

DEFAULT_AUDIT_JSON = SILVER_DIR / "drift_audit_summary.json"
DEFAULT_AUDIT_MD = ROOT / "docs/reports/v11/relatorio-auditoria-deriva.md"


def _load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def generate_drift_audit_report(
    *,
    silver_dir: Path = SILVER_DIR,
    f13_manifest_path: Path = ROOT / "data/manifests/f13_linked_pdfs.json",
    output_json: Path = DEFAULT_AUDIT_JSON,
    output_md: Path = DEFAULT_AUDIT_MD,
) -> dict[str, Any]:
    """Consolida auditoria de deriva Bronze, decisões humanas HITL e descoberta F13."""
    drift = _load_json(silver_dir / "drift_report.json", {"sources": [], "has_drift": False})
    decisions_doc = _load_json(silver_dir / "decisoes-revisao.json", {"decisions": {}})
    cleaning = _load_json(silver_dir / "token_cleaning_report.json", {})
    f13_manifest = _load_json(f13_manifest_path, {"summary": {"total_links": 0}})

    changed_sources = [
        s["source_id"] for s in drift.get("sources", []) if s.get("drift_status") == "changed"
    ]
    missing_sources = [
        s["source_id"]
        for s in drift.get("sources", [])
        if s.get("drift_status") == "missing_local_file"
    ]

    decisions = decisions_doc.get("decisions", {})
    counts_by_status: dict[str, int] = {
        "approved": 0,
        "corrected": 0,
        "suspended": 0,
        "rejected": 0,
        "pending": 0,
    }
    pending_ids: list[str] = []
    suspended_ids: list[str] = []
    rejected_ids: list[str] = []

    for sec_id, dec in decisions.items():
        st = str(dec.get("decision", "pending"))
        counts_by_status[st] = counts_by_status.get(st, 0) + 1
        if st == "pending":
            pending_ids.append(sec_id)
        elif st == "suspended":
            suspended_ids.append(sec_id)
        elif st == "rejected":
            rejected_ids.append(sec_id)

    summary: dict[str, Any] = {
        "project": "RemedIA",
        "generated_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "bronze_drift": {
            "total_sources": drift.get("total_sources", 0),
            "unchanged_count": drift.get("unchanged_count", 0),
            "changed_sources": changed_sources,
            "missing_sources": missing_sources,
            "has_drift": bool(drift.get("has_drift", False)),
        },
        "human_governance": {
            "counts": counts_by_status,
            "pending_sections": sorted(pending_ids),
            "suspended_sections": sorted(suspended_ids),
            "rejected_sections": sorted(rejected_ids),
        },
        "token_economy": {
            "bronze_raw_chars": cleaning.get("bronze_raw_chars", 0),
            "silver_clean_body_chars": cleaning.get("silver_clean_body_chars", 0),
            "token_reduction_pct_body": cleaning.get("token_reduction_pct_body", 0.0),
        },
        "f13_linked_pdfs": f13_manifest.get("summary", {}),
    }

    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md_lines = [
        "# Relatório de Auditoria de Deriva & Governança HITL — RemedIA",
        "",
        f"- **Gerado em (UTC):** `{summary['generated_at_utc']}`",
        f"- **Fontes Bronze verificadas:** `{summary['bronze_drift']['total_sources']}` "
        f"(inalteradas: `{summary['bronze_drift']['unchanged_count']}`, "
        f"alteradas: `{len(changed_sources)}`, ausentes: `{len(missing_sources)}`)",
        f"- **Economia de Tokens (corpo limpo antes dos embeddings):** `{summary['token_economy']['token_reduction_pct_body']}%`",
        "",
        "## Governança Humana (Painel Visual)",
        "",
        f"- **Aprovadas:** `{counts_by_status['approved']}`",
        f"- **Corrigidas:** `{counts_by_status['corrected']}`",
        f"- **Suspensas:** `{counts_by_status['suspended']}` ({', '.join(suspended_ids) or 'nenhuma'})",
        f"- **Rejeitadas:** `{counts_by_status['rejected']}` ({', '.join(rejected_ids) or 'nenhuma'})",
        f"- **Pendentes:** `{counts_by_status['pending']}` ({', '.join(pending_ids) or 'nenhuma'})",
        "",
    ]
    output_md.parent.mkdir(parents=True, exist_ok=True)
    output_md.write_text("\n".join(md_lines), encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--silver-dir", type=Path, default=SILVER_DIR)
    parser.add_argument("--output-json", type=Path, default=DEFAULT_AUDIT_JSON)
    parser.add_argument("--output-md", type=Path, default=DEFAULT_AUDIT_MD)
    args = parser.parse_args()

    result = generate_drift_audit_report(
        silver_dir=args.silver_dir,
        output_json=args.output_json,
        output_md=args.output_md,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
