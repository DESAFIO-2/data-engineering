"""Apache Airflow 3 Medallion DAG for RemedIA complementary sources (C01-C17).

Follows Airflow 3 best practices:
- Zero top-level I/O (all filesystem and ingestion work happens inside callables/operators).
- English `task_id` following the `<verb>_<object>_<context>` convention in `snake_case`:
  1. `collect_complementary_sources_bronze`
  2. `check_content_drift_bronze`
  3. `transform_parent_child_silver`
  4. `generate_review_panel_silver`
  5. `publish_approved_release_gold`
- Portuguese `tags` and `doc_md` for clear operational understanding by the RemedIA team.
- Includes a lightweight compatibility shim when imported in a local unit-test environment
  where `apache-airflow` is not installed, allowing full AST and graph validation in `pytest`.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

DAG_ID = "remedia_complementary_sources_medallion"
DAG_TAGS = [
    "remedia",
    "fontes-complementares",
    "arquitetura-medalhao",
    "validacao-humana",
    "rag",
]
TASK_IDS = [
    "collect_complementary_sources_bronze",
    "discover_linked_pdfs_bronze",
    "check_content_drift_bronze",
    "transform_parent_child_silver",
    "generate_review_panel_silver",
    "publish_approved_release_gold",
    "index_approved_chunks_gold",
    "evaluate_retrieval_gates_gold",
    "export_drift_audit_report",
]

DAG_DOC_MD = """
### Pipeline Medalhão (Bronze → Silver → Gold) — Fontes Complementares RemedIA (`C01`–`C17`)

Esta DAG orquestra a coleta, verificação de deriva (`SHA-256`), limpeza de ruído para economia de tokens,
segmentação semântica **Pai-Filho (`Parent-Child`)**, geração do **Painel Visual Interativo de Validação Humana**
e publicação do pacote **Gold** homologado para o índice híbrido (`ChromaDB` com `models/gemini-embedding-2` + `BM25`).

#### Padrão de Nomenclatura de Tasks (`<verbo>_<objeto>_<contexto>`)
1. `collect_complementary_sources_bronze`: Valida ou recoleta os snapshots brutos das 17 fontes complementares (`C01`–`C17`) respeitando a allowlist HTTPS e o bloqueio de `X01`/`X02`.
2. `discover_linked_pdfs_bronze`: Descobre PDFs vinculados em páginas agregadoras (`F13` Protocolos SES-DF) marcando como `pending`.
3. `check_content_drift_bronze`: Verifica a integridade criptográfica (`SHA-256`) dos arquivos e textos extraídos, emitindo `drift_report.json`.
4. `transform_parent_child_silver`: Remove menus laterais, tabelas financeiras B2B e mojibake, gerando `parent_sections.jsonl` e `child_chunks.jsonl` com cabeçalho contextual imutável `[Projeto: RemedIA | ...]`.
5. `generate_review_panel_silver`: Gera o painel visual Split-View (`painel-revisao.html`), a fila auditável (`fila-revisao.csv`) e o livro-razão de decisões (`decisoes-revisao.json`).
6. `publish_approved_release_gold`: Valida o Gate Human-in-the-Loop (HITL) e promove apenas as seções aprovadas/corrigidas para `data/releases/complementares-v1-aprovado-<YYYY-MM-DD>/`.
7. `index_approved_chunks_gold`: Constrói/valida o índice vetorial no ChromaDB usando `models/gemini-embedding-2`.
8. `evaluate_retrieval_gates_gold`: Executa gate automatizado de recuperação (`Hit@3`, abstenção e zero vazamento de excluídos).
9. `export_drift_audit_report`: Gera o relatório consolidado de deriva Bronze, governança HITL e economia de tokens.
"""


def _resolve_repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def run_collect_complementary_sources_bronze(**context: Any) -> dict[str, Any]:
    """Task 1: Verify local Bronze snapshots (or re-fetch when `live=True` in dag_run.conf)."""
    from scripts.ingest.collect_sources import (
        MANIFEST,
        ROOT,
        verify_local_bronze_integrity,
    )

    return verify_local_bronze_integrity(
        manifest_path=MANIFEST,
        data_dir=ROOT / "data",
    )


def run_check_content_drift_bronze(**context: Any) -> dict[str, Any]:
    """Task 2: Persist `drift_report.json` and fail if any Bronze file is missing or drifted."""
    import json

    from scripts.ingest.collect_sources import (
        MANIFEST,
        ROOT,
        verify_local_bronze_integrity,
    )

    report = verify_local_bronze_integrity(
        manifest_path=MANIFEST,
        data_dir=ROOT / "data",
    )
    drift_path = ROOT / "data/curation/complementares/drift_report.json"
    drift_path.parent.mkdir(parents=True, exist_ok=True)
    drift_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    if report["has_drift"]:
        raise RuntimeError(
            "Deriva ou arquivo ausente detectado na camada Bronze: "
            f"changed={report['changed_count']}, missing={report['missing_count']}"
        )
    return {
        "total_sources": report["total_sources"],
        "unchanged_count": report["unchanged_count"],
        "has_drift": report["has_drift"],
    }


def run_transform_parent_child_silver(**context: Any) -> dict[str, Any]:
    """Task 3: Clean noise, segment into Parent-Child sections, and compute token economy."""
    from scripts.ingest.build_complementary_silver import (
        MANIFEST_PATH,
        ROOT,
        SILVER_DIR,
        build_silver_layer,
    )

    return build_silver_layer(
        manifest_path=MANIFEST_PATH,
        data_dir=ROOT / "data",
        silver_dir=SILVER_DIR,
    )


def run_generate_review_panel_silver(**context: Any) -> dict[str, Any]:
    """Task 4: Build Split-View HTML review panel (`painel-revisao.html`), CSV queue, and JSON ledger."""
    from scripts.ingest.review_panel import CURATION_DIR, build_review_artifacts

    return build_review_artifacts(curation_dir=CURATION_DIR)


def run_publish_approved_release_gold(**context: Any) -> dict[str, Any]:
    """Task 5: Check HITL gate and publish immutable Gold release if all active sections are signed."""
    from scripts.ingest.approve_complementares_release import (
        RELEASES_ROOT,
        SILVER_DIR,
        evaluate_gold_gate,
        publish_gold_release,
    )

    gate = evaluate_gold_gate(silver_dir=SILVER_DIR)
    if not gate["gate_open"]:
        return {
            "status": "waiting_human_review",
            "message": "Gate Gold aguardando assinatura humana no Painel Visual (painel-revisao.html).",
            "counts": gate["counts"],
        }
    return publish_gold_release(silver_dir=SILVER_DIR, releases_root=RELEASES_ROOT)


def run_discover_linked_pdfs_bronze(**context: Any) -> dict[str, Any]:
    """Task 2B (Fase 2): Discover 2nd-level PDF protocols (`F13`) from local snapshot or live URL."""
    from scripts.ingest.collect_sources import ROOT
    from scripts.ingest.discover_linked_pdfs import (
        DEFAULT_DISCOVERY_MANIFEST,
        discover_and_optionally_fetch_pdfs,
    )

    f13_snapshot = ROOT / "data/raw/complementares/f13_index.html"
    if not f13_snapshot.exists():
        return {
            "status": "skipped_no_local_f13_snapshot",
            "message": "Snapshot local F13 não encontrado; pule ou informe `fetch_f13_live=True`.",
        }
    return discover_and_optionally_fetch_pdfs(
        index_html_path=f13_snapshot,
        manifest_path=DEFAULT_DISCOVERY_MANIFEST,
        fetch_pdfs=False,
        resolve_dns=False,
    )["summary"]


def run_index_approved_chunks_gold(**context: Any) -> dict[str, Any]:
    """Task 6 (Fase 2): Build/verify ChromaDB index with `models/gemini-embedding-2` for Gold release."""
    from rag.consolidated.complementary_index import (
        ComplementaryRelease,
        build_complementary_index,
    )
    from rag.core.config import DEFAULT_EMBEDDING_MODEL, ROOT, get_settings
    from rag.core.providers import google_embeddings
    from scripts.ingest.approve_complementares_release import (
        RELEASES_ROOT,
        SILVER_DIR,
        evaluate_gold_gate,
    )

    gate = evaluate_gold_gate(silver_dir=SILVER_DIR)
    if not gate["gate_open"]:
        return {"status": "skipped_gate_closed"}

    releases = sorted(RELEASES_ROOT.glob("complementares-v1-aprovado-*"))
    if not releases:
        return {"status": "skipped_no_gold_release"}
    latest_release = releases[-1]

    settings = get_settings()
    if not settings.has_google_api_key:
        return {"status": "skipped_missing_google_api_key"}

    model = settings.rag_embedding_model or DEFAULT_EMBEDDING_MODEL
    keys = settings.google_api_keys
    embeddings = google_embeddings(model, keys[0], fallback_keys=keys[1:])
    release = ComplementaryRelease.load(latest_release)
    loc = build_complementary_index(
        release=release,
        base=ROOT / settings.rag_vector_dir,
        model=model,
        embeddings=embeddings,
    )
    return {"status": "indexed", "location": str(loc), "chunks": len(release.chunks)}


def run_evaluate_retrieval_gates_gold(**context: Any) -> dict[str, Any]:
    """Task 7 (Fase 2): Run benchmark matrix and enforce Hit@3 / abstention / zero-leakage gates."""
    import tempfile

    from scripts.eval.eval_complementares_matrix import run_benchmark_matrix
    from scripts.ingest.approve_complementares_release import RELEASES_ROOT

    releases = sorted(RELEASES_ROOT.glob("complementares-v1-aprovado-*"))
    if not releases:
        return {"status": "skipped_no_gold_release"}
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp = Path(tmp_dir)
        matrix = run_benchmark_matrix(
            release_dir=releases[-1],
            vector_dir=tmp / "chroma",
            use_live_embeddings=False,
            results_json_path=tmp / "matrix.json",
            report_md_path=tmp / "report.md",
            report_html_path=tmp / "report.html",
        )
    hybrid = matrix["strategies"]["hybrid"]["metrics"]
    if (
        hybrid["hit_at_3"] < 0.90
        or hybrid["abstention_accuracy"] < 1.0
        or hybrid["excluded_leakage_count"] > 0
    ):
        raise RuntimeError(f"Gate de avaliação Gold reprovado: {hybrid}")
    return hybrid


def run_export_drift_audit_report(**context: Any) -> dict[str, Any]:
    """Task 8 (Fase 2): Export consolidated weekly drift & human-governance audit report."""
    from scripts.eval.export_drift_audit_report import generate_drift_audit_report

    return generate_drift_audit_report()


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
                self. kwargs = kwargs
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
    schedule="@weekly",
    start_date=datetime(2026, 3, 1),
    catchup=False,
    max_active_runs=1,
    default_args=default_args,
    tags=DAG_TAGS,
    doc_md=DAG_DOC_MD,
) as dag:
    collect_complementary_sources_bronze = PythonOperator(
        task_id="collect_complementary_sources_bronze",
        python_callable=run_collect_complementary_sources_bronze,
        dag=dag,
    )

    discover_linked_pdfs_bronze = PythonOperator(
        task_id="discover_linked_pdfs_bronze",
        python_callable=run_discover_linked_pdfs_bronze,
        dag=dag,
    )

    check_content_drift_bronze = PythonOperator(
        task_id="check_content_drift_bronze",
        python_callable=run_check_content_drift_bronze,
        dag=dag,
    )

    transform_parent_child_silver = PythonOperator(
        task_id="transform_parent_child_silver",
        python_callable=run_transform_parent_child_silver,
        dag=dag,
    )

    generate_review_panel_silver = PythonOperator(
        task_id="generate_review_panel_silver",
        python_callable=run_generate_review_panel_silver,
        dag=dag,
    )

    publish_approved_release_gold = PythonOperator(
        task_id="publish_approved_release_gold",
        python_callable=run_publish_approved_release_gold,
        dag=dag,
    )

    index_approved_chunks_gold = PythonOperator(
        task_id="index_approved_chunks_gold",
        python_callable=run_index_approved_chunks_gold,
        dag=dag,
    )

    evaluate_retrieval_gates_gold = PythonOperator(
        task_id="evaluate_retrieval_gates_gold",
        python_callable=run_evaluate_retrieval_gates_gold,
        dag=dag,
    )

    export_drift_audit_report = PythonOperator(
        task_id="export_drift_audit_report",
        python_callable=run_export_drift_audit_report,
        dag=dag,
    )

    # Registration helper if using fallback DAG context manager
    if hasattr(dag, "register_task") and not dag.task_dict:
        for _t in (
            collect_complementary_sources_bronze,
            discover_linked_pdfs_bronze,
            check_content_drift_bronze,
            transform_parent_child_silver,
            generate_review_panel_silver,
            publish_approved_release_gold,
            index_approved_chunks_gold,
            evaluate_retrieval_gates_gold,
            export_drift_audit_report,
        ):
            dag.register_task(_t)

    collect_complementary_sources_bronze >> check_content_drift_bronze
    collect_complementary_sources_bronze >> discover_linked_pdfs_bronze
    check_content_drift_bronze >> transform_parent_child_silver
    transform_parent_child_silver >> generate_review_panel_silver
    generate_review_panel_silver >> publish_approved_release_gold
    publish_approved_release_gold >> index_approved_chunks_gold
    index_approved_chunks_gold >> evaluate_retrieval_gates_gold
    publish_approved_release_gold >> export_drift_audit_report
    discover_linked_pdfs_bronze >> export_drift_audit_report
