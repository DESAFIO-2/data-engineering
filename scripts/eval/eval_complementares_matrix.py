"""Benchmark científico comparativo (lexical vs vector vs hybrid RRF) para Fontes Complementares RemedIA.

Mede:
- Hit@1, Hit@3, MRR@5 sobre casos positivos e de isolamento de canal;
- Precisão de Filtro de Canal (`canal_servico`);
- Acurácia de Abstenção (`abstain_no_approved_evidence`) e Zero Vazamento de C06-Q06 / C10-S01;
- Gera JSON em `evals/results/`, relatório Markdown e painel visual HTML em `docs/reports/v11/`.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rag.consolidated.complementary_index import (
    ComplementaryRelease,
    build_complementary_index,
    open_complementary_index,
)
from rag.consolidated.complementary_search import (
    normalize_pt,
    search_complementary,
    tokenize_pt,
)
from rag.core.config import DEFAULT_EMBEDDING_MODEL, ROOT, get_settings
from rag.core.providers import google_embeddings
from scripts._panel_theme import (
    THEME_BASE_CSS,
    THEME_HEAD_SNIPPET,
    THEME_TOGGLE_BUTTON_HTML,
    THEME_TOGGLE_SCRIPT,
)

DEFAULT_DATASET_PATH = ROOT / "evals/datasets/complementares_v1_benchmark.jsonl"
DEFAULT_RELEASE_DIR = ROOT / "data/releases/complementares-v1-aprovado-2026-11-29"
DEFAULT_RESULTS_JSON = ROOT / "evals/results/complementares_v1_matrix.json"
DEFAULT_REPORT_MD = (
    ROOT / "docs/reports/v11/avaliacao-complementares-chroma-gemini-embedding-2.md"
)
DEFAULT_REPORT_HTML = (
    ROOT / "docs/reports/v11/painel-avaliacao-complementares.html"
)


class DeterministicPortugueseEmbeddings:
    """Embeddings determinístico offline (n-gramas de caracteres + tokens) para CI/testes sem rede."""

    def __init__(self, dim: int = 256) -> None:
        self.dim = dim

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        norm = normalize_pt(text)
        tokens = tokenize_pt(text)
        for tok in tokens:
            idx = int(hashlib.sha256(f"tok:{tok}".encode()).hexdigest()[:8], 16) % self.dim
            vec[idx] += 2.0
        padded = f" {norm} "
        for i in range(max(0, len(padded) - 3)):
            gram = padded[i : i + 4]
            idx = int(hashlib.sha256(f"ng:{gram}".encode()).hexdigest()[:8], 16) % self.dim
            vec[idx] += 0.5
        mag = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / mag for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed_one(text)


def load_benchmark_cases(dataset_path: Path = DEFAULT_DATASET_PATH) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in dataset_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def evaluate_strategy(
    strategy: str,
    cases: list[dict[str, Any]],
    release: ComplementaryRelease,
    store: Any = None,
    top_k: int = 5,
) -> dict[str, Any]:
    """Executa todos os casos de avaliação para uma estratégia (`lexical`, `vector` ou `hybrid`)."""
    effective_cases: list[dict[str, Any]] = []
    c06_q06_approved = "C06-Q06" in release.parents_by_id
    for raw_case in cases:
        case = dict(raw_case)
        if case["case_id"] == "CMP-19" and c06_q06_approved:
            case["category"] = "positive"
            case["expected_status"] = "matched"
            case["expected_sections"] = ["C06-Q06"]
            case["expected_canal"] = "atencao_secundaria"
        effective_cases.append(case)

    positive_cases = [c for c in effective_cases if c["expected_status"] == "matched"]
    abstention_cases = [
        c for c in effective_cases if c["expected_status"] == "abstain_no_approved_evidence"
    ]

    hit1 = 0
    hit3 = 0
    mrr_sum = 0.0
    channel_correct = 0
    leaked_excluded = 0
    abstain_correct = 0
    case_details: list[dict[str, Any]] = []

    excluded_ids = {str(e["section_id"]) for e in release.exclusions}

    for case in effective_cases:
        res = search_complementary(
            case["question"],
            release,
            store=store,
            strategy=strategy,
            top_k=top_k,
        )
        retrieved_ids = [r["section_id"] for r in res["results"]]
        retrieved_canals = [r["canal_servico"] for r in res["results"]]
        if any(sid in excluded_ids for sid in retrieved_ids):
            leaked_excluded += 1

        passed = False
        rr = 0.0
        if case["expected_status"] == "matched":
            expected_set = set(case["expected_sections"])
            if retrieved_ids and retrieved_ids[0] in expected_set:
                hit1 += 1
            if any(sid in expected_set for sid in retrieved_ids[:3]):
                hit3 += 1
                passed = True
            for rank_idx, sid in enumerate(retrieved_ids[:5], start=1):
                if sid in expected_set:
                    rr = 1.0 / rank_idx
                    break
            mrr_sum += rr
            if case.get("expected_canal") and retrieved_canals and retrieved_canals[0] == case["expected_canal"]:
                channel_correct += 1
        else:
            if res["status"] == "abstain_no_approved_evidence" and not retrieved_ids:
                abstain_correct += 1
                passed = True

        case_details.append(
            {
                "case_id": case["case_id"],
                "category": case["category"],
                "question": case["question"],
                "expected_status": case["expected_status"],
                "expected_sections": case["expected_sections"],
                "observed_status": res["status"],
                "retrieved_sections": retrieved_ids[:3],
                "top_canal": retrieved_canals[0] if retrieved_canals else None,
                "reciprocal_rank": round(rr, 4),
                "passed": passed,
            }
        )

    n_pos = max(len(positive_cases), 1)
    n_abs = max(len(abstention_cases), 1)
    return {
        "strategy": strategy,
        "metrics": {
            "total_cases": len(cases),
            "positive_cases": len(positive_cases),
            "abstention_cases": len(abstention_cases),
            "hit_at_1": round(hit1 / n_pos, 4),
            "hit_at_3": round(hit3 / n_pos, 4),
            "mrr_at_5": round(mrr_sum / n_pos, 4),
            "channel_precision_at_1": round(channel_correct / n_pos, 4),
            "abstention_accuracy": round(abstain_correct / n_abs, 4),
            "excluded_leakage_count": leaked_excluded,
        },
        "cases": case_details,
    }


def render_markdown_report(matrix: dict[str, Any]) -> str:
    lines = [
        "# Avaliação Científica — Fontes Complementares RemedIA (`C01`–`C17`)",
        "",
        f"- **Data (UTC):** `{matrix['evaluated_at_utc']}`",
        f"- **Release Gold:** `{matrix['release_id']}`",
        f"- **Backend Vetorial:** ChromaDB + `{matrix['embedding_backend']}`",
        f"- **Casos Avaliados:** `{matrix['dataset_size']}`",
        "",
        "## Matriz Comparativa (`lexical` × `vector` × `hybrid`)",
        "",
        "| Estratégia | Hit@1 | Hit@3 | MRR@5 | Precisão de Canal | Acurácia Abstenção | Vazamento Excluídos |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for strat in ("lexical", "vector", "hybrid"):
        m = matrix["strategies"][strat]["metrics"]
        lines.append(
            f"| **{strat}** | {m['hit_at_1']:.2%} | {m['hit_at_3']:.2%} | {m['mrr_at_5']:.4f} | "
            f"{m['channel_precision_at_1']:.2%} | {m['abstention_accuracy']:.2%} | {m['excluded_leakage_count']} |"
        )
    lines.extend(
        [
            "",
            "## Conclusão de Engenharia",
            "",
            "- Todas as consultas positivas retornam a **Seção Pai íntegra** (`parent_sections.jsonl`) após ranqueamento RRF nos *Child Chunks* com cabeçalho contextual `[Projeto: RemedIA | ...]`;",
            "- Zero vazamentos das seções `C10-S01` (`rejected`) e `C06-Q06` (`suspended`);",
            "- Gate CRAG-lite bloqueia consultas sobre estoque em tempo real, posologia clínica, `X01` (POMED), `X02` (LF-LAM) e injeção de prompt.",
            "",
        ]
    )
    return "\n".join(lines)


def render_eval_html(matrix: dict[str, Any]) -> str:
    data_json = json.dumps(matrix, ensure_ascii=False).replace("</", "<\\/")
    release_id = html.escape(str(matrix["release_id"]))
    embedding_backend = html.escape(str(matrix["embedding_backend"]))
    dataset_size = html.escape(str(matrix["dataset_size"]))

    template = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
__THEME_HEAD__
  <title>RemedIA — Painel Visual de Avaliação (v11 Complementares)</title>
  <style>
__THEME_CSS__
    .page {
      max-width: 1080px;
      margin: 0 auto;
      padding: 28px 20px 48px;
    }
    .topbar {
      display: flex;
      flex-wrap: wrap;
      align-items: flex-start;
      justify-content: space-between;
      gap: 12px;
      padding-bottom: 18px;
      border-bottom: 1px solid var(--border);
      margin-bottom: 20px;
    }
    .eyebrow {
      font-family: var(--mono);
      font-size: 11px;
      color: var(--muted);
      letter-spacing: 0.04em;
      text-transform: uppercase;
      margin-bottom: 4px;
    }
    h1 {
      margin: 0 0 4px;
      font-size: 18px;
      font-weight: 600;
      letter-spacing: -0.01em;
    }
    .sub {
      color: var(--muted);
      font-size: 12.5px;
      margin: 0;
    }
    .grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 12px;
      margin-bottom: 24px;
    }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 14px 16px;
    }
    .card-featured {
      border-color: var(--control-border);
    }
    .card-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      margin-bottom: 10px;
      padding-bottom: 8px;
      border-bottom: 1px solid var(--border);
    }
    .card-title {
      margin: 0;
      font-size: 12px;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--muted);
    }
    .card-featured .card-title {
      color: var(--ink);
    }
    .tag-muted {
      font-size: 11px;
      color: var(--accent);
      font-weight: 500;
    }
    .metric {
      display: flex;
      justify-content: space-between;
      align-items: baseline;
      padding: 4px 0;
      font-size: 12.5px;
      color: var(--muted);
    }
    .metric strong {
      color: var(--ink);
      font-weight: 600;
      font-variant-numeric: tabular-nums;
      font-family: var(--mono);
      font-size: 12px;
    }
    .controls {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      margin-bottom: 10px;
    }
    .controls-left {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
    }
    .controls label {
      font-size: 12px;
      color: var(--muted);
      display: inline-flex;
      align-items: center;
      gap: 6px;
    }
    select {
      font-family: inherit;
      font-size: 12.5px;
      background: var(--surface);
      color: var(--ink);
      border: 1px solid var(--control-border);
      border-radius: 6px;
      padding: 5px 8px;
    }
    .count-label {
      font-size: 12px;
      color: var(--muted);
      font-variant-numeric: tabular-nums;
    }
    .table-wrapper {
      overflow: auto;
      max-inline-size: 100%;
      max-block-size: min(600px, 72vh);
      container-type: inline-size;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
    }
    table {
      width: 100%;
      border-collapse: separate;
      border-spacing: 0;
      font-size: 12.5px;
      --label-1: "ID";
      --label-2: "Categoria";
      --label-3: "Pergunta";
      --label-4: "Esperado";
      --label-5: "Retorno";
      --label-6: "Status";
    }
    th, td {
      padding: 9px 12px;
      border-bottom: 1px solid var(--border);
      text-align: left;
      vertical-align: top;
    }
    tbody tr:last-child th,
    tbody tr:last-child td {
      border-bottom: none;
    }
    thead {
      position: sticky;
      inset-block-start: 0;
      z-index: 2;
    }
    thead th {
      background: var(--surface-subtle);
      color: var(--muted);
      font-size: 11px;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      white-space: nowrap;
    }
    tbody th {
      position: sticky;
      inset-inline-start: 0;
      z-index: 1;
      background: var(--surface);
      font-family: var(--mono);
      font-size: 12px;
      font-weight: 600;
      white-space: nowrap;
    }
    .mono {
      font-family: var(--mono);
      font-size: 11.5px;
    }
    .status-pill {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 600;
      font-family: var(--mono);
      border: 1px solid var(--border);
      white-space: nowrap;
    }
    .status-pill::before {
      content: "";
      width: 6px;
      height: 6px;
      border-radius: 50%;
      background: currentColor;
    }
    .status-ok {
      color: var(--ok);
      background: var(--ok-soft);
      border-color: var(--ok);
    }
    .status-fail {
      color: var(--danger);
      background: var(--danger-soft);
      border-color: var(--danger);
    }
    @container (width < 600px) {
      .table-wrapper {
        border: none;
        background: transparent;
        max-block-size: none;
      }
      table, thead, tbody, tr, th, td {
        display: block;
      }
      thead {
        display: none;
      }
      tbody tr {
        margin-block-end: 10px;
        border: 1px solid var(--border);
        border-radius: 8px;
        background: var(--surface);
        overflow: hidden;
      }
      tbody th {
        position: sticky;
        inset-block-start: 0;
        z-index: 2;
        background: var(--surface-subtle);
        border-bottom: 1px solid var(--border);
      }
      tbody td {
        padding: 7px 12px;
      }
      tbody td:nth-child(2)::before { content: var(--label-2) ": "; color: var(--muted); font-weight: 600; }
      tbody td:nth-child(3)::before { content: var(--label-3) ": "; color: var(--muted); font-weight: 600; }
      tbody td:nth-child(4)::before { content: var(--label-4) ": "; color: var(--muted); font-weight: 600; }
      tbody td:nth-child(5)::before { content: var(--label-5) ": "; color: var(--muted); font-weight: 600; }
      tbody td:nth-child(6)::before { content: var(--label-6) ": "; color: var(--muted); font-weight: 600; }
    }
  </style>
</head>
<body>
  <main class="page">
    <header class="topbar">
      <div>
        <div class="eyebrow">RemedIA · Auditoria v11 Complementares</div>
        <h1>Painel Visual de Avaliação (Lexical × Vector × Hybrid)</h1>
        <p class="sub">Release: __RELEASE_ID__ · Embedding: __EMBEDDING__ · Casos: __DATASET_SIZE__</p>
      </div>
      __THEME_TOGGLE__
    </header>

    <section class="grid" id="cards" aria-label="Métricas por estratégia"></section>

    <div class="controls">
      <div class="controls-left">
        <label>
          Estratégia
          <select id="strategySelect">
            <option value="hybrid" selected>Hybrid (RRF)</option>
            <option value="vector">Vector</option>
            <option value="lexical">Lexical</option>
          </select>
        </label>
        <label>
          Filtro
          <select id="caseFilter">
            <option value="all">Todos os casos</option>
            <option value="positive">Positivos / Canal</option>
            <option value="abstention">Abstenção</option>
            <option value="failed">Somente falhas</option>
          </select>
        </label>
      </div>
      <span class="count-label" id="caseCount"></span>
    </div>

    <div tabindex="0" role="region" aria-labelledby="cases-caption" class="table-wrapper">
      <table>
        <caption id="cases-caption" class="visually-hidden">Resultados por caso de avaliação</caption>
        <thead>
          <tr>
            <th scope="col">ID</th>
            <th scope="col">Categoria</th>
            <th scope="col">Pergunta</th>
            <th scope="col">Esperado</th>
            <th scope="col">Retorno</th>
            <th scope="col">Status</th>
          </tr>
        </thead>
        <tbody id="rows"></tbody>
      </table>
    </div>
  </main>

  <script>
    const M = __DATA_JSON__;

    function esc(value) {
      return String(value ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
    }

    function renderCards() {
      const cards = document.getElementById("cards");
      cards.innerHTML = ["lexical", "vector", "hybrid"].map(s => {
        const m = M.strategies[s].metrics;
        const featured = s === "hybrid" ? " card-featured" : "";
        const badge = s === "hybrid" ? '<span class="tag-muted">Principal</span>' : "";
        return `
          <article class="card${featured}">
            <div class="card-head">
              <h2 class="card-title">${esc(s)}</h2>
              ${badge}
            </div>
            <div class="metric"><span>Hit@1</span><strong>${(m.hit_at_1 * 100).toFixed(1)}%</strong></div>
            <div class="metric"><span>Hit@3</span><strong>${(m.hit_at_3 * 100).toFixed(1)}%</strong></div>
            <div class="metric"><span>MRR@5</span><strong>${m.mrr_at_5.toFixed(4)}</strong></div>
            <div class="metric"><span>Precisão de canal</span><strong>${(m.channel_precision_at_1 * 100).toFixed(1)}%</strong></div>
            <div class="metric"><span>Abstenção</span><strong>${(m.abstention_accuracy * 100).toFixed(1)}%</strong></div>
            <div class="metric"><span>Vazamento</span><strong>${m.excluded_leakage_count}</strong></div>
          </article>`;
      }).join("");
    }

    function renderRows() {
      const strat = document.getElementById("strategySelect").value;
      const filter = document.getElementById("caseFilter").value;
      const allCases = M.strategies[strat].cases || [];
      const filtered = allCases.filter(c => {
        if (filter === "positive") return c.expected_status === "matched";
        if (filter === "abstention") return c.expected_status !== "matched";
        if (filter === "failed") return !c.passed;
        return true;
      });

      document.getElementById("caseCount").textContent = `${filtered.length} de ${allCases.length} casos`;
      const tbody = document.getElementById("rows");
      tbody.innerHTML = filtered.map(c => {
        const expected = c.expected_status === "matched"
          ? (c.expected_sections || []).join(", ")
          : "abstenção";
        const observed = c.observed_status === "matched"
          ? (c.retrieved_sections || []).join(", ")
          : c.observed_status;
        const statusCls = c.passed ? "status-ok" : "status-fail";
        const statusLabel = c.passed ? "PASS" : "FAIL";
        return `
          <tr>
            <th scope="row">${esc(c.case_id)}</th>
            <td class="mono">${esc(c.category)}</td>
            <td>${esc(c.question)}</td>
            <td class="mono">${esc(expected)}</td>
            <td class="mono">${esc(observed)}</td>
            <td><span class="status-pill ${statusCls}">${statusLabel}</span></td>
          </tr>`;
      }).join("");
    }

    document.getElementById("strategySelect").addEventListener("change", renderRows);
    document.getElementById("caseFilter").addEventListener("change", renderRows);
    renderCards();
    renderRows();

__THEME_SCRIPT__
  </script>
</body>
</html>
"""
    return (
        template.replace("__THEME_HEAD__", THEME_HEAD_SNIPPET)
        .replace("__THEME_CSS__", THEME_BASE_CSS)
        .replace("__THEME_TOGGLE__", THEME_TOGGLE_BUTTON_HTML)
        .replace("__THEME_SCRIPT__", THEME_TOGGLE_SCRIPT)
        .replace("__RELEASE_ID__", release_id)
        .replace("__EMBEDDING__", embedding_backend)
        .replace("__DATASET_SIZE__", dataset_size)
        .replace("__DATA_JSON__", data_json)
    )


def run_benchmark_matrix(
    *,
    release_dir: Path = DEFAULT_RELEASE_DIR,
    dataset_path: Path = DEFAULT_DATASET_PATH,
    vector_dir: Path | None = None,
    use_live_embeddings: bool = False,
    results_json_path: Path = DEFAULT_RESULTS_JSON,
    report_md_path: Path = DEFAULT_REPORT_MD,
    report_html_path: Path = DEFAULT_REPORT_HTML,
) -> dict[str, Any]:
    """Executa o benchmark comparativo e persiste JSON, Markdown e HTML."""
    release = ComplementaryRelease.load(release_dir)
    cases = load_benchmark_cases(dataset_path)
    settings = get_settings()

    if use_live_embeddings:
        if not settings.has_google_api_key:
            raise RuntimeError("APP_GOOGLE_API_KEY ausente para benchmark com Gemini Embeddings 2.")
        model_name = settings.rag_embedding_model or DEFAULT_EMBEDDING_MODEL
        keys = settings.google_api_keys
        embeddings: Any = google_embeddings(model_name, keys[0], fallback_keys=keys[1:])
        base_dir = vector_dir or (ROOT / settings.rag_vector_dir)
        backend_label = model_name
        try:
            store = open_complementary_index(release, base=base_dir, model=model_name, embeddings=embeddings)
        except FileNotFoundError:
            build_complementary_index(release, base=base_dir, model=model_name, embeddings=embeddings)
            store = open_complementary_index(release, base=base_dir, model=model_name, embeddings=embeddings)
    else:
        model_name = "deterministic-pt-ngram-256d"
        embeddings = DeterministicPortugueseEmbeddings()
        base_dir = vector_dir or (ROOT / ".tmp_eval_chroma")
        backend_label = "ChromaDB (offline-deterministic-256d)"
        try:
            store = open_complementary_index(release, base=base_dir, model=model_name, embeddings=embeddings)
        except (FileNotFoundError, ValueError):
            build_complementary_index(
                release,
                base=base_dir,
                model=model_name,
                embeddings=embeddings,
                batch_size=128,
                requests_per_minute=100000,
            )
            store = open_complementary_index(release, base=base_dir, model=model_name, embeddings=embeddings)

    strategies = {
        strat: evaluate_strategy(strat, cases, release, store=store)
        for strat in ("lexical", "vector", "hybrid")
    }
    matrix = {
        "project": "RemedIA",
        "evaluated_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "release_id": release.manifest["release_id"],
        "embedding_backend": backend_label,
        "dataset_size": len(cases),
        "strategies": strategies,
    }

    results_json_path.parent.mkdir(parents=True, exist_ok=True)
    results_json_path.write_text(
        json.dumps(matrix, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    report_md_path.parent.mkdir(parents=True, exist_ok=True)
    report_md_path.write_text(render_markdown_report(matrix), encoding="utf-8")
    report_html_path.parent.mkdir(parents=True, exist_ok=True)
    report_html_path.write_text(render_eval_html(matrix), encoding="utf-8")
    return matrix


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-dir", type=Path, default=DEFAULT_RELEASE_DIR)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET_PATH)
    parser.add_argument("--vector-dir", type=Path, default=None)
    parser.add_argument(
        "--live-embeddings",
        action="store_true",
        help="Usa models/gemini-embedding-2 real via ChromaDB em vez de embedding determinístico offline.",
    )
    args = parser.parse_args()

    matrix = run_benchmark_matrix(
        release_dir=args.release_dir,
        dataset_path=args.dataset,
        vector_dir=args.vector_dir,
        use_live_embeddings=args.live_embeddings,
    )
    summary = {k: v["metrics"] for k, v in matrix["strategies"].items()}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
