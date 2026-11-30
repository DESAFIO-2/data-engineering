"""Testes unitários do painel visual v10 e da DAG Medalhão Airflow 3 do catálogo consolidado."""

from __future__ import annotations

import json
import re
from pathlib import Path

from dags.consolidated_v10_medallion_dag import (
    DAG_ID,
    DAG_TAGS,
    TASK_IDS,
    dag,
    run_check_pdf_sources_bronze,
    run_validate_approved_release_gold,
    run_verify_silver_extraction_v10,
    run_verify_vector_index_gold,
)
from scripts.ingest.v10_review_panel import build_v10_panel_artifacts


def test_v10_panel_artifacts_non_destructive(tmp_path: Path) -> None:
    curation_dir = tmp_path / "v10_curation"
    result = build_v10_panel_artifacts(curation_dir=curation_dir)

    panel_path = Path(result["panel_html_path"])
    summary_path = Path(result["summary_json_path"])
    assert panel_path.exists()
    assert summary_path.exists()

    html = panel_path.read_text(encoding="utf-8")
    assert "RemedIA" in html
    assert "Painel Visual do Catálogo Consolidado" in html
    assert "remedia_color_scheme" in html
    assert "#0c0d10" in html
    assert 'id="themeToggle"' in html
    assert "meta-disclosure" in html
    assert "norm-pre" in html
    assert "initColorSchemeToggle" in html
    assert html.index("initColorSchemeToggle") < html.rindex("</script>")

    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["counts"]["catalog_entries"] == 1727
    assert summary["counts"]["evidence"] == 2114
    assert summary["counts"]["exclusions"] == 1


def test_v10_dag_naming_dependencies_and_live_checks() -> None:
    assert dag.dag_id == DAG_ID == "remedia_consolidated_catalog_medallion"
    assert set(DAG_TAGS).issubset(set(dag.tags))
    assert "remedia" in dag.tags
    assert "v10" in dag.tags

    pattern = re.compile(r"^[a-z]+_[a-z0-9]+_[a-z0-9_]+$")
    loaded_ids = [t.task_id for t in dag.tasks]
    assert loaded_ids == TASK_IDS
    for tid in loaded_ids:
        assert pattern.match(tid), f"task_id fora do padrao <verbo>_<objeto>_<contexto>: {tid}"

    assert (
        "verify_silver_extraction_v10"
        in dag.task_dict["check_pdf_sources_bronze"].downstream_task_ids
    )
    assert (
        "validate_approved_release_gold"
        in dag.task_dict["verify_silver_extraction_v10"].downstream_task_ids
    )
    assert (
        "verify_vector_index_gold"
        in dag.task_dict["validate_approved_release_gold"].downstream_task_ids
    )
    assert (
        "generate_catalog_panel_v10"
        in dag.task_dict["validate_approved_release_gold"].downstream_task_ids
    )
    assert (
        "export_catalog_audit_report"
        in dag.task_dict["verify_vector_index_gold"].downstream_task_ids
    )

    # Executa as checagens reais Bronze -> Silver -> Gold -> Vector (somente leitura)
    bronze = run_check_pdf_sources_bronze()
    assert bronze["status"] == "ok"
    assert set(bronze["sources_verified"].keys()) == {"F01", "F03", "F04"}

    silver = run_verify_silver_extraction_v10()
    assert silver["status"] == "ok"

    gold = run_validate_approved_release_gold()
    assert gold["status"] == "approved"
    assert gold["catalog_count"] == 1727
    assert gold["evidence_count"] == 2114

    vec = run_verify_vector_index_gold()
    assert vec["status"] in {"verified", "skipped_not_indexed_locally"}
