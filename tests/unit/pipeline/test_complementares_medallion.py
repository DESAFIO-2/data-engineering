"""Testes unitários do pipeline Medalhão (C01-C17), Painel Visual e DAG Airflow 3 do RemedIA."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from dags.complementares_medallion_dag import DAG_ID, DAG_TAGS, TASK_IDS, dag
from scripts.ingest.approve_complementares_release import (
    apply_audit_recommendations,
    evaluate_gold_gate,
    publish_gold_release,
)
from scripts.ingest.build_complementary_silver import ROOT, build_silver_layer
from scripts.ingest.collect_sources import (
    BLOCKED_URL_MARKERS,
    HOSTS,
    decode_html_bytes,
    safe_url,
    verify_local_bronze_integrity,
)
from scripts.ingest.review_panel import build_review_artifacts


def _read_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_bronze_allowlist_blocklist_and_encoding_fallback() -> None:
    assert "sinj.df.gov.br" in HOSTS
    assert "cbm.df.gov.br" in BLOCKED_URL_MARKERS
    safe_url("https://www.sinj.df.gov.br/sinj/Norma/123/Resolucao.html", resolve=False)
    with pytest.raises(ValueError, match="excluded"):
        safe_url("https://www.cbm.df.gov.br/wp-content/uploads/pomed.pdf", resolve=False)
    with pytest.raises(ValueError, match="excluded"):
        safe_url("https://www.gov.br/saude/nota_informativa_9.pdf", resolve=False)

    latin1_bytes = "não há dispensa no Ministério da Saúde".encode("cp1252")
    decoded = decode_html_bytes(latin1_bytes, "text/html; charset=utf-8")
    assert "não há" in decoded
    assert "Ministério da Saúde" in decoded


def test_bronze_local_integrity_no_drift() -> None:
    report = verify_local_bronze_integrity(
        manifest_path=ROOT / "data/manifests/fontes-complementares.json",
        data_dir=ROOT / "data",
    )
    assert report["total_sources"] == 17
    assert report["missing_count"] == 0
    assert report["changed_count"] == 0
    assert report["has_drift"] is False


def test_silver_cleaning_parent_child_and_token_economy(tmp_path: Path) -> None:
    silver_dir = tmp_path / "silver"
    summary = build_silver_layer(
        manifest_path=ROOT / "data/manifests/fontes-complementares.json",
        data_dir=ROOT / "data",
        silver_dir=silver_dir,
    )
    assert summary["project"] == "RemedIA"
    assert summary["silver_parent_sections"] == 37
    assert summary["token_reduction_pct_body"] >= 40.0

    parents = _read_jsonl(silver_dir / "parent_sections.jsonl")
    children = _read_jsonl(silver_dir / "child_chunks.jsonl")
    by_id = {p["section_id"]: p for p in parents}

    # C02/C03/C04 não devem conter o menu lateral Liferay
    assert not by_id["C02-S01"]["text"].startswith("ONCOLOGIA")
    # C16 sem mojibake
    assert "n\ufffd" not in by_id["C16-S01"]["text"]
    # C10-S01 (formulário em branco) rejeitada e C06-Q06 suspensa não geram Child Chunks
    assert by_id["C10-S01"]["review_status"] == "rejected"
    assert by_id["C06-Q06"]["review_status"] == "suspended"
    child_parent_ids = {c["parent_section_id"] for c in children}
    assert "C10-S01" not in child_parent_ids
    assert "C06-Q06" not in child_parent_ids
    # Todos os chunks ativos devem ter o Cabeçalho Contextual Imutável do RemedIA
    assert all(
        c["contextual_header"].startswith("[Projeto: RemedIA | Fonte:") for c in children
    )
    # Nenhum Child Chunk pode terminar abruptamente com ':', '?' ou '|' antes do próximo irmão
    for idx in range(len(children) - 1):
        if children[idx]["parent_section_id"] == children[idx + 1]["parent_section_id"]:
            assert not children[idx]["clean_body"].strip().endswith((":", "?", "|"))


def test_review_panel_and_gold_gate_end_to_end(tmp_path: Path) -> None:
    silver_dir = tmp_path / "silver"
    releases_dir = tmp_path / "releases"
    build_silver_layer(
        manifest_path=ROOT / "data/manifests/fontes-complementares.json",
        data_dir=ROOT / "data",
        silver_dir=silver_dir,
    )
    panel_info = build_review_artifacts(curation_dir=silver_dir)
    html_text = Path(panel_info["panel_html_path"]).read_text(encoding="utf-8")
    assert "RemedIA" in html_text
    assert "Painel Visual de Validação Humana" in html_text
    assert Path(panel_info["queue_csv_path"]).exists()
    assert Path(panel_info["decisions_path"]).exists()

    # Enquanto houver seções 'pending', o Gate Gold deve estar bloqueado
    gate_before = evaluate_gold_gate(silver_dir=silver_dir)
    assert gate_before["gate_open"] is False
    assert gate_before["counts"]["pending"] > 0
    with pytest.raises(ValueError, match="Gate Gold bloqueado"):
        publish_gold_release(silver_dir=silver_dir, releases_root=releases_dir)

    # Assinar recomendações da auditoria e publicar Gold
    apply_audit_recommendations(silver_dir=silver_dir, reviewer="Jhiovana")
    gate_after = evaluate_gold_gate(silver_dir=silver_dir)
    assert gate_after["gate_open"] is True

    published = publish_gold_release(
        silver_dir=silver_dir,
        releases_root=releases_dir,
        release_date="2026-11-29",
    )
    release_dir = Path(published["release_dir"])
    assert (release_dir / "release.json").exists()
    assert (release_dir / "domain_review.json").exists()
    gold_parents = _read_jsonl(release_dir / "parent_sections.jsonl")
    gold_chunks = _read_jsonl(release_dir / "chunks.jsonl")
    exclusions = _read_jsonl(release_dir / "exclusions.jsonl")

    assert len(gold_parents) == 35
    assert len(gold_chunks) >= 115
    assert {e["section_id"] for e in exclusions} == {"C06-Q06", "C10-S01"}
    shutil.rmtree(tmp_path, ignore_errors=True)


def test_airflow_dag_naming_convention_and_dependencies() -> None:
    assert dag.dag_id == DAG_ID == "remedia_complementary_sources_medallion"
    assert set(DAG_TAGS).issubset(set(dag.tags))
    assert "remedia" in dag.tags
    assert "fontes-complementares" in dag.tags

    # Valida padrão <verb>_<object>_<context> em snake_case
    pattern = re.compile(r"^[a-z]+_[a-z0-9]+_[a-z0-9_]+$")
    loaded_ids = [t.task_id for t in dag.tasks]
    assert loaded_ids == TASK_IDS
    for tid in loaded_ids:
        assert pattern.match(tid), f"task_id fora do padrao <verbo>_<objeto>_<contexto>: {tid}"

    # Verifica encadeamento Bronze -> Silver -> Painel -> Gold
    assert (
        "check_content_drift_bronze"
        in dag.task_dict["collect_complementary_sources_bronze"].downstream_task_ids
    )
    assert (
        "transform_parent_child_silver"
        in dag.task_dict["check_content_drift_bronze"].downstream_task_ids
    )
    assert (
        "generate_review_panel_silver"
        in dag.task_dict["transform_parent_child_silver"].downstream_task_ids
    )
    assert (
        "publish_approved_release_gold"
        in dag.task_dict["generate_review_panel_silver"].downstream_task_ids
    )
