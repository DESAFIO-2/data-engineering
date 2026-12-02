"""Benchmark PFPB: protocolo congelado, três estratégias, falhas e contexto auditáveis."""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
import statistics
import time
from pathlib import Path
from typing import Any

from rag.pfpb.data import Release, digest, jsonl, now, read, write
from rag.pfpb.search import VectorIndex, search_pfpb
from scripts._panel_theme import (
    THEME_BASE_CSS,
    THEME_HEAD_SNIPPET,
    THEME_TOGGLE_BUTTON_HTML,
    THEME_TOGGLE_SCRIPT,
)


def freeze(
    dev: Path, test: Path, output: Path, reviewer: str, parameters: dict[str, Any]
) -> dict[str, Any]:
    if output.exists():
        raise ValueError("Protocolo já congelado; use nova versão para mudanças")
    dev_cases, test_cases = jsonl(dev), jsonl(test)
    if not reviewer.strip() or not dev_cases or not test_cases:
        raise ValueError("Revisor e dois conjuntos não vazios obrigatórios")
    required = {
        "case_id",
        "question",
        "mode",
        "filters",
        "expected_status",
        "expected_ids",
        "group",
    }
    for case in dev_cases + test_cases:
        if not required <= case.keys() or case.get("review_status") != "approved":
            raise ValueError("Caso sem contrato/rótulo humano aprovado")
    if {c["group"] for c in dev_cases} & {c["group"] for c in test_cases}:
        raise ValueError("Grupos de consultas compartilhados entre dev/test")
    from rag.pfpb.data import normalize

    if {normalize(c["question"]) for c in dev_cases} & {
        normalize(c["question"]) for c in test_cases
    }:
        raise ValueError("Perguntas idênticas entre dev/test")
    if len({c["case_id"] for c in dev_cases + test_cases}) != len(dev_cases + test_cases):
        raise ValueError("Case IDs duplicados")
    result = dict(
        schema_version=1,
        frozen_at_utc=now(),
        reviewer=reviewer,
        dev_sha256=hashlib.sha256(dev.read_bytes()).hexdigest(),
        test_sha256=hashlib.sha256(test.read_bytes()).hexdigest(),
        parameters=parameters,
    )
    write(output, result)
    return result


def evaluate(
    cases: list[dict[str, Any]], release: Release, strategy: str, index: Any, params: dict[str, Any]
) -> dict[str, Any]:
    details = []
    for case in cases:
        start = time.perf_counter()
        try:
            result = search_pfpb(
                case["question"],
                release,
                strategy=strategy,
                index=index,
                mode=case["mode"],
                filters=case["filters"],
                **params,
            )
            ids = [r["establishment_id"] for r in result["records"]]
            expected = set(case["expected_ids"])
            eligible = {
                r["establishment_id"]
                for r in release.records
                if all(
                    str(r.get(k) or "").casefold() == str(v).casefold()
                    for k, v in case["filters"].items()
                )
            }
            ranked = case["mode"] == "ranked" and case["expected_status"] == "matched"
            positive = [position for position, key in enumerate(ids[:5], 1) if key in expected]
            all_ids = set(ids)
            if case["mode"] == "listing":
                offset = result["next_offset"]
                while offset is not None:
                    page = search_pfpb(
                        case["question"],
                        release,
                        strategy=strategy,
                        index=index,
                        mode="listing",
                        filters=case["filters"],
                        offset=offset,
                        **params,
                    )
                    all_ids.update(r["establishment_id"] for r in page["records"])
                    offset = page["next_offset"]
            structured_ok = (
                all_ids == expected
                if case["mode"] == "listing"
                else result["total_filtered"] == len(expected)
                if case["mode"] == "count"
                else True
            )
            details.append(
                dict(
                    case_id=case["case_id"],
                    ranked=ranked,
                    expected_status=case["expected_status"],
                    status=result["status"],
                    retrieved_ids=ids,
                    hit1=bool(ids and ids[0] in expected),
                    hit3=bool(expected & set(ids[:3])),
                    mrr5=1 / min(positive) if positive else 0,
                    recall5=len(expected & set(ids[:5])) / len(expected) if expected else None,
                    filter_ok=all_ids <= eligible,
                    structured_ok=structured_ok,
                    status_ok=result["status"] == case["expected_status"],
                    context_tokens=result["token_usage"]["context_tokens"],
                    leaked_ids=sorted(all_ids - {r["establishment_id"] for r in release.records}),
                    elapsed_ms=(time.perf_counter() - start) * 1000,
                    error=None,
                )
            )
        except Exception as exc:
            from rag.core.providers import error_detail

            details.append(
                dict(
                    case_id=case["case_id"],
                    ranked=case["mode"] == "ranked" and case["expected_status"] == "matched",
                    hit1=False,
                    hit3=False,
                    mrr5=0,
                    recall5=0,
                    filter_ok=False,
                    structured_ok=False,
                    status_ok=False,
                    expected_status=case["expected_status"],
                    context_tokens=0,
                    leaked_ids=[],
                    elapsed_ms=(time.perf_counter() - start) * 1000,
                    error=error_detail(exc),
                )
            )
    positives = [d for d in details if d["ranked"]]
    abstentions = [d for d in details if d["expected_status"] != "matched"]

    def mean(key: str, values: list[dict[str, Any]]) -> float | None:
        return statistics.mean(float(d[key]) for d in values) if values else None

    latencies = sorted(d["elapsed_ms"] for d in details)
    return dict(
        strategy=strategy,
        cases=details,
        metrics={
            "Hit@1": mean("hit1", positives),
            "Hit@3": mean("hit3", positives),
            "MRR@5": mean("mrr5", positives),
            "Recall@5": mean("recall5", positives),
            "filter_accuracy": mean("filter_ok", details),
            "status_accuracy": mean("status_ok", details),
            "abstention_accuracy": mean("status_ok", abstentions),
            "structured_accuracy": mean("structured_ok", [d for d in details if not d["ranked"]]),
            "leaks": sum(len(d["leaked_ids"]) for d in details),
            "failures": sum(d["error"] is not None for d in details),
            "latency_p50_ms": statistics.median(latencies) if latencies else None,
            "latency_p95_ms": latencies[max(0, math.ceil(len(latencies) * 0.95) - 1)]
            if latencies
            else None,
            "mean_context_tokens_estimated": mean("context_tokens", details),
        },
    )


def report(output: Path, result: dict[str, Any]) -> None:
    output.mkdir(parents=True, exist_ok=True)
    write(output / "matrix.json", result)
    lines = [
        "# Avaliação PFPB",
        "",
        f"Modo: {result['mode']}. Release: {result['release_fingerprint']}.",
        "",
        "Falhas contam no denominador. Parâmetros congelados; uma execução por caso, "
        "sem cache de consulta.",
        "Tokens estimados por caracteres/4; custos monetários indisponíveis sem tabela de preços.",
        "",
    ]
    for evaluation in result["evaluations"]:
        lines += [
            f"## {evaluation['strategy']}",
            "",
            "```json",
            json.dumps(evaluation["metrics"], indent=2),
            "```",
            "",
        ]
    lines += [
        "Não há promoção automática de estratégia. "
        "Interpretar métricas por tipo de consulta e tamanho da amostra."
    ]
    (output / "relatorio.md").write_text("\n".join(lines), encoding="utf-8")
    body = "".join(
        "<h2>"
        + html.escape(e["strategy"])
        + "</h2><pre>"
        + html.escape(json.dumps(e["metrics"], indent=2))
        + "</pre><details><summary>Casos e falhas</summary><pre>"
        + html.escape(json.dumps(e["cases"], ensure_ascii=False, indent=2))
        + "</pre></details>"
        for e in result["evaluations"]
    )
    document = f"""<!doctype html><html lang="pt-BR"><meta charset="utf-8">
<title>Avaliação PFPB</title>
{THEME_HEAD_SNIPPET}<style>{THEME_BASE_CSS}
body{{background:var(--bg);color:var(--ink);font-family:var(--sans);
max-width:1080px;margin:auto;padding:24px}}
pre{{white-space:pre-wrap;overflow-wrap:anywhere}}</style>
<h1>Comparativo PFPB — {html.escape(result["mode"])}</h1>{THEME_TOGGLE_BUTTON_HTML}
<p>Tokens estimados. Falhas incluídas. Nenhuma superioridade presumida.</p>
{body}<script>{THEME_TOGGLE_SCRIPT}</script></html>"""
    (output / "painel-avaliacao.html").write_text(document, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("freeze", "evaluate"))
    parser.add_argument("--dev", type=Path, required=True)
    parser.add_argument("--test", type=Path, required=True)
    parser.add_argument("--protocol", type=Path, required=True)
    parser.add_argument("--reviewer", default="")
    parser.add_argument("--release", type=Path)
    parser.add_argument("--index", type=Path)
    parser.add_argument("--output", type=Path, default=Path("docs/reports/pfpb"))
    parser.add_argument("--split", choices=("dev", "test"), default="dev")
    parser.add_argument("--min-similarity", type=float, default=0.65)
    args = parser.parse_args()
    if args.command == "freeze":
        result = freeze(
            args.dev,
            args.test,
            args.protocol,
            args.reviewer,
            {"min_similarity": args.min_similarity, "rrf_k": 60, "limit": 5},
        )
    else:
        if args.release is None or args.index is None:
            parser.error("--release e --index obrigatórios")
        protocol = read(args.protocol)
        for split, path in (("dev", args.dev), ("test", args.test)):
            if hashlib.sha256(path.read_bytes()).hexdigest() != protocol[split + "_sha256"]:
                raise ValueError("Benchmark mudou depois do congelamento")
        release = Release.load(args.release)
        cases = jsonl(args.dev if args.split == "dev" else args.test)
        known = {r["establishment_id"] for r in release.records}
        if any(set(c["expected_ids"]) - known for c in cases):
            raise ValueError("Gabarito aponta para IDs fora do release aprovado")
        from rag.core.config import get_settings
        from rag.core.providers import google_embeddings

        settings = get_settings()
        embeddings = google_embeddings(settings.rag_embedding_model, settings.google_api_keys)
        index = VectorIndex(release, args.index, settings.rag_embedding_model, embeddings)
        result = dict(
            mode="real_provider",
            split=args.split,
            generated_at_utc=now(),
            release_fingerprint=release.manifest["release_fingerprint"],
            protocol_sha256=digest(protocol),
            model=settings.rag_embedding_model,
            index=read(args.index / "index.json"),
            parameters=protocol["parameters"],
            evaluations=[
                evaluate(cases, release, strategy, index, protocol["parameters"])
                for strategy in ("lexical", "vector", "hybrid")
            ],
        )
        # Resultados não substituem execuções anteriores.
        report(args.output / (args.split + "-" + digest(result)[:16]), result)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
