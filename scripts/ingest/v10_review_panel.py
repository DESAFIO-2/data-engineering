"""Painel Visual Explorador & Auditoria para o Catálogo Principal v10 (RemedIA).

Lê o release homologado `corpus-consolidado-v10-aprovado-2026-11-17` (F01 RENAME 2024,
F03 REME-DF 2026, F04 Farmácia Popular) de forma estritamente não destrutiva e gera:
- `data/curation/v10/painel-v10.html` (Split-View com busca em todas as 1.727 apresentações)
- `data/curation/v10/resumo-auditoria-v10.json`
- Suporte opcional a `--serve --port 8766` com `ThreadingHTTPServer`.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from scripts._panel_theme import (
    THEME_BASE_CSS,
    THEME_HEAD_SNIPPET,
    THEME_TOGGLE_BUTTON_HTML,
    THEME_TOGGLE_SCRIPT,
)

ROOT = Path(__file__).resolve().parents[2]
V10_RELEASE_DIR = ROOT / "data/releases/corpus-consolidado-v10-aprovado-2026-11-17"
V10_CURATION_DIR = ROOT / "data/curation/v10"
V10_VECTOR_DIR = ROOT / "data/vectorstore/chroma/consolidated"


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def inspect_v10_vector_index(vector_dir: Path = V10_VECTOR_DIR) -> dict[str, Any]:
    """Lê o marcador index.json do índice ChromaDB consolidado sem chamar rede."""
    markers = sorted(vector_dir.glob("*/index.json")) if vector_dir.exists() else []
    if not markers:
        return {"present": False, "path": None}
    data = json.loads(markers[-1].read_text(encoding="utf-8"))
    return {
        "present": True,
        "path": str(markers[-1].relative_to(ROOT)) if markers[-1].is_relative_to(ROOT) else str(markers[-1]),
        "embedding_model": data.get("embedding_model"),
        "embedding_dimension": data.get("embedding_dimension"),
        "count": data.get("count"),
        "release_fingerprint": data.get("release_fingerprint"),
    }


def collect_v10_panel_data(
    release_dir: Path = V10_RELEASE_DIR,
    vector_dir: Path = V10_VECTOR_DIR,
) -> dict[str, Any]:
    """Carrega catálogo v10, ocorrências, evidências, exclusões e estado vetorial para o painel."""
    from rag.consolidated.release import ConsolidatedRelease

    release = ConsolidatedRelease.load(release_dir)
    exclusions = _load_jsonl(release_dir / "exclusions.jsonl")
    domain_review = json.loads((release_dir / "domain_review.json").read_bytes())

    ev_by_occ: dict[str, dict[str, Any]] = {
        str(ev["occurrence_id"]): ev for ev in release.evidence
    }
    occ_by_id: dict[str, dict[str, Any]] = {
        str(occ["occurrence_id"]): occ for occ in release.occurrences
    }

    items: list[dict[str, Any]] = []
    partial_count = 0
    normalized_count = 0

    for cat in release.catalog:
        exact_supported = bool(cat.get("exact_presentation_supported", True))
        if not exact_supported:
            partial_count += 1

        occ_details: list[dict[str, Any]] = []
        has_norm = False
        for oid in cat.get("occurrence_ids", []):
            occ = occ_by_id.get(str(oid))
            if occ is None:
                continue
            ev = ev_by_occ.get(str(oid), {})
            norm_info = occ.get("normalized") or {}
            if norm_info:
                has_norm = True
            src = occ.get("source") or {}
            occ_details.append(
                {
                    "occurrence_id": str(oid),
                    "evidence_id": str(ev.get("evidence_id", "")),
                    "source_id": str(src.get("source_id", "")),
                    "version": str(src.get("version", "")),
                    "page": src.get("page"),
                    "source_row_number": occ.get("source_row_number"),
                    "source_code": occ.get("source_code") or "",
                    "channel": occ.get("channel") or "",
                    "component": occ.get("component") or "",
                    "raw_text": str(occ.get("raw_text", "")),
                    "indexed_text": str(ev.get("text", "")),
                    "normalized": norm_info,
                }
            )
        if has_norm:
            normalized_count += 1

        items.append(
            {
                "medicine_id": str(cat["medicine_id"]),
                "normalized_label": str(cat.get("normalized_label", "")),
                "active_ingredient": str(cat.get("active_ingredient", "")),
                "strength": str(cat.get("strength", "-")),
                "form": str(cat.get("form", "-")),
                "release_characteristic": str(cat.get("release_characteristic") or ""),
                "exact_presentation_supported": exact_supported,
                "source_ids": list(cat.get("source_ids", [])),
                "review_status": str(cat.get("review_status", "approved")),
                "has_normalization": has_norm,
                "occurrences": occ_details,
            }
        )

    vector_info = inspect_v10_vector_index(vector_dir)
    summary = {
        "project": "RemedIA",
        "release_version": str(release.manifest.get("release_version", "")),
        "fingerprint": release.fingerprint,
        "generated_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "reviewer": str(domain_review.get("reviewer") or "Jhiovana"),
        "review_reference": str((release.manifest.get("review_reference") or {}).get("path", "")),
        "counts": {
            "catalog_entries": len(items),
            "occurrences": len(release.occurrences),
            "evidence": len(release.evidence),
            "exclusions": len(exclusions),
            "exact_presentations": len(items) - partial_count,
            "partial_presentations": partial_count,
            "normalized_entries": normalized_count,
        },
        "sources": release.manifest.get("sources", {}),
        "vector_index": vector_info,
    }
    return {
        "summary": summary,
        "items": items,
        "exclusions": exclusions,
    }


_V10_PANEL_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  __THEME_HEAD__
  <title>RemedIA — Painel Visual do Catálogo Consolidado v10 (F01 / F03 / F04)</title>
  <style>
__THEME_CSS__

    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto,
        "Helvetica Neue", Arial, sans-serif;
      background: var(--bg);
      color: var(--ink);
      line-height: 1.5;
      display: flex;
      flex-direction: column;
      height: 100vh;
      overflow: hidden;
    }

    header {
      background: var(--surface);
      border-bottom: 1px solid var(--border);
      padding: 10px 20px;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 14px;
    }
    .brand { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; }
    .brand-tag {
      font-size: 11px;
      font-weight: 600;
      letter-spacing: 0.06em;
      text-transform: uppercase;
      color: var(--muted);
    }
    .brand h1 {
      margin: 0;
      font-size: 15.5px;
      font-weight: 600;
      letter-spacing: -0.01em;
    }
    .header-right {
      display: flex;
      align-items: center;
      gap: 14px;
      flex-wrap: wrap;
    }
    .kpi-strip {
      display: flex;
      align-items: center;
      gap: 14px;
      flex-wrap: wrap;
      font-size: 12px;
      color: var(--muted);
    }
    .kpi-strip strong {
      font-variant-numeric: tabular-nums;
      font-weight: 600;
      color: var(--ink);
    }
    .kpi-strip .kpi-ok strong { color: var(--ok); }
    .kpi-strip .kpi-accent strong { color: var(--accent); }
    .kpi-strip .kpi-warn strong { color: var(--warn); }
    .kpi-strip .kpi-danger strong { color: var(--danger); }

    .toolbar {
      background: var(--surface);
      border-bottom: 1px solid var(--border);
      padding: 8px 20px;
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
    }
    .toolbar-controls {
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      align-items: center;
    }
    .toolbar-meta {
      display: flex;
      gap: 12px;
      align-items: center;
      flex-wrap: wrap;
      font-size: 12px;
      color: var(--muted);
      font-variant-numeric: tabular-nums;
    }
    input[type="text"], select {
      font-family: inherit;
      font-size: 12.5px;
      padding: 6px 10px;
      border-radius: 6px;
      border: 1px solid var(--control-border);
      background: var(--surface);
      color: var(--ink);
    }
    input[type="text"]::placeholder { color: var(--muted); }
    .search-input { width: 300px; max-width: 100%; }

    .workspace {
      display: grid;
      grid-template-columns: 296px 1fr 1.05fr;
      flex: 1;
      overflow: hidden;
      min-height: 0;
    }
    .sidebar {
      background: var(--surface);
      border-right: 1px solid var(--border);
      overflow-y: auto;
    }
    .meta-note {
      font-size: 11.5px;
      color: var(--muted);
      padding: 8px 14px;
      border-bottom: 1px solid var(--border);
      background: var(--surface-subtle);
    }
    .item-row {
      padding: 10px 14px;
      border-bottom: 1px solid var(--border);
      border-left: 3px solid transparent;
      cursor: pointer;
      transition: background 0.12s;
    }
    .item-row:hover { background: var(--surface-subtle); }
    .item-row.active {
      background: var(--accent-soft);
      border-left-color: var(--accent);
    }
    .item-top {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 6px;
      margin-bottom: 4px;
    }
    .tag-group { display: flex; gap: 4px; flex-wrap: wrap; align-items: center; }
    .item-title {
      font-size: 12.5px;
      font-weight: 500;
      color: var(--ink);
      line-height: 1.35;
    }
    .item-sub {
      font-size: 11px;
      color: var(--muted);
      margin-top: 3px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      overflow-wrap: anywhere;
    }

    .badge {
      display: inline-block;
      font-size: 10px;
      font-weight: 600;
      padding: 2px 7px;
      border-radius: 4px;
      letter-spacing: 0.03em;
      text-transform: uppercase;
      border: 1px solid transparent;
      font-variant-numeric: tabular-nums;
    }
    .badge-source {
      background: transparent;
      color: var(--accent);
      border-color: var(--accent);
    }
    .badge-ok {
      background: var(--ok-soft);
      color: var(--ok);
      border-color: var(--ok);
    }
    .badge-warn {
      background: var(--warn-soft);
      color: var(--warn);
      border-color: var(--warn);
    }
    .badge-danger {
      background: var(--danger-soft);
      color: var(--danger);
      border-color: var(--danger);
    }

    .pane {
      overflow-y: auto;
      padding: 16px 20px 24px;
      border-right: 1px solid var(--border);
      background: var(--bg);
      min-width: 0;
    }
    .pane:last-child { border-right: none; }
    .pane-head {
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding-bottom: 10px;
      margin-bottom: 14px;
      border-bottom: 1px solid var(--border);
      gap: 8px;
    }
    .pane-head h2 {
      margin: 0;
      font-size: 11.5px;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--muted);
    }

    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 12px 14px;
      margin-bottom: 12px;
      font-size: 12.5px;
      min-width: 0;
    }
    .card-danger {
      border-color: var(--danger);
      background: var(--danger-soft);
    }
    .card-head {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
      font-size: 12.5px;
    }
    .muted-inline {
      font-size: 11.5px;
      color: var(--muted);
    }
    .kv-grid {
      margin-top: 10px;
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 8px 14px;
      font-size: 12px;
    }
    .kv-item { min-width: 0; overflow-wrap: anywhere; }
    .kv-label {
      display: block;
      font-size: 10.5px;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--muted);
    }
    .kv-val { color: var(--ink); font-weight: 500; }

    .mono-inline {
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 11.5px;
      color: var(--ink);
      overflow-wrap: anywhere;
    }

    .code-box {
      background: var(--surface-subtle);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 10px 12px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 12px;
      line-height: 1.55;
      white-space: pre-wrap;
      overflow-wrap: anywhere;
      word-break: break-word;
      margin: 8px 0 0;
      color: var(--ink);
    }

    .meta-disclosure {
      margin-top: 8px;
      border: 1px solid var(--border);
      border-radius: 6px;
      background: var(--surface-subtle);
    }
    .meta-disclosure summary {
      cursor: pointer;
      padding: 5px 10px;
      font-size: 11.5px;
      font-weight: 500;
      color: var(--muted);
      list-style: none;
    }
    .meta-disclosure summary::-webkit-details-marker { display: none; }
    .meta-disclosure summary::before {
      content: "▸ ";
      display: inline-block;
      transition: transform 0.12s;
    }
    .meta-disclosure[open] summary::before { content: "▾ "; }
    .meta-body {
      padding: 8px 10px;
      border-top: 1px solid var(--border);
      font-size: 11.5px;
      color: var(--muted);
      overflow-wrap: anywhere;
    }
    .norm-pre {
      margin: 0;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 11.5px;
      line-height: 1.5;
      color: var(--accent);
      white-space: pre-wrap;
      overflow-wrap: anywhere;
      word-break: break-word;
    }

    @media (max-width: 1024px) {
      body { height: auto; overflow: auto; }
      .workspace { grid-template-columns: 1fr; overflow: visible; }
      .sidebar { max-height: 320px; border-right: none; border-bottom: 1px solid var(--border); }
      .pane { border-right: none; border-bottom: 1px solid var(--border); overflow: visible; }
      .kv-grid { grid-template-columns: 1fr; }
    }
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <span class="brand-tag">RemedIA · Catálogo v10</span>
      <h1>Painel Visual do Catálogo Consolidado (F01 / F03 / F04)</h1>
    </div>
    <div class="header-right">
      <div class="kpi-strip">
        <span><strong>__CATALOG_ENTRIES__</strong> apresentações</span>
        <span class="kpi-ok"><strong>__EVIDENCE_COUNT__</strong> evidências</span>
        <span class="kpi-accent"><strong>__EXACT_COUNT__</strong> exatas</span>
        <span class="kpi-warn"><strong>__PARTIAL_COUNT__</strong> parciais</span>
        <span><strong>__NORMALIZED_COUNT__</strong> normalizadas</span>
        <span class="kpi-danger"><strong>__EXCLUSIONS_COUNT__</strong> exclusões</span>
      </div>
      __THEME_TOGGLE__
    </div>
  </header>

  <div class="toolbar">
    <div class="toolbar-controls">
      <input
        type="text"
        id="q"
        class="search-input"
        placeholder="Buscar medicamento, dosagem, código REME ou ID..."
      />
      <select id="srcFilter">
        <option value="">Todas as Fontes (F01 / F03 / F04)</option>
        <option value="F01">F01 — RENAME 2024</option>
        <option value="F03">F03 — REME-DF 2026</option>
        <option value="F04">F04 — Farmácia Popular</option>
      </select>
      <select id="modeFilter">
        <option value="">Todas as Apresentações</option>
        <option value="partial">Apenas Parciais (exact=false)</option>
        <option value="normalized">Com Normalização Aditiva</option>
        <option value="exclusions">Exclusões da Publicação (__EXCLUSIONS_COUNT__)</option>
      </select>
    </div>
    <div class="toolbar-meta">
      <span id="matchCount"></span>
    </div>
  </div>

  <div class="workspace">
    <aside class="sidebar">
      <div class="meta-note" id="listNote"></div>
      <div id="itemList"></div>
    </aside>
    <section class="pane">
      <div class="pane-head">
        <h2>1. Origem nos PDFs (Bronze / Ocorrências Literais)</h2>
      </div>
      <div id="leftDetail"></div>
    </section>
    <section class="pane">
      <div class="pane-head">
        <h2>2. Catálogo Normalizado Gold &amp; Evidência ChromaDB</h2>
      </div>
      <div id="rightDetail"></div>
    </section>
  </div>

  <script>
    const DATA = __DATA_JSON__;
    const RELEASE_VERSION = __RELEASE_JSON__;
    const VEC_LABEL = __VEC_JSON__;
    let currentId = DATA.items.length ? DATA.items[0].medicine_id : null;

    function esc(s) {
      return String(s ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
    }

    function renderList() {
      const q = document.getElementById("q").value.toLowerCase().trim();
      const src = document.getElementById("srcFilter").value;
      const mode = document.getElementById("modeFilter").value;
      const listEl = document.getElementById("itemList");
      listEl.innerHTML = "";

      if (mode === "exclusions") {
        document.getElementById("matchCount").textContent =
          `${DATA.exclusions.length} exclusão registrada`;
        document.getElementById("listNote").textContent =
          "Exclusões auditadas da publicação v10";
        DATA.exclusions.forEach(ex => {
          const div = document.createElement("div");
          div.className = "item-row active";
          div.innerHTML = `
            <div class="item-top">
              <span class="badge badge-danger">EXCLUÍDA</span>
            </div>
            <div class="item-title">${esc(ex.occurrence_id)}</div>
            <div class="item-sub">${esc(ex.reason)}</div>`;
          div.onclick = () => renderExclusion(ex);
          listEl.appendChild(div);
        });
        if (DATA.exclusions.length) renderExclusion(DATA.exclusions[0]);
        return;
      }

      const filtered = DATA.items.filter(it => {
        if (src && !it.source_ids.includes(src)) return false;
        if (mode === "partial" && it.exact_presentation_supported) return false;
        if (mode === "normalized" && !it.has_normalization) return false;
        if (q) {
          const rawHay = it.occurrences
            .map(o => `${o.raw_text} ${o.source_code}`)
            .join(" ");
          const hay = `${it.medicine_id} ${it.normalized_label} ${rawHay}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      });

      document.getElementById("matchCount").textContent =
        `${filtered.length} apresentações encontradas`;
      const visible = filtered.slice(0, 150);
      document.getElementById("listNote").textContent =
        filtered.length > 150
          ? `Mostrando os primeiros 150 de ${filtered.length} (use a busca acima para refinar)`
          : `Exibindo ${filtered.length} de ${DATA.items.length} itens homologados`;

      if (visible.length && !visible.some(x => x.medicine_id === currentId)) {
        currentId = visible[0].medicine_id;
      }

      visible.forEach(it => {
        const row = document.createElement("div");
        row.className = "item-row" + (it.medicine_id === currentId ? " active" : "");
        row.onclick = () => {
          currentId = it.medicine_id;
          renderList();
          renderDetail(it);
        };
        const tags = it.source_ids
          .map(s => `<span class="badge badge-source">${esc(s)}</span>`)
          .join("");
        const exactTag = it.exact_presentation_supported
          ? `<span class="badge badge-ok">exata</span>`
          : `<span class="badge badge-warn">parcial</span>`;
        row.innerHTML = `
          <div class="item-top">
            <div class="tag-group">${tags}</div>
            ${exactTag}
          </div>
          <div class="item-title">${esc(it.normalized_label)}</div>
          <div class="item-sub">${esc(it.medicine_id)} · ${it.occurrences.length} ocorrência(s)</div>`;
        listEl.appendChild(row);
      });

      const selected = DATA.items.find(x => x.medicine_id === currentId);
      if (selected) renderDetail(selected);
    }

    function renderExclusion(ex) {
      document.getElementById("leftDetail").innerHTML = `
        <div class="card">
          <div class="card-head">
            <span class="badge badge-source">${esc(ex.source?.source_id)}</span>
            <strong>${esc(ex.occurrence_id)}</strong>
            <span class="muted-inline">Pág. ${esc(ex.source?.page)} · Linha ${esc(ex.source_row_number)}</span>
          </div>
          <pre class="code-box">${esc(ex.raw_text)}</pre>
        </div>`;
      document.getElementById("rightDetail").innerHTML = `
        <div class="card card-danger">
          <div class="card-head">
            <span class="badge badge-danger">EXCLUÍDA NA v10</span>
            <strong>Motivo da Exclusão</strong>
          </div>
          <p style="margin:8px 0 0">${esc(ex.reason)}</p>
        </div>`;
    }

    function renderDetail(it) {
      const left = document.getElementById("leftDetail");
      const right = document.getElementById("rightDetail");

      left.innerHTML = it.occurrences.map(o => `
        <div class="card">
          <div class="card-head">
            <span class="badge badge-source">${esc(o.source_id)}</span>
            <strong>Pág. ${esc(o.page)}</strong>
            <span class="muted-inline">Linha ${esc(o.source_row_number)}</span>
            ${o.source_code ? `<span class="muted-inline">· Código <code class="mono-inline">${esc(o.source_code)}</code></span>` : ""}
          </div>
          <details class="meta-disclosure">
            <summary>Metadados Bronze (${esc(o.occurrence_id)})</summary>
            <div class="meta-body">
              <div><strong>Versão:</strong> ${esc(o.version)}</div>
              <div><strong>ID Ocorrência:</strong> <code class="mono-inline">${esc(o.occurrence_id)}</code></div>
            </div>
          </details>
          <pre class="code-box">${esc(o.raw_text)}</pre>
        </div>`).join("");

      right.innerHTML = `
        <div class="card">
          <div class="card-head">
            <span class="badge badge-ok">${esc(it.review_status.toUpperCase())}</span>
            <strong>${esc(it.normalized_label)}</strong>
          </div>
          <div class="kv-grid">
            <div class="kv-item">
              <span class="kv-label">Princípio ativo</span>
              <span class="kv-val">${esc(it.active_ingredient)}</span>
            </div>
            <div class="kv-item">
              <span class="kv-label">Concentração</span>
              <span class="kv-val">${esc(it.strength)}</span>
            </div>
            <div class="kv-item">
              <span class="kv-label">Forma</span>
              <span class="kv-val">${esc(it.form)}</span>
            </div>
            <div class="kv-item">
              <span class="kv-label">Liberação</span>
              <span class="kv-val">${esc(it.release_characteristic || "-")}</span>
            </div>
            <div class="kv-item">
              <span class="kv-label">Apresentação exata</span>
              <span class="kv-val">${it.exact_presentation_supported ? "Sim" : "Parcial"}</span>
            </div>
            <div class="kv-item">
              <span class="kv-label">Fontes</span>
              <span class="kv-val">${esc(it.source_ids.join(", "))}</span>
            </div>
          </div>
          <details class="meta-disclosure">
            <summary>Release &amp; Vetores ChromaDB</summary>
            <div class="meta-body">
              <div><strong>Release homologado:</strong> <code class="mono-inline">${esc(RELEASE_VERSION)}</code></div>
              <div><strong>Índice vetorial:</strong> ${esc(VEC_LABEL)}</div>
              <div><strong>ID catálogo:</strong> <code class="mono-inline">${esc(it.medicine_id)}</code></div>
            </div>
          </details>
        </div>
        ${it.occurrences.map(o => {
          const hasNorm = Object.keys(o.normalized || {}).length > 0;
          const normBlock = hasNorm
            ? `<details class="meta-disclosure">
                 <summary>Normalização aditiva v10</summary>
                 <div class="meta-body">
                   <pre class="norm-pre">${esc(JSON.stringify(o.normalized, null, 2))}</pre>
                 </div>
               </details>`
            : "";
          return `
            <div class="card">
              <div class="card-head">
                <strong>Evidência Indexável</strong>
                <code class="mono-inline">${esc(o.evidence_id)}</code>
              </div>
              ${o.channel ? `<div class="muted-inline" style="margin-top:4px"><strong>Canal / Componente:</strong> ${esc(o.channel)} ${o.component ? `(${esc(o.component)})` : ""}</div>` : ""}
              ${normBlock}
              <pre class="code-box">${esc(o.indexed_text)}</pre>
            </div>`;
        }).join("")}`;
    }

    ["q", "srcFilter", "modeFilter"].forEach(id => {
      document.getElementById(id).addEventListener("input", renderList);
      document.getElementById(id).addEventListener("change", renderList);
    });
    renderList();
__THEME_SCRIPT__
  </script>
</body>
</html>
"""


def render_v10_panel_html(payload: dict[str, Any]) -> str:
    """Renderiza Painel Visual Explorador & Auditoria da v10 seguindo SPEC-12."""
    summary = payload["summary"]
    counts = summary["counts"]
    vec = summary["vector_index"]
    vec_label = (
        f"{vec.get('embedding_model')} ({vec.get('embedding_dimension')}d • {vec.get('count')} vetores)"
        if vec.get("present")
        else "Não indexado localmente"
    )
    embedded_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    release_json = json.dumps(summary["release_version"], ensure_ascii=False).replace("</", "<\\/")
    vec_json = json.dumps(vec_label, ensure_ascii=False).replace("</", "<\\/")

    html = _V10_PANEL_HTML_TEMPLATE
    replacements = {
        "__THEME_HEAD__": THEME_HEAD_SNIPPET,
        "__THEME_CSS__": THEME_BASE_CSS,
        "__THEME_TOGGLE__": THEME_TOGGLE_BUTTON_HTML,
        "__THEME_SCRIPT__": THEME_TOGGLE_SCRIPT,
        "__CATALOG_ENTRIES__": str(counts["catalog_entries"]),
        "__EVIDENCE_COUNT__": str(counts["evidence"]),
        "__EXACT_COUNT__": str(counts["exact_presentations"]),
        "__PARTIAL_COUNT__": str(counts["partial_presentations"]),
        "__NORMALIZED_COUNT__": str(counts["normalized_entries"]),
        "__EXCLUSIONS_COUNT__": str(counts["exclusions"]),
        "__DATA_JSON__": embedded_json,
        "__RELEASE_JSON__": release_json,
        "__VEC_JSON__": vec_json,
    }
    for placeholder, value in replacements.items():
        html = html.replace(placeholder, value)
    return html


def build_v10_panel_artifacts(
    *,
    release_dir: Path = V10_RELEASE_DIR,
    curation_dir: Path = V10_CURATION_DIR,
    vector_dir: Path = V10_VECTOR_DIR,
) -> dict[str, Any]:
    """Gera `painel-v10.html` e `resumo-auditoria-v10.json` de forma não destrutiva."""
    payload = collect_v10_panel_data(release_dir=release_dir, vector_dir=vector_dir)
    curation_dir.mkdir(parents=True, exist_ok=True)
    panel_path = curation_dir / "painel-v10.html"
    summary_path = curation_dir / "resumo-auditoria-v10.json"

    summary_path.write_text(
        json.dumps(payload["summary"], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    panel_path.write_text(render_v10_panel_html(payload), encoding="utf-8")

    return {
        "panel_html_path": str(panel_path),
        "summary_json_path": str(summary_path),
        "counts": payload["summary"]["counts"],
        "vector_index": payload["summary"]["vector_index"],
    }


def serve_v10_panel(port: int = 8766, curation_dir: Path = V10_CURATION_DIR) -> None:
    """Inicia servidor HTTP somente leitura para explorar o Painel Visual da v10."""
    info = build_v10_panel_artifacts(curation_dir=curation_dir)
    panel_path = Path(info["panel_html_path"])

    class V10Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path in {"/", "/painel-v10.html"}:
                content = panel_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                try:
                    self.wfile.write(content)
                except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                    return
            elif parsed.path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
            else:
                self.send_error(404, "Not Found")

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer(("127.0.0.1", port), V10Handler)
    server.daemon_threads = True
    print(f"Painel Visual RemedIA v10 ativo em: http://127.0.0.1:{port}")
    server.serve_forever()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-dir", type=Path, default=V10_RELEASE_DIR)
    parser.add_argument("--curation-dir", type=Path, default=V10_CURATION_DIR)
    parser.add_argument("--vector-dir", type=Path, default=V10_VECTOR_DIR)
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()

    result = build_v10_panel_artifacts(
        release_dir=args.release_dir,
        curation_dir=args.curation_dir,
        vector_dir=args.vector_dir,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.serve:
        serve_v10_panel(port=args.port, curation_dir=args.curation_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
