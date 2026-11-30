"""Apache Airflow 3 Medallion DAG for RemedIA consolidated v10 catalog (F01, F03, F04).

Envelops the already-approved `corpus-consolidado-v10-aprovado-2026-11-17` release into the
same Medallion + HITL visual observability standard used for complementary sources (C01-C17),
without altering any frozen hashes or vector embeddings:
1. `check_pdf_sources_bronze`: verifies SHA-256 of F01 (RENAME 2024), F03 (REME-DF 2026), F04 (PFPB).
2. `verify_silver_extraction_v10`: validates Silver F01/F03/F04 directories and v10 normalization files.
3. `validate_approved_release_gold`: runs `ConsolidatedRelease.load()` (1,727 catalog / 2,114 evidence).
4. `verify_vector_index_gold`: checks ChromaDB `consolidated` marker (`models/gemini-embedding-2`, 3072d).
5. `generate_catalog_panel_v10`: refreshes explorer panel `data/curation/v10/painel-v10.html`.
6. `export_catalog_audit_report`: writes `docs/reports/v10/relatorio-medalhao-v10.md`.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

DAG_ID = "remedia_consolidated_catalog_medallion"
DAG_TAGS = [
    "remedia",
    "catalogo-medicamentos",
    "v10",
    "arquitetura-medalhao",
    "rag",
]
TASK_IDS = [
    "check_pdf_sources_bronze",
    "verify_silver_extraction_v10",
    "validate_approved_release_gold",
    "verify_vector_index_gold",
    "generate_catalog_panel_v10",
    "export_catalog_audit_report",
]

DAG_DOC_MD = """
### Pipeline Medalhão (Bronze → Silver → Gold) — Catálogo Consolidado `v10` (`F01`/`F03`/`F04`)

Esta DAG verifica a integridade ponta a ponta do catálogo principal congelado do **RemedIA**
(`corpus-consolidado-v10-aprovado-2026-11-17`) sem alterar seus hashes homologados nem regastar tokens de embedding:

1. `check_pdf_sources_bronze`: Confere SHA-256 dos PDFs originais (`F01` RENAME 2024, `F03` REME-DF 2026, `F04` Farmácia Popular).
2. `verify_silver_extraction_v10`: Verifica extração Silver (`data/silver/F01..F04`) e metadados de normalização `v9 -> v10`.
3. `validate_approved_release_gold`: Executa `ConsolidatedRelease.load()` validando 1.727 apresentações, 2.114 ocorrências/evidências e hashes.
4. `verify_vector_index_gold`: Confere o marcador `index.json` do índice ChromaDB (`models/gemini-embedding-2`, 3.072 dimensões).
5. `generate_catalog_panel_v10`: Atualiza o painel visual explorador `data/curation/v10/painel-v10.html`.
6. `export_catalog_audit_report`: Gera o relatório consolidado `docs/reports/v10/relatorio-medalhao-v10.md`.
"""


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def run_check_pdf_sources_bronze(**context: Any) -> dict[str, Any]:
    """Task 1: Verify SHA-256 of F01, F03, F04 raw PDFs against release.json."""
    import json

    root = _repo_root()
    release_meta = json.loads(
        (root / "data/releases/corpus-consolidado-v10-aprovado-2026-11-17/release.json").read_text(
            encoding="utf-8"
        )
    )
    checked: dict[str, dict[str, Any]] = {}
    for sid, spec in release_meta.get("sources", {}).items():
        pdf_path = root / "data" / spec["path"]
        if not pdf_path.exists():
            raise FileNotFoundError(f"PDF Bronze ausente para {sid}: {pdf_path}")
        actual_sha = sha256(pdf_path.read_bytes()).hexdigest()
        if actual_sha != spec["sha256"]:
            raise ValueError(
                f"Deriva detectada no PDF Bronze {sid}: esperado {spec['sha256']}, obtido {actual_sha}"
            )
        checked[sid] = {"path": spec["path"], "pages": spec["pages"], "sha256_ok": True}
    return {"status": "ok", "sources_verified": checked}


def run_verify_silver_extraction_v10(**context: Any) -> dict[str, Any]:
    """Task 2: Check Silver F01/F03/F04 directories and v10 normalization artifacts."""
    root = _repo_root()
    silver_sources = {}
    for sid in ("F01", "F03", "F04"):
        sdir = root / "data/silver" / sid
        files = list(sdir.glob("*")) if sdir.exists() else []
        if not files:
            raise FileNotFoundError(f"Camada Silver ausente para {sid}: {sdir}")
        silver_sources[sid] = len(files)

    v10_dir = root / "data/releases/corpus-consolidado-v10-aprovado-2026-11-17"
    for required_name in ("f03_descriptions.json", "normalization.json", "id_map_v9_v10.json"):
        if not (v10_dir / required_name).exists():
            raise FileNotFoundError(f"Artefato Silver/Normalização ausente: {v10_dir / required_name}")

    return {"status": "ok", "silver_files": silver_sources}


def run_validate_approved_release_gold(**context: Any) -> dict[str, Any]:
    """Task 3: Run strict ConsolidatedRelease integrity validation on v10 Gold release."""
    from rag.consolidated.release import ConsolidatedRelease

    root = _repo_root()
    rel = ConsolidatedRelease.load(
        root / "data/releases/corpus-consolidado-v10-aprovado-2026-11-17"
    )
    return {
        "status": "approved",
        "release_version": rel.manifest["release_version"],
        "fingerprint": rel.fingerprint,
        "catalog_count": len(rel.catalog),
        "occurrences_count": len(rel.occurrences),
        "evidence_count": len(rel.evidence),
    }


def run_verify_vector_index_gold(**context: Any) -> dict[str, Any]:
    """Task 4: Verify ChromaDB consolidated index marker (`index.json`) without calling Gemini API."""
    import json

    from rag.consolidated.release import ConsolidatedRelease

    root = _repo_root()
    rel = ConsolidatedRelease.load(
        root / "data/releases/corpus-consolidado-v10-aprovado-2026-11-17"
    )
    markers = sorted((root / "data/vectorstore/chroma/consolidated").glob("*/index.json"))
    if not markers:
        return {"status": "skipped_not_indexed_locally"}

    saved = json.loads(markers[-1].read_text(encoding="utf-8"))
    if saved.get("release_fingerprint") != rel.fingerprint:
        raise ValueError("Fingerprint do índice vetorial v10 diverge do release Gold")
    if saved.get("count") != len(rel.evidence):
        raise ValueError("Contagem de vetores do índice v10 diverge do número de evidências")
    return {
        "status": "verified",
        "embedding_model": saved.get("embedding_model"),
        "embedding_dimension": saved.get("embedding_dimension"),
        "count": saved.get("count"),
    }


def run_generate_catalog_panel_v10(**context: Any) -> dict[str, Any]:
    """Task 5: Build explorer panel (`painel-v10.html`) and audit JSON summary."""
    from scripts.ingest.v10_review_panel import build_v10_panel_artifacts

    return build_v10_panel_artifacts()


def run_export_catalog_audit_report(**context: Any) -> dict[str, Any]:
    """Task 6: Export consolidated Medallion integrity report for v10."""
    from datetime import UTC

    from scripts.ingest.v10_review_panel import collect_v10_panel_data

    root = _repo_root()
    data = collect_v10_panel_data()
    summary = data["summary"]
    counts = summary["counts"]
    vec = summary["vector_index"]

    report_path = root / "docs/reports/v10/relatorio-medalhao-v10.md"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Relatório Medalhão & Integridade — Catálogo Consolidado `v10` (RemedIA)",
        "",
        f"- **Gerado em (UTC):** `{datetime.now(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')}`",
        f"- **Release Gold:** `{summary['release_version']}`",
        f"- **Fingerprint:** `{summary['fingerprint']}`",
        f"- **Aprovação Humana:** `{summary['reviewer']}` ([revisão v10](revisao-v10-normalizada-jhiovana.md))",
        "",
        "## Métricas de Camadas (`Bronze -> Silver -> Gold`)",
        "",
        f"- **Apresentações no catálogo (`catalog.jsonl`):** `{counts['catalog_entries']}` "
        f"(exatas: `{counts['exact_presentations']}`, parciais: `{counts['partial_presentations']}`)",
        f"- **Ocorrências / Evidências (`one-evidence-v3`):** `{counts['evidence']}`",
        f"- **Exclusões auditadas:** `{counts['exclusions']}`",
        f"- **Índice Vetorial ChromaDB:** `{vec.get('embedding_model', 'ausente')}` "
        f"(`{vec.get('embedding_dimension', '-')}` dims, `{vec.get('count', 0)}` vetores)",
        "",
    ]
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return {"report_path": str(report_path), "counts": counts}


# ---------------------------------------------------------------------------
# Airflow 3 import with clean fallback shim for unit testing without Airflow
# ---------------------------------------------------------------------------
try:
    from airflow.providers.standard.operators.python import (  # type: ignore[import-not-found]
        PythonOperator,
    )
    from airflow.sdk import DAG  # type: ignore[import-not-found]
except ImportError:
    try:
        from airflow import DAG  # type: ignore[import-not-found,no-redef]
        from airflow.operators.python import (  # type: ignore[import-not-found,no-redef]
            PythonOperator,
        )
    except ImportError:

        class PythonOperator:  # type: ignore[no-redef]
            """Lightweight fallback operator for local pytest inspection when Airflow is not installed."""

            def __init__(
                self,
                *,
                task_id: str,
                python_callable: Any,
                dag: Any = None,
                **kwargs: Any,
            ) -> None:
                self.task_id = task_id
                self.python_callable = python_callable
                self.kwargs = kwargs
                self.upstream_task_ids: set[str] = set()
                self.downstream_task_ids: set[str] = set()
                if dag is not None:
                    dag.register_task(self)

            def __rshift__(self, other: PythonOperator) -> PythonOperator:
                self.downstream_task_ids.add(other.task_id)
                other.upstream_task_ids.add(self.task_id)
                return other

        class DAG:  # type: ignore[no-redef]
            """Lightweight fallback DAG container for local pytest inspection."""

            def __init__(
                self,
                dag_id: str,
                *,
                schedule: str | None = None,
                start_date: datetime | None = None,
                catchup: bool = False,
                max_active_runs: int = 1,
                default_args: dict[str, Any] | None = None,
                tags: list[str] | None = None,
                doc_md: str | None = None,
            ) -> None:
                self.dag_id = dag_id
                self.schedule = schedule
                self.start_date = start_date
                self.catchup = catchup
                self.max_active_runs = max_active_runs
                self.default_args = default_args or {}
                self.tags = tags or []
                self.doc_md = doc_md or ""
                self.task_dict: dict[str, PythonOperator] = {}

            def __enter__(self) -> DAG:
                return self

            def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
                return None

            def register_task(self, task: PythonOperator) -> None:
                self.task_dict[task.task_id] = task

            @property
            def tasks(self) -> list[PythonOperator]:
                return list(self.task_dict.values())


default_args: dict[str, Any] = {
    "owner": "remedia-data-engineering",
    "depends_on_past": False,
    "retries": 2,
    "retry_delay": timedelta(minutes=5),
}

with DAG(
    dag_id=DAG_ID,
    schedule="@monthly",
    start_date=datetime(2026, 3, 1),
    catchup=False,
    max_active_runs=1,
    default_args=default_args,
    tags=DAG_TAGS,
    doc_md=DAG_DOC_MD,
) as dag:
    check_pdf_sources_bronze = PythonOperator(
        task_id="check_pdf_sources_bronze",
        python_callable=run_check_pdf_sources_bronze,
        dag=dag,
    )

    verify_silver_extraction_v10 = PythonOperator(
        task_id="verify_silver_extraction_v10",
        python_callable=run_verify_silver_extraction_v10,
        dag=dag,
    )

    validate_approved_release_gold = PythonOperator(
        task_id="validate_approved_release_gold",
        python_callable=run_validate_approved_release_gold,
        dag=dag,
    )

    verify_vector_index_gold = PythonOperator(
        task_id="verify_vector_index_gold",
        python_callable=run_verify_vector_index_gold,
        dag=dag,
    )

    generate_catalog_panel_v10 = PythonOperator(
        task_id="generate_catalog_panel_v10",
        python_callable=run_generate_catalog_panel_v10,
        dag=dag,
    )

    export_catalog_audit_report = PythonOperator(
        task_id="export_catalog_audit_report",
        python_callable=run_export_catalog_audit_report,
        dag=dag,
    )

    if hasattr(dag, "register_task") and not dag.task_dict:
        for _t in (
            check_pdf_sources_bronze,
            verify_silver_extraction_v10,
            validate_approved_release_gold,
            verify_vector_index_gold,
            generate_catalog_panel_v10,
            export_catalog_audit_report,
        ):
            dag.register_task(_t)

    check_pdf_sources_bronze >> verify_silver_extraction_v10
    verify_silver_extraction_v10 >> validate_approved_release_gold
    validate_approved_release_gold >> verify_vector_index_gold
    validate_approved_release_gold >> generate_catalog_panel_v10
    verify_vector_index_gold >> export_catalog_audit_report
    generate_catalog_panel_v10 >> export_catalog_audit_report
