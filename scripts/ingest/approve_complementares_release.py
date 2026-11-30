"""Gold Approval Gate and Release Publisher for RemedIA complementary sources (C01-C17).

Enforces deterministic Human-in-the-Loop governance:
- Blocks promotion to Gold if any active parent section is still `pending`, lacks a signed
  `reviewer` or `rationale`, or has a `section_sha256` mismatch (content drift after review).
- Supports `--apply-audit-recommendations` for explicit human sign-off of the domain audit's
  recommended decisions (`C10-S01` rejected, `C06-Q06` suspended, remaining sections approved/corrected).
- Supports `--check-gate` so the Airflow DAG (`publish_approved_release_gold`) can verify
  whether the human review gate is open or waiting for review without crashing when `--if-ready` is passed.
- Writes an immutable Gold release package to `data/releases/complementares-v1-aprovado-<YYYY-MM-DD>/`:
  - `release.json`
  - `parent_sections.jsonl`
  - `chunks.jsonl`
  - `domain_review.json`
  - `exclusions.jsonl`
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts.ingest.build_complementary_silver import (
    MANIFEST_PATH,
    ROOT,
    SILVER_DIR,
    build_silver_layer,
)
from scripts.ingest.review_panel import build_review_artifacts, load_json, load_jsonl

RELEASES_ROOT = ROOT / "data/releases"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def apply_audit_recommendations(
    silver_dir: Path = SILVER_DIR,
    reviewer: str = "Jhiovana",
    manifest_path: Path = MANIFEST_PATH,
    data_dir: Path = ROOT / "data",
) -> dict[str, Any]:
    """Sign all sections in `decisoes-revisao.json` using the domain audit recommendations."""
    parents_path = silver_dir / "parent_sections.jsonl"
    if not parents_path.exists():
        build_silver_layer(manifest_path=manifest_path, data_dir=data_dir, silver_dir=silver_dir)

    parents = load_jsonl(parents_path)
    now_utc = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    decisions_map: dict[str, dict[str, Any]] = {}

    for parent in parents:
        sec_id = str(parent["section_id"])
        rec = str(parent.get("recommended_decision", "approved"))
        alert = str(parent.get("audit_alert") or "").strip()
        rationale = (
            alert
            if alert
            else "Validado conforme fonte normativa oficial após limpeza Bronze->Silver."
        )
        decisions_map[sec_id] = {
            "section_id": sec_id,
            "source_id": parent["source_id"],
            "title": parent["title"],
            "section_heading": parent["section_heading"],
            "decision": rec,
            "recommended_decision": rec,
            "audit_alert": alert,
            "reviewer": reviewer,
            "reviewed_at_utc": now_utc,
            "rationale": rationale,
            "section_sha256": parent["section_sha256"],
            "source_text_sha256": parent["source_text_sha256"],
            "edited_text": None,
            "escopo": parent["escopo"],
            "instituicao": parent["instituicao"],
            "canal_servico": parent["canal_servico"],
            "territory": parent["territory"],
            "vigente": parent["vigente"],
        }

    decisions_path = silver_dir / "decisoes-revisao.json"
    payload = {
        "project": "RemedIA",
        "corpus": "fontes-complementares-c01-c17",
        "updated_at_utc": now_utc,
        "decisions": decisions_map,
    }
    decisions_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    # Re-run Silver layer and Review Panel so JSONL and HTML reflect the signed decisions
    build_silver_layer(manifest_path=manifest_path, data_dir=data_dir, silver_dir=silver_dir)
    build_review_artifacts(
        curation_dir=silver_dir,
        manifest_path=manifest_path,
        data_dir=data_dir,
    )
    return payload


def evaluate_gold_gate(silver_dir: Path = SILVER_DIR) -> dict[str, Any]:
    """Validate whether all parent sections in Silver satisfy the Gold HITL gate."""
    parents_path = silver_dir / "parent_sections.jsonl"
    decisions_path = silver_dir / "decisoes-revisao.json"

    if not parents_path.exists():
        return {
            "gate_open": False,
            "errors": ["Arquivo parent_sections.jsonl não encontrado na camada Silver."],
            "counts": {},
        }

    parents = load_jsonl(parents_path)
    decisions_payload = load_json(decisions_path, {"decisions": {}})
    decisions_map: dict[str, dict[str, Any]] = decisions_payload.get("decisions", {})

    errors: list[str] = []
    counts: dict[str, int] = {
        "total": len(parents),
        "approved": 0,
        "corrected": 0,
        "suspended": 0,
        "rejected": 0,
        "pending": 0,
    }

    for parent in parents:
        sec_id = str(parent["section_id"])
        dec = decisions_map.get(sec_id, {})
        status = str(dec.get("decision") or parent.get("review_status") or "pending")
        counts[status] = counts.get(status, 0) + 1

        if status == "pending":
            errors.append(f"Seção {sec_id} ainda está com status 'pending' (aguardando revisão humana).")
            continue

        if status not in {"approved", "corrected", "suspended", "rejected"}:
            errors.append(f"Seção {sec_id} possui decisão inválida: '{status}'.")
            continue

        reviewer = str(dec.get("reviewer") or parent.get("reviewer") or "").strip()
        rationale = str(dec.get("rationale") or parent.get("rationale") or "").strip()
        if not reviewer:
            errors.append(f"Seção {sec_id} ({status}) não possui 'reviewer' assinado.")
        if not rationale:
            errors.append(f"Seção {sec_id} ({status}) não possui 'rationale' documentado.")

        signed_sha = str(dec.get("section_sha256") or "")
        actual_sha = sha256_text(str(parent["text"]).strip())
        if signed_sha and signed_sha != actual_sha:
            errors.append(
                f"Deriva detectada em {sec_id}: SHA-256 assinado ({signed_sha[:12]}) != SHA-256 atual ({actual_sha[:12]})."
            )

    return {
        "gate_open": len(errors) == 0 and len(parents) > 0,
        "errors": errors,
        "counts": counts,
    }


def publish_gold_release(
    silver_dir: Path = SILVER_DIR,
    releases_root: Path = RELEASES_ROOT,
    release_date: str | None = None,
) -> dict[str, Any]:
    """Promote approved/corrected Silver sections and child chunks into an immutable Gold release."""
    gate = evaluate_gold_gate(silver_dir=silver_dir)
    if not gate["gate_open"]:
        joined = "\n - ".join(gate["errors"][:10])
        raise ValueError(
            f"Gate Gold bloqueado! Existem pendências de validação humana:\n - {joined}"
        )

    parents = load_jsonl(silver_dir / "parent_sections.jsonl")
    children = load_jsonl(silver_dir / "child_chunks.jsonl")
    decisions_payload = load_json(silver_dir / "decisoes-revisao.json", {"decisions": {}})
    decisions_map: dict[str, dict[str, Any]] = decisions_payload.get("decisions", {})
    cleaning_report = load_json(silver_dir / "token_cleaning_report.json", {})

    date_slug = release_date or datetime.now(UTC).strftime("%Y-%m-%d")
    release_id = f"complementares-v1-aprovado-{date_slug}"
    release_dir = releases_root / release_id
    release_dir.mkdir(parents=True, exist_ok=True)

    approved_parents: list[dict[str, Any]] = []
    excluded_sections: list[dict[str, Any]] = []
    approved_section_ids: set[str] = set()

    for parent in parents:
        sec_id = str(parent["section_id"])
        dec = decisions_map.get(sec_id, {})
        status = str(dec.get("decision") or parent.get("review_status"))
        enriched_parent = dict(parent)
        enriched_parent["review_status"] = status
        enriched_parent["reviewer"] = dec.get("reviewer") or parent.get("reviewer")
        enriched_parent["reviewed_at_utc"] = (
            dec.get("reviewed_at_utc") or parent.get("reviewed_at_utc")
        )
        enriched_parent["rationale"] = dec.get("rationale") or parent.get("rationale")

        if status in {"approved", "corrected"}:
            approved_parents.append(enriched_parent)
            approved_section_ids.add(sec_id)
        else:
            excluded_sections.append(
                {
                    "section_id": sec_id,
                    "source_id": parent["source_id"],
                    "title": parent["title"],
                    "section_heading": parent["section_heading"],
                    "exclusion_type": status,
                    "reviewer": enriched_parent["reviewer"],
                    "reviewed_at_utc": enriched_parent["reviewed_at_utc"],
                    "rationale": enriched_parent["rationale"],
                    "section_sha256": parent["section_sha256"],
                    "source_url": parent["source_url"],
                }
            )

    approved_children = [
        dict(ch, review_status=decisions_map.get(ch["parent_section_id"], {}).get("decision", ch["review_status"]))
        for ch in children
        if ch["parent_section_id"] in approved_section_ids
    ]

    parents_out_path = release_dir / "parent_sections.jsonl"
    chunks_out_path = release_dir / "chunks.jsonl"
    exclusions_out_path = release_dir / "exclusions.jsonl"
    domain_review_path = release_dir / "domain_review.json"
    release_meta_path = release_dir / "release.json"

    parents_out_path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in approved_parents),
        encoding="utf-8",
    )
    chunks_out_path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in approved_children),
        encoding="utf-8",
    )
    exclusions_out_path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in excluded_sections),
        encoding="utf-8",
    )

    now_utc = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    domain_review = {
        "project": "RemedIA",
        "release_id": release_id,
        "approved_at_utc": now_utc,
        "gate_counts": gate["counts"],
        "decisions": decisions_map,
    }
    domain_review_path.write_text(
        json.dumps(domain_review, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    release_manifest = {
        "project": "RemedIA",
        "release_id": release_id,
        "scope": "fontes-complementares-c01-c17",
        "architecture": "medallion-parent-child-gold",
        "vector_store_target": {
            "engine": "chromadb",
            "embedding_model": "models/gemini-embedding-2",
            "lexical_engine": "rank-bm25",
        },
        "published_at_utc": now_utc,
        "counts": {
            "approved_parent_sections": len(approved_parents),
            "approved_child_chunks": len(approved_children),
            "excluded_or_suspended_sections": len(excluded_sections),
        },
        "token_economy": {
            "bronze_raw_chars": cleaning_report.get("bronze_raw_chars", 0),
            "silver_clean_body_chars": cleaning_report.get("silver_clean_body_chars", 0),
            "token_reduction_pct_body": cleaning_report.get("token_reduction_pct_body", 0.0),
        },
        "artifacts": {
            "parent_sections_sha256": sha256_text(parents_out_path.read_text(encoding="utf-8")),
            "chunks_sha256": sha256_text(chunks_out_path.read_text(encoding="utf-8")),
            "exclusions_sha256": sha256_text(exclusions_out_path.read_text(encoding="utf-8")),
            "domain_review_sha256": sha256_text(domain_review_path.read_text(encoding="utf-8")),
        },
    }
    release_meta_path.write_text(
        json.dumps(release_manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    return {
        "status": "published",
        "release_id": release_id,
        "release_dir": str(release_dir),
        "counts": release_manifest["counts"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--silver-dir", type=Path, default=SILVER_DIR)
    parser.add_argument("--releases-root", type=Path, default=RELEASES_ROOT)
    parser.add_argument("--release-date", type=str, default=None)
    parser.add_argument(
        "--apply-audit-recommendations",
        action="store_true",
        help="Sign decisions with the domain audit recommendations before checking/publishing.",
    )
    parser.add_argument(
        "--reviewer",
        type=str,
        default="Jhiovana",
        help="Reviewer name used when --apply-audit-recommendations is active.",
    )
    parser.add_argument(
        "--check-gate",
        action="store_true",
        help="Only inspect the Gold gate status without publishing.",
    )
    parser.add_argument(
        "--if-ready",
        action="store_true",
        help="Publish Gold release if gate is open; otherwise exit 0 with a waiting status message (used by Airflow).",
    )
    args = parser.parse_args()

    if args.apply_audit_recommendations:
        apply_audit_recommendations(silver_dir=args.silver_dir, reviewer=args.reviewer)

    gate = evaluate_gold_gate(silver_dir=args.silver_dir)
    if args.check_gate:
        print(json.dumps(gate, ensure_ascii=False, indent=2))
        return 0 if gate["gate_open"] else 1

    if not gate["gate_open"]:
        if args.if_ready:
            print(
                json.dumps(
                    {
                        "status": "waiting_human_review",
                        "message": "Gate Gold aguardando aprovação humana no Painel Visual (painel-revisao.html).",
                        "counts": gate["counts"],
                        "pending_reasons_sample": gate["errors"][:5],
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0
        print(json.dumps(gate, ensure_ascii=False, indent=2))
        return 1

    result = publish_gold_release(
        silver_dir=args.silver_dir,
        releases_root=args.releases_root,
        release_date=args.release_date,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
